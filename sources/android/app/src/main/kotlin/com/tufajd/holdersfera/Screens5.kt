package com.tufajd.holdersfera

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.launch
import sh.calvin.reorderable.ReorderableItem
import sh.calvin.reorderable.rememberReorderableLazyListState
import org.json.JSONObject

private fun fmtTimeShort(raw: String): String = Fmt.abs(raw)

@Composable
private fun MiniTable(rows: List<Pair<String, String>>) {
    val p = Pal()
    Column(Modifier.fillMaxWidth()) {
        rows.forEachIndexed { index, (k, v) ->
            if (index > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.3f)))
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(k, modifier = Modifier.width(108.dp), style = TextStyle(fontSize = 12.5.sp, color = p.muted))
                Text(v, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 13.sp, color = p.text))
            }
        }
    }
}

@Composable
fun DiagnosticsScreen(nav: Navigator, initialTab: Int) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(initialTab.coerceIn(0, 5)) }
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/diagnostics")
        if (r.ok) {
            data = r.data
            loadError = null
        } else loadError = r.error
    }

    fun act(path: String, body: JSONObject? = null, onOk: (ApiResult) -> Unit = {}) {
        if (busy) return
        busy = true; error = null; notice = null
        scope.launch {
            val r = if (body == null) Api.postEmpty(path) else Api.post(path, body)
            busy = false
            if (r.ok) {
                notice = r.notice()
                r.notice()?.let { Messenger.show(it) }
                reload++
                onOk(r)
            } else {
                error = r.errorOr()
                Messenger.show(error!!, true)
            }
        }
    }

    ScreenBody {
        H1("Диагностика")
        val d = data
        val appVersion = d?.o("overview")?.s("app_version")?.ifBlank { "1.0.0-beta.16" } ?: "1.0.0-beta.16"
        val parserVersion = d?.o("overview")?.s("parser_version") ?: "—"
        Text(
            "Holder Sfera v$appVersion · парсер TData $parserVersion · только локальные данные",
            style = TextStyle(fontSize = 12.5.sp, lineHeight = 18.sp, color = p.muted),
        )
        Spacer(Modifier.height(8.dp))
        AccountNotices(error, notice, null)
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("Обзор", "Проблемы", "Импорты", "Ошибки", "Метрики", "Обслуживание").forEachIndexed { index, title ->
                ChipButton(title, tab == index) { tab = index }
            }
        }
        if (d == null) {
            if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
            return@ScreenBody
        }
        val overview = d.o("overview") ?: JSONObject()
        when (tab) {
            0 -> {
                val problems = overview.o("problems") ?: JSONObject()
                val queue = overview.o("queue") ?: JSONObject()
                val size = overview.o("size") ?: JSONObject()
                val sync = overview.o("sync") ?: JSONObject()
                val last = sync.o("last_sync")
                val sev = problems.s("severity", "ok")
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    StatCard(
                        "Проблемы", problems.s("label", "Всё в порядке"),
                        valueColor = when (sev) { "ok" -> p.ok; "warning" -> p.warn; else -> p.err },
                        small = "всего ${problems.i("total")} · critical ${problems.i("critical")}",
                        modifier = Modifier.weight(1f),
                    )
                    StatCard("Импорты за сутки", overview.i("imports_today").toString(), small = "события импорта", modifier = Modifier.weight(1f))
                }
                Spacer(Modifier.height(10.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    StatCard("Очередь", "${queue.i("queued")} / ${queue.i("running")}", small = "в очереди / идёт", modifier = Modifier.weight(1f))
                    val st = last?.s("status") ?: ""
                    val stRu = when (st) { "succeeded" -> "успешно"; "partial" -> "частично"; "failed" -> "ошибка"; "running" -> "идёт"; "cancelled" -> "отменена"; "" -> "ещё не было"; else -> st }
                    StatCard(
                        "Синхронизация", stRu,
                        valueColor = if (last == null) p.muted else if (st == "succeeded") p.ok else p.warn,
                        small = if (last != null) "ок ${last.i("accounts_ok")}, ошибок ${last.i("accounts_failed")}" else "фоновая проверка",
                        modifier = Modifier.weight(1f),
                    )
                }
                Spacer(Modifier.height(10.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    val dbMb = (size.l("db_size_bytes") / 1048576L)
                    val walKb = (size.l("wal_size_bytes") / 1024L)
                    StatCard("База / WAL", "$dbMb / $walKb", small = "МБ / КБ", modifier = Modifier.weight(1f))
                    StatCard("Аптайм", "${overview.l("uptime_seconds") / 3600L} ч", small = "версия парсера $parserVersion", modifier = Modifier.weight(1f))
                }
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AppButton("Отчёт JSON", {
                        scope.launch {
                            val outcome = Api.download("/api/diagnostics/report?format=json", suggested = "holder-diagnostics.json", kind = Storage.KIND_DIAGNOSTICS)
                            if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
                        }
                    }, kind = ButtonKind.Secondary, mini = true, modifier = Modifier.weight(1f))
                    AppButton("Отчёт CSV", {
                        scope.launch {
                            val outcome = Api.download("/api/diagnostics/report?format=csv", suggested = "holder-diagnostics.csv", kind = Storage.KIND_DIAGNOSTICS)
                            if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
                        }
                    }, kind = ButtonKind.Secondary, mini = true, modifier = Modifier.weight(1f))
                }
                Spacer(Modifier.height(6.dp))
                SmallText("Отчёт обезличен, но проверьте его перед публикацией.")
            }
            1 -> ProblemsTab(d, busy, reload, { path, body -> act(path, body) { reload++ } })
            2 -> ImportsTab(d)
            3 -> ErrorsTab(d)
            4 -> MetricsTab(d)
            else -> MaintenanceTab(d, overview, busy, { path, body, onOk -> act(path, body) { onOk() } }, nav)
        }
    }
}

