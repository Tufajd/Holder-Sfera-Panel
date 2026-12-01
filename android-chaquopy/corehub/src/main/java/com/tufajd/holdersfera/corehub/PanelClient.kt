package com.tufajd.holdersfera.corehub

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import org.json.JSONObject

object PanelClient {
    private const val AUTHORITY = "com.tufajd.holdersfera.panel"

    fun ping(context: Context): JSONObject {
        if (!HubSignatures.isMainInstalled(context)) {
            return JSONObject()
                .put("ok", false)
                .put("error", "panel_not_found")
        }
        if (HubSignatures.sha256(context, HubSignatures.MAIN_PACKAGE) != HubSignatures.MAIN_SHA256) {
            return JSONObject()
                .put("ok", false)
                .put("error", "panel_signature_mismatch")
        }
        return try {
            val result = context.contentResolver.call(
                Uri.parse("content://$AUTHORITY"),
                "ping",
                null,
                null,
            )
            val raw = result?.getString("json")
                ?: return JSONObject().put("ok", false).put("error", "empty_response")
            JSONObject(raw)
        } catch (error: Exception) {
            JSONObject()
                .put("ok", false)
                .put("error", error.message ?: "panel_unreachable")
        }
    }

    fun openPanel(context: Context): Boolean {
        val explicit = Intent().apply {
            component = ComponentName(
                HubSignatures.MAIN_PACKAGE,
                "${HubSignatures.MAIN_PACKAGE}.GateActivity",
            )
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        }
        return try {
            context.startActivity(explicit)
            true
        } catch (_: Exception) {
            val fallback = context.packageManager.getLaunchIntentForPackage(HubSignatures.MAIN_PACKAGE)
            if (fallback == null) {
                false
            } else {
                fallback.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                try {
                    context.startActivity(fallback)
                    true
                } catch (_: Exception) {
                    false
                }
            }
        }
    }
}
