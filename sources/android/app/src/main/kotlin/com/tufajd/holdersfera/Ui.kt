package com.tufajd.holdersfera

import android.graphics.Bitmap
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateList
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.math.sin

data class Option(val value: String, val label: String)

sealed class Screen {
    object Board : Screen()
    object Accounts : Screen()
    data class Account(val id: Int) : Screen()
    data class AccountEdit(val id: Int, val section: Int = 0) : Screen()
    data class AccountData(val id: Int) : Screen()
    object AddAccount : Screen()
    object Folders : Screen()
    data class Send(val accountId: Int? = null) : Screen()
    object Logs : Screen()
    data class Settings(val tab: Int = 0) : Screen()
    object DeviceProfiles : Screen()
    data class Diagnostics(val tab: Int = 0) : Screen()
}

class Navigator(val stack: SnapshotStateList<Screen>) {
    var forward by mutableStateOf(true)

    fun push(screen: Screen) {
        forward = true
        stack.add(screen)
    }

    fun pop() {
        if (stack.size > 1) {
            forward = false
            stack.removeAt(stack.lastIndex)
        }
    }

    fun reset(screen: Screen) {
        forward = true
        stack.clear()
        stack.add(screen)
    }

    fun replace(screen: Screen) {
        forward = true
        if (stack.isNotEmpty()) stack.removeAt(stack.lastIndex)
        stack.add(screen)
    }
}

data class ToastMsg(val text: String, val error: Boolean, val id: Long)

object Messenger {
    val state = mutableStateOf<ToastMsg?>(null)
    fun show(text: String, error: Boolean = false) {
        if (text.isBlank()) return
        state.value = ToastMsg(text, error, System.nanoTime())
    }
}

@Composable
fun Pal(): Palette = LocalPalette.current

/** Радиус карточек следует за «углами» своей темы. */
@Composable
fun cardRadius(p: Palette = Pal(), base: Float = 18f): Dp = (base * p.radius.coerceIn(0.2f, 2.2f)).dp

/** Появление карточки: мягкий подъём и проявление при первом показе. */
@Composable
fun Modifier.cardEnter(): Modifier {
    val lite = LocalUi.current.lite
    if (lite) return this
    val focused = LocalAppFocused.current
    var shown by remember { mutableStateOf(!focused) }
    LaunchedEffect(Unit) { shown = true }
    val alpha by animateFloatAsState(if (shown) 1f else 0f, tween(230), label = "cardAlpha")
    val rise by animateFloatAsState(if (shown) 0f else 16f, tween(300, easing = FastOutSlowInEasing), label = "cardRise")
    return graphicsLayer {
        this.alpha = alpha
        translationY = rise.dp.toPx()
    }
}

@Composable
fun GlassCard(
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
    padding: Dp = 14.dp,
    borderColor: Color? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = Pal()
    val ui = LocalUi.current
    val shape = RoundedCornerShape(cardRadius(p))
    val enter = Modifier.cardEnter()
    val base = modifier.fillMaxWidth().then(enter).clip(shape)
        .background(p.panel.copy(alpha = ui.matte.glass / 100f))
        .border(1.dp, borderColor ?: p.line.copy(alpha = 0.55f), shape)
    val clickableMod = if (onClick != null) base.clickable { onClick() } else base
    Column(modifier = clickableMod.padding(padding), content = content)
}

@Composable
fun PanelCard(
    modifier: Modifier = Modifier,
    padding: Dp = 16.dp,
    borderColor: Color? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = Pal()
    val ui = LocalUi.current
    val shape = RoundedCornerShape(cardRadius(p))
    val enter = Modifier.cardEnter()
    Column(
        modifier = modifier.fillMaxWidth().then(enter).clip(shape)
            .background(p.panel.copy(alpha = ui.matte.panel / 100f))
            .border(1.dp, borderColor ?: p.line.copy(alpha = 0.75f), shape)
            .padding(padding),
        content = content,
    )
}

@Composable
fun H1(text: String, modifier: Modifier = Modifier) {
    val p = Pal()
    Text(
        text, modifier = modifier.padding(top = 8.dp, bottom = 10.dp),
        style = TextStyle(fontSize = 30.sp, lineHeight = 33.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-1.2).sp, color = p.text),
    )
}

