package com.tufajd.holdersfera

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import java.io.File
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

private fun rand(i: Int, salt: Int = 0): Float {
    var x = i * 374761393 + salt * 668265263 + 1274126177
    x = (x xor (x ushr 13)) * 1274126177
    x = x xor (x ushr 16)
    return ((x and 0x7fffffff).toFloat() / 2147483647f).coerceIn(0f, 1f)
}

private fun DrawScope.softGlow(cx: Float, cy: Float, radius: Float, color: Color, alpha: Float) {
    if (alpha <= 0.001f || radius <= 1f) return
    val brush = Brush.radialGradient(
        colors = listOf(color.copy(alpha = alpha.coerceIn(0f, 1f)), Color.Transparent),
        center = Offset(cx, cy),
        radius = radius,
    )
    drawRect(brush = brush, topLeft = Offset(cx - radius, cy - radius), size = Size(radius * 2f, radius * 2f))
}

private fun DrawScope.staticGlows(palette: Palette, w: Float, h: Float) {
    val accent = palette.accent
    val g = palette.glow
    if (g <= 0.001f) return
    val r = max(w, h) * 0.62f
    softGlow(w * 0.12f, -h * 0.05f, r, accent, g)
    softGlow(w * 0.94f, h * 0.04f, r * 0.9f, accent, g * 0.55f)
    softGlow(w * 0.5f, h * 1.08f, r * 1.15f, accent, g * 0.65f)
}

private fun DrawScope.drawStars(palette: Palette, w: Float, h: Float, t: Float, strength: Float, count: Int = 70, drift: Float = 1f) {
    val dp = density
    for (i in 0 until count) {
        val depth = 0.35f + rand(i, 4) * 0.65f
        val x = rand(i, 1) * w
        val y = (rand(i, 2) * h + t * (5f + depth * 14f) * drift) % h
        val tw = 0.45f + 0.55f * (0.5f + 0.5f * sin(t * (0.8f + rand(i, 3) * 2.2f) + i * 1.7f))
        val color = when (i % 5) {
            0 -> palette.fxA
            1 -> palette.fxB
            2 -> palette.fxC
            else -> Color.White
        }
        drawCircle(
            color = color.copy(alpha = (0.25f + 0.6f * depth) * tw * strength),
            radius = (0.7f + depth * 1.6f) * dp,
            center = Offset(x, y),
        )
    }
}

