package com.tufajd.holdersfera

import androidx.compose.foundation.background
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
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
import androidx.compose.foundation.text.selection.SelectionContainer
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
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.net.URLEncoder

private fun e(v: String): String = URLEncoder.encode(v, "UTF-8")

// ------------------------------------------------------------------ folders

@Composable
private fun FolderAccountRow(acc: JSONObject, syncAvailable: Boolean, busy: Boolean, onOpen: () -> Unit, onSync: () -> Unit, onSpam: () -> Unit) {
    val p = Pal()
    val color = acc.s("custom_color")
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (color.isNotBlank()) {
            Box(Modifier.width(3.dp).height(38.dp).clip(RoundedCornerShape(2.dp)).background(hexColor(color, p.accent)))
        }
        Row(modifier = Modifier.weight(1f).clickable { onOpen() }, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            AvatarView(acc.s("avatar_url"), acc.s("display_name").trimStart('@', '+', '•', ' ').take(1).uppercase().ifBlank { "?" }, 36.dp)
            Column(Modifier.weight(1f)) {
                Text(
                    (if (acc.s("custom_emoji").isNotBlank()) acc.s("custom_emoji") + " " else "") + acc.s("display_name"),
                    style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = p.text),
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(3.dp))
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    StateBadge(acc.s("badge_status", "ok"), acc.s("badge", ""))
                    if (acc.b("quarantine")) Badge("карантин", "risk")
                }
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(acc.s("phone").ifBlank { acc.s("phone_masked") }, style = TextStyle(fontSize = 11.5.sp, color = p.muted))
                    val username = acc.s("username")
                    if (username.isNotBlank()) Text("· @$username", style = TextStyle(fontSize = 11.5.sp, color = p.muted))
                }
            }
        }
        if (syncAvailable) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                AppButton("Проверить", onSync, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
                AppButton("@SpamBot", onSpam, kind = ButtonKind.Secondary, mini = true, enabled = !busy)
            }
        }
    }
}

@Composable
private fun FolderEditForm(node: JSONObject, flat: List<JSONObject>, blocked: List<Int>, busy: Boolean, onSave: (name: String, emoji: String, parent: String) -> Unit, onDelete: () -> Unit) {
    val p = Pal()
    val nodeId = node.i("id")
    var name by remember { mutableStateOf(node.s("name")) }
    var emoji by remember { mutableStateOf(node.s("emoji")) }
    var parent by remember { mutableStateOf(node.opt("parent_id")?.takeIf { it != JSONObject.NULL }?.toString() ?: "") }
    var confirmDelete by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(top = 8.dp).clip(RoundedCornerShape(14.dp)).background(p.raise.copy(alpha = 0.4f)).padding(10.dp)) {
        AppField(name, { name = it }, label = "Название")
        Spacer(Modifier.height(8.dp))
        AppField(emoji, { emoji = it }, label = "Эмодзи", placeholder = "🙂")
        Spacer(Modifier.height(8.dp))
        val options = listOf(Option("", "— корень —")) + flat.filter { it.i("id") !in blocked }.map { Option(it.i("id").toString(), it.s("label")) }
        AppSelect(parent, options, { parent = it }, label = "Внутри")
        Spacer(Modifier.height(10.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton(if (busy) "Сохраняем…" else "Сохранить", { onSave(name.trim(), emoji.trim(), parent) }, enabled = !busy && name.isNotBlank(), mini = true, modifier = Modifier.weight(1f))
            AppButton("Удалить папку", { confirmDelete = true }, kind = ButtonKind.Danger, mini = true, enabled = !busy)
        }
    }
    if (confirmDelete) {
        ModalDialog("Удалить папку?", { confirmDelete = false }) {
            Muted("Удалить «${node.s("name")}» вместе с вложенными? Аккаунты останутся в панели без этой папки.")
            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppButton("Удалить", { confirmDelete = false; onDelete() }, kind = ButtonKind.Danger, modifier = Modifier.weight(1f))
                AppButton("Отмена", { confirmDelete = false }, kind = ButtonKind.Secondary, modifier = Modifier.weight(1f))
            }
        }
    }
}

private fun countNode(node: JSONObject): Int =
    node.arr("accounts").length() + node.arr("children").objects().sumOf { countNode(it) }

