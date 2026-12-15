"""Global hotkeys via the Win32 RegisterHotKey API.

RegisterHotKey is what Windows itself uses for shortcuts: no keyboard hook, no admin rights, no
"stuck Alt" problems and no input lag (the old `keyboard` library installs a low-level hook that
sees every keystroke and can freeze typing if the callback is slow).
"""
from __future__ import annotations

import logging
import queue
import sys
import threading

log = logging.getLogger(__name__)

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

_NAMED = {
    "space": 0x20, "return": 0x0D, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
    "del": 0x2E, "delete": 0x2E, "ins": 0x2D, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pgup": 0x21, "pageup": 0x21, "pgdown": 0x22, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT,
         "meta": MOD_WIN, "win": MOD_WIN, "windows": MOD_WIN}


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Alt+R' -> (modifiers, virtual-key). Raises ValueError with a human message."""
    parts = [p.strip() for p in (text or "").replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ValueError("No hotkey set.")
    if text.strip().endswith("++"):
        parts.append("+")
    mods, key = 0, None
    for p in parts:
        low = p.lower()
        if low in _MODS:
            mods |= _MODS[low]
        elif key is None:
            key = p
        else:
            raise ValueError("Use only one non-modifier key (for example Alt+R).")
    if key is None:
        raise ValueError("Add a key as well (for example Alt+R).")
    if not mods:
        raise ValueError("Add at least one modifier (Alt, Ctrl, Shift or Win) so normal typing isn't blocked.")
    low = key.lower()
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
        vk = 0x70 + int(low[1:]) - 1
    elif low in _NAMED:
        vk = _NAMED[low]
    else:
        raise ValueError(f"Unsupported key '{key}'.")
    return mods, vk


def normalize_hotkey(text: str) -> str:
    """Canonical display form, e.g. 'alt + r' -> 'Alt+R'."""
    mods, _ = parse_hotkey(text)
    parts = []
    if mods & MOD_CONTROL: parts.append("Ctrl")
    if mods & MOD_ALT: parts.append("Alt")
    if mods & MOD_SHIFT: parts.append("Shift")
    if mods & MOD_WIN: parts.append("Win")
    key = [p for p in text.replace(" ", "").split("+") if p and p.lower() not in _MODS]
    k = key[-1] if key else ""
    parts.append(k.upper() if len(k) == 1 else k.capitalize() if not k.lower().startswith("f") else k.upper())
    return "+".join(parts)


class HotkeyManager:
    """Owns a background thread with its own Win32 message loop. Thread-safe `apply()`."""

    WM_APP = 0x8000
    WM_HOTKEY = 0x0312

    def __init__(self, on_trigger):
        self._on_trigger = on_trigger  # callable(mode_id)
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()
        self._cmds: "queue.Queue" = queue.Queue()
        self._ids: dict[int, str] = {}

    @property
    def available(self) -> bool:
        return sys.platform == "win32"

    def start(self) -> None:
        if not self.available or self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(3)

    def stop(self) -> None:
        if self._thread and self._tid:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT

    def apply(self, mapping: dict[str, str]) -> dict[str, str]:
        """Replace all hotkeys. mapping: mode_id -> 'Alt+R'. Returns {mode_id: error message} for failures."""
        if not self.available:
            return {}
        self.start()
        done, out = threading.Event(), {}
        self._cmds.put((mapping, done, out))
        import ctypes
        ctypes.windll.user32.PostThreadMessageW(self._tid, self.WM_APP, 0, 0)
        done.wait(3)
        return out

    # -- thread ---------------------------------------------------------
    def _run(self) -> None:  # pragma: no cover  (Windows only)
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0x400, 0x400, 0)  # force-create the message queue
        self._ready.set()
        while True:
            r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r in (0, -1):
                break
            if msg.message == self.WM_HOTKEY:
                mode_id = self._ids.get(msg.wParam)
                if mode_id:
                    try:
                        self._on_trigger(mode_id)
                    except Exception:
                        log.exception("hotkey handler failed")
            elif msg.message == self.WM_APP:
                while not self._cmds.empty():
                    mapping, done, out = self._cmds.get()
                    for hid in list(self._ids):
                        user32.UnregisterHotKey(None, hid)
                    self._ids.clear()
                    for i, (mode_id, text) in enumerate(mapping.items(), start=1):
                        try:
                            mods, vk = parse_hotkey(text)
                        except ValueError as e:
                            out[mode_id] = str(e)
                            continue
                        if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                            self._ids[i] = mode_id
                        else:
                            out[mode_id] = f"{text} is already used by another program."
                    done.set()
        for hid in list(self._ids):
            user32.UnregisterHotKey(None, hid)
