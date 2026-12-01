package com.tufajd.holdersfera

import android.Manifest
import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.DocumentsContract
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.biometric.BiometricManager
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

private const val PREFS = "holder"
private const val DEFAULT_PORT = 4433
private const val DEFAULT_DATA = "/sdcard/holder"

private data class SettingsDraft(
    val embedded: Boolean,
    val port: String,
    val url: String,
    val dir: String,
)

@Stable
private class SettingsState(
    tab: Int,
    embedded: Boolean,
    port: String,
    url: String,
    dir: String,
) {
    var tab by mutableStateOf(tab)
    var embedded by mutableStateOf(embedded)
    var port by mutableStateOf(port)
    var url by mutableStateOf(url)
    var dir by mutableStateOf(dir)

    companion object {
        val Saver: Saver<SettingsState, Any> = listSaver(
            save = { listOf(it.tab, it.embedded, it.port, it.url, it.dir) },
            restore = {
                SettingsState(
                    tab = it[0] as Int,
                    embedded = it[1] as Boolean,
                    port = it[2] as String,
                    url = it[3] as String,
                    dir = it[4] as String,
                )
            },
        )
    }
}

class SettingsActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
        val initial = SettingsDraft(
            embedded = prefs.getString("mode", "embedded") != "external",
            port = prefs.getInt("port", DEFAULT_PORT).toString(),
            url = prefs.getString("url", "") ?: "",
            dir = prefs.getString("data_root", DEFAULT_DATA) ?: DEFAULT_DATA,
        )
        setContent {
            HolderTheme {
                SettingsScreen(
                    initial = initial,
                    version = versionName(),
                    packageName = packageName,
                    initialNotify = prefs.getBoolean("notify_events", true),
                    initialLock = prefs.getBoolean("biometric_lock", false),
                    onToggleNotify = { enabled -> setNotify(enabled) },
                    onToggleLock = { enabled -> setLock(enabled) },
                    onSave = { draft ->
                        persist(draft)
                        Toast.makeText(this@SettingsActivity, "Сохранено, перезапуск…", Toast.LENGTH_SHORT).show()
                        restartSoon()
                    },
                    onCreateDirs = { dir -> makeDirs(dir) },
                    onOpenExports = { dir -> openExports(dir) },
                    onReset = {
                        getSharedPreferences(PREFS, MODE_PRIVATE).edit().clear().commit()
                        restartSoon()
                    },
                    onBack = { finish() },
                )
            }
        }
    }

    private fun persist(draft: SettingsDraft) {
        val editor = getSharedPreferences(PREFS, MODE_PRIVATE).edit()
        if (draft.embedded) {
            editor.putString("mode", "embedded")
                .putInt("port", draft.port.toIntOrNull() ?: DEFAULT_PORT)
            normalizeDir(draft.dir)?.let { editor.putString("data_root", it) }
            editor.remove("url")
        } else {
            editor.putString("mode", "external").putString("url", normalizeUrl(draft.url))
            normalizeDir(draft.dir)?.let { editor.putString("data_root", it) }
        }
        editor.commit()
    }

    private fun setNotify(enabled: Boolean) {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit()
            .putBoolean("notify_events", enabled)
            .apply()
        if (enabled && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
            && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 91)
        }
    }

    private fun setLock(enabled: Boolean) {
        getSharedPreferences(PREFS, MODE_PRIVATE).edit()
            .putBoolean("biometric_lock", enabled)
            .apply()
        toast(if (enabled) "Блокировка включена" else "Блокировка выключена")
    }

    private fun normalizeDir(path: String): String? {
        val trimmed = path.trim()
        if (!trimmed.startsWith("/") || trimmed.length < 2) {
            return null
        }
        return trimmed.trimEnd('/')
    }

    private fun normalizeUrl(raw: String): String {
        var url = raw.trim()
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            url = "http://$url"
        }
        return url.trimEnd('/')
    }

    private fun makeDirs(dir: String) {
        val root = normalizeDir(dir) ?: run {
            toast("Укажите абсолютный путь к каталогу")
            return
        }
        val subs = arrayOf("database", "sessions", "exports", "imports", "logs", "tmp", "backups")
        try {
            val base = java.io.File(root)
            if (!base.exists() && !base.mkdirs()) {
                throw IllegalStateException("нет доступа")
            }
            subs.forEach { java.io.File(base, it).mkdirs() }
            toast("Каталоги готовы")
        } catch (e: Exception) {
            toast("Не удалось создать: ${e.message}")
        }
    }

    private fun openExports(dir: String) {
        val root = normalizeDir(dir) ?: run {
            toast("Укажите абсолютный путь к каталогу")
            return
        }
        val relative = if (root.startsWith("/sdcard/")) root.substring("/sdcard/".length) else null
        if (!relative.isNullOrEmpty()) {
            val docId = "primary:$relative/exports"
            val uri = DocumentsContract.buildDocumentUri(
                "com.android.externalstorage.documents", docId,
            )
            val view = Intent(Intent.ACTION_VIEW)
            view.setDataAndType(uri, DocumentsContract.Document.MIME_TYPE_DIR)
            view.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            try {
                startActivity(view)
                return
            } catch (_: Exception) {
            }
            val pick = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                pick.putExtra("android.provider.extra.INITIAL_URI", uri)
            }
            try {
                startActivity(pick)
                return
            } catch (_: Exception) {
            }
        }
        toast("Экспорты: $root/exports")
    }

    private fun restartSoon() {
        Handler(Looper.getMainLooper()).postDelayed({ restart() }, 650)
    }

    private fun restart() {
        val intent = Intent(this, MainActivity::class.java)
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        var flags = PendingIntent.FLAG_CANCEL_CURRENT
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            flags = flags or PendingIntent.FLAG_IMMUTABLE
        }
        val pending = PendingIntent.getActivity(this, 4501, intent, flags)
        val alarm = getSystemService(Context.ALARM_SERVICE) as? AlarmManager
        alarm?.set(AlarmManager.RTC, System.currentTimeMillis() + 500, pending)
        finishAffinity()
        android.os.Process.killProcess(android.os.Process.myPid())
    }

    private fun versionName(): String {
        return try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: "1.0-beta"
        } catch (e: Exception) {
            "1.0-beta"
        }
    }

    private fun toast(text: String) {
        Toast.makeText(this, text, Toast.LENGTH_SHORT).show()
    }
}

