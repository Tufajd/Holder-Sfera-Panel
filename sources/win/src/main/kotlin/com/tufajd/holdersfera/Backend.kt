package com.tufajd.holdersfera

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.TimeUnit

enum class BootPhase { STORAGE, CORE, CONNECT, READY, FAILED }

/** Сеть «закрыта» из трея: синхронизация стоит, действия в сеть заблокированы. */
object NetGate {
    var halted by mutableStateOf(false)
}

/** Переход из трея в конкретный раздел уже открытого окна. */
object NavIntent {
    var pending by mutableStateOf<Screen?>(null)

    fun open(screen: Screen) {
        pending = screen
    }
}

/** Запуск встроенного Python-ядра и состояние загрузки хранилища. */
class AppRuntime {
    var phase by mutableStateOf(BootPhase.STORAGE)
    var detail by mutableStateOf("")
    var error by mutableStateOf<String?>(null)
    var port by mutableStateOf(DEFAULT_PORT)
    var storageRoot by mutableStateOf(Storage.root())

    val ready: Boolean get() = phase == BootPhase.READY

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var process: Process? = null

    init {
        // Если окно закрыли аварийно, дочерний Python остаётся жить и держит базу.
        Runtime.getRuntime().addShutdownHook(Thread { stopProcess() })
    }

    /** Гасим ядро, оставшееся от прошлого запуска (иначе оно держит порт и базу). */
    private fun killStale() {
        val marker = File(Storage.ensure(), "tmp\\backend.pid")
        if (!marker.isFile) return
        val pid = marker.readText().trim().toLongOrNull() ?: return
        runCatching { ProcessHandle.of(pid).ifPresent { it.destroy() } }
        runCatching { marker.delete() }
    }

    companion object {
        const val DEFAULT_PORT = 4517
        private const val MAX_WAIT_SECONDS = 180
    }

    /** Каталог с Python-кодом панели (main.py, core/, web/). */
    private fun appDir(): File {
        System.getenv("HOLDER_APP_DIR")?.takeIf { it.isNotBlank() }?.let { return File(it) }
        installRoot()?.let { return File(it, "panel") }

        val here = File(System.getProperty("user.dir") ?: ".")
        val candidates = listOf(
            File(here, "app"),
            File(here, "panel"),
            File(here, ".."),
            File(here, "..\\..\\.."),
            File("Z:\\Holder-Sfera-Panel"),
        )
        return candidates.firstOrNull { File(it, "main.py").isFile } ?: here
    }

    private fun python(): List<String> {
        System.getenv("HOLDER_PYTHON")?.takeIf { it.isNotBlank() }?.let { return listOf(it) }

        val dir = appDir()
        val bundled = File(dir, "runtime\\python\\python.exe")
        if (bundled.isFile) return listOf(bundled.absolutePath)

        val venv = File(dir, ".venv\\Scripts\\python.exe")
        if (venv.isFile) return listOf(venv.absolutePath)

        return listOf("py", "-3")
    }

    private fun freePort(): Int {
        // Слушаем только петлю: иначе Windows показывает запрос брандмауэра при каждом старте.
        val loop = InetAddress.getByName("127.0.0.1")
        for (p in DEFAULT_PORT..DEFAULT_PORT + 24) {
            try {
                ServerSocket(p, 8, loop).use { return p }
            } catch (_: Exception) {
            }
        }
        return DEFAULT_PORT
    }

    fun start() {
        if (phase == BootPhase.READY || phase == BootPhase.CORE) return
        scope.launch { boot() }
    }

