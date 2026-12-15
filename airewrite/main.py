from __future__ import annotations

import argparse
import getpass
import logging
import logging.handlers
import sys
import threading

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from . import autostart, winapi
from .branding import APP_ID, APP_NAME, APP_USER_MODEL_ID
from .config import Config, log_dir
from .engine import Engine, Status
from .hotkeys import HotkeyManager
from .providers import PROVIDER_BY_ID, AIClient
from .ui import theme
from .ui.chooser import chooser_position, create_chooser_menu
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
    def restore(self, force=False): pass


class Controller(QObject):
    status = Signal(object)
    _chooser_hotkey_requested = Signal()
    _selection_captured = Signal(object, object, object)
    _CHOOSER_ID = "__chooser__"

    def __init__(self, app: QApplication, cfg: Config):
        super().__init__()
        self.app, self.cfg = app, cfg
        self.paused = False
        self.client = AIClient()
        self.io = winapi.WinIO(cfg["restore_clipboard"]) if winapi.IS_WINDOWS else NoopIO()
        self.engine = Engine(cfg, self.client, self.io, self.status.emit)  # emit() is thread-safe
        self.hotkeys = HotkeyManager(self._on_hotkey)
        self.toast = Toast()
        self.settings: SettingsWindow | None = None
        self._chooser_guard = threading.Lock()
        self._chooser_active = False
        self._chooser_menu = None
        self._chooser_committed = False
        self._chooser_foreground = 0
        self._capture_in_progress = False
        self._mouse_start: tuple[int, int, int] | None = None
        self._keyboard_selection_active = False
        self._keyboard_selection_foreground = 0
        self._pending_selection: tuple[QPoint, int] | None = None
        self._chooser_hotkey_requested.connect(self._capture_hotkey_selection)
        self._selection_captured.connect(self._show_chooser)
        self._selection_timer = QTimer(self, singleShot=True, timeout=self._capture_delayed_selection)
        self._mouse_timer = QTimer(self, interval=20, timeout=self._poll_selection)
        if winapi.IS_WINDOWS:
            self._mouse_timer.start()
        self.status.connect(self._on_status)
        self.tray = Tray(self)

    def _on_hotkey(self, mode_id: str) -> None:
        if mode_id == self._CHOOSER_ID:
            with self._chooser_guard:
                if self._chooser_active or self.engine.busy:
                    return
                self._chooser_active = True
            self._chooser_hotkey_requested.emit()
            return
        with self._chooser_guard:
            if self._chooser_active:
                return
            self.engine.trigger(mode_id)

    def _capture_hotkey_selection(self) -> None:
        foreground = self.io.foreground()
        if (self.paused or not self.cfg.get("chooser_enabled", True)
                or winapi.is_own_window(foreground)):
            self._finish_chooser(False)
            return
        pos = QCursor.pos()
        self._begin_chooser_capture(QPoint(pos.x(), pos.y()), foreground)

    def _poll_selection(self) -> None:
        trigger = self.cfg.get("chooser_trigger", "hotkey")
        if (self.paused or not self.cfg.get("chooser_enabled", True)
                or trigger not in ("selection", "auto_detect")
                or winapi.is_own_window(self.io.foreground()) or self._chooser_active):
            self._mouse_start = None
            self._keyboard_selection_active = False
            self._keyboard_selection_foreground = 0
            self._selection_timer.stop()
            self._pending_selection = None
            return
        foreground = self.io.foreground()
        if trigger == "auto_detect":
            if winapi.keyboard_selection_active():
                self._keyboard_selection_active = True
                self._keyboard_selection_foreground = foreground
                self._mouse_start = None
                self._selection_timer.stop()
                self._pending_selection = None
                return
            if self._keyboard_selection_active:
                self._keyboard_selection_active = False
                keyboard_foreground = self._keyboard_selection_foreground
                self._keyboard_selection_foreground = 0
                if keyboard_foreground and foreground == keyboard_foreground:
                    pos = QCursor.pos()
                    caret = winapi.selection_caret_position(foreground)
                    anchor = QPoint(*caret) if caret else QPoint(pos.x(), pos.y())
                    self._pending_selection = (anchor, foreground)
                    self._selection_timer.start(round(float(self.cfg.get("chooser_delay", 0.5)) * 1000))
                return
        else:
            self._keyboard_selection_active = False
            self._keyboard_selection_foreground = 0
        x, y, down = winapi.selection_mouse_state()
        if down:
            if self._mouse_start is None:
                self._mouse_start = (x, y, self.io.foreground())
            return
        if self._mouse_start is None:
            return
        sx, sy, fg = self._mouse_start
        self._mouse_start = None
        if (x - sx) ** 2 + (y - sy) ** 2 < 64 or fg != self.io.foreground():
            return
        pos = QCursor.pos()
        self._pending_selection = (QPoint(pos.x(), pos.y()), fg)
        self._selection_timer.start(round(float(self.cfg.get("chooser_delay", 0.5)) * 1000))

    def _capture_delayed_selection(self) -> None:
        if not self._pending_selection:
            return
        anchor, fg = self._pending_selection
        self._pending_selection = None
        with self._chooser_guard:
            if self._chooser_active or self.engine.busy:
                return
            self._chooser_active = True
        self._begin_chooser_capture(anchor, fg)

    def _begin_chooser_capture(self, anchor, expected_foreground) -> None:
        if self.paused or not self.cfg.get("chooser_enabled", True):
            self._finish_chooser(False)
            return
        foreground = expected_foreground or self.io.foreground()
        if (not foreground or foreground != self.io.foreground() or winapi.is_own_window(foreground)
                or self._capture_in_progress):
            self._finish_chooser(False)
            return
        if self.cfg.get("chooser_position", "above") == "above":
            caret = winapi.selection_caret_position(foreground)
            if caret:
                anchor = QPoint(*caret)
        self._capture_in_progress = True

        def capture():
            try:
                text = self.io.copy_selection()
            except Exception:
                log.exception("chooser selection capture failed")
                text = None
            self._selection_captured.emit(foreground, text, anchor)

        threading.Thread(target=capture, name="chooser-selection", daemon=True).start()

    def _show_chooser(self, foreground, text, anchor) -> None:
        self._capture_in_progress = False
        if self.paused or winapi.is_own_window(self.io.foreground()):
            self._chooser_foreground = foreground
            self._finish_chooser(True)
            return
        if not text or not text.strip():
            log.info("chooser dismissed because no selected text was captured")
            self.toast.show_status(Status("error", "No text selected", "Select text, then open the conversion menu."),
                                   self.cfg["toast_position"])
            self._chooser_foreground = foreground
            self._finish_chooser(True)
            return
        if foreground != self.io.foreground():
            log.info("chooser dismissed because the foreground window changed during selection capture")
            self._chooser_foreground = 0
            self._finish_chooser(True)
            return
        modes = self.cfg["modes"]
        menu = create_chooser_menu(modes, self.cfg["target_language"],
                                   bool(self.cfg.get("chooser_show_hotkeys", True)))
        if not menu.actions():
            self._finish_chooser(True)
            return
        self._chooser_menu = menu
        self._chooser_foreground = foreground
        self._chooser_committed = False
        menu.setParent(None)
        for action in menu.actions():
            action.triggered.connect(lambda _checked=False, a=action: self._choose_mode(a, text, foreground))
        menu.aboutToHide.connect(self._chooser_menu_closed)
        point = chooser_position(menu, anchor, self.cfg.get("chooser_position", "above"))
        menu.popup(point)

    def _choose_mode(self, action, text: str, foreground: int) -> None:
        self._chooser_committed = True
        mode_id = action.data()
        if self._chooser_menu:
            self._chooser_menu.hide()
        activate = getattr(self.io, "activate", None)
        if activate:
            activate(foreground)
        self._chooser_foreground = 0
        if not self.engine.trigger_selected(mode_id, text, foreground):
            self.io.restore(force=True)
        with self._chooser_guard:
            self._chooser_active = False
        self._chooser_menu = None

    def _chooser_menu_closed(self) -> None:
        menu = self._chooser_menu
        if not self._chooser_committed:
            self._finish_chooser(True)
        self._chooser_menu = None
        if menu:
            QTimer.singleShot(0, lambda m=menu: m.deleteLater())

    def _finish_chooser(self, restore_clipboard: bool) -> None:
        self._capture_in_progress = False
        foreground = self._chooser_foreground
        self._chooser_foreground = 0
        if restore_clipboard:
            try:
                self.io.restore(force=True)
            except Exception:
                log.exception("chooser clipboard restore failed")
            activate = getattr(self.io, "activate", None)
            if activate and foreground:
                activate(foreground)
        with self._chooser_guard:
            self._chooser_active = False
        self._chooser_menu = None
        self._chooser_committed = False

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
        if (not self.paused and self.cfg.get("chooser_enabled", True)
                and self.cfg.get("chooser_trigger", "hotkey") == "hotkey"
                and self.cfg.get("chooser_hotkey")):
            mapping[self._CHOOSER_ID] = self.cfg["chooser_hotkey"]
        failed = self.hotkeys.apply(mapping)
        if failed:
            first = next(iter(failed.values()))
            self.toast.show_status(Status("error", "A hotkey couldn't be registered", first + " Change it in Settings > Modes & Hotkeys."),
                                   self.cfg["toast_position"])

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            if self._chooser_menu:
                self._chooser_menu.hide()
            self._selection_timer.stop()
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
        if self._chooser_menu:
            self._chooser_menu.hide()
        self._selection_timer.stop(); self._mouse_timer.stop()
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