@Composable
private fun HolderTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val context = LocalContext.current
    val scheme = remember(dark, context) {
        when {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && dark -> dynamicDarkColorScheme(context)
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> dynamicLightColorScheme(context)
            dark -> DarkScheme
            else -> LightScheme
        }
    }
    MaterialTheme(colorScheme = scheme, content = content)
}

private val LightScheme = lightColorScheme(
    primary = Color(0xFF4C5BD4),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFDFE0FF),
    onPrimaryContainer = Color(0xFF00105C),
    secondary = Color(0xFF5A5D72),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFDFE1F9),
    onSecondaryContainer = Color(0xFF171A2C),
    tertiary = Color(0xFF00696E),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFA9EEF3),
    onTertiaryContainer = Color(0xFF002022),
    background = Color(0xFFF7F8FF),
    onBackground = Color(0xFF1A1B21),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF1A1B21),
    surfaceVariant = Color(0xFFE2E1EC),
    onSurfaceVariant = Color(0xFF45464F),
    outline = Color(0xFF767680),
    outlineVariant = Color(0xFFC7C5D0),
)

private val DarkScheme = darkColorScheme(
    primary = Color(0xFFBBC3FF),
    onPrimary = Color(0xFF11227A),
    primaryContainer = Color(0xFF34429B),
    onPrimaryContainer = Color(0xFFDFE0FF),
    secondary = Color(0xFFC3C5DD),
    onSecondary = Color(0xFF2C2F42),
    secondaryContainer = Color(0xFF424659),
    onSecondaryContainer = Color(0xFFDFE1F9),
    tertiary = Color(0xFF8CD3D8),
    onTertiary = Color(0xFF00363A),
    tertiaryContainer = Color(0xFF004F53),
    onTertiaryContainer = Color(0xFFA9EEF3),
    background = Color(0xFF0F1117),
    onBackground = Color(0xFFE3E1E9),
    surface = Color(0xFF161923),
    onSurface = Color(0xFFE3E1E9),
    surfaceVariant = Color(0xFF2A2D3A),
    onSurfaceVariant = Color(0xFFC7C5D0),
    outline = Color(0xFF90909A),
    outlineVariant = Color(0xFF45464F),
)

