package com.tufajd.holdersfera

import android.content.Context
import android.os.Environment
import android.util.Log
import java.io.File
import java.net.InetAddress
import java.net.URI
import java.net.URLDecoder
import java.security.SecureRandom

/** Описание поля `.env` для мастера первого запуска. */
data class EnvField(
    val key: String,
    val label: String,
    val hint: String,
    val section: String,
    val required: Boolean = false,
    val secret: Boolean = false,
    val numeric: Boolean = false,
    val placeholder: String = "",
    val auto: Boolean = false,
    val accepts: List<String> = emptyList(),
    val min: Int? = null,
    val max: Int? = null,
)

/** Мастер первого запуска: проверка, запись и миграция `Settings/.env`. */
object EnvSetup {
    const val PASSWORD_LENGTH = 36
    const val SECTION_REQUIRED = "Обязательные"
    const val SECTION_NET = "Сеть и доступ"
    const val SECTION_SYNC = "Синхронизация, бэкапы и TData"
    const val SECTION_LIMITS = "Лимиты и шифрование"
    const val SECTION_SYSTEM = "Служебные (APK задаёт сам)"

    private val BOOL_VALUES = listOf("1", "0", "true", "false", "yes", "no", "on", "off")
    private val TRUE_VALUES = setOf("1", "true", "yes", "on")
    private val LOOPBACK = setOf("127.0.0.1", "::1", "localhost")
    private val TUNNELS = setOf("cloudflare", "localtonet", "tailscale", "all")

    /** Поля, которые в `Settings/.env` хранятся зашифрованными (`enc:v1:…`). */
    val SECRET_KEYS = setOf(
        "HOLDER_PASSWORD", "TG_API_HASH", "HOLDER_TOKEN", "HOLDER_TG_BOT_TOKEN", "HOLDER_TG_BACKUP_KEY",
    )

