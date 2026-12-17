package com.tufajd.holdersfera

import android.content.Context
import android.os.Build
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import org.json.JSONObject

data class Palette(
    val id: String,
    val title: String,
    val dark: Boolean,
    val animated: Boolean = false,
    val bg: Color,
    val bg2: Color,
    val panel: Color,
    val raise: Color,
    val line: Color,
    val text: Color,
    val muted: Color,
    val accent: Color,
    val onAccent: Color,
    val ok: Color,
    val warn: Color,
    val err: Color,
    val orange: Color,
    val hover: Color,
    val scrim: Color,
    val sheen: Color,
    val fxA: Color,
    val fxB: Color,
    val fxC: Color,
    val effect: String = "none",
    val glow: Float = 0.14f,
    val strength: Float = 0.7f,
    val speed: Float = 1f,
    val radius: Float = 1f,
    val scale: Float = 1f,
    val imagePath: String = "",
    val imageFit: String = "zoom",
)

data class CustomTheme(
    val bg: String = "#0b0e14",
    val panel: String = "#121826",
    val accent: String = "#6aa8ff",
    val mode: String = "dark",
    val effect: String = "none",
    val strength: Int = 70,
    val speed: Int = 100,
    val radius: Int = 100,
    val scale: Int = 100,
    val imagePath: String = "",
    val imageFit: String = "zoom",
) {
    fun toJson(): String = JSONObject()
        .put("bg", bg).put("panel", panel).put("accent", accent).put("mode", mode)
        .put("effect", effect).put("strength", strength).put("speed", speed)
        .put("radius", radius).put("scale", scale).put("imagePath", imagePath)
        .put("imageFit", imageFit).toString()

    companion object {
        fun fromJson(raw: String?): CustomTheme {
            if (raw.isNullOrBlank()) return CustomTheme()
            return try {
                val o = JSONObject(raw)
                val d = CustomTheme()
                CustomTheme(
                    bg = o.optString("bg", d.bg), panel = o.optString("panel", d.panel),
                    accent = o.optString("accent", d.accent), mode = o.optString("mode", d.mode),
                    effect = o.optString("effect", d.effect),
                    strength = o.optInt("strength", d.strength),
                    speed = o.optInt("speed", d.speed),
                    radius = o.optInt("radius", d.radius),
                    scale = o.optInt("scale", d.scale),
                    imagePath = o.optString("imagePath", d.imagePath),
                    imageFit = o.optString("imageFit", d.imageFit),
                )
            } catch (_: Exception) {
                CustomTheme()
            }
        }
    }
}

data class Matte(val panel: Int = 86, val glass: Int = 72, val blur: Int = 16)

data class ThemeOption(val id: String, val title: String, val swatch: List<Long>)

val STATIC_THEMES = listOf(
    ThemeOption("system", "Системная", listOf(0xFF0B0E14, 0xFFF3F6FB)),
    ThemeOption("dark", "Тёмная", listOf(0xFF0B0E14, 0xFF6AA8FF)),
    ThemeOption("light", "Светлая", listOf(0xFFF3F6FB, 0xFF1C66C9)),
    ThemeOption("amoled", "AMOLED", listOf(0xFF000000, 0xFFC7B3FF)),
    ThemeOption("midnight", "Полночь", listOf(0xFF070D1D, 0xFF8AB4FF)),
    ThemeOption("graphite", "Графит", listOf(0xFF15161A, 0xFFD7DBE4)),
    ThemeOption("lavender", "Лаванда", listOf(0xFFF5F1FC, 0xFF6A45CC)),
    ThemeOption("mint", "Мята", listOf(0xFFEDF8F2, 0xFF0D7A4F)),
    ThemeOption("peach", "Персик", listOf(0xFFFDF2EC, 0xFFB3481A)),
    ThemeOption("sky", "Небо", listOf(0xFFEEF5FD, 0xFF1765C2)),
)