private fun validate(draft: SettingsDraft): String? {
    return when {
        draft.embedded && draft.port.toIntOrNull()?.let { it in 1..65535 } != true ->
            "Порт: число от 1 до 65535"
        draft.embedded && !draft.dir.trim().startsWith("/") ->
            "Каталог — абсолютный путь, например $DEFAULT_DATA"
        !draft.embedded && draft.url.isBlank() ->
            "Укажите адрес панели"
        else -> null
    }
}

private fun targetUrl(embedded: Boolean, port: String, url: String): String {
    return when {
        embedded -> "http://127.0.0.1:${port.ifBlank { DEFAULT_PORT.toString() }}"
        url.isBlank() -> "адрес не задан"
        url.startsWith("http://") || url.startsWith("https://") -> url
        else -> "http://$url"
    }
}

@Composable
private fun SettingsScreen(
    initial: SettingsDraft,
    version: String,
    packageName: String,
    initialNotify: Boolean,
    initialLock: Boolean,
    onToggleNotify: (Boolean) -> Unit,
    onToggleLock: (Boolean) -> Unit,
    onSave: (SettingsDraft) -> Unit,
    onCreateDirs: (String) -> Unit,
    onOpenExports: (String) -> Unit,
    onReset: () -> Unit,
    onBack: () -> Unit,
) {
    val state = rememberSaveable(saver = SettingsState.Saver) {
        SettingsState(0, initial.embedded, initial.port, initial.url, initial.dir)
    }
    val snackbar = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()

    BackHandler { if (state.tab != 0) state.tab = 0 else onBack() }

    fun applyChanges() {
        val draft = SettingsDraft(state.embedded, state.port.trim(), state.url.trim(), state.dir.trim())
        val error = validate(draft)
        if (error != null) {
            scope.launch { snackbar.showSnackbar(error) }
        } else {
            onSave(draft)
        }
    }

    Scaffold(
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        containerColor = MaterialTheme.colorScheme.background,
        snackbarHost = { SnackbarHost(snackbar) },
        floatingActionButton = {
            ExtendedFloatingActionButton(
                onClick = { applyChanges() },
                icon = { Icon(Icons.Filled.Check, contentDescription = null) },
                text = { Text("Сохранить") },
                containerColor = MaterialTheme.colorScheme.primary,
                contentColor = MaterialTheme.colorScheme.onPrimary,
            )
        },
        bottomBar = {
            NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                NavigationBarItem(
                    selected = state.tab == 0,
                    onClick = { state.tab = 0 },
                    icon = { Icon(Icons.Filled.Settings, contentDescription = null) },
                    label = { Text("Подключение") },
                )
                NavigationBarItem(
                    selected = state.tab == 1,
                    onClick = { state.tab = 1 },
                    icon = { Icon(Icons.Filled.List, contentDescription = null) },
                    label = { Text("Хранилище") },
                )
                NavigationBarItem(
                    selected = state.tab == 2,
                    onClick = { state.tab = 2 },
                    icon = { Icon(Icons.Filled.Info, contentDescription = null) },
                    label = { Text("О приложении") },
                )
            }
        },
    ) { padding ->
        Column(
            Modifier
                .fillMaxSize()
                .padding(padding)
                .imePadding(),
        ) {
            HeroHeader("Настройки", "Holder Sfera", onBack)
            AnimatedContent(
                targetState = state.tab,
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
                transitionSpec = {
                    val forward = targetState > initialState
                    val enter = if (forward) {
                        slideInHorizontally(tween(220)) { it / 10 }
                    } else {
                        slideInHorizontally(tween(220)) { -it / 10 }
                    }
                    val exit = if (forward) {
                        slideOutHorizontally(tween(160)) { -it / 10 }
                    } else {
                        slideOutHorizontally(tween(160)) { it / 10 }
                    }
                    (enter + fadeIn(tween(200))) togetherWith (exit + fadeOut(tween(140)))
                },
                label = "settings-tab",
            ) { index ->
                when (index) {
                    0 -> ConnectionTab(state)
                    1 -> StorageTab(state, onCreateDirs, onOpenExports)
                    else -> AboutTab(
                        version = version,
                        packageName = packageName,
                        initialNotify = initialNotify,
                        initialLock = initialLock,
                        onToggleNotify = onToggleNotify,
                        onToggleLock = onToggleLock,
                        onReset = onReset,
                    )
                }
            }
        }
    }
}