    val FIELDS: List<EnvField> = listOf(
        EnvField(
            "HOLDER_PASSWORD", "Пароль хранилища",
            "Пароль шифрует базу, сессии и аватарки. Ровно 36 символов (0-9, a-f) — нажмите «Сгенерировать» " +
                "или введите свой. Сохраните его: без пароля данные не восстановить.",
            SECTION_REQUIRED, required = true, secret = true,
        ),
        EnvField(
            "TG_API_ID", "Telegram API ID",
            "my.telegram.org → API development tools → App api_id. Нужен именно свой ключ из личного кабинета, " +
                "число без пробелов (например 12345678). Случайные цифры Telegram отклонит при первом входе.",
            SECTION_REQUIRED, required = true, numeric = true, placeholder = "например 12345678",
        ),
        EnvField(
            "TG_API_HASH", "Telegram API Hash",
            "Там же: App api_hash, ровно 32 hex-символа (0-9, a-f). Случайная строка не подойдёт — " +
                "ключ выдаёт my.telegram.org.",
            SECTION_REQUIRED, required = true, placeholder = "например 0123456789abcdef0123456789abcdef",
        ),

        EnvField(
            "HOLDER_NET_MODE", "Режим сети",
            "direct — напрямую; socks5, mtproxy — прокси; tun0 — VPN-интерфейс Android; vpn — то же, что socks5.",
            SECTION_NET, accepts = listOf("direct", "socks5", "mtproxy", "tun0", "vpn"), placeholder = "direct",
        ),
        EnvField(
            "HOLDER_SOCKS5", "SOCKS5 прокси",
            "host:port; нужен при HOLDER_NET_MODE=socks5 или vpn. Если пусто — берётся 127.0.0.1:1080.",
            SECTION_NET, placeholder = "127.0.0.1:1080",
        ),
        EnvField(
            "HOLDER_MT_PROXY_URL", "MTProxy URL",
            "Ссылка tg://proxy?… или https://t.me/proxy?…; нужна при HOLDER_NET_MODE=mtproxy.",
            SECTION_NET,
        ),
        EnvField(
            "HOLDER_HOST", "Адрес панели",
            "Адрес прослушивания панели. В APK всегда 127.0.0.1 — только этот телефон.",
            SECTION_NET, auto = true, placeholder = "127.0.0.1",
        ),
        EnvField(
            "HOLDER_PORT", "Порт панели",
            "Порт локального сервера. В APK берётся из настроек приложения (по умолчанию 4433).",
            SECTION_NET, numeric = true, auto = true, min = 1, max = 65535, placeholder = "4433",
        ),
        EnvField(
            "ACCESS_MODE", "Режим доступа",
            "local — только это устройство; external — через туннель. В APK всегда local.",
            SECTION_NET, auto = true, accepts = listOf("local", "external"), placeholder = "local",
        ),
        EnvField(
            "AUTH_ENABLED", "Вход по токену",
            "1/true или 0/false. В APK всегда false — вход по токену не требуется.",
            SECTION_NET, auto = true, accepts = BOOL_VALUES, placeholder = "false",
        ),
        EnvField(
            "HOLDER_TOKEN_MODE", "Режим токена",
            "launch — новый токен на каждый запуск; fixed — постоянный HOLDER_TOKEN из строки ниже.",
            SECTION_NET, accepts = listOf("launch", "fixed"), placeholder = "launch",
        ),
        EnvField(
            "HOLDER_TOKEN", "Фиксированный токен панели",
            "Случайная строка; для внешнего доступа (ACCESS_MODE=external) не короче 20 символов. Нужен только при HOLDER_TOKEN_MODE=fixed.",
            SECTION_NET, secret = true,
        ),
        EnvField(
            "HOLDER_TUNNELS", "Туннели",
            "cloudflare, localtonet, tailscale или all — через запятую. В APK не используется.",
            SECTION_NET,
        ),
        EnvField(
            "HOLDER_ALLOWED_HOSTS", "Разрешённые Host",
            "Домены, *.домены или CIDR через запятую, без https://.",
            SECTION_NET,
        ),
        EnvField(
            "HOLDER_COOKIE_SECURE", "Secure-cookie", "auto, 1 или 0.", SECTION_NET,
            accepts = listOf("auto", "1", "0"), placeholder = "auto",
        ),
        EnvField(
            "TRUSTED_PROXIES", "Доверенные прокси",
            "IP или CIDR через запятую; по умолчанию 127.0.0.1,::1.", SECTION_NET,
            placeholder = "127.0.0.1,::1",
        ),

        EnvField(
            "HOLDER_SYNC_MINUTES", "Период синхронизации, мин",
            "0 — выключить автоматическую синхронизацию.", SECTION_SYNC, numeric = true,
            min = 0, placeholder = "30",
        ),
        EnvField(
            "HOLDER_SYNC_JITTER", "Разброс синхронизации, мин",
            "Не больше периода синхронизации.", SECTION_SYNC, numeric = true, min = 0, placeholder = "5",
        ),
        EnvField(
            "HOLDER_PROXY_CHECK_MINUTES", "Проверка прокси, мин",
            "0 — не проверять.", SECTION_SYNC, numeric = true, min = 0, placeholder = "0",
        ),
        EnvField(
            "HOLDER_BACKUP_HOURS", "Бэкап базы каждые, ч",
            "Как часто делать резервную копию базы, часов (минимум 1).",
            SECTION_SYNC, numeric = true, min = 1, placeholder = "12",
        ),
        EnvField(
            "HOLDER_BACKUP_KEEP", "Хранить бэкапов", "Сколько последних копий держать.",
            SECTION_SYNC, numeric = true, min = 1, placeholder = "7",
        ),
        EnvField(
            "HOLDER_LOG_KEEP_DAYS", "Хранить журнал, дней", "Сколько суток держать файловые журналы.",
            SECTION_SYNC, numeric = true, min = 1, placeholder = "7",
        ),
        EnvField(
            "HOLDER_UPLOAD_MB", "Лимит загрузки, МБ", "Предельный размер файла для отправки, 1–100.",
            SECTION_SYNC, numeric = true, min = 1, max = 100, placeholder = "20",
        ),
        EnvField(
            "HOLDER_TDATA_BACKUP", "Автобэкап TData",
            "1 — включён (нужны токен бота и chat id), 0 — выключен.",
            SECTION_SYNC, accepts = BOOL_VALUES, placeholder = "1",
        ),
        EnvField(
            "HOLDER_TDATA_FOLDER", "Папка TData", "Имя папки, по которому искать tdata.",
            SECTION_SYNC, placeholder = "tdata",
        ),
        EnvField(
            "HOLDER_TDATA_WORKERS", "Потоков разбора TData", "Сколько потоков разбирают архивы TData.",
            SECTION_SYNC, numeric = true, min = 1, placeholder = "12",
        ),
        EnvField(
            "HOLDER_TG_BOT_TOKEN", "Токен Telegram-бота",
            "Для автобэкапа TData: 123456789:AA…", SECTION_SYNC, secret = true,
        ),
        EnvField(
            "HOLDER_TG_CHAT_ID", "Chat ID получателя",
            "Числовой id чата (может быть отрицательным) или @канал.", SECTION_SYNC,
        ),
        EnvField(
            "HOLDER_TG_BACKUP_KEY", "Пароль шифрования архива",
            "Если пусто — архив шифруется паролем хранилища.", SECTION_SYNC, secret = true,
        ),

        EnvField(
            "HOLDER_IMPORT_MAX_MB", "Лимит импорта .session, МБ",
            "Предельный размер импортируемого .session.", SECTION_LIMITS, numeric = true, min = 1, placeholder = "10",
        ),
        EnvField(
            "HOLDER_IMPORT_TIMEOUT", "Таймаут импорта, сек",
            "Минимум 5.", SECTION_LIMITS, numeric = true, min = 5, placeholder = "30",
        ),
        EnvField(
            "HOLDER_IMPORT_CONNECT_TIMEOUT", "Таймаут подключения импорта, сек",
            "Минимум 3.", SECTION_LIMITS, numeric = true, min = 3, placeholder = "15",
        ),
        EnvField(
            "HOLDER_AVATAR_TIMEOUT", "Таймаут аватарок, сек",
            "Минимум 3.", SECTION_LIMITS, numeric = true, min = 3, placeholder = "10",
        ),
        EnvField(
            "HOLDER_TDATA_MAX_MB", "Лимит архива TData, МБ",
            "Предельный размер архива TData.", SECTION_LIMITS, numeric = true, min = 1, placeholder = "200",
        ),
        EnvField(
            "HOLDER_TDATA_TIMEOUT", "Таймаут TData, сек",
            "Минимум 10.", SECTION_LIMITS, numeric = true, min = 10, placeholder = "180",
        ),
        EnvField(
            "HOLDER_SCRYPT_N", "scrypt N",
            "Параметры шифрования хранилища. Меняйте только если понимаете; по умолчанию 32768.",
            SECTION_LIMITS, numeric = true, min = 1, placeholder = "32768",
        ),
        EnvField(
            "HOLDER_SCRYPT_R", "scrypt r", "По умолчанию 8.",
            SECTION_LIMITS, numeric = true, min = 1, placeholder = "8",
        ),
        EnvField(
            "HOLDER_SCRYPT_P", "scrypt p", "По умолчанию 1.",
            SECTION_LIMITS, numeric = true, min = 1, placeholder = "1",
        ),

        EnvField(
            "HOLDER_ROOT", "Корень данных", "Каталог данных приложения. В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_DB", "Файл базы", "Путь к holder.db. В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_BACKUPS_DIR", "Каталог бэкапов", "В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_SESSIONS_DIR", "Каталог сессий", "В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_LOG_DIR", "Каталог журналов", "В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_TMP_DIR", "Каталог tmp", "В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_IMPORTS_DIR", "Каталог импорта", "В APK задаётся автоматически.",
            SECTION_SYSTEM, auto = true,
        ),
        EnvField(
            "HOLDER_LOCAL_ONLY", "Локальный режим",
            "1 — только локальный режим APK (без входа по токену, туннелей, ботов и конвертеров). В APK всегда 1.",
            SECTION_SYSTEM, auto = true, accepts = BOOL_VALUES, placeholder = "1",
        ),
    )