val ANIMATED_THEMES = listOf(
    ThemeOption("aurora", "Аврора", listOf(0xFF051318, 0xFF2DD4BF, 0xFF818CF8)),
    ThemeOption("ember", "Угли", listOf(0xFF120B08, 0xFFF97316, 0xFFFBBF24)),
    ThemeOption("ocean", "Океан", listOf(0xFF04101F, 0xFF0EA5E9, 0xFF22D3EE)),
    ThemeOption("nebula", "Небула", listOf(0xFF0B0717, 0xFFA855F7, 0xFFEC4899)),
    ThemeOption("matrix", "Матрица", listOf(0xFF020805, 0xFF22C55E, 0xFF86EFAC)),
    ThemeOption("sakura", "Сакура", listOf(0xFF150A10, 0xFFFF8FBF, 0xFFFFC2DD)),
    ThemeOption("cyber", "Кибер", listOf(0xFF080414, 0xFFFF4FD8, 0xFF22D3EE)),
)

val EFFECT_OPTIONS = listOf(
    Option("none", "без эффекта"),
    Option("aurora", "сияние (аврора)"),
    Option("waves", "волны"),
    Option("stars", "звёзды"),
    Option("grid", "неоновая сетка"),
    Option("embers", "искры"),
    Option("rain", "дождь"),
    Option("snow", "снег"),
    Option("matrix", "цифровой дождь (матрица)"),
    Option("sakura", "лепестки сакуры"),
    Option("fireflies", "светлячки"),
    Option("meteor", "звёздный дождь (метеоры)"),
    Option("bubbles", "пузыри"),
)

val FIT_OPTIONS = listOf(
    Option("zoom", "Заполнить экран — zoom"),
    Option("scaled", "Вписать целиком — scaled"),
    Option("stretched", "Растянуть — stretched"),
    Option("centered", "По центру без масштаба — centered"),
    Option("wallpaper", "Мозаика без растяжения — wallpaper"),
)

fun hexColor(raw: String, fallback: Color): Color {
    return try {
        val s = raw.trim().removePrefix("#")
        when (s.length) {
            6 -> Color(0xFF000000 or s.toLong(16))
            8 -> Color(s.toLong(16))
            else -> fallback
        }
    } catch (_: Exception) {
        fallback
    }
}

private fun c(v: Long): Color = Color(v)

private fun darkPalette(
    id: String, title: String, bg: Long, bg2: Long, panel: Long, raise: Long, line: Long,
    text: Long, muted: Long, accent: Long, onAccent: Long, ok: Long, warn: Long, err: Long,
    orange: Long, hover: Long, fxA: Long = accent, fxB: Long = accent, fxC: Long = accent,
    animated: Boolean = false, effect: String = "none", glow: Float = 0.16f,
): Palette = Palette(
    id = id, title = title, dark = true, animated = animated,
    bg = c(bg), bg2 = c(bg2), panel = c(panel), raise = c(raise), line = c(line),
    text = c(text), muted = c(muted), accent = c(accent), onAccent = c(onAccent),
    ok = c(ok), warn = c(warn), err = c(err), orange = c(orange), hover = c(hover),
    scrim = Color(0xA603060C), sheen = Color(0x12FFFFFF),
    fxA = c(fxA), fxB = c(fxB), fxC = c(fxC), effect = effect, glow = glow,
)

private fun lightPalette(
    id: String, title: String, bg: Long, bg2: Long, panel: Long, raise: Long, line: Long,
    text: Long, muted: Long, accent: Long, onAccent: Long, ok: Long, warn: Long, err: Long,
    orange: Long, hover: Long,
): Palette = Palette(
    id = id, title = title, dark = false,
    bg = c(bg), bg2 = c(bg2), panel = c(panel), raise = c(raise), line = c(line),
    text = c(text), muted = c(muted), accent = c(accent), onAccent = c(onAccent),
    ok = c(ok), warn = c(warn), err = c(err), orange = c(orange), hover = c(hover),
    scrim = Color(0x6B0F172A), sheen = Color(0x8CFFFFFF),
    fxA = c(accent), fxB = c(accent), fxC = c(accent), effect = "none", glow = 0.13f,
)

val DARK_PALETTE = darkPalette(
    "dark", "Тёмная", 0xFF0B0E14, 0xFF101522, 0xFF121826, 0xFF1A2233, 0xFF26304A,
    0xFFEEF2FA, 0xFF94A0B8, 0xFF6AA8FF, 0xFF071120, 0xFF3DDC97, 0xFFFFC453, 0xFFFF7D8D,
    0xFFFF9F5A, 0xFF161E2E,
)

