package com.tufajd.holdersfera

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Group
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.outlined.Dashboard
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Group
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import android.view.ViewTreeObserver
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

fun holderScheme(p: Palette): ColorScheme {
    val base = if (p.dark) darkColorScheme() else lightColorScheme()
    return base.copy(
        primary = p.accent, onPrimary = p.onAccent,
        secondary = p.accent, onSecondary = p.onAccent,
        tertiary = p.accent, onTertiary = p.onAccent,
        background = p.bg, onBackground = p.text,
        surface = p.panel, onSurface = p.text,
        surfaceVariant = p.raise, onSurfaceVariant = p.text,
        surfaceContainerLowest = p.bg, surfaceContainerLow = p.panel,
        surfaceContainer = p.panel, surfaceContainerHigh = p.panel, surfaceContainerHighest = p.raise,
        outline = p.line, outlineVariant = p.line,
        error = p.err, onError = Color.White,
    )
}

/** true, пока приложение на переднем плане (RESUMED) и окно держит фокус. */
@Composable
private fun rememberAppFocused(): Boolean {
    val lifecycleOwner = LocalLifecycleOwner.current
    val view = LocalView.current
    var resumed by remember {
        mutableStateOf(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED))
    }
    var windowFocused by remember { mutableStateOf(view.hasWindowFocus()) }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> resumed = true
                Lifecycle.Event.ON_PAUSE -> resumed = false
                else -> {}
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    DisposableEffect(view) {
        val listener = ViewTreeObserver.OnWindowFocusChangeListener { hasFocus -> windowFocused = hasFocus }
        view.viewTreeObserver.addOnWindowFocusChangeListener(listener)
        windowFocused = view.hasWindowFocus()
        onDispose { view.viewTreeObserver.removeOnWindowFocusChangeListener(listener) }
    }
    return resumed && windowFocused
}

