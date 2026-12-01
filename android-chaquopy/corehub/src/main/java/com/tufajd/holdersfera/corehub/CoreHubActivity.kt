package com.tufajd.holdersfera.corehub

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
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
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

private val Ink = Color(0xFF050608)
private val CardInk = Color(0xFF0D1017)
private val Line = Color(0xFF232A38)
private val Accent = Color(0xFF5B8CFF)
private val Good = Color(0xFF58D39B)
private val Bad = Color(0xFFFF7373)
private val Muted = Color(0xFF8F98AA)

private data class PanelState(
    val status: Int,
    val title: String,
    val detail: String,
)

class CoreHubActivity : ComponentActivity() {
    private val panel = mutableStateOf(PanelState(0, "Проверяем панель", "Ожидание ответа"))
    private val checking = mutableStateOf(true)
    private val coreDetail = mutableStateOf("OpenTele2 готов к записи tdata")
    private val coreBusy = mutableStateOf(false)
    private val hubVersion = mutableStateOf("1.0.0")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        hubVersion.value = versionName()
        setContent {
            CoreHubTheme {
                HubScreen(
                    panel = panel.value,
                    checking = checking.value,
                    coreDetail = coreDetail.value,
                    coreBusy = coreBusy.value,
                    hubVersion = hubVersion.value,
                    onCheck = ::checkPanel,
                    onOpenPanel = ::openPanel,
                    onCheckCore = ::checkCore,
                )
            }
        }
        checkPanel()
    }

    private fun checkPanel() {
        if (checking.value && panel.value.status != 0) {
            return
        }
        checking.value = true
        panel.value = PanelState(0, "Проверяем панель", "Ожидание ответа")
        Thread({
            val json = PanelClient.ping(this)
            val ok = json.optBoolean("ok") && json.optBoolean("hub_sig_ok", true)
            val version = json.optString("panel_version", "")
            val error = json.optString("error", "")
            val state = if (ok) {
                PanelState(1, "Панель на связи", "Версия ${version.ifBlank { "неизвестна" }}")
            } else {
                PanelState(0, "Панель не отвечает", panelError(error))
            }
            runOnUiThread {
                panel.value = state
                checking.value = false
            }
        }, "corehub-panel-check").start()
    }

    private fun openPanel() {
        if (!PanelClient.openPanel(this)) {
            panel.value = PanelState(0, "Панель не найдена", "Установите Holder Sfera")
        }
    }

    private fun checkCore() {
        if (coreBusy.value) {
            return
        }
        coreBusy.value = true
        Thread({
            val json = JSONObject(NativeCore.version())
            val ok = json.optBoolean("ok") && NativeCore.available()
            val detail = if (ok) {
                val version = json.optString("version", "2.0.0")
                "$version загружен, JNI ${json.optString("jni", "?")}"
            } else {
                json.optString("error", "Нативная библиотека недоступна")
            }
            runOnUiThread {
                coreDetail.value = detail
                coreBusy.value = false
            }
        }, "corehub-core-check").start()
    }

    private fun versionName(): String {
        return try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: "1.0.0"
        } catch (_: Exception) {
            "1.0.0"
        }
    }

    private fun panelError(code: String): String {
        return when (code) {
            "panel_not_found" -> "Holder Sfera не установлена"
            "panel_signature_mismatch" -> "Подпись панели не совпадает"
            "panel_unreachable" -> "Провайдер панели недоступен"
            "empty_response" -> "Пустой ответ панели"
            "" -> "Неизвестная ошибка связи"
            else -> code
        }
    }
}

@Composable
private fun HubScreen(
    panel: PanelState,
    checking: Boolean,
    coreDetail: String,
    coreBusy: Boolean,
    hubVersion: String,
    onCheck: () -> Unit,
    onOpenPanel: () -> Unit,
    onCheckCore: () -> Unit,
) {
    Surface(color = Ink, modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .statusBarsPadding()
                .navigationBarsPadding()
                .padding(horizontal = 22.dp, vertical = 18.dp),
        ) {
            Header(hubVersion)
            Spacer(Modifier.size(26.dp))
            PanelCard(panel, checking, onCheck, onOpenPanel)
            Spacer(Modifier.size(14.dp))
            CoreCard(coreDetail, coreBusy, onCheckCore)
            Spacer(Modifier.size(14.dp))
            SignatureCard()
            Spacer(Modifier.size(28.dp))
            Text(
                "Обновляется вместе с панелью Holder Sfera",
                color = Muted,
                fontSize = 12.sp,
            )
        }
    }
}