@Composable
fun H2(text: String, modifier: Modifier = Modifier) {
    val p = Pal()
    Text(
        text.uppercase(), modifier = modifier.padding(top = 24.dp, bottom = 8.dp, start = 2.dp),
        style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 1.1.sp, color = p.muted),
    )
}

@Composable
fun H3(text: String, modifier: Modifier = Modifier) {
    val p = Pal()
    Text(text, modifier = modifier.padding(top = 6.dp, bottom = 4.dp), style = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = p.text))
}

@Composable
fun Muted(text: String, modifier: Modifier = Modifier, fontSize: Int = 13) {
    Text(text, modifier = modifier, style = TextStyle(fontSize = fontSize.sp, lineHeight = (fontSize + 4).sp, color = Pal().muted))
}

@Composable
fun SmallText(text: String, modifier: Modifier = Modifier, color: Color? = null) {
    val p = Pal()
    Text(text, modifier = modifier, style = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, color = color ?: p.muted))
}

enum class ButtonKind { Primary, Secondary, Danger, Link }

@Composable
fun AppButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    kind: ButtonKind = ButtonKind.Primary,
    enabled: Boolean = true,
    mini: Boolean = false,
) {
    val p = Pal()
    val shape = RoundedCornerShape(14.dp)
    val (bg, fg, border) = when (kind) {
        ButtonKind.Primary -> Triple(p.accent, p.onAccent, p.accent)
        ButtonKind.Secondary -> Triple(p.raise, p.text, p.line)
        ButtonKind.Danger -> Triple(p.err.copy(alpha = 0.14f), p.err, p.err.copy(alpha = 0.45f))
        ButtonKind.Link -> Triple(Color.Transparent, p.muted, Color.Transparent)
    }
    val alpha = if (enabled) 1f else 0.45f
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val pressScale by animateFloatAsState(if (pressed && enabled) 0.96f else 1f, spring(stiffness = 900f), label = "btn")
    val bgAnim by animateColorAsState(bg.copy(alpha = bg.alpha * alpha), tween(160), label = "btnbg")
    Box(
        modifier = modifier
            .scale(pressScale)
            .defaultMinSize(minHeight = if (mini) 36.dp else 48.dp)
            .clip(shape)
            .background(bgAnim)
            .border(1.dp, border.copy(alpha = border.alpha * alpha), shape)
            .clickable(enabled = enabled, interactionSource = interaction, indication = null) { onClick() }
            .padding(horizontal = if (mini) 12.dp else 16.dp, vertical = if (mini) 7.dp else 11.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text,
            style = TextStyle(
                fontSize = if (mini) 13.sp else 15.sp, fontWeight = FontWeight.SemiBold,
                color = fg.copy(alpha = alpha), textAlign = TextAlign.Center,
            ),
            maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun AppField(
    value: String,
    onChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    label: String? = null,
    placeholder: String = "",
    password: Boolean = false,
    singleLine: Boolean = true,
    enabled: Boolean = true,
    mono: Boolean = false,
    isError: Boolean = false,
    keyboardType: KeyboardType = KeyboardType.Text,
    minHeight: Dp = 48.dp,
) {
    val p = Pal()
    Column(modifier = modifier) {
        if (label != null) {
            Text(
                label, modifier = Modifier.padding(bottom = 6.dp),
                style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = if (isError) p.err else p.muted),
            )
        }
        val shape = RoundedCornerShape(14.dp)
        val fieldColor = androidx.compose.ui.graphics.lerp(p.raise, p.panel, 0.4f)
        BasicTextField(
            value = value,
            onValueChange = onChange,
            enabled = enabled,
            singleLine = singleLine,
            textStyle = TextStyle(
                color = if (enabled) p.text else p.muted, fontSize = 15.sp, lineHeight = 21.sp,
                fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default,
            ),
            cursorBrush = SolidColor(p.accent),
            visualTransformation = if (password) PasswordVisualTransformation() else VisualTransformation.None,
            keyboardOptions = KeyboardOptions(
                keyboardType = keyboardType,
                imeAction = if (singleLine) ImeAction.Done else ImeAction.Default,
            ),
            modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = minHeight)
                .clip(shape).background(fieldColor)
                .border(if (isError) 1.5.dp else 1.dp, if (isError) p.err else p.line.copy(alpha = 0.85f), shape),
            decorationBox = { inner ->
                Box(
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = if (singleLine) 13.dp else 12.dp),
                    contentAlignment = if (singleLine) Alignment.CenterStart else Alignment.TopStart,
                ) {
                    if (value.isEmpty() && placeholder.isNotEmpty()) {
                        Text(
                            placeholder, color = p.muted.copy(alpha = 0.8f), fontSize = 14.5.sp,
                            maxLines = if (singleLine) 1 else 4, overflow = TextOverflow.Ellipsis,
                        )
                    }
                    inner()
                }
            },
        )
    }
}

