package com.tufajd.holdersfera;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Process;

import org.json.JSONArray;
import org.json.JSONObject;

public class PanelProvider extends ContentProvider {

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public Bundle call(String method, String arg, Bundle extras) {
        verifyCaller();
        String raw;
        try {
            switch (method) {
                case "ping":
                    raw = ping();
                    break;
                case "catalog":
                    raw = catalog();
                    break;
                default:
                    raw = new JSONObject()
                            .put("ok", false)
                            .put("error", "unknown_method")
                            .toString();
                    break;
            }
        } catch (Exception error) {
            raw = "{\"ok\":false,\"error\":\"provider_failed\"}";
        }
        Bundle result = new Bundle();
        result.putString("json", raw);
        return result;
    }

    private String ping() throws Exception {
        return new JSONObject()
                .put("ok", true)
                .put("api", 1)
                .put("panel_version", versionName())
                .put("hub_sig_ok", true)
                .put("package", Signatures.MAIN_PACKAGE)
                .toString();
    }

    private String catalog() throws Exception {
        JSONArray cores = new JSONArray();
        cores.put(new JSONObject()
                .put("id", "tgconvertor")
                .put("name", "TGConvertor")
                .put("version", "0.3.0")
                .put("host", "panel")
                .put("available", true)
                .put("formats", new JSONArray().put("telethon").put("pyrogram").put("kurigram")));
        cores.put(new JSONObject()
                .put("id", "android-teleporter")
                .put("name", "AndroidTelePorter")
                .put("version", "1.2.1")
                .put("host", "panel")
                .put("available", true)
                .put("formats", new JSONArray().put("tgnet").put("telethon")));
        return new JSONObject()
                .put("ok", true)
                .put("panel_version", versionName())
                .put("cores", cores)
                .toString();
    }

    private String versionName() {
        try {
            return getContext().getPackageManager()
                    .getPackageInfo(Signatures.MAIN_PACKAGE, 0).versionName;
        } catch (Exception ignored) {
            return "unknown";
        }
    }

    private void verifyCaller() {
        int uid = Binder.getCallingUid();
        if (uid == Process.myUid()) {
            return;
        }
        String caller = getCallingPackage();
        if (caller == null && getContext() != null) {
            PackageManager pm = getContext().getPackageManager();
            String[] packages = pm.getPackagesForUid(uid);
            if (packages != null) {
                for (String item : packages) {
                    if (Signatures.HUB_PACKAGE.equals(item)) {
                        caller = item;
                        break;
                    }
                }
            }
        }
        if (!Signatures.HUB_PACKAGE.equals(caller)) {
            throw new SecurityException("caller is not the hub");
        }
        if (getContext() == null) {
            throw new SecurityException("no context");
        }
        String actual = Signatures.sha256(getContext(), Signatures.HUB_PACKAGE);
        if (!Signatures.matches(actual, Signatures.HUB_SHA256)) {
            throw new SecurityException("hub signature mismatch");
        }
    }

    @Override
    public String getType(Uri uri) {
        return null;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection,
                        String[] selectionArgs, String sortOrder) {
        return null;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        return 0;
    }
}
