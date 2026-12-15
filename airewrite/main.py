from __future__ import annotations

import argparse
import getpass
import logging
import logging.handlers
import sys

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from . import autostart, winapi
from .branding import APP_ID, APP_NAME, APP_USER_MODEL_ID
from .config import Config, log_dir
from .engine import Engine, Status
from .hotkeys import HotkeyManager
from .providers import PROVIDER_BY_ID, AIClient
from .ui import theme
from .ui.icons import app_icon
from .ui.settings import SettingsWindow
from .ui.toast import Toast
from .ui.tray import Tray

log = logging.getLogger("airewrite")


class NoopIO:
    """Used when running the UI on a non-Windows machine (development only)."""
    restore_clipboard = True
    def foreground(self): return 0
    def copy_selection(self): return None
    def paste(self, text): pass
    def set_clipboard(self, text): pass
    def restore(self): pass


class Controller(QObject):
    status = Signal(object)

    def __init__(self, app: QApplication, cfg: Config):
        super().__init__()
        self.app, self.cfg = app, cfg
        self.paused = False
        self.client = AIClient()
        self.io = winapi.WinIO(cfg["restore_clipboard"]) if winapi.IS_WINDOWS else NoopIO()
        self.engine = Engine(cfg, self.client, self.io, self.status.emit)  # emit() is thread-safe
        self.hotkeys = HotkeyManager(self.engine.trigger)
        self.toast = Toast()
        self.settings: SettingsWindow | None = None
        self.status.connect(self._on_status)
        self.tray = Tray(self)

    # -- windows ------------------------------------------------------------
    def open_settings(self, page: str | None = None) -> None:
        if self.settings is None:
            self.settings = SettingsWindow(self)
        if page: self.settings.goto(page)
        else: self.settings.refresh_home()
        self.settings.show(); self.settings.raise_(); self.settings.activateWindow()

    # -- status -------------------------------------------------------------
    def _on_status(self, st: Status) -> None:
        if self.cfg["toast"] or st.kind == "error":
            self.toast.show_status(st, self.cfg["toast_position"])
        if st.kind in ("error", "success"):
            self.tray.setToolTip(f"{APP_NAME} - {st.text}")
            QTimer.singleShot(8000, self.tray.refresh)
        if st.kind == "error" and st.action == "open_settings" and not (self.settings and self.settings.isVisible()):
            QTimer.singleShot(900, lambda: self.open_settings("AI Provider"))

    def preview_toasts(self) -> None:
        seq = [Status("working", "Translating to English...", "Google Gemini - gemini-flash-lite"),
               Status("success", "Done", "0.6s - Ctrl+Z to undo"),
               Status("info", "Window changed - result copied", "Press Ctrl+V where you want it."),
               Status("error", "Invalid API key (or no access).", "")]
        for i, s in enumerate(seq):
            QTimer.singleShot(i * 1700, lambda s=s: self.toast.show_status(s, self.cfg["toast_position"]))

    # -- config -------------------------------------------------------------
    def apply_config(self) -> None:
        self.io.restore_clipboard = bool(self.cfg["restore_clipboard"])
        try:
            autostart.sync(bool(self.cfg["autostart"]))
        except Exception:
            log.exception("autostart sync failed")
        self._apply_hotkeys()
        self.tray.refresh()

    def _apply_hotkeys(self) -> None:
        mapping = {} if self.paused else {m["id"]: m["hotkey"] for m in self.cfg["modes"] if m.get("enabled", True) and m.get("hotkey")}
        failed = self.hotkeys.apply(mapping)
        if failed:
            first = next(iter(failed.values()))
            self.toast.show_status(Status("error", "A hotkey couldn't be registered", first + " Change it in Settings > Modes & Hotkeys."),
                                   self.cfg["toast_position"])

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._apply_hotkeys(); self.tray.refresh()
        self.toast.show_status(Status("info", "Hotkeys paused" if paused else "Hotkeys resumed"), self.cfg["toast_position"])

    def switch_provider(self, pid: str) -> None:
        self.cfg["provider"] = pid; self.cfg.save(); self.tray.refresh()
        if self.settings: self.settings.load_from_config()
        p = PROVIDER_BY_ID[pid]
        self.toast.show_status(Status("info", f"Now using {p.name}", self.cfg.provider_cfg(pid).get("model", "")), self.cfg["toast_position"])
        self.client.warm_async(self.engine.active()[1])

    def set_autostart(self, on: bool) -> None:
        self.cfg["autostart"] = bool(on); self.cfg.save(); autostart.sync(bool(on))
        if self.settings: self.settings.load_from_config()

    def quit(self) -> None:
        self.hotkeys.stop(); self.tray.hide(); self.toast.hide_now(); self.app.quit()


def _setup_logging() -> None:
    h = logging.handlers.RotatingFileHandler(log_dir() / "app.log", maxBytes=512_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])
    logging.getLogger("httpx").setLevel(logging.WARNING)  # never log URLs/keys
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    sys.excepthook = lambda t, v, tb: log.critical("unhandled", exc_info=(t, v, tb))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minimized", action="store_true", help="start in the tray without opening a window")
    args = ap.parse_args(argv)
    _setup_logging()
    winapi.set_app_id(APP_USER_MODEL_ID)

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME); app.setQuitOnLastWindowClosed(False); app.setWindowIcon(app_icon())

    # ---- single instance: a second launch just opens the first one's window
    name = f"{APP_ID}-{getpass.getuser()}"
    sock = QLocalSocket(); sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(b"show"); sock.flush(); sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer(); server.listen(name)

    cfg = Config().load()
    first_run = not cfg["first_run_done"]
    if first_run:
        cfg.import_legacy_env()
    ctl = Controller(app, cfg)
    server.newConnection.connect(lambda: (server.nextPendingConnection().readAll(), ctl.open_settings()))
    ctl.tray.show()
    ctl.apply_config()

    if first_run:
        cfg["first_run_done"] = True; cfg.save()
        ctl.open_settings("AI Provider" if not ctl.engine.is_configured() else None)
    elif not args.minimized:
        ctl.open_settings()

    def hello():
        if ctl.engine.is_configured():
            keys = "  \u00B7  ".join(f"{m['hotkey']} {m['name']}" for m in cfg["modes"] if m.get("enabled", True) and m.get("hotkey"))
            ctl.toast.show_status(Status("success", f"{APP_NAME} is running", keys), cfg["toast_position"] if cfg["toast_position"] != "cursor" else "bottom")
        else:
            ctl.toast.show_status(Status("info", "Setup needed", "Click the tray icon to add your API key."), "bottom")
        ctl.client.warm_async(ctl.engine.active()[1])
    QTimer.singleShot(600, hello)
    log.info("started v%s (minimized=%s)", __import__("airewrite").__version__, args.minimized)
    return app.exec()