    private const val LEGACY_ROOT = "/sdcard/holder"

    /** Путь к каноническому `.env`: `<dataRoot>/Settings/.env`. */
    fun envFile(root: File): File = File(File(root, "Settings"), ".env")

    private fun canonicalPath(file: File): String = try {
        file.canonicalPath
    } catch (_: Exception) {
        file.absolutePath
    }

    /** База этого корня: основной `Database/holder.db` или старая `database/holder.db`. */
    fun activeDatabase(root: File): File? {
        val primary = File(File(root, "Database"), "holder.db")
        if (primary.isFile) return primary
        val lower = File(File(root, "database"), "holder.db")
        if (lower.isFile) return lower
        return null
    }

    /** Старая база в `/sdcard/holder/database/holder.db` (для другого корня). */
    fun legacyDatabase(root: File): File? {
        val legacy = File(LEGACY_ROOT)
        if (canonicalPath(root) == canonicalPath(legacy)) return null
        val db = File(File(legacy, "database"), "holder.db")
        return db.takeIf { it.isFile }
    }

    fun legacyDatabaseExists(root: File): Boolean = legacyDatabase(root) != null

    /** Базу, пароль которой нужно проверить до записи `.env` и запуска: своя, затем старая. */
    fun databaseToVerify(root: File): File? = activeDatabase(root) ?: legacyDatabase(root)

