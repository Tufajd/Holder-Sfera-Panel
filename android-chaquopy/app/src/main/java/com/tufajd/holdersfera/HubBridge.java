package com.tufajd.holdersfera;

import android.content.ContentResolver;
import android.content.Context;
import android.net.Uri;
import android.os.Bundle;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.UUID;

public final class HubBridge {

    private static final String AUTHORITY = "com.tufajd.holdersfera.corehub.provider";

    private HubBridge() {
    }

    public static String ping() {
        return call("ping", null);
    }

    public static String catalog() {
        return call("catalog", null);
    }

    public static String start(String jobJson) {
        Bundle extras = new Bundle();
        extras.putString("job", jobJson);
        return call("start", extras);
    }

    public static String status(String id) {
        Bundle extras = new Bundle();
        extras.putString("id", id);
        return call("status", extras);
    }

    public static String delete(String id) {
        Bundle extras = new Bundle();
        extras.putString("id", id);
        return call("delete", extras);
    }

    public static String pushInput(String sourcePath) {
        Context context = context();
        if (context == null) {
            return error("no_context");
        }
        String id = UUID.randomUUID().toString();
        File source = new File(sourcePath);
        if (!source.isFile()) {
            return error("source_missing");
        }
        Uri uri = Uri.parse("content://" + AUTHORITY + "/input/" + id);
        try (InputStream input = new FileInputStream(source);
             OutputStream output = context.getContentResolver().openOutputStream(uri)) {
            if (output == null) {
                return error("input_stream_unavailable");
            }
            byte[] buffer = new byte[65536];
            int read;
            while ((read = input.read(buffer)) > 0) {
                output.write(buffer, 0, read);
            }
            return "{\"ok\":true,\"id\":\"" + id + "\"}";
        } catch (Exception error) {
            return error(error.getMessage());
        }
    }

    public static String pullResult(String id, String destination) {
        Context context = context();
        if (context == null) {
            return error("no_context");
        }
        Uri uri = Uri.parse("content://" + AUTHORITY + "/result/" + id);
        File target = new File(destination);
        File parent = target.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            return error("destination_unavailable");
        }
        try (InputStream input = context.getContentResolver().openInputStream(uri);
             OutputStream output = new FileOutputStream(target)) {
            if (input == null) {
                return error("result_unavailable");
            }
            byte[] buffer = new byte[65536];
            int read;
            while ((read = input.read(buffer)) > 0) {
                output.write(buffer, 0, read);
            }
            return "{\"ok\":true,\"path\":\"" + escape(target.getAbsolutePath()) + "\"}";
        } catch (Exception error) {
            target.delete();
            return error(error.getMessage());
        }
    }

    private static String call(String method, Bundle extras) {
        Context context = context();
        if (context == null) {
            return error("no_context");
        }
        try {
            ContentResolver resolver = context.getContentResolver();
            Bundle result = resolver.call(Uri.parse("content://" + AUTHORITY), method, null, extras);
            if (result == null) {
                return error("empty_response");
            }
            String json = result.getString("json");
            return json == null ? error("empty_json") : json;
        } catch (Exception error) {
            return error(error.getMessage());
        }
    }

    private static Context context() {
        return HolderApplication.getContext();
    }

    private static String error(String message) {
        return "{\"ok\":false,\"error\":\"" + escape(message == null ? "unknown" : message) + "\"}";
    }

    private static String escape(String value) {
        return value.replace("\\", "\\\\")
                .replace("\"", "\\\"")
                .replace("\n", " ")
                .replace("\r", " ");
    }
}
