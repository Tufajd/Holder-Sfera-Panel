package com.tufajd.holdersfera

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean

private val GateInk = Color(0xFF030507)
private val GateCard = Color(0xFF0C111A)
private val GateLine = Color(0xFF202A3A)
private val GateAccent = Color(0xFF5B8CFF)
private val GateGood = Color(0xFF58D39B)
private val GateBad = Color(0xFFFF7373)
private val GateMuted = Color(0xFF8F98AA)

private enum class GateState {
    CHECKING,
    NEEDS_INSTALL,
    INSTALLING,
    READY,
    SIGNATURE_MISMATCH,
    ERROR,
}

class GateActivity : ComponentActivity() {
    private val state = mutableStateOf(GateState.CHECKING)
    private val message = mutableStateOf("Проверяем наличие ядра")
    private val detail = mutableStateOf("")
    private val busy = mutableStateOf(true)
    private val hubVersion = mutableStateOf("")
    private val verifying = AtomicBoolean(false)
    private var pending: Intent? = null
    private var opened = false
    private var receiverRegistered = false

    private val installReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent != null) {
                handleInstallResult(intent)
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        pending = intent
        registerInstallReceiver()
        setContent {
            GateTheme {
                GateScreen(
                    state = state.value,
                    message = message.value,
                    detail = detail.value,
                    busy = busy.value,
                    hubVersion = hubVersion.value,
                    onInstall = ::installHub,
                    onCheck = { checkInstalled(auto = false) },
                    onOpen = ::openPanel,
                    onUninstall = ::uninstallHub,
                    onSettings = { HubInstaller.openUnknownSources(this) },
                )
            }
        }
        checkInstalled(auto = true)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pending = intent
        opened = false
        if (state.value == GateState.READY) {
            openPanel()
        } else {
            checkInstalled(auto = true)
        }
    }

    override fun onResume() {
        super.onResume()
        if (state.value == GateState.INSTALLING || state.value == GateState.ERROR) {
            checkInstalled(auto = false)
        }
    }

    override fun onDestroy() {
        if (receiverRegistered) {
            try {
                unregisterReceiver(installReceiver)
            } catch (_: Exception) {
            }
            receiverRegistered = false
        }
        super.onDestroy()
    }

    private fun registerInstallReceiver() {
        val filter = IntentFilter(HubInstaller.ACTION_INSTALL_RESULT)
        ContextCompat.registerReceiver(
            this,
            installReceiver,
            filter,
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        receiverRegistered = true
    }

    private fun installHub() {
        if (busy.value) {
            return
        }
        busy.value = true
        state.value = GateState.INSTALLING
        message.value = "Подтвердите установку в системном окне"
        detail.value = "Ядро ставится отдельным приложением"
        try {
            HubInstaller.install(this, HubInstaller.ACTION_INSTALL_RESULT)
        } catch (error: SecurityException) {
            busy.value = false
            state.value = GateState.ERROR
            message.value = "Система не разрешила установку"
            detail.value = error.message ?: "Разрешите установку из этого источника"
        } catch (error: Exception) {
            busy.value = false
            state.value = GateState.ERROR
            message.value = "Не удалось установить ядро"
            detail.value = error.message ?: "Проверьте свободное место"
        }
    }

    private fun handleInstallResult(intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -1)
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                if (confirm == null) {
                    failInstall("Системное окно установки не открылось")
                } else {
                    try {
                        startActivity(confirm)
                    } catch (error: Exception) {
                        failInstall(error.message ?: "Не удалось открыть установщик")
                    }
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                state.value = GateState.CHECKING
                message.value = "Ядро установлено, проверяем связь"
                Handler(Looper.getMainLooper()).postDelayed({
                    checkInstalled(auto = true)
                }, 350)
            }
            else -> {
                val text = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
                failInstall(text ?: "Установка отменена")
            }
        }
    }

    private fun failInstall(text: String) {
        busy.value = false
        state.value = GateState.ERROR
        message.value = "Установка не завершена"
        detail.value = text
    }

    private fun checkInstalled(auto: Boolean) {
        if (verifying.getAndSet(true)) {
            return
        }
        busy.value = true
        state.value = GateState.CHECKING
        message.value = "Проверяем ядро"
        detail.value = ""
        Thread({
            try {
                if (!HubInstaller.isInstalled(this)) {
                    runOnUiThread {
                        state.value = GateState.NEEDS_INSTALL
                        message.value = "Для панели нужно отдельное ядро"
                        detail.value = "Оно установится как приложение Holder Core"
                        busy.value = false
                    }
                    return@Thread
                }
                if (!HubInstaller.signatureOk(this)) {
                    runOnUiThread {
                        state.value = GateState.SIGNATURE_MISMATCH
                        message.value = "Подпись ядра не совпадает"
                        detail.value = "Удалите старое ядро и установите заново"
                        busy.value = false
                    }
                    return@Thread
                }
                val json = JSONObject(HubBridge.ping())
                val ok = json.optBoolean("ok") && json.optBoolean("main_sig_ok", true)
                val api = json.optInt("api", 0)
                val core = json.optBoolean("core_available", false)
                val version = json.optString("hub_version", "")
                if (ok && api >= 1 && core) {
                    runOnUiThread {
                        state.value = GateState.READY
                        message.value = "Ядро на связи"
                        detail.value = "Версия ${version.ifBlank { "1.0.0" }}"
                        hubVersion.value = version
                        busy.value = false
                        if (auto) {
                            openPanelSoon()
                        }
                    }
                } else {
                    val error = if (ok && api >= 1 && !core) {
                        "core_unavailable"
                    } else {
                        json.optString("error", "hub_unreachable")
                    }
                    runOnUiThread {
                        state.value = GateState.ERROR
                        message.value = if (error == "core_unavailable") {
                            "Нативное ядро не загрузилось"
                        } else {
                            "Ядро не отвечает"
                        }
                        detail.value = friendlyError(error)
                        busy.value = false
                    }
                }
            } catch (error: Exception) {
                runOnUiThread {
                    state.value = GateState.ERROR
                    message.value = "Ошибка проверки ядра"
                    detail.value = error.message ?: "Повторите попытку"
                    busy.value = false
                }
            } finally {
                verifying.set(false)
            }
        }, "holder-gate").start()
    }

    private fun openPanelSoon() {
        Handler(Looper.getMainLooper()).postDelayed({ openPanel() }, 300)
    }

    private fun openPanel() {
        if (opened) {
            return
        }
        opened = true
        val target = Intent(this, MainActivity::class.java)
        target.addFlags(
            Intent.FLAG_ACTIVITY_NEW_TASK
                or Intent.FLAG_ACTIVITY_CLEAR_TOP
                or Intent.FLAG_ACTIVITY_SINGLE_TOP
                or Intent.FLAG_GRANT_READ_URI_PERMISSION,
        )
        val original = pending
        if (original != null) {
            when (original.action) {
                Intent.ACTION_SEND -> {
                    target.action = Intent.ACTION_SEND
                    target.type = original.type
                    @Suppress("DEPRECATION")
                    val stream = original.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
                    if (stream != null) {
                        target.putExtra(Intent.EXTRA_STREAM, stream)
                    }
                }
                Intent.ACTION_VIEW -> {
                    target.action = Intent.ACTION_VIEW
                    target.data = original.data
                    target.type = original.type
                }
            }
        }
        try {
            startActivity(target)
            finish()
        } catch (error: Exception) {
            opened = false
            state.value = GateState.ERROR
            message.value = "Не удалось открыть панель"
            detail.value = error.message ?: "Повторите запуск"
        }
    }

    private fun uninstallHub() {
        HubInstaller.uninstall(this)
    }

    private fun friendlyError(code: String): String {
        return when (code) {
            "no_context" -> "Панель не инициализирована"
            "empty_response" -> "Ядро вернуло пустой ответ"
            "empty_json" -> "Ядро вернуло пустой JSON"
            "panel_not_found" -> "Ядро не видит панель"
            "caller_not_allowed" -> "Панель не прошла проверку подписи"
            "core_unavailable" -> "Переустановите ядро или проверьте ABI устройства"
            else -> code
        }
    }
}

