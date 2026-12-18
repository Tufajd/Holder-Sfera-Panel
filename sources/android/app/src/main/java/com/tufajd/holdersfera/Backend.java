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
import java.security.SecureRandom;
import java.util.Map;
import android.util.Base64;

import org.json.JSONObject;

/** Единая точка запуска встроенного Python-сервера для Activity и службы. */
final class Backend {

    private static final String TAG = "HolderSfera";
    static final String PREFS = "holder";
    static final int DEFAULT_PORT = 4433;
    static final String DEFAULT_DATA = "/sdcard/Sfera Panel";
    private static final String LEGACY_DATA = "/sdcard/holder";
    private static final String SECRET_KEY = "local_secret";
    private static final int SECRET_BYTES = 32;

    private static boolean started;

    /**
     * Секрет loopback-сервера: хранится только в приватных prefs приложения.
     * Без него встроенный сервер с AUTH_ENABLED=false отвечает 403.
     */
    static synchronized String localSecret(Context context) {
        SharedPreferences p = context.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String value = p.getString(SECRET_KEY, "");
        if (value != null && value.length() >= 32) {
            return value;
        }
        byte[] raw = new byte[SECRET_BYTES];
        new SecureRandom().nextBytes(raw);
        value = Base64.encodeToString(raw, Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING);
        p.edit().putString(SECRET_KEY, value).commit();
        return value;
    }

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

    /** Сбросить признак запуска: прошлый поток ядра завершился, можно поднимать заново. */
    static synchronized void reset() {
        started = false;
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
        migrateLegacy(dataRoot);
        File envFile = new File(new File(dataRoot, "Settings"), ".env");
        if (!envFile.isFile()) {
            throw new IOException("нет " + envFile.getAbsolutePath() + " — заполните мастер первого запуска");
        }
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(context.getApplicationContext()));
        }
        Python py = Python.getInstance();
        String secretsJson = "{}";
        try {
            Map<String, String> secrets = EnvSetup.INSTANCE.secretsForPython(dataRoot, context.getApplicationContext());
            JSONObject obj = new JSONObject();
            for (Map.Entry<String, String> entry : secrets.entrySet()) {
                obj.put(entry.getKey(), entry.getValue() == null ? "" : entry.getValue());
            }
            secretsJson = obj.toString();
        } catch (Exception e) {
            Log.w(TAG, "env secrets unavailable", e);
        }
        py.getModule("bootstrap").callAttr(
                "start",
                appDir.getAbsolutePath(),
                dataRoot.getAbsolutePath(),
                context.getFilesDir().getAbsolutePath(),
                cfg.port,
                localSecret(context),
                secretsJson);
        started = true;
        Log.i(TAG, "backend started on port " + cfg.port);
    }

    /** Одноразовый перенос старой раскладки `/sdcard/holder` в новую Sfera Panel. */
    private static void migrateLegacy(File dataRoot) {
        migrateEnv(dataRoot);
        File legacy = new File(LEGACY_DATA);
        if (!legacy.isDirectory()) {
            return;
        }
        File oldDbDir = new File(legacy, "database");
        if (!oldDbDir.isDirectory()) {
            return;
        }
        File dbDir = new File(dataRoot, "Database");
        File newDb = new File(dbDir, "holder.db");
        if (newDb.exists()) {
            return;
        }
        try {
            dbDir.mkdirs();
            copyIfExists(new File(oldDbDir, "holder.db"), newDb);
            copyIfExists(new File(oldDbDir, "holder.db-wal"), new File(dbDir, "holder.db-wal"));
            copyIfExists(new File(oldDbDir, "holder.db-shm"), new File(dbDir, "holder.db-shm"));
            copyDir(new File(oldDbDir, "avatars"), new File(dbDir, "avatars"));
            copyDir(new File(legacy, "sessions"), new File(dbDir, "sessions"));
            copyDir(new File(legacy, "backups"), new File(dbDir, "backups"));
            File panel = new File(dataRoot, "Files/Panel");
            File[] oldExports = new File(legacy, "exports").listFiles();
            if (oldExports != null) {
                for (File f : oldExports) {
                    if (f.isFile() && f.getName().endsWith(".holder")) {
                        copyIfExists(f, new File(panel, f.getName()));
                    }
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "legacy data migration skipped", e);
        }
    }

    /** Перенести `.env` из старого корня данных или `/sdcard/holder` в `Settings/.env`. */
    private static void migrateEnv(File dataRoot) {
        File envDir = new File(dataRoot, "Settings");
        File envTarget = new File(envDir, ".env");
        if (envTarget.isFile()) {
            return;
        }
        File[] candidates = { new File(dataRoot, ".env"), new File(LEGACY_DATA, ".env") };
        for (File src : candidates) {
            if (!src.isFile()) {
                continue;
            }
            try {
                envDir.mkdirs();
                copyIfExists(src, envTarget);
                return;
            } catch (Exception e) {
                Log.w(TAG, "legacy env copy failed", e);
            }
        }
    }

    private static void copyIfExists(File src, File dst) throws IOException {
        if (!src.isFile()) {
            return;
        }
        File parent = dst.getParentFile();
        if (parent != null) {
            parent.mkdirs();
        }
        try (InputStream in = new FileInputStream(src); OutputStream out = new FileOutputStream(dst)) {
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
        }
    }

    private static void copyDir(File src, File dst) throws IOException {
        if (!src.isDirectory()) {
            return;
        }
        File[] kids = src.listFiles();
        if (kids == null) {
            return;
        }
        dst.mkdirs();
        for (File kid : kids) {
            if (kid.isDirectory()) {
                copyDir(kid, new File(dst, kid.getName()));
            } else {
                copyIfExists(kid, new File(dst, kid.getName()));
            }
        }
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