@Composable
fun AppSelect(
    value: String,
    options: List<Option>,
    onChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    label: String? = null,
    placeholder: String = "Выберите…",
    enabled: Boolean = true,
) {
    val p = Pal()
    var open by remember { mutableStateOf(false) }
    val selected = options.firstOrNull { it.value == value }
    Column(modifier = modifier) {
        if (label != null) {
            Text(label, modifier = Modifier.padding(bottom = 6.dp), style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = p.muted))
        }
        val shape = RoundedCornerShape(14.dp)
        val fieldColor = androidx.compose.ui.graphics.lerp(p.raise, p.panel, 0.4f)
        Box {
            Row(
                modifier = Modifier.fillMaxWidth().defaultMinSize(minHeight = 48.dp).clip(shape)
                    .background(fieldColor).border(1.dp, p.line.copy(alpha = 0.85f), shape)
                    .clickable(enabled = enabled) { open = true }.padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    selected?.label ?: placeholder,
                    modifier = Modifier.weight(1f),
                    style = TextStyle(fontSize = 14.5.sp, color = if (selected != null) p.text else p.muted),
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
                Icon(Icons.Default.ExpandMore, contentDescription = null, tint = p.muted, modifier = Modifier.size(20.dp))
            }
            DropdownMenu(
                expanded = open, onDismissRequest = { open = false },
                modifier = Modifier.background(p.panel).widthIn(min = 200.dp),
            ) {
                options.forEach { opt ->
                    DropdownMenuItem(
                        text = {
                            Text(
                                opt.label,
                                style = TextStyle(
                                    fontSize = 14.5.sp,
                                    color = if (opt.value == value) p.accent else p.text,
                                    fontWeight = if (opt.value == value) FontWeight.SemiBold else FontWeight.Normal,
                                ),
                            )
                        },
                        trailingIcon = if (opt.value == value) {
                            { Icon(Icons.Default.Check, contentDescription = null, tint = p.accent, modifier = Modifier.size(18.dp)) }
                        } else null,
                        onClick = { open = false; onChange(opt.value) },
                    )
                }
            }
        }
    }
}

@Composable
fun AppSwitch(checked: Boolean, onChange: (Boolean) -> Unit, enabled: Boolean = true) {
    val p = Pal()
    val x by animateDpAsState(if (checked) 18.dp else 0.dp, animationSpec = tween(180), label = "sw")
    val track by animateColorAsState(if (checked) p.accent else p.line.copy(alpha = 0.9f), animationSpec = tween(180), label = "swc")
    Box(
        modifier = Modifier.size(44.dp, 26.dp).clip(RoundedCornerShape(999.dp)).background(track)
            .clickable(enabled = enabled) { onChange(!checked) }.padding(2.dp),
    ) {
        Box(
            modifier = Modifier.offset(x = x).size(22.dp).clip(CircleShape)
                .background(if (checked) p.onAccent else Color.White),
        )
    }
}

@Composable
fun SwitchLine(
    title: String,
    checked: Boolean,
    onChange: (Boolean) -> Unit,
    subtitle: String? = null,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    val p = Pal()
    Row(
        modifier = modifier.fillMaxWidth().clickable(enabled = enabled) { onChange(!checked) }.padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title, style = TextStyle(fontSize = 14.5.sp, fontWeight = FontWeight.Medium, color = p.text))
            if (!subtitle.isNullOrBlank()) {
                Text(subtitle, modifier = Modifier.padding(top = 2.dp), style = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, color = p.muted))
            }
        }
        AppSwitch(checked, onChange, enabled)
    }
}

@Composable
fun AppSlider(value: Float, range: ClosedFloatingPointRange<Float>, onChange: (Float) -> Unit, modifier: Modifier = Modifier, steps: Int = 0) {
    val p = Pal()
    Slider(
        value = value, onValueChange = onChange, valueRange = range, steps = steps, modifier = modifier,
        colors = SliderDefaults.colors(
            thumbColor = p.accent, activeTrackColor = p.accent,
            inactiveTrackColor = p.line, activeTickColor = p.accent, inactiveTickColor = p.line,
        ),
    )
}

