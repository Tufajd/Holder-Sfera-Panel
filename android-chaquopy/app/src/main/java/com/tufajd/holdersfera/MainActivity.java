package com.tufajd.holdersfera;

import android.Manifest;
import android.app.DownloadManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.util.Base64;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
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

import androidx.biometric.BiometricManager;
import androidx.biometric.BiometricPrompt;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.FragmentActivity;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.Executor;

public class MainActivity extends FragmentActivity {

    private static final String TAG = "HolderSfera";
    private static final String PREFS = "holder";
    private static final int DEFAULT_PORT = 4433;
    private static final String DATA_ROOT = "/sdcard/holder";
    private static final int FILE_CHOOSER_REQ = 1001;
    private static final int STORAGE_REQ = 2001;
    private static final int NOTIF_REQ = 3001;

    private static final String SSE_HOOK =
            "(function(){if(window.__holderNativeHooked){return;}window.__holderNativeHooked=true;"
                    + "window.addEventListener('holder:panel-event',function(e){try{var d=e.detail||{};"
                    + "var p=d.data||{};HolderApp.onPanelEvent(String(d.event||''),Number(p.id||0),"
                    + "String(p.status||''),String(p.label||''),Number(p.total||0),"
                    + "Number(p.critical||0),String(p.severity||''));}catch(err){}},false);})();";

    private WebView webView;
    private LinearLayout status;
    private LinearLayout lockView;
    private TextView statusText;
    private Button statusButton;
    private boolean errored;
    private boolean started;
    private boolean starting;
    private boolean awaitingPermission;
    private boolean externalMode;
    private boolean loaded;
    private int backendPort = DEFAULT_PORT;
    private String backendUrl = "http://127.0.0.1:" + DEFAULT_PORT;
    private String dataDir = DATA_ROOT;
    private ValueCallback<Uri[]> filePathCallback;
    private boolean prompting;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        CookieManager.getInstance().setAcceptCookie(true);
        readConnectionPrefs();
        buildUi();
        HolderService.ensureChannels(this);
        handleIncomingIntent(getIntent());
        requestNotificationPermission();
        if (lockEnabled()) {
            showLock();
        }
        if (externalMode) {
            loadExternal();
        } else if (!needsStorage() || hasStorageAccess()) {
            startServerAndLoad();
        } else {
            showStoragePermission();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingIntent(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (externalMode) {
            if (!loaded) {
                loadExternal();
            }
        } else if (!started && (!needsStorage() || hasStorageAccess())) {
            startServerAndLoad();
        }
    }

    private void readConnectionPrefs() {
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        externalMode = "external".equals(p.getString("mode", "embedded"));
        backendPort = p.getInt("port", DEFAULT_PORT);
        String url = p.getString("url", "");
        String dir = p.getString("data_root", DATA_ROOT);
        if (dir != null && dir.trim().startsWith("/") && dir.trim().length() > 1) {
            dataDir = stripSlash(dir.trim());
        }
        if (externalMode && url != null && !url.trim().isEmpty()) {
            backendUrl = url.trim();
        } else {
            externalMode = false;
            if (backendPort < 1 || backendPort > 65535) {
                backendPort = DEFAULT_PORT;
            }
            backendUrl = "http://127.0.0.1:" + backendPort;
        }
    }

    private static String stripSlash(String path) {
        String out = path;
        while (out.length() > 1 && out.endsWith("/")) {
            out = out.substring(0, out.length() - 1);
        }
        return out;
    }

    private boolean needsStorage() {
        return dataDir.startsWith("/sdcard")
                || dataDir.startsWith("/storage")
                || dataDir.startsWith("/mnt");
    }

    private void loadExternal() {
        if (loaded) {
            return;
        }
        loaded = true;
        status.setVisibility(View.GONE);
        webView.loadUrl(backendUrl);
    }

    private void buildUi() {
        FrameLayout root = new FrameLayout(this);

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        webView.addJavascriptInterface(new DownloadBridge(), "HolderApp");
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                errored = false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!errored) {
                    hideStatus();
                }
                view.evaluateJavascript(SSE_HOOK, null);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    errored = true;
                    if (externalMode) {
                        showStatus("Не удалось открыть панель:\n" + backendUrl
                                        + "\n\nПроверьте адрес и доступность сервера.",
                                "Настройки", () -> startActivity(
                                        new Intent(MainActivity.this, SettingsActivity.class)));
                    }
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

        Button gear = new Button(this);
        gear.setText("\u2699");
        gear.setTextSize(20f);
        gear.setTextColor(Color.WHITE);
        gear.setAlpha(0.55f);
        gear.setBackgroundColor(Color.parseColor("#66000000"));
        gear.setOnClickListener(v -> startActivity(new Intent(this, SettingsActivity.class)));
        FrameLayout.LayoutParams gearParams = new FrameLayout.LayoutParams(dp(46), dp(46));
        gearParams.gravity = Gravity.BOTTOM | Gravity.END;
        gearParams.setMargins(0, 0, dp(12), dp(12));
        root.addView(gear, gearParams);

        lockView = buildLockOverlay();
        root.addView(lockView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        setContentView(root);
    }

    private LinearLayout buildLockOverlay() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.WHITE);
        box.setPadding(64, 64, 64, 64);
        box.setVisibility(View.GONE);

