package com.tufajd.holdersfera

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder

private fun enc(v: String): String = URLEncoder.encode(v, "UTF-8")

@Composable
fun StatCard(
    title: String,
    value: String,
    valueColor: Color? = null,
    small: String = "",
    extra: String = "",
    extraColor: Color? = null,
    extraPulse: Boolean = false,
    onClick: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val p = Pal()
    val valueStyle = if (valueColor != null) TextStyle(fontSize = 19.sp, fontWeight = FontWeight.SemiBold, color = valueColor, lineHeight = 23.sp)
    else TextStyle(fontSize = 19.sp, fontWeight = FontWeight.SemiBold, color = p.text, lineHeight = 23.sp)
    GlassCard(modifier = modifier, onClick = onClick, padding = 14.dp) {
        Text(title, style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium, color = p.muted))
        Spacer(Modifier.height(5.dp))
        Text(value.replace(" · ", " ·\u00A0"), style = valueStyle, maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (small.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(small, style = TextStyle(fontSize = 11.5.sp, lineHeight = 15.sp, color = p.muted))
        }
        if (extra.isNotBlank()) {
            Spacer(Modifier.height(3.dp))
            val alpha = if (extraPulse) rememberPulseAlpha() else 1f
            Text(extra, style = TextStyle(fontSize = 11.5.sp, lineHeight = 15.sp, color = (extraColor ?: p.muted).copy(alpha = alpha)))
        }
    }
}

@Composable
private fun rememberPulseAlpha(): Float {
    if (LocalAppFocused.current) {
        val t = rememberInfiniteTransition(label = "pulse")
        val a by t.animateFloat(
            initialValue = 0.35f, targetValue = 1f,
            animationSpec = infiniteRepeatable(tween(780), RepeatMode.Reverse), label = "a",
        )
        return a
    }
    // Вне фокуса пульсация шагает раз в секунду, а не каждый кадр.
    var a by remember { mutableStateOf(1f) }
    LaunchedEffect(Unit) {
        var high = false
        while (true) {
            delay(1000L)
            high = !high
            a = if (high) 1f else 0.35f
        }
    }
    return a
}

@Composable
private fun HeatCell(cell: JSONObject, modifier: Modifier, nav: Navigator) {
    val p = Pal()
    val kind = cell.s("kind", "account")
    if (kind == "next") {
        Box(
            modifier = modifier.aspectRatio(1f).clip(RoundedCornerShape(6.dp))
                .background(p.raise).border(1.dp, p.line, RoundedCornerShape(6.dp))
                .clickable { nav.reset(Screen.Accounts) },
            contentAlignment = Alignment.Center,
        ) {
            Text("+${cell.i("rest")}", style = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = p.accent))
        }
        return
    }
    val level = cell.s("level", "idle")
    val target = when (level) {
        "ok" -> p.ok
        "warn" -> p.warn
        "err" -> p.err
        "unknown" -> Color.Transparent
        else -> p.line
    }
    val color by animateColorAsState(target, tween(420), label = "heat")
    Box(
        modifier = modifier.aspectRatio(1f).clip(RoundedCornerShape(6.dp))
            .background(color)
            .border(1.dp, if (level == "unknown") p.orange else color.copy(alpha = 0.5f), RoundedCornerShape(6.dp))
            .clickable { nav.push(Screen.Account(cell.i("id"))) },
    ) {
        if (cell.b("quarantine")) {
            Canvas(Modifier.matchParentSize()) {
                val step = size.width / 3f
                var x = -size.height
                while (x < size.width) {
                    drawLine(Color.White.copy(alpha = 0.55f), Offset(x, size.height), Offset(x + size.height, 0f), strokeWidth = 1.5f * density)
                    x += step
                }
            }
        }
    }
}

@Composable
private fun HeatLegend() {
    val p = Pal()
    @OptIn(ExperimentalLayoutApi::class)
    FlowRow(
        modifier = Modifier.fillMaxWidth().padding(top = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        LegendItem(p.ok, "в порядке")
        LegendItem(p.warn, "риск")
        LegendItem(null, "дата регистрации не определена", outline = p.orange)
        LegendItem(p.err, "забанен")
        LegendItem(p.line, "не авторизован")
        LegendItem(p.line, "карантин — штриховка", striped = true)
    }
}

@Composable
private fun LegendItem(color: Color?, text: String, outline: Color? = null, striped: Boolean = false) {
    val p = Pal()
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
        Box(
            Modifier.size(11.dp).clip(RoundedCornerShape(3.dp))
                .background(color ?: Color.Transparent)
                .border(1.dp, outline ?: (color ?: p.line), RoundedCornerShape(3.dp)),
        ) {
            if (striped) {
                Canvas(Modifier.matchParentSize()) {
                    drawLine(Color.White.copy(alpha = 0.6f), Offset(0f, size.height), Offset(size.width, 0f), strokeWidth = 1.2f * density)
                }
            }
        }
        Text(text, style = TextStyle(fontSize = 11.5.sp, color = p.muted))
    }
}