@Composable
private fun GateScreen(
    state: GateState,
    message: String,
    detail: String,
    busy: Boolean,
    hubVersion: String,
    onInstall: () -> Unit,
    onCheck: () -> Unit,
    onOpen: () -> Unit,
    onUninstall: () -> Unit,
    onSettings: () -> Unit,
) {
    Surface(color = GateInk, modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.verticalGradient(
                        listOf(Color(0xFF0B1324), GateInk, GateInk),
                    ),
                )
                .verticalScroll(rememberScrollState())
                .statusBarsPadding()
                .navigationBarsPadding()
                .padding(horizontal = 24.dp, vertical = 22.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(Modifier.size(18.dp))
            Image(
                painter = painterResource(R.mipmap.ic_launcher_foreground),
                contentDescription = null,
                modifier = Modifier
                    .size(96.dp)
                    .clip(RoundedCornerShape(26.dp)),
            )
            Spacer(Modifier.size(18.dp))
            Text("Holder Sfera", color = Color.White, fontSize = 28.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.size(5.dp))
            Text("Панель с отдельным ядром", color = GateMuted, fontSize = 13.sp)
            Spacer(Modifier.size(28.dp))
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(22.dp),
                colors = CardDefaults.cardColors(containerColor = GateCard),
                border = BorderStroke(1.dp, GateLine),
            ) {
                Column(modifier = Modifier.padding(20.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        StatusDot(stateColor(state, busy))
                        Spacer(Modifier.width(10.dp))
                        Text("Core Hub", color = Color.White, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                    }
                    Spacer(Modifier.size(14.dp))
                    Text(message, color = Color.White, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
                    if (detail.isNotBlank()) {
                        Spacer(Modifier.size(6.dp))
                        Text(detail, color = GateMuted, fontSize = 13.sp)
                    }
                    if (hubVersion.isNotBlank() && state == GateState.READY) {
                        Spacer(Modifier.size(6.dp))
                        Text("Hub $hubVersion", color = GateMuted, fontSize = 12.sp)
                    }
                    Spacer(Modifier.size(20.dp))
                    Actions(
                        state = state,
                        busy = busy,
                        onInstall = onInstall,
                        onCheck = onCheck,
                        onOpen = onOpen,
                        onUninstall = onUninstall,
                        onSettings = onSettings,
                    )
                }
            }
            Spacer(Modifier.size(18.dp))
            Text(
                "Подписи панели и ядра проверяются до запуска.",
                color = GateMuted,
                fontSize = 12.sp,
            )
        }
    }
}

