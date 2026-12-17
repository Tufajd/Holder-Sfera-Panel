package com.tufajd.holdersfera

import org.json.JSONObject
import java.io.File
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * Родной помощник на Rust (holder-helper.exe): потоковый SHA-256, обход хранилища и
 * разбор .holder-архива. Если бинарника рядом нет, приложение работает на JVM-путях.
 */
object NativeHelper {
    private val exe: File? by lazy { locate() }

    val available: Boolean get() = exe != null

    private fun locate(): File? {
        System.getenv("HOLDER_HELPER")?.takeIf { it.isNotBlank() }?.let { env ->
            File(env).takeIf { it.isFile }?.let { return it }
        }
        val here = File(System.getProperty("user.dir") ?: ".")
        val candidates = listOfNotNull(
            File(here, "holder-helper.exe"),
            File(here, "native\\holder-helper.exe"),
            File(here, "rust\\target\\x86_64-pc-windows-gnu\\release\\holder-helper.exe"),
            File(here, "rust\\target\\release\\holder-helper.exe"),
            File(here, "..\\holder-helper.exe"),
            installRoot()?.let { File(it, "holder-helper.exe") },
        )
        return candidates.firstOrNull { it.isFile }
    }

    private fun run(vararg args: String): JSONObject? {
        val bin = exe ?: return null
        return runCatching {
            val p = ProcessBuilder(listOf(bin.absolutePath) + args).start()
            val out = p.inputStream.bufferedReader().readText()
            p.errorStream.use { it.readBytes() }
            if (!p.waitFor(60, TimeUnit.SECONDS) || p.exitValue() != 0) return null
            if (out.isBlank()) return null
            JSONObject(out.trim())
        }.getOrNull()
    }

    /** SHA-256 файла (hex) через Rust; null, если помощника нет. */
    fun hash(file: File): String? {
        val raw = run("hash", file.absolutePath) ?: return null
        return raw.optString("sha256").takeIf { it.isNotBlank() }
    }

    /** Быстрый подсчёт занятого места в хранилище. */
    fun usage(dir: File): StorageUsage? {
        val raw = run("du", dir.absolutePath) ?: return null
        return StorageUsage(raw.optLong("files"), raw.optLong("bytes"), raw.optLong("dirs"))
    }

    /** Количество записей в центральном каталоге архива .holder. */
    fun archiveEntries(file: File): Int? {
        val raw = run("zipinfo", file.absolutePath) ?: return null
        val n = raw.optInt("entries", -1)
        return if (n >= 0) n else null
    }
}

data class StorageUsage(val files: Long, val bytes: Long, val dirs: Long) {
    fun humanBytes(): String {
        if (bytes < 1024) return "$bytes Б"
        val units = listOf("КБ", "МБ", "ГБ")
        var value = bytes / 1024.0
        var unit = 0
        while (value >= 1024 && unit < units.lastIndex) {
            value /= 1024
            unit++
        }
        return String.format(Locale.US, "%.1f %s", value, units[unit])
    }

    fun line(): String = "${files} файл(ов) · ${humanBytes()}"
}