@Composable
private fun AttentionRow(account: JSONObject, nav: Navigator) {
    val p = Pal()
    val color = account.s("custom_color")
    val avatarUrl = account.s("avatar_url")
    val initial = account.s("display_name").lstripChars()
    Row(
        modifier = Modifier.fillMaxWidth().height(IntrinsicSize.Min)
            .clickable { nav.push(Screen.Account(account.i("id"))) },
    ) {
        if (color.isNotBlank()) {
            Box(Modifier.width(4.dp).fillMaxHeight().background(hexColor(color, p.accent)))
        }
        Row(
            modifier = Modifier.weight(1f).padding(horizontal = 10.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            AvatarView(avatarUrl, initial, 38.dp)
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    val emoji = account.s("custom_emoji")
                    Text(
                        (if (emoji.isNotBlank()) "$emoji " else "") + account.s("display_name"),
                        modifier = Modifier.weight(1f),
                        style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text),
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                    )
                    Dot(p.warn, 8.dp)
                }
                Spacer(Modifier.height(3.dp))
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    StateBadge(account.s("badge_status", "ok"), account.s("badge", ""))
                    if (account.b("quarantine")) Badge("карантин", "risk")
                    val tag = account.s("custom_tag")
                    if (tag.isNotBlank()) Badge(tag, "muted")
                }
                val username = account.s("username")
                if (username.isNotBlank()) {
                    Spacer(Modifier.height(3.dp))
                    Text("@$username", style = TextStyle(fontSize = 12.sp, color = p.muted), maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                val reason = account.s("reason")
                if (reason.isNotBlank()) {
                    Spacer(Modifier.height(3.dp))
                    Text(reason, style = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, color = p.muted), maxLines = 3, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }
}

private fun String.lstripChars(): String = this.trimStart('@', '+', '•', ' ').take(1).uppercase().ifBlank { "?" }

@Composable
private fun DividerLine() {
    Box(Modifier.fillMaxWidth().height(1.dp).background(Pal().line.copy(alpha = 0.4f)))
}

@Composable
fun DashboardScreen(nav: Navigator) {
    val p = Pal()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    val focused = LocalAppFocused.current
    LaunchedEffect(focused, reload) {
        // В фоне сервер не опрашиваем, но первый запрос делаем всегда: окно,
        // открытое без фокуса, не должно стоять пустым до клика.
        while (true) {
            val r = Api.get("/api/native/dashboard")
            if (r.ok) {
                data = r.data
                error = null
            } else if (data == null) {
                error = r.error
            }
            if (!focused) break
            val syncing = r.ok && (r.data.o("sync")?.b("sync_busy") == true)
            delay(if (syncing) 1200 else 6000)
        }
    }

    fun syncAction(action: String) {
        if (busy) return
        busy = true
        scope.launch {
            val r = Api.postEmpty("/api/native/sync/$action")
            busy = false
            if (r.ok) {
                // «Продолжить синхронизацию» с обзора снимает и блокировку сети из трея.
                if (action == "resume") NetGate.halted = false
                reload++
            } else Messenger.show(r.errorOr(), true)
        }
    }

    ScreenBody {
        H1("Обзор")
        val d = data
        if (d == null) {
            if (error != null) ErrorBox(error!!) { reload++ } else LoadingView()
            return@ScreenBody
        }
        if (!d.b("api_configured")) {
            NoticeBox("Telegram API не настроен: добавьте TG_API_ID и TG_API_HASH в .env и перезапустите приложение. Пока работают только папки и журнал.", "warn")
        }
        val problems = d.o("problems") ?: JSONObject()
        val stats = d.o("stats") ?: JSONObject()
        val net = d.o("net") ?: JSONObject()
        val sync = d.o("sync") ?: JSONObject()
        val sev = problems.s("severity", "ok")

        Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            StatCard(
                "Состояние", problems.s("label", "Всё в порядке"),
                valueColor = when (sev) { "ok" -> p.ok; "warning" -> p.warn; else -> p.err },
                small = if (problems.i("total") > 0) {
                    (if (problems.i("critical") > 0) "критических: ${problems.i("critical")}" else "предупреждений: ${problems.i("warning")}") + " · разобрать →"
                } else "нажмите, чтобы открыть диагностику",
                onClick = { nav.push(Screen.Diagnostics(1)) }, modifier = Modifier.weight(1f).fillMaxHeight(),
            )
            StatCard("Ядро", "работает", p.ok, "pid ${d.i("pid")}", modifier = Modifier.weight(1f).fillMaxHeight())
        }
        Spacer(Modifier.height(10.dp))
        Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val check = net.o("check")
            val netSmall = listOf(net.s("detail").takeIf { it.isNotBlank() } ?: "", when {
                check == null -> "не проверено"
                check.b("ok") -> "онлайн · проверено ${check.s("seconds")} с"
                else -> "офлайн · проверено ${check.s("seconds")} с"
            }).filter { it.isNotBlank() }.joinToString(" · ")
            StatCard(
                "Сеть", net.s("title", "прямой"),
                small = netSmall,
                extraColor = if (check == null) p.muted else if (check.b("ok")) p.ok else p.err,
                modifier = Modifier.weight(1f).fillMaxHeight(),
            )
            StatCard(
                "Аккаунты", "${stats.i("ready")} / ${stats.i("total")}", small = "готовы / всего",
                extra = if (stats.i("limited") > 0) "ограничены: ${stats.i("limited")}" else "",
                extraColor = if (stats.i("limited") > 0) p.warn else p.muted,
                onClick = { nav.reset(Screen.Accounts) }, modifier = Modifier.weight(1f).fillMaxHeight(),
            )
        }
        Spacer(Modifier.height(10.dp))
        Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val last = sync.o("last_sync")
            val statusRu = sync.o("status_ru")
            val st = last?.s("status") ?: ""
            val stLabel = if (st.isNotBlank()) (statusRu?.s(st, st) ?: st) else "ещё не было"
            val state = sync.o("state") ?: JSONObject()
            val stateLine = when {
                sync.b("sync_paused") -> "остановлена" + (if (sync.b("sync_interrupted")) " · проход прерван" else if (!sync.isNull("sync_left")) " · осталось ${Fmt.duration(sync.l("sync_left"))}" else "")
                sync.b("sync_busy") -> "идёт проверка"
                sync.s("next_sync_at").isNotBlank() -> "следующая " + Fmt.abs(sync.s("next_sync_at"))
                sync.b("sync_enabled") -> "каждые ${sync.i("sync_interval")} мин"
                sync.b("sync_available") -> "фон выключен"
                else -> "недоступна"
            }
            val small = if (last != null) {
                "${Fmt.abs(last.s("finished_at").ifBlank { last.s("started_at") })} · ок ${last.i("accounts_ok")}, ошибок ${last.i("accounts_failed")}"
            } else "фоновая проверка аккаунтов"
            StatCard(
                "Синхронизация",
                stLabel,
                valueColor = if (last == null) p.muted else if (st == "succeeded") p.ok else p.warn,
                small = small, extra = stateLine,
                extraColor = if (sync.b("sync_paused")) p.warn else if (sync.b("sync_busy")) p.accent else p.muted,
                extraPulse = sync.b("sync_busy"),
                modifier = Modifier.weight(1f).fillMaxHeight(),
            )
            StatCard("Хранилище", "открыто", p.ok, "ключ в памяти, сессии зашифрованы", modifier = Modifier.weight(1f).fillMaxHeight())
        }

        H2("Состояние фермы")
        GlassCard(padding = 12.dp) {
            val heat = d.arr("heat").objects()
            if (heat.isEmpty()) {
                Muted("Аккаунтов пока нет.")
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    heat.chunked(10).forEach { row ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                            row.forEach { cell -> HeatCell(cell, Modifier.weight(1f), nav) }
                            repeat(10 - row.size) { Spacer(Modifier.weight(1f)) }
                        }
                    }
                }
                HeatLegend()
            }
        }

        val attention = d.arr("attention").objects()
        val attentionTotal = d.i("attention_total")
        val accountsTotal = d.i("accounts_total")
        H2("Требуют внимания" + if (attentionTotal > 0) " · $attentionTotal" else "")
        if (attention.isNotEmpty()) {
            PanelCard(padding = 0.dp) {
                attention.forEachIndexed { index, acc ->
                    if (index > 0) DividerLine()
                    AttentionRow(acc, nav)
                }
            }
            if (accountsTotal > attention.size) {
                Spacer(Modifier.height(6.dp))
                BackLink("Все аккаунты ($accountsTotal) →") { nav.reset(Screen.Accounts) }
            }
        } else if (accountsTotal > 0) {
            Muted("Аккаунтов, требующих внимания, нет.")
            Spacer(Modifier.height(4.dp))
            BackLink("Все аккаунты ($accountsTotal) →") { nav.reset(Screen.Accounts) }
        } else {
            Muted("Пока ни одного аккаунта.")
        }

        Spacer(Modifier.height(16.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton("Добавить аккаунт", { nav.push(Screen.AddAccount) }, modifier = Modifier.weight(1f))
            if (sync.b("sync_available")) {
                AppButton(
                    if (sync.b("sync_busy")) "Синхронизация идёт…" else "Синхронизировать сейчас",
                    { syncAction("run") }, kind = ButtonKind.Secondary,
                    enabled = !busy && !sync.b("sync_busy"), modifier = Modifier.weight(1f),
                )
            }
            if (sync.b("sync_can_pause")) {
                val paused = sync.b("sync_paused")
                val label = when {
                    paused -> "Продолжить синхронизацию"
                    sync.b("sync_busy") -> "Остановить синхронизацию"
                    else -> "Остановить таймер"
                }
                AppButton(
                    label,
                    { syncAction(if (paused) "resume" else "pause") },
                    kind = if (paused) ButtonKind.Secondary else ButtonKind.Danger,
                    enabled = !busy, modifier = Modifier.weight(1f),
                )
            }
        }

        H2("Последние события")
        GlassCard(padding = 4.dp) {
            val events = d.arr("events").objects()
            if (events.isEmpty()) {
                Box(Modifier.padding(12.dp)) { Muted("пусто") }
            } else {
                events.forEachIndexed { index, ev ->
                    if (index > 0) DividerLine()
                    val lvl = ev.s("level", "info")
                    Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 9.dp), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(Fmt.rel(ev.s("ts")), modifier = Modifier.width(86.dp), style = TextStyle(fontSize = 11.5.sp, color = p.muted))
                        Box(Modifier.padding(top = 5.dp)) {
                            if (lvl == "warn" || lvl == "error") Badge(lvl, if (lvl == "error") "err" else "warn")
                            else Dot(p.accent, 7.dp)
                        }
                        Column(Modifier.weight(1f)) {
                            Text(ev.s("text"), style = TextStyle(fontSize = 13.sp, lineHeight = 18.sp, color = p.text))
                            val meta = ev.s("meta")
                            if (meta.isNotBlank()) SmallText(meta)
                        }
                    }
                }
            }
        }
        Spacer(Modifier.height(18.dp))
        Text(
            "© Holder Sfera · нативная версия", modifier = Modifier.fillMaxWidth(),
            style = TextStyle(fontSize = 11.5.sp, color = p.muted), textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
    }
}