@Composable
fun SliderRow(label: String, valueText: String, value: Float, range: ClosedFloatingPointRange<Float>, steps: Int = 0, onChange: (Float) -> Unit) {
    Column(Modifier.padding(vertical = 4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(label, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 12.5.sp, fontWeight = FontWeight.Medium, color = Pal().muted))
            SmallText(valueText)
        }
        AppSlider(value, range, onChange, Modifier.fillMaxWidth(), steps)
    }
}

@Composable
fun Badge(text: String, kind: String = "muted", modifier: Modifier = Modifier) {
    val p = Pal()
    val color = when (kind) {
        "ok", "ready", "succeeded", "completed" -> p.ok
        "risk", "warn", "warning", "await_code", "await_password", "partial", "unknown", "reserved" -> p.warn
        "err", "error", "banned", "failed", "critical", "limited" -> p.err
        "accent", "info", "running" -> p.accent
        "idle", "muted", "cancelled", "disabled" -> p.muted
        else -> p.muted
    }
    val shape = RoundedCornerShape(999.dp)
    val animated by animateColorAsState(color, tween(240), label = "badge")
    Box(
        modifier = modifier.clip(shape).background(animated.copy(alpha = 0.13f))
            .border(1.dp, animated.copy(alpha = 0.45f), shape).padding(horizontal = 8.dp, vertical = 3.dp),
    ) {
        Text(
            text, style = TextStyle(fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold, color = animated, lineHeight = 14.sp),
            maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun StateBadge(status: String, label: String, modifier: Modifier = Modifier) {
    Badge(label, status, modifier)
}

@Composable
fun Dot(color: Color, size: Dp = 8.dp, modifier: Modifier = Modifier) {
    Box(modifier.size(size).clip(CircleShape).background(color))
}

@Composable
fun NoticeBox(text: String, kind: String = "notice", modifier: Modifier = Modifier) {
    val p = Pal()
    val color = when (kind) {
        "error" -> p.err
        "ok", "notice" -> p.ok
        else -> p.warn
    }
    val shape = RoundedCornerShape(14.dp)
    Box(
        modifier = modifier.fillMaxWidth().padding(vertical = 6.dp).clip(shape)
            .background(color.copy(alpha = 0.10f)).border(1.dp, color.copy(alpha = 0.4f), shape)
            .padding(horizontal = 14.dp, vertical = 11.dp),
    ) {
        Text(text, style = TextStyle(fontSize = 13.5.sp, lineHeight = 19.sp, color = color))
    }
}

@Composable
fun ChipButton(text: String, selected: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val p = Pal()
    val shape = RoundedCornerShape(999.dp)
    Box(
        modifier = modifier.clip(shape)
            .background(if (selected) p.accent else p.raise.copy(alpha = 0.6f))
            .border(1.dp, if (selected) p.accent else p.line, shape)
            .clickable { onClick() }.padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Text(
            text, style = TextStyle(fontSize = 13.sp, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium, color = if (selected) p.onAccent else p.muted),
            maxLines = 1,
        )
    }
}

@Composable
fun Segmented(options: List<Option>, value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier) {
    val p = Pal()
    val shape = RoundedCornerShape(14.dp)
    Row(
        modifier = modifier.clip(shape).background(p.raise.copy(alpha = 0.5f)).border(1.dp, p.line.copy(alpha = 0.7f), shape).padding(3.dp),
        horizontalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        options.forEach { opt ->
            val on = opt.value == value
            Box(
                modifier = Modifier.weight(1f).clip(RoundedCornerShape(11.dp))
                    .background(if (on) p.accent else Color.Transparent)
                    .clickable { onChange(opt.value) }.padding(vertical = 9.dp, horizontal = 8.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    opt.label, style = TextStyle(fontSize = 13.sp, fontWeight = if (on) FontWeight.SemiBold else FontWeight.Medium, color = if (on) p.onAccent else p.muted),
                    maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center,
                )
            }
        }
    }
}

@Composable
fun KeyValue(key: String, value: @Composable () -> Unit) {
    val p = Pal()
    Row(Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.Top) {
        Text(key, modifier = Modifier.width(108.dp).padding(end = 8.dp), style = TextStyle(fontSize = 12.5.sp, lineHeight = 18.sp, color = p.muted))
        Box(Modifier.weight(1f)) { value() }
    }
}

@Composable
fun KeyValueText(key: String, value: String, color: Color? = null, mono: Boolean = false) {
    val p = Pal()
    KeyValue(key) {
        Text(
            value.ifBlank { "—" },
            style = TextStyle(fontSize = 14.sp, lineHeight = 19.sp, color = color ?: p.text, fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default),
        )
    }
}

@Composable
fun LoadingView(modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().padding(28.dp), contentAlignment = Alignment.Center) {
        CircularProgressIndicator(color = Pal().accent, strokeWidth = 2.5.dp, modifier = Modifier.size(26.dp))
    }
}

@Composable
fun ErrorBox(message: String, modifier: Modifier = Modifier, onRetry: (() -> Unit)? = null) {
    PanelCard(modifier.padding(vertical = 8.dp)) {
        Text(message, style = TextStyle(fontSize = 13.5.sp, color = Pal().err))
        if (onRetry != null) {
            Spacer(Modifier.height(10.dp))
            AppButton("Повторить", onRetry, kind = ButtonKind.Secondary, mini = true)
        }
    }
}

@Composable
fun AvatarView(url: String, initial: String, size: Dp = 42.dp, modifier: Modifier = Modifier) {
    val p = Pal()
    val bmp by produceState<Bitmap?>(initialValue = null, url) {
        value = if (url.isNotBlank()) Api.avatar(url) else null
    }
    val bmpNow = bmp
    Box(
        modifier = modifier.size(size).clip(CircleShape).background(p.raise).border(1.dp, p.line, CircleShape),
        contentAlignment = Alignment.Center,
    ) {
        if (bmpNow != null) {
            Image(bitmap = bmpNow.asImageBitmap(), contentDescription = null, modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        } else {
            Text(initial.ifBlank { "?" }, style = TextStyle(fontSize = (size.value * 0.4f).sp, fontWeight = FontWeight.SemiBold, color = p.muted))
        }
    }
}

@Composable
fun ModalDialog(
    title: String,
    onDismiss: () -> Unit,
    maxWidth: Dp = 560.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    val p = Pal()
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Box(Modifier.fillMaxSize().padding(16.dp).imePadding(), contentAlignment = Alignment.Center) {
            Column(
                modifier = Modifier.fillMaxWidth().widthIn(max = maxWidth).clip(RoundedCornerShape(24.dp))
                    .background(p.panel).border(1.dp, p.line, RoundedCornerShape(24.dp))
                    .verticalScroll(androidx.compose.foundation.rememberScrollState())
                    .padding(18.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(title, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                    Box(
                        modifier = Modifier.size(34.dp).clip(CircleShape).background(p.raise).clickable { onDismiss() },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(Icons.Default.Close, contentDescription = "Закрыть", tint = p.muted, modifier = Modifier.size(18.dp))
                    }
                }
                Spacer(Modifier.height(12.dp))
                content()
            }
        }
    }
}

@Composable
fun BottomSheet(title: String, onDismiss: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    val p = Pal()
    var shown by remember { mutableStateOf(false) }
    var closing by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { shown = true }
    LaunchedEffect(closing) {
        if (closing) {
            kotlinx.coroutines.delay(170)
            onDismiss()
        }
    }
    val dismiss: () -> Unit = { closing = true }
    Dialog(onDismissRequest = dismiss, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Box(Modifier.fillMaxSize().padding(top = 60.dp), contentAlignment = Alignment.BottomCenter) {
            AnimatedVisibility(
                visible = shown && !closing,
                enter = slideInVertically(tween(260)) { it } + fadeIn(tween(180)),
                exit = slideOutVertically(tween(180)) { it } + fadeOut(tween(160)),
            ) {
                Column(
                    modifier = Modifier.fillMaxSize().clip(RoundedCornerShape(topStart = 26.dp, topEnd = 26.dp))
                        .background(p.panel.copy(alpha = 0.98f)).border(1.dp, p.line, RoundedCornerShape(topStart = 26.dp, topEnd = 26.dp))
                        .clickable(enabled = false) { },
                ) {
                Row(Modifier.fillMaxWidth().padding(start = 18.dp, end = 12.dp, top = 14.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(title, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                    Box(
                        modifier = Modifier.size(34.dp).clip(CircleShape).background(p.raise).clickable { dismiss() },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(Icons.Default.Close, contentDescription = "Закрыть", tint = p.muted, modifier = Modifier.size(18.dp))
                    }
                }
                Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 20.dp)) { content() }
                }
            }
        }
    }
}

@Composable
fun ToastOverlay(modifier: Modifier = Modifier) {
    val current = Messenger.state.value
    val p = Pal()
    var last by remember { mutableStateOf<ToastMsg?>(null) }
    if (current != null) last = current
    LaunchedEffect(current?.id) {
        val msg = current ?: return@LaunchedEffect
        delay(3600)
        if (Messenger.state.value?.id == msg.id) Messenger.state.value = null
    }
    AnimatedVisibility(
        visible = current != null,
        enter = fadeIn(tween(180)) + slideInVertically(tween(220)) { it / 2 } + scaleIn(initialScale = 0.94f),
        exit = fadeOut(tween(160)) + slideOutVertically(tween(180)) { it / 3 } + scaleOut(targetScale = 0.96f),
        modifier = modifier,
    ) {
        val msg = last ?: return@AnimatedVisibility
        val shape = RoundedCornerShape(16.dp)
        Box(
            modifier = Modifier.padding(horizontal = 16.dp).clip(shape)
                .background(if (msg.error) p.err.copy(alpha = 0.96f) else p.panel.copy(alpha = 0.98f))
                .border(1.dp, if (msg.error) p.err else p.line, shape)
                .clickable { Messenger.state.value = null }.padding(horizontal = 16.dp, vertical = 12.dp),
        ) {
            Text(msg.text, style = TextStyle(fontSize = 14.sp, lineHeight = 19.sp, color = if (msg.error) Color.White else p.text))
        }
    }
}

@Composable
fun BackLink(text: String, onClick: () -> Unit) {
    val p = Pal()
    Text(
        text, modifier = Modifier.clickable { onClick() }.padding(vertical = 4.dp),
        style = TextStyle(fontSize = 13.sp, color = p.muted, fontWeight = FontWeight.Medium),
    )
}

@Composable
fun IconBubble(icon: androidx.compose.ui.graphics.vector.ImageVector, contentDescription: String?, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val p = Pal()
    Box(
        modifier = modifier.size(38.dp).clip(CircleShape).background(p.raise.copy(alpha = 0.65f)).border(1.dp, p.line, CircleShape).clickable { onClick() },
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = contentDescription, tint = p.text, modifier = Modifier.size(20.dp))
    }
}

@Composable
fun ScreenBody(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            modifier = modifier.widthIn(max = 820.dp).fillMaxWidth().fillMaxHeight()
                .verticalScroll(androidx.compose.foundation.rememberScrollState())
                .padding(horizontal = 16.dp).padding(top = 4.dp, bottom = 30.dp),
            content = content,
        )
    }
}