@Composable
fun HolderApp(ui: HolderUi) {
    val systemDark = androidx.compose.foundation.isSystemInDarkTheme()
    val palette = ui.palette(systemDark)
    val focused = rememberAppFocused()
    val stack = remember { mutableStateListOf<Screen>(Screen.Board) }
    val nav = remember { Navigator(stack) }
    val current = stack.last()
    var showMore by remember { mutableStateOf(false) }

    BackHandler(enabled = stack.size > 1) { nav.pop() }

    val baseDensity = LocalDensity.current
    val uiScale = ui.custom.scale / 100f
    val scaledDensity = remember(baseDensity, uiScale) {
        Density(baseDensity.density, baseDensity.fontScale * uiScale.coerceIn(0.85f, 1.2f))
    }

    CompositionLocalProvider(LocalPalette provides palette, LocalUi provides ui, LocalAppFocused provides focused) {
        MaterialTheme(colorScheme = holderScheme(palette), typography = Typography()) {
            CompositionLocalProvider(LocalDensity provides scaledDensity) {
                Box(Modifier.fillMaxSize().background(palette.bg)) {
                    BackgroundLayer(palette, ui, Modifier.fillMaxSize())
                    BoxWithConstraints(Modifier.fillMaxSize().statusBarsPadding()) {
                        val wide = maxWidth >= 720.dp
                        Column(Modifier.fillMaxSize()) {
                            TopBar(palette, ui, wide, current, nav, onMore = { showMore = true })
                            Box(
                                Modifier.weight(1f).fillMaxWidth().then(
                                    if (wide) Modifier.navigationBarsPadding() else Modifier,
                                ),
                            ) {
                                AnimatedContent(
                                    targetState = current,
                                    transitionSpec = {
                                        val dir = if (nav.forward) 1 else -1
                                        val enter = fadeIn(tween(200)) +
                                            slideInHorizontally(tween(260)) { full -> dir * full / 10 }
                                        val exit = fadeOut(tween(150)) +
                                            slideOutHorizontally(tween(220)) { full -> -dir * full / 14 }
                                        enter togetherWith exit
                                    },
                                    label = "screen",
                                    modifier = Modifier.fillMaxSize(),
                                ) { screen ->
                                    ScreenHost(screen, nav, ui)
                                }
                            }
                            if (!wide) BottomTabBar(palette, ui, current, nav, onMore = { showMore = true })
                        }
                        ToastOverlay(
                            Modifier.align(Alignment.BottomCenter)
                                .padding(bottom = if (wide) 18.dp else 86.dp)
                                .navigationBarsPadding(),
                        )
                    }
                    if (showMore) {
                        MoreSheet(
                            current = current,
                            onDismiss = { showMore = false },
                            onNavigate = { screen ->
                                showMore = false
                                nav.reset(screen)
                            },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ScreenHost(current: Screen, nav: Navigator, ui: HolderUi) {
    when (current) {
        is Screen.Board -> DashboardScreen(nav)
        is Screen.Accounts -> AccountsScreen(nav)
        is Screen.Account -> AccountDetailScreen(nav, current.id)
        is Screen.AccountEdit -> AccountEditScreen(nav, current.id, current.section)
        is Screen.AccountData -> AccountDataScreen(nav, current.id)
        is Screen.AddAccount -> AddAccountScreen(nav)
        is Screen.Folders -> FoldersScreen(nav)
        is Screen.Send -> SendScreen(nav, current.accountId)
        is Screen.Logs -> LogsScreen(nav)
        is Screen.Settings -> SettingsScreen(nav, ui, current.tab)
        is Screen.DeviceProfiles -> DeviceProfilesScreen(nav)
        is Screen.Diagnostics -> DiagnosticsScreen(nav, current.tab)
    }
}

private fun sectionOf(screen: Screen): String = when (screen) {
    is Screen.Board -> "board"
    is Screen.Accounts, is Screen.Account, is Screen.AccountEdit, is Screen.AccountData, is Screen.AddAccount -> "accounts"
    is Screen.Folders -> "folders"
    is Screen.Send -> "send"
    is Screen.Settings -> "settings"
    is Screen.Logs -> "logs"
    is Screen.Diagnostics -> "diagnostics"
    is Screen.DeviceProfiles -> "devices"
}

@Composable
private fun RoleChip(palette: Palette) {
    val shape = RoundedCornerShape(999.dp)
    Box(
        modifier = Modifier.clip(shape).background(palette.accent.copy(alpha = 0.14f))
            .border(1.dp, palette.accent.copy(alpha = 0.4f), shape).padding(horizontal = 8.dp, vertical = 2.dp),
    ) {
        Text("Владелец", style = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = palette.accent))
    }
}

@Composable
private fun TopBar(palette: Palette, ui: HolderUi, wide: Boolean, current: Screen, nav: Navigator, onMore: () -> Unit) {
    val shape = RoundedCornerShape(30.dp)
    val active = sectionOf(current)
    Column(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp).clip(shape)
            .background(palette.panel.copy(alpha = ui.matte.glass / 100f))
            .border(1.dp, palette.line.copy(alpha = 0.55f), shape)
            .padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Image(
                painter = painterResource(R.drawable.logo), contentDescription = null,
                modifier = Modifier.size(26.dp).clip(RoundedCornerShape(7.dp)),
            )
            Text(
                "Holder Sfera",
                style = TextStyle(fontSize = 16.5.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.4).sp, color = palette.text),
            )
            RoleChip(palette)
            Spacer(Modifier.weight(1f))
            if (!wide) {
                Box(
                    modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(palette.raise.copy(alpha = 0.5f))
                        .border(1.dp, palette.line.copy(alpha = 0.7f), RoundedCornerShape(999.dp))
                        .clickable { onMore() }.padding(horizontal = 10.dp, vertical = 6.dp),
                ) {
                    androidx.compose.material3.Icon(
                        Icons.Default.MoreHoriz, contentDescription = "Ещё меню",
                        tint = palette.muted, modifier = Modifier.size(20.dp),
                    )
                }
            }
        }
        if (wide) {
            Row(
                modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(top = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                NavPill("Обзор", active == "board") { nav.reset(Screen.Board) }
                NavPill("Аккаунты", active == "accounts") { nav.reset(Screen.Accounts) }
                NavPill("Папки", active == "folders") { nav.reset(Screen.Folders) }
                NavPill("Отправка", active == "send") { nav.reset(Screen.Send()) }
                NavPill("Настройки", active == "settings") { nav.reset(Screen.Settings()) }
                NavPill("Журнал", active == "logs") { nav.reset(Screen.Logs) }
                NavPill("Диагностика", active == "diagnostics") { nav.reset(Screen.Diagnostics()) }
                NavPill("Ещё", false) { onMore() }
            }
        }
    }
}

@Composable
private fun NavPill(text: String, on: Boolean, onClick: () -> Unit) {
    val p = Pal()
    val shape = RoundedCornerShape(999.dp)
    val bg by animateColorAsState(if (on) p.accent else Color.Transparent, tween(220), label = "pill")
    Box(
        modifier = Modifier.clip(shape)
            .background(bg)
            .clickable { onClick() }.padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Text(
            text,
            style = TextStyle(fontSize = 13.5.sp, fontWeight = if (on) FontWeight.SemiBold else FontWeight.Medium, color = if (on) p.onAccent else p.muted),
            maxLines = 1,
        )
    }
}

@Composable
private fun BottomTabBar(palette: Palette, ui: HolderUi, current: Screen, nav: Navigator, onMore: () -> Unit) {
    val active = sectionOf(current)
    val shape = RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp)
    Row(
        modifier = Modifier.fillMaxWidth().clip(shape)
            .background(palette.panel.copy(alpha = ui.matte.glass / 100f))
            .border(1.dp, palette.line.copy(alpha = 0.45f), shape)
            .navigationBarsPadding().padding(horizontal = 8.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        TabItem(Icons.Outlined.Dashboard, "Обзор", active == "board") { nav.reset(Screen.Board) }
        TabItem(Icons.Outlined.Group, "Аккаунты", active == "accounts") { nav.reset(Screen.Accounts) }
        TabItem(Icons.Outlined.Folder, "Папки", active == "folders") { nav.reset(Screen.Folders) }
        TabItem(Icons.AutoMirrored.Filled.Send, "Отправка", active == "send") { nav.reset(Screen.Send()) }
        TabItem(Icons.Outlined.MoreHoriz, "Ещё", active in setOf("settings", "logs", "diagnostics", "devices")) { onMore() }
    }
}

@Composable
private fun RowScope.TabItem(icon: ImageVector, label: String, on: Boolean, onClick: () -> Unit) {
    val p = Pal()
    val shape = RoundedCornerShape(14.dp)
    val bg by animateColorAsState(if (on) p.accent.copy(alpha = 0.14f) else Color.Transparent, tween(220), label = "tab")
    Column(
        modifier = Modifier.weight(1f).clip(shape)
            .background(bg)
            .clickable { onClick() }.padding(vertical = 7.dp, horizontal = 2.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        androidx.compose.material3.Icon(icon, contentDescription = label, tint = if (on) p.accent else p.muted, modifier = Modifier.size(23.dp))
        Text(
            label, style = TextStyle(fontSize = 10.5.sp, fontWeight = FontWeight.SemiBold, color = if (on) p.accent else p.muted),
            maxLines = 1,
        )
    }
}

@Composable
private fun MoreSheet(current: Screen, onDismiss: () -> Unit, onNavigate: (Screen) -> Unit) {
    val p = Pal()
    BottomSheet("Ещё", onDismiss) {
        MoreRow(Icons.Default.Settings, "Настройки", "Оформление, сеть, синхронизация, данные", current is Screen.Settings) { onNavigate(Screen.Settings()) }
        MoreRow(Icons.Default.List, "Журнал", "События, фильтры и экспорт", current is Screen.Logs) { onNavigate(Screen.Logs) }
        MoreRow(Icons.Default.Build, "Диагностика", "Проблемы, импорты, метрики", current is Screen.Diagnostics) { onNavigate(Screen.Diagnostics()) }
        MoreRow(Icons.Default.Devices, "Профили устройств", "Импорт списка, резерв, чекер", current is Screen.DeviceProfiles) { onNavigate(Screen.DeviceProfiles) }
    }
}

@Composable
private fun MoreRow(icon: ImageVector, title: String, subtitle: String, on: Boolean, onClick: () -> Unit) {
    val p = Pal()
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(14.dp))
            .background(if (on) p.accent.copy(alpha = 0.12f) else Color.Transparent)
            .clickable { onClick() }.padding(horizontal = 10.dp, vertical = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        androidx.compose.material3.Icon(icon, contentDescription = null, tint = if (on) p.accent else p.muted, modifier = Modifier.size(22.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = if (on) p.accent else p.text))
            Text(subtitle, style = TextStyle(fontSize = 12.sp, color = p.muted))
        }
    }
}