    /** При существующей базе (своей или старой) пароль может быть прежней длины. */
    fun legacyPasswordAllowed(root: File): Boolean =
        activeDatabase(root) != null || legacyDatabaseExists(root)

    /** Случайный пароль хранилища: 36 hex-символов (18 байт из SecureRandom). */
    fun generatePassword(): String {
        val bytes = ByteArray(PASSWORD_LENGTH / 2)
        SecureRandom().nextBytes(bytes)
        val hex = "0123456789abcdef"
        val out = StringBuilder(PASSWORD_LENGTH)
        for (b in bytes) {
            val value = b.toInt() and 0xFF
            out.append(hex[value ushr 4]).append(hex[value and 0x0F])
        }
        return out.toString()
    }

    /** Существующий корень Holder по ключевым файлам и папкам; чужой скелет отбрасывается. */
    fun discoverRoot(current: File): File? {
        val seen = LinkedHashSet<String>()
        val candidates = ArrayList<File>()
        fun add(dir: File?) {
            if (dir == null) return
            val key = try {
                dir.canonicalPath
            } catch (_: Exception) {
                dir.absolutePath
            }
            if (seen.add(key)) candidates.add(dir)
        }
        add(current)
        add(File(Storage.DEFAULT_ROOT))
        val ext = try {
            Environment.getExternalStorageDirectory()
        } catch (_: Exception) {
            null
        }
        if (ext != null && ext.isDirectory) {
            add(File(ext, "Sfera Panel"))
            val level1 = try {
                ext.listFiles()
            } catch (_: Exception) {
                null
            } ?: emptyArray()
            for (a in level1) {
                if (!a.isDirectory || a.name.startsWith(".") || a.name == "Android") continue
                val hit1 = a.name.equals("Sfera Panel", ignoreCase = true) || hasHolderFiles(a)
                if (hit1) add(a)
            }
        }
        val valid = candidates.filter { looksLikeHolderRoot(it) }
        if (valid.isEmpty()) return null
        val currentKey = try {
            current.canonicalPath
        } catch (_: Exception) {
            current.absolutePath
        }
        valid.firstOrNull { dir ->
            val key = try {
                dir.canonicalPath
            } catch (_: Exception) {
                dir.absolutePath
            }
            key == currentKey
        }?.let { return it }
        return valid.maxByOrNull { rootStamp(it) }
    }

    private fun hasHolderFiles(dir: File): Boolean =
        envFile(dir).isFile || activeDatabase(dir) != null

    private fun rootStamp(dir: File): Long = listOfNotNull(
        dir,
        activeDatabase(dir),
        envFile(dir),
    ).maxOfOrNull { it.lastModified() } ?: 0L

    /** Наш ли корень данных: ключевые папки/база и свой `.env`, иначе чужой скелет. */
    fun looksLikeHolderRoot(dir: File): Boolean {
        if (!dir.isDirectory) return false
        val env = envFile(dir)
        val rootEnv = File(dir, ".env")
        val envExists = env.isFile
        val rootEnvExists = rootEnv.isFile
        if (envExists && !isOurEnv(env)) return false
        if (rootEnvExists && !isOurEnv(rootEnv)) return false
        val db = activeDatabase(dir) != null
        val keyDirs = listOf("Database", "Settings", "Files", ".runtime")
            .count { File(dir, it).isDirectory }
        if (envExists || db) return true
        return keyDirs >= 2
    }

    private fun isOurEnv(file: File): Boolean {
        val text = try {
            file.readText(Charsets.UTF_8)
        } catch (_: Exception) {
            return false
        }
        if (text.contains("Holder Sfera")) return true
        return text.lineSequence()
            .map { it.trim() }
            .filter { it.isNotEmpty() && !it.startsWith("#") && it.contains("=") }
            .map { it.substringBefore("=").trim() }
            .any { it.startsWith("HOLDER_") || it.startsWith("TG_") || it == "ACCESS_MODE" || it == "AUTH_ENABLED" }
    }

