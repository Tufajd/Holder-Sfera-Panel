package com.tufajd.holdersfera;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;

import java.security.MessageDigest;

final class Signatures {

    static final String MAIN_PACKAGE = "com.tufajd.holdersfera";
    static final String HUB_PACKAGE = "com.tufajd.holdersfera.corehub";
    static final String MAIN_SHA256 =
            "d92e4ff506a107c333a368c826c1d2a3476617b4fc84c8ec1b15ed26b36fd6ab";
    static final String HUB_SHA256 =
            "392cf074a26f4ac50099c62e90a896fae5c3228d249f4a892647ff69f80fe385";

    private Signatures() {
    }

    static String sha256(Context context, String packageName) {
        try {
            PackageManager pm = context.getPackageManager();
            PackageInfo info = packageInfo(pm, packageName);
            return info == null ? null : sha256(info);
        } catch (Exception ignored) {
            return null;
        }
    }

    static PackageInfo packageInfo(PackageManager pm, String packageName) throws Exception {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            return pm.getPackageInfo(packageName, PackageManager.GET_SIGNING_CERTIFICATES);
        }
        return pm.getPackageInfo(packageName, PackageManager.GET_SIGNATURES);
    }

    static String sha256(PackageInfo info) {
        try {
            android.content.pm.Signature[] signatures;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && info.signingInfo != null) {
                signatures = info.signingInfo.getApkContentsSigners();
            } else {
                signatures = info.signatures;
            }
            if (signatures == null || signatures.length == 0) {
                return null;
            }
            return sha256(signatures[0].toByteArray());
        } catch (Exception ignored) {
            return null;
        }
    }

    static String sha256(byte[] bytes) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(bytes);
            StringBuilder out = new StringBuilder(digest.length * 2);
            for (byte value : digest) {
                out.append(String.format("%02x", value));
            }
            return out.toString();
        } catch (Exception ignored) {
            return null;
        }
    }

    static boolean matches(String actual, String expected) {
        return actual != null && expected != null && actual.equalsIgnoreCase(expected);
    }
}
