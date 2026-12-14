package com.tufajd.holdersfera;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {

    private static final String BACKEND_URL = "http://127.0.0.1:4433";

    private static final String TERMUX_ACTION = "com.termux.RUN_COMMAND";
    private static final String TERMUX_SERVICE = "com.termux.app.RunCommandService";
    private static final String EXTRA_PATH = "com.termux.RUN_COMMAND_PATH";
    private static final String EXTRA_ARGUMENTS = "com.termux.RUN_COMMAND_ARGUMENTS";
    private static final String EXTRA_WORKDIR = "com.termux.RUN_COMMAND_WORKDIR";
    private static final String EXTRA_BACKGROUND = "com.termux.RUN_COMMAND_BACKGROUND";
    private static final String TERMUX_BASH = "/data/data/com.termux/files/usr/bin/bash";
    private static final String PROJECT_DIR = "/root/Holder";
    private static final String RUN_SCRIPT = "/root/Holder/scripts/run-panel.sh";

    private static final int FILE_CHOOSER_REQ = 1001;

    private WebView webView;
    private LinearLayout status;
    private boolean errored;
    private ValueCallback<Uri[]> filePathCallback;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        CookieManager.getInstance().setAcceptCookie(true);

        FrameLayout root = new FrameLayout(this);

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                errored = false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!errored) {
                    status.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    errored = true;
                    status.setVisibility(View.VISIBLE);
                }
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;
                try {
                    Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.setType("*/*");
                    if (params != null && params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                        intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                    }
                    startActivityForResult(intent, FILE_CHOOSER_REQ);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });
        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) ->
                downloadFile(url, userAgent, contentDisposition, mimeType));

        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        status = buildStatus();
        root.addView(status, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        setContentView(root);
        webView.loadUrl(BACKEND_URL);
    }

    private LinearLayout buildStatus() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.WHITE);
        box.setPadding(64, 64, 64, 64);

        TextView title = new TextView(this);
        title.setText(R.string.status_text);
        title.setTextColor(Color.DKGRAY);
        title.setTextSize(18f);
        title.setGravity(Gravity.CENTER);
        box.addView(title);

        Button refresh = new Button(this);
        refresh.setText(R.string.btn_refresh);
        refresh.setOnClickListener(v -> {
            errored = false;
            status.setVisibility(View.GONE);
            webView.reload();
        });
        box.addView(refresh);

        Button start = new Button(this);
        start.setText(R.string.btn_start);
        start.setOnClickListener(v -> startBackend());
        box.addView(start);

        return box;
    }

    private void downloadFile(String url, String userAgent, String contentDisposition, String mimeType) {
        try {
            DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
            String cookie = CookieManager.getInstance().getCookie(url);
            if (cookie != null) {
                request.addRequestHeader("Cookie", cookie);
            }
            if (userAgent != null) {
                request.addRequestHeader("User-Agent", userAgent);
            }
            if (mimeType != null && !mimeType.isEmpty()) {
                request.setMimeType(mimeType);
            }
            request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS,
                    fileName(url, contentDisposition));
            DownloadManager manager = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
            manager.enqueue(request);
            Toast.makeText(this, R.string.download_started, Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (Exception ignored) {
                Toast.makeText(this, R.string.download_failed, Toast.LENGTH_LONG).show();
            }
        }
    }

    private static String fileName(String url, String contentDisposition) {
        String name = null;
        if (contentDisposition != null) {
            String lowerCd = contentDisposition.toLowerCase();
            int star = lowerCd.indexOf("filename*=");
            if (star >= 0) {
                // RFC 5987: filename*=UTF-8''%D1%84%D0%B0%D0%B9%D0%BB.zip
                String ext = contentDisposition.substring(star + "filename*=".length()).trim();
                int semi = ext.indexOf(';');
                if (semi >= 0) {
                    ext = ext.substring(0, semi).trim();
                }
                int quote = ext.indexOf("''");
                if (quote >= 0) {
                    ext = ext.substring(quote + 2);
                }
                ext = ext.replace("\"", "");
                if (!ext.isEmpty()) {
                    name = Uri.decode(ext);
                }
            }
        }
        if (name == null && contentDisposition != null) {
            String lower = contentDisposition.toLowerCase();
            int idx = lower.indexOf("filename=");
            if (idx >= 0) {
                name = contentDisposition.substring(idx + "filename=".length()).trim();
                if (name.startsWith("\"") || name.startsWith("'")) {
                    name = name.substring(1);
                }
                int end = name.indexOf('"');
                int end2 = name.indexOf(';');
                if (end >= 0) {
                    name = name.substring(0, end);
                }
                if (end2 >= 0 && (end < 0 || end2 < end)) {
                    name = name.substring(0, end2);
                }
                name = name.trim();
            }
        }
        if (name == null || name.isEmpty()) {
            String path = Uri.parse(url).getLastPathSegment();
            name = (path == null || path.isEmpty()) ? "holder-export" : path;
        }
        name = name.replaceAll("[\\\\/:*?\"<>|]", "_").trim();
        return name.isEmpty() ? "holder-export" : name;
    }

    private void startBackend() {
        Intent intent = new Intent(TERMUX_ACTION);
        intent.setClassName("com.termux", TERMUX_SERVICE);
        intent.putExtra(EXTRA_PATH, TERMUX_BASH);
        intent.putExtra(EXTRA_ARGUMENTS, new String[]{RUN_SCRIPT});
        intent.putExtra(EXTRA_WORKDIR, PROJECT_DIR);
        intent.putExtra(EXTRA_BACKGROUND, true);
        try {
            if (getPackageManager().resolveService(intent, 0) == null || startService(intent) == null) {
                Toast.makeText(this, R.string.start_manual, Toast.LENGTH_LONG).show();
                return;
            }
            Toast.makeText(this, R.string.start_sent, Toast.LENGTH_LONG).show();
        } catch (Exception e) {
            Toast.makeText(this, R.string.start_manual, Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == FILE_CHOOSER_REQ) {
            if (filePathCallback == null) {
                return;
            }
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int count = data.getClipData().getItemCount();
                    results = new Uri[count];
                    for (int i = 0; i < count; i++) {
                        results[i] = data.getClipData().getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
