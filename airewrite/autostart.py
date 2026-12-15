"""'Start with Windows' through HKCU\\...\\Run (no admin rights needed) - and it self-heals if the app moves."""
from __future__ import annotations

import sys
from pathlib import Path

from .branding import APP_ID

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    root = Path(__file__).resolve().parent.parent / "run.py"
    return f'"{pyw if pyw.exists() else exe}" "{root}" --minimized'


def is_enabled() -> bool:
    """True when our Run entry exists AND the user hasn't switched it off in Task Manager > Startup."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_ID)
    except OSError:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as k:
            data, _ = winreg.QueryValueEx(k, APP_ID)
            if data and (data[0] & 1):  # odd first byte = disabled by the user
                return False
    except OSError:
        pass
    return True


def _write_value() -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, command())


def set_enabled(enabled: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg

    if enabled:
        _write_value()
        try:  # clear a previous "disabled in Task Manager" flag
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, APP_ID)
        except OSError:
            pass
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, APP_ID)
        except OSError:
            pass


def sync(enabled: bool) -> None:
    """Called on every start: make the registry match the setting (and fix a stale path after an update/move)."""
    if sys.platform != "win32":
        return
    import winreg

    if not enabled:
        set_enabled(False)
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            current, _ = winreg.QueryValueEx(k, APP_ID)
    except OSError:
        current = None
    if current is None:
        set_enabled(True)          # first run / re-enabled
    elif current != command():
        _write_value()             # app moved or updated: fix the path, but respect a Task Manager "Disabled"
