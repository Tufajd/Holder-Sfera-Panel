package com.tufajd.holdersfera

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import kotlin.math.roundToInt

private fun sliderSteps(range: ClosedFloatingPointRange<Float>, step: Float): Int =
    (((range.endInclusive - range.start) / step).roundToInt() - 1).coerceAtLeast(0)

private fun snap(value: Float, range: ClosedFloatingPointRange<Float>, step: Float): Float {
    val snapped = range.start + ((value - range.start) / step).roundToInt() * step
    return snapped.coerceIn(range.start, range.endInclusive)
}

@Composable
private fun ThemeSwatch(option: ThemeOption, selected: Boolean, onClick: () -> Unit) {
    val p = Pal()
    val shape = RoundedCornerShape(cardRadius(p, 14f))
    val border by androidx.compose.animation.animateColorAsState(if (selected) p.accent else p.line.copy(alpha = 0.7f), label = "sw")
    val scale by androidx.compose.animation.core.animateFloatAsState(if (selected) 1f else 0.97f, label = "sws")
    Column(
        modifier = Modifier.fillMaxWidth().scale(scale).clip(shape).background(p.raise.copy(alpha = 0.45f))
            .border(if (selected) 2.dp else 1.dp, border, shape)
            .clickable { onClick() }.padding(5.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(
            Modifier.fillMaxWidth().height(44.dp).clip(RoundedCornerShape(10.dp)).background(
                Brush.linearGradient(option.swatch.map { Color(it) }),
            ),
        )
        Spacer(Modifier.height(5.dp))
        Text(
            option.title,
            modifier = Modifier.fillMaxWidth().padding(bottom = 2.dp),
            style = TextStyle(fontSize = 12.sp, lineHeight = 15.sp, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium, color = if (selected) p.accent else p.text),
            maxLines = 1, softWrap = false, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center,
        )
    }
}

@Composable
private fun LookTab(ui: HolderUi) {
    val p = Pal()
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var seedColor by remember { mutableStateOf(ui.seedColor) }
    var seedMode by remember { mutableStateOf(ui.seedMode) }
    var ctNote by remember { mutableStateOf("") }
    var picker by remember { mutableStateOf<String?>(null) }
    val ct = ui.custom
    fun applyCustom(next: CustomTheme) {
        ui.updateCustom { next }
        ui.setTheme("custom")
    }

    PanelCard {
        H3("Оформление")
        SmallText("Тема применяется сразу и запоминается в приложении. Базу данных она не затрагивает. «Системная» берёт цвета из обоев телефона (Material You) и меняется вместе с системной тёмной темой.")
        Spacer(Modifier.height(10.dp))
        val cols = 3
        STATIC_THEMES.chunked(cols).forEach { row ->
            Row(Modifier.fillMaxWidth().padding(bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                row.forEach { opt ->
                    Box(Modifier.weight(1f)) { ThemeSwatch(opt, ui.themeId == opt.id) { ui.setTheme(opt.id) } }
                }
                repeat(cols - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
        H3("Анимированные темы")
        ANIMATED_THEMES.chunked(cols).forEach { row ->
            Row(Modifier.fillMaxWidth().padding(bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                row.forEach { opt ->
                    Box(Modifier.weight(1f)) { ThemeSwatch(opt, ui.themeId == opt.id) { ui.setTheme(opt.id) } }
                }
                repeat(cols - row.size) { Spacer(Modifier.weight(1f)) }
            }
        }
        H3("Material You: тема из любого цвета")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.weight(1f)) {
                ColorSwatchButton(seedColor) { picker = "seed" }
            }
            AppSelect(seedMode, listOf(Option("dark", "Тёмная основа"), Option("light", "Светлая основа")), { seedMode = it }, label = "Режим", modifier = Modifier.weight(1f))
        }
        Spacer(Modifier.height(8.dp))
        AppButton("Применить палитру из цвета", {
            ui.setSeed(if (seedColor.startsWith("#")) seedColor else "#$seedColor", seedMode)
            ui.setTheme("seed")
        }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
    }

    Spacer(Modifier.height(12.dp))
    PanelCard {
        H3("Своя тема")
        SmallText("Соберите палитру и фон под себя: цвета, картинка, анимированный эффект, углы и масштаб. Изменения применяются сразу.")
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.weight(1f)) {
                Column {
                    Text("Фон", style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = p.muted))
                    Spacer(Modifier.height(6.dp))
                    ColorSwatchButton(ct.bg) { picker = "bg" }
                }
            }
            Box(Modifier.weight(1f)) {
                Column {
                    Text("Панели", style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = p.muted))
                    Spacer(Modifier.height(6.dp))
                    ColorSwatchButton(ct.panel) { picker = "panel" }
                }
            }
        }
        Spacer(Modifier.height(10.dp))
        Text("Акцент", style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = p.muted))
        Spacer(Modifier.height(6.dp))
        ColorSwatchButton(ct.accent) { picker = "accent" }
        Spacer(Modifier.height(10.dp))
        Row(Modifier.fillMaxWidth().height(46.dp).clip(RoundedCornerShape(cardRadius(p, 14f)))
            .border(1.dp, p.line, RoundedCornerShape(cardRadius(p, 14f)))) {
            Box(Modifier.weight(1f).fillMaxHeight().background(hexColor(ct.bg, p.bg)))
            Box(Modifier.weight(1f).fillMaxHeight().background(hexColor(ct.panel, p.panel)))
            Box(Modifier.weight(1f).fillMaxHeight().background(hexColor(ct.accent, p.accent)))
        }
        Spacer(Modifier.height(4.dp))
        SmallText("предпросмотр: фон · панели · акцент")
        Spacer(Modifier.height(10.dp))
        Segmented(
            listOf(Option("dark", "Тёмная основа"), Option("light", "Светлая основа")),
            ct.mode, { v -> applyCustom(ct.copy(mode = v)) }, Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(8.dp))
        AppSelect(ct.effect, EFFECT_OPTIONS, { v -> applyCustom(ct.copy(effect = v)) }, label = "Эффект фона")
        Spacer(Modifier.height(6.dp))
        SliderRow("Сила эффекта", "${ct.strength}%", ct.strength.toFloat(), 10f..100f, sliderSteps(10f..100f, 5f)) { v ->
            applyCustom(ct.copy(strength = snap(v, 10f..100f, 5f).roundToInt()))
        }
        SliderRow("Скорость", "${ct.speed / 100f}x", ct.speed.toFloat(), 30f..200f, sliderSteps(30f..200f, 10f)) { v ->
            applyCustom(ct.copy(speed = snap(v, 30f..200f, 10f).roundToInt()))
        }
        SliderRow("Углы", "${ct.radius}%", ct.radius.toFloat(), 20f..200f, sliderSteps(20f..200f, 10f)) { v ->
            applyCustom(ct.copy(radius = snap(v, 20f..200f, 10f).roundToInt()))
        }
        SliderRow("Масштаб интерфейса", "${ct.scale}%", ct.scale.toFloat(), 85f..120f, sliderSteps(85f..120f, 5f)) { v ->
            applyCustom(ct.copy(scale = snap(v, 85f..120f, 5f).roundToInt()))
        }
        Spacer(Modifier.height(6.dp))
        val pickImage = rememberFilePicker("image/*") { name, bytes ->
            scope.launch {
                val saved = withContext(Dispatchers.IO) {
                    runCatching {
                        val dir = File(ctx.filesDir, "custom_bg")
                        dir.mkdirs()
                        val file = File(dir, "bg_${System.currentTimeMillis()}.img")
                        file.writeBytes(bytes)
                        file.absolutePath
                    }.getOrNull()
                }
                if (saved != null) {
                    val old = ui.custom.imagePath
                    if (old.isNotBlank() && old != saved) runCatching { File(old).delete() }
                    applyCustom(ui.custom.copy(imagePath = saved))
                    ctNote = "Картинка загружена: $name"
                } else {
                    ctNote = "Не удалось сохранить картинку"
                }
            }
        }
        val imageName = ct.imagePath.substringAfterLast('/').ifBlank { "" }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton("Загрузить файл", { pickImage() }, kind = ButtonKind.Secondary, mini = true)
            AppButton("Убрать картинку", {
                val old = ui.custom.imagePath
                if (old.isNotBlank()) runCatching { File(old).delete() }
                ui.updateCustom { it.copy(imagePath = "") }
                ctNote = "Картинка убрана"
            }, kind = ButtonKind.Secondary, mini = true, enabled = ct.imagePath.isNotBlank())
        }
        if (imageName.isNotBlank()) {
            SmallText("Картинка фона: загружена (${ct.imagePath.substringAfterLast('/').takeLast(18)})")
        } else {
            SmallText("Картинка фона не выбрана. Можно загрузить изображение из галереи — оно сохранится внутри приложения.")
        }
        Spacer(Modifier.height(8.dp))
        AppSelect(ct.imageFit, FIT_OPTIONS, { v -> applyCustom(ct.copy(imageFit = v)) }, label = "Подгонка картинки (как в GNOME)")
        SmallText("Небольшая картинка не мылится в режимах «По центру» и «Мозаика». Для «Заполнить» нужна картинка в разрешении экрана.")
        Spacer(Modifier.height(10.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton("Применить свою тему", { ui.setTheme("custom"); ctNote = "Своя тема применена" }, modifier = Modifier.weight(1f))
            AppButton("Сбросить", {
                val old = ui.custom.imagePath
                if (old.isNotBlank()) runCatching { File(old).delete() }
                ui.updateCustom { CustomTheme() }
                if (ui.themeId == "custom") ui.setTheme("system")
                ctNote = "Своя тема сброшена"
            }, kind = ButtonKind.Link)
        }
        if (ctNote.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            SmallText(ctNote, color = p.accent)
        }
    }

    Spacer(Modifier.height(12.dp))
    PanelCard {
        H3("Матовость панелей")
        SmallText("Прозрачность и размытие матовых подложек под карточками, списками, панелями и шапкой. Действует на весь интерфейс в любой теме и запоминается в приложении. Размытие требует Android 12 и выше.")
        Spacer(Modifier.height(6.dp))
        val m = ui.matte
        SliderRow("Панели, списки, карточки", "${m.panel}%", m.panel.toFloat(), 20f..100f, sliderSteps(20f..100f, 2f)) { v ->
            ui.updateMatte(m.copy(panel = snap(v, 20f..100f, 2f).roundToInt()))
        }
        SliderRow("Стекло (шапка, плитки, меню)", "${m.glass}%", m.glass.toFloat(), 20f..100f, sliderSteps(20f..100f, 2f)) { v ->
            ui.updateMatte(m.copy(glass = snap(v, 20f..100f, 2f).roundToInt()))
        }
        SliderRow("Матовость (размытие)", "${m.blur} px", m.blur.toFloat(), 0f..40f, 39) { v ->
            ui.updateMatte(m.copy(blur = v.roundToInt()))
        }
        SwitchLine("Облегчённый режим", ui.lite, { ui.setLiteMode(it) }, "Без анимаций фона, размытия и свечений")
    }

    Spacer(Modifier.height(12.dp))
    PanelCard {
        H3("Анимация фона")
        SmallText("Сколько кадров в секунду рисует анимированный фон темы: целое число от 1 до 185. Значения больше 185 сразу ограничиваются до 185. Когда приложение свёрнуто или окно потеряло фокус, все анимации темы автоматически замедляются до 1 кадра в секунду; при возврате восстанавливается выбранное значение.")
        Spacer(Modifier.height(8.dp))
        var fpsText by remember { mutableStateOf(ui.fps.toString()) }
        AppField(
            fpsText,
            { raw ->
                val digits = raw.filter { it.isDigit() }.take(4)
                if (digits.isEmpty()) {
                    fpsText = ""
                } else {
                    val n = digits.toIntOrNull() ?: HolderUi.MAX_FPS
                    val clamped = n.coerceIn(HolderUi.MIN_FPS, HolderUi.MAX_FPS)
                    fpsText = clamped.toString()
                    ui.updateFps(clamped)
                }
            },
            label = "Кадров в секунду (FPS), 1–185",
            keyboardType = KeyboardType.Number,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(4.dp))
        SmallText("Сейчас выбрано: ${ui.fps} fps · вне фокуса: 1 fps")
    }

    when (picker) {
        "seed" -> ColorPickerDialog("Цвет палитры", seedColor, { picker = null }) { v ->
            seedColor = v
            ui.setSeed(v, seedMode)
            ui.setTheme("seed")
            picker = null
        }
        "bg" -> ColorPickerDialog("Цвет фона", ui.custom.bg, { picker = null }) { v ->
            applyCustom(ui.custom.copy(bg = v)); picker = null
        }
        "panel" -> ColorPickerDialog("Цвет панелей", ui.custom.panel, { picker = null }) { v ->
            applyCustom(ui.custom.copy(panel = v)); picker = null
        }
        "accent" -> ColorPickerDialog("Цвет акцента", ui.custom.accent, { picker = null }) { v ->
            applyCustom(ui.custom.copy(accent = v)); picker = null
        }
    }
}