val LIGHT_PALETTE = lightPalette(
    "light", "Светлая", 0xFFF4F7FB, 0xFFE9EFF8, 0xFFFFFFFF, 0xFFEDF2F9, 0xFFD7E0EC,
    0xFF0F1726, 0xFF55637A, 0xFF1C66C9, 0xFFFFFFFF, 0xFF0D7A50, 0xFF8A5A00, 0xFFC02A45,
    0xFFB45309, 0xFFE8EFF9,
)

val AMOLED_PALETTE = darkPalette(
    "amoled", "AMOLED", 0xFF000000, 0xFF000000, 0xFF070708, 0xFF0F1013, 0xFF1D1E23,
    0xFFF5F6FA, 0xFF9097A6, 0xFFC7B3FF, 0xFF16092F, 0xFF3DDC97, 0xFFFFC453, 0xFFFF7D8D,
    0xFFFFA563, 0xFF0C0D10, glow = 0f,
)

val MIDNIGHT_PALETTE = darkPalette(
    "midnight", "Полночь", 0xFF070D1D, 0xFF0A1230, 0xFF0C1530, 0xFF132045, 0xFF1F2E59,
    0xFFE9EEFF, 0xFF93A2CB, 0xFF8AB4FF, 0xFF061231, 0xFF4AE0A5, 0xFFFFCF6B, 0xFFFF8298,
    0xFFFFA063, 0xFF101B3D, glow = 0.12f,
)

val GRAPHITE_PALETTE = darkPalette(
    "graphite", "Графит", 0xFF141519, 0xFF191B20, 0xFF1C1E24, 0xFF252830, 0xFF31343D,
    0xFFEDF0F4, 0xFF9CA3B0, 0xFFD7DBE4, 0xFF15171C, 0xFF4ADE9A, 0xFFF5C76A, 0xFFFF8095,
    0xFFF3A06A, 0xFF22252D, glow = 0.07f,
)

val LAVENDER_PALETTE = lightPalette(
    "lavender", "Лаванда", 0xFFF4F0FB, 0xFFEBE3F8, 0xFFFFFFFF, 0xFFEFE8FB, 0xFFD9CDEE,
    0xFF221838, 0xFF5D517B, 0xFF6A45CC, 0xFFFFFFFF, 0xFF157A52, 0xFF845400, 0xFFB22A55,
    0xFFA8480F, 0xFFF1EAFC,
)

val MINT_PALETTE = lightPalette(
    "mint", "Мята", 0xFFECF7F1, 0xFFE0F1E8, 0xFFFFFFFF, 0xFFE2F2E9, 0xFFC7E2D3,
    0xFF0F2E22, 0xFF46665A, 0xFF0D7A4F, 0xFFFFFFFF, 0xFF0D7A4F, 0xFF7A5200, 0xFFB02A4C,
    0xFFA8480F, 0xFFE7F5EE,
)

val PEACH_PALETTE = lightPalette(
    "peach", "Персик", 0xFFFCF1EA, 0xFFF8E4D7, 0xFFFFFFFF, 0xFFF8E5D8, 0xFFEFD3C0,
    0xFF3A1F14, 0xFF7A5646, 0xFFB3481A, 0xFFFFFFFF, 0xFF12744A, 0xFF7C5200, 0xFFAD2A4C,
    0xFFA8480F, 0xFFFBECE2,
)

val SKY_PALETTE = lightPalette(
    "sky", "Небо", 0xFFEDF4FC, 0xFFE0ECFA, 0xFFFFFFFF, 0xFFDDEBF8, 0xFFC6DBF0,
    0xFF0F263D, 0xFF475F7A, 0xFF1765C2, 0xFFFFFFFF, 0xFF0E7350, 0xFF7C5200, 0xFFB02D4F,
    0xFFB04A0E, 0xFFE6F0FB,
)

val AURORA_PALETTE = darkPalette(
    "aurora", "Аврора", 0xFF051318, 0xFF071A20, 0xFF0A1D24, 0xFF0F2A33, 0xFF1B3D48,
    0xFFECFBFA, 0xFF8FB3B8, 0xFF5EEAD4, 0xFF04201C, 0xFF4ADE9A, 0xFFFFD166, 0xFFFF8095,
    0xFFFFA063, 0xFF0C232B, 0xFF2DD4BF, 0xFF818CF8, 0xFF22D3EE, true, "aurora",
)