private fun DrawScope.drawEffect(effect: String, p: Palette, w: Float, h: Float, t: Float, s: Float, speed: Float) {
    val dp = density
    val tt = t * speed
    val m = max(w, h)
    when (effect) {
        "aurora" -> {
            softGlow(w * 0.12f + sin(tt * 0.16f) * w * 0.09f, h * 0.04f + cos(tt * 0.11f) * h * 0.06f, m * 0.66f, p.fxA, 0.44f * s)
            softGlow(w * 0.95f + cos(tt * 0.13f) * w * 0.09f, h * 0.14f + sin(tt * 0.17f) * h * 0.07f, m * 0.56f, p.fxB, 0.38f * s)
            softGlow(w * 0.52f + sin(tt * 0.10f) * w * 0.12f, h * 1.04f, m * 0.78f, p.fxC, 0.36f * s)
        }
        "waves" -> {
            val colors = listOf(p.fxA, p.fxB, p.fxC)
            for (k in 0..2) {
                val color = colors[k]
                val baseY = h * (0.76f + k * 0.075f)
                val amp = h * (0.034f + k * 0.008f)
                val path = Path()
                path.moveTo(0f, h + 2f)
                var x = 0f
                val step = w / 56f
                while (x <= w + step) {
                    val y = baseY + sin(x / w * (5.2f + k * 1.3f) + tt * (0.75f + k * 0.28f) + k * 1.7f) * amp
                    path.lineTo(x, y)
                    x += step
                }
                path.lineTo(w, h + 2f)
                path.close()
                drawPath(
                    path = path,
                    brush = Brush.verticalGradient(
                        colors = listOf(color.copy(alpha = 0.34f * s), color.copy(alpha = 0.03f)),
                        startY = baseY - amp, endY = h,
                    ),
                )
            }
        }
        "stars" -> drawStars(p, w, h, tt, s, count = 90)
        "grid" -> {
            val cell = 56f * dp
            val scroll = (tt * 26f * dp) % cell
            val line = p.fxA.copy(alpha = 0.28f * s)
            var x = 0f
            while (x <= w) {
                drawLine(line, Offset(x, 0f), Offset(x, h), strokeWidth = 1f * dp)
                x += cell
            }
            var y = scroll - cell
            while (y <= h) {
                val fade = (y / h).coerceIn(0f, 1f)
                drawLine(p.fxA.copy(alpha = (0.10f + 0.24f * fade) * s), Offset(0f, y), Offset(w, y), strokeWidth = 1f * dp)
                y += cell
            }
            val pulse = 0.50f + 0.50f * sin(tt * 0.9f)
            softGlow(w * 0.5f, h * 1.02f, w * 0.95f, p.fxB, (0.22f + 0.18f * pulse) * s)
        }
        "embers" -> {
            val colors = listOf(p.fxA, p.fxB, p.fxC, Color.White)
            for (i in 0 until 58) {
                val speedY = 26f + rand(i, 2) * 58f
                val baseX = rand(i, 1) * w
                val y = h + 30f - ((tt * speedY * dp + rand(i, 3) * (h + 80f)) % (h + 90f))
                val x = baseX + sin(tt * (0.5f + rand(i, 4)) + i) * 28f * dp
                val flicker = 0.45f + 0.55f * abs(sin(tt * (1.2f + rand(i, 5) * 1.8f) + i * 0.7f))
                val color = colors[i % colors.size]
                val r = (1.1f + rand(i, 6) * 2.4f) * dp
                drawCircle(color.copy(alpha = 0.75f * flicker * s), r, Offset(x, y))
                drawCircle(color.copy(alpha = 0.16f * flicker * s), r * 3.2f, Offset(x, y))
            }
        }
        "rain" -> {
            val count = 95
            for (i in 0 until count) {
                val depth = 0.3f + rand(i, 2) * 0.7f
                val speedY = (520f + depth * 620f) * dp
                val x0 = rand(i, 1) * (w + 120f * dp) - 60f * dp
                val y = ((rand(i, 3) * (h + 80f) + tt * speedY) % (h + 80f)) - 40f
                val drift = y * 0.20f
                val x = (x0 + drift) % (w + 80f) - 40f
                val len = (14f + depth * 18f) * dp
                drawLine(
                    color = p.fxA.copy(alpha = (0.12f + depth * 0.28f) * s),
                    start = Offset(x, y),
                    end = Offset(x + len * 0.20f, y + len),
                    strokeWidth = (0.8f + depth * 0.9f) * dp,
                )
            }
        }
        "snow" -> {
            for (i in 0 until 80) {
                val depth = 0.3f + rand(i, 2) * 0.7f
                val y = ((rand(i, 3) * (h + 40f) + tt * (22f + depth * 46f) * dp) % (h + 40f)) - 20f
                val x = (rand(i, 1) * w + sin(tt * (0.5f + rand(i, 4)) + i) * 26f * dp + w) % w
                val r = (1.2f + depth * 2.4f) * dp
                drawCircle(Color.White.copy(alpha = (0.35f + depth * 0.5f) * s), r, Offset(x, y))
            }
        }
        "matrix" -> {
            val cell = 16f * dp
            val cols = (w / cell).toInt() + 1
            for (i in 0 until cols) {
                val rs = 46f * dp + rand(i, 1) * 90f * dp
                val span = h + 260f * dp
                val head = ((tt * rs + rand(i, 2) * span) % span) - 110f * dp
                val length = 8 + (rand(i, 3) * 12f).toInt()
                val x = i * cell + cell * 0.35f
                for (k in 0 until length) {
                    val y = head - k * cell
                    if (y < -cell || y > h + cell) continue
                    val fade = 1f - k.toFloat() / length
                    val color = if (k == 0) Color.White.copy(alpha = 0.85f * s) else if (k % 3 == 0) p.fxB else p.fxA
                    drawRoundRect(
                        color = color.copy(alpha = (0.10f + 0.62f * fade) * s),
                        topLeft = Offset(x, y),
                        size = Size(2.2f * dp, cell * 0.52f),
                        cornerRadius = androidx.compose.ui.geometry.CornerRadius(1.2f * dp),
                    )
                }
            }
            softGlow(w * 0.5f, h * 1.05f, w * 0.9f, p.fxA, 0.12f * s)
        }
        "sakura" -> {
            val colors = listOf(p.fxA, p.fxB, p.fxC)
            for (i in 0 until 40) {
                val depth = 0.35f + rand(i, 2) * 0.65f
                val y = ((rand(i, 3) * (h + 60f) + tt * (26f + depth * 46f) * dp) % (h + 60f)) - 30f
                val x = (rand(i, 1) * w + sin(tt * (0.4f + rand(i, 4) * 0.5f) + i) * 50f * dp + w * 2) % w
                val angle = tt * (24f + rand(i, 5) * 40f) + i * 37f
                val sz = (5f + depth * 6f) * dp
                val color = colors[i % colors.size].copy(alpha = (0.35f + depth * 0.4f) * s)
                rotate(degrees = angle, pivot = Offset(x, y)) {
                    drawOval(
                        color = color,
                        topLeft = Offset(x - sz * 0.8f, y - sz * 0.45f),
                        size = Size(sz * 1.6f, sz * 0.9f),
                    )
                }
            }
        }
        "fireflies" -> {
            for (i in 0 until 30) {
                val x = (rand(i, 1) * w + sin(tt * (0.18f + rand(i, 3) * 0.2f) + i) * 60f * dp + w) % w
                val y = (rand(i, 2) * h + cos(tt * (0.16f + rand(i, 4) * 0.2f) + i * 1.3f) * 70f * dp + h) % h
                val pulse = 0.35f + 0.65f * (0.5f + 0.5f * sin(tt * (0.7f + rand(i, 5) * 1.1f) + i * 2.1f))
                val color = if (i % 3 == 0) p.fxB else p.fxA
                softGlow(x, y, (26f + rand(i, 6) * 26f) * dp, color, 0.34f * pulse * s)
                drawCircle(color.copy(alpha = 0.85f * pulse * s), 1.8f * dp, Offset(x, y))
            }
        }
        "meteor" -> {
            drawStars(p, w, h, tt, s, count = 46)
            for (i in 0 until 6) {
                val cycle = (tt * (0.16f + rand(i, 1) * 0.10f) + rand(i, 2)) % 1f
                if (cycle > 0.22f) continue
                val prog = cycle / 0.22f
                val sx = (0.15f + rand(i, 3) * 0.8f) * w
                val sy = (0.05f + rand(i, 4) * 0.35f) * h
                val travel = m * 0.45f
                val hx = sx - travel * prog * 0.75f
                val hy = sy + travel * prog
                val tail = m * 0.16f
                val alpha = sin(prog * PI).toFloat().coerceIn(0f, 1f) * 0.8f * s
                drawLine(
                    brush = Brush.linearGradient(
                        colors = listOf(Color.White.copy(alpha = alpha), p.fxA.copy(alpha = 0f)),
                        start = Offset(hx, hy), end = Offset(hx + tail * 0.75f, hy - tail),
                    ),
                    start = Offset(hx, hy), end = Offset(hx + tail * 0.75f, hy - tail),
                    strokeWidth = 2f * dp,
                )
                drawCircle(Color.White.copy(alpha = alpha), 2.2f * dp, Offset(hx, hy))
            }
        }
        "bubbles" -> {
            for (i in 0 until 30) {
                val depth = 0.3f + rand(i, 2) * 0.7f
                val y = h + 40f * dp - ((tt * (28f + depth * 46f) * dp + rand(i, 3) * (h + 80f)) % (h + 100f))
                val x = (rand(i, 1) * w + sin(tt * (0.5f + rand(i, 4)) + i) * 22f * dp + w) % w
                val r = (5f + depth * 20f) * dp
                drawCircle(
                    color = p.fxA.copy(alpha = (0.14f + 0.14f * depth) * s),
                    radius = r, center = Offset(x, y), style = Stroke(width = 1.4f * dp),
                )
            }
        }
        "nebula" -> {
            softGlow(w * 0.22f + sin(tt * 0.07f) * w * 0.08f, h * 0.20f + cos(tt * 0.06f) * h * 0.07f, m * 0.56f, p.fxA, 0.42f * s)
            softGlow(w * 0.80f + cos(tt * 0.08f) * w * 0.08f, h * 0.34f + sin(tt * 0.07f) * h * 0.08f, m * 0.50f, p.fxB, 0.36f * s)
            softGlow(w * 0.48f + sin(tt * 0.05f) * w * 0.10f, h * 0.98f, m * 0.70f, p.fxC, 0.34f * s)
            drawStars(p, w, h, tt, s * 0.9f, count = 74, drift = 0.35f)
        }
    }
}