@Composable
private fun ProblemsTab(d: JSONObject, busy: Boolean, reload: Int, onAction: (String, JSONObject?) -> Unit) {
    val p = Pal()
    val all = d.arr("problems").objects()
    var severity by remember { mutableStateOf("") }
    var onlyActive by remember { mutableStateOf(true) }
    var search by remember { mutableStateOf("") }
    if (all.isEmpty()) {
        Muted("Активных проблем нет.")
        return
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.Bottom) {
        AppSelect(severity, listOf(Option("", "все"), Option("critical", "critical"), Option("warning", "warning")), { severity = it }, label = "Тяжесть", modifier = Modifier.weight(1f))
        AppField(search, { search = it }, label = "Поиск", placeholder = "ключ, привязка, описание", modifier = Modifier.weight(1f))
    }
    Spacer(Modifier.height(4.dp))
    SwitchLine("Только активные", onlyActive, { onlyActive = it })
    val needle = search.trim().lowercase()
    val filtered = all.filter { item ->
        val okSev = severity.isBlank() || item.s("severity") == severity
        val okActive = !onlyActive || !item.b("muted")
        val hay = (item.s("title") + " " + item.s("key") + " " + item.s("subject_label") + " " + item.s("detail")).lowercase()
        okSev && okActive && (needle.isBlank() || hay.contains(needle))
    }
    if (filtered.isEmpty()) {
        Spacer(Modifier.height(8.dp))
        Muted("Нет проблем под фильтр.")
    }
    filtered.forEach { item ->
        Spacer(Modifier.height(8.dp))
        GlassCard(padding = 12.dp, borderColor = if (item.b("muted")) p.line.copy(alpha = 0.4f) else null) {
            Row(verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Badge(item.s("severity", "warning"), if (item.s("severity") == "critical") "err" else "warn")
                Column(Modifier.weight(1f)) {
                    Text(item.s("title"), style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = if (item.b("muted")) p.muted else p.text))
                    Text(item.s("key"), style = TextStyle(fontSize = 11.5.sp, color = p.muted, fontFamily = FontFamily.Monospace))
                    Spacer(Modifier.height(3.dp))
                    val subject = item.s("subject_label")
                    if (subject.isNotBlank()) {
                        val accId = item.i("account_id")
                        Text(
                            subject,
                            modifier = if (accId > 0) Modifier.clickable { } else Modifier,
                            style = TextStyle(fontSize = 12.5.sp, color = p.accent, fontWeight = FontWeight.Medium),
                        )
                    }
                    if (item.s("detail").isNotBlank()) {
                        Spacer(Modifier.height(2.dp))
                        SmallText(item.s("detail"))
                    }
                    Spacer(Modifier.height(6.dp))
                    AppButton(if (item.b("muted")) "Вернуть" else "Скрыть", {
                        val uid = item.s("uid")
                        val path = "/api/native/diagnostics/problems/$uid/" + (if (item.b("muted")) "unmute" else "mute")
                        onAction(path, null)
                    }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
                }
            }
        }
    }
}

