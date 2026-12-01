package com.tufajd.holdersfera;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.util.Log;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/** Единая точка запуска встроенного Python-сервера для Activity и службы. */
final class Backend {

    private static final String TAG = "HolderSfera";
    static final String PREFS = "holder";
    static final int DEFAULT_PORT = 4433;
    static final String DEFAULT_DATA = "/sdcard/holder";

    private static boolean started;

    private Backend() {
    }

    static final class Config {
        final boolean embedded;
        final int port;
        final String url;
        final String dataDir;

        Config(boolean embedded, int port, String url, String dataDir) {
            this.embedded = embedded;
            this.port = port;
            this.url = url;
            this.dataDir = dataDir;
        }

        String baseUrl() {
            return embedded ? "http://127.0.0.1:" + port : url;
        }
    }

    static Config readConfig(Context context) {
        SharedPreferences p = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        boolean external = "external".equals(p.getString("mode", "embedded"));
        int port = p.getInt("port", DEFAULT_PORT);
        String url = p.getString("url", "");
        String dir = trimDir(p.getString("data_root", DEFAULT_DATA));

        if (external && url != null && !url.trim().isEmpty()) {
            return new Config(false, 0, url.trim(), dir);
        }
        if (port < 1 || port > 65535) {
            port = DEFAULT_PORT;
        }
        return new Config(true, port, "http://127.0.0.1:" + port, dir);
    }

    private static String trimDir(String raw) {
        String dir = raw == null ? "" : raw.trim();
        if (!dir.startsWith("/") || dir.length() < 2) {
            return DEFAULT_DATA;
        }
        while (dir.length() > 1 && dir.endsWith("/")) {
            dir = dir.substring(0, dir.length() - 1);
        }
        return dir;
    }

    /** Идемпотентный запуск сервера; безопасен при повторных вызовах из службы. */
    static synchronized void ensureStarted(Context context) throws Exception {
        if (started) {
            return;
        }
        Config cfg = readConfig(context);
        if (!cfg.embedded) {
            throw new IOException("внешний режим: локальный сервер не запускается");
        }
        File appDir = extract(context);
        File dataRoot = new File(cfg.dataDir);
        if (!dataRoot.exists() && !dataRoot.mkdirs()) {
            throw new IOException("не удалось создать " + cfg.dataDir);
        }
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(context.getApplicationContext()));
        }
        Python py = Python.getInstance();
        py.getModule("bootstrap").callAttr(
                "start",
                appDir.getAbsolutePath(),
                dataRoot.getAbsolutePath(),
                context.getFilesDir().getAbsolutePath(),
                cfg.port);
        started = true;
        Log.i(TAG, "backend started on port " + cfg.port);
    }

    static File extract(Context context) throws IOException {
        File target = new File(context.getFilesDir(), "holder-app");
        long stamp = 0;
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            stamp = info.lastUpdateTime;
        } catch (Exception ignored) {
        }
        File marker = new File(target, ".version");
        if (marker.exists()) {
            String have = readFile(marker).trim();
            if (String.valueOf(stamp).equals(have)) {
                return target;
            }
        }
        deleteRecursive(target);
        target.mkdirs();
        copyAssetDir(context, "holder-app", target);
        try (OutputStream out = new FileOutputStream(marker)) {
            out.write(String.valueOf(stamp).getBytes(StandardCharsets.UTF_8));
        }
        return target;
    }

    private static void copyAssetDir(Context context, String assetPath, File out) throws IOException {
        String[] children = context.getAssets().list(assetPath);
        if (children == null) {
            return;
        }
        if (children.length == 0) {
            File parent = out.getParentFile();
            if (parent != null) {
                parent.mkdirs();
            }
            try (InputStream in = context.getAssets().open(assetPath);
                 OutputStream os = new FileOutputStream(out)) {
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) {
                    os.write(buf, 0, n);
                }
            }
            return;
        }
        out.mkdirs();
        for (String child : children) {
            copyAssetDir(context, assetPath + "/" + child, new File(out, child));
        }
    }

    private static String readFile(File file) {
        try (InputStream in = new FileInputStream(file);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } catch (Exception e) {
            return "";
        }
    }

    private static void deleteRecursive(File file) {
        if (file.isDirectory()) {
            File[] kids = file.listFiles();
            if (kids != null) {
                for (File kid : kids) {
                    deleteRecursive(kid);
                }
            }
        }
        file.delete();
    }
}
