package com.tufajd.holdersfera

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.provider.OpenableColumns
import android.util.LruCache
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

class ApiResult(val ok: Boolean, val data: JSONObject, val error: String?) {
    fun str(key: String, def: String = ""): String = if (data.isNull(key)) def else data.optString(key, def)
    fun obj(key: String): JSONObject? = data.optJSONObject(key)
    fun arr(key: String): JSONArray = data.optJSONArray(key) ?: JSONArray()
    fun bool(key: String): Boolean = data.optBoolean(key, false)
    fun int(key: String): Int = data.optInt(key, 0)
    fun long(key: String): Long = data.optLong(key, 0L)
    fun notice(): String? = data.optString("notice").takeIf { it.isNotBlank() }
    fun warning(): String? = data.optString("warning").takeIf { it.isNotBlank() }
    fun errorOr(): String = error ?: data.optString("error").ifBlank { "Не удалось выполнить действие" }
}

fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }
fun JSONArray.strings(): List<String> = (0 until length()).mapNotNull { if (isNull(it)) null else optString(it) }

object Api {
    @Volatile var baseUrl: String = "http://127.0.0.1:4433"
    @Volatile private var localSecret: String = ""
    private var appContext: Context? = null
    // LRU по объёму памяти: старые аватары вытесняются, а не копятся до сотни полноразмерных.
    private val avatarCache = object : LruCache<String, Bitmap>(
        minOf(16 * 1024 * 1024, (Runtime.getRuntime().maxMemory() / 12L).toInt().coerceAtLeast(2 * 1024 * 1024)),
    ) {
        @Suppress("DEPRECATION")
        override fun sizeOf(key: String, value: Bitmap): Int = value.byteCount
    }

    fun init(context: Context) {
        appContext = context.applicationContext
        localSecret = Backend.localSecret(appContext)
    }

    private fun applyHeaders(conn: HttpURLConnection) {
        conn.setRequestProperty("X-Holder-Native", "1")
        if (localSecret.isNotBlank()) conn.setRequestProperty("X-Holder-Secret", localSecret)
    }