@Composable
private fun ImportsTab(d: JSONObject) {
    val p = Pal()
    val items = d.arr("imports").objects()
    GlassCard(padding = 4.dp) {
        if (items.isEmpty()) {
            Box(Modifier.padding(12.dp)) { Muted("Импортов пока не было.") }
        } else {
            items.forEachIndexed { index, item ->
                if (index > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.35f)))
                Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 9.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(item.s("job").take(8), style = TextStyle(fontSize = 12.5.sp, fontFamily = FontFamily.Monospace, color = p.text))
                        Badge(item.s("status"), when (item.s("status")) { "failed" -> "err"; "completed" -> "ok"; else -> "info" })
                        Spacer(Modifier.weight(1f))
                        SmallText(fmtTimeShort(item.s("updated")))
                    }
                    @OptIn(ExperimentalLayoutApi::class)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        SmallText("найдено ${item.i("total")}")
                        SmallText("добавлено ${item.i("added")}")
                        SmallText("ошибок ${item.arr("errors").length()}")
                        if (item.s("parser_version").isNotBlank()) SmallText("парсер ${item.s("parser_version")}")
                    }
                    if (item.s("message").isNotBlank()) SmallText(item.s("message"))
                }
            }
        }
    }
}

@Composable
private fun ErrorsTab(d: JSONObject) {
    val p = Pal()
    val items = d.arr("errors").objects()
    GlassCard(padding = 4.dp) {
        if (items.isEmpty()) {
            Box(Modifier.padding(12.dp)) { Muted("Ошибок нет.") }
        } else {
            items.forEachIndexed { index, item ->
                if (index > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.35f)))
                Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 9.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(item.s("error_code"), modifier = Modifier.weight(1f), style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, color = p.err, fontFamily = FontFamily.Monospace))
                        Badge("×${item.i("count")}", "muted")
                        SmallText(fmtTimeShort(item.s("last")))
                    }
                    val section = item.s("section")
                    if (section.isNotBlank()) SmallText("Раздел: $section")
                    if (item.s("detail").isNotBlank()) SmallText(item.s("detail"))
                }
            }
        }
    }
}

@Composable
private fun MetricsTab(d: JSONObject) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    val periods = d.arr("metrics_periods").objects()
    var period by remember { mutableStateOf("24h") }
    var metrics by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    val labels = mapOf(
        "imports_total" to "Импорты", "import_errors_total" to "Ошибки импорта",
        "tdata_sessions_found" to "Найдено TData-сессий", "tdata_sessions_imported" to "Импортировано TData-сессий",
        "tdata_sessions_skipped" to "Пропущено TData-сессий", "tdata_parser_versions" to "Версии парсера TData",
        "preview_created" to "Превью создано", "preview_committed" to "Превью подтверждено",
        "preview_expired" to "Превью устарело", "flood_wait_total" to "FLOOD_WAIT",
        "sync_cycle" to "Циклы синхронизации", "jobs_queue" to "Очередь задач",
        "db_size_bytes" to "Размер БД, байт", "wal_size_bytes" to "Размер WAL, байт",
    )

    fun load(p0: String) {
        period = p0; loading = true; error = null
        scope.launch {
            val r = Api.get("/api/native/diagnostics/metrics?period=$p0")
            loading = false
            if (r.ok) metrics = r.o("metrics") else error = r.error
        }
    }
    LaunchedEffect(Unit) { load("24h") }

    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
        periods.forEach { item ->
            ChipButton(item.s("label"), period == item.s("value")) { load(item.s("value")) }
        }
    }
    error?.let { NoticeBox(it, "error") }
    if (loading && metrics == null) {
        LoadingView()
        return
    }
    val m = metrics ?: return
    val rows = m.keys().asSequence().toList()
    GlassCard(padding = 10.dp) {
        @OptIn(ExperimentalLayoutApi::class)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            SmallText("Период: $period")
        }
        rows.forEach { key ->
            val series = m.arr(key).objects()
            val sum = series.sumOf { it.optDouble("value", 0.0) }
            val total = if (sum == sum.toLong().toDouble()) sum.toLong().toString() else "%.2f".format(sum)
            Row(Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) {
                    Text(labels[key] ?: key, style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.Medium, color = p.text))
                    Text(key, style = TextStyle(fontSize = 10.5.sp, color = p.muted, fontFamily = FontFamily.Monospace))
                }
                Text(total, style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = p.accent))
                SmallText("дней: ${series.size}")
            }
        }
    }
}