/** Экран со списком на LazyColumn: длинные списки не создают все строки сразу. */
@Composable
fun LazyScreenBody(modifier: Modifier = Modifier,
    state: LazyListState = rememberLazyListState(),
    content: LazyListScope.() -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        LazyColumn(
            state = state,
            modifier = modifier.widthIn(max = 820.dp).fillMaxWidth().fillMaxHeight().padding(horizontal = 16.dp),
            contentPadding = PaddingValues(top = 4.dp, bottom = 30.dp),
            content = content,
        )
    }
}
// ------------------------------------------------------------------ color picker

private fun hexOf(argb: Int): String = "#%06x".format(argb and 0xFFFFFF)

private fun argbOf(hex: String, fallback: Int = 0xFF6AA8FF.toInt()): Int {
    val s = hex.trim().removePrefix("#")
    return when (s.length) {
        6 -> (0xFF000000 or s.toLong(16)).toInt()
        8 -> s.toLong(16).toInt()
        else -> fallback
    }
}

@Composable
fun ColorSwatchButton(hex: String, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val p = Pal()
    val color = hexColor(hex, p.accent)
    val shape = RoundedCornerShape(12.dp)
    Row(
        modifier = modifier.clip(shape).background(p.raise.copy(alpha = 0.55f))
            .border(1.dp, p.line.copy(alpha = 0.85f), shape).clickable { onClick() }
            .padding(horizontal = 10.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(
            Modifier.size(26.dp).clip(RoundedCornerShape(8.dp)).background(color)
                .border(1.dp, p.line, RoundedCornerShape(8.dp)),
        )
        Text(
            hex.ifBlank { "—" }, modifier = Modifier.weight(1f),
            style = TextStyle(fontSize = 14.sp, fontFamily = FontFamily.Monospace, color = p.text),
            maxLines = 1, overflow = TextOverflow.Ellipsis,
        )
        Text("подобрать", style = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.Medium, color = p.accent))
    }
}