// ------------------------------------------------------------------ accounts

@Composable
private fun SelectBox(checked: Boolean, onToggle: () -> Unit) {
    val p = Pal()
    val shape = RoundedCornerShape(7.dp)
    Box(
        modifier = Modifier.size(24.dp).clip(shape)
            .background(if (checked) p.accent else p.raise.copy(alpha = 0.6f))
            .border(1.dp, if (checked) p.accent else p.line, shape)
            .clickable { onToggle() },
        contentAlignment = Alignment.Center,
    ) {
        if (checked) androidx.compose.material3.Icon(Icons.Default.Check, contentDescription = null, tint = p.onAccent, modifier = Modifier.size(16.dp))
    }
}

@Composable
private fun AccountListRow(acc: JSONObject, selected: Boolean, showCheck: Boolean, onOpen: () -> Unit, onToggle: () -> Unit) {
    val p = Pal()
    val color = acc.s("custom_color")
    Row(
        modifier = Modifier.fillMaxWidth().height(IntrinsicSize.Min),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (color.isNotBlank()) Box(Modifier.width(4.dp).fillMaxHeight().background(hexColor(color, p.accent)))
        if (showCheck) {
            Box(Modifier.padding(start = 10.dp)) { SelectBox(selected) { onToggle() } }
        }
        Row(
            modifier = Modifier.weight(1f).clickable { onOpen() }.padding(horizontal = 10.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            AvatarView(acc.s("avatar_url"), acc.s("display_name").lstripChars(), 38.dp)
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    val emoji = acc.s("custom_emoji")
                    Text(
                        (if (emoji.isNotBlank()) "$emoji " else "") + acc.s("display_name"),
                        modifier = Modifier.weight(1f),
                        style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text),
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                    )
                    Dot(when (acc.s("badge_status", "ok")) {
                        "ok" -> p.ok
                        "risk" -> p.warn
                        "banned" -> p.err
                        else -> p.muted
                    }, 8.dp)
                }
                Spacer(Modifier.height(3.dp))
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    StateBadge(acc.s("badge_status", "ok"), acc.s("badge", ""))
                    if (acc.b("quarantine")) Badge("карантин", "risk")
                    val tag = acc.s("custom_tag")
                    if (tag.isNotBlank()) Badge(tag, "muted")
                }
                Spacer(Modifier.height(3.dp))
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    val phone = acc.s("phone").ifBlank { acc.s("phone_masked") }
                    Text(phone, style = TextStyle(fontSize = 12.sp, color = p.muted))
                    val username = acc.s("username")
                    if (username.isNotBlank()) Text("@$username", style = TextStyle(fontSize = 12.sp, color = p.muted))
                    val src = when (acc.s("source_type")) { "string" -> "строка"; "session_file" -> "файл"; "tdata" -> "TData"; else -> "номер" }
                    Badge(src, "muted")
                    acc.arr("folders").objects().forEach { folder ->
                        Badge((folder.s("emoji").let { if (it.isNotBlank()) "$it " else "" }) + folder.s("name"), "info")
                    }
                }
                val reason = acc.s("reason")
                if (reason.isNotBlank()) {
                    Text(
                        reason, modifier = Modifier.padding(top = 3.dp),
                        style = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, color = p.muted),
                        maxLines = 2, overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
private fun AccountCard(acc: JSONObject, nav: Navigator) {
    val p = Pal()
    val levelColor = when (acc.s("level")) { "ok" -> p.ok; "warn" -> p.warn; "err" -> p.err; else -> p.muted }
    val color = acc.s("custom_color")
    GlassCard(modifier = Modifier, onClick = { nav.push(Screen.Account(acc.i("id"))) }, padding = 12.dp, borderColor = if (color.isNotBlank()) hexColor(color, p.accent) else null) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Box {
                AvatarView(acc.s("avatar_url"), acc.s("initial", "?"), 46.dp)
                val emoji = acc.s("custom_emoji")
                if (emoji.isNotBlank()) {
                    Box(Modifier.align(Alignment.BottomEnd).clip(RoundedCornerShape(8.dp)).background(p.panel).padding(horizontal = 3.dp)) {
                        Text(emoji, style = TextStyle(fontSize = 13.sp))
                    }
                }
            }
            Column(Modifier.weight(1f)) {
                Text(acc.s("display_name"), style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text), maxLines = 1, overflow = TextOverflow.Ellipsis)
                val username = acc.s("username")
                Text(if (username.isNotBlank()) "@$username" else acc.s("phone").ifBlank { acc.s("phone_masked") }, style = TextStyle(fontSize = 12.sp, color = p.muted), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        val reason = acc.s("reason")
        if (reason.isNotBlank()) {
            Spacer(Modifier.height(6.dp))
            Text(reason, style = TextStyle(fontSize = 12.sp, color = if (acc.s("badge_status") != "ok") p.warn else p.muted), maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Dot(levelColor, 8.dp)
            Text(acc.s("badge"), style = TextStyle(fontSize = 12.sp, color = p.muted))
        }
        Spacer(Modifier.height(5.dp))
        @OptIn(ExperimentalLayoutApi::class)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            if (acc.b("quarantine")) Badge("карантин", "risk")
            val tag = acc.s("custom_tag")
            if (tag.isNotBlank()) Badge(tag, "muted")
            val folder = acc.s("first_folder")
            if (folder.isNotBlank()) SmallText(folder)
        }
        val checked = acc.s("last_check_at")
        if (checked.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            SmallText("проверено ${Fmt.rel(checked)}")
        }
    }
}

private val viewsPrefs = UiPrefs("holder_views")

private fun loadSavedViews(): List<SavedView> = decodeSavedViews(viewsPrefs.getString("views", null))

private fun saveSavedViews(views: List<SavedView>) {
    viewsPrefs.edit().putString("views", encodeSavedViews(views)).apply()
}

@Composable
fun AccountsScreen(nav: Navigator) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var folder by remember { mutableStateOf<String?>(null) }
    var q by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var sort by remember { mutableStateOf("status") }
    var appliedQ by remember { mutableStateOf("") }
    var appliedStatus by remember { mutableStateOf("") }
    var appliedSort by remember { mutableStateOf("status") }
    var viewMode by remember { mutableStateOf("table") }
    var selected by remember { mutableStateOf(setOf<Int>()) }
    var targetFolder by remember { mutableStateOf("") }
    var showExport by remember { mutableStateOf(false) }
    var savedOpen by remember { mutableStateOf(false) }
    var savedViews by remember { mutableStateOf(loadSavedViews()) }
    var savedName by remember { mutableStateOf("") }
    var savedPick by remember { mutableStateOf("") }

    LaunchedEffect(folder, appliedQ, appliedStatus, appliedSort, reload) {
        var path = "/api/native/accounts?sort=${enc(appliedSort)}"
        if (appliedQ.isNotBlank()) path += "&q=${enc(appliedQ)}"
        if (appliedStatus.isNotBlank()) path += "&status=${enc(appliedStatus)}"
        folder?.let { path += "&folder=${enc(it)}" }
        val r = Api.get(path)
        if (r.ok) {
            data = r.data
            viewMode = r.data.s("view_mode", "table")
            error = null
        } else {
            error = r.error
        }
    }

    fun applySaved() {
        if (savedPick.isBlank()) return
        val v = savedViews.firstOrNull { it.name == savedPick } ?: return
        folder = v.folder.ifBlank { null }
        appliedQ = v.q
        appliedStatus = v.status
        appliedSort = v.sort.ifBlank { "status" }
        q = appliedQ
        status = appliedStatus
        sort = appliedSort
        savedOpen = false
    }

    ScreenBody {
        H1("Аккаунты")
        error?.let { NoticeBox(it, "error") }

        PanelCard(padding = 12.dp) {
            AppField(q, { q = it }, placeholder = "поиск: +1, @username, метка, имя", modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppSelect(
                    status,
                    listOf(Option("", "все статусы"), Option("ok", "в порядке"), Option("risk", "риск"), Option("banned", "забанен"), Option("unauthorized", "не авторизован")),
                    { status = it }, modifier = Modifier.weight(1f),
                )
                AppSelect(
                    sort,
                    listOf(Option("status", "по статусу"), Option("name", "по имени"), Option("checked", "по проверке"), Option("created", "по созданию")),
                    { sort = it }, modifier = Modifier.weight(1f),
                )
            }
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppButton("Найти", {
                    appliedQ = q; appliedStatus = status; appliedSort = sort; selected = emptySet()
                }, modifier = Modifier.weight(1f))
                AppButton("Сбросить", {
                    q = ""; status = ""; sort = "status"; appliedQ = ""; appliedStatus = ""; appliedSort = "status"; folder = null; selected = emptySet()
                }, kind = ButtonKind.Secondary, modifier = Modifier.weight(1f))
            }
        }

        Spacer(Modifier.height(10.dp))
        PanelCard(padding = 12.dp) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().clickable { savedOpen = !savedOpen }) {
                Text("Сохранённые виды", modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                Text(if (savedOpen) "свернуть" else "открыть", style = TextStyle(fontSize = 12.5.sp, color = p.accent, fontWeight = FontWeight.Medium))
            }
            if (savedOpen) {
                Spacer(Modifier.height(8.dp))
                AppField(savedName, { savedName = it }, label = "Название", placeholder = "например, проблемные")
                Spacer(Modifier.height(8.dp))
                AppSelect(
                    savedPick,
                    listOf(Option("", "— выберите сохранённый вид —")) + savedViews.map { Option(it.name, it.name) },
                    { savedPick = it }, label = "Сохранённые виды",
                )
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AppButton("Сохранить текущий вид", {
                        var auto = savedViews.size + 1
                        while (savedViews.any { it.name == "Вид $auto" }) auto++
                        val name = savedName.trim().ifBlank { "Вид $auto" }
                        val v = SavedView(name, folder ?: "", appliedQ, appliedStatus, appliedSort)
                        val at = savedViews.indexOfFirst { it.name == name }
                        savedViews = if (at >= 0) savedViews.toMutableList().also { it[at] = v } else savedViews + v
                        saveSavedViews(savedViews)
                        savedPick = name; savedName = ""
                        Messenger.show("Вид сохранён: $name")
                    }, mini = true, modifier = Modifier.weight(1f))
                    AppButton("Применить", { applySaved() }, kind = ButtonKind.Secondary, mini = true)
                    AppButton("Удалить", {
                        if (savedPick.isNotBlank() && savedViews.any { it.name == savedPick }) {
                            savedViews = savedViews.filterNot { it.name == savedPick }
                            saveSavedViews(savedViews)
                            savedPick = ""
                            Messenger.show("Сохранённый вид удалён")
                        }
                    }, kind = ButtonKind.Danger, mini = true)
                }
            }
        }

        Spacer(Modifier.height(10.dp))
        Segmented(
            listOf(Option("table", "Таблица"), Option("cards", "Карточки")),
            viewMode,
            { mode ->
                viewMode = mode
                scope.launch {
                    val r = Api.post("/api/native/accounts/view", JSONObject().put("view", mode))
                    if (!r.ok) Messenger.show(r.errorOr(), true)
                }
            },
            modifier = Modifier.fillMaxWidth(),
        )

        val d = data
        if (d == null) {
            if (error == null) LoadingView()
            return@ScreenBody
        }
        val counts = d.o("counts") ?: JSONObject()
        Spacer(Modifier.height(10.dp))
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            val selectedFolder = d.opt("selected")
            val curFolder: String? = when {
                selectedFolder == null || selectedFolder == JSONObject.NULL -> null
                else -> selectedFolder.toString()
            }
            ChipButton("Все ${d.i("total")}", folder == null) { folder = null; selected = emptySet() }
            ChipButton("Без папки ${d.i("unfiled")}", curFolder == "none") { folder = "none"; selected = emptySet() }
            d.arr("folders").objects().forEach { f ->
                val fid = f.i("id").toString()
                val count = counts.i(fid)
                ChipButton("${f.s("label")} $count", curFolder == fid) {
                    folder = fid
                    selected = emptySet()
                }
            }
        }

        val filterParts = mutableListOf<String>()
        if (d.s("folder_path").isNotBlank()) filterParts += "папка: ${d.s("folder_path")}"
        if (d.s("q").isNotBlank()) filterParts += "найдено: ${d.arr("accounts").length()} из ${d.i("in_scope")}"
        if (d.s("state_filter").isNotBlank()) filterParts += "статус: ${d.s("state_filter")}"
        if (d.s("sort") != "status") filterParts += "порядок: ${d.s("sort")}"
        if (filterParts.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Muted(filterParts.joinToString(" · "), Modifier.weight(1f), 12)
                Text("сбросить", modifier = Modifier.clickable {
                    folder = null; q = ""; status = ""; sort = "status"; appliedQ = ""; appliedStatus = ""; appliedSort = "status"
                }, style = TextStyle(fontSize = 12.sp, color = p.accent, fontWeight = FontWeight.Medium))
            }
        }

        val accounts = d.arr("accounts").objects()
        Spacer(Modifier.height(10.dp))
        val listSig = listOf(d.s("folder_path"), d.s("q"), d.s("state_filter"), d.s("sort"), d.i("in_scope").toString(), viewMode, accounts.joinToString(",") { it.i("id").toString() }).joinToString("|")
        AnimatedContent(
            targetState = listSig,
            transitionSpec = {
                (fadeIn(tween(220)) + slideInVertically(tween(280)) { it / 22 }) togetherWith
                    (fadeOut(tween(140)) + slideOutVertically(tween(180)) { -it / 28 })
            },
            label = "accounts",
        ) { _ ->
        Column {
        if (accounts.isEmpty()) {
            Muted(
                when {
                    appliedQ.isNotBlank() -> "Ничего не найдено по «$appliedQ»."
                    appliedStatus.isNotBlank() -> "Нет аккаунтов в статусе «$appliedStatus»."
                    d.s("folder_path").isNotBlank() -> "В этой папке пока нет аккаунтов."
                    else -> "Пока ни одного аккаунта."
                },
            )
        } else if (viewMode == "cards") {
            accounts.chunked(2).forEach { pair ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    pair.forEach { acc -> Box(Modifier.weight(1f)) { AccountCard(acc, nav) } }
                    if (pair.size == 1) Spacer(Modifier.weight(1f))
                }
                Spacer(Modifier.height(10.dp))
            }
        } else {
            PanelCard(padding = 0.dp) {
                accounts.forEachIndexed { index, acc ->
                    if (index > 0) DividerLine()
                    val id = acc.i("id")
                    AccountListRow(
                        acc, id in selected, showCheck = true,
                        onOpen = { nav.push(Screen.Account(id)) },
                        onToggle = { selected = if (id in selected) selected - id else selected + id },
                    )
                }
            }
            Spacer(Modifier.height(10.dp))
            val allIds = accounts.map { it.i("id") }
            PanelCard(padding = 12.dp) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SelectBox(selected.isNotEmpty() && allIds.all { it in selected }) {
                        selected = if (allIds.all { it in selected }) emptySet() else allIds.toSet()
                    }
                    Text("Все", style = TextStyle(fontSize = 13.5.sp, color = p.text))
                    Badge("выбрано: ${selected.size}", if (selected.isEmpty()) "muted" else "accent")
                    Spacer(Modifier.weight(1f))
                    AppButton("Экспортировать ${if (selected.isNotEmpty()) "(${selected.size})" else ""}", {
                        if (selected.isEmpty()) Messenger.show("Отметьте аккаунты галочками", true)
                        else showExport = true
                    }, kind = ButtonKind.Secondary, mini = true)
                }
                Spacer(Modifier.height(8.dp))
                AppSelect(
                    targetFolder,
                    listOf(Option("", "— переместить в: —"), Option("none", "Без папки")) +
                        d.arr("folders").objects().map { Option(it.i("id").toString(), it.s("label")) },
                    { targetFolder = it }, modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(8.dp))
                AppButton("Переместить", {
                    if (selected.isEmpty()) {
                        Messenger.show("Выберите аккаунты галочками", true)
                    } else if (targetFolder.isBlank()) {
                        Messenger.show("Выберите папку", true)
                    } else {
                        scope.launch {
                            val body = JSONObject().put("account_ids", JSONArray(selected.toList())).put("folder_id", targetFolder)
                            val r = Api.post("/api/native/accounts/bulk", body)
                            if (r.ok) {
                                Messenger.show("Перенесено аккаунтов: ${r.i("moved")}")
                                selected = emptySet(); targetFolder = ""; reload++
                            } else Messenger.show(r.errorOr(), true)
                        }
                    }
                }, modifier = Modifier.fillMaxWidth())
            }
        }
        }
        }

        Spacer(Modifier.height(14.dp))
        AppButton("Добавить аккаунт", { nav.push(Screen.AddAccount) }, modifier = Modifier.fillMaxWidth())
    }

    if (showExport) {
        ExportDialog(ids = selected.toList(), onDismiss = { showExport = false })
    }
}