@Composable
private fun Actions(
    state: GateState,
    busy: Boolean,
    onInstall: () -> Unit,
    onCheck: () -> Unit,
    onOpen: () -> Unit,
    onUninstall: () -> Unit,
    onSettings: () -> Unit,
) {
    when (state) {
        GateState.CHECKING -> {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(
                    modifier = Modifier.size(18.dp),
                    color = GateAccent,
                    strokeWidth = 2.dp,
                )
                Spacer(Modifier.width(10.dp))
                Text("Проверяем", color = GateMuted, fontSize = 13.sp)
            }
        }
        GateState.NEEDS_INSTALL -> {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(
                    onClick = onInstall,
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = GateAccent,
                        contentColor = Color(0xFF06101F),
                    ),
                ) {
                    Text("Установить ядро")
                }
                TextButton(onClick = onSettings, modifier = Modifier.fillMaxWidth()) {
                    Text("Разрешить установку", color = GateMuted)
                }
            }
        }
        GateState.INSTALLING -> {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(
                    modifier = Modifier.size(18.dp),
                    color = GateAccent,
                    strokeWidth = 2.dp,
                )
                Spacer(Modifier.width(10.dp))
                Text("Ожидаем системное окно", color = GateMuted, fontSize = 13.sp)
            }
        }
        GateState.READY -> {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(
                    onClick = onOpen,
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = GateAccent,
                        contentColor = Color(0xFF06101F),
                    ),
                ) {
                    Text("Открыть панель")
                }
                OutlinedButton(
                    onClick = onCheck,
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, GateLine),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = Color.White),
                ) {
                    Text("Проверить")
                }
            }
        }
        GateState.SIGNATURE_MISMATCH -> {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedButton(
                    onClick = onUninstall,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, GateBad),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = GateBad),
                ) {
                    Text("Удалить старое ядро")
                }
                TextButton(onClick = onCheck, modifier = Modifier.fillMaxWidth()) {
                    Text("Повторить проверку", color = GateMuted)
                }
            }
        }
        GateState.ERROR -> {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(
                    onClick = onCheck,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = GateAccent,
                        contentColor = Color(0xFF06101F),
                    ),
                ) {
                    Text("Повторить")
                }
                OutlinedButton(
                    onClick = onInstall,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    border = BorderStroke(1.dp, GateLine),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = Color.White),
                ) {
                    Text("Установить заново")
                }
                TextButton(onClick = onSettings, modifier = Modifier.fillMaxWidth()) {
                    Text("Настройки установки", color = GateMuted)
                }
            }
        }
    }
}

@Composable
private fun StatusDot(color: Color) {
    Box(
        modifier = Modifier
            .size(9.dp)
            .clip(CircleShape)
            .background(color),
    )
}

private fun stateColor(state: GateState, busy: Boolean): Color {
    if (busy) {
        return GateAccent
    }
    return when (state) {
        GateState.READY -> GateGood
        GateState.NEEDS_INSTALL, GateState.CHECKING, GateState.INSTALLING -> GateAccent
        GateState.SIGNATURE_MISMATCH, GateState.ERROR -> GateBad
    }
}

@Composable
private fun GateTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = GateAccent,
            onPrimary = Color(0xFF06101F),
            background = GateInk,
            onBackground = Color.White,
            surface = GateCard,
            onSurface = Color.White,
            outline = GateLine,
        ),
        content = content,
    )
}
