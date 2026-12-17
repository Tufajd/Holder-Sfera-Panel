package com.tufajd.holdersfera

import com.sun.jna.Callback
import com.sun.jna.Library
import com.sun.jna.Native
import com.sun.jna.Pointer
import com.sun.jna.ptr.IntByReference

/**
 * Оформление системного окна Windows: тёмный заголовок (под тему приложения) и
 * скруглённые углы с Mica на Windows 11. На Windows 10 атрибуты 33/35/38
 * отсутствуют — вызовы просто возвращают ошибку, окно остаётся обычным.
 */
object WindowChrome {
    private const val DWMWA_USE_IMMERSIVE_DARK_MODE = 20
    private const val DWMWA_WINDOW_CORNER_PREFERENCE = 33
    private const val DWMWA_CAPTION_COLOR = 35
    private const val DWMWA_SYSTEMBACKDROP_TYPE = 38

    private const val WM_NCACTIVATE = 0x0086
    private const val SWP_NOSIZE = 0x0001
    private const val SWP_NOMOVE = 0x0002
    private const val SWP_NOZORDER = 0x0004
    private const val SWP_FRAMECHANGED = 0x0020
    private const val RDW_FRAME = 0x0400
    private const val RDW_INVALIDATE = 0x0001
    private const val RDW_ALLCHILDREN = 0x0080

    private val dwmapi by lazy { Native.load("dwmapi", Dwm::class.java) }
    private val user32 by lazy { Native.load("user32", User32::class.java) }

    private interface Dwm : Library {
        fun DwmSetWindowAttribute(hwnd: Pointer, attr: Int, value: Pointer, size: Int): Int
    }

    private interface EnumWindowsProc : Callback {
        fun invoke(hwnd: Pointer, lParam: Pointer?): Boolean
    }

    private interface User32 : Library {
        fun EnumWindows(cb: EnumWindowsProc, lParam: Pointer?): Boolean
        fun GetWindowThreadProcessId(hwnd: Pointer, pid: IntByReference): Int
        fun GetWindowTextW(hwnd: Pointer, buf: CharArray, max: Int): Int
        fun SendMessageW(hwnd: Pointer, msg: Int, wParam: Long, lParam: Long): Long
        fun SetWindowPos(hwnd: Pointer, after: Pointer?, x: Int, y: Int, cx: Int, cy: Int, flags: Int): Boolean
        fun RedrawWindow(hwnd: Pointer, rect: Pointer?, region: Pointer?, flags: Int): Boolean
    }

    /**
     * FindWindow не находит окно Compose/AWT, поэтому обходим окна своего процесса.
     * Заголовок меняется («— загрузка» → «Holder Sfera»), сверяем по префиксу.
     */
    private fun findWindow(prefix: String): Pointer? {
        val pid = ProcessHandle.current().pid().toInt()
        var found: Pointer? = null
        val cb = object : EnumWindowsProc {
            override fun invoke(hwnd: Pointer, lParam: Pointer?): Boolean {
                val ref = IntByReference(-1)
                user32.GetWindowThreadProcessId(hwnd, ref)
                if (ref.value == pid) {
                    val buf = CharArray(256)
                    val n = user32.GetWindowTextW(hwnd, buf, buf.size)
                    if (n > 0 && String(buf, 0, n).startsWith(prefix)) {
                        found = hwnd
                        return false
                    }
                }
                return true
            }
        }
        runCatching { user32.EnumWindows(cb, null) }
        return found
    }

    /**
     * @param caption цвет заголовка (0xRRGGBB). На Windows 10 игнорируется.
     * @return true, если окно найдено и атрибуты применены.
     */
    fun apply(title: String, dark: Boolean, caption: Int?): Boolean {
        val h = findWindow(title) ?: return false
        setInt(h, DWMWA_USE_IMMERSIVE_DARK_MODE, if (dark) 1 else 0)
        setInt(h, DWMWA_WINDOW_CORNER_PREFERENCE, 2)
        if (caption != null) setInt(h, DWMWA_CAPTION_COLOR, caption)
        // Mica: 2 = Mica. Окно рисует свой фон, поэтому просто убираем шов.
        setInt(h, DWMWA_SYSTEMBACKDROP_TYPE, 2)
        repaintFrame(h)
        return true
    }

    /** Без этого Windows применяет тёмный заголовок только после перетаскивания окна. */
    private fun repaintFrame(hwnd: Pointer) = runCatching {
        user32.SetWindowPos(hwnd, null, 0, 0, 0, 0, SWP_NOSIZE or SWP_NOMOVE or SWP_NOZORDER or SWP_FRAMECHANGED)
        user32.SendMessageW(hwnd, WM_NCACTIVATE, 1L, 0L)
        user32.RedrawWindow(hwnd, null, null, RDW_FRAME or RDW_INVALIDATE or RDW_ALLCHILDREN)
    }.isSuccess

    private fun setInt(hwnd: Pointer, attr: Int, value: Int): Boolean = runCatching {
        val ref = IntByReference(value)
        dwmapi.DwmSetWindowAttribute(hwnd, attr, ref.pointer, 4) == 0
    }.getOrDefault(false)
}