@Composable
private fun FormatCard(badge: String, title: String, subtitle: String, active: Boolean, onClick: () -> Unit) {
    val p = Pal()
    val shape = RoundedCornerShape(14.dp)
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp).clip(shape)
            .background(if (active) p.accent.copy(alpha = 0.12f) else p.raise.copy(alpha = 0.45f))
            .border(1.dp, if (active) p.accent else p.line, shape).clickable { onClick() }.padding(12.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Box(
            Modifier.size(38.dp).clip(RoundedCornerShape(10.dp)).background(p.accent.copy(alpha = 0.16f)),
            contentAlignment = Alignment.Center,
        ) { Text(badge, style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.Bold, color = p.accent)) }
        Column(Modifier.weight(1f)) {
            Text(title, style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text))
            SmallText(subtitle)
        }
        if (active) androidx.compose.material3.Icon(Icons.Default.Check, contentDescription = null, tint = p.accent, modifier = Modifier.size(18.dp))
    }
}

@Composable
fun ExportDialog(ids: List<Int>, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    var format by remember { mutableStateOf("telethon") }
    var password by remember { mutableStateOf("") }
    var mode by remember { mutableStateOf("single_common") }
    var busy by remember { mutableStateOf(false) }
    var jobId by remember { mutableStateOf<String?>(null) }
    var job by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var downloaded by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(jobId) {
        val id = jobId ?: return@LaunchedEffect
        while (true) {
            val r = Api.get("/api/native/export/jobs/$id")
            if (r.ok) {
                job = r.data
                val st = r.data.s("status")
                if (st == "completed" || st == "failed" || st == "cancelled") {
                    busy = false
                    break
                }
            } else {
                error = r.error
                busy = false
                break
            }
            delay(700)
        }
    }

    ModalDialog("Экспорт аккаунтов", onDismiss) {
        Muted("Выбрано аккаунтов: ${ids.size}. Формат выбирается один на весь экспорт.")
        Spacer(Modifier.height(8.dp))
        FormatCard("T", "Telethon", "Архив .session с параметрами входа", format == "telethon") { if (!busy) format = "telethon" }
        FormatCard("TG", "TData · Holder", "Офлайн-архив в формате Holder, для Telegram Desktop", format == "tdata") { if (!busy) format = "tdata" }
        Spacer(Modifier.height(8.dp))
        AppField(password, { password = it }, label = if (format == "telethon") "Пароль архива (необязательно)" else "Пароль архива (passcode)", placeholder = "если нужен", password = true)
        if (format == "tdata") {
            Spacer(Modifier.height(8.dp))
            AppSelect(mode, listOf(Option("single_common", "Один общий TData"), Option("separate", "Отдельный TData на каждый аккаунт")), { mode = it }, label = "Режим TData")
        }
        val err = error
        if (err != null) {
            Spacer(Modifier.height(8.dp))
            NoticeBox(err, "error")
        }
        val j = job
        if (j != null) {
            val st = j.s("status")
            val msg = j.s("message")
            val text = when (st) {
                "completed" -> "Экспорт готов"
                "failed" -> "Ошибка: ${j.s("error_code").ifBlank { msg.ifBlank { "экспорт не удался" } }}"
                else -> "Экспорт: выполнено ${j.i("done")} из ${j.i("total")}${if (msg.isNotBlank()) " · $msg" else ""}"
            }
            Spacer(Modifier.height(8.dp))
            NoticeBox(text, if (st == "failed") "error" else if (st == "completed") "notice" else "warn")
            if (st == "completed" && j.b("downloadable")) {
                Spacer(Modifier.height(8.dp))
                AppButton(if (busy) "Скачивание…" else "Скачать архив", {
                    if (!busy) {
                        busy = true
                        scope.launch {
                            val outcome = Api.download("/api/native/export/jobs/${j.s("job_id")}/download", suggested = "holder-export-$format.zip")
                            busy = false
                            if (outcome.ok) {
                                downloaded = outcome.path
                                Messenger.show(
                                    if (outcome.sha256 != null) "Сохранено: ${outcome.path} · SHA-256 ${outcome.sha256.take(16)}…"
                                    else "Сохранено: ${outcome.path}",
                                )
                            } else error = outcome.error
                        }
                    }
                }, enabled = !busy, modifier = Modifier.fillMaxWidth())
            }
        }
        val msg = message
        if (msg != null) {
            Spacer(Modifier.height(8.dp))
            NoticeBox(msg, "notice")
        }
        val donePath = downloaded
        if (donePath != null) {
            Spacer(Modifier.height(8.dp))
            NoticeBox("Файл сохранён: $donePath", "notice")
        }
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton(if (busy && jobId == null) "Запуск…" else "Запустить экспорт", {
                if (!busy) {
                    busy = true; error = null; message = null; job = null; jobId = null; downloaded = null
                    scope.launch {
                        val body = JSONObject().put("account_ids", JSONArray(ids))
                        if (format == "telethon") {
                            if (password.isNotBlank()) body.put("password", password)
                        } else {
                            body.put("passcode", password)
                            body.put("mode", mode)
                        }
                        val r = Api.post(
                            if (format == "telethon") "/api/native/accounts/export/telethon" else "/api/native/accounts/export/tdata",
                            body,
                        )
                        if (r.ok) {
                            jobId = r.s("job_id")
                            message = "Экспорт запущен"
                        } else {
                            busy = false
                            error = r.errorOr()
                        }
                    }
                }
            }, enabled = !busy && ids.isNotEmpty(), modifier = Modifier.weight(1f))
            AppButton("Закрыть", onDismiss, kind = ButtonKind.Secondary)
        }
    }
}