    /** Секреты в `Settings/.env`, которые не расшифровать: ключ Keystore утерян после очистки данных. */
    fun unreadableSecrets(root: File, context: Context): List<String> {
        val file = envFile(root)
        if (!file.isFile) return emptyList()
        val values = parse(file)
        return SECRET_KEYS.filter { key ->
            val raw = values[key]?.trim().orEmpty()
            raw.isNotEmpty() && Secrets.isEncrypted(raw) && Secrets.decrypt(context, raw) == null
        }
    }

    /** Пароль хранилища пуст или отсутствует в существующем `.env` (например, файл остался от старой версии). */
    fun missingPassword(root: File): Boolean {
        val file = envFile(root)
        if (!file.isFile) return true
        return parse(file)["HOLDER_PASSWORD"].orEmpty().trim().isEmpty()
    }

    /** Перенести `.env` из корня данных (старая раскладка того же корня) в `Settings/.env`. */
    fun migrate(root: File) {
        val target = envFile(root)
        if (target.isFile) return
        val src = File(root, ".env")
        if (!src.isFile) return
        try {
            target.parentFile?.mkdirs()
            src.copyTo(target, overwrite = false)
        } catch (_: Exception) {
        }
    }

    /** Разобрать `.env` так же, как это делает Python (`core.config.load_env`). */
    fun parse(file: File): Map<String, String> {
        if (!file.isFile) return emptyMap()
        val out = LinkedHashMap<String, String>()
        try {
            file.readLines(Charsets.UTF_8).forEach { raw ->
                val line = raw.trim()
                if (line.isEmpty() || line.startsWith("#") || !line.contains("=")) return@forEach
                val key = line.substringBefore("=").trim()
                var value = line.substringAfter("=").trim()
                if (value.startsWith("\"") || value.startsWith("'")) {
                    val quote = value[0]
                    val end = value.indexOf(quote, 1)
                    value = if (end > 0) value.substring(1, end) else value.substring(1)
                } else {
                    val comment = value.indexOf(" #")
                    if (comment >= 0) value = value.substring(0, comment)
                    value = value.trim().trim('"', '\'')
                }
                out[key] = value
            }
        } catch (_: Exception) {
        }
        return out
    }

    private fun mode(values: Map<String, String>, key: String = "HOLDER_NET_MODE", default: String = "direct"): String =
        values[key].orEmpty().trim().lowercase().ifEmpty { default }

    /** Текст ошибки для поля или `null`, если значение допустимо. */
    fun error(
        field: EnvField,
        raw: String,
        values: Map<String, String> = emptyMap(),
        legacyPassword: Boolean = false,
    ): String? {
        val value = raw.trim()
        val lower = value.lowercase()
        if (value.isEmpty()) {
            if (field.required) return "Обязательное поле — заполните"
            if (field.key == "HOLDER_MT_PROXY_URL" && mode(values) == "mtproxy") {
                return "Для HOLDER_NET_MODE=mtproxy укажите ссылку tg://proxy?… или https://t.me/proxy?…"
            }
            return null
        }
        if (field.accepts.isNotEmpty() && lower !in field.accepts) {
            return "Допустимо: ${field.accepts.joinToString(", ")}"
        }
        if (encodeEnvValue(value) == null) {
            return "Уберите часть кавычек: значение с пробелом и # не может содержать и \" и '"
        }
        if (field.numeric) {
            val number = value.toIntOrNull() ?: return "Нужно целое число"
            field.min?.let { if (number < it) return "Не меньше $it" }
            field.max?.let { if (number > it) return "Не больше $it" }
        }
        return when (field.key) {
            "HOLDER_PASSWORD" -> when {
                legacyPassword -> null
                value.length != PASSWORD_LENGTH ->
                    "Ровно $PASSWORD_LENGTH символов — нажмите «Сгенерировать»"
                else -> null
            }
            "TG_API_ID" -> when {
                value.toLongOrNull()?.let { it > 0 } != true -> "Только цифры, например 12345678"
                value == "12345678" -> "Это пример из подсказки — вставьте свой App api_id из my.telegram.org"
                else -> null
            }
            "TG_API_HASH" -> when {
                !Regex("^[0-9a-fA-F]{32}$").matches(value) ->
                    "Нужно 32 hex-символа (0-9, a-f) — App api_hash из my.telegram.org"
                lower == "0123456789abcdef0123456789abcdef" ->
                    "Это пример из подсказки — вставьте свой App api_hash из my.telegram.org"
                else -> null
            }
            "HOLDER_HOST" -> hostError(value, values)
            "HOLDER_SOCKS5" -> socks5Error(value)
            "HOLDER_MT_PROXY_URL" -> mtProxyError(value)
            "HOLDER_ALLOWED_HOSTS" -> allowedHostsError(value)
            "HOLDER_TUNNELS" -> tunnelsError(value)
            "TRUSTED_PROXIES" -> proxiesError(value)
            "HOLDER_TG_CHAT_ID" -> {
                if (!Regex("^-?\\d+$").matches(value) && !Regex("^@[A-Za-z0-9_]{3,}$").matches(value)) {
                    "Числовой id чата или @канал"
                } else null
            }
            "HOLDER_TG_BOT_TOKEN" -> {
                if (!Regex("^\\d+:[A-Za-z0-9_-]+$").matches(value)) "Формат: 123456789:AA…" else null
            }
            "AUTH_ENABLED" -> {
                val access = values["ACCESS_MODE"].orEmpty().trim().lowercase()
                if (access == "external" && lower !in TRUE_VALUES) {
                    "При ACCESS_MODE=external вход по токену обязателен (true)"
                } else null
            }
            "HOLDER_TOKEN" -> {
                val access = values["ACCESS_MODE"].orEmpty().trim().lowercase()
                if (access == "external" && mode(values, "HOLDER_TOKEN_MODE", "launch") == "fixed" &&
                    (value.length < 20 || lower.startsWith("change-me"))
                ) {
                    "Для внешнего доступа случайная строка не короче 20 символов"
                } else null
            }
            "HOLDER_SYNC_JITTER" -> {
                val minutes = values["HOLDER_SYNC_MINUTES"].orEmpty().trim().toIntOrNull()
                val jitter = value.toIntOrNull()
                if (minutes != null && minutes > 0 && jitter != null && jitter > minutes) {
                    "Не больше HOLDER_SYNC_MINUTES ($minutes)"
                } else null
            }
            else -> null
        }
    }