        TextView title = new TextView(this);
        title.setText("Holder Sfera заблокирован");
        title.setTextColor(Color.DKGRAY);
        title.setTextSize(20f);
        title.setGravity(Gravity.CENTER);
        box.addView(title);

        Button unlock = new Button(this);
        unlock.setText("Разблокировать");
        unlock.setOnClickListener(v -> promptUnlock());
        box.addView(unlock);

        return box;
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    private LinearLayout buildStatus() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.WHITE);
        box.setPadding(64, 64, 64, 64);

        statusText = new TextView(this);
        statusText.setTextColor(Color.DKGRAY);
        statusText.setTextSize(18f);
        statusText.setGravity(Gravity.CENTER);
        box.addView(statusText);

        statusButton = new Button(this);
        statusButton.setVisibility(View.GONE);
        box.addView(statusButton);

        return box;
    }

    private void showStatus(String text, String buttonLabel, Runnable action) {
        runOnUiThread(() -> {
            statusText.setText(text);
            if (buttonLabel == null) {
                statusButton.setVisibility(View.GONE);
            } else {
                statusButton.setText(buttonLabel);
                statusButton.setVisibility(View.VISIBLE);
                statusButton.setOnClickListener(v -> action.run());
            }
            status.setVisibility(View.VISIBLE);
        });
    }

    private void hideStatus() {
        runOnUiThread(() -> status.setVisibility(View.GONE));
    }

    private void showStoragePermission() {
        awaitingPermission = true;
        showStatus("Нужен доступ к памяти, чтобы читать " + dataDir + ".\nВыдайте «Доступ ко всем файлам» и вернитесь.",
                "Разрешить доступ", this::requestStorageAccess);
    }

    private void requestStorageAccess() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                Intent intent = new Intent(
                        Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivityForResult(intent, STORAGE_REQ);
            } catch (Exception e) {
                try {
                    startActivityForResult(new Intent(
                            Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION), STORAGE_REQ);
                } catch (Exception ignored) {
                    Toast.makeText(this, "Откройте настройки вручную: Доступ ко всем файлам",
                            Toast.LENGTH_LONG).show();
                }
            }
        } else {
            requestPermissions(new String[]{
                    android.Manifest.permission.WRITE_EXTERNAL_STORAGE}, STORAGE_REQ);
        }
    }

    private boolean hasStorageAccess() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return Environment.isExternalStorageManager();
        }
        return checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE)
                == PackageManager.PERMISSION_GRANTED;
    }

    private void startServerAndLoad() {
        if (started || starting) {
            return;
        }
        starting = true;
        showStatus("Запуск Holder Sfera…", null, null);
        HolderService.start(this);
        new Thread(() -> {
            try {
                Backend.ensureStarted(getApplicationContext());
                boolean up = waitForServer(90000);
                if (up) {
                    started = true;
                    loaded = true;
                    runOnUiThread(() -> {
                        status.setVisibility(View.GONE);
                        webView.loadUrl(backendUrl);
                    });
                } else {
                    starting = false;
                    showStatus("Сервер не ответил за 90 секунд.\nПроверьте " + dataDir + "/.env и логи (logcat: HolderSfera/python).",
                            "Повторить", this::startServerAndLoad);
                }
            } catch (Throwable t) {
                starting = false;
                Log.e(TAG, "start failed", t);
                showStatus("Ошибка запуска: " + t.getMessage(), "Повторить", this::startServerAndLoad);
            }
        }, "holder-start").start();
    }

    private boolean waitForServer(int timeoutMs) {
        long deadline = System.currentTimeMillis() + timeoutMs;
        while (System.currentTimeMillis() < deadline) {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(backendUrl + "/").openConnection();
                conn.setConnectTimeout(1000);
                conn.setReadTimeout(1000);
                conn.setInstanceFollowRedirects(false);
                if (conn.getResponseCode() > 0) {
                    return true;
                }
            } catch (Exception ignored) {
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
            try {
                Thread.sleep(300);
            } catch (InterruptedException e) {
                return false;
            }
        }
        return false;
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
            Toast.makeText(this, "Загрузка началась", Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (Exception ignored) {
                Toast.makeText(this, "Не удалось скачать файл", Toast.LENGTH_LONG).show();
            }
        }
    }

    private static String fileName(String url, String contentDisposition) {
        String name = null;
        if (contentDisposition != null) {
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

    private static String safeName(String name) {
        if (name == null || name.isEmpty()) {
            return "holder-download";
        }
        String clean = name.replaceAll("[\\\\/:*?\"<>|]", "_").trim();
        return clean.isEmpty() ? "holder-download" : clean;
    }

    private static File uniqueFile(File dir, String name) {
        File out = new File(dir, name);
        if (!out.exists()) {
            return out;
        }
        String base = name;
        String ext = "";
        int dot = name.lastIndexOf('.');
        if (dot > 0) {
            base = name.substring(0, dot);
            ext = name.substring(dot);
        }
        int i = 1;
        while (out.exists()) {
            out = new File(dir, base + " (" + i + ")" + ext);
            i++;
        }
        return out;
    }

    private void handleIncomingIntent(Intent intent) {
        if (intent == null) {
            return;
        }
        Uri uri = null;
        String action = intent.getAction();
        if (Intent.ACTION_SEND.equals(action)) {
            uri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
        } else if (Intent.ACTION_VIEW.equals(action)) {
            uri = intent.getData();
        }
        if (uri != null) {
            importShared(uri);
        }
    }

    private void importShared(Uri uri) {
        new Thread(() -> {
            try {
                String name = displayName(uri);
                if (name == null || name.trim().isEmpty()) {
                    name = "import-" + System.currentTimeMillis();
                }
                String lower = name.toLowerCase();
                if (!lower.endsWith(".holder") && !lower.endsWith(".session")
                        && !lower.endsWith(".zip") && !lower.endsWith(".sqlite")
                        && !lower.endsWith(".db")) {
                    throw new IOException("поддерживаются .holder, .session, .zip, .sqlite, .db");
                }
                File dir = new File(dataDir, "imports");
                if (!dir.exists() && !dir.mkdirs()) {
                    throw new IOException("не удалось создать " + dir);
                }
                File out = uniqueFile(dir, safeName(name));
                if (!copyUri(uri, out)) {
                    throw new IOException("не удалось прочитать файл");
                }
                final String saved = out.getAbsolutePath();
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "Добавлено в imports: " + new File(saved).getName(),
                        Toast.LENGTH_LONG).show());
            } catch (Exception e) {
                Log.w(TAG, "import failed", e);
                final String message = e.getMessage();
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "Импорт не удался: " + message, Toast.LENGTH_LONG).show());
            }
        }, "holder-import").start();
    }

    private boolean copyUri(Uri uri, File out) {
        try (InputStream in = getContentResolver().openInputStream(uri);
             OutputStream os = new FileOutputStream(out)) {
            if (in == null) {
                return false;
            }
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) {
                os.write(buf, 0, n);
            }
            return true;
        } catch (Exception e) {
            Log.w(TAG, "copyUri failed", e);
            out.delete();
            return false;
        }
    }

    private String displayName(Uri uri) {
        String name = null;
        if (uri == null) {
            return null;
        }
        if ("content".equals(uri.getScheme())) {
            try (Cursor cursor = getContentResolver().query(uri,
                    new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
                if (cursor != null && cursor.moveToFirst()) {
                    name = cursor.getString(0);
                }
            } catch (Exception ignored) {
            }
        }
        if (name == null || name.trim().isEmpty()) {
            name = uri.getLastPathSegment();
        }
        return name;
    }

    private boolean lockEnabled() {
        return getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean("biometric_lock", false);
    }

    private boolean canAuthenticate() {
        int allowed = BiometricManager.Authenticators.BIOMETRIC_WEAK
                | BiometricManager.Authenticators.DEVICE_CREDENTIAL;
        return BiometricManager.from(this).canAuthenticate(allowed)
                == BiometricManager.BIOMETRIC_SUCCESS;
    }

    private void showLock() {
        if (lockView == null) {
            return;
        }
        lockView.setVisibility(View.VISIBLE);
        lockView.post(this::promptUnlock);
    }

    private void promptUnlock() {
        if (prompting || isFinishing()) {
            return;
        }
        if (!canAuthenticate()) {
            if (lockView != null) {
                lockView.setVisibility(View.GONE);
            }
            return;
        }
        prompting = true;
        Executor executor = ContextCompat.getMainExecutor(this);
        BiometricPrompt prompt = new BiometricPrompt(this, executor,
                new BiometricPrompt.AuthenticationCallback() {
                    @Override
                    public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult result) {
                        runOnUiThread(() -> {
                            prompting = false;
                            if (lockView != null) {
                                lockView.setVisibility(View.GONE);
                            }
                        });
                    }

                    @Override
                    public void onAuthenticationError(int errorCode, CharSequence errString) {
                        runOnUiThread(() -> prompting = false);
                    }
                });
        int allowed = BiometricManager.Authenticators.BIOMETRIC_WEAK
                | BiometricManager.Authenticators.DEVICE_CREDENTIAL;
        BiometricPrompt.PromptInfo info = new BiometricPrompt.PromptInfo.Builder()
                .setTitle("Вход в Holder Sfera")
                .setSubtitle("Подтвердите личность")
                .setAllowedAuthenticators(allowed)
                .build();
        prompt.authenticate(info);
    }

    private void requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIF_REQ);
        }
    }

    public class DownloadBridge {
        @JavascriptInterface
        public void saveBase64(String name, String mime, String data) {
            try {
                byte[] bytes = Base64.decode(data, Base64.DEFAULT);
                File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                if (!dir.exists()) {
                    dir.mkdirs();
                }
                File out = uniqueFile(dir, safeName(name));
                try (FileOutputStream fos = new FileOutputStream(out)) {
                    fos.write(bytes);
                }
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "Сохранено: " + out.getName(), Toast.LENGTH_LONG).show());
            } catch (Exception e) {
                Log.w(TAG, "saveBase64 failed", e);
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "Не удалось сохранить файл", Toast.LENGTH_LONG).show());
            }
        }

        @JavascriptInterface
        public void onPanelEvent(String event, int id, String status, String label,
                                 int total, int critical, String severity) {
            HolderService.handlePanelEvent(MainActivity.this, event, id, status, label,
                    total, critical, severity);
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
        if (requestCode == STORAGE_REQ) {
            if (hasStorageAccess()) {
                startServerAndLoad();
            } else {
                showStoragePermission();
            }
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        if (requestCode == STORAGE_REQ) {
            if (hasStorageAccess()) {
                startServerAndLoad();
            } else {
                showStoragePermission();
            }
            return;
        }
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
    }

    @Override
    public void onBackPressed() {
        if (lockView != null && lockView.getVisibility() == View.VISIBLE) {
            finish();
            return;
        }
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