/** Круговой выбор цвета: кольцо оттенка + квадрат насыщенности/яркости + предпросмотр. */
@Composable
fun ColorPickerDialog(
    title: String,
    initial: String,
    onDismiss: () -> Unit,
    onConfirm: (String) -> Unit,
) {
    val p = Pal()
    val start = argbOf(initial)
    val hsv = remember { FloatArray(3).also { android.graphics.Color.colorToHSV(start, it) } }
    var hue by remember { mutableStateOf(hsv[0]) }
    var sat by remember { mutableStateOf(hsv[1].coerceIn(0f, 1f)) }
    var value by remember { mutableStateOf(hsv[2].coerceIn(0f, 1f)) }
    val current = hexOf(android.graphics.Color.HSVToColor(floatArrayOf(hue, sat, value)))

    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().padding(20.dp), contentAlignment = Alignment.Center) {
            Column(
                modifier = Modifier.fillMaxWidth().widthIn(max = 420.dp)
                    .clip(RoundedCornerShape(24.dp)).background(p.panel)
                    .border(1.dp, p.line, RoundedCornerShape(24.dp)).padding(18.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(title, modifier = Modifier.weight(1f), style = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = p.text))
                    Box(
                        modifier = Modifier.size(32.dp).clip(CircleShape).background(p.raise).clickable { onDismiss() },
                        contentAlignment = Alignment.Center,
                    ) { Icon(Icons.Default.Close, contentDescription = "Закрыть", tint = p.muted, modifier = Modifier.size(17.dp)) }
                }
                Spacer(Modifier.height(14.dp))
                val ring = 236.dp
                Box(Modifier.size(ring), contentAlignment = Alignment.Center) {
                    Canvas(
                        Modifier.fillMaxSize()
                            .pointerInput(Unit) {
                                fun pick(pos: Offset) {
                                    val cx = size.width / 2f
                                    val cy = size.height / 2f
                                    val dx = pos.x - cx
                                    val dy = pos.y - cy
                                    var deg = Math.toDegrees(atan2(dy.toDouble(), dx.toDouble())).toFloat()
                                    if (deg < 0f) deg += 360f
                                    hue = deg
                                }
                                detectTapGestures { pick(it) }
                            }
                            .pointerInput(Unit) {
                                detectDragGestures(
                                    onDragStart = { pos ->
                                        val cx = size.width / 2f
                                        val cy = size.height / 2f
                                        var deg = Math.toDegrees(atan2((pos.y - cy).toDouble(), (pos.x - cx).toDouble())).toFloat()
                                        if (deg < 0f) deg += 360f
                                        hue = deg
                                    },
                                ) { change, _ ->
                                    val cx = size.width / 2f
                                    val cy = size.height / 2f
                                    var deg = Math.toDegrees(atan2((change.position.y - cy).toDouble(), (change.position.x - cx).toDouble())).toFloat()
                                    if (deg < 0f) deg += 360f
                                    hue = deg
                                }
                            },
                    ) {
                        val stroke = 24.dp.toPx()
                        val thumbR = stroke * 0.42f
                        val radius = (size.minDimension / 2f) - thumbR - 4.dp.toPx()
                        val hueColors = (0..12).map {
                            Color(android.graphics.Color.HSVToColor(floatArrayOf(it * 30f % 360f, 1f, 1f)))
                        }
                        drawCircle(Brush.sweepGradient(hueColors), radius, style = Stroke(stroke))
                        val angle = Math.toRadians(hue.toDouble())
                        val tx = center.x + radius * cos(angle).toFloat()
                        val ty = center.y + radius * sin(angle).toFloat()
                        val marker = Offset(tx, ty)
                        drawCircle(Color(0xFF11141B), thumbR + 1.5.dp.toPx(), marker)
                        drawCircle(Color.White, thumbR, marker)
                        drawCircle(
                            Color(android.graphics.Color.HSVToColor(floatArrayOf(hue.coerceIn(0f, 359.9f), 1f, 1f))),
                            thumbR - 4.5.dp.toPx(), marker,
                        )
                    }
                    val box = 148.dp
                    val hueColor = Color(android.graphics.Color.HSVToColor(floatArrayOf(hue, 1f, 1f)))
                    Canvas(
                        Modifier.size(box).clip(RoundedCornerShape(14.dp))
                            .pointerInput(Unit) {
                                fun set(pos: Offset) {
                                    sat = (pos.x / size.width).coerceIn(0f, 1f)
                                    value = (1f - pos.y / size.height).coerceIn(0f, 1f)
                                }
                                detectTapGestures { set(it) }
                            }
                            .pointerInput(Unit) {
                                detectDragGestures(
                                    onDragStart = { pos ->
                                        sat = (pos.x / size.width).coerceIn(0f, 1f)
                                        value = (1f - pos.y / size.height).coerceIn(0f, 1f)
                                    },
                                ) { change, _ ->
                                    sat = (change.position.x / size.width).coerceIn(0f, 1f)
                                    value = (1f - change.position.y / size.height).coerceIn(0f, 1f)
                                }
                            },
                    ) {
                        drawRect(Brush.horizontalGradient(listOf(Color.White, hueColor)))
                        drawRect(Brush.verticalGradient(listOf(Color.Transparent, Color.Black)))
                        val px = sat * size.width
                        val py = (1f - value) * size.height
                        drawCircle(Color.White, 8.dp.toPx(), Offset(px, py), style = Stroke(2.dp.toPx()))
                    }
                }
                Spacer(Modifier.height(14.dp))
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Box(
                        Modifier.size(54.dp, 40.dp).clip(RoundedCornerShape(12.dp))
                            .background(hexColor(current, p.accent)).border(1.dp, p.line, RoundedCornerShape(12.dp)),
                    )
                    Column(Modifier.weight(1f)) {
                        Text(current, style = TextStyle(fontSize = 15.sp, fontFamily = FontFamily.Monospace, color = p.text))
                        SmallText("предпросмотр цвета")
                    }
                }
                Spacer(Modifier.height(12.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AppButton("Отмена", onDismiss, kind = ButtonKind.Secondary, modifier = Modifier.weight(1f))
                    AppButton("Готово", { onConfirm(current) }, modifier = Modifier.weight(1f))
                }
            }
        }
    }
}

