package com.tufajd.holdersfera.corehub

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.net.Uri
import android.os.Binder
import android.os.Bundle
import android.os.ParcelFileDescriptor
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException

class CoreProvider : ContentProvider() {

    override fun onCreate(): Boolean = true

    override fun call(method: String, arg: String?, extras: Bundle?): Bundle {
        verifyCaller()
        val context = context ?: throw SecurityException("no context")
        val raw = when (method) {
            "ping" -> ping(context)
            "catalog" -> catalog(context)
            "start" -> CoreJobs.start(context, extras?.getString("job").orEmpty())
            "status" -> CoreJobs.status(context, extras?.getString("id").orEmpty())
            "delete" -> CoreJobs.delete(context, extras?.getString("id").orEmpty())
            "cancel" -> JSONObject().put("ok", false).put("error", "cancel_not_supported").toString()
            else -> JSONObject().put("ok", false).put("error", "unknown_method").toString()
        }
        return Bundle().apply { putString("json", raw) }
    }

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        verifyCaller()
        val context = context ?: throw FileNotFoundException("no context")
        val parts = uri.pathSegments
        if (parts.size != 2) {
            throw FileNotFoundException("bad path")
        }
        val id = parts[1]
        return when (parts[0]) {
            "input" -> {
                val file = CoreJobs.inputFile(context, id)
                file.parentFile?.mkdirs()
                ParcelFileDescriptor.open(
                    file,
                    ParcelFileDescriptor.MODE_WRITE_ONLY
                        or ParcelFileDescriptor.MODE_CREATE
                        or ParcelFileDescriptor.MODE_TRUNCATE,
                )
            }
            "result" -> {
                val job = CoreJobs.job(context, id)
                    ?: throw FileNotFoundException("job not found")
                if (job.state != "done") {
                    throw FileNotFoundException("result not ready")
                }
                val file = CoreJobs.resultFile(context, id)
                if (!file.isFile) {
                    throw FileNotFoundException("result missing")
                }
                ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
            }
            else -> throw FileNotFoundException("bad path")
        }
    }

    override fun getType(uri: Uri): String = "application/zip"

    override fun query(
        uri: Uri,
        projection: Array<out String>?,
        selection: String?,
        selectionArgs: Array<out String>?,
        sortOrder: String?,
    ): Cursor? = null

    override fun insert(uri: Uri, values: ContentValues?): Uri? = null

    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = 0

    override fun update(
        uri: Uri,
        values: ContentValues?,
        selection: String?,
        selectionArgs: Array<out String>?,
    ): Int = 0

    private fun verifyCaller() {
        val context = context ?: throw SecurityException("no context")
        val uid = Binder.getCallingUid()
        if (!HubSignatures.isMainCaller(context, uid, callingPackage)) {
            throw SecurityException("caller is not the panel")
        }
    }

    private fun ping(context: android.content.Context): String {
        val mainSigOk = HubSignatures.isMainInstalled(context) &&
            HubSignatures.sha256(context, HubSignatures.MAIN_PACKAGE) == HubSignatures.MAIN_SHA256
        val core = JSONObject(NativeCore.version())
        return JSONObject()
            .put("ok", true)
            .put("api", 1)
            .put("hub_version", hubVersion(context))
            .put("main_sig_ok", mainSigOk)
            .put("core_available", NativeCore.available())
            .put("core_version", core.optString("version", "unknown"))
            .toString()
    }

    private fun catalog(context: android.content.Context): String {
        val core = JSONObject()
            .put("id", "opentele2")
            .put("name", "OpenTele2 Core")
            .put("version", JSONObject(NativeCore.version()).optString("version", "2.0.0"))
            .put("host", "hub")
            .put("available", NativeCore.available())
            .put("formats", JSONArray().put("tdata").put("telethon"))
        return JSONObject()
            .put("ok", true)
            .put("hub_version", hubVersion(context))
            .put("cores", JSONArray().put(core))
            .toString()
    }

    private fun hubVersion(context: android.content.Context): String {
        return try {
            context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "1.0.0"
        } catch (_: Exception) {
            "1.0.0"
        }
    }
}