private fun DrawScope.drawFitted(bmp: ImageBitmap, fit: String) {
    val iw = bmp.width
    val ih = bmp.height
    if (iw <= 0 || ih <= 0) return
    val w = size.width
    val h = size.height
    when (fit) {
        "scaled" -> {
            val sc = min(w / iw, h / ih)
            val dw = (iw * sc).roundToInt()
            val dh = (ih * sc).roundToInt()
            drawImage(bmp, dstOffset = IntOffset(((w - dw) / 2f).roundToInt(), ((h - dh) / 2f).roundToInt()), dstSize = IntSize(dw, dh), filterQuality = FilterQuality.Medium)
        }
        "stretched" -> drawImage(bmp, dstOffset = IntOffset.Zero, dstSize = IntSize(w.roundToInt(), h.roundToInt()), filterQuality = FilterQuality.Medium)
        "centered" -> drawImage(bmp, dstOffset = IntOffset(((w - iw) / 2f).roundToInt(), ((h - ih) / 2f).roundToInt()), filterQuality = FilterQuality.Medium)
        "wallpaper" -> {
            var y = 0
            while (y < h) {
                var x = 0
                while (x < w) {
                    drawImage(bmp, dstOffset = IntOffset(x, y))
                    x += iw
                }
                y += ih
            }
        }
        else -> {
            val sc = max(w / iw, h / ih)
            val srcW = min(iw.toFloat(), w / sc).toInt().coerceAtLeast(1)
            val srcH = min(ih.toFloat(), h / sc).toInt().coerceAtLeast(1)
            val srcX = ((iw - srcW) / 2f).roundToInt()
            val srcY = ((ih - srcH) / 2f).roundToInt()
            drawImage(
                image = bmp,
                srcOffset = IntOffset(srcX, srcY), srcSize = IntSize(srcW, srcH),
                dstOffset = IntOffset.Zero, dstSize = IntSize(w.roundToInt(), h.roundToInt()),
                filterQuality = FilterQuality.Medium,
            )
        }
    }
}