fun JSONObject.s(key: String, def: String = ""): String = if (isNull(key)) def else optString(key, def)
fun JSONObject.b(key: String): Boolean = optBoolean(key, false)
fun JSONObject.i(key: String, def: Int = 0): Int = if (isNull(key)) def else optInt(key, def)
fun JSONObject.l(key: String): Long = if (isNull(key)) 0L else optLong(key, 0L)
fun JSONObject.arr(key: String): org.json.JSONArray = optJSONArray(key) ?: org.json.JSONArray()
fun JSONObject.o(key: String): JSONObject? = optJSONObject(key)

fun ApiResult.s(key: String, def: String = ""): String = str(key, def)
fun ApiResult.b(key: String): Boolean = bool(key)
fun ApiResult.i(key: String): Int = int(key)
fun ApiResult.o(key: String): JSONObject? = obj(key)

@Composable
fun rememberFilePicker(mime: String = "*/*", onPicked: (name: String, bytes: ByteArray) -> Unit): () -> Unit {
    val context = androidx.compose.ui.platform.LocalContext.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    val launcher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.GetContent(),
    ) { uri ->
        if (uri != null) {
            scope.launch {
                val loaded = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                    val name = Files.displayName(context, uri)
                    val bytes = Files.readBytes(context, uri)
                    if (bytes == null) null else name to bytes
                }
                if (loaded != null) onPicked(loaded.first, loaded.second)
                else Messenger.show("Не удалось прочитать файл", true)
            }
        }
    }
    return { launcher.launch(mime) }
}

fun jsonStr(o: JSONObject?, key: String, def: String = ""): String {
    if (o == null || o.isNull(key)) return def
    return o.optString(key, def)
}

fun jsonBool(o: JSONObject?, key: String): Boolean = o?.optBoolean(key, false) ?: false

fun jsonInt(o: JSONObject?, key: String, def: Int = 0): Int = if (o == null || o.isNull(key)) def else o.optInt(key, def)