val EMBER_PALETTE = darkPalette(
    "ember", "Угли", 0xFF120B08, 0xFF1A0F0A, 0xFF1D120C, 0xFF2A1A12, 0xFF3F271B,
    0xFFFFF3EA, 0xFFC2A190, 0xFFFF9D5C, 0xFF2A1004, 0xFF58D68D, 0xFFFFD166, 0xFFFF7A7A,
    0xFFFFB37A, 0xFF241610, 0xFFF97316, 0xFFEF4444, 0xFFFBBF24, true, "embers",
)

val OCEAN_PALETTE = darkPalette(
    "ocean", "Океан", 0xFF04101F, 0xFF061629, 0xFF081B30, 0xFF0D2743, 0xFF173A5E,
    0xFFE8F4FF, 0xFF8AA9C8, 0xFF5FD4FF, 0xFF032033, 0xFF3DDC97, 0xFFFFD166, 0xFFFF8A9B,
    0xFFFFA063, 0xFF0B2138, 0xFF0EA5E9, 0xFF22D3EE, 0xFF6366F1, true, "waves",
)

val NEBULA_PALETTE = darkPalette(
    "nebula", "Небула", 0xFF0B0717, 0xFF110B24, 0xFF140D2A, 0xFF1D1440, 0xFF2C2060,
    0xFFF1ECFF, 0xFFA79CC9, 0xFFC59BFF, 0xFF1A0B33, 0xFF4ADE9A, 0xFFFFCF6B, 0xFFFF8298,
    0xFFFFA063, 0xFF171036, 0xFFA855F7, 0xFFEC4899, 0xFF6366F1, true, "nebula",
)

val MATRIX_PALETTE = darkPalette(
    "matrix", "Матрица", 0xFF020805, 0xFF04100A, 0xFF05100A, 0xFF0A1D12, 0xFF123322,
    0xFFD7FFE6, 0xFF7FB89A, 0xFF4ADE80, 0xFF03150B, 0xFF4ADE80, 0xFFFFD166, 0xFFFF7D8D,
    0xFFFFA063, 0xFF081A10, 0xFF22C55E, 0xFF86EFAC, 0xFF16A34A, true, "matrix",
)

val SAKURA_PALETTE = darkPalette(
    "sakura", "Сакура", 0xFF150A10, 0xFF1A0D15, 0xFF1D0F17, 0xFF2A1621, 0xFF3D2130,
    0xFFFFEAF3, 0xFFC9A3B5, 0xFFFF8FBF, 0xFF2A0716, 0xFF4ADE9A, 0xFFFFD166, 0xFFFF7D8D,
    0xFFFFA063, 0xFF24121C, 0xFFFF8FBF, 0xFFFFC2DD, 0xFFF472B6, true, "sakura",
)

val CYBER_PALETTE = darkPalette(
    "cyber", "Кибер", 0xFF080414, 0xFF0B0620, 0xFF0F0822, 0xFF180D33, 0xFF2C1A59,
    0xFFF1E9FF, 0xFFA596CF, 0xFFFF4FD8, 0xFF26062A, 0xFF5EEAD4, 0xFFFFD166, 0xFFFF7D8D,
    0xFFFFA063, 0xFF140B2B, 0xFFFF4FD8, 0xFF22D3EE, 0xFFA855F7, true, "grid",
)

val ALL_PALETTES: Map<String, Palette> = listOf(
    DARK_PALETTE, LIGHT_PALETTE, AMOLED_PALETTE, MIDNIGHT_PALETTE, GRAPHITE_PALETTE,
    LAVENDER_PALETTE, MINT_PALETTE, PEACH_PALETTE, SKY_PALETTE, AURORA_PALETTE,
    EMBER_PALETTE, OCEAN_PALETTE, NEBULA_PALETTE, MATRIX_PALETTE, SAKURA_PALETTE,
    CYBER_PALETTE,
).associateBy { it.id }