    private suspend fun boot() {
        val startedAt = System.currentTimeMillis()
        error = null
        phase = BootPhase.STORAGE
        detail = "Проверяем папку хранилища"
        val root = runCatching { Storage.ensure() }.getOrElse {
            fail("Не удалось создать папку хранилища: ${it.message}")
            return
        }
        storageRoot = root
        detail = root.absolutePath
        delay(220)

        phase = BootPhase.CORE
        detail = "Останавливаем прошлое ядро"
        killStale()
        delay(250)
        detail = "Запускаем ядро Python"
        port = freePort()
        Api.baseUrl = "http://127.0.0.1:$port"
        val dir = appDir()
        val log = File(root, "logs").also { it.mkdirs() }
        val out = File(log, "desktop-backend.out")
        val err = File(log, "desktop-backend.err")
        val cmd = python() + listOf("-u", "main.py")
        try {
            val pb = ProcessBuilder(cmd)
                .directory(dir)
                .redirectOutput(ProcessBuilder.Redirect.appendTo(out))
                .redirectError(ProcessBuilder.Redirect.appendTo(err))
            pb.environment().apply {
                put("HOLDER_BASE_DIR", dir.absolutePath)
                put("HOLDER_ROOT", root.absolutePath)
                put("HOLDER_HOST", "127.0.0.1")
                put("HOLDER_PORT", port.toString())
                put("HOLDER_LOCAL_ONLY", "1")
                put("ACCESS_MODE", "local")
                put("AUTH_ENABLED", "false")
                put("PYTHONUTF8", "1")
                put("PYTHONIOENCODING", "utf-8")
            }
            process = pb.start()
            runCatching { File(root, "tmp\\backend.pid").writeText(process!!.pid().toString()) }
        } catch (e: Exception) {
            fail("Не удалось запустить Python: ${e.message ?: e.javaClass.simpleName}")
            return
        }

        phase = BootPhase.CONNECT
        detail = "Ждём ответа сервера"
        val deadline = System.currentTimeMillis() + MAX_WAIT_SECONDS * 1000L
        var up = false
        while (System.currentTimeMillis() < deadline) {
            if (process?.isAlive == false) {
                fail("Ядро завершилось. Смотрите logs/desktop-backend.err в хранилище.")
                return
            }
            if (Api.health()) {
                up = true
                break
            }
            detail = "Ждём ответа сервера · 127.0.0.1:$port"
            delay(900)
        }
        if (!up) {
            fail("Сервер не ответил за $MAX_WAIT_SECONDS секунд.")
            return
        }

        detail = "Читаем хранилище"
        val boot = Api.get("/api/native/bootstrap")
        if (!boot.ok) {
            fail(boot.error ?: "Ядро не отдало данные хранилища")
            return
        }
        // Анимация загрузки хранилища должна успеть прочитаться, а не мигнуть.
        val spent = System.currentTimeMillis() - startedAt
        if (spent < 1100) delay(1100 - spent)
        phase = BootPhase.READY
        detail = ""
        NetGate.halted = false
    }

    private fun fail(message: String) {
        error = message
        phase = BootPhase.FAILED
        detail = message
    }

    fun retry() {
        phase = BootPhase.STORAGE
        start()
    }

    /** Перезапуск ядра после сбоя. */
    fun restart() {
        scope.launch {
            stopProcess()
            phase = BootPhase.STORAGE
            boot()
        }
    }

    /** Синхронизация по требованию из трея. */
    fun syncNow() {
        scope.launch {
            if (!ready || NetGate.halted) return@launch
            Api.postEmpty("/api/native/sync/run")
        }
    }

    /** Закрыть сеть целиком или вернуть её. */
    fun setNetwork(open: Boolean) {
        scope.launch {
            if (!ready) return@launch
            if (open) {
                Api.postForm("/api/native/sync/resume", mapOf("mode" to ""))
                NetGate.halted = false
            } else {
                Api.postEmpty("/api/native/sync/pause")
                NetGate.halted = true
            }
        }
    }

    fun stop() {
        scope.launch { stopProcess() }
        stopProcess()
    }

    private fun stopProcess() {
        val p = process ?: return
        process = null
        runCatching {
            p.destroy()
            if (!p.waitFor(5, TimeUnit.SECONDS)) {
                p.destroyForcibly()
                p.waitFor(5, TimeUnit.SECONDS)
            }
        }
    }
}

/** Сервисный JSON-хелпер для трея (без Compose-состояния). */
fun syncStateLabel(): String = if (NetGate.halted) "Сеть закрыта" else "Сеть открыта"

/** Корень собранного образа приложения (<exeDir>), если запуск не из исходников. */
internal fun installRoot(): File? = runCatching {
    val loc = File(AppRuntime::class.java.protectionDomain.codeSource.location.toURI())
    // <exeDir>/app/HolderSfera.jar → <exeDir>
    val root = loc.parentFile?.parentFile ?: return@runCatching null
    if (File(root, "panel\\main.py").isFile) root else null
}.getOrNull()

fun accountsCountLabel(ui: HolderUi): String = "Аккаунты"

internal fun JSONObject.safe(key: String): String = if (isNull(key)) "" else optString(key)
