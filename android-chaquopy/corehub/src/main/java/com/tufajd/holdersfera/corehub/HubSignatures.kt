package com.tufajd.holdersfera.corehub

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import java.security.MessageDigest

object HubSignatures {
    const val MAIN_PACKAGE = "com.tufajd.holdersfera"
    const val MAIN_SHA256 = "d92e4ff506a107c333a368c826c1d2a3476617b4fc84c8ec1b15ed26b36fd6ab"

    fun sha256(context: Context, packageName: String): String? {
        return try {
            val pm = context.packageManager
            val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                pm.getPackageInfo(packageName, PackageManager.GET_SIGNING_CERTIFICATES)
            } else {
                @Suppress("DEPRECATION")
                pm.getPackageInfo(packageName, PackageManager.GET_SIGNATURES)
            }
            val signatures = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                info.signingInfo?.apkContentsSigners
            } else {
                @Suppress("DEPRECATION")
                info.signatures
            }
            signatures?.firstOrNull()?.let { digest(it.toByteArray()) }
        } catch (_: Exception) {
            null
        }
    }

    fun isMainInstalled(context: Context): Boolean {
        return try {
            context.packageManager.getPackageInfo(MAIN_PACKAGE, 0)
            true
        } catch (_: Exception) {
            false
        }
    }

    fun mainVersion(context: Context): String {
        return try {
            context.packageManager.getPackageInfo(MAIN_PACKAGE, 0).versionName ?: "unknown"
        } catch (_: Exception) {
            "unknown"
        }
    }

    fun isMainCaller(context: Context, uid: Int, callingPackage: String?): Boolean {
        if (uid == Process.myUid()) {
            return true
        }
        val pm = context.packageManager
        val packages = when {
            !callingPackage.isNullOrBlank() -> listOf(callingPackage)
            else -> pm.getPackagesForUid(uid)?.toList().orEmpty()
        }
        if (!packages.contains(MAIN_PACKAGE)) {
            return false
        }
        return sha256(context, MAIN_PACKAGE) == MAIN_SHA256
    }

    fun digest(bytes: ByteArray): String {
        val hash = MessageDigest.getInstance("SHA-256").digest(bytes)
        return hash.joinToString("") { "%02x".format(it) }
    }
}