@Composable
private fun MaintenanceTab(d: JSONObject, overview: JSONObject, busy: Boolean, onAct: (String, JSONObject?, () -> Unit) -> Unit, nav: Navigator) {
    val m = d.o("maintenance") ?: JSONObject()
    val dbMb = (m.l("db_size_bytes") / 1048576L)
    val walKb = (m.l("wal_size_bytes") / 1024L)
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        StatCard("Размер БД", "$dbMb МБ", modifier = Modifier.weight(1f))
        StatCard("WAL", "$walKb КБ", modifier = Modifier.weight(1f))
    }
    Spacer(Modifier.height(10.dp))
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        StatCard("Свободные страницы", "${m.optDouble("free_pages_pct", 0.0)}%", modifier = Modifier.weight(1f))
        StatCard("Включено", if (m.b("enabled")) "да" else "нет", modifier = Modifier.weight(1f))
    }
    Spacer(Modifier.height(12.dp))
    PanelCard(padding = 12.dp) {
        MiniTable(
            listOf(
                "Последний запуск" to m.s("last_run").ifBlank { "—" },
                "WAL checkpoint" to m.s("last_wal").ifBlank { "—" },
                "VACUUM" to m.s("last_vacuum").ifBlank { "—" },
                "Бэкап" to m.s("last_backup").ifBlank { "—" },
                "Результат" to m.s("last_result").ifBlank { "—" },
            ),
        )
    }
    Spacer(Modifier.height(12.dp))
    AppButton(if (busy) "Обслуживаем…" else "Обслужить сейчас", {
        onAct("/api/native/maintenance/run", null) {}
    }, enabled = !busy, modifier = Modifier.fillMaxWidth())
    @Suppress("UNUSED_VARIABLE") val unused = overview
}

// ------------------------------------------------------------------ device profiles

private fun orderedProfiles(profiles: List<JSONObject>, order: List<Int>): List<JSONObject> {
    if (order.isEmpty()) return profiles
    val rank = order.withIndex().associate { it.value to it.index }
    return profiles.sortedWith(compareBy({ rank[it.i("id")] ?: Int.MAX_VALUE }, { it.i("id") }))
}

private fun loadProfileOrder(ctx: Context): List<Int> =
    decodeProfileOrder(ctx.getSharedPreferences("holder_profile_order", Context.MODE_PRIVATE).getString("order", null))

private fun saveProfileOrder(ctx: Context, ids: List<Int>) {
    ctx.getSharedPreferences("holder_profile_order", Context.MODE_PRIVATE).edit()
        .putString("order", encodeProfileOrder(ids)).apply()
}