@Composable
private fun HeroHeader(title: String, subtitle: String, onBack: () -> Unit) {
    val scheme = MaterialTheme.colorScheme
    val brush = remember(scheme.primaryContainer, scheme.tertiaryContainer) {
        Brush.linearGradient(listOf(scheme.primaryContainer, scheme.tertiaryContainer))
    }
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(bottomStart = 32.dp, bottomEnd = 32.dp))
            .background(brush)
            .statusBarsPadding()
            .padding(start = 8.dp, top = 6.dp, end = 8.dp, bottom = 24.dp),
    ) {
        IconButton(onClick = onBack) {
            Icon(
                Icons.AutoMirrored.Filled.ArrowBack,
                contentDescription = "Назад",
                tint = scheme.onPrimaryContainer,
            )
        }
        Column(Modifier.padding(horizontal = 16.dp)) {
            Text(
                title,
                style = MaterialTheme.typography.headlineMedium,
                fontWeight = FontWeight.Bold,
                color = scheme.onPrimaryContainer,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                subtitle,
                style = MaterialTheme.typography.bodyMedium,
                color = scheme.onPrimaryContainer.copy(alpha = 0.72f),
            )
        }
    }
}

@Composable
private fun ConnectionTab(state: SettingsState) {
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 18.dp)
            .padding(bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        ModeRow(state)
        AnimatedVisibility(
            visible = state.embedded,
            enter = fadeIn(tween(180)) + expandVertically(tween(200)),
            exit = fadeOut(tween(120)) + shrinkVertically(tween(160)),
        ) {
            PortField(state)
        }
        AnimatedVisibility(
            visible = !state.embedded,
            enter = fadeIn(tween(180)) + expandVertically(tween(200)),
            exit = fadeOut(tween(120)) + shrinkVertically(tween(160)),
        ) {
            UrlField(state)
        }
        TargetCard(state)
    }
}

@Composable
private fun ModeRow(state: SettingsState) {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        ModeCard(
            selected = state.embedded,
            title = "Встроенный",
            subtitle = "Бэкенд на телефоне",
            icon = Icons.Filled.Settings,
            onClick = { state.embedded = true },
            modifier = Modifier.weight(1f),
        )
        ModeCard(
            selected = !state.embedded,
            title = "Внешняя",
            subtitle = "Готовая панель",
            icon = Icons.Filled.Share,
            onClick = { state.embedded = false },
            modifier = Modifier.weight(1f),
        )
    }
}

