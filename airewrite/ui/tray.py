from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import autostart
from ..branding import APP_NAME, VERSION
from ..config import log_dir
from ..providers import PROVIDERS
from .icons import app_icon


class Tray(QSystemTrayIcon):
    def __init__(self, ctl):
        super().__init__(app_icon(), None)
        self.ctl = ctl
        self.menu = QMenu()
        self.setContextMenu(self.menu)
        self.menu.aboutToShow.connect(self.rebuild)
        self.activated.connect(lambda r: r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) and ctl.open_settings())
        self.rebuild()

    def refresh(self) -> None:
        eng = self.ctl.engine
        p, _, _, model = eng.active()
        self.setIcon(app_icon(paused=self.ctl.paused))
        if not eng.is_configured():
            tip = f"{APP_NAME} - setup needed (click to open)"
        elif self.ctl.paused:
            tip = f"{APP_NAME} - hotkeys paused"
        else:
            tip = f"{APP_NAME} - ready\n{p.name} \u00B7 {model}"
        self.setToolTip(tip)

    def rebuild(self) -> None:
        ctl, m = self.ctl, self.menu
        m.clear()
        eng = ctl.engine
        p, _, _, model = eng.active()
        h = m.addAction(f"{APP_NAME}  {VERSION}"); h.setEnabled(False)
        if not eng.is_configured():
            s = m.addAction("\u26A0  Setup needed - add your API key"); s.triggered.connect(lambda: ctl.open_settings("AI Provider"))
        else:
            s = m.addAction(("\u23F8  Paused" if ctl.paused else "\u25CF  Ready") + f"  \u00B7  {p.name}"); s.setEnabled(False)
        m.addSeparator()
        for mode in ctl.cfg["modes"]:
            if mode.get("enabled", True):
                a = m.addAction(f"{mode.get('hotkey', ''):<12}{mode['name']}"); a.setEnabled(False)
        m.addSeparator()
        pause = m.addAction("Resume hotkeys" if ctl.paused else "Pause hotkeys")
        pause.triggered.connect(lambda: ctl.set_paused(not ctl.paused))
        sub = m.addMenu("Switch AI provider")
        grp = QActionGroup(sub); grp.setExclusive(True)
        any_ready = False
        for pr in PROVIDERS:
            if pr.needs_key and not ctl.cfg.get_key(pr.id): continue
            if not (ctl.cfg.provider_cfg(pr.id).get("model")): continue
            a = sub.addAction(pr.name); a.setCheckable(True); a.setChecked(pr.id == p.id); grp.addAction(a); any_ready = True
            a.triggered.connect(lambda _=False, pid=pr.id: ctl.switch_provider(pid))
        if not any_ready:
            n = sub.addAction("No provider configured yet"); n.setEnabled(False)
        sub.addSeparator(); sub.addAction("Configure...").triggered.connect(lambda: ctl.open_settings("AI Provider"))
        m.addSeparator()
        m.addAction("Settings...").triggered.connect(lambda: ctl.open_settings())
        st = m.addAction("Start with Windows"); st.setCheckable(True); st.setChecked(bool(ctl.cfg["autostart"]))
        st.triggered.connect(ctl.set_autostart)
        m.addAction("Open log folder").triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir()))))
        m.addSeparator()
        m.addAction("Quit").triggered.connect(ctl.quit)
