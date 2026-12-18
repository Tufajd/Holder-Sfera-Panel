package com.tufajd.holdersfera

import android.Manifest
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.OpenableColumns
import android.provider.Settings
import android.util.Log
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import kotlinx.coroutines.runBlocking
import java.io.File
import java.io.FileOutputStream

class MainActivity : FragmentActivity() {
    private val serverReady = mutableStateOf(false)
    private val bootError = mutableStateOf<String?>(null)
    private val needsStorage = mutableStateOf(false)
    private val setupNeeded = mutableStateOf(false)
    private val setupInitial = mutableStateOf<Map<String, String>>(emptyMap())
    private val setupNotice = mutableStateOf<String?>(null)
    private val setupError = mutableStateOf<String?>(null)
    private val setupSubmitting = mutableStateOf(false)
    private val unlocked = mutableStateOf(true)
    private var started = false
    private var preparing = false
    private var checking = false
    private var prompting = false

    private val prefs by lazy { getSharedPreferences("holder", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        Api.init(applicationContext)
        HolderService.ensureChannels(this)
        if (prefs.getString("mode", "embedded") == "external") {
            prefs.edit().putString("mode", "embedded").apply()
        }
        val port = prefs.getInt("port", 4433).let { if (it in 1..65535) it else 4433 }
        Api.baseUrl = "http://127.0.0.1:$port"
        if (prefs.getBoolean("biometric_lock", false)) {
            unlocked.value = false
        }
        requestNotificationPermission()
        if (savedInstanceState == null) handleIncoming(intent)
        needsStorage.value = needsStorageAccess() && !hasStorageAccess()
        if (!needsStorage.value) prepareAndStart()
        setContent {
            val ui = remember { newUi(applicationContext) }
            when {
                !unlocked.value -> LockScreen(onUnlock = { checkLock() })
                needsStorage.value -> SplashScreen(
                    dataDir = dataDir(),
                    needsStorage = true,
                    error = null,
                    onGrantStorage = { requestStorage() },
                    onRetry = {},
                )
                setupNeeded.value -> SetupWizard(
                    root = dataDir(),
                    initial = setupInitial.value,
                    notice = setupNotice.value,
                    submitError = setupError.value,
                    submitting = setupSubmitting.value,
                    onDatabaseReset = {
                        setupError.value = null
                        setupNotice.value = null
                    },
                    onDone = { values -> submitSetup(values) },
                )
                !serverReady.value -> SplashScreen(
                    dataDir = dataDir(),
                    needsStorage = false,
                    error = bootError.value,
                    onGrantStorage = {},
                    onRetry = {
                        if (!checking) {
                            started = false
                            Backend.reset()
                            prepareAndStart()
                        }
                    },
                )
                else -> HolderApp(ui)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        if (needsStorage.value && hasStorageAccess()) {
            needsStorage.value = false
            prepareAndStart()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncoming(intent)
    }

    private fun dataDir(): String {
        val raw = prefs.getString("data_root", Backend.DEFAULT_DATA) ?: Backend.DEFAULT_DATA
        return raw.trim().ifEmpty { Backend.DEFAULT_DATA }
    }

    private fun needsStorageAccess(): Boolean {
        val dir = dataDir()
        return dir.startsWith("/sdcard") || dir.startsWith("/storage") || dir.startsWith("/mnt")
    }

    private fun hasStorageAccess(): Boolean {
        if (!needsStorageAccess()) return true
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Environment.isExternalStorageManager()
        } else {
            checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED
        }
    }

    private fun requestStorage() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                startActivity(
                    Intent(
                        Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                        Uri.parse("package:$packageName"),
                    ),
                )
            } catch (_: Exception) {
                try {
                    startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
                } catch (_: Exception) {
                    Toast.makeText(this, "Откройте настройки вручную: Доступ ко всем файлам", Toast.LENGTH_LONG).show()
                }
            }
        } else {
            requestPermissions(arrayOf(android.Manifest.permission.WRITE_EXTERNAL_STORAGE), 2001)
        }
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 3001)
        }
    }

    /** Найти существующий корень Holder на памяти (после очистки данных или смены пути), затем продолжить запуск. */
    private fun prepareAndStart() {
        if (started || serverReady.value || preparing) return
        val current = File(dataDir())
        preparing = true
        Thread({
            val found = try {
                EnvSetup.discoverRoot(current)
            } catch (_: Exception) {
                null
            }
            runOnUiThread {
                preparing = false
                if (isFinishing || isDestroyed) return@runOnUiThread
                if (found != null && found.absolutePath != current.absolutePath) {
                    prefs.edit().putString("data_root", found.absolutePath).apply()
                }
                prepareAndStartNow()
            }
        }, "holder-discover").start()
    }

    private fun prepareAndStartNow() {
        if (started || serverReady.value) return
        val root = File(dataDir())
        EnvSetup.migrate(root)
        val envFile = EnvSetup.envFile(root)
        val broken = EnvSetup.unreadableSecrets(root, applicationContext)
        val noEnv = !envFile.isFile
        val noPassword = !noEnv && EnvSetup.missingPassword(root)
        if (noEnv || broken.isNotEmpty() || noPassword) {
            showSetup(
                root, envFile,
                when {
                    broken.isNotEmpty() ->
                        "Секреты в Settings/.env зашифрованы ключом, которого больше нет (после очистки данных " +
                            "или переустановки приложения). Несекретные поля сохранены — введите секретные заново."
                    noPassword ->
                        "В Settings/.env не задан пароль хранилища. Заполните обязательные поля — " +
                            "остальные настройки из файла сохранены."
                    noEnv && (EnvSetup.hasDatabase(root) || EnvSetup.legacyDatabaseExists(root)) ->
                        "В $root уже есть база, но Settings/.env отсутствует. Введите пароль этой базы " +
                            "и ключи Telegram — остальные настройки подставятся по умолчанию."
                    else -> null
                },
            )
            return
        }
        if (checking) return
        checking = true
        val password = envPassword(root)
        Thread({
            val db = EnvSetup.databaseToVerify(root)
            val check = if (db != null) {
                Backend.verifyVaultPassword(applicationContext, db, password)
            } else {
                "missing"
            }
            runOnUiThread {
                checking = false
                if (isFinishing || isDestroyed) return@runOnUiThread
                when (check) {
                    "ok", "empty", "missing" -> {
                        setupNeeded.value = false
                        setupNotice.value = null
                        setupError.value = null
                        startBackend()
                    }
                    "mismatch" -> showSetup(
                        root, envFile,
                        "Введите прежний пароль хранилища или сбросьте базу и создайте новую. " +
                            "Настройки из Settings/.env сохранены.",
                        "Пароль в Settings/.env не подходит к существующей базе ${db?.absolutePath.orEmpty()}.",
                    )
                    else -> showSetup(
                        root, envFile,
                        "Проверьте доступ к файлу или сбросьте базу и создайте новую.",
                        "Не удалось проверить базу ${db?.absolutePath.orEmpty()}: ${check.removePrefix("error: ")}",
                    )
                }
            }
        }, "holder-vault-check").start()
    }

    private fun showSetup(
        root: File,
        envFile: File,
        notice: String?,
        error: String? = null,
    ) {
        setupInitial.value = buildSetupValues(root, envFile)
        setupNotice.value = notice
        setupError.value = error
        setupSubmitting.value = false
        setupNeeded.value = true
    }

    /** Пароль из `.env` в открытом виде: для проверки по существующей базе. */
    private fun envPassword(root: File): String {
        val raw = EnvSetup.parse(EnvSetup.envFile(root))["HOLDER_PASSWORD"].orEmpty().trim()
        if (raw.isEmpty()) return ""
        return if (Secrets.isEncrypted(raw)) Secrets.decrypt(applicationContext, raw).orEmpty() else raw
    }

    /** Проверить пароль по базе, записать `.env` и только тогда запускать сервер. */
    private fun submitSetup(values: Map<String, String>) {
        if (setupSubmitting.value) return
        setupSubmitting.value = true
        setupError.value = null
        val root = File(dataDir())
        val password = values["HOLDER_PASSWORD"].orEmpty().trim()
        Thread({
            val db = EnvSetup.databaseToVerify(root)
            val check = if (db != null) {
                Backend.verifyVaultPassword(applicationContext, db, password)
            } else {
                "missing"
            }
            var error: String? = null
            var written = false
            when (check) {
                "ok", "empty", "missing" -> {
                    written = EnvSetup.write(root, values, applicationContext)
                    if (!written) {
                        error = "Не удалось записать ${EnvSetup.envFile(root).absolutePath}"
                    }
                }
                "mismatch" -> error =
                    "Пароль не подходит к существующей базе ${db?.absolutePath.orEmpty()}. " +
                        "Введите прежний пароль хранилища или сбросьте базу."
                else -> error =
                    "Не удалось проверить базу ${db?.absolutePath.orEmpty()}: ${check.removePrefix("error: ")}. " +
                        "Проверьте доступ к файлу или сбросьте базу."
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                setupSubmitting.value = false
                if (written) {
                    setupNeeded.value = false
                    setupNotice.value = null
                    setupError.value = null
                    bootError.value = null
                    started = false
                    Backend.reset()
                    startBackend()
                } else {
                    setupError.value = error ?: "Не удалось сохранить настройки"
                }
            }
        }, "holder-setup-submit").start()
    }

    /** Значения для мастера: служебные пути APK, затем существующий `.env` с расшифрованными секретами. */
    private fun buildSetupValues(root: File, envFile: File): Map<String, String> {
        val merged = LinkedHashMap<String, String>(defaultEnvValues(root))
        if (envFile.isFile) {
            merged.putAll(EnvSetup.parse(envFile))
        }
        for (key in EnvSetup.SECRET_KEYS) {
            val raw = merged[key]?.trim().orEmpty()
            if (raw.isEmpty() || !Secrets.isEncrypted(raw)) continue
            val plain = Secrets.decrypt(applicationContext, raw)
            if (plain != null) merged[key] = plain else merged.remove(key)
        }
        return merged
    }

    /** Значения по умолчанию для мастера: служебные пути и параметры APK уже заполнены. */
    private fun defaultEnvValues(root: File): Map<String, String> {
        val port = prefs.getInt("port", 4433).let { if (it in 1..65535) it else 4433 }
        return mapOf(
            "HOLDER_ROOT" to root.absolutePath,
            "HOLDER_DB" to File(root, "Database/holder.db").absolutePath,
            "HOLDER_BACKUPS_DIR" to File(root, "Database/backups").absolutePath,
            "HOLDER_SESSIONS_DIR" to File(root, "Database/sessions").absolutePath,
            "HOLDER_LOG_DIR" to File(root, ".runtime/logs").absolutePath,
            "HOLDER_TMP_DIR" to File(root, ".runtime/tmp").absolutePath,
            "HOLDER_IMPORTS_DIR" to File(root, ".runtime/imports").absolutePath,
            "HOLDER_HOST" to "127.0.0.1",
            "HOLDER_PORT" to port.toString(),
            "ACCESS_MODE" to "local",
            "AUTH_ENABLED" to "false",
            "HOLDER_LOCAL_ONLY" to "1",
            "HOLDER_NET_MODE" to "direct",
            "TRUSTED_PROXIES" to "127.0.0.1,::1",
            "HOLDER_TOKEN_MODE" to "launch",
            "HOLDER_COOKIE_SECURE" to "auto",
            "HOLDER_SYNC_MINUTES" to "30",
            "HOLDER_SYNC_JITTER" to "5",
            "HOLDER_PROXY_CHECK_MINUTES" to "0",
            "HOLDER_BACKUP_HOURS" to "12",
            "HOLDER_BACKUP_KEEP" to "7",
            "HOLDER_LOG_KEEP_DAYS" to "7",
            "HOLDER_UPLOAD_MB" to "20",
            "HOLDER_TDATA_BACKUP" to "1",
            "HOLDER_TDATA_FOLDER" to "tdata",
            "HOLDER_TDATA_WORKERS" to "12",
            "HOLDER_IMPORT_MAX_MB" to "10",
            "HOLDER_IMPORT_TIMEOUT" to "30",
            "HOLDER_IMPORT_CONNECT_TIMEOUT" to "15",
            "HOLDER_AVATAR_TIMEOUT" to "10",
            "HOLDER_TDATA_MAX_MB" to "200",
            "HOLDER_TDATA_TIMEOUT" to "180",
            "HOLDER_SCRYPT_N" to "32768",
            "HOLDER_SCRYPT_R" to "8",
            "HOLDER_SCRYPT_P" to "1",
        )
    }

    private fun startBackend() {
        if (started) return
        started = true
        bootError.value = null
        val bootFile = File(dataDir(), ".runtime/logs/boot-error.txt")
        bootFile.delete()
        HolderService.start(this)
        Thread({
            var bootText = ""
            try {
                Backend.ensureStarted(applicationContext)
                var up = false
                val deadline = System.currentTimeMillis() + 60_000
                while (System.currentTimeMillis() < deadline) {
                    if (bootFile.isFile) {
                        bootText = try {
                            bootFile.readText().trim()
                        } catch (_: Exception) {
                            ""
                        }
                        if (bootText.isNotEmpty()) break
                    }
                    if (runBlocking { Api.health() }) {
                        up = true
                        break
                    }
                    try {
                        Thread.sleep(400)
                    } catch (_: InterruptedException) {
                        break
                    }
                }
                runOnUiThread {
                    if (up) {
                        serverReady.value = true
                    } else {
                        started = false
                        Backend.reset()
                        val text = if (bootText.isNotBlank()) {
                            bootText.takeLast(700)
                        } else {
                            "Сервер не ответил за 60 секунд. Проверьте ${dataDir()}/Settings/.env и логи (logcat: HolderSfera)."
                        }
                        if (isVaultBootError(bootText)) {
                            showVaultSetupError()
                        } else {
                            bootError.value = text
                        }
                    }
                }
            } catch (t: Throwable) {
                Log.e("HolderSfera", "start failed", t)
                val message = t.message ?: t.javaClass.simpleName
                runOnUiThread {
                    started = false
                    Backend.reset()
                    if (isVaultBootError(message)) {
                        showVaultSetupError()
                    } else {
                        bootError.value = "Ошибка запуска: $message"
                    }
                }
            }
        }, "holder-start").start()
    }

    /** Вернуть мастер первого запуска при отказе хранилища (код 3), а не крутить повтор. */
    private fun showVaultSetupError() {
        val root = File(dataDir())
        showSetup(
            root, EnvSetup.envFile(root),
            "Введите прежний пароль хранилища или сбросьте базу и создайте новую. " +
                "Настройки из Settings/.env сохранены.",
            "Сервер остановлен: не удалось открыть хранилище. Проверьте пароль в Settings/.env " +
                "или сбросьте базу и создайте новую.",
        )
        bootError.value = null
    }

    /** Код 3 ядра: неверный пароль хранилища или повреждённая база. */
    private fun isVaultBootError(text: String): Boolean =
        text.contains("код выхода 3") ||
            text.contains("не удалось открыть хранилище") ||
            text.contains("неверный пароль хранилища") ||
            text.contains("VaultError")

    private fun handleIncoming(intent: Intent?) {
        if (intent == null) return
        val uri: Uri = when (intent.action) {
            Intent.ACTION_SEND -> {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_STREAM)
            }
            Intent.ACTION_VIEW -> intent.data
            else -> null
        } ?: return
        val scheme = uri.scheme?.lowercase()
        if (scheme != "content" && scheme != "file") {
            Toast.makeText(this, "Поддерживаются только content:// и file://", Toast.LENGTH_LONG).show()
            return
        }
        Thread({
            var rawName = "import-${System.currentTimeMillis()}"
            var size = -1L
            try {
                contentResolver.query(
                    uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null,
                )?.use { c ->
                    if (c.moveToFirst()) {
                        val nameIndex = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (nameIndex >= 0) c.getString(nameIndex)?.let { rawName = it }
                        val sizeIndex = c.getColumnIndex(OpenableColumns.SIZE)
                        if (sizeIndex >= 0 && !c.isNull(sizeIndex)) size = c.getLong(sizeIndex)
                    }
                }
            } catch (_: Exception) {
            }
            val name = rawName.replace(Regex("[\\\\/:*?\"<>|\\x00-\\x1f]"), "_").trim()
                .ifBlank { "import-${System.currentTimeMillis()}" }
            val lower = name.lowercase()
            if (!lower.endsWith(".holder") && !lower.endsWith(".session") && !lower.endsWith(".zip") &&
                !lower.endsWith(".sqlite") && !lower.endsWith(".db") && !lower.endsWith(".tar.gz") &&
                !lower.endsWith(".tgz")
            ) {
                runOnUiThread {
                    Toast.makeText(
                        this, "Поддерживаются .holder, .session, .zip, .tar.gz, .sqlite, .db", Toast.LENGTH_LONG,
                    ).show()
                }
                return@Thread
            }
            if (size > MAX_INCOMING_BYTES) {
                runOnUiThread {
                    Toast.makeText(this, "Файл больше 200 МБ — импорт отклонён", Toast.LENGTH_LONG).show()
                }
                return@Thread
            }
            val sizeNote = if (size > 0) " (${size / 1024} КБ)" else ""
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                AlertDialog.Builder(this)
                    .setTitle("Импорт файла")
                    .setMessage("Сохранить «$name»$sizeNote в папку imports?")
                    .setPositiveButton("Сохранить") { _, _ -> copyIncoming(uri, name) }
                    .setNegativeButton("Отмена", null)
                    .show()
            }
        }, "holder-import-probe").start()
    }

    private fun copyIncoming(uri: Uri, name: String) {
        Thread({
            var out: File? = null
            try {
                val dir = File(dataDir(), ".runtime/imports")
                dir.mkdirs()
                out = uniqueFile(dir, name)
                var total = 0L
                contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(out).use { output ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            total += n
                            if (total > MAX_INCOMING_BYTES) {
                                throw IllegalStateException("файл больше 200 МБ — импорт отклонён")
                            }
                            output.write(buf, 0, n)
                        }
                    }
                } ?: throw IllegalStateException("не удалось прочитать файл")
                val saved = out.name
                runOnUiThread { Toast.makeText(this, "Добавлено в imports: $saved", Toast.LENGTH_LONG).show() }
            } catch (e: Exception) {
                out?.delete()
                runOnUiThread { Toast.makeText(this, "Импорт не удался: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }, "holder-import-copy").start()
    }

    private fun uniqueFile(dir: File, rawName: String): File {
        val safe = rawName.ifBlank { "import-${System.currentTimeMillis()}" }
        var out = File(dir, safe)
        if (!out.exists()) return out
        val dot = safe.lastIndexOf('.')
        val base = if (dot > 0) safe.substring(0, dot) else safe
        val ext = if (dot > 0) safe.substring(dot) else ""
        var i = 1
        while (out.exists()) {
            out = File(dir, "$base ($i)$ext")
            i++
        }
        return out
    }

    companion object {
        private const val MAX_INCOMING_BYTES = 200L * 1024 * 1024
    }

    private fun checkLock() {
        if (prompting || isFinishing) return
        val allowed = BiometricManager.Authenticators.BIOMETRIC_WEAK or BiometricManager.Authenticators.DEVICE_CREDENTIAL
        if (BiometricManager.from(this).canAuthenticate(allowed) != BiometricManager.BIOMETRIC_SUCCESS) {
            unlocked.value = true
            return
        }
        prompting = true
        val prompt = BiometricPrompt(
            this, ContextCompat.getMainExecutor(this),
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    prompting = false
                    unlocked.value = true
                }

                override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                    prompting = false
                }
            },
        )
        val info = BiometricPrompt.PromptInfo.Builder()
            .setTitle("Вход в Holder Sfera")
            .setSubtitle("Подтвердите личность")
            .setAllowedAuthenticators(allowed)
            .build()
        prompt.authenticate(info)
    }
}