@Composable
private fun NetworkTab(data: JSONObject, busy: Boolean, checkedOverride: JSONObject?, onAct: (String, JSONObject?, () -> Unit) -> Unit) {
    val p = Pal()
    val network = data.o("network") ?: JSONObject()
    val modes = network.arr("modes").objects()
    val hints = mapOf(
        "direct" to "Системная сеть как есть. Если на телефоне включён VPN, он подхватится сам.",
        "tun0" to "Трафик идёт через VPN-интерфейс. Панель проверяет, что туннель поднят.",
        "mtproxy" to "Локальный MTProto-прокси по ссылке tg://proxy.",
        "socks5" to "Локальный SOCKS5-прокси, адрес вида host:port.",
    )
    key(network.s("mode"), network.s("link_value")) {
        var mode by remember { mutableStateOf(network.s("mode", "direct")) }
        var link by remember { mutableStateOf(network.s("link_value")) }
        PanelCard {
            H3("Сеть")
            SmallText("Режим применяется к новым подключениям без перезапуска панели. Telegram API и сессии не меняются.")
            if (!network.b("available")) {
                Spacer(Modifier.height(8.dp))
                NoticeBox("Настройки сети недоступны: ядро запущено без сетевого сервиса.", "warn")
            } else {
                Spacer(Modifier.height(10.dp))
                modes.forEach { item ->
                    val value = item.s("value")
                    val on = mode == value
                    val shape = RoundedCornerShape(14.dp)
                    Column(
                        Modifier.fillMaxWidth().padding(bottom = 7.dp).clip(shape)
                            .background(if (on) p.accent.copy(alpha = 0.12f) else p.raise.copy(alpha = 0.45f))
                            .border(1.dp, if (on) p.accent else p.line, shape).clickable { mode = value }.padding(12.dp),
                    ) {
                        Text(item.s("title"), style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = if (on) p.accent else p.text))
                        SmallText(hints[value] ?: "")
                    }
                }
                Spacer(Modifier.height(4.dp))
                AppField(
                    link, { link = it }, label = "Ссылка MTProto-прокси или адрес SOCKS5",
                    placeholder = if (network.s("mode") == "mtproxy") "оставьте пустым, чтобы не менять" else "tg://proxy?server=...&port=...&secret=... или 127.0.0.1:1080",
                )
                Spacer(Modifier.height(6.dp))
                SmallText("Секрет прокси не показывается в панели и не попадает в журнал.")
                Spacer(Modifier.height(10.dp))
                AppButton(if (busy) "Сохраняем…" else "Сохранить режим", {
                    onAct("/api/native/settings/network", JSONObject().put("mode", mode).put("link", link)) {}
                }, enabled = !busy, modifier = Modifier.fillMaxWidth())
            }
        }
        Spacer(Modifier.height(12.dp))
        PanelCard {
            H3("Проверка соединения с Telegram")
            SmallText("DNS, TCP и MTProto-хендшейк для выбранного режима сети.")
            Spacer(Modifier.height(8.dp))
            AppButton(if (busy) "Проверяем…" else "Проверить соединение", {
                onAct("/api/native/settings/network/check", null) {}
            }, kind = ButtonKind.Secondary, enabled = !busy && network.b("available"), modifier = Modifier.fillMaxWidth())
            val check = checkedOverride ?: network.o("last_check")
            if (check != null) {
                Spacer(Modifier.height(10.dp))
                NoticeBox(
                    (if (check.b("ok")) "Соединение работает" else "Соединение не работает") + " · ${check.s("mode")} · ${check.s("seconds")} с",
                    if (check.b("ok")) "notice" else "error",
                )
                check.arr("checks").objects().forEach { step ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Badge(if (step.b("ok")) "OK" else "ОШИБКА", if (step.b("ok")) "ok" else "err")
                        Text(step.s("title"), modifier = Modifier.weight(1f), style = TextStyle(fontSize = 13.5.sp, color = p.text))
                        SmallText(step.s("detail"))
                    }
                }
                if (check.s("recommendation").isNotBlank()) NoticeBox(check.s("recommendation"), "warn")
            }
        }
    }
}

