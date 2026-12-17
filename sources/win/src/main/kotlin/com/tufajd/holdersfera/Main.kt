package com.tufajd.holdersfera

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.painter.BitmapPainter
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.type
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Tray
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.WindowPosition
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState

fun main() {
    application {
        val ui = remember { newUi() }
        val runtime = remember { AppRuntime() }
        val icon = remember { logoBitmap()?.let { BitmapPainter(it) } }
        var showWindow by remember { mutableStateOf(true) }
        val winPrefs = remember { UiPrefs("holder_window") }
        val state = rememberWindowState(
            width = winPrefs.getInt("w", 1240).dp,
            height = winPrefs.getInt("h", 860).dp,
            position = run {
                val x = winPrefs.getInt("x", Int.MIN_VALUE)
                val y = winPrefs.getInt("y", Int.MIN_VALUE)
                if (x != Int.MIN_VALUE && y != Int.MIN_VALUE) WindowPosition(x.dp, y.dp)
                else WindowPosition(Alignment.Center)
            },
        )
        // Запоминаем и размер, и место: окно открывается там, где его оставили.
        val saveBounds = {
            winPrefs.edit()
                .putInt("w", state.size.width.value.toInt())
                .putInt("h", state.size.height.value.toInt())
                .putInt("x", state.position.x.value.toInt())
                .putInt("y", state.position.y.value.toInt())
                .apply()
            Unit
        }
        val title = if (runtime.ready) "Holder Sfera" else "Holder Sfera — загрузка"

        LaunchedEffect(Unit) { runtime.start() }
        // Заголовок окна подстраивается под выбранную тему: тёмный/светлый и цвет панели.
        LaunchedEffect(title, ui.themeId, ui.seedColor, ui.seedMode) {
            val palette = ui.palette(systemIsDark())
            val caption = palette.bg.toArgb() and 0xFFFFFF
            // Окно показывается не мгновенно, а DWM сбрасывает атрибуты при первом показе,
            // поэтому подходим несколько раз, а не один.
            for (delayMs in listOf(80L, 200L, 400L, 700L, 1100L, 1700L, 2500L)) {
                kotlinx.coroutines.delay(delayMs)
                WindowChrome.apply("Holder Sfera", palette.dark, caption)
            }
        }

        // Переходы из трея: «Аккаунты», «Настройки».
        val pending = NavIntent.pending
        if (pending != null) {
            showWindow = true
            NavIntent.pending = null
        }

        if (showWindow) {
            Window(
                onCloseRequest = {
                    // Крестик прячет окно в трей: синхронизация продолжает работать.
                    saveBounds()
                    showWindow = false
                },
                title = title,
                state = state,
                icon = icon,
                onKeyEvent = { event ->
                    if (event.type == KeyEventType.KeyDown && event.key == Key.Escape) {
                        AppNavShortcuts.back?.invoke() ?: false
                    } else false
                },
            ) {
                if (runtime.ready) {
                    HolderApp(ui)
                } else {
                    val palette = ui.palette(systemIsDark())
                    CompositionLocalProvider(LocalPalette provides palette, LocalUi provides ui) {
                        BootScreen(runtime)
                    }
                }
            }
        }

        Tray(
            icon = icon ?: remember { BitmapPainter(logoBitmap() ?: emptyBitmap()) },
            tooltip = "Holder Sfera · ${syncStateLabel()}",
            onAction = { showWindow = true },
            menu = {
                Item("Открыть окно") { showWindow = true }
                Separator()
                Item("Аккаунты") {
                    NavIntent.open(Screen.Accounts)
                    showWindow = true
                }
                Item("Синхронизировать сейчас", enabled = runtime.ready && !NetGate.halted) { runtime.syncNow() }
                Item("Настройки") {
                    NavIntent.open(Screen.Settings())
                    showWindow = true
                }
                Separator()
                CheckboxItem(
                    "Закрыть сеть",
                    checked = NetGate.halted,
                    enabled = runtime.ready,
                ) { checked -> runtime.setNetwork(!checked) }
                Separator()
                Item("Перезапустить ядро", enabled = runtime.ready) { runtime.restart() }
                Item("Хранилище") { Api.reveal(Storage.ensure().absolutePath) }
                Separator()
                Item("Выход") {
                    saveBounds()
                    runtime.stop()
                    exitApplication()
                }
            },
        )
    }
}