    private fun hostError(value: String, values: Map<String, String>): String? {
        if (!Regex("^[A-Za-z0-9._:-]{1,253}$").matches(value)) return "Некорректный адрес"
        if (value.contains("::")) {
            if (!validIpOrCidr(value)) return "Некорректный IPv6-адрес"
        } else if (value.contains(":")) {
            return "Некорректный адрес"
        }
        val wildcard = value == "0.0.0.0" || value == "::"
        val hasHosts = values["HOLDER_TUNNELS"].orEmpty().isNotBlank() ||
            values["HOLDER_ALLOWED_HOSTS"].orEmpty().isNotBlank()
        if (!wildcard && value !in LOOPBACK && !hasHosts) {
            return "Панель слушает только loopback; задайте HOLDER_TUNNELS или HOLDER_ALLOWED_HOSTS"
        }
        return null
    }

    private fun socks5Error(raw: String): String? {
        val value = raw.trim().removePrefix("socks5://")
        val idx = value.lastIndexOf(':')
        if (idx <= 0 || idx == value.length - 1) return "Формат host:port, например 127.0.0.1:1080"
        val host = value.substring(0, idx)
        val portRaw = value.substring(idx + 1)
        if (host.isBlank() || host.any { it.isWhitespace() }) return "Формат host:port, например 127.0.0.1:1080"
        val port = portRaw.toIntOrNull() ?: return "Порт должен быть числом"
        if (port !in 1..65535) return "Порт от 1 до 65535"
        return null
    }

    private fun mtProxyError(raw: String): String? {
        var url = raw.trim()
        if (url.startsWith("tg://")) url = "https://" + url.removePrefix("tg://")
        val uri = try {
            URI(url)
        } catch (_: Exception) {
            return "Некорректная ссылка"
        }
        if (uri.scheme != "https" && uri.scheme != "http") {
            return "Ссылка должна начинаться с tg://proxy или https://t.me/proxy"
        }
        val query = uri.rawQuery ?: return "В ссылке нет параметров"
        val params = LinkedHashMap<String, String>()
        for (part in query.split("&")) {
            val i = part.indexOf('=')
            if (i <= 0) continue
            val key = try {
                URLDecoder.decode(part.substring(0, i), "UTF-8")
            } catch (_: Exception) {
                return "Некорректная ссылка"
            }
            val value = try {
                URLDecoder.decode(part.substring(i + 1), "UTF-8")
            } catch (_: Exception) {
                return "Некорректная ссылка"
            }
            if (key !in params) params[key] = value
        }
        if (params["server"].orEmpty().isBlank()) return "В ссылке нет server"
        val port = params["port"].orEmpty().trim().toIntOrNull()
        if (port == null || port !in 1..65535) return "В ссылке нет корректного port"
        val secret = params["secret"].orEmpty().trim().lowercase()
        if (secret.isEmpty()) return "В ссылке нет secret"
        if (secret.startsWith("ee")) return "FakeTLS-секрет (ee) не поддерживается — нужен dd или socks5"
        val hex = if (secret.startsWith("dd")) secret.substring(2) else secret
        if (!Regex("^[0-9a-f]{32}$").matches(hex)) return "secret должен быть 32 hex-символа"
        return null
    }

