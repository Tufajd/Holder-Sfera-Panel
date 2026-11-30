package com.tufajd.holdersfera;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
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

    private WebView webView;
    private LinearLayout status;
    private boolean errored;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        FrameLayout root = new FrameLayout(this);

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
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
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