fun customPalette(custom: CustomTheme): Palette {
    val light = custom.mode == "light"
    val bg = hexColor(custom.bg, c(0xFF0B0E14))
    val panel = hexColor(custom.panel, c(0xFF121826))
    val accent = hexColor(custom.accent, c(0xFF6AA8FF))
    val text = if (light) c(0xFF101725) else c(0xFFEEF2FA)
    val fxB = lerp(accent, c(0xFF818CF8), 0.5f)
    val fxC = lerp(accent, c(0xFF22D3EE), 0.5f)
    val onAccent = if (light) Color.White else lerp(accent, Color.Black, 0.78f)
    return Palette(
        id = "custom", title = "Своя тема", dark = !light,
        bg = bg, bg2 = lerp(bg, panel, 0.25f), panel = panel,
        raise = lerp(panel, text, if (light) 0.06f else 0.14f),
        line = lerp(panel, text, if (light) 0.16f else 0.32f),
        text = text,
        muted = lerp(panel, text, if (light) 0.62f else 0.70f),
        accent = accent, onAccent = onAccent,
        ok = if (light) c(0xFF0D7A50) else c(0xFF3DDC97),
        warn = if (light) c(0xFF8A5A00) else c(0xFFFFC453),
        err = if (light) c(0xFFC02A45) else c(0xFFFF7D8D),
        orange = if (light) c(0xFFB45309) else c(0xFFFF9F5A),
        hover = lerp(panel, text, if (light) 0.06f else 0.12f),
        scrim = Color(0xA6000000),
        sheen = Color(0x12FFFFFF),
        fxA = accent, fxB = fxB, fxC = fxC,
        effect = custom.effect,
        glow = if (light) 0.12f else 0.14f,
        strength = custom.strength / 100f,
        speed = custom.speed / 100f,
        radius = custom.radius / 100f,
        scale = custom.scale / 100f,
        imagePath = custom.imagePath,
        imageFit = custom.imageFit,
    )
}

fun seedPalette(seedRaw: String, dark: Boolean): Palette {
    val seed = hexColor(seedRaw, c(0xFF3390EC))
    val base = if (dark) c(0xFF0B0E14) else c(0xFFFFFFFF)
    val text = if (dark) c(0xFFEEF2FA) else c(0xFF0F1726)
    val bg = lerp(base, seed, if (dark) 0.07f else 0.05f)
    val panel = lerp(base, seed, if (dark) 0.11f else 0.035f)
    val accent = if (dark) lerp(seed, Color.White, 0.22f) else lerp(seed, Color.Black, 0.18f)
    return Palette(
        id = "seed", title = "Из цвета", dark = dark,
        bg = bg, bg2 = lerp(bg, seed, 0.08f), panel = panel,
        raise = lerp(panel, text, if (dark) 0.12f else 0.06f),
        line = lerp(panel, text, if (dark) 0.26f else 0.16f),
        text = text,
        muted = lerp(panel, text, if (dark) 0.68f else 0.62f),
        accent = accent,
        onAccent = if (dark) lerp(accent, Color.Black, 0.82f) else Color.White,
        ok = if (dark) c(0xFF3DDC97) else c(0xFF0D7A50),
        warn = if (dark) c(0xFFFFC453) else c(0xFF8A5A00),
        err = if (dark) c(0xFFFF7D8D) else c(0xFFC02A45),
        orange = if (dark) c(0xFFFF9F5A) else c(0xFFB45309),
        hover = lerp(panel, text, if (dark) 0.10f else 0.06f),
        scrim = Color(0xA6000000), sheen = Color(0x12FFFFFF),
        fxA = accent, fxB = lerp(accent, c(0xFF818CF8), 0.5f), fxC = lerp(accent, c(0xFF22D3EE), 0.5f),
        glow = if (dark) 0.15f else 0.12f,
    )
}