@Composable
fun DeviceProfilesScreen(nav: Navigator) {
    val p = Pal()
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var notice by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var fileName by remember { mutableStateOf("") }
    var fileBytes by remember { mutableStateOf<ByteArray?>(null) }
    var report by remember { mutableStateOf<JSONObject?>(null) }
    var checkMsg by remember { mutableStateOf("") }
    val pickFile = rememberFilePicker("*/*") { name, bytes -> fileName = name; fileBytes = bytes; error = null }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/device-profiles")
        if (r.ok) {
            data = r.data
            loadError = null
        } else loadError = r.error
    }

    fun act(path: String, body: JSONObject? = null, onOk: (ApiResult) -> Unit = {}) {
        if (busy) return
        busy = true; error = null; notice = null
        scope.launch {
            val r = if (body == null) Api.postEmpty(path) else Api.post(path, body)
            busy = false
            if (r.ok) {
                notice = r.notice()
                r.notice()?.let { Messenger.show(it) }
                r.warning()?.let { Messenger.show(it, true) }
                reload++
                onOk(r)
            } else {
                error = r.errorOr()
                Messenger.show(error!!, true)
            }
        }
    }

    val d = data
    if (d == null) {
        ScreenBody {
            H1("Профили устройств")
            Muted("Один активный аккаунт = один уникальный профиль. Профиль назначается при импорте и применяется без перелогина. Список принимается в .json, .csv или pipe-формате.")
            Spacer(Modifier.height(6.dp))
            AccountNotices(error, notice, null)
            if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
        }
        return
    }
    val counts = d.o("counts") ?: JSONObject()
    val profiles = d.arr("profiles").objects()
    var order by remember { mutableStateOf(loadProfileOrder(ctx)) }
    val listState = rememberLazyListState()
    val reorderState = rememberReorderableLazyListState(listState) { from, to ->
        val fromId = from.key as? Int ?: return@rememberReorderableLazyListState
        val toId = to.key as? Int ?: return@rememberReorderableLazyListState
        if (fromId == toId) return@rememberReorderableLazyListState
        val ids = orderedProfiles(profiles, order).map { it.i("id") }.toMutableList()
        val fromPos = ids.indexOf(fromId)
        val toPos = ids.indexOf(toId)
        if (fromPos < 0 || toPos < 0) return@rememberReorderableLazyListState
        ids.removeAt(fromPos)
        ids.add(toPos.coerceIn(0, ids.size), fromId)
        order = ids
        saveProfileOrder(ctx, ids)
    }
    LazyScreenBody(state = listState) {
        item(key = "head") {
            H1("Профили устройств")
            Muted("Один активный аккаунт = один уникальный профиль. Профиль назначается при импорте и применяется без перелогина. Список принимается в .json, .csv или pipe-формате.")
            Spacer(Modifier.height(6.dp))
            AccountNotices(error, notice, null)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                StatCard("Всего", counts.i("total").toString(), modifier = Modifier.weight(1f))
                StatCard("Свободно", counts.i("free").toString(), p.ok, modifier = Modifier.weight(1f))
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                StatCard("Назначено", counts.i("assigned").toString(), modifier = Modifier.weight(1f))
                StatCard("Резерв", counts.i("reserved").toString(), modifier = Modifier.weight(1f))
                StatCard("Выключено", counts.i("disabled").toString(), p.muted, modifier = Modifier.weight(1f))
            }
            Spacer(Modifier.height(12.dp))
            PanelCard {
                H3("Импорт списка устройств")
                FilePickerRow("Файл", fileName, { pickFile() }) { fileName = ""; fileBytes = null }
                Spacer(Modifier.height(6.dp))
                SmallText("Дубликаты по fingerprint пропускаются. Битые строки попадут в отчёт.")
                Spacer(Modifier.height(8.dp))
                AppButton(if (busy) "Импортируем…" else "Импортировать профили", {
                    val bytes = fileBytes
                    if (busy) return@AppButton
                    if (bytes == null) {
                        error = "Выберите файл .json, .csv или .txt"
                    } else {
                        busy = true; error = null; notice = null; report = null
                        scope.launch {
                            val r = Api.upload("/api/native/device-profiles/import", emptyMap(), bytes, fileName)
                            busy = false
                            if (r.ok) {
                                notice = r.notice()
                                report = r.o("report")
                                Messenger.show(notice ?: "Импорт завершён")
                                reload++
                            } else {
                                error = r.errorOr()
                                Messenger.show(error!!, true)
                            }
                        }
                    }
                }, enabled = !busy, modifier = Modifier.fillMaxWidth())
                report?.let { rep ->
                    Spacer(Modifier.height(6.dp))
                    SmallText("Добавлено: ${rep.i("added")} · пропущено: ${rep.i("skipped")} · ошибок: ${rep.arr("errors").length()}")
                    rep.arr("errors").strings().take(10).forEach { SmallText("• $it") }
                }
            }
            Spacer(Modifier.height(12.dp))
            key(reload, d.b("auto_assign"), d.b("strict"), d.b("apply_on_import")) {
                var autoAssign by remember { mutableStateOf(d.b("auto_assign")) }
                var strict by remember { mutableStateOf(d.b("strict")) }
                var applyOnImport by remember { mutableStateOf(d.b("apply_on_import")) }
                var exportTtl by remember { mutableStateOf(d.i("export_ttl", 30).toString()) }
                var tdataMode by remember { mutableStateOf(d.s("tdata_mode", "single_common")) }
                PanelCard {
                    H3("Назначение и чекер")
                    SwitchLine("Назначать профиль при импорте", autoAssign, { autoAssign = it })
                    SwitchLine("Строгий режим", strict, { strict = it }, "Без свободного профиля импорт не начнётся.")
                    SwitchLine("Применять профиль сразу", applyOnImport, { applyOnImport = it })
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AppField(exportTtl, { exportTtl = it.filter { c -> c.isDigit() } }, label = "Жизнь архива экспорта, мин", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
                        AppSelect(
                            tdataMode,
                            d.arr("tdata_modes").objects().map { Option(it.s("value"), it.s("label")) },
                            { tdataMode = it }, label = "Режим TData по умолчанию", modifier = Modifier.weight(1f),
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    AppButton(if (busy) "Сохраняем…" else "Сохранить", {
                        act("/api/native/device-profiles/settings", JSONObject()
                            .put("auto_assign", autoAssign).put("strict", strict)
                            .put("apply_on_import", applyOnImport).put("export_ttl", exportTtl)
                            .put("tdata_mode", tdataMode)) {}
                    }, enabled = !busy, modifier = Modifier.fillMaxWidth())
                    Spacer(Modifier.height(8.dp))
                    AppButton(if (busy) "Проверяем…" else "Проверить профили", {
                        act("/api/native/device-profiles/check", null) { r ->
                            val issues = r.i("issues")
                            val released = r.i("released")
                            checkMsg = "Проверка завершена: проблем $issues, освобождено резервов $released"
                            Messenger.show(checkMsg)
                        }
                    }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                    if (checkMsg.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        SmallText(checkMsg)
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                H3("Список профилей", Modifier.weight(1f))
                Badge("${profiles.size}", "muted")
            }
            SmallText("Порядок запоминается на этом устройстве: тяните карточку за ручку ≡.")
            Spacer(Modifier.height(6.dp))
        }
        if (profiles.isEmpty()) {
            item(key = "empty") {
                PanelCard { Muted("Профилей пока нет — импортируйте список.") }
            }
        } else {
            val ordered = orderedProfiles(profiles, order)
            items(ordered, key = { it.i("id") }, contentType = { "profile" }) { prof ->
                ReorderableItem(reorderState, key = prof.i("id")) { isDragging ->
                    ProfileRow(prof, busy, isDragging, Modifier.draggableHandle()) { path -> act(path) {} }
                    Spacer(Modifier.height(6.dp))
                }
            }
        }
        item(key = "tail") {
            Spacer(Modifier.height(8.dp))
            BackLink("← Настройки") { nav.pop() }
        }
    }
}

@Composable
private fun ProfileRow(
    prof: JSONObject,
    busy: Boolean,
    dragging: Boolean = false,
    handle: Modifier = Modifier,
    onAct: (String) -> Unit,
) {
    val p = Pal()
    val state = prof.s("state")
    PanelCard(padding = 12.dp) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                "≡",
                modifier = handle.padding(horizontal = 4.dp, vertical = 2.dp),
                style = TextStyle(fontSize = 18.sp, fontWeight = FontWeight.Bold, color = if (dragging) p.accent else p.muted),
            )
            Text("#${prof.i("id")}", style = TextStyle(fontSize = 12.sp, color = p.muted))
            Text(prof.s("name"), modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = p.text), maxLines = 1, overflow = TextOverflow.Ellipsis)
            Badge(state, when (state) { "free" -> "ok"; "assigned" -> "info"; "reserved" -> "warn"; "disabled" -> "muted"; else -> "muted" })
        }
        @OptIn(ExperimentalLayoutApi::class)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            SmallText(prof.s("platform"))
            SmallText(prof.s("device_model"))
            SmallText(prof.s("system_version"))
            SmallText(prof.s("app_version"))
            SmallText("${prof.s("lang_code")} / ${prof.s("system_lang_code")}")
        }
        Spacer(Modifier.height(4.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            AppButton("Освободить", { onAct("/api/native/device-profiles/${prof.i("id")}/release") }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
            AppButton("Выключить", { onAct("/api/native/device-profiles/${prof.i("id")}/disable") }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
        }
    }
}