// ------------------------------------------------------------------ add account

@Composable
fun FilePickerRow(label: String, fileName: String, onPick: () -> Unit, onClear: (() -> Unit)? = null) {
    Column {
        Text(label, modifier = Modifier.padding(bottom = 6.dp), style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = Pal().muted))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton(if (fileName.isBlank()) "Выбрать файл" else "Заменить файл", onPick, kind = ButtonKind.Secondary, mini = true)
            Text(fileName.ifBlank { "файл не выбран" }, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 13.sp, color = Pal().muted), maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (fileName.isNotBlank() && onClear != null) {
                AppButton("Убрать", onClear, kind = ButtonKind.Link, mini = true)
            }
        }
    }
}

@Composable
private fun TelethonImportDialog(onDismiss: () -> Unit, onDone: (Int) -> Unit) {
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf("string") }
    var session by remember { mutableStateOf("") }
    var fileName by remember { mutableStateOf("") }
    var fileBytes by remember { mutableStateOf<ByteArray?>(null) }
    var apiId by remember { mutableStateOf("") }
    var apiHash by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val pickFile = rememberFilePicker("application/octet-stream") { name, bytes ->
        fileName = name; fileBytes = bytes; error = null
    }
    ModalDialog("Импорт Telethon-сессии", onDismiss) {
        Segmented(listOf(Option("string", "Строка сессии"), Option("file", "Файл сессии")), tab, { tab = it }, Modifier.fillMaxWidth())
        Spacer(Modifier.height(10.dp))
        if (tab == "string") {
            AppField(session, { session = it }, label = "Строка сессии", placeholder = "1BVtsOK…", singleLine = false, mono = true, minHeight = 110.dp)
        } else {
            FilePickerRow("Файл сессии (.session, .sqlite, .db)", fileName, { pickFile() }) {
                fileName = ""; fileBytes = null
            }
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppField(apiId, { apiId = it }, label = "API ID", placeholder = "необязательно", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
            AppField(apiHash, { apiHash = it }, label = "API Hash", placeholder = "необязательно", modifier = Modifier.weight(1f))
        }
        if (tab == "file") {
            Spacer(Modifier.height(6.dp))
            SmallText("До 10 МБ. Файл проверяется и сразу удаляется, если не подошёл.")
        }
        error?.let { Spacer(Modifier.height(8.dp)); NoticeBox(it, "error") }
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton(if (busy) "Проверяем…" else "Импортировать", {
                if (busy) return@AppButton
                if (tab == "string" && session.isBlank()) { error = "Вставьте строку сессии"; return@AppButton }
                if (tab == "file" && (fileBytes == null || fileName.isBlank())) { error = "Выберите файл сессии"; return@AppButton }
                busy = true; error = null
                scope.launch {
                    val r = if (tab == "string") {
                        val body = JSONObject().put("session", session.trim())
                        if (apiId.isNotBlank()) body.put("api_id", apiId.trim())
                        if (apiHash.isNotBlank()) body.put("api_hash", apiHash.trim())
                        Api.post("/api/native/import/telethon/string", body)
                    } else {
                        val fields = mutableMapOf<String, String>()
                        if (apiId.isNotBlank()) fields["api_id"] = apiId.trim()
                        if (apiHash.isNotBlank()) fields["api_hash"] = apiHash.trim()
                        Api.upload("/api/native/import/telethon/file", fields, fileBytes, fileName)
                    }
                    busy = false
                    if (r.ok) {
                        val id = r.data.o("account")?.i("id") ?: 0
                        Messenger.show("Аккаунт импортирован")
                        if (id > 0) onDone(id) else onDismiss()
                    } else {
                        error = r.errorOr()
                    }
                }
            }, enabled = !busy, modifier = Modifier.weight(1f))
            AppButton("Закрыть", onDismiss, kind = ButtonKind.Secondary)
        }
    }
}

