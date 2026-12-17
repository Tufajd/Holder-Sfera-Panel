package com.tufajd.holdersfera

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.height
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
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Group
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material.icons.filled.Settings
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
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.res.painterResource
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

/** true, пока окно приложения в фокусе. Вне фокуса анимации темы идут на 1 fps. */
@Composable
private fun rememberAppFocused(): Boolean {
    val info = LocalWindowInfo.current
    return info.isWindowFocused
}

/** Мостик к системному окну: Esc вызывает «назад» в навигации. */
object AppNavShortcuts {
    var back: (() -> Boolean)? = null
}

@Composable
fun HolderApp(ui: HolderUi) {
    val palette = ui.palette(systemIsDark())
    val focused = rememberAppFocused()
    val stack = remember { mutableStateListOf<Screen>(Screen.Board) }
    val nav = remember { Navigator(stack) }
    val current = stack.last()
    var drawer by remember { mutableStateOf(false) }

    DisposableEffect(nav) {
        AppNavShortcuts.back = {
            if (stack.size > 1) {
                nav.pop()
                true
            } else false
        }
        onDispose { AppNavShortcuts.back = null }
    }

    val baseDensity = LocalDensity.current
    val uiScale = ui.custom.scale / 100f
    val scaledDensity = remember(baseDensity, uiScale) {
        Density(baseDensity.density, baseDensity.fontScale * uiScale.coerceIn(0.85f, 1.2f))
    }

    CompositionLocalProvider(
        LocalPalette provides palette,
        LocalUi provides ui,
        LocalAppFocused provides focused,
    ) {
        MaterialTheme(colorScheme = holderScheme(palette), typography = Typography()) {
            CompositionLocalProvider(LocalDensity provides scaledDensity) {
                Box(Modifier.fillMaxSize().background(palette.bg)) {
                    BackgroundLayer(palette, ui, Modifier.fillMaxSize())
                    Column(Modifier.fillMaxSize()) {
                        TopBar(palette, current, onMenu = { drawer = true })
                        Box(Modifier.weight(1f).fillMaxWidth()) {
                            AnimatedContent(
                                targetState = current,
                                transitionSpec = {
                                    val dir = if (nav.forward) 1 else -1
                                    val enter = fadeIn(tween(200)) +
                                        slideInHorizontally(tween(260)) { full -> dir * full / 12 }
                                    val exit = fadeOut(tween(150)) +
                                        slideOutHorizontally(tween(220)) { full -> -dir * full / 16 }
                                    enter togetherWith exit
                                },
                                label = "screen",
                                modifier = Modifier.fillMaxSize(),
                            ) { screen ->
                                ScreenHost(screen, nav, ui)
                            }
                        }
                    }
                    ToastOverlay(Modifier.align(Alignment.BottomCenter).padding(bottom = 18.dp))
                    DrawerOverlay(
                        open = drawer,
                        palette = palette,
                        current = current,
                        onDismiss = { drawer = false },
                        onNavigate = { screen ->
                            drawer = false
                            nav.reset(screen)
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun DrawerOverlay(
    open: Boolean,
    palette: Palette,
    current: Screen,
    onDismiss: () -> Unit,
    onNavigate: (Screen) -> Unit,
) {
    val ui = LocalUi.current
    val scrim by animateFloatAsState(if (open) 1f else 0f, tween(if (open) 220 else 160), label = "scrim")
    if (scrim > 0.01f) {
        Box(
            Modifier.fillMaxSize()
                .background(palette.scrim.copy(alpha = palette.scrim.alpha * scrim * 0.85f))
                .clickable { onDismiss() },
        )
    }
    AnimatedVisibility(
        visible = open,
        enter = slideInHorizontally(tween(240)) { -it },
        exit = slideOutHorizontally(tween(200)) { -it },
    ) {
        Column(
            Modifier.fillMaxHeight().width(332.dp)
                .background(palette.panel.copy(alpha = ui.matte.panel / 100f))
                .border(1.dp, palette.line.copy(alpha = 0.5f))
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 14.dp, vertical = 18.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Image(
                    painter = brandLogo(), contentDescription = null,
                    modifier = Modifier.size(30.dp).clip(RoundedCornerShape(8.dp)),
                )
                Column(Modifier.weight(1f)) {
                    Text("Holder Sfera", style = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.Bold, color = palette.text))
                    Text("Сфера", style = TextStyle(fontSize = 11.5.sp, color = palette.muted))
                }
                Box(
                    Modifier.size(32.dp).clip(RoundedCornerShape(999.dp)).background(palette.raise.copy(alpha = 0.6f))
                        .clickable { onDismiss() },
                    contentAlignment = Alignment.Center,
                ) {
                    androidx.compose.material3.Icon(Icons.Default.Close, contentDescription = "Закрыть", tint = palette.muted, modifier = Modifier.size(17.dp))
                }
            }
            Spacer(Modifier.height(16.dp))
            DrawerItem(Icons.Default.Dashboard, "Обзор", "Сводка, синхронизация, события", current is Screen.Board) { onNavigate(Screen.Board) }
            DrawerItem(Icons.Default.Group, "Аккаунты", "Список, статусы, папки", current is Screen.Accounts || current is Screen.Account || current is Screen.AccountEdit || current is Screen.AccountData || current is Screen.AddAccount) { onNavigate(Screen.Accounts) }
            DrawerItem(Icons.Default.Folder, "Папки", "Группировка аккаунтов", current is Screen.Folders) { onNavigate(Screen.Folders) }
            DrawerItem(Icons.AutoMirrored.Filled.Send, "Отправка", "Сообщения по аккаунтам", current is Screen.Send) { onNavigate(Screen.Send()) }
            Spacer(Modifier.height(10.dp))
            DrawerDivider(palette)
            Spacer(Modifier.height(10.dp))
            DrawerItem(Icons.Default.Settings, "Настройки", "Оформление, сеть, данные", current is Screen.Settings) { onNavigate(Screen.Settings()) }
            DrawerItem(Icons.Default.List, "Журнал", "События и фильтры", current is Screen.Logs) { onNavigate(Screen.Logs) }
            DrawerItem(Icons.Default.Build, "Диагностика", "Проблемы, импорты, метрики", current is Screen.Diagnostics) { onNavigate(Screen.Diagnostics()) }
            DrawerItem(Icons.Default.Devices, "Профили устройств", "Импорт списка, резерв, чекер", current is Screen.DeviceProfiles) { onNavigate(Screen.DeviceProfiles) }
            Spacer(Modifier.height(16.dp))
            DrawerDivider(palette)
            Spacer(Modifier.height(12.dp))
            Text("Хранилище", style = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = palette.muted))
            Text(
                Storage.root().absolutePath,
                style = TextStyle(fontSize = 11.sp, lineHeight = 15.sp, color = palette.muted.copy(alpha = 0.85f)),
            )
            val usage by produceState<StorageUsage?>(null, open) {
                if (open) value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                    NativeHelper.usage(Storage.root())
                }
            }
            val u = usage
            if (u != null) {
                Spacer(Modifier.height(3.dp))
                Text(u.line(), style = TextStyle(fontSize = 11.sp, color = palette.muted.copy(alpha = 0.7f)))
            }
        }
    }
}

@Composable
private fun DrawerDivider(palette: Palette) {
    Box(Modifier.fillMaxWidth().height(1.dp).background(palette.line.copy(alpha = 0.45f)))
}

@Composable
private fun DrawerItem(icon: ImageVector, title: String, subtitle: String, on: Boolean, onClick: () -> Unit) {
    val p = Pal()
    val bg by animateColorAsState(if (on) p.accent.copy(alpha = 0.14f) else Color.Transparent, tween(180), label = "drawer")
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(14.dp))
            .background(bg).clickable { onClick() }.padding(horizontal = 10.dp, vertical = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        androidx.compose.material3.Icon(icon, contentDescription = null, tint = if (on) p.accent else p.muted, modifier = Modifier.size(21.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, color = if (on) p.accent else p.text))
            Text(subtitle, style = TextStyle(fontSize = 11.5.sp, color = p.muted))
        }
    }
}

@Composable
private fun brandLogo(): androidx.compose.ui.graphics.painter.Painter {
    val bitmap = remember { logoBitmap() }
    return remember(bitmap) {
        if (bitmap != null) androidx.compose.ui.graphics.painter.BitmapPainter(bitmap)
        else androidx.compose.ui.graphics.painter.ColorPainter(Color(0xFF2A2F3A))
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
private fun TopBar(palette: Palette, current: Screen, onMenu: () -> Unit) {
    val ui = LocalUi.current
    val shape = RoundedCornerShape(18.dp)
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 8.dp).clip(shape)
            .background(palette.panel.copy(alpha = ui.matte.panel / 100f))
            .border(1.dp, palette.line.copy(alpha = 0.55f), shape)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Image(
            painter = brandLogo(), contentDescription = null,
            modifier = Modifier.size(26.dp).clip(RoundedCornerShape(7.dp)),
        )
        Text(
            "Holder Sfera",
            style = TextStyle(fontSize = 16.5.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.4).sp, color = palette.text),
        )
        RoleChip(palette)
        Spacer(Modifier.weight(1f))
        val section = sectionTitle(current)
        Text(section, style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = palette.muted))
        Spacer(Modifier.width(4.dp))
        Box(
            modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(palette.raise.copy(alpha = 0.5f))
                .border(1.dp, palette.line.copy(alpha = 0.7f), RoundedCornerShape(999.dp))
                .clickable { onMenu() }.padding(horizontal = 10.dp, vertical = 7.dp),
        ) {
            androidx.compose.material3.Icon(
                Icons.Default.MoreHoriz, contentDescription = "Меню",
                tint = palette.text, modifier = Modifier.size(20.dp),
            )
        }
    }
}

private fun sectionTitle(screen: Screen): String = when (screen) {
    is Screen.Board -> "Обзор"
    is Screen.Accounts -> "Аккаунты"
    is Screen.Account -> "Аккаунт"
    is Screen.AccountEdit -> "Настройка аккаунта"
    is Screen.AccountData -> "Данные аккаунта"
    is Screen.AddAccount -> "Новый аккаунт"
    is Screen.Folders -> "Папки"
    is Screen.Send -> "Отправка"
    is Screen.Logs -> "Журнал"
    is Screen.Settings -> "Настройки"
    is Screen.DeviceProfiles -> "Профили устройств"
    is Screen.Diagnostics -> "Диагностика"
}
