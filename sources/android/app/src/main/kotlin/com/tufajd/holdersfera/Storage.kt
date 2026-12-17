package com.tufajd.holdersfera

import android.content.Context
import java.io.File

/**
 * Раскладка данных на общем хранилище: `Sfera Panel/Database` и `Sfera Panel/Files`.
 *
 * Оставляем всю структуру в одном месте, чтобы Kotlin и Python-ядро писали в одни каталоги.
 */
object Storage {
    const val DEFAULT_ROOT = "/sdcard/Sfera Panel"

    const val KIND_PANEL = "Panel"
    const val KIND_TDATA = "Accounts/tdata"
    const val KIND_TELETHON = "Accounts/telethon"
    const val KIND_LOGS = "Logs"
    const val KIND_DIAGNOSTICS = "Diagnostics"
    const val KIND_OTHER = "Other"

    fun root(context: Context?): File {
        val prefs = context?.getSharedPreferences(Backend.PREFS, Context.MODE_PRIVATE)
        val raw = prefs?.getString("data_root", DEFAULT_ROOT)?.trim().orEmpty()
        return File(raw.ifEmpty { DEFAULT_ROOT })
    }

    /** Каталог `Files/<kind>`; если общее хранилище недоступно — во внешней приватной папке приложения. */
    fun filesDir(context: Context?, kind: String): File {
        val safe = kind.split('/', '\\').filter { it.isNotBlank() && it != "." && it != ".." }.joinToString("/")
        val primary = File(File(root(context), "Files"), safe)
        if (ensureDir(primary)) return primary
        val ctx = context ?: return primary
        val base = ctx.getExternalFilesDir(null) ?: File(ctx.filesDir, "files")
        val fallback = File(File(base, "Files"), safe)
        fallback.mkdirs()
        return fallback
    }

    private fun ensureDir(dir: File): Boolean = try {
        dir.exists() || dir.mkdirs()
    } catch (_: Exception) {
        false
    }
}