@Composable
private fun TdataImportDialog(onDismiss: () -> Unit, onDone: () -> Unit) {
    val scope = rememberCoroutineScope()
    var fileName by remember { mutableStateOf("") }
    var fileBytes by remember { mutableStateOf<ByteArray?>(null) }
    var passcode by remember { mutableStateOf("") }
    var apiId by remember { mutableStateOf("") }
    var apiHash by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var statusText by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var doneCount by remember { mutableStateOf<Int?>(null) }
    val pickFile = rememberFilePicker("*/*") { name, bytes ->
        fileName = name; fileBytes = bytes; error = null
    }
    ModalDialog("Импорт из TData", onDismiss) {
        Muted("Архив TData из Telegram Desktop (.zip или .tar.gz). Аккаунты добавляются в панель после проверки.")
        Spacer(Modifier.height(10.dp))
        FilePickerRow("Архив TData", fileName, { pickFile() }) {
            fileName = ""; fileBytes = null
        }
        Spacer(Modifier.height(8.dp))
        AppField(passcode, { passcode = it }, label = "Локальный пароль от Telegram Desktop", placeholder = "необязательно", password = true)
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppField(apiId, { apiId = it }, label = "API ID", placeholder = "необязательно", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
            AppField(apiHash, { apiHash = it }, label = "API Hash", placeholder = "необязательно", modifier = Modifier.weight(1f))
        }
        if (statusText.isNotBlank()) {
            Spacer(Modifier.height(8.dp)); NoticeBox(statusText, "warn")
        }
        error?.let { Spacer(Modifier.height(8.dp)); NoticeBox(it, "error") }
        doneCount?.let { Spacer(Modifier.height(8.dp)); NoticeBox("Импорт завершён. Добавлено аккаунтов: $it", "notice") }
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton(if (busy) "Разбираем…" else "Импортировать архив", {
                if (busy) return@AppButton
                if (fileBytes == null || fileName.isBlank()) { error = "Выберите архив TData"; return@AppButton }
                busy = true; error = null; statusText = "Загрузка архива…"; doneCount = null
                scope.launch {
                    val fields = mutableMapOf<String, String>()
                    fields["local_passcode"] = passcode
                    if (apiId.isNotBlank()) fields["api_id"] = apiId.trim()
                    if (apiHash.isNotBlank()) fields["api_hash"] = apiHash.trim()
                    val r = Api.upload("/api/native/import/tdata", fields, fileBytes, fileName, "application/zip")
                    if (!r.ok) {
                        busy = false; statusText = ""; error = r.errorOr(); return@launch
                    }
                    val jobId = r.s("job_id")
                    var finished = false
                    while (!finished) {
                        delay(900)
                        val st = Api.get("/api/native/import/tdata/status/$jobId")
                        if (!st.ok) {
                            busy = false; statusText = ""; error = st.errorOr(); finished = true; break
                        }
                        val status = st.data.s("status")
                        val message = st.data.s("message")
                        when (status) {
                            "completed" -> {
                                busy = false; statusText = ""
                                doneCount = st.data.arr("accounts").length()
                                finished = true
                            }
                            "failed" -> {
                                busy = false; statusText = ""
                                error = message.ifBlank { "Импорт не удался" }
                                finished = true
                            }
                            else -> statusText = message.ifBlank { "Обработка архива…" }
                        }
                    }
                }
            }, enabled = !busy && doneCount == null, modifier = Modifier.weight(1f))
            if (doneCount != null) {
                AppButton("Готово", onDone, modifier = Modifier.weight(1f))
            } else {
                AppButton("Закрыть", onDismiss, kind = ButtonKind.Secondary)
            }
        }
    }
}