/** Декодировать фон с понижением размера: огромное фото не съедает десятки МБ RAM. */
private fun decodeBackground(file: File, fit: String, maxSide: Int): ImageBitmap? {
    if (!file.isFile) return null
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(file.absolutePath, bounds)
    val w = bounds.outWidth
    val h = bounds.outHeight
    if (w <= 0 || h <= 0) return null
    val longest = max(w, h)
    // «По центру» и «Мозаика» рисуют картинку 1:1: маленькие не трогаем, огромные ограничиваем.
    val target = min(maxSide, 2048)
    var sample = 1
    while (longest / (sample * 2) >= target) sample *= 2
    val opts = BitmapFactory.Options().apply { inSampleSize = sample }
    return BitmapFactory.decodeFile(file.absolutePath, opts)?.asImageBitmap()
}

@Composable
fun BackgroundLayer(palette: Palette, ui: HolderUi, modifier: Modifier = Modifier) {
    val effect = palette.effect
    val animated = effect != "none" && !ui.lite
    val strength = if (palette.id == "custom") palette.strength else 0.72f
    val speed = if (palette.id == "custom") palette.speed else 1f
    val focused = LocalAppFocused.current
    // Вне фокуса (свёрнуто, экран погашен, окно не активно) анимация темы идёт на 1 fps.
    val fps = if (focused) ui.fps.coerceIn(HolderUi.MIN_FPS, HolderUi.MAX_FPS) else 1

    val cfg = LocalConfiguration.current
    val density = LocalDensity.current
    val maxSide = max(cfg.screenWidthDp, cfg.screenHeightDp) * density.density
    val bitmap by produceState<ImageBitmap?>(initialValue = null, palette.imagePath, palette.imageFit, maxSide.toInt() / 64) {
        value = if (palette.imagePath.isNotBlank()) {
            runCatching { decodeBackground(File(palette.imagePath), palette.imageFit, maxSide.toInt()) }.getOrNull()
        } else null
    }
    var time by remember { mutableFloatStateOf(0f) }
    val startRef = remember { longArrayOf(0L) }
    LaunchedEffect(effect, ui.lite, palette.id, fps) {
        if (!animated) return@LaunchedEffect
        if (fps <= 30) {
            // Низкий fps (включая 1 fps вне фокуса): обновляем время по таймеру, не дёргая vsync каждый кадр.
            val frameMs = (1000L / fps).coerceAtLeast(1L)
            val baseTime = time
            val baseNs = System.nanoTime()
            while (isActive) {
                time = baseTime + (System.nanoTime() - baseNs) / 1_000_000_000f
                delay(frameMs)
            }
            return@LaunchedEffect
        }
        if (startRef[0] == 0L) startRef[0] = withFrameNanos { it }
        val start = startRef[0]
        val targetNs = 1_000_000_000L / fps
        var nextDue = start
        while (isActive) {
            val now = withFrameNanos { it }
            if (now >= nextDue) {
                time = (now - start) / 1_000_000_000f
                nextDue = now + targetNs
            }
        }
    }
    Canvas(
        modifier.fillMaxSize().then(
            // Размытие поверх анимированного фона пересчитывается каждый кадр — дорого; только статичный фон.
            if (!animated && ui.matte.blur > 0 && !ui.lite && android.os.Build.VERSION.SDK_INT >= 31) {
                Modifier.blur((ui.matte.blur.coerceIn(0, 24) * 0.7f).dp)
            } else Modifier,
        ),
    ) {
        val w = size.width
        val h = size.height
        val bmp = bitmap
        if (bmp != null) {
            drawFitted(bmp, palette.imageFit)
        } else if (!palette.animated || palette.id == "custom") {
            staticGlows(palette, w, h)
        } else {
            // у анимированных тем лёгкое свечение снизу добавляет глубину
            softGlow(w * 0.5f, h * 1.05f, max(w, h) * 0.8f, palette.accent, 0.08f)
        }
        if (effect != "none") {
            val t = if (ui.lite) 0f else time
            drawEffect(effect, palette, w, h, t, strength, speed)
        }
    }
}