@Composable
private fun FolderNodeView(
    node: JSONObject,
    depth: Int,
    expanded: Set<String>,
    flat: List<JSONObject>,
    blocked: Map<String, List<Int>>,
    syncAvailable: Boolean,
    busy: Boolean,
    onToggle: (String) -> Unit,
    onReload: () -> Unit,
    onAction: (String) -> Unit,
    onSave: (Int, JSONObject) -> Unit,
    nav: Navigator,
) {
    val p = Pal()
    val key = node.i("id").toString()
    val isOpen = key in expanded
    val accounts = node.arr("accounts").objects()
    val children = node.arr("children").objects()
    val shape = RoundedCornerShape(14.dp)
    val enter = Modifier.cardEnter()
    Column(Modifier.fillMaxWidth().then(enter).padding(start = (depth * 10).dp, top = 8.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth().clip(shape).background(p.raise.copy(alpha = 0.45f))
                .border(1.dp, p.line.copy(alpha = 0.7f), shape).clickable { onToggle(key) }
                .padding(horizontal = 12.dp, vertical = 11.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            val emoji = node.s("emoji")
            if (emoji.isNotBlank()) Text(emoji, style = TextStyle(fontSize = 16.sp))
            Text(node.s("name"), modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text), maxLines = 1, overflow = TextOverflow.Ellipsis)
            Badge("${countNode(node)}", "accent")
            Text(if (isOpen) "▴" else "▾", style = TextStyle(fontSize = 14.sp, color = p.muted))
        }
        AnimatedVisibility(
            visible = isOpen,
            enter = expandVertically(tween(260)) + fadeIn(tween(180)),
            exit = shrinkVertically(tween(220)) + fadeOut(tween(140)),
        ) {
            PanelCard(modifier = Modifier.padding(top = 6.dp), padding = 12.dp) {
                if (accounts.isEmpty() && children.isEmpty()) {
                    Muted("В этой папке пока нет аккаунтов.", fontSize = 12)
                }
                accounts.forEachIndexed { index, acc ->
                    if (index > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.35f)))
                    FolderAccountRow(
                        acc, syncAvailable, busy,
                        onOpen = { nav.push(Screen.Account(acc.i("id"))) },
                        onSync = { onAction("/api/native/accounts/${acc.i("id")}/sync") },
                        onSpam = { onAction("/api/native/accounts/${acc.i("id")}/spam") },
                    )
                }
                if (children.isNotEmpty()) {
                    children.forEach { child ->
                        FolderNodeView(child, depth + 1, expanded, flat, blocked, syncAvailable, busy, onToggle, onReload, onAction, onSave, nav)
                    }
                }
                var editOpen by remember { mutableStateOf(false) }
                Spacer(Modifier.height(8.dp))
                BackLink(if (editOpen) "Изменить папку ▴" else "Изменить папку ▾") { editOpen = !editOpen }
                AnimatedVisibility(
                    visible = editOpen,
                    enter = expandVertically(tween(240)) + fadeIn(tween(160)),
                    exit = shrinkVertically(tween(200)) + fadeOut(tween(120)),
                ) {
                    FolderEditForm(
                        node, flat, blocked[key] ?: emptyList(), busy,
                        onSave = { name, emoji, parent ->
                            val body = JSONObject().put("name", name).put("emoji", emoji).put("parent_id", parent)
                            onSave(node.i("id"), body)
                        },
                        onDelete = { onAction("/api/native/folders/${node.i("id")}/delete") },
                    )
                }
            }
        }
    }
}