@Composable
private fun SyncTab(data: JSONObject, busy: Boolean, onAct: (String, JSONObject?, () -> Unit) -> Unit) {
    val sync = data.o("sync") ?: JSONObject()
    val schedule = sync.o("schedule") ?: JSONObject()
    val zones = sync.arr("quiet_zones").let { arr -> (0 until arr.length()).map { arr.optInt(it) } }
    key(schedule.toString(), sync.b("on_start")) {
        var minutes by remember { mutableStateOf(schedule.i("minutes", 30).toString()) }
        var jitter by remember { mutableStateOf(schedule.i("jitter_pct", 5).toString()) }
        var quiet by remember { mutableStateOf(schedule.b("quiet")) }
        var quietFrom by remember { mutableStateOf(schedule.i("quiet_from", 23).toString()) }
        var quietTo by remember { mutableStateOf(schedule.i("quiet_to", 7).toString()) }
        var tz by remember { mutableStateOf(schedule.i("tz_minutes", 180).toString()) }
        val hours = (0..23).map { Option(it.toString(), "%02d:00".format(it)) }
        val zoneOptions = (if (zones.contains(schedule.i("tz_minutes", 180))) zones else zones + schedule.i("tz_minutes", 180)).map {
            val sign = if (it < 0) "-" else "+"
            val abs = kotlin.math.abs(it)
            Option(it.toString(), "UTC$sign%02d:%02d".format(abs / 60, abs % 60))
        }
        PanelCard {
            H3("Синхронизация при запуске")
            SmallText("Выключено: после запуска панели сразу ничего не синхронизируется, просто идёт обычный отсчёт до следующего прохода. Включено: первый проход стартует через несколько секунд после запуска. Изменение действует со следующего запуска панели.")
            SwitchLine("Запускать проход при старте", sync.b("on_start"), { value ->
                onAct("/api/native/settings/sync-start", JSONObject().put("enabled", value)) {}
            }, if (!sync.b("available")) "Фоновая синхронизация выключена или Telegram API не настроен" else null)
        }
        Spacer(Modifier.height(12.dp))
        PanelCard {
            H3("Расписание")
            SmallText("Меняется без перезапуска: новый интервал применяется к следующему ожиданию, тихие часы проверяются перед каждым проходом.")
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppField(minutes, { minutes = it.filter { ch -> ch.isDigit() } }, label = "Интервал между проходами, минут", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
                AppField(jitter, { jitter = it.filter { ch -> ch.isDigit() } }, label = "Случайный разброс, %", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
            }
            Spacer(Modifier.height(6.dp))
            SwitchLine("Тихие часы", quiet, { quiet = it }, "Не запускать фоновые проходы в выбранном окне.")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppSelect(quietFrom, hours, { quietFrom = it }, label = "С", modifier = Modifier.weight(1f))
                AppSelect(quietTo, hours, { quietTo = it }, label = "До", modifier = Modifier.weight(1f))
                AppSelect(tz, zoneOptions, { tz = it }, label = "Пояс", modifier = Modifier.weight(1f))
            }
            Spacer(Modifier.height(10.dp))
            AppButton(if (busy) "Сохраняем…" else "Сохранить расписание", {
                val body = JSONObject().put("minutes", minutes.toIntOrNull() ?: 0).put("jitter", jitter.toIntOrNull() ?: 0)
                    .put("quiet", quiet).put("quiet_from", quietFrom.toIntOrNull() ?: 23)
                    .put("quiet_to", quietTo.toIntOrNull() ?: 7).put("tz_minutes", tz.toIntOrNull() ?: 0)
                onAct("/api/native/settings/sync-schedule", body) {}
            }, enabled = !busy, modifier = Modifier.fillMaxWidth())
        }
    }
}

