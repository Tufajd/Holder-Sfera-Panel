package com.tufajd.holdersfera

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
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
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import org.json.JSONObject

private fun realName(acc: JSONObject): String =
    listOf(acc.s("first_name"), acc.s("last_name")).filter { it.isNotBlank() }.joinToString(" ").trim()

private fun initialOf(name: String): String = name.trimStart('@', '+', '•', ' ').take(1).uppercase().ifBlank { "?" }

@Composable
fun AccountNotices(error: String?, notice: String?, warn: String?) {
    if (error != null) NoticeBox(error, "error")
    if (notice != null) NoticeBox(notice, "notice")
    if (warn != null) NoticeBox(warn, "warn")
}

@Composable
private fun ActionRow(content: @Composable () -> Unit) {
    Box(Modifier.padding(vertical = 3.dp)) { content() }
}

@Composable
fun AccountDetailScreen(nav: Navigator, id: Int) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var code by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var actionError by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var warn by remember { mutableStateOf<String?>(null) }
    var menuOpen by remember { mutableStateOf(false) }
    var showSpam by remember { mutableStateOf(false) }
    var applyResult by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/accounts/$id")
        if (r.ok) {
            data = r.data
            loadError = null
        } else {
            loadError = r.error
        }
    }

    fun handle(r: ApiResult, onOk: () -> Unit = {}) {
        busy = false
        if (r.ok) {
            if (r.data.has("account")) data = r.data
            actionError = null
            notice = r.notice()
            warn = r.warning()
            if (notice != null || warn != null) Messenger.show((notice ?: warn)!!, warn != null)
            onOk()
        } else {
            actionError = r.errorOr()
            notice = null
            warn = null
            Messenger.show(actionError!!, true)
        }
    }

    fun act(path: String, body: JSONObject? = null, onOk: () -> Unit = {}) {
        if (busy) return
        busy = true
        actionError = null; notice = null; warn = null
        scope.launch {
            val r = if (body == null) Api.postEmpty(path) else Api.post(path, body)
            handle(r, onOk)
        }
    }

    ScreenBody {
        val d = data
        if (d == null) {
            if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
            return@ScreenBody
        }
        val acc = d.o("account") ?: JSONObject()
        val state = d.o("state") ?: JSONObject()
        val reg = d.o("reg") ?: JSONObject()
        val name = acc.s("display_name")
        val emoji = acc.s("custom_emoji")
        H1((if (emoji.isNotBlank()) "$emoji " else "") + name)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            BackLink("← Все аккаунты") { nav.reset(Screen.Accounts) }
            val tag = acc.s("custom_tag")
            if (tag.isNotBlank()) Badge(tag, "muted")
            val src = d.s("source_label")
            if (src.isNotBlank()) Badge(src, "muted")
        }
        Spacer(Modifier.height(6.dp))
        AccountNotices(actionError, notice, warn)

        PanelCard(borderColor = if (acc.s("custom_color").isNotBlank()) hexColor(acc.s("custom_color"), p.line) else null) {
            Row(verticalAlignment = Alignment.Top) {
                AvatarView(acc.s("avatar_url"), initialOf(name), 72.dp)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        StateBadge(state.s("status", "ok"), state.s("label", ""))
                        val authLabel = d.s("auth_label")
                        if (authLabel.isNotBlank()) Badge(authLabel, "muted")
                        if (state.b("quarantine")) Badge("карантин", "risk")
                        Spacer(Modifier.weight(1f))
                        Box {
                            Box(
                                modifier = Modifier.size(34.dp).clip(RoundedCornerShape(10.dp))
                                    .background(p.raise.copy(alpha = 0.5f)).clickable { menuOpen = true },
                                contentAlignment = Alignment.Center,
                            ) { Icon(Icons.Default.MoreVert, contentDescription = "Меню аккаунта", tint = p.muted, modifier = Modifier.size(20.dp)) }
                            DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }, modifier = Modifier.background(p.panel)) {
                                val items = listOf(
                                    Triple("Полные данные", Screen.AccountData(id), false),
                                    Triple("Отправить сообщение", Screen.Send(id), false),
                                    Triple("Настроить отображение", Screen.AccountEdit(id, 0), false),
                                    Triple("Папки", Screen.AccountEdit(id, 3), false),
                                    Triple("Прокси", Screen.AccountEdit(id, 1), false),
                                    Triple("Дата регистрации", Screen.AccountEdit(id, 2), false),
                                    Triple("Сессии", Screen.AccountEdit(id, 4), false),
                                    Triple("Экспорт сессии", Screen.AccountEdit(id, 5), false),
                                    Triple("Удалить аккаунт", Screen.AccountEdit(id, 6), true),
                                )
                                items.forEach { (label, screen, danger) ->
                                    DropdownMenuItem(
                                        text = { Text(label, style = TextStyle(fontSize = 14.sp, color = if (danger) p.err else p.text)) },
                                        onClick = { menuOpen = false; nav.push(screen) },
                                    )
                                }
                            }
                        }
                    }
                    val reason = state.s("reason")
                    val statusLabel = state.s("label")
                    val showReason = reason.isNotBlank() && state.s("status") != "ok" &&
                        !reason.trim().equals(statusLabel.trim(), ignoreCase = true)
                    if (showReason) {
                        Spacer(Modifier.height(4.dp))
                        SmallText(reason)
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            KeyValueText("Телефон", acc.s("phone"))
            KeyValueText("ID", acc.s("tg_user_id").ifBlank { "—" })
            KeyValueText("Username", acc.s("username").let { if (it.isNotBlank()) "@$it" else "—" })
            KeyValueText("Имя в Telegram", realName(acc).ifBlank { "—" })
            KeyValueText("Соединение", if (acc.s("proxy_mode") == "account") "прокси аккаунта (${d.arr("proxies").length()})" else "сеть панели")
            KeyValueText("Синхронизация", if (acc.s("synced_at").isNotBlank()) Fmt.abs(acc.s("synced_at")) else "никогда")

            val spam = acc.s("spam_state")
            KeyValue("Ограничения") {
                Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        when (spam) {
                            "free" -> Badge("нет", "ok")
                            "limited" -> Badge("ограничен", "err")
                            "" -> Muted("не проверялись", fontSize = 13)
                            else -> Badge(spam, "muted")
                        }
                        val checked = acc.s("spam_checked_at")
                        if (checked.isNotBlank()) SmallText("· проверено ${Fmt.rel(checked)}")
                    }
                    if (acc.s("auth_state") == "READY" && d.b("sync_available")) {
                        AppButton(if (busy) "Проверяем…" else "Проверить", { act("/api/native/accounts/$id/spam") }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
                    }
                    val details = acc.s("spam_details")
                    if (details.isNotBlank()) {
                        Text(
                            "Ответ @SpamBot " + (if (showSpam) "▴" else "▾"),
                            modifier = Modifier.clickable { showSpam = !showSpam },
                            style = TextStyle(fontSize = 12.5.sp, color = p.accent, fontWeight = FontWeight.Medium),
                        )
                        if (showSpam) SmallText(details)
                    }
                }
            }

            val note = acc.s("custom_note")
            if (note.isNotBlank()) KeyValueText("Заметка", note)
            KeyValue("Дата регистрации") {
                val text = reg.s("text")
                val rerr = reg.s("error")
                when {
                    text.isNotBlank() -> Text(text + if (reg.b("manual")) " · вручную" else "", style = TextStyle(fontSize = 14.sp, color = p.text))
                    rerr.isNotBlank() -> Text(rerr, style = TextStyle(fontSize = 13.sp, color = p.err))
                    acc.s("auth_state") == "READY" -> Muted("определится при синхронизации")
                    else -> Muted("—")
                }
            }
            KeyValueText("Добавлен", Fmt.abs(acc.s("created_at")))
            KeyValue("Папки") {
                val assigned = d.arr("assigned").objects()
                if (assigned.isEmpty()) Muted("—")
                else {
                    @OptIn(ExperimentalLayoutApi::class)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        assigned.forEach { Badge(it.s("label"), "info") }
                    }
                }
            }
            if (acc.i("retry_after") > 0) KeyValueText("Пауза", "${acc.i("retry_after")} с (FLOOD_WAIT)", p.warn)
            val lastError = acc.s("last_error")
            if (lastError.isNotBlank()) KeyValueText("Ошибка", lastError, p.err)
        }

        val auth = acc.s("auth_state")
        when (auth) {
            "AWAIT_CODE" -> {
                H2("Код из Telegram")
                PanelCard {
                    AppField(code, { code = it }, placeholder = "12345", keyboardType = KeyboardType.Number)
                    Spacer(Modifier.height(10.dp))
                    AppButton(if (busy) "Проверяем…" else "Подтвердить", {
                        act("/api/native/accounts/$id/code", JSONObject().put("code", code.trim()))
                    }, enabled = !busy && code.isNotBlank(), modifier = Modifier.fillMaxWidth())
                }
            }
            "AWAIT_PASSWORD" -> {
                H2("Пароль 2FA")
                PanelCard {
                    AppField(password, { password = it }, password = true, placeholder = "пароль")
                    Spacer(Modifier.height(10.dp))
                    AppButton(if (busy) "Входим…" else "Войти", {
                        act("/api/native/accounts/$id/password", JSONObject().put("password", password))
                    }, enabled = !busy && password.isNotBlank(), modifier = Modifier.fillMaxWidth())
                }
            }
            "READY" -> {
                Spacer(Modifier.height(12.dp))
                NoticeBox("Аккаунт авторизован, сессия сохранена в зашифрованном виде.", "notice")
                if (d.b("sync_available")) {
                    Spacer(Modifier.height(8.dp))
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        AppButton(if (busy) "Синхронизируем…" else "Синхронизировать профиль", { act("/api/native/accounts/$id/sync") }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                        AppButton("Проверить у @SpamBot", { act("/api/native/accounts/$id/spam") }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                        if (d.b("codes_available")) {
                            AppButton("Получить код", { act("/api/native/accounts/$id/codes") }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                        }
                        if (d.b("avatar_available")) {
                            AppButton("Обновить фото", { act("/api/native/accounts/$id/avatar") }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                    SmallText("Синхронизация обновляет номер, ID, username, имя и фото, а ещё определяет дату регистрации, если она не заполнена. @SpamBot и получение кода запускаются только вручную.")
                }
                val device = d.o("device")
                if (device != null) {
                    Spacer(Modifier.height(10.dp))
                    SmallText("Профиль устройства: ${device.s("name")} · ${device.s("platform")} · ${device.s("device_model")} · ${device.s("system_version")} · ${device.s("app_version")}")
                    SmallText("Применён: ${if (d.b("profile_applied")) "да" else "ещё нет"}")
                    Spacer(Modifier.height(8.dp))
                    AppButton(if (busy) "Применяем…" else "Применить профиль", {
                        if (!busy) {
                            busy = true; actionError = null
                            scope.launch {
                                val r = Api.postEmpty("/api/native/accounts/$id/apply-profile")
                                busy = false
                                if (r.ok) {
                                    applyResult = if (r.b("result_ok")) "Профиль применён без перелогина." else r.o("result")?.let { res -> if (res.b("ok")) "Профиль применён без перелогина." else "Ошибка: ${res.s("error")}" } ?: "Профиль применён без перелогина."
                                    reload++
                                } else applyResult = "Ошибка: ${r.errorOr()}"
                            }
                        }
                    }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
                    applyResult?.let { Spacer(Modifier.height(4.dp)); SmallText(it, color = if (it.startsWith("Ошибка")) p.err else p.ok) }
                } else {
                    Spacer(Modifier.height(10.dp))
                    NoticeBox("У аккаунта нет профиля устройства. Импортируйте и назначьте профиль.", "warn")
                    BackLink("Профили устройств →") { nav.push(Screen.DeviceProfiles) }
                }
            }
            else -> {
                Spacer(Modifier.height(12.dp))
                Muted("Авторизация не завершена. Можно начать заново — придёт новый код.")
            }
        }

        Spacer(Modifier.height(16.dp))
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppButton("Редактировать", { nav.push(Screen.AccountEdit(id)) }, kind = ButtonKind.Secondary, modifier = Modifier.weight(1f))
                AppButton("Полные данные", { nav.push(Screen.AccountData(id)) }, kind = ButtonKind.Secondary, modifier = Modifier.weight(1f))
            }
            if (auth in listOf("AWAIT_CODE", "AWAIT_PASSWORD", "NEW", "ERROR")) {
                AppButton("Начать заново", { act("/api/native/accounts/$id/restart") }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
            }
            if (auth in listOf("AWAIT_CODE", "AWAIT_PASSWORD")) {
                AppButton("Отменить", { act("/api/native/accounts/$id/cancel") }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
            }
        }
    }
}

@Composable
private fun FlowBadges(items: List<Pair<String, String>>) {
    @OptIn(ExperimentalLayoutApi::class)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        items.forEach { (kind, label) -> if (label.isNotBlank()) Badge(label, kind) }
    }
}

// ------------------------------------------------------------------ edit

private val EDIT_SECTIONS = listOf("Отображение", "Прокси", "Дата регистрации", "Папки", "Сессии", "Экспорт", "Удаление")

@Composable
fun AccountEditScreen(nav: Navigator, id: Int, initialSection: Int) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var section by remember { mutableStateOf(initialSection.coerceIn(0, EDIT_SECTIONS.lastIndex)) }
    var busy by remember { mutableStateOf(false) }
    var actionError by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var warn by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/accounts/$id")
        if (r.ok) {
            data = r.data
            loadError = null
        } else loadError = r.error
    }

    fun handle(r: ApiResult, onOk: () -> Unit = {}) {
        busy = false
        if (r.ok) {
            if (r.data.has("account")) data = r.data
            actionError = null
            notice = r.notice()
            warn = r.warning()
            if (notice != null || warn != null) Messenger.show((notice ?: warn)!!, warn != null)
            onOk()
        } else {
            actionError = r.errorOr(); notice = null; warn = null
            Messenger.show(actionError!!, true)
        }
    }

    fun act(path: String, body: JSONObject? = null, onOk: () -> Unit = {}) {
        if (busy) return
        busy = true; actionError = null; notice = null; warn = null
        scope.launch {
            val r = if (body == null) Api.postEmpty(path) else Api.post(path, body)
            handle(r, onOk)
        }
    }

    ScreenBody {
        val d = data
        if (d == null) {
            if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
            return@ScreenBody
        }
        val acc = d.o("account") ?: JSONObject()
        H1("Редактирование")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            BackLink("← ${acc.s("display_name")}") { nav.pop() }
            Text("·", style = TextStyle(color = p.muted))
            BackLink("Полные данные") { nav.push(Screen.AccountData(id)) }
        }
        Spacer(Modifier.height(6.dp))
        AccountNotices(actionError, notice, warn)
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            EDIT_SECTIONS.forEachIndexed { index, title ->
                ChipButton(title, section == index) { section = index }
            }
        }

        val updatedKey = acc.s("updated_at") + "#" + reload
        AnimatedContent(
            targetState = section,
            transitionSpec = {
                val dir = if (targetState > initialState) 1 else -1
                (fadeIn(tween(200)) + slideInHorizontally(tween(240)) { dir * it / 9 }) togetherWith
                    (fadeOut(tween(130)) + slideOutHorizontally(tween(170)) { -dir * it / 12 })
            },
            label = "editSection",
        ) { section ->
        when (section) {
            0 -> key(updatedKey) {
                var name by remember { mutableStateOf(acc.s("custom_name")) }
                var emoji by remember { mutableStateOf(acc.s("custom_emoji")) }
                var tag by remember { mutableStateOf(acc.s("custom_tag")) }
                var color by remember { mutableStateOf(acc.s("custom_color")) }
                var note by remember { mutableStateOf(acc.s("custom_note")) }
                PanelCard {
                    AppField(name, { name = it }, label = "Имя в панели", placeholder = "Аккаунт для рассылок")
                    Spacer(Modifier.height(8.dp))
                    AppField(emoji, { emoji = it }, label = "Эмодзи", placeholder = "🤖")
                    Spacer(Modifier.height(8.dp))
                    AppField(tag, { tag = it }, label = "Метка", placeholder = "🟢 Активный")
                    Spacer(Modifier.height(8.dp))
                    AppSelect(color, d.arr("color_options").objects().map { Option(it.s("value"), it.s("label")) }, { color = it }, label = "Цвет блока")
                    Spacer(Modifier.height(8.dp))
                    AppField(note, { note = it }, label = "Заметка", placeholder = "Не трогать до пятницы", singleLine = false, minHeight = 88.dp)
                    Spacer(Modifier.height(12.dp))
                    AppButton(if (busy) "Сохраняем…" else "Сохранить", {
                        act("/api/native/accounts/$id/customize", JSONObject()
                            .put("custom_name", name).put("custom_emoji", emoji).put("custom_tag", tag)
                            .put("custom_color", color).put("custom_note", note))
                    }, enabled = !busy, modifier = Modifier.fillMaxWidth())
                }
            }
            1 -> ProxySection(d, acc, id, busy, { path, body, onOk -> act(path, body, onOk) }, reload)
            2 -> key(updatedKey) {
                val reg = d.o("reg") ?: JSONObject()
                var regDate by remember { mutableStateOf(reg.s("value")) }
                PanelCard {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("Сейчас:", style = TextStyle(fontSize = 13.sp, color = p.muted))
                        val text = reg.s("text")
                        when {
                            text.isNotBlank() -> Text(text, style = TextStyle(fontSize = 14.sp, color = p.text))
                            reg.s("error").isNotBlank() -> Text(reg.s("error"), style = TextStyle(fontSize = 13.sp, color = p.err))
                            else -> Muted("не определена")
                        }
                    }
                    Spacer(Modifier.height(10.dp))
                    AppField(regDate, { regDate = it }, label = "Ввести вручную", placeholder = "14.03.2024 09:12")
                    Spacer(Modifier.height(6.dp))
                    SmallText("Время по UTC, часы можно не указывать. Значение остаётся приблизительным и показывается с «~». Пустое поле сбрасывает дату: при следующей синхронизации она определится заново.")
                    Spacer(Modifier.height(12.dp))
                    AppButton(if (busy) "Сохраняем…" else "Сохранить", {
                        act("/api/native/accounts/$id/regdate", JSONObject().put("reg_date", regDate.trim()))
                    }, enabled = !busy, modifier = Modifier.fillMaxWidth())
                }
            }
            3 -> key(updatedKey) {
                val assigned = d.arr("assigned").objects()
                val available = d.arr("available").objects()
                var chosen by remember { mutableStateOf("") }
                PanelCard {
                    AnimatedContent(
                        targetState = assigned.joinToString(",") { it.i("id").toString() },
                        transitionSpec = {
                            (fadeIn(tween(200)) + slideInVertically(tween(240)) { it / 8 }) togetherWith
                                (fadeOut(tween(120)) + slideOutVertically(tween(160)) { -it / 10 })
                        },
                        label = "assignedFolders",
                    ) { _ ->
                        Column {
                            if (assigned.isEmpty()) {
                                Muted("Аккаунт пока не в папке.")
                            } else {
                                assigned.forEach { f ->
                                    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                                        Text(f.s("label"), modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.5.sp, color = p.text))
                                        AppButton("Убрать", { act("/api/native/accounts/$id/folders/${f.i("id")}/delete") }, kind = ButtonKind.Link, mini = true, enabled = !busy)
                                    }
                                }
                            }
                        }
                    }
                    Spacer(Modifier.height(10.dp))
                    if (available.isNotEmpty()) {
                        AppSelect(chosen, listOf(Option("", "— выберите папку —")) + available.map { Option(it.i("id").toString(), it.s("label")) }, { chosen = it }, placeholder = "— выберите папку —")
                        Spacer(Modifier.height(8.dp))
                        AppButton(if (assigned.isNotEmpty()) "Переместить" else "Поместить в папку", {
                            if (chosen.isBlank()) Messenger.show("Выберите папку", true)
                            else act("/api/native/accounts/$id/folders", JSONObject().put("folder_id", chosen))
                        }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                    } else if (assigned.isEmpty()) {
                        SmallText("Сначала создайте папку на странице «Папки».")
                        BackLink("Папки →") { nav.push(Screen.Folders) }
                    }
                }
            }
            4 -> SessionsSection(d, acc, id)
            5 -> PanelCard {
                if (acc.s("auth_state") == "READY") {
                    Muted("Файл .session даёт полный доступ к аккаунту: храните его отдельно и не передавайте посторонним. Для входа в другом клиенте понадобятся ваши API ID и API Hash.")
                    Spacer(Modifier.height(10.dp))
                    AppButton(if (busy) "Готовим файл…" else "Скачать .session", {
                        if (!busy) {
                            busy = true
                            scope.launch {
                                val suggested = (acc.s("username").ifBlank { acc.s("phone") }.trim('+')) + ".session"
                                val outcome = Api.download("/api/native/accounts/$id/session", suggested = suggested, method = "POST", kind = Storage.KIND_TELETHON)
                                busy = false
                                if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
                            }
                        }
                    }, kind = ButtonKind.Secondary, enabled = !busy, modifier = Modifier.fillMaxWidth())
                } else {
                    Muted("Экспорт возможен после авторизации аккаунта.")
                }
            }
            6 -> key(updatedKey) {
                var confirm by remember { mutableStateOf("") }
                PanelCard(borderColor = p.err.copy(alpha = 0.45f)) {
                    Text("Удаление аккаунта", style = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = p.err))
                    Spacer(Modifier.height(6.dp))
                    Muted("Аккаунт будет стёрт из базы полностью: сессия, профиль, прокси, папки и заметки. Останется только отметка о том, что аккаунт удалён. Номер и Telegram ID после этого можно добавить заново.")
                    Spacer(Modifier.height(8.dp))
                    val confirmHint = acc.s("phone").ifBlank { acc.s("username").let { if (it.isNotBlank()) "@$it" else "" } }
                    if (confirmHint.isNotBlank()) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            SmallText("Введите для подтверждения:")
                            Text(confirmHint, style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                            AppButton("вставить", {
                                confirm = confirmHint
                            }, kind = ButtonKind.Link, mini = true)
                        }
                    }
                    Spacer(Modifier.height(10.dp))
                    AppField(confirm, { confirm = it }, placeholder = confirmHint)
                    Spacer(Modifier.height(10.dp))
                    AppButton(if (busy) "Удаляем…" else "Удалить аккаунт", {
                        if (!busy) {
                            busy = true; actionError = null
                            scope.launch {
                                val r = Api.post("/api/native/accounts/$id/delete", JSONObject().put("confirm", confirm.trim()))
                                busy = false
                                if (r.ok) {
                                    Messenger.show("Аккаунт удалён")
                                    nav.reset(Screen.Accounts)
                                } else {
                                    actionError = r.errorOr()
                                    Messenger.show(actionError!!, true)
                                }
                            }
                        }
                    }, kind = ButtonKind.Danger, enabled = !busy && confirm.isNotBlank(), modifier = Modifier.fillMaxWidth())
                }
            }
        }
        }
    }
}