@Composable
fun FoldersScreen(nav: Navigator) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var expanded by remember { mutableStateOf(setOf<String>()) }
    var newOpen by remember { mutableStateOf(false) }
    var name by remember { mutableStateOf("") }
    var emoji by remember { mutableStateOf("") }
    var parent by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var notice by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/folders")
        if (r.ok) {
            data = r.data
            error = null
        } else error = r.error
    }

    fun applyResult(r: ApiResult) {
        busy = false
        if (r.ok) {
            if (r.data.has("tree")) data = r.data
            notice = r.notice()
            r.notice()?.let { Messenger.show(it) }
            r.warning()?.let { Messenger.show(it, true) }
        } else {
            error = r.errorOr()
            Messenger.show(r.errorOr(), true)
        }
    }

    fun saveFolder(fid: Int, body: JSONObject) {
        if (busy) return
        busy = true; error = null; notice = null
        scope.launch {
            val r = Api.post("/api/native/folders/$fid/edit", body)
            applyResult(r)
        }
    }

    fun action(path: String) {
        if (busy) return
        busy = true; error = null; notice = null
        scope.launch {
            val r = Api.postEmpty(path)
            applyResult(r)
        }
    }

    ScreenBody {
        H1("Папки")
        notice?.let { NoticeBox(it, "notice") }
        error?.let { NoticeBox(it, "error") }

        PanelCard(padding = 12.dp) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().clickable { newOpen = !newOpen }) {
                Text("Новая папка", modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                Text(if (newOpen) "▴" else "▾", style = TextStyle(fontSize = 14.sp, color = p.muted))
            }
            AnimatedVisibility(
                visible = newOpen,
                enter = expandVertically(tween(240)) + fadeIn(tween(160)),
                exit = shrinkVertically(tween(200)) + fadeOut(tween(120)),
            ) {
                Column {
                Spacer(Modifier.height(10.dp))
                AppField(name, { name = it }, label = "Название", placeholder = "Например, Клиенты")
                Spacer(Modifier.height(8.dp))
                AppField(emoji, { emoji = it }, label = "Эмодзи", placeholder = "🙂")
                Spacer(Modifier.height(8.dp))
                val flat = data?.arr("flat")?.objects() ?: emptyList()
                AppSelect(parent, listOf(Option("", "— корень —")) + flat.map { Option(it.i("id").toString(), it.s("label")) }, { parent = it }, label = "Внутри")
                Spacer(Modifier.height(10.dp))
                AppButton(if (busy) "Создаём…" else "Создать", {
                    if (!busy && name.isNotBlank()) {
                        busy = true; error = null; notice = null
                        scope.launch {
                            val r = Api.post("/api/native/folders", JSONObject().put("name", name.trim()).put("emoji", emoji.trim()).put("parent_id", parent))
                            applyResult(r)
                            if (r.ok) {
                                name = ""; emoji = ""; parent = ""; newOpen = false
                            }
                        }
                    }
                }, enabled = !busy && name.isNotBlank(), modifier = Modifier.fillMaxWidth())
                }
            }
        }

        val d = data
        if (d == null) {
            if (error == null) LoadingView()
            return@ScreenBody
        }
        val flat = d.arr("flat").objects()
        val blockedObj = d.o("blocked") ?: JSONObject()
        val blocked = blockedObj.keys().asSequence().associateWith { k ->
            blockedObj.arr(k).let { arr -> (0 until arr.length()).map { arr.optInt(it) } }
        }
        val syncAvailable = d.b("sync_available")

        // «Без папки»
        val loose = d.arr("loose").objects()
        val noneOpen = "none" in expanded
        val shape = RoundedCornerShape(14.dp)
        Spacer(Modifier.height(4.dp))
        Row(
            modifier = Modifier.fillMaxWidth().clip(shape).background(p.raise.copy(alpha = 0.45f))
                .border(1.dp, p.line.copy(alpha = 0.7f), shape)
                .clickable { expanded = if (noneOpen) expanded - "none" else expanded + "none" }
                .padding(horizontal = 12.dp, vertical = 11.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text("Без папки", modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = p.text))
            Badge("${d.i("unfiled")}", "accent")
            Text(if (noneOpen) "▴" else "▾", style = TextStyle(fontSize = 14.sp, color = p.muted))
        }
        AnimatedVisibility(
            visible = noneOpen,
            enter = expandVertically(tween(260)) + fadeIn(tween(180)),
            exit = shrinkVertically(tween(220)) + fadeOut(tween(140)),
        ) {
            PanelCard(modifier = Modifier.padding(top = 6.dp), padding = 12.dp) {
                if (loose.isEmpty()) Muted("Все аккаунты разложены по папкам.", fontSize = 12)
                loose.forEachIndexed { index, acc ->
                    if (index > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.35f)))
                    FolderAccountRow(
                        acc, syncAvailable, busy,
                        onOpen = { nav.push(Screen.Account(acc.i("id"))) },
                        onSync = { action("/api/native/accounts/${acc.i("id")}/sync") },
                        onSpam = { action("/api/native/accounts/${acc.i("id")}/spam") },
                    )
                }
            }
        }

        val tree = d.arr("tree").objects()
        tree.forEach { node ->
            key("folder-${node.i("id")}") {
                FolderNodeView(
                    node, 0, expanded, flat, blocked, syncAvailable, busy,
                    onToggle = { key -> expanded = if (key in expanded) expanded - key else expanded + key },
                    onReload = { reload++ },
                    onAction = { path -> action(path) },
                    onSave = { fid, body -> saveFolder(fid, body) },
                    nav = nav,
                )
            }
        }
        if (tree.isEmpty()) {
            Spacer(Modifier.height(10.dp))
            Muted("Своих папок пока нет.")
        }
        Spacer(Modifier.height(14.dp))
        SmallText("Вложенность до ${d.i("max_depth")} уровней. Всего аккаунтов: ${d.i("total")}. Аккаунты переносятся пачкой на странице «Аккаунты»: отметьте галочками и выберите папку.")
        Spacer(Modifier.height(4.dp))
        BackLink("Аккаунты →") { nav.reset(Screen.Accounts) }
    }
}