@Composable
private fun Header(hubVersion: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Image(
            painter = painterResource(R.mipmap.ic_launcher_foreground),
            contentDescription = null,
            modifier = Modifier
                .size(64.dp)
                .clip(RoundedCornerShape(18.dp)),
        )
        Spacer(Modifier.width(16.dp))
        Column {
            Text("Holder Core", color = Color.White, fontSize = 25.sp, fontWeight = FontWeight.SemiBold)
            Text("Отдельное ядро панели", color = Muted, fontSize = 13.sp)
            Spacer(Modifier.size(4.dp))
            Text("Версия $hubVersion", color = Muted, fontSize = 11.sp)
        }
    }
}

@Composable
private fun PanelCard(
    panel: PanelState,
    checking: Boolean,
    onCheck: () -> Unit,
    onOpenPanel: () -> Unit,
) {
    HubCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusDot(
                when {
                    checking -> Accent
                    panel.status == 1 -> Good
                    else -> Bad
                },
            )
            Spacer(Modifier.width(10.dp))
            Text("Связь с панелью", color = Color.White, fontSize = 16.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            if (checking) {
                CircularProgressIndicator(
                    modifier = Modifier.size(18.dp),
                    color = Accent,
                    strokeWidth = 2.dp,
                )
            }
        }
        Spacer(Modifier.size(12.dp))
        Text(panel.title, color = Color.White, fontSize = 19.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.size(5.dp))
        Text(panel.detail, color = Muted, fontSize = 13.sp)
        Spacer(Modifier.size(18.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(
                onClick = onCheck,
                enabled = !checking,
                colors = ButtonDefaults.buttonColors(
                    containerColor = Accent,
                    contentColor = Color(0xFF06101F),
                    disabledContainerColor = Color(0xFF2A3548),
                    disabledContentColor = Muted,
                ),
                shape = RoundedCornerShape(12.dp),
            ) {
                Text("Проверить")
            }
            OutlinedButton(
                onClick = onOpenPanel,
                shape = RoundedCornerShape(12.dp),
                border = BorderStroke(1.dp, Line),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = Color.White),
            ) {
                Text("Открыть панель")
            }
        }
    }
}

@Composable
private fun CoreCard(coreDetail: String, coreBusy: Boolean, onCheckCore: () -> Unit) {
    HubCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            StatusDot(if (NativeCore.available()) Good else Bad)
            Spacer(Modifier.width(10.dp))
            Text("OpenTele2 Core", color = Color.White, fontSize = 16.sp, fontWeight = FontWeight.Medium)
        }
        Spacer(Modifier.size(12.dp))
        Text("tdata движок", color = Color.White, fontSize = 19.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.size(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Chip("TDATA")
            Chip("Telethon")
            Chip("JNI")
        }
        Spacer(Modifier.size(12.dp))
        Text(coreDetail, color = Muted, fontSize = 13.sp)
        Spacer(Modifier.size(16.dp))
        OutlinedButton(
            onClick = onCheckCore,
            enabled = !coreBusy,
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Line),
            colors = ButtonDefaults.outlinedButtonColors(contentColor = Color.White),
        ) {
            if (coreBusy) {
                CircularProgressIndicator(
                    modifier = Modifier.size(16.dp),
                    color = Accent,
                    strokeWidth = 2.dp,
                )
                Spacer(Modifier.width(8.dp))
            }
            Text("Проверить ядро")
        }
    }
}

@Composable
private fun SignatureCard() {
    HubCard {
        Text("Подписи", color = Color.White, fontSize = 16.sp, fontWeight = FontWeight.Medium)
        Spacer(Modifier.size(10.dp))
        Text("Ядро", color = Muted, fontSize = 12.sp)
        Text("392CF074…0FE385", color = Color.White, fontSize = 13.sp)
        Spacer(Modifier.size(8.dp))
        Text("Панель", color = Muted, fontSize = 12.sp)
        Text("D92E4FF5…36FD6AB", color = Color.White, fontSize = 13.sp)
        Spacer(Modifier.size(12.dp))
        Text(
            "Обе стороны проверяют сертификаты при каждом вызове.",
            color = Muted,
            fontSize = 12.sp,
        )
    }
}

@Composable
private fun HubCard(content: @Composable ColumnScope.() -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = CardInk),
        border = BorderStroke(1.dp, Line),
    ) {
        Column(modifier = Modifier.padding(18.dp), content = content)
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

@Composable
private fun Chip(label: String) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(50))
            .background(Color(0xFF161B25))
            .padding(horizontal = 10.dp, vertical = 5.dp),
    ) {
        Text(label, color = Muted, fontSize = 11.sp, fontWeight = FontWeight.Medium)
    }
}

@Composable
private fun CoreHubTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Accent,
            onPrimary = Color(0xFF06101F),
            background = Ink,
            onBackground = Color.White,
            surface = CardInk,
            onSurface = Color.White,
            outline = Line,
        ),
        content = content,
    )
}