    private fun allowedHostsError(raw: String): String? {
        for (part in raw.split(",")) {
            val entry = part.trim().lowercase()
            if (entry.isEmpty()) continue
            if ("://" in entry) return "Без https:// — только домен или адрес"
            if (entry.any { it.isWhitespace() }) return "Пробелы недопустимы: «$entry»"
            if ("/" in entry && !validIpOrCidr(entry)) return "Некорректная сеть CIDR: «$entry»"
        }
        return null
    }

    private fun tunnelsError(raw: String): String? {
        val bad = raw.split(",", ";").map { it.trim().lowercase() }.filter { it.isNotEmpty() }
            .firstOrNull { it !in TUNNELS }
        return if (bad != null) "Неизвестный туннель: $bad (есть cloudflare, localtonet, tailscale, all)" else null
    }

    private fun proxiesError(raw: String): String? {
        val bad = raw.split(",").map { it.trim() }.filter { it.isNotEmpty() }.firstOrNull { !validIpOrCidr(it) }
        return if (bad != null) "IP или CIDR через запятую: неверно «$bad»" else null
    }

    private fun validIpOrCidr(raw: String): Boolean {
        val entry = raw.trim()
        if (entry.isEmpty()) return false
        val slash = entry.indexOf('/')
        val ipPart = if (slash >= 0) entry.substring(0, slash) else entry
        val prefixPart = if (slash >= 0) entry.substring(slash + 1) else null
        val ipv6: Boolean
        if (Regex("^\\d{1,3}(\\.\\d{1,3}){3}$").matches(ipPart)) {
            if (ipPart.split('.').any { (it.toIntOrNull() ?: 256) !in 0..255 }) return false
            ipv6 = false
        } else if (ipPart.contains(':')) {
            if (!Regex("^[0-9a-fA-F:.]+$").matches(ipPart)) return false
            if (runCatching { InetAddress.getByName(ipPart) }.isFailure) return false
            ipv6 = true
        } else {
            return false
        }
        if (prefixPart != null) {
            val prefix = prefixPart.toIntOrNull() ?: return false
            if (prefix !in 0..(if (ipv6) 128 else 32)) return false
        }
        return true
    }

    /** Ошибки по всем полям: ключ поля → текст. */
    fun errors(values: Map<String, String>, legacyPassword: Boolean = false): Map<String, String> {
        val out = LinkedHashMap<String, String>()
        for (field in FIELDS) {
            val message = error(field, values[field.key] ?: "", values, legacyPassword)
            if (message != null) out[field.key] = message
        }
        return out
    }

    /** Все обязательные поля заполнены и проходят проверку. */
    fun isComplete(values: Map<String, String>): Boolean =
        FIELDS.filter { it.required }.all { error(it, values[it.key] ?: "", values) == null }

    /** Есть ли уже база в корне: тогда пароль может быть прежним, не обязательно 36 символов. */
    fun hasDatabase(root: File): Boolean = activeDatabase(root) != null

    /** Удалить базу и связанные с ней данные при сбросе из мастера. */
    fun resetDatabase(root: File): Boolean {
        var ok = true
        val dirs = LinkedHashSet<File>()
        dirs.add(File(root, "Database"))
        dirs.add(File(root, "database"))
        dirs.add(File(File(LEGACY_ROOT), "database"))
        for (dir in dirs) {
            if (dir.exists() && !deleteRecursive(dir)) ok = false
        }
        val legacyEnv = File(LEGACY_ROOT, ".env")
        if (legacyEnv.isFile && !legacyEnv.delete()) ok = false
        return ok
    }

    private fun deleteRecursive(node: File): Boolean {
        if (node.isDirectory) {
            node.listFiles()?.forEach { kid -> if (!deleteRecursive(kid)) return false }
        }
        return !node.exists() || node.delete()
    }

