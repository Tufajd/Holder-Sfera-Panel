package com.tufajd.holdersfera

import android.app.Activity
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import java.io.File
import java.io.IOException

object HubInstaller {
    const val HUB_PACKAGE = Signatures.HUB_PACKAGE
    const val HUB_SHA256 = Signatures.HUB_SHA256
    const val ACTION_INSTALL_RESULT = "com.tufajd.holdersfera.COREHUB_INSTALL_RESULT"
    private const val ASSET = "corehub.apk"
    private const val CACHE_NAME = "corehub-install.apk"

    fun isInstalled(activity: Activity): Boolean {
        return try {
            activity.packageManager.getPackageInfo(HUB_PACKAGE, 0)
            true
        } catch (_: Exception) {
            false
        }
    }

    fun installedVersion(activity: Activity): String? {
        return try {
            activity.packageManager.getPackageInfo(HUB_PACKAGE, 0).versionName
        } catch (_: Exception) {
            null
        }
    }

    fun signatureOk(activity: Activity): Boolean {
        return Signatures.matches(Signatures.sha256(activity, HUB_PACKAGE), HUB_SHA256)
    }

    fun install(activity: Activity, resultAction: String) {
        val apk = copyEmbedded(activity)
        verifyApk(activity, apk)
        val installer = activity.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(
            PackageInstaller.SessionParams.MODE_FULL_INSTALL,
        )
        params.setInstallLocation(PackageInstaller.SessionParams.INSTALL_LOCATION_INTERNAL_ONLY)
        if (isInstalled(activity)) {
            params.setAppPackageName(HUB_PACKAGE)
        }
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            session.openWrite("corehub", 0, apk.length()).use { output ->
                apk.inputStream().use { input -> input.copyTo(output) }
                session.fsync(output)
            }
            val intent = Intent(resultAction).setPackage(activity.packageName)
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or mutableFlag()
            val pending = PendingIntent.getBroadcast(
                activity,
                sessionId,
                intent,
                flags,
            )
            session.commit(pending.intentSender)
        }
    }

    fun uninstall(activity: Activity) {
        try {
            activity.startActivity(
                Intent(Intent.ACTION_DELETE, Uri.parse("package:$HUB_PACKAGE")),
            )
        } catch (_: Exception) {
            openAppSettings(activity)
        }
    }

    fun openUnknownSources(activity: Activity) {
        val intent = Intent(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:${activity.packageName}"),
        )
        try {
            activity.startActivity(intent)
            return
        } catch (_: Exception) {
        }
        try {
            activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES))
            return
        } catch (_: Exception) {
        }
        openAppSettings(activity)
    }

    private fun openAppSettings(activity: Activity) {
        try {
            activity.startActivity(
                Intent(
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.parse("package:${activity.packageName}"),
                ),
            )
        } catch (_: Exception) {
        }
    }

    private fun copyEmbedded(activity: Activity): File {
        val target = File(activity.cacheDir, CACHE_NAME)
        try {
            activity.assets.open(ASSET).use { input ->
                target.outputStream().use { output -> input.copyTo(output) }
            }
        } catch (error: IOException) {
            target.delete()
            throw IOException("В APK нет встроенного ядра", error)
        }
        if (!target.isFile || target.length() == 0L) {
            throw IOException("Встроенное ядро пустое")
        }
        return target
    }

    private fun verifyApk(activity: Activity, apk: File) {
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            PackageManager.GET_SIGNING_CERTIFICATES
        } else {
            @Suppress("DEPRECATION")
            PackageManager.GET_SIGNATURES
        }
        val info = activity.packageManager.getPackageArchiveInfo(apk.absolutePath, flags)
            ?: throw SecurityException("Не удалось прочитать ядро")
        if (info.packageName != HUB_PACKAGE) {
            throw SecurityException("Неверный пакет ядра")
        }
        if (!Signatures.matches(Signatures.sha256(info), HUB_SHA256)) {
            throw SecurityException("Подпись встроенного ядра не совпадает")
        }
    }

    private fun mutableFlag(): Int {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_MUTABLE
        } else {
            0
        }
    }
}
