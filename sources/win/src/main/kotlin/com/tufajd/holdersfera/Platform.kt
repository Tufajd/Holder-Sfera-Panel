package com.tufajd.holdersfera

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.toComposeImageBitmap
import java.awt.RenderingHints
import java.awt.image.BufferedImage
import java.io.ByteArrayInputStream
import java.io.File
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import java.util.prefs.Preferences
import javax.imageio.ImageIO
import javax.swing.JFileChooser
import javax.swing.SwingUtilities
import javax.swing.filechooser.FileNameExtensionFilter

/**
 * Настройки интерфейса. Хранятся в реестре Windows (HKCU) через java.util.prefs,
 * API повторяет привычный SharedPreferences, чтобы код экранов не менялся.
 */
class UiPrefs(scope: String) {
    private val node = Preferences.userRoot().node("com/tufajd/holdersfera/$scope")

    fun getString(key: String, def: String?): String? = runCatching { node.get(key, def) }.getOrDefault(def)
    fun getInt(key: String, def: Int): Int = runCatching { node.getInt(key, def) }.getOrDefault(def)
    fun getBoolean(key: String, def: Boolean): Boolean = runCatching { node.getBoolean(key, def) }.getOrDefault(def)

    fun edit(): Edit = Edit(node)

    class Edit(private val node: Preferences) {
        private val ops = ArrayList<(Preferences) -> Unit>()

        fun putString(key: String, value: String): Edit = apply { ops += { it.put(key, value) } }
        fun putInt(key: String, value: Int): Edit = apply { ops += { it.putInt(key, value) } }
        fun putBoolean(key: String, value: Boolean): Edit = apply { ops += { it.putBoolean(key, value) } }

        fun apply() {
            runCatching {
                ops.forEach { it(node) }
                node.flush()
            }
        }
    }
}

/** Системная тема Windows: тёмное оформление и акцентный цвет. */
object OsTheme {
    private class Cached(val at: Long, val dark: Boolean, val accent: String)

    private val cache = AtomicReference<Cached?>(null)

    private fun reg(path: String, value: String): String? = runCatching {
        val p = ProcessBuilder("reg", "query", path, "/v", value).redirectErrorStream(true).start()
        val text = p.inputStream.bufferedReader().readText()
        p.waitFor(2, TimeUnit.SECONDS)
        val line = text.lines().firstOrNull { it.trim().startsWith(value) } ?: return@runCatching null
        line.trim().split(Regex("\\s{2,}")).lastOrNull()
    }.getOrNull()

    private fun read(): Cached {
        val attr = reg("HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize", "AppsUseLightTheme")
        val lightFlag = attr?.trim()?.removePrefix("0x")?.toIntOrNull(16) ?: 1
        val dark = lightFlag == 0
        val accent = reg("HKCU\\Software\\Microsoft\\Windows\\DWM", "AccentColor")?.trim()?.removePrefix("0x")?.toLongOrNull(16)
        val hex = if (accent != null) {
            val r = (accent and 0xFF).toInt()
            val g = ((accent shr 8) and 0xFF).toInt()
            val b = ((accent shr 16) and 0xFF).toInt()
            String.format("#%02X%02X%02X", r, g, b)
        } else "#3390EC"
        return Cached(System.currentTimeMillis(), dark, hex)
    }

    private fun current(): Cached {
        val now = System.currentTimeMillis()
        cache.get()?.let { if (now - it.at < 60_000) return it }
        val fresh = read()
        cache.set(fresh)
        return fresh
    }

    fun isDark(): Boolean = current().dark
    fun accent(): String = current().accent
}

/** Декодирование картинок на JVM c уменьшением до нужной стороны. */
object Images {
    fun decode(bytes: ByteArray, maxSide: Int = 0): ImageBitmap? {
        val img = runCatching { ImageIO.read(ByteArrayInputStream(bytes)) }.getOrNull() ?: return null
        return fit(img, maxSide).toComposeImageBitmap()
    }

    fun decodeFile(file: File, maxSide: Int = 0): ImageBitmap? {
        if (!file.isFile) return null
        val img = runCatching { ImageIO.read(file) }.getOrNull() ?: return null
        return fit(img, maxSide).toComposeImageBitmap()
    }

    fun decodeBuffered(file: File): BufferedImage? = runCatching { ImageIO.read(file) }.getOrNull()

    private fun fit(src: BufferedImage, maxSide: Int): BufferedImage {
        if (maxSide <= 0) return src
        val longest = maxOf(src.width, src.height)
        if (longest <= maxSide) return src
        val k = maxSide.toDouble() / longest
        val w = maxOf(1, (src.width * k).toInt())
        val h = maxOf(1, (src.height * k).toInt())
        val out = BufferedImage(w, h, BufferedImage.TYPE_INT_ARGB)
        val g = out.createGraphics()
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR)
        g.setRenderingHint(RenderingHints.KEY_RENDERING, RenderingHints.VALUE_RENDER_QUALITY)
        g.drawImage(src, 0, 0, w, h, null)
        g.dispose()
        return out
    }

    fun savePng(image: BufferedImage, target: File): Boolean = runCatching {
        target.parentFile?.mkdirs()
        ImageIO.write(image, "png", target)
        true
    }.getOrDefault(false)

    fun savePng(bytes: ByteArray, target: File): Boolean = runCatching {
        val img = ImageIO.read(ByteArrayInputStream(bytes)) ?: return false
        savePng(img, target)
    }.getOrDefault(false)
}