    private fun readAll(stream: java.io.InputStream?): ByteArray {
        if (stream == null) return ByteArray(0)
        return stream.use { input ->
            val out = ByteArrayOutputStream()
            val buf = ByteArray(16384)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                out.write(buf, 0, n)
            }
            out.toByteArray()
        }
    }

    private fun parseError(code: Int, text: String): String {
        return try {
            val o = JSONObject(text)
            val msg = o.optString("error").ifBlank { o.optString("message").ifBlank { o.optString("detail") } }
            if (msg.isNotBlank()) msg else "Ошибка $code"
        } catch (_: Exception) {
            text.take(200).ifBlank { "Ошибка $code" }
        }
    }

    private fun request(method: String, path: String, body: ByteArray?, contentType: String?): ApiResult {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(baseUrl + path).openConnection() as HttpURLConnection)
            conn.requestMethod = method
            conn.connectTimeout = 8000
            conn.readTimeout = 180000
            applyHeaders(conn)
            conn.setRequestProperty("Accept", "application/json")
            if (contentType != null) conn.setRequestProperty("Content-Type", contentType)
            if (body != null && method != "GET") {
                conn.doOutput = true
                conn.setFixedLengthStreamingMode(body.size)
                conn.outputStream.use { it.write(body) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = String(readAll(stream), Charsets.UTF_8)
            if (code in 200..299) {
                val obj = try {
                    if (text.isBlank()) JSONObject() else JSONObject(text)
                } catch (_: Exception) {
                    JSONObject().put("raw", text)
                }
                val okFlag = if (obj.has("ok")) obj.optBoolean("ok", true) else true
                if (okFlag) ApiResult(true, obj, null)
                else ApiResult(false, obj, obj.optString("error").ifBlank { "Ошибка операции" })
            } else {
                ApiResult(false, JSONObject(), parseError(code, text))
            }
        } catch (e: Exception) {
            ApiResult(false, JSONObject(), e.message ?: "Нет связи с локальным сервером")
        } finally {
            conn?.disconnect()
        }
    }

    suspend fun get(path: String): ApiResult = withContext(Dispatchers.IO) { request("GET", path, null, null) }

    suspend fun post(path: String, body: JSONObject? = null): ApiResult = withContext(Dispatchers.IO) {
        request("POST", path, (body ?: JSONObject()).toString().toByteArray(Charsets.UTF_8), "application/json")
    }

    suspend fun postEmpty(path: String): ApiResult = withContext(Dispatchers.IO) {
        request("POST", path, "{}".toByteArray(Charsets.UTF_8), "application/json")
    }

    private fun formBody(fields: Map<String, String>): ByteArray {
        val sb = StringBuilder()
        for ((key, value) in fields) {
            if (sb.isNotEmpty()) sb.append('&')
            sb.append(URLEncoder.encode(key, "UTF-8")).append('=').append(URLEncoder.encode(value, "UTF-8"))
        }
        return sb.toString().toByteArray(Charsets.UTF_8)
    }

    suspend fun postForm(path: String, fields: Map<String, String>): ApiResult = withContext(Dispatchers.IO) {
        request("POST", path, formBody(fields), "application/x-www-form-urlencoded; charset=utf-8")
    }

    suspend fun upload(path: String, fields: Map<String, String>, fileBytes: ByteArray?, fileName: String?, mime: String = "application/octet-stream"): ApiResult = withContext(Dispatchers.IO) {
        val boundary = "----HolderSfera" + System.nanoTime().toString(16)
        val out = ByteArrayOutputStream()
        fun writeText(text: String) = out.write(text.toByteArray(Charsets.UTF_8))
        for ((key, value) in fields) {
            writeText("--$boundary\r\n")
            writeText("Content-Disposition: form-data; name=\"${key.replace("\"", "")}\"\r\n\r\n")
            writeText(value)
            writeText("\r\n")
        }
        if (fileBytes != null && !fileName.isNullOrBlank()) {
            val safeName = fileName.replace("\"", "_").replace("\r", "").replace("\n", "")
            writeText("--$boundary\r\n")
            writeText("Content-Disposition: form-data; name=\"file\"; filename=\"$safeName\"\r\n")
            writeText("Content-Type: $mime\r\n\r\n")
            out.write(fileBytes)
            writeText("\r\n")
        }
        writeText("--$boundary--\r\n")
        request("POST", path, out.toByteArray(), "multipart/form-data; boundary=$boundary")
    }

    suspend fun health(): Boolean = withContext(Dispatchers.IO) {
        var conn: HttpURLConnection? = null
        try {
            conn = (URL("$baseUrl/healthz").openConnection() as HttpURLConnection)
            conn.connectTimeout = 1500
            conn.readTimeout = 1500
            applyHeaders(conn)
            conn.responseCode == 200
        } catch (_: Exception) {
            false
        } finally {
            conn?.disconnect()
        }
    }

    private fun decodeAvatar(bytes: ByteArray): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        val longest = maxOf(bounds.outWidth, bounds.outHeight)
        if (longest <= 0) return null
        // Аватары показываются до ~96dp: 256 px хватает с запасом для плотных экранов.
        var sample = 1
        while (longest / (sample * 2) >= 256) sample *= 2
        val opts = BitmapFactory.Options().apply { inSampleSize = sample }
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
    }

    suspend fun avatar(path: String): Bitmap? {
        if (path.isBlank()) return null
        avatarCache.get(path)?.let { return it }
        return withContext(Dispatchers.IO) {
            avatarCache.get(path)?.let { return@withContext it }
            var conn: HttpURLConnection? = null
            try {
                conn = (URL(baseUrl + path).openConnection() as HttpURLConnection)
                conn.connectTimeout = 5000
                conn.readTimeout = 15000
                applyHeaders(conn)
                if (conn.responseCode in 200..299) {
                    val bytes = readAll(conn.inputStream)
                    val bmp = decodeAvatar(bytes)
                    if (bmp != null) avatarCache.put(path, bmp)
                    bmp
                } else null
            } catch (_: Exception) {
                null
            } finally {
                conn?.disconnect()
            }
        }
    }

    private fun fileNameFrom(disposition: String?): String? {
        if (disposition.isNullOrBlank()) return null
        val m = Regex("filename\\*?=(?:UTF-8''|\"?)([^\";]+)", RegexOption.IGNORE_CASE).find(disposition) ?: return null
        return try {
            java.net.URLDecoder.decode(m.groupValues[1].trim(), "UTF-8")
        } catch (_: Exception) {
            m.groupValues[1].trim()
        }
    }

    suspend fun download(
        path: String,
        suggested: String? = null,
        method: String = "GET",
        kind: String = Storage.KIND_OTHER,
    ): DownloadOutcome = withContext(Dispatchers.IO) {
        var conn: HttpURLConnection? = null
        try {
            conn = (URL(baseUrl + path).openConnection() as HttpURLConnection)
            conn.requestMethod = method
            conn.connectTimeout = 8000
            conn.readTimeout = 180000
            applyHeaders(conn)
            if (method == "POST") {
                conn.doOutput = true
                conn.outputStream.use { it.write("{}".toByteArray()) }
            }
            val code = conn.responseCode
            if (code !in 200..299) {
                val text = String(readAll(conn.errorStream), Charsets.UTF_8)
                return@withContext DownloadOutcome(false, "", parseError(code, text))
            }
            // Ядро уже положило файл в Files/<тип>: отдаём путь, не плодя копию.
            val savedOnServer = conn.getHeaderField("X-Holder-Saved-Path")
            if (!savedOnServer.isNullOrBlank()) {
                val existing = File(savedOnServer)
                if (existing.isFile) return@withContext DownloadOutcome(true, existing.absolutePath, null)
            }
            val bytes = readAll(conn.inputStream)
            val name = sanitizeName(fileNameFrom(conn.getHeaderField("Content-Disposition")) ?: suggested ?: path.substringAfterLast('/'))
            val saved = saveToFiles(kind, name, bytes)
            DownloadOutcome(true, saved, null)
        } catch (e: Exception) {
            DownloadOutcome(false, "", e.message ?: "Не удалось скачать файл")
        } finally {
            conn?.disconnect()
        }
    }

    private fun sanitizeName(raw: String): String {
        val clean = raw.replace(Regex("[\\\\/:*?\"<>|]"), "_").trim()
        return clean.ifBlank { "holder-file" }
    }

    private fun saveToFiles(kind: String, name: String, bytes: ByteArray): String {
        val dir = Storage.filesDir(appContext, kind)
        if (!dir.exists()) dir.mkdirs()
        val file = uniqueFile(dir, name)
        FileOutputStream(file).use { it.write(bytes) }
        return file.absolutePath
    }

    private fun uniqueFile(dir: File, name: String): File {
        var out = File(dir, name)
        if (!out.exists()) return out
        val dot = name.lastIndexOf('.')
        val base = if (dot > 0) name.substring(0, dot) else name
        val ext = if (dot > 0) name.substring(dot) else ""
        var i = 1
        while (out.exists()) {
            out = File(dir, "$base ($i)$ext")
            i++
        }
        return out
    }
}