    /** Записать полный `.env` в `Settings/.env`; пустые необязательные поля остаются `KEY=`.
     *  Секретные поля при наличии контекста шифруются ключом Android Keystore. */
    fun write(root: File, values: Map<String, String>, context: Context? = null): Boolean {
        if (errors(values, legacyPassword = legacyPasswordAllowed(root)).isNotEmpty()) return false
        val target = envFile(root)
        return try {
            target.parentFile?.mkdirs()
            val sb = StringBuilder()
            sb.appendLine("# Holder Sfera 2.0.0-pre — настройки приложения")
            sb.appendLine("# Файл создан мастером первого запуска: $target")
            sb.appendLine("# Значение после «=»; пустое значение = настройка по умолчанию. После правки перезапустите приложение.")
            sb.appendLine("# Секретные поля хранятся зашифрованными (enc:v1:…); при ручной правке можно вписать открытый текст —")
            sb.appendLine("# приложение зашифрует его при следующем запуске.")
            var section = ""
            for (field in FIELDS) {
                if (field.section != section) {
                    section = field.section
                    sb.appendLine()
                    sb.appendLine("# --- $section ---")
                }
                if (field.hint.isNotEmpty()) sb.appendLine("# ${field.hint}")
                val raw = (values[field.key] ?: "").trim().replace(Regex("[\\r\\n]+"), " ")
                val value = if (context != null && field.key in SECRET_KEYS && raw.isNotEmpty()) {
                    Secrets.encrypt(context, raw) ?: raw
                } else {
                    raw
                }
                val encoded = encodeEnvValue(value) ?: return false
                sb.appendLine("${field.key}=$encoded")
            }
            writeAtomic(target, sb.toString())
        } catch (_: Exception) {
            false
        }
    }

    private fun writeAtomic(target: File, text: String): Boolean {
        val tmp = File(target.parentFile, ".env.tmp")
        tmp.writeText(text, Charsets.UTF_8)
        if (target.exists()) target.delete()
        return if (tmp.renameTo(target)) {
            true
        } else {
            target.writeText(text, Charsets.UTF_8)
            tmp.delete()
            true
        }
    }

    /**
     * Секреты для Python: расшифровать `enc:v1:` и вернуть как env-переменные.
     * Открытые значения из ручной правки заодно шифруются на месте.
     * Пустое значение в ответе означает «секрет не расшифрован» — Python покажет ошибку.
     */
    fun secretsForPython(root: File, context: Context): Map<String, String> {
        val file = envFile(root)
        if (!file.isFile) return emptyMap()
        val values = parse(file)
        val out = LinkedHashMap<String, String>()
        val replace = LinkedHashMap<String, String>()
        for (key in SECRET_KEYS) {
            val raw = values[key]?.trim().orEmpty()
            if (raw.isEmpty()) continue
            if (Secrets.isEncrypted(raw)) {
                val plain = Secrets.decrypt(context, raw)
                if (plain == null) {
                    Log.w("HolderSfera", "env secret $key is not decryptable; re-enter it in Settings/.env")
                    out[key] = ""
                } else {
                    out[key] = plain
                }
            } else {
                val enc = Secrets.encrypt(context, raw)
                out[key] = raw
                if (enc != null) replace[key] = enc
            }
        }
        if (replace.isNotEmpty()) {
            try {
                val lines = file.readLines(Charsets.UTF_8)
                val updated = ArrayList<String>(lines.size)
                for (line in lines) {
                    val trimmed = line.trim()
                    if (trimmed.isNotEmpty() && !trimmed.startsWith("#") && trimmed.contains("=")) {
                        val key = trimmed.substringBefore("=").trim()
                        val enc = replace[key]
                        if (enc != null) {
                            updated.add("$key=$enc")
                            continue
                        }
                    }
                    updated.add(line)
                }
                writeAtomic(file, updated.joinToString("\n") + "\n")
            } catch (e: Exception) {
                Log.w("HolderSfera", "env secret re-encrypt failed", e)
            }
        }
        return out
    }

    /** Записать значение так, чтобы Python `load_env` прочитал его без изменений; `null` — невозможно. */
    private fun encodeEnvValue(value: String): String? {
        if (value.isEmpty()) return ""
        val quoteEnds = value.first() in "\"'" || value.last() in "\"'"
        val hasComment = " #" in value
        if (!quoteEnds && !hasComment) return value
        val quote = if ('"' !in value) '"' else if ('\'' !in value) '\'' else return null
        return "$quote$value$quote"
    }
}