@Composable
private fun DataTab(nav: Navigator, data: JSONObject, busy: Boolean, reloadKey: Int, onAct: (String, JSONObject?, () -> Unit) -> Unit) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var exportLines by remember { mutableStateOf<List<String>>(emptyList()) }
    var exportErr by remember { mutableStateOf<String?>(null) }
    var exportFile by remember { mutableStateOf("") }
    var importLines by remember { mutableStateOf<List<String>>(emptyList()) }
    var importErr by remember { mutableStateOf<String?>(null) }
    var conflict by remember { mutableStateOf<JSONObject?>(null) }
    var holderName by remember { mutableStateOf("") }
    var holderBytes by remember { mutableStateOf<ByteArray?>(null) }
    var packageName by remember { mutableStateOf("") }
    var packageBytes by remember { mutableStateOf<ByteArray?>(null) }
    var packagePassword by remember { mutableStateOf("") }
    var packageMsg by remember { mutableStateOf<String?>(null) }
    var packageErr by remember { mutableStateOf<String?>(null) }
    val pickHolder = rememberFilePicker("*/*") { name, bytes -> holderName = name; holderBytes = bytes; importErr = null }
    val pickPackage = rememberFilePicker("*/*") { name, bytes -> packageName = name; packageBytes = bytes; packageErr = null }

    PanelCard {
        H3("Перенос и резервные копии")
        SmallText("Архив .holder зашифрован ключом хранилища и лежит в папке Files/Panel (на Android — Sfera Panel/Files/Panel). При импорте текущие данные сохраняются: аккаунты с тем же номером пропускаются, новые добавляются. Перед слиянием создаётся копия holder.db.bak.")
        Spacer(Modifier.height(10.dp))
        AppButton(if (busy) "Экспортируем…" else "Экспортировать панель", {
            if (!busy) {
                exportErr = null; exportLines = emptyList(); exportFile = ""
                scope.launch {
                    val r = Api.postEmpty("/api/native/settings/export")
                    if (r.ok) {
                        exportLines = r.arr("lines").strings()
                        exportFile = r.s("download")
                        Messenger.show(r.notice() ?: "Экспорт готов")
                    } else exportErr = r.errorOr()
                }
            }
        }, modifier = Modifier.fillMaxWidth())
        exportErr?.let { Spacer(Modifier.height(6.dp)); NoticeBox(it, "error") }
        if (exportLines.isNotEmpty()) {
            Spacer(Modifier.height(6.dp))
            NoticeBox(exportLines.joinToString(" · "), "notice")
            if (exportFile.isNotBlank()) {
                Spacer(Modifier.height(6.dp))
                AppButton("Скачать архив", {
                    scope.launch {
                        val outcome = Api.download("/settings/exports/$exportFile", suggested = exportFile, kind = Storage.KIND_PANEL)
                        if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
                    }
                }, kind = ButtonKind.Secondary, mini = true)
            }
        }
        Spacer(Modifier.height(12.dp))
        FilePickerRow("Архив .holder для импорта", holderName, { pickHolder() }) { holderName = ""; holderBytes = null }
        Spacer(Modifier.height(8.dp))
        AppButton("Импортировать и слить", {
            val bytes = holderBytes
            if (bytes == null) {
                importErr = "Выберите файл .holder"
            } else {
                importErr = null; importLines = emptyList()
                scope.launch {
                    val r = Api.upload("/api/native/settings/import", emptyMap(), bytes, holderName)
                    if (!r.ok) { importErr = r.errorOr(); return@launch }
                    if (r.s("kind") == "conflicts") {
                        conflict = r.data
                    } else {
                        importLines = r.arr("lines").strings()
                        if (importLines.isEmpty()) importLines = listOf(r.notice() ?: "Импорт завершён")
                        Messenger.show("Импорт завершён")
                    }
                }
            }
        }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
        importErr?.let { Spacer(Modifier.height(6.dp)); NoticeBox(it, "error") }
        if (importLines.isNotEmpty()) {
            Spacer(Modifier.height(6.dp))
            NoticeBox(importLines.joinToString(" · "), "notice")
        }

        Spacer(Modifier.height(14.dp))
        H3("Импорт Telethon-пакета")
        SmallText("Пакет, созданный экспортом панели. Свои аккаунты распознаются по telegram_id и не дублируются.")
        Spacer(Modifier.height(8.dp))
        FilePickerRow("Архив пакета (.zip)", packageName, { pickPackage() }) { packageName = ""; packageBytes = null }
        Spacer(Modifier.height(8.dp))
        AppField(packagePassword, { packagePassword = it }, label = "Пароль пакета", placeholder = "если архив защищён", password = true)
        Spacer(Modifier.height(8.dp))
        AppButton("Импортировать пакет", {
            val bytes = packageBytes
            if (bytes == null) {
                packageErr = "Выберите архив пакета"
            } else {
                packageErr = null; packageMsg = null
                scope.launch {
                    val r = Api.upload("/api/native/import/package", mapOf("password" to packagePassword), bytes, packageName, "application/zip")
                    if (r.ok) {
                        val added = r.i("added_accounts")
                        packageMsg = r.notice() ?: "Пакет импортирован" + if (added > 0) " · добавлено: $added" else ""
                        Messenger.show(packageMsg!!)
                    } else packageErr = r.errorOr()
                }
            }
        }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
        packageErr?.let { Spacer(Modifier.height(6.dp)); NoticeBox(it, "error") }
        packageMsg?.let { Spacer(Modifier.height(6.dp)); NoticeBox(it, "notice") }

        val exports = data.arr("exports").objects()
        if (exports.isNotEmpty()) {
            Spacer(Modifier.height(12.dp))
            H3("Готовые архивы")
            exports.forEach { item ->
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(item.s("name"), style = TextStyle(fontSize = 13.5.sp, fontWeight = FontWeight.Medium, color = p.text))
                        SmallText("${item.i("size_kb")} КБ · ${item.s("at")}")
                    }
                    AppButton("Скачать", {
                        scope.launch {
                            val outcome = Api.download("/settings/exports/${item.s("name")}", suggested = item.s("name"), kind = Storage.KIND_PANEL)
                            if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
                        }
                    }, kind = ButtonKind.Secondary, mini = true)
                }
            }
        }
    }

    val conflictData = conflict
    if (conflictData != null) {
        ModalDialog("Найдены совпадения", { conflict = null }) {
            Muted("В архиве аккаунтов: ${conflictData.i("accounts")}, из них уже есть в панели: ${conflictData.i("total")}.")
            conflictData.arr("conflicts").strings().forEach { SmallText("• $it") }
            val more = conflictData.i("more")
            if (more > 0) SmallText("и ещё $more")
            conflictData.arr("warnings").strings().forEach { NoticeBox(it, "warn") }
            Spacer(Modifier.height(8.dp))
            Muted("Что сделать с совпадающими аккаунтами?")
            Spacer(Modifier.height(8.dp))
            val pending = conflictData.s("token")
            val filename = conflictData.s("filename")
            fun confirm(policy: String) {
                conflict = null
                scope.launch {
                    val r = Api.post("/api/native/settings/import/confirm", JSONObject().put("pending", pending).put("policy", policy).put("filename", filename))
                    if (r.ok) {
                        if (policy == "cancel") {
                            importLines = listOf("Импорт отменён. Данные не изменены.")
                        } else {
                            importLines = r.arr("lines").strings()
                            if (importLines.isEmpty()) importLines = listOf(r.notice() ?: "Импорт завершён")
                            Messenger.show("Импорт завершён")
                        }
                    } else importErr = r.errorOr()
                }
            }
            Column(verticalArrangement = Arrangement.spacedBy(7.dp)) {
                AppButton("Пропустить совпадающие", { confirm("skip") }, modifier = Modifier.fillMaxWidth())
                AppButton("Перезаписать существующие", { confirm("overwrite") }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
                AppButton("Импортировать как копии", { confirm("copies") }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
                AppButton("Отмена", { confirm("cancel") }, kind = ButtonKind.Link, modifier = Modifier.fillMaxWidth())
            }
        }
    }

    Spacer(Modifier.height(12.dp))
    val storage = data.o("storage") ?: JSONObject()
    key(reloadKey) {
        var backupHours by remember { mutableStateOf(storage.i("backup_hours", 12).toString()) }
        var backupKeep by remember { mutableStateOf(storage.i("backup_keep", 7).toString()) }
        var logDays by remember { mutableStateOf(storage.i("log_days", 7).toString()) }
        var logRows by remember { mutableStateOf(storage.i("log_rows", 20000).toString()) }
        var sessionTtl by remember { mutableStateOf(storage.i("session_ttl_hours", 12).toString()) }
        var cutSessions by remember { mutableStateOf(false) }
        PanelCard {
            H3("Хранение и сессии")
            SmallText("Журнал и резервные копии чистятся при запуске и при сохранении этих настроек.")
            Spacer(Modifier.height(8.dp))
            AppField(backupHours, { backupHours = it.filter { c -> c.isDigit() } }, label = "Копии каждые, ч", keyboardType = KeyboardType.Number)
            Spacer(Modifier.height(8.dp))
            AppField(backupKeep, { backupKeep = it.filter { c -> c.isDigit() } }, label = "Хранить копий", keyboardType = KeyboardType.Number)
            Spacer(Modifier.height(8.dp))
            AppField(logDays, { logDays = it.filter { c -> c.isDigit() } }, label = "Журнал, дней (0 — без срока)", keyboardType = KeyboardType.Number)
            Spacer(Modifier.height(8.dp))
            AppField(logRows, { logRows = it.filter { c -> c.isDigit() } }, label = "Строк журнала", keyboardType = KeyboardType.Number)
            Spacer(Modifier.height(8.dp))
            AppField(sessionTtl, { sessionTtl = it.filter { c -> c.isDigit() } }, label = "Сессия панели, ч", keyboardType = KeyboardType.Number)
            Spacer(Modifier.height(4.dp))
            SwitchLine("Завершить все сессии панели", cutSessions, { cutSessions = it }, "После сохранения придётся войти заново.")
            Spacer(Modifier.height(8.dp))
            AppButton(if (busy) "Сохраняем…" else "Сохранить", {
                val body = JSONObject()
                    .put("backup_hours", backupHours).put("backup_keep", backupKeep)
                    .put("log_days", logDays).put("log_rows", logRows)
                    .put("session_ttl_hours", sessionTtl).put("cut_sessions", cutSessions)
                onAct("/api/native/settings/storage", body) {}
            }, enabled = !busy, modifier = Modifier.fillMaxWidth())
        }
    }

    Spacer(Modifier.height(12.dp))
    val specs = data.arr("limits").objects()
    key(reloadKey) {
        var map by remember { mutableStateOf(specs.associate { it.s("key") to specValue(it) }) }
        PanelCard {
            H3("Лимиты")
            SmallText("Значения применяются сразу, без перезапуска. Рядом показан источник: панель, .env или значение по умолчанию.")
            Spacer(Modifier.height(8.dp))
            specs.forEach { spec ->
                val k = spec.s("key")
                AppField(
                    map[k] ?: "", { v -> map = map + (k to v) },
                    label = spec.s("title") + if (spec.s("unit").isNotBlank()) ", ${spec.s("unit")}" else "",
                    keyboardType = KeyboardType.Decimal,
                )
                val rec = spec.opt("recommended")?.takeIf { it != JSONObject.NULL }?.toString() ?: ""
                SmallText("источник: ${spec.s("source")}" + if (rec.isNotBlank() && rec != "0" && rec != "0.0") " · рекомендуем до $rec" else "")
                Spacer(Modifier.height(6.dp))
            }
            Spacer(Modifier.height(2.dp))
            NoticeBox("Больше аккаунтов = дольше импорт и выше риск лимитов Telegram.", "warn")
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppButton("Сохранить лимиты", {
                    val body = JSONObject()
                    map.forEach { (k, v) -> body.put(k, v) }
                    onAct("/api/native/settings/limits", body) {}
                }, enabled = !busy, modifier = Modifier.weight(1f))
                AppButton("Сбросить", {
                    onAct("/api/native/settings/limits", JSONObject().put("reset_limits", "1")) {}
                }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.weight(1f))
            }
        }
    }

    Spacer(Modifier.height(12.dp))
    key(reloadKey) {
        val maintenance = data.o("maintenance") ?: JSONObject()
        var enabled by remember { mutableStateOf(maintenance.b("enabled")) }
        var hours by remember { mutableStateOf(maintenance.i("hours", 24).toString()) }
        var walMb by remember { mutableStateOf(maintenance.i("wal_mb", 64).toString()) }
        var vacuumPct by remember { mutableStateOf(maintenance.i("vacuum_pct", 25).toString()) }
        PanelCard {
            H3("Обслуживание базы")
            SmallText("Работает автоматически в тихие часы и когда нет активных задач. Перед VACUUM создаётся бэкап.")
            Spacer(Modifier.height(6.dp))
            SwitchLine("Авто-обслуживание", enabled, { enabled = it }, "checkpoint, VACUUM и чистка старых данных.")
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                AppField(hours, { hours = it.filter { c -> c.isDigit() } }, label = "Интервал, ч", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
                AppField(walMb, { walMb = it.filter { c -> c.isDigit() } }, label = "Порог WAL, МБ", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
                AppField(vacuumPct, { vacuumPct = it.filter { c -> c.isDigit() } }, label = "Свободных страниц, %", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
            }
            Spacer(Modifier.height(8.dp))
            AppButton(if (busy) "Сохраняем…" else "Сохранить", {
                onAct("/api/native/settings/maintenance", JSONObject().put("enabled", enabled).put("hours", hours).put("wal_mb", walMb).put("vacuum_pct", vacuumPct)) {}
            }, enabled = !busy, modifier = Modifier.fillMaxWidth())
            val st = maintenance.o("state") ?: JSONObject()
            Spacer(Modifier.height(8.dp))
            SmallText("Последний запуск: ${st.s("last_run").ifBlank { "—" }} · VACUUM: ${st.s("last_vacuum").ifBlank { "—" }} · результат: ${st.s("last_result").ifBlank { "—" }}")
            Spacer(Modifier.height(8.dp))
            AppButton("Открыть диагностику", { nav.push(Screen.Diagnostics(5)) }, kind = ButtonKind.Secondary, mini = true)
        }
    }
}

private fun specValue(spec: JSONObject): String {
    if (!spec.has("value") || spec.isNull("value")) return ""
    val raw = spec.get("value")
    return if (raw is Number) {
        val d = raw.toDouble()
        if (d == d.toLong().toDouble()) d.toLong().toString() else d.toString()
    } else raw.toString()
}

@Composable
fun SettingsScreen(nav: Navigator, ui: HolderUi, initialTab: Int) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(initialTab.coerceIn(0, 3)) }
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var notice by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var checkedOverride by remember { mutableStateOf<JSONObject?>(null) }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/settings")
        if (r.ok) {
            data = r.data
            loadError = null
        } else loadError = r.error
    }

    fun act(path: String, body: JSONObject?, onOk: () -> Unit = {}) {
        if (busy) return
        busy = true; error = null; notice = null
        scope.launch {
            val r = if (body == null) Api.postEmpty(path) else Api.post(path, body)
            busy = false
            if (r.ok) {
                notice = r.notice()
                r.notice()?.let { Messenger.show(it) }
                r.warning()?.let { Messenger.show(it, true) }
                r.o("checked")?.let { checkedOverride = it }
                reload++
                onOk()
            } else {
                error = r.errorOr()
                Messenger.show(error!!, true)
            }
        }
    }

    ScreenBody {
        H1("Настройки")
        BackLink("Профили устройств — импорт списка, резервирование и чекер →") { nav.push(Screen.DeviceProfiles) }
        Spacer(Modifier.height(6.dp))
        AccountNotices(error, notice, null)
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            val tabs = listOf("Оформление", "Сеть", "Синхронизация", "Данные")
            tabs.forEachIndexed { index, title -> ChipButton(title, tab == index) { tab = index } }
        }
        when (tab) {
            0 -> LookTab(ui)
            else -> {
                val d = data
                if (d == null) {
                    if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
                } else when (tab) {
                    1 -> NetworkTab(d, busy, checkedOverride, { path, body, onOk -> act(path, body, onOk) })
                    2 -> SyncTab(d, busy, { path, body, onOk -> act(path, body, onOk) })
                    else -> DataTab(nav, d, busy, reload, { path, body, onOk -> act(path, body, onOk) })
                }
            }
        }
        Spacer(Modifier.height(16.dp))
        val info = data
        if (info != null) {
            Text(
                "Holder Sfera v${info.s("app_version")} · парсер TData ${info.s("parser_version")}",
                modifier = Modifier.fillMaxWidth(), style = TextStyle(fontSize = 11.5.sp, color = p.muted),
                textAlign = androidx.compose.ui.text.style.TextAlign.Center,
            )
        }
    }
}