@Composable
private fun ProxySection(d: JSONObject, acc: JSONObject, id: Int, busy: Boolean, act: (String, JSONObject?, () -> Unit) -> Unit, reload: Int) {
    val p = Pal()
    val uiKey = acc.s("updated_at") + "#" + reload
    val mode = d.s("proxy_mode", "panel")
    val proxies = d.arr("proxies").objects()
    val proxyApi = d.b("proxy_api")
    Column {
        key(uiKey) {
            var proto by remember { mutableStateOf("socks5") }
            var host by remember { mutableStateOf("") }
            var port by remember { mutableStateOf("") }
            var user by remember { mutableStateOf("") }
            var pass by remember { mutableStateOf("") }
            var secret by remember { mutableStateOf("") }
            PanelCard {
                H3("Прокси аккаунта · ${if (mode == "account") "свой список" else "сеть панели"}")
                SmallText("Режим сети определяет, куда идут вызовы Telegram для этого аккаунта. В режиме «список аккаунта» основной прокси пробуется первым, при сбое подключение идёт через следующий.")
                Spacer(Modifier.height(10.dp))
                Segmented(
                    listOf(Option("panel", "Сеть панели"), Option("account", "Список аккаунта")),
                    mode,
                    { chosen -> act("/api/native/accounts/$id/proxy/mode", JSONObject().put("mode", chosen)) {} },
                    Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(12.dp))
                H3("Список прокси")
                if (proxies.isEmpty()) {
                    Muted("Прокси пока нет. Добавьте хотя бы один, чтобы включить режим аккаунта.")
                } else {
                    if (proxyApi) {
                        AppButton("Проверить все прокси", { act("/api/native/accounts/$id/proxy/check-all", null) {} }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
                        Spacer(Modifier.height(6.dp))
                    }
                    proxies.forEach { proxy ->
                        Column(Modifier.fillMaxWidth().padding(vertical = 7.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(
                                    "${proxy.s("protocol_title")} ${proxy.s("host")}:${proxy.i("port")}${if (proxy.b("primary")) " · основной" else ""}",
                                    modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.Medium, color = p.text),
                                )
                                if (proxy.s("last_ok_at").isNotBlank()) Badge("отвечал", "ok")
                            }
                            val extras = buildList {
                                if (proxy.s("username").isNotBlank()) add("логин ${proxy.s("username")}")
                                if (proxy.b("has_secret")) add("секрет сохранён")
                                add("проверен: " + if (proxy.s("last_checked_at").isNotBlank()) Fmt.rel(proxy.s("last_checked_at")) else "ещё нет")
                            }
                            SmallText(extras.joinToString(" · "))
                            if (proxy.s("last_error").isNotBlank()) SmallText(proxy.s("last_error"), color = p.err)
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                if (!proxy.b("primary")) {
                                    AppButton("Сделать основным", { act("/api/native/accounts/$id/proxy/${proxy.i("id")}/primary", null) {} }, kind = ButtonKind.Link, mini = true, enabled = !busy)
                                }
                                if (proxyApi) {
                                    AppButton("Проверить", { act("/api/native/accounts/$id/proxy/${proxy.i("id")}/check", null) {} }, kind = ButtonKind.Link, mini = true, enabled = !busy)
                                }
                                AppButton("Удалить", { act("/api/native/accounts/$id/proxy/${proxy.i("id")}/delete", null) {} }, kind = ButtonKind.Link, mini = true, enabled = !busy)
                            }
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                H3("Добавить прокси")
                AppSelect(proto, d.arr("proxy_protocols").objects().map { Option(it.s("value"), it.s("label")) }, { proto = it }, label = "Протокол")
                Spacer(Modifier.height(8.dp))
                AppField(host, { host = it }, label = "Сервер", placeholder = "host:port или socks5://user:pass@host:port")
                Spacer(Modifier.height(8.dp))
                AppField(port, { port = it }, label = "Порт", placeholder = "1080", keyboardType = KeyboardType.Number)
                Spacer(Modifier.height(8.dp))
                AppField(user, { user = it }, label = "Логин", placeholder = "необязательно")
                Spacer(Modifier.height(8.dp))
                AppField(pass, { pass = it }, label = "Пароль", placeholder = "необязательно", password = true)
                Spacer(Modifier.height(8.dp))
                AppField(secret, { secret = it }, label = "Секрет MTProxy", placeholder = "только для MTProxy", password = true)
                Spacer(Modifier.height(6.dp))
                SmallText("Можно вставить ссылку socks5://…, http://… или tg://proxy?… в поле «Сервер»: протокол, логин, пароль и порт возьмутся из неё. HTTPS-прокси пока не поддерживаются.")
                Spacer(Modifier.height(10.dp))
                AppButton(if (busy) "Добавляем…" else "Добавить прокси", {
                    act("/api/native/accounts/$id/proxy/add", JSONObject()
                        .put("protocol", proto).put("host", host).put("port", port)
                        .put("username", user).put("password", pass).put("secret", secret)) {}
                }, enabled = !busy && host.isNotBlank(), modifier = Modifier.fillMaxWidth())
            }
        }
    }
}

@Composable
private fun SessionsSection(d: JSONObject, acc: JSONObject, id: Int) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var sessions by remember { mutableStateOf<List<JSONObject>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val available = acc.s("auth_state") == "READY" && d.b("sessions_available")

    fun load() {
        if (busy) return
        busy = true; error = null
        scope.launch {
            val r = Api.get("/api/native/accounts/$id/sessions")
            busy = false
            if (r.ok) sessions = r.data.arr("sessions").objects() else error = r.errorOr()
        }
    }

    PanelCard {
        if (!available) {
            SmallText("Сессии доступны для авторизованного аккаунта при настроенном Telegram API.")
        } else {
            SmallText("Устройства и приложения, где открыт этот аккаунт. Текущую сессию панели завершить нельзя.")
            Spacer(Modifier.height(10.dp))
            AppButton(if (busy) "Загружаем…" else "Загрузить сессии", { load() }, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
            error?.let { Spacer(Modifier.height(8.dp)); NoticeBox(it, "error") }
            val list = sessions
            if (list != null && list.isEmpty()) {
                Spacer(Modifier.height(8.dp)); Muted("Активных сессий не найдено.")
            }
            list?.forEach { s ->
                Spacer(Modifier.height(8.dp))
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(p.raise.copy(alpha = 0.45f)).padding(10.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(
                            listOf(s.s("app"), s.s("device")).filter { it.isNotBlank() }.joinToString(" · ").ifBlank { "Сессия" },
                            modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = p.text),
                        )
                        if (s.b("current")) Badge("текущая", "ok")
                    }
                    val meta = listOf(s.s("platform"), s.s("system"), s.s("ip"), s.s("country")).filter { it.isNotBlank() }.joinToString(" · ")
                    if (meta.isNotBlank()) SmallText(meta)
                    val active = s.s("active").ifBlank { s.s("created") }
                    if (active.isNotBlank()) SmallText("активность: ${Fmt.rel(active)}")
                    if (!s.b("current")) {
                        Spacer(Modifier.height(6.dp))
                        AppButton("Завершить", {
                            if (!busy) {
                                busy = true; error = null
                                scope.launch {
                                    val r = Api.post("/api/native/accounts/$id/sessions/revoke", JSONObject().put("hash", s.s("hash")))
                                    busy = false
                                    if (r.ok) {
                                        Messenger.show("Сессия завершена")
                                        load()
                                    } else error = r.errorOr()
                                }
                            }
                        }, kind = ButtonKind.Danger, mini = true, enabled = !busy)
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ data

@Composable
private fun SecretRow(label: String, value: String, revealed: Boolean, mono: Boolean = true) {
    val p = Pal()
    val clipboard = LocalClipboardManager.current
    Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(label, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium, color = p.muted))
            AppButton("Копировать", {
                clipboard.setText(AnnotatedString(value))
                Messenger.show("Скопировано: $label")
            }, kind = ButtonKind.Secondary, mini = true, enabled = value.isNotBlank())
        }
        Spacer(Modifier.height(4.dp))
        Box(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(p.raise.copy(alpha = 0.55f))
                .border(1.dp, p.line.copy(alpha = 0.7f), RoundedCornerShape(12.dp)).padding(horizontal = 12.dp, vertical = 10.dp),
        ) {
            Text(
                if (revealed) value else "•".repeat(36),
                style = TextStyle(fontSize = 13.sp, lineHeight = 18.sp, color = p.text, fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default),
            )
        }
    }
}

@Composable
fun AccountDataScreen(nav: Navigator, id: Int) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var reveal by remember { mutableStateOf(false) }
    var downloading by remember { mutableStateOf(false) }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/accounts/$id/data")
        if (r.ok) {
            data = r.data
            loadError = null
        } else loadError = r.error
    }

    ScreenBody {
        val d = data
        if (d == null) {
            if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
            return@ScreenBody
        }
        val acc = d.o("account") ?: JSONObject()
        val state = d.o("state") ?: JSONObject()
        val reg = d.o("reg") ?: JSONObject()
        val creds = d.o("credentials") ?: JSONObject()
        val device = d.o("device")
        H1("Полные данные")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            BackLink("← ${acc.s("display_name")}") { nav.pop() }
            Text("·", style = TextStyle(color = p.muted))
            BackLink("Редактировать") { nav.replace(Screen.AccountEdit(id)) }
        }
        Spacer(Modifier.height(8.dp))

        PanelCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Ключи и сессия", modifier = Modifier.weight(1f), style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                if (creds.b("available")) {
                    Badge(if (creds.b("valid")) "данные валидны" else "данные не валидны", if (creds.b("valid")) "ok" else "err")
                }
            }
            if (creds.b("available")) {
                Spacer(Modifier.height(6.dp))
                val info = buildList {
                    add("Ключ ${creds.i("key_bytes")} байт")
                    add("DC ${creds.i("dc_id")}")
                    if (!creds.b("dc_matches")) add("DC не совпадает с сохранённым при авторизации (${acc.i("session_dc")})")
                    add("взято из сохранённой сессии аккаунта")
                }.joinToString(" · ")
                SmallText(info, color = if (creds.b("dc_matches")) p.muted else p.err)
                Spacer(Modifier.height(6.dp))
                SecretRow("Auth Key (HEX)", creds.s("auth_key_hex"), reveal)
                SecretRow("DC ID", creds.i("dc_id").toString(), reveal, mono = true)
                SecretRow("Auth Key (HEX):DC ID", creds.s("combined"), reveal)
                SecretRow("Session String", creds.s("session_string"), reveal)
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AppButton(if (reveal) "Скрыть" else "Показать", { reveal = !reveal }, kind = ButtonKind.Secondary, mini = true)
                    if (acc.s("auth_state") == "READY") {
                        AppButton(if (downloading) "Готовим…" else "Скачать .session", {
                            if (!downloading) {
                                downloading = true
                                scope.launch {
                                    val suggested = (acc.s("username").ifBlank { acc.s("phone") }.trim('+')) + ".session"
                                    val outcome = Api.download("/api/native/accounts/$id/session", suggested = suggested, method = "POST", kind = Storage.KIND_TELETHON)
                                    downloading = false
                                    if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
                                }
                            }
                        }, kind = ButtonKind.Secondary, mini = true, enabled = !downloading)
                    }
                }
                Spacer(Modifier.height(8.dp))
                KeyValueText("Пароль", "не хранится в панели (2FA-пароль и локальный пароль TData) — сессия работает без него")
                KeyValueText("Ключ зафиксирован", if (acc.s("synced_at").isNotBlank()) Fmt.abs(acc.s("synced_at")) else "при авторизации")
                SmallText("Auth Key выдаёт Telegram при входе, DC фиксируется при авторизации — дальше они не меняются. Значения читаются из сохранённой сессии, поэтому всегда совпадают с аккаунтом.")
            } else {
                Spacer(Modifier.height(8.dp))
                NoticeBox(creds.s("error").ifBlank { "Данные сессии недоступны." }, "warn")
            }
        }

        Spacer(Modifier.height(12.dp))
        PanelCard {
            H3("Основное")
            Spacer(Modifier.height(4.dp))
            KeyValueText("Телефон", acc.s("phone"))
            KeyValueText("Telegram ID", acc.s("tg_user_id").ifBlank { "—" })
            KeyValueText("Username", acc.s("username").let { if (it.isNotBlank()) "@$it" else "—" })
            KeyValueText("Имя", acc.s("first_name").ifBlank { "—" })
            KeyValueText("Фамилия", acc.s("last_name").ifBlank { "—" })
            KeyValueText("Имя в Telegram", realName(acc).ifBlank { "—" })
            KeyValue("Статус") {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    StateBadge(state.s("status", "ok"), state.s("label", ""))
                    if (state.b("quarantine")) Badge("карантин", "risk")
                    SmallText("· ${state.s("reason")}")
                }
            }
            KeyValueText(
                "Авторизация",
                d.s("auth_label") + if (state.s("last_check_at").isNotBlank()) " · последняя проверка ${Fmt.abs(state.s("last_check_at"))}" else "",
            )
            KeyValueText("Добавлен", Fmt.abs(acc.s("created_at")))
            KeyValueText("Источник", d.s("source_label").ifBlank { "—" })
            KeyValueText("Синхронизация", if (acc.s("synced_at").isNotBlank()) Fmt.abs(acc.s("synced_at")) else "никогда")
            KeyValueText(
                "Дата регистрации",
                when {
                    reg.s("text").isNotBlank() -> reg.s("text") + if (reg.b("manual")) " · вручную" else ""
                    acc.s("auth_state") == "READY" -> "определится при синхронизации"
                    else -> "—"
                },
            )
            KeyValue("Ограничения") {
                Column {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        when (acc.s("spam_state")) {
                            "free" -> Badge("нет", "ok")
                            "limited" -> Badge("ограничен", "err")
                            "" -> Muted("не проверялись")
                            else -> Badge(acc.s("spam_state"), "muted")
                        }
                        if (acc.s("spam_checked_at").isNotBlank()) SmallText("· проверено ${Fmt.abs(acc.s("spam_checked_at"))}")
                    }
                    if (acc.s("spam_details").isNotBlank()) SmallText("Ответ @SpamBot: ${acc.s("spam_details")}")
                }
            }
            KeyValueText("Соединение", if (acc.s("proxy_mode") == "account") "прокси аккаунта" else "сеть панели")
            KeyValue("Папки") {
                val folders = d.arr("folders").objects()
                if (folders.isEmpty()) Muted("—")
                else {
                    @OptIn(ExperimentalLayoutApi::class)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp)) { folders.forEach { Badge(it.s("label"), "info") } }
                }
            }
            if (acc.s("custom_tag").isNotBlank()) KeyValueText("Метка", acc.s("custom_tag"))
            if (acc.s("custom_note").isNotBlank()) KeyValueText("Заметка", acc.s("custom_note"))
            if (acc.s("last_error").isNotBlank()) KeyValueText("Последняя ошибка", acc.s("last_error"), p.err)
            KeyValueText("ID в базе", id.toString())
            KeyValueText("Обновлён", Fmt.abs(acc.s("updated_at")))
        }

        Spacer(Modifier.height(12.dp))
        PanelCard {
            H3("Устройство")
            if (device != null) {
                Spacer(Modifier.height(4.dp))
                KeyValueText("Профиль", device.s("name"))
                KeyValueText("Платформа", device.s("platform"))
                KeyValueText("Модель", device.s("device_model"))
                KeyValueText("Версия системы", device.s("system_version"))
                KeyValueText("Версия приложения", device.s("app_version"))
                KeyValueText("Язык", "${device.s("lang_code")} · ${device.s("system_lang_code")}")
                KeyValueText("Применён", if (acc.l("device_profile_applied_at") > 0) "да" else "ещё нет")
            } else {
                Spacer(Modifier.height(4.dp))
                Muted("Профиль устройства не назначен.")
            }
        }
    }
}
