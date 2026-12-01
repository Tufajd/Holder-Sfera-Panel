package com.tufajd.holdersfera.corehub;

public final class NativeCore {

    private static boolean loaded;

    private NativeCore() {
    }

    private static synchronized boolean ensureLoaded() {
        if (loaded) {
            return true;
        }
        try {
            System.loadLibrary("opentele2_jni");
            loaded = true;
        } catch (Throwable ignored) {
            loaded = false;
        }
        return loaded;
    }

    public static boolean available() {
        return ensureLoaded();
    }

    public static String version() {
        if (!ensureLoaded()) {
            return "{\"ok\":false,\"error\":\"native core not loaded\"}";
        }
        try {
            return nativeVersion();
        } catch (Throwable error) {
            return "{\"ok\":false,\"error\":\"" + escape(error.getMessage()) + "\"}";
        }
    }

    public static String writeTdata(String request) {
        if (!ensureLoaded()) {
            return "{\"ok\":false,\"error\":\"native core not loaded\"}";
        }
        try {
            return nativeWriteTdata(request);
        } catch (Throwable error) {
            return "{\"ok\":false,\"error\":\"" + escape(error.getMessage()) + "\"}";
        }
    }

    public static String readTdata(String request) {
        if (!ensureLoaded()) {
            return "{\"ok\":false,\"error\":\"native core not loaded\"}";
        }
        try {
            return nativeReadTdata(request);
        } catch (Throwable error) {
            return "{\"ok\":false,\"error\":\"" + escape(error.getMessage()) + "\"}";
        }
    }

    private static String escape(String value) {
        if (value == null) {
            return "native error";
        }
        return value.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", " ");
    }

    private static native String nativeVersion();

    private static native String nativeWriteTdata(String request);

    private static native String nativeReadTdata(String request);
}