/** HSV без android.graphics. */
object Hsv {
    fun toHsv(argb: Int): FloatArray {
        val r = ((argb shr 16) and 0xFF) / 255f
        val g = ((argb shr 8) and 0xFF) / 255f
        val b = (argb and 0xFF) / 255f
        val max = maxOf(r, g, b)
        val min = minOf(r, g, b)
        val d = max - min
        val h = when {
            d == 0f -> 0f
            max == r -> (60f * (((g - b) / d) % 6f))
            max == g -> 60f * (((b - r) / d) + 2f)
            else -> 60f * (((r - g) / d) + 4f)
        }.let { if (it < 0) it + 360f else it }
        val s = if (max == 0f) 0f else d / max
        return floatArrayOf(h, s, max)
    }

    fun of(hue: Float, sat: Float, value: Float): Color {
        val h = ((hue % 360f) + 360f) % 360f
        val s = sat.coerceIn(0f, 1f)
        val v = value.coerceIn(0f, 1f)
        val c = v * s
        val x = c * (1f - kotlin.math.abs((h / 60f) % 2f - 1f))
        val m = v - c
        val (r, g, b) = when {
            h < 60f -> Triple(c, x, 0f)
            h < 120f -> Triple(x, c, 0f)
            h < 180f -> Triple(0f, c, x)
            h < 240f -> Triple(0f, x, c)
            h < 300f -> Triple(x, 0f, c)
            else -> Triple(c, 0f, x)
        }
        return Color((r + m).coerceIn(0f, 1f), (g + m).coerceIn(0f, 1f), (b + m).coerceIn(0f, 1f))
    }
}

/** Логотип приложения из ресурсов jar. */
fun logoBitmap(): ImageBitmap? = runCatching {
    androidx.compose.ui.res.useResource("logo.png") { androidx.compose.ui.res.loadImageBitmap(it) }
}.getOrNull()

/** Хранилище: Documents\Holder Sfera — отдельно от установки приложения. */
object Storage {
    fun root(): File {
        val override = System.getenv("HOLDER_ROOT")
        if (!override.isNullOrBlank()) return File(override)
        val docs = runCatching {
            val p = ProcessBuilder(
                "reg", "query",
                "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\User Shell Folders",
                "/v", "Personal",
            ).redirectErrorStream(true).start()
            val text = p.inputStream.bufferedReader().readText()
            p.waitFor(2, TimeUnit.SECONDS)
            text.lines().firstOrNull { it.contains("Personal") }
                ?.substringAfter("REG_EXPAND_SZ")?.trim()
                ?.replace("%USERPROFILE%", System.getProperty("user.home") ?: "")
        }.getOrNull()
        val base = if (!docs.isNullOrBlank()) File(docs) else File(System.getProperty("user.home") ?: ".", "Documents")
        return File(base, "Holder Sfera")
    }

    fun ensure(): File {
        val root = root()
        listOf("", "database", "sessions", "exports", "imports", "backups", "logs", "tmp", "avatars", "uploads", "custom_bg")
            .forEach { File(root, it).mkdirs() }
        return root
    }

    fun customBgDir(): File = File(ensure(), "custom_bg").also { it.mkdirs() }
}

/** Системные диалоги выбора файлов: видны все диски и подключённые адаптеры. */
object Dialogs {
    private fun choose(title: String, mode: Int, suggested: File?, extensions: List<String>?, dirsOnly: Boolean = false): File? {
        var result: File? = null
        val body = Runnable {
            val chooser = JFileChooser(suggested?.parentFile ?: File(System.getProperty("user.home") ?: "."))
            chooser.dialogTitle = title
            chooser.isAcceptAllFileFilterUsed = extensions.isNullOrEmpty()
            if (dirsOnly) {
                chooser.fileSelectionMode = JFileChooser.DIRECTORIES_ONLY
            }
            if (!extensions.isNullOrEmpty()) {
                chooser.fileFilter = FileNameExtensionFilter(
                    extensions.joinToString(", ") { "*.$it" },
                    *extensions.toTypedArray(),
                )
            }
            if (suggested != null) chooser.selectedFile = suggested
            val code = if (mode == JFileChooser.SAVE_DIALOG) chooser.showSaveDialog(null) else chooser.showOpenDialog(null)
            if (code == JFileChooser.APPROVE_OPTION) result = chooser.selectedFile
        }
        if (SwingUtilities.isEventDispatchThread()) body.run() else SwingUtilities.invokeAndWait(body)
        return result
    }

    fun openFile(title: String = "Выбрать файл", extensions: List<String>? = null): File? =
        choose(title, JFileChooser.OPEN_DIALOG, null, extensions)

    fun openDir(title: String = "Выбрать папку"): File? = choose(title, JFileChooser.OPEN_DIALOG, null, null, dirsOnly = true)

    fun saveFile(title: String = "Сохранить файл", name: String, extensions: List<String>? = null): File? {
        val dir = File(Storage.ensure(), "exports")
        return choose(title, JFileChooser.SAVE_DIALOG, File(dir, name), extensions)
    }
}