@Stable
class HolderUi(
    private val prefs: android.content.SharedPreferences,
    private val appContext: Context? = null,
) {
    var themeId by mutableStateOf(prefs.getString("theme", "system") ?: "system")
    var custom by mutableStateOf(CustomTheme.fromJson(prefs.getString("custom", null)))
    var matte by mutableStateOf(
        Matte(
            prefs.getInt("matte_panel", 86),
            prefs.getInt("matte_glass", 72),
            prefs.getInt("matte_blur", 16),
        )
    )
    var lite by mutableStateOf(prefs.getBoolean("lite", false))
    var seedColor by mutableStateOf(prefs.getString("seed_color", "#3390ec") ?: "#3390ec")
    var seedMode by mutableStateOf(prefs.getString("seed_mode", "dark") ?: "dark")
    var fps by mutableStateOf(prefs.getInt("bg_fps", DEFAULT_FPS).coerceIn(MIN_FPS, MAX_FPS))

    fun updateFps(value: Int) {
        val clamped = value.coerceIn(MIN_FPS, MAX_FPS)
        fps = clamped
        prefs.edit().putInt("bg_fps", clamped).apply()
    }

    companion object {
        const val MIN_FPS = 1
        const val MAX_FPS = 185

        // В release по умолчанию 30 fps: анимированный фон не греет телефон на 60 кадрах.
        val DEFAULT_FPS = if (BuildConfig.DEBUG) 60 else 30
    }

    fun setTheme(id: String) {
        themeId = id
        prefs.edit().putString("theme", id).apply()
    }

    fun updateCustom(transform: (CustomTheme) -> CustomTheme) {
        custom = transform(custom)
        prefs.edit().putString("custom", custom.toJson()).apply()
    }

    fun updateMatte(m: Matte) {
        matte = m
        prefs.edit().putInt("matte_panel", m.panel).putInt("matte_glass", m.glass)
            .putInt("matte_blur", m.blur).apply()
    }

    fun setLiteMode(v: Boolean) {
        lite = v
        prefs.edit().putBoolean("lite", v).apply()
    }

    fun setSeed(color: String, mode: String) {
        seedColor = color
        seedMode = mode
        prefs.edit().putString("seed_color", color).putString("seed_mode", mode).apply()
    }

    override fun equals(other: Any?): Boolean = this === other
    override fun hashCode(): Int = System.identityHashCode(this)

    /** Палитра из системных обоев (Material You), если платформа это умеет. */    fun systemPalette(dark: Boolean): Palette {
        val ctx = appContext
        if (ctx != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val scheme = runCatching {
                if (dark) dynamicDarkColorScheme(ctx) else dynamicLightColorScheme(ctx)
            }.getOrNull()
            if (scheme != null) return schemePalette(scheme, dark)
        }
        return seedPalette("#3390ec", dark)
    }

    fun palette(systemDark: Boolean): Palette = when (themeId) {
        "system" -> systemPalette(systemDark)
        "seed" -> seedPalette(seedColor, seedMode == "dark")
        "custom" -> customPalette(custom)
        else -> ALL_PALETTES[themeId] ?: DARK_PALETTE
    }
}

private fun schemePalette(scheme: ColorScheme, dark: Boolean): Palette {
    val bg = scheme.background
    val panel = scheme.surface
    val text = scheme.onBackground
    return Palette(
        id = "system", title = "Системная", dark = dark,
        bg = bg, bg2 = lerp(bg, scheme.surfaceVariant, 0.55f), panel = panel,
        raise = scheme.surfaceVariant,
        line = lerp(scheme.outlineVariant, text, 0.12f),
        text = text,
        muted = lerp(text, panel, 0.45f),
        accent = scheme.primary, onAccent = scheme.onPrimary,
        ok = if (dark) Color(0xFF3DDC97) else Color(0xFF0D7A50),
        warn = if (dark) Color(0xFFFFC453) else Color(0xFF8A5A00),
        err = scheme.error,
        orange = if (dark) Color(0xFFFF9F5A) else Color(0xFFB45309),
        hover = scheme.surfaceVariant,
        scrim = Color(0xA6000000), sheen = Color(0x12FFFFFF),
        fxA = scheme.primary, fxB = scheme.secondary, fxC = scheme.tertiary,
        effect = "none", glow = if (dark) 0.15f else 0.12f,
    )
}

val LocalPalette = compositionLocalOf { DARK_PALETTE }
val LocalUi = compositionLocalOf<HolderUi> { error("HolderUi not provided") }

/** Приложение на переднем плане и окно в фокусе. Вне фокуса анимации темы идут на 1 fps. */
val LocalAppFocused = compositionLocalOf { true }

fun newUi(context: Context): HolderUi =
    HolderUi(
        context.getSharedPreferences("holder_ui", Context.MODE_PRIVATE),
        context.applicationContext,
    )