data class DownloadOutcome(val ok: Boolean, val path: String, val error: String?)

object Files {
    fun readBytes(context: Context, uri: Uri): ByteArray? = try {
        context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
    } catch (_: Exception) {
        null
    }

    fun displayName(context: Context, uri: Uri): String {
        var name: String? = null
        try {
            context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) name = c.getString(0)
            }
        } catch (_: Exception) {
        }
        return name ?: uri.lastPathSegment ?: "file"
    }
}

object Fmt {
    private fun parseUtc(raw: String): Date? {
        if (raw.isBlank()) return null
        val text = raw.trim().replace(" ", "T")
        return try {
            val f = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US)
            f.timeZone = TimeZone.getTimeZone("UTC")
            f.isLenient = false
            f.parse(text.take(19))
        } catch (_: Exception) {
            try {
                val f = SimpleDateFormat("yyyy-MM-dd'T'HH:mm", Locale.US)
                f.timeZone = TimeZone.getTimeZone("UTC")
                f.parse(text.take(16))
            } catch (_: Exception) {
                null
            }
        }
    }

    fun abs(raw: String): String {
        val d = parseUtc(raw) ?: return raw.ifBlank { "—" }
        val now = Date()
        val sameYear = SimpleDateFormat("yyyy", Locale.US).format(d) == SimpleDateFormat("yyyy", Locale.US).format(now)
        val f = SimpleDateFormat(if (sameYear) "dd.MM HH:mm" else "dd.MM.yyyy HH:mm", Locale.US)
        return f.format(d)
    }

    fun rel(raw: String): String {
        val d = parseUtc(raw) ?: return raw.ifBlank { "—" }
        val diff = ((System.currentTimeMillis() - d.time) / 1000L).coerceAtLeast(0)
        return when {
            diff < 60 -> "только что"
            diff < 3600 -> "${diff / 60} мин назад"
            diff < 86400 -> "${diff / 3600} ч назад"
            diff < 172800 -> "вчера"
            else -> {
                val sameYear = SimpleDateFormat("yyyy", Locale.US).format(d) == SimpleDateFormat("yyyy", Locale.US).format(Date())
                SimpleDateFormat(if (sameYear) "dd.MM" else "dd.MM.yyyy", Locale.US).format(d)
            }
        }
    }

    fun duration(seconds: Long): String {
        val total = seconds.coerceAtLeast(0)
        val hours = total / 3600
        val minutes = (total % 3600) / 60
        val secs = total % 60
        return when {
            hours > 0 -> if (minutes > 0) "$hours ч $minutes мин" else "$hours ч"
            minutes > 0 -> "$minutes мин"
            else -> "$secs с"
        }
    }
}