@Composable
private fun PortField(state: SettingsState) {
    val invalid = state.port.isNotEmpty() &&
        state.port.toIntOrNull()?.let { it in 1..65535 } != true
    OutlinedTextField(
        value = state.port,
        onValueChange = { value ->
            if (value.length <= 5 && value.all { it.isDigit() }) {
                state.port = value
            }
        },
        label = { Text("Порт встроенного сервера") },
        leadingIcon = { Icon(Icons.Filled.Settings, contentDescription = null) },
        singleLine = true,
        isError = invalid,
        supportingText = {
            Text(if (invalid) "Число от 1 до 65535" else "Слушается на 127.0.0.1")
        },
        shape = RoundedCornerShape(16.dp),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun UrlField(state: SettingsState) {
    OutlinedTextField(
        value = state.url,
        onValueChange = { state.url = it },
        label = { Text("Адрес панели") },
        placeholder = { Text("http://192.168.1.10:4433") },
        leadingIcon = { Icon(Icons.Filled.Share, contentDescription = null) },
        singleLine = true,
        shape = RoundedCornerShape(16.dp),
        supportingText = { Text("Полный адрес работающей панели") },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun StorageTab(
    state: SettingsState,
    onCreateDirs: (String) -> Unit,
    onOpenExports: (String) -> Unit,
) {
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 18.dp)
            .padding(bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        SectionCard("Каталог проекта") {
            DirField(state)
            Spacer(Modifier.height(12.dp))
            ExportsRow(state)
            Spacer(Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedButton(onClick = { onCreateDirs(state.dir) }, modifier = Modifier.weight(1f)) {
                    Text("Создать каталоги")
                }
                OutlinedButton(onClick = { onOpenExports(state.dir) }, modifier = Modifier.weight(1f)) {
                    Text("Открыть экспорты")
                }
            }
        }

        SectionCard("Доступ к памяти") {
            Text(
                "Для путей на /sdcard приложению нужно разрешение «Доступ ко всем файлам». " +
                    "Каталог внутри памяти приложения работает без него.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun DirField(state: SettingsState) {
    val typography = MaterialTheme.typography
    val mono = remember(typography) {
        typography.bodyMedium.copy(fontFamily = FontFamily.Monospace)
    }
    val invalid = state.dir.trim().isNotEmpty() && !state.dir.trim().startsWith("/")
    OutlinedTextField(
        value = state.dir,
        onValueChange = { state.dir = it },
        label = { Text("Путь") },
        leadingIcon = { Icon(Icons.Filled.List, contentDescription = null) },
        singleLine = true,
        isError = invalid,
        supportingText = {
            Text(if (invalid) "Абсолютный путь, например $DEFAULT_DATA" else "База, сессии и экспорты")
        },
        shape = RoundedCornerShape(16.dp),
        textStyle = mono,
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun ExportsRow(state: SettingsState) {
    val scheme = MaterialTheme.colorScheme
    val typography = MaterialTheme.typography
    val mono = remember(typography) {
        typography.bodySmall.copy(fontFamily = FontFamily.Monospace)
    }
    Surface(
        shape = RoundedCornerShape(16.dp),
        color = scheme.surfaceVariant.copy(alpha = 0.6f),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            Modifier.padding(14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Filled.Share, contentDescription = null, tint = scheme.onSurfaceVariant)
            Spacer(Modifier.width(12.dp))
            Column {
                Text(
                    "Экспорты",
                    style = MaterialTheme.typography.labelMedium,
                    color = scheme.onSurfaceVariant,
                )
                Text(
                    state.dir.trim().trimEnd('/') + "/exports",
                    style = mono,
                    color = scheme.onSurface,
                )
            }
        }
    }
}

@Composable
private fun AboutTab(
    version: String,
    packageName: String,
    initialNotify: Boolean,
    initialLock: Boolean,
    onToggleNotify: (Boolean) -> Unit,
    onToggleLock: (Boolean) -> Unit,
    onReset: () -> Unit,
) {
    var confirmReset by remember { mutableStateOf(false) }
    var notify by remember { mutableStateOf(initialNotify) }
    var lock by remember { mutableStateOf(initialLock) }
    val context = LocalContext.current
    val canAuth = remember(context) {
        BiometricManager.from(context).canAuthenticate(
            BiometricManager.Authenticators.BIOMETRIC_WEAK or
                BiometricManager.Authenticators.DEVICE_CREDENTIAL,
        ) == BiometricManager.BIOMETRIC_SUCCESS
    }
    Column(
        Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 18.dp)
            .padding(bottom = 96.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        SectionCard("Сборка") {
            ListItem(
                headlineContent = { Text("Версия") },
                supportingContent = { Text(version) },
                leadingContent = { Icon(Icons.Filled.Info, contentDescription = null) },
                colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            )
            HorizontalDivider()
            ListItem(
                headlineContent = { Text("Пакет") },
                supportingContent = { Text(packageName) },
                leadingContent = { Icon(Icons.Filled.Settings, contentDescription = null) },
                colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            )
            HorizontalDivider()
            ListItem(
                headlineContent = { Text("Стек") },
                supportingContent = { Text("Jetpack Compose · Material 3") },
                leadingContent = { Icon(Icons.Filled.Check, contentDescription = null) },
                colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            )
        }

        SectionCard("Уведомления и защита") {
            ListItem(
                headlineContent = { Text("Уведомления о событиях") },
                supportingContent = {
                    Text("Бан, недействительная сессия, критические проблемы")
                },
                trailingContent = {
                    Switch(
                        checked = notify,
                        onCheckedChange = {
                            notify = it
                            onToggleNotify(it)
                        },
                    )
                },
                colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            )
            HorizontalDivider()
            ListItem(
                headlineContent = { Text("Блокировка входом") },
                supportingContent = {
                    Text(
                        if (canAuth) "Биометрия или PIN при запуске"
                        else "На устройстве не настроена биометрия или PIN",
                    )
                },
                trailingContent = {
                    Switch(
                        checked = lock,
                        enabled = canAuth,
                        onCheckedChange = {
                            lock = it
                            onToggleLock(it)
                        },
                    )
                },
                colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            )
        }

        SectionCard("Сброс") {
            Text(
                "Вернуть встроенный сервер на порту $DEFAULT_PORT и каталог по умолчанию.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(14.dp))
            OutlinedButton(
                onClick = { confirmReset = true },
                colors = ButtonDefaults.outlinedButtonColors(
                    contentColor = MaterialTheme.colorScheme.error,
                ),
            ) {
                Text("Сбросить настройки")
            }
        }
    }

    if (confirmReset) {
        AlertDialog(
            onDismissRequest = { confirmReset = false },
            title = { Text("Сбросить настройки?") },
            text = {
                Text("Вернутся встроенный сервер на порту $DEFAULT_PORT и каталог $DEFAULT_DATA.")
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmReset = false
                    onReset()
                }) {
                    Text("Сбросить")
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmReset = false }) {
                    Text("Отмена")
                }
            },
        )
    }
}

@Composable
private fun ModeCard(
    selected: Boolean,
    title: String,
    subtitle: String,
    icon: ImageVector,
    onClick: () -> Unit,
    modifier: Modifier,
) {
    val scheme = MaterialTheme.colorScheme
    val container by animateColorAsState(
        targetValue = if (selected) scheme.primaryContainer else scheme.surface,
        animationSpec = tween(220),
        label = "mode-container",
    )
    val borderColor by animateColorAsState(
        targetValue = if (selected) scheme.primary else scheme.outlineVariant,
        animationSpec = tween(220),
        label = "mode-border",
    )
    Card(
        modifier = modifier
            .height(156.dp)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onClick),
        shape = RoundedCornerShape(24.dp),
        colors = CardDefaults.cardColors(containerColor = container),
        border = BorderStroke(if (selected) 2.dp else 1.dp, borderColor),
    ) {
        Column(
            Modifier
                .fillMaxSize()
                .padding(18.dp),
            verticalArrangement = Arrangement.SpaceBetween,
        ) {
            Box(
                Modifier
                    .size(44.dp)
                    .clip(CircleShape)
                    .background(if (selected) scheme.primary.copy(alpha = 0.16f) else scheme.surfaceVariant),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    icon,
                    contentDescription = null,
                    tint = if (selected) scheme.primary else scheme.onSurfaceVariant,
                )
            }
            Column {
                Text(
                    title,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                    color = if (selected) scheme.onPrimaryContainer else scheme.onSurface,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = if (selected) scheme.onPrimaryContainer.copy(alpha = 0.75f)
                    else scheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun TargetCard(state: SettingsState) {
    val scheme = MaterialTheme.colorScheme
    val target = targetUrl(state.embedded, state.port, state.url)
    Surface(
        shape = RoundedCornerShape(20.dp),
        color = scheme.secondaryContainer,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            Modifier.padding(16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Filled.Settings, contentDescription = null, tint = scheme.onSecondaryContainer)
            Spacer(Modifier.width(14.dp))
            Column {
                Text(
                    "Сейчас",
                    style = MaterialTheme.typography.labelMedium,
                    color = scheme.onSecondaryContainer.copy(alpha = 0.7f),
                )
                Text(
                    target,
                    style = MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace),
                    color = scheme.onSecondaryContainer,
                )
            }
        }
    }
}

@Composable
private fun SectionCard(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(24.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(Modifier.padding(18.dp)) {
            Text(
                title,
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(12.dp))
            content()
        }
    }
}