@Composable
fun AddAccountScreen(nav: Navigator) {
    val scope = rememberCoroutineScope()
    var phone by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var dialog by remember { mutableStateOf<String?>(null) }

    ScreenBody {
        H1("Добавить аккаунт")
        Muted("Номер в международном формате. Код придёт в Telegram, а не по SMS.")
        Spacer(Modifier.height(12.dp))
        error?.let { NoticeBox(it, "error") }
        PanelCard {
            AppField(phone, { phone = it }, label = "Номер", placeholder = "+79991234567", keyboardType = KeyboardType.Phone)
            Spacer(Modifier.height(12.dp))
            AppButton(if (busy) "Отправляем…" else "Отправить код", {
                if (!busy) {
                    if (phone.isBlank()) {
                        error = "Введите номер телефона"
                    } else {
                        busy = true; error = null
                        scope.launch {
                            val r = Api.post("/api/native/accounts/new", JSONObject().put("phone", phone.trim()))
                            busy = false
                            if (r.ok) {
                                val id = r.i("account_id")
                                nav.replace(Screen.Account(id))
                            } else error = r.errorOr()
                        }
                    }
                }
            }, enabled = !busy, modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            SmallText("Ничего не происходит само: запрос к Telegram уйдёт только после нажатия.")
        }

        Spacer(Modifier.height(18.dp))
        Box(Modifier.fillMaxWidth().height(1.dp).background(Pal().line.copy(alpha = 0.6f)))
        H2("Или импорт готовой сессии")
        Muted("Telethon: строка или файл .session. TData: архив из Telegram Desktop. Код и пароль не нужны.")
        Spacer(Modifier.height(10.dp))
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton("Импорт Telethon-сессии", { dialog = "telethon" }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
            AppButton("Импорт TData", { dialog = "tdata" }, kind = ButtonKind.Secondary, modifier = Modifier.fillMaxWidth())
        }
    }

    when (dialog) {
        "telethon" -> TelethonImportDialog(
            onDismiss = { dialog = null },
            onDone = { id -> dialog = null; nav.replace(Screen.Account(id)) },
        )
        "tdata" -> TdataImportDialog(
            onDismiss = { dialog = null },
            onDone = { dialog = null; nav.reset(Screen.Accounts) },
        )
    }
}