// ------------------------------------------------------------------ send

@Composable
fun SendScreen(nav: Navigator, initialAccount: Int?) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var accountId by remember { mutableStateOf(initialAccount?.toString() ?: "") }
    var target by remember { mutableStateOf("") }
    var format by remember { mutableStateOf("") }
    var text by remember { mutableStateOf("") }
    var fileName by remember { mutableStateOf("") }
    var fileBytes by remember { mutableStateOf<ByteArray?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var warn by remember { mutableStateOf<String?>(null) }

    val pickFile = rememberFilePicker("*/*") { name, bytes ->
        fileName = name; fileBytes = bytes
    }

    LaunchedEffect(reload) {
        val r = Api.get("/api/native/send")
        if (r.ok) {
            data = r.data
            loadError = null
            val list = r.data.arr("accounts").objects()
            if (accountId.isBlank() && list.isNotEmpty()) accountId = list.first().i("id").toString()
            if (list.isNotEmpty() && list.none { it.i("id").toString() == accountId }) accountId = list.first().i("id").toString()
        } else loadError = r.error
    }

    ScreenBody {
        H1("Отправка сообщения")
        AccountNotices(error, notice, warn)
        val d = data
        if (d == null) {
            if (loadError != null) ErrorBox(loadError!!) { reload++ } else LoadingView()
            return@ScreenBody
        }
        if (!d.b("api_ready")) {
            Muted("Отправка недоступна: добавьте TG_API_ID и TG_API_HASH в .env и перезапустите приложение.")
        } else if (d.arr("accounts").length() == 0) {
            Muted("Нет готовых аккаунтов.")
            Spacer(Modifier.height(6.dp))
            AppButton("Добавить и авторизовать аккаунт", { nav.push(Screen.AddAccount) }, kind = ButtonKind.Secondary)
        } else {
            PanelCard {
                AppSelect(
                    accountId,
                    d.arr("accounts").objects().map { Option(it.i("id").toString(), it.s("label")) },
                    { accountId = it }, label = "Аккаунт",
                )
                Spacer(Modifier.height(8.dp))
                AppField(target, { target = it }, label = "Получатель", placeholder = "@username, ID 123456789, +79991234567 или t.me/…")
                Spacer(Modifier.height(8.dp))
                AppSelect(format, d.arr("formats").objects().map { Option(it.s("value"), it.s("label")) }, { format = it }, label = "Формат текста")
                Spacer(Modifier.height(8.dp))
                AppField(text, { text = it.take(4096) }, label = "Текст", placeholder = "Сообщение или подпись; можно оставить пустым, если есть файл", singleLine = false, minHeight = 110.dp)
                Spacer(Modifier.height(8.dp))
                FilePickerRow("Файл (необязательно, до ${d.i("upload_mb")} МБ)", fileName, { pickFile() }) {
                    fileName = ""; fileBytes = null
                }
                Spacer(Modifier.height(12.dp))
                AppButton(if (busy) "Отправляем…" else "Отправить", {
                    if (!busy) {
                        if (accountId.isBlank()) { error = "Выберите аккаунт"; return@AppButton }
                        if (target.isBlank()) { error = "Укажите получателя"; return@AppButton }
                        if (text.isBlank() && fileBytes == null) { error = "Введите текст или приложите файл"; return@AppButton }
                        busy = true; error = null; notice = null; warn = null
                        scope.launch {
                            val fields = mapOf(
                                "account_id" to accountId, "target" to target.trim(),
                                "format" to format, "text" to text,
                            )
                            val r = Api.upload("/api/native/send", fields, fileBytes, fileName.ifBlank { null })
                            busy = false
                            if (r.ok) {
                                notice = r.notice()
                                warn = r.warning()
                                if (notice != null || warn != null) Messenger.show((notice ?: warn)!!, warn != null)
                                target = ""; text = ""; fileName = ""; fileBytes = null
                                reload++
                            } else {
                                error = r.errorOr()
                                Messenger.show(error!!, true)
                            }
                        }
                    }
                }, enabled = !busy, modifier = Modifier.fillMaxWidth())
            }
            Spacer(Modifier.height(8.dp))
            SmallText("Одно сообщение с одного аккаунта. Исход «неизвестен» не повторяется автоматически: если связь оборвалась, проверьте чат вручную.")
        }

        H2("Последние отправки")
        val recent = d.arr("recent").objects()
        if (recent.isEmpty()) {
            Muted("Ещё ничего не отправляли.")
        } else {
            PanelCard(padding = 4.dp) {
                recent.forEachIndexed { index, job ->
                    if (index > 0) Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.35f)))
                    val st = job.s("status")
                    val kind = when (st) {
                        "succeeded" -> "ok"
                        "unknown" -> "risk"
                        "failed", "cancelled" -> "err"
                        else -> "info"
                    }
                    Column(Modifier.fillMaxWidth().clickable { nav.push(Screen.Logs) }.padding(horizontal = 10.dp, vertical = 9.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(job.s("chat", "—"), modifier = Modifier.weight(1f), style = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = p.text), maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Badge(job.s("label", st), kind)
                        }
                        @OptIn(ExperimentalLayoutApi::class)
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            if (job.s("file_name").isNotBlank()) SmallText(job.s("file_name"))
                            SmallText(Fmt.abs(job.s("created_at")))
                            if (job.s("file_kind").isNotBlank()) Badge(job.s("file_kind"), "muted")
                        }
                        if (job.s("text").isNotBlank()) SmallText(job.s("text"), Modifier.fillMaxWidth())
                        if (job.s("error").isNotBlank()) SmallText(job.s("error"), color = p.err)
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ logs

@Composable
fun LogsScreen(nav: Navigator) {
    val p = Pal()
    val scope = rememberCoroutineScope()
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableStateOf(0) }
    var level by remember { mutableStateOf("") }
    var event by remember { mutableStateOf("") }
    var account by remember { mutableStateOf("") }
    var days by remember { mutableStateOf("7") }
    var q by remember { mutableStateOf("") }

    LaunchedEffect(reload) {
        val path = "/api/native/logs?level=${e(level)}&event=${e(event)}&account=${e(account)}&days=${e(days)}&q=${e(q)}"
        val r = Api.get(path)
        if (r.ok) {
            data = r.data
            loadError = null
        } else loadError = r.error
    }

    fun export(format: String) {
        scope.launch {
            val query = "format=$format" + (if (level.isNotBlank()) "&level=${e(level)}" else "") +
                (if (event.isNotBlank()) "&event=${e(event)}" else "") +
                (if (account.isNotBlank()) "&account=${e(account)}" else "") +
                "&days=${e(days)}" + (if (q.isNotBlank()) "&q=${e(q)}" else "")
            val ext = if (format == "json") "json" else "csv"
            val outcome = Api.download("/logs/export?$query", suggested = "holder-logs.$ext", kind = Storage.KIND_LOGS)
            if (outcome.ok) Messenger.show("Сохранено: ${outcome.path}") else Messenger.show(outcome.error ?: "Не удалось скачать", true)
        }
    }

    ScreenBody {
        val d = data
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                H1("Журнал")
                SmallText("Коды, пароли, сессии и секреты прокси сюда не попадают.")
            }
            AppButton("CSV", { export("csv") }, kind = ButtonKind.Secondary, mini = true)
            Spacer(Modifier.width(6.dp))
            AppButton("JSON", { export("json") }, kind = ButtonKind.Secondary, mini = true)
        }
        if (loadError != null) ErrorBox(loadError!!) { reload++ }
        PanelCard(modifier = Modifier.padding(top = 10.dp), padding = 12.dp) {
            val levels = d?.arr("levels")?.objects()?.map { Option(it.s("value"), it.s("label")) } ?: listOf(Option("", "все"))
            val events = listOf(Option("", "все")) + (d?.arr("events")?.objects()?.map { Option(it.s("value"), it.s("label")) } ?: emptyList())
            val periods = d?.arr("periods")?.objects()?.map { Option(it.i("value").toString(), it.s("label")) } ?: listOf(Option("7", "за 7 дней"))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppSelect(level, levels, { level = it }, label = "Уровень", modifier = Modifier.weight(1f))
                AppSelect(days, periods, { days = it }, label = "Период", modifier = Modifier.weight(1f))
            }
            Spacer(Modifier.height(8.dp))
            AppSelect(event, events, { event = it }, label = "Событие")
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppField(account, { account = it.filter { ch -> ch.isDigit() } }, label = "Аккаунт", placeholder = "id", modifier = Modifier.weight(1f), keyboardType = KeyboardType.Number)
                AppField(q, { q = it }, label = "Поиск по событию или meta", placeholder = "например, PEER_FLOOD", modifier = Modifier.weight(1f))
            }
            Spacer(Modifier.height(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AppButton("Показать", { reload++ })
                AppButton("Сбросить", {
                    level = ""; event = ""; account = ""; days = "7"; q = ""; reload++
                }, kind = ButtonKind.Secondary)
            }
            Spacer(Modifier.height(6.dp))
            SmallText("Найдено: ${d?.i("total") ?: 0} · показаны последние ${d?.arr("rows")?.length() ?: 0}")
        }

        Spacer(Modifier.height(10.dp))
        val rows = d?.arr("rows")?.objects() ?: emptyList()
        GlassCard(padding = 4.dp) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("ВРЕМЯ", modifier = Modifier.width(84.dp), style = TextStyle(fontSize = 10.5.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.8.sp, color = p.muted))
                Text("УРОВЕНЬ", modifier = Modifier.width(58.dp), style = TextStyle(fontSize = 10.5.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.8.sp, color = p.muted))
                Text("СОБЫТИЕ", style = TextStyle(fontSize = 10.5.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.8.sp, color = p.muted))
            }
            if (rows.isEmpty()) {
                Box(Modifier.padding(14.dp)) { Muted("За выбранный период событий нет. Сбросьте фильтры.") }
            } else {
                rows.forEach { row ->
                    Box(Modifier.fillMaxWidth().height(1.dp).background(p.line.copy(alpha = 0.35f)))
                    val lvl = row.s("level", "info")
                    Row(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 9.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.Top) {
                        Text(Fmt.abs(row.s("ts")), modifier = Modifier.width(84.dp), style = TextStyle(fontSize = 11.5.sp, color = p.muted))
                        Box(Modifier.width(58.dp).padding(top = 2.dp)) {
                            if (lvl == "warn" || lvl == "error") Badge(lvl, if (lvl == "error") "err" else "warn")
                            else Dot(p.accent, 7.dp)
                        }
                        Column(Modifier.weight(1f)) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                                Text(row.s("label", row.s("event")), style = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.Medium, lineHeight = 17.sp, color = p.text))
                                val accId = row.i("account_id")
                                if (accId > 0) {
                                    Text("#$accId", modifier = Modifier.clickable { nav.push(Screen.Account(accId)) }, style = TextStyle(fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold, color = p.accent))
                                }
                            }
                            if (row.s("label") != row.s("event")) {
                                Text("#" + row.s("event"), style = TextStyle(fontSize = 11.sp, color = p.muted, fontFamily = FontFamily.Monospace))
                            }
                            val meta = row.s("meta")
                            if (meta.isNotBlank()) {
                                SelectionContainer {
                                    Text(meta, style = TextStyle(fontSize = 11.5.sp, lineHeight = 16.sp, color = p.muted))
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