private fun emptyBitmap(): ImageBitmap = ImageBitmap(1, 1)

/** Стартовый экран: анимация прогрузки хранилища и ядра. */
@Composable
fun BootScreen(runtime: AppRuntime) {
    val p = Pal()
    val spin by rememberInfiniteTransition(label = "boot").animateFloat(
        initialValue = 0f, targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(1600, easing = LinearEasing), RepeatMode.Restart), label = "spin",
    )
    val pulse by rememberInfiniteTransition(label = "pulse").animateFloat(
        initialValue = 0.88f, targetValue = 1.04f,
        animationSpec = infiniteRepeatable(tween(1400), RepeatMode.Reverse), label = "scale",
    )
    val progress by animateFloatAsState(
        targetValue = when (runtime.phase) {
            BootPhase.STORAGE -> 0.18f
            BootPhase.CORE -> 0.45f
            BootPhase.CONNECT -> 0.78f
            BootPhase.READY -> 1f
            BootPhase.FAILED -> 0.35f
        },
        animationSpec = tween(600), label = "progress",
    )

    Box(
        Modifier.fillMaxSize().background(p.bg).background(
            Brush.radialGradient(listOf(p.accent.copy(alpha = 0.16f), p.bg), radius = 900f),
        ),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp),
            modifier = Modifier.padding(28.dp),
        ) {
            Box(contentAlignment = Alignment.Center) {
                Canvas(Modifier.size(132.dp)) {
                    drawCircle(p.line.copy(alpha = 0.35f), radius = size.minDimension / 2f, style = Stroke(3f))
                    drawArc(
                        brush = Brush.sweepGradient(listOf(p.accent.copy(alpha = 0f), p.accent)),
                        startAngle = spin, sweepAngle = 110f, useCenter = false,
                        style = Stroke(width = 3.5f, cap = StrokeCap.Round),
                    )
                }
                val logo = remember { logoBitmap() }
                if (logo != null) {
                    Image(
                        bitmap = logo, contentDescription = null,
                        modifier = Modifier.size((86 * pulse).dp).clip(RoundedCornerShape(22.dp)),
                    )
                }
            }
            Spacer(Modifier.height(6.dp))
            Text(
                "Holder Sfera",
                style = TextStyle(fontSize = 25.sp, fontWeight = FontWeight.Bold, color = p.text, letterSpacing = (-0.6).sp),
            )
            Text(
                when (runtime.phase) {
                    BootPhase.STORAGE -> "Проверка хранилища"
                    BootPhase.CORE -> "Запуск ядра"
                    BootPhase.CONNECT -> "Подключение"
                    BootPhase.READY -> "Готово"
                    BootPhase.FAILED -> "Ошибка запуска"
                },
                style = TextStyle(fontSize = 13.5.sp, fontWeight = FontWeight.Medium, color = if (runtime.phase == BootPhase.FAILED) p.err else p.muted),
            )
            Box(
                Modifier.width(360.dp).height(6.dp).clip(RoundedCornerShape(999.dp)).background(p.raise.copy(alpha = 0.7f)),
            ) {
                Box(
                    Modifier.fillMaxWidth(progress).height(6.dp).clip(RoundedCornerShape(999.dp))
                        .background(Brush.horizontalGradient(listOf(p.accent, p.fxB))),
                )
            }
            if (runtime.detail.isNotBlank()) {
                Text(
                    runtime.detail,
                    style = TextStyle(fontSize = 11.5.sp, fontFamily = FontFamily.Monospace, color = p.muted.copy(alpha = 0.8f)),
                    maxLines = 2,
                )
            }
            Text(
                "Хранилище: ${runtime.storageRoot.absolutePath}",
                style = TextStyle(fontSize = 11.5.sp, color = p.muted.copy(alpha = 0.65f)),
            )
            if (runtime.phase == BootPhase.FAILED) {
                PanelCard(Modifier.width(520.dp).padding(top = 8.dp)) {
                    Text(runtime.error ?: "Неизвестная ошибка", style = TextStyle(fontSize = 12.5.sp, lineHeight = 17.sp, color = p.err))
                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AppButton("Повторить", { runtime.retry() }, kind = ButtonKind.Primary, mini = true)
                        AppButton("Открыть логи", { Api.reveal(Storage.ensure().absolutePath) }, kind = ButtonKind.Secondary, mini = true)
                    }
                }
            }
        }
    }
}
