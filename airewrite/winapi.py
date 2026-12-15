"""Windows plumbing: read the selection, paste the result, restore the clipboard.

Why this is faster / more reliable than the original script:
  * Instead of `sleep(0.05)` after Ctrl+C we watch GetClipboardSequenceNumber and continue the
    instant the clipboard changes (usually 5-20 ms).
  * We wait for the physical hotkey release *and* mask Alt/Win so the target app doesn't pop its menu.
  * The user's previous clipboard text is restored afterwards, and our temporary text is hidden from
    Windows clipboard history / cloud clipboard.
  * Terminals get Ctrl+Insert / Shift+Insert, because Ctrl+C there means "interrupt the program".
"""
from __future__ import annotations

import logging
import sys
import threading
import time

IS_WINDOWS = sys.platform == "win32"
log = logging.getLogger(__name__)

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]

    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    KEYEVENTF_KEYUP, INPUT_KEYBOARD = 0x0002, 1
    VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
    VK_C, VK_V, VK_INSERT, VK_MASK = 0x43, 0x56, 0x2D, 0xE8  # 0xE8 = unassigned key, used to mask Alt/Win taps
    _MODIFIERS = (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)
    _TERMINAL_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "VirtualConsoleClass"}

    def _key(vk: int, up: bool = False) -> INPUT:
        i = INPUT(type=INPUT_KEYBOARD)
        i.ki = KEYBDINPUT(wVk=vk, wScan=user32.MapVirtualKeyW(vk, 0), dwFlags=KEYEVENTF_KEYUP if up else 0,
                          time=0, dwExtraInfo=0)
        return i

    def send_keys(*events: tuple[int, bool]) -> None:
        """events: (virtual_key, is_key_up)"""
        arr = (INPUT * len(events))(*[_key(vk, up) for vk, up in events])
        sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
        if sent != len(events):
            log.warning("SendInput sent %s/%s events (target window may be elevated)", sent, len(events))

    def _combo(mod: int, key: int) -> None:
        send_keys((mod, False), (key, False), (key, True), (mod, True))

    # ---- clipboard ---------------------------------------------------------
    def _open_clipboard(retries: int = 12) -> bool:
        for _ in range(retries):
            if user32.OpenClipboard(None):
                return True
            time.sleep(0.01)
        return False

    def get_clipboard_text() -> str | None:
        if not _open_clipboard():
            return None
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return None
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return None
            p = kernel32.GlobalLock(h)
            if not p:
                return None
            try:
                return ctypes.wstring_at(p)
            finally:
                kernel32.GlobalUnlock(h)
        finally:
            user32.CloseClipboard()

    def _put(fmt: int, data: bytes) -> bool:
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            return False
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(fmt, h):
            kernel32.GlobalFree(h)
            return False
        return True

    def set_clipboard_text(text: str, hide_from_history: bool = True) -> bool:
        if not _open_clipboard():
            return False
        try:
            user32.EmptyClipboard()
            ok = _put(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
            if hide_from_history:  # keep our temporary text out of Win+V history and cloud clipboard
                for name in ("ExcludeClipboardContentFromMonitorProcessing",):
                    _put(user32.RegisterClipboardFormatW(name), b"\x01\x00\x00\x00")
                for name in ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
                    _put(user32.RegisterClipboardFormatW(name), b"\x00\x00\x00\x00")
            return ok
        finally:
            user32.CloseClipboard()

    def clipboard_seq() -> int:
        return int(user32.GetClipboardSequenceNumber())

    def foreground_window() -> int:
        return int(user32.GetForegroundWindow() or 0)

    def foreground_class() -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(user32.GetForegroundWindow(), buf, 256)
        return buf.value

    def set_noactivate(hwnd: int) -> None:
        """Make a Qt window never take keyboard focus (so the toast can't steal the selection)."""
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
        get = user32.GetWindowLongPtrW
        setw = user32.SetWindowLongPtrW
        get.restype = ctypes.c_ssize_t
        get.argtypes = [wintypes.HWND, ctypes.c_int]
        setw.restype = ctypes.c_ssize_t
        setw.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        setw(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)

    def set_app_id(app_id: str) -> None:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception:
            pass

    class WinIO:
        """The engine's window into Windows. (Tests replace this with a fake.)"""

        def __init__(self, restore_clipboard: bool = True):
            self.restore_clipboard = restore_clipboard
            self._saved: str | None = None

        def foreground(self) -> int:
            return foreground_window()

        # -- keys ----------------------------------------------------------
        def _wait_hotkey_release(self, timeout: float = 1.5) -> None:
            down = lambda vk: bool(user32.GetAsyncKeyState(vk) & 0x8000)
            if down(VK_MENU) or down(VK_LWIN) or down(VK_RWIN):
                send_keys((VK_MASK, False), (VK_MASK, True))  # stops Alt/Win-tap from opening menus / Start
            end = time.perf_counter() + timeout
            while time.perf_counter() < end and any(down(vk) for vk in _MODIFIERS):
                time.sleep(0.004)
            for vk in _MODIFIERS:  # still "down"? force-release so Ctrl+C isn't turned into Ctrl+Alt+C
                if down(vk):
                    send_keys((vk, True))

        def copy_selection(self) -> str | None:
            self._wait_hotkey_release()
            self._saved = get_clipboard_text()
            seq = clipboard_seq()
            if foreground_class() in _TERMINAL_CLASSES:
                _combo(VK_CONTROL, VK_INSERT)
            else:
                _combo(VK_CONTROL, VK_C)
            end = time.perf_counter() + 0.6
            while time.perf_counter() < end:
                if clipboard_seq() != seq:
                    break
                time.sleep(0.005)
            else:
                return None  # nothing was copied -> nothing selected
            end = time.perf_counter() + 0.25  # some apps clear the clipboard first, then fill it
            while time.perf_counter() < end:
                text = get_clipboard_text()
                if text:
                    return text
                time.sleep(0.01)
            return None

        def paste(self, text: str) -> None:
            set_clipboard_text(text)
            my_seq = clipboard_seq()
            if foreground_class() in _TERMINAL_CLASSES:
                _combo(0x10, VK_INSERT)  # Shift+Insert
            else:
                _combo(VK_CONTROL, VK_V)
            saved = self._saved
            if self.restore_clipboard and saved is not None:
                def _restore():
                    if clipboard_seq() == my_seq:  # nobody copied something new in the meantime
                        set_clipboard_text(saved)
                threading.Timer(0.4, _restore).start()

        def restore(self) -> None:
            if self.restore_clipboard and self._saved is not None:
                set_clipboard_text(self._saved)

        def set_clipboard(self, text: str) -> None:
            set_clipboard_text(text, hide_from_history=False)
else:  # pragma: no cover
    WinIO = None  # type: ignore

    def set_noactivate(hwnd: int) -> None: ...
    def set_app_id(app_id: str) -> None: ...