@Composable
private fun SplashScreen(
    dataDir: String,
    needsStorage: Boolean,
    error: String?,
    onGrantStorage: () -> Unit,
    onRetry: () -> Unit,
) {
    val p = DARK_PALETTE
    Box(
        modifier = Modifier.fillMaxSize().background(
            Brush.verticalGradient(listOf(Color(0xFF0B0E14), Color(0xFF101522), Color(0xFF0B0E14))),
        ),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier.widthIn(max = 420.dp).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Image(
                painter = painterResource(R.drawable.logo), contentDescription = null,
                modifier = Modifier.size(64.dp).clip(RoundedCornerShape(16.dp)),
            )
            Text("Holder Sfera", style = TextStyle(fontSize = 26.sp, fontWeight = FontWeight.Bold, color = p.text))
            Text(
                "Локальный сервер и нативный интерфейс",
                style = TextStyle(fontSize = 13.5.sp, color = p.muted), textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(4.dp))
            when {
                needsStorage -> {
                    Text(
                        "Нужен доступ к памяти, чтобы читать данные в $dataDir. Выдайте «Доступ ко всем файлам» и вернитесь в приложение.",
                        style = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, color = p.text), textAlign = TextAlign.Center,
                    )
                    SplashButton("Разрешить доступ", onGrantStorage, primary = true)
                }
                error != null -> {
                    Text(
                        error, style = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, color = p.err), textAlign = TextAlign.Center,
                    )
                    SplashButton("Повторить", onRetry, primary = true)
                }
                else -> {
                    Text("Запуск Holder Sfera…", style = TextStyle(fontSize = 14.sp, color = p.muted))
                    androidx.compose.material3.CircularProgressIndicator(
                        color = p.accent, strokeWidth = 2.5.dp, modifier = Modifier.size(26.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun SplashButton(text: String, onClick: () -> Unit, primary: Boolean) {
    val p = DARK_PALETTE
    val shape = RoundedCornerShape(14.dp)
    Box(
        modifier = Modifier
            .clip(shape)
            .background(if (primary) p.accent else p.raise)
            .border(1.dp, if (primary) p.accent else p.line, shape)
            .clickable { onClick() }
            .padding(horizontal = 22.dp, vertical = 13.dp),
    ) {
        Text(text, style = TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = if (primary) p.onAccent else p.text))
    }
}

@Composable
private fun LockScreen(onUnlock: () -> Unit) {
    val p = DARK_PALETTE
    Box(
        modifier = Modifier.fillMaxSize().background(
            Brush.verticalGradient(listOf(Color(0xFF0B0E14), Color(0xFF101522), Color(0xFF0B0E14))),
        ),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier.widthIn(max = 380.dp).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Image(
                painter = painterResource(R.drawable.logo), contentDescription = null,
                modifier = Modifier.size(56.dp).clip(RoundedCornerShape(14.dp)),
            )
            Text("Holder Sfera заблокирован", style = TextStyle(fontSize = 20.sp, fontWeight = FontWeight.SemiBold, color = p.text))
            SplashButton("Разблокировать", onUnlock, primary = true)
        }
    }
}
