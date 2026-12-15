from __future__ import annotations

import html
import threading
import time
import uuid

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QColor, QDesktopServices, QGuiApplication, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import autostart, prompts
from ..branding import APP_NAME, COMPANY, SUPPORT_EMAIL, VERSION, WEBSITE
from ..config import data_dir, log_dir
from ..hotkeys import normalize_hotkey, parse_hotkey
from ..providers import PROVIDER_BY_ID, PROVIDERS, AIError, suggest_fast_model
from . import theme
from .icons import app_icon

LANGUAGES = ["English", "Bengali", "Hindi", "Urdu", "Arabic", "Spanish", "French", "German", "Portuguese", "Italian",
             "Dutch", "Russian", "Ukrainian", "Polish", "Turkish", "Persian", "Chinese (Simplified)",
             "Chinese (Traditional)", "Japanese", "Korean", "Indonesian", "Malay", "Thai", "Vietnamese", "Filipino",
             "Tamil", "Swahili"]
PAGES = ["Home", "AI Provider", "Modes & Hotkeys", "General", "Try it", "About"]


def _card(accent: bool = False) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(); f.setObjectName("cardAccent" if accent else "card")
    lay = QVBoxLayout(f); lay.setContentsMargins(20, 18, 20, 18); lay.setSpacing(10)
    return f, lay


def _label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    l = QLabel(text)
    if name: l.setObjectName(name)
    l.setWordWrap(wrap)
    l.setTextInteractionFlags(Qt.TextBrowserInteraction)
    l.setOpenExternalLinks(True)
    return l


def _page(title: str, subtitle: str = "") -> tuple[QScrollArea, QVBoxLayout]:
    inner = QWidget(); inner.setObjectName("page")
    lay = QVBoxLayout(inner); lay.setContentsMargins(34, 28, 34, 28); lay.setSpacing(14)
    lay.addWidget(_label(title, "h1"))
    if subtitle: lay.addWidget(_label(subtitle, "muted"))
    sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(inner); sc.setFrameShape(QFrame.NoFrame)
    return sc, lay


def _row(*widgets, stretch_last: bool = False) -> QHBoxLayout:
    h = QHBoxLayout(); h.setSpacing(8)
    for i, w in enumerate(widgets):
        h.addWidget(w, 1 if (stretch_last and i == len(widgets) - 1) or (not stretch_last and i == 0) else 0)
    return h


class _WheelSafeComboBox(QComboBox):
    def wheelEvent(self, event) -> None:
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


class _SettingsSpinBox(QSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("focused", "false")

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._set_focus_style(True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._set_focus_style(False)

    def _set_focus_style(self, focused: bool) -> None:
        self.setProperty("focused", "true" if focused else "false")
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()


class SettingsWindow(QMainWindow):
    saved = Signal()
    _done = Signal(object, object)

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.cfg = ctl, ctl.cfg
        self.setWindowTitle(f"{APP_NAME} - Settings")
        self.setWindowIcon(app_icon())
        self.resize(940, 680); self.setMinimumSize(800, 560)
        self._loading = True
        self._dirty = False
        self._keys: dict[str, str] = {}
        self._cur_provider = self.cfg["provider"]
        self.draft = self.cfg.snapshot()
        self._done.connect(lambda cb, res: cb(res))

        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        body = QHBoxLayout(); body.setSpacing(0); outer.addLayout(body, 1)

        side = QVBoxLayout(); side.setSpacing(0)
        side_w = QWidget(); side_w.setLayout(side); side_w.setFixedWidth(210)
        brand = _label(f"\u2726  {APP_NAME}", "brand", wrap=False)
        self.nav = QListWidget(); self.nav.setObjectName("nav")
        self.nav.setFocusPolicy(Qt.NoFocus)
        for n in PAGES: self.nav.addItem(QListWidgetItem(n))
        side.addWidget(brand); side.addWidget(self.nav, 1)
        self.side_bg = QFrame(); self.side_bg.setObjectName("sideBg"); sl = QVBoxLayout(self.side_bg)
        sl.setContentsMargins(0, 0, 0, 0); sl.addWidget(side_w)
        body.addWidget(self.side_bg)

        self.stack = QStackedWidget(); body.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_home())
        self.stack.addWidget(self._build_provider())
        self.stack.addWidget(self._build_modes())
        self.stack.addWidget(self._build_general())
        self.stack.addWidget(self._build_try())
        self.stack.addWidget(self._build_about())

        foot = QFrame(); foot.setObjectName("footer")
        fl = QHBoxLayout(foot); fl.setContentsMargins(24, 12, 24, 12)
        self.dirty_lbl = _label("", "hint", wrap=False)
        self.save_btn = QPushButton("Save"); self.save_btn.setObjectName("primary"); self.save_btn.setMinimumWidth(110)
        self.revert_btn = QPushButton("Revert")
        fl.addWidget(self.dirty_lbl, 1); fl.addWidget(self.revert_btn); fl.addWidget(self.save_btn)
        outer.addWidget(foot)

        self.nav.currentRowChanged.connect(self._on_nav)
        self.save_btn.clicked.connect(self.save)
        self.revert_btn.clicked.connect(self.revert)
        self.apply_theme()
        self.nav.setCurrentRow(0)
        self.load_from_config()

    # ------------------------------------------------------------------ plumbing
    def apply_theme(self) -> None:
        self._applied_dark = theme.is_dark()
        c = theme.colors()
        self.setStyleSheet(theme.qss(c))
        pal = self.palette(); pal.setColor(QPalette.Link, QColor(c["accent"])); self.setPalette(pal)
        self.side_bg.setStyleSheet(f"QFrame#sideBg {{ background: {c['side']}; }}")

    def changeEvent(self, e):
        if e.type() in (e.Type.PaletteChange, e.Type.ThemeChange) and theme.is_dark() != getattr(self, "_applied_dark", None):
            QTimer.singleShot(0, self.apply_theme)  # only when light/dark really flipped (setStyleSheet re-fires this event)
        super().changeEvent(e)

    def _async(self, fn, cb) -> None:
        def run():
            try: res = fn()
            except Exception as ex: res = ex
            self._done.emit(cb, res)
        threading.Thread(target=run, daemon=True).start()

    def _on_nav(self, row: int) -> None:
        self.stack.setCurrentIndex(max(row, 0))
        if PAGES[max(row, 0)] == "Home": self.refresh_home()
        if PAGES[max(row, 0)] == "Try it": self._refresh_try_modes()

    def goto(self, page: str) -> None:
        self.nav.setCurrentRow(PAGES.index(page))

    def _touch(self, *_) -> None:
        if self._loading: return
        self._dirty = True
        self.dirty_lbl.setText("\u25CF Unsaved changes")
        self.save_btn.setEnabled(True)

    def _clean(self) -> None:
        self._dirty = False
        self.dirty_lbl.setText("")

    def closeEvent(self, e: QCloseEvent) -> None:
        if self._dirty:
            m = QMessageBox(self); m.setWindowTitle(APP_NAME); m.setText("You have unsaved changes.")
            m.setStandardButtons(QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            r = m.exec()
            if r == QMessageBox.Cancel: e.ignore(); return
            if r == QMessageBox.Save and not self.save(): e.ignore(); return
            if r == QMessageBox.Discard: self.revert()
        e.accept()  # the app keeps running in the tray

    # ------------------------------------------------------------------ HOME
    def _build_home(self) -> QWidget:
        sc, lay = _page("Welcome", "Select text in any app, press a hotkey, and the result replaces it - in under a second.")
        self.status_card, sl = _card(accent=True)
        self.status_title = _label("", "h2"); self.status_text = _label("", "muted")
        sl.addWidget(self.status_title); sl.addWidget(self.status_text)
        btns = QHBoxLayout(); self.setup_btn = QPushButton("Set up AI provider"); self.setup_btn.setObjectName("primary")
        self.pause_btn = QPushButton("Pause hotkeys")
        btns.addWidget(self.setup_btn); btns.addWidget(self.pause_btn); btns.addStretch(1); sl.addLayout(btns)
        lay.addWidget(self.status_card)
        self.hk_card, self.hk_lay = _card()
        lay.addWidget(self.hk_card)
        tip, tl = _card()
        tl.addWidget(_label("How it works", "h2"))
        tl.addWidget(_label("1. Select some text in any program (Word, Chrome, WhatsApp, VS Code ...).<br>"
                            "2. Press the hotkey of the mode you want.<br>"
                            "3. The selection is replaced with the result. Press <b>Ctrl+Z</b> to undo.<br><br>"
                            "Your clipboard is restored automatically afterwards.", "muted"))
        lay.addWidget(tip); lay.addStretch(1)
        self.setup_btn.clicked.connect(lambda: self.goto("AI Provider"))
        self.pause_btn.clicked.connect(self._toggle_pause)
        return sc

    def _toggle_pause(self) -> None:
        self.ctl.set_paused(not self.ctl.paused); self.refresh_home()

    def refresh_home(self) -> None:
        eng = self.ctl.engine
        p, base, key, model = eng.active()
        c = theme.colors()
        if eng.is_configured():
            if self.ctl.paused:
                self.status_title.setText(f"<span style='color:{c['warn']}'>\u25CF</span>  Hotkeys are paused")
                self.status_text.setText("Press \u201cResume hotkeys\u201d to start rewriting again.")
            else:
                self.status_title.setText(f"<span style='color:{c['ok']}'>\u25CF</span>  Ready")
                self.status_text.setText(f"Using <b>{html.escape(p.name)}</b> \u00B7 {html.escape(model)}")
            self.setup_btn.setText("Change AI provider"); self.setup_btn.setObjectName("")
        else:
            self.status_title.setText(f"<span style='color:{c['warn']}'>\u25CF</span>  Setup needed")
            self.status_text.setText("Add an API key to start. It takes about 30 seconds.")
            self.setup_btn.setText("Set up AI provider"); self.setup_btn.setObjectName("primary")
        self.setup_btn.style().unpolish(self.setup_btn); self.setup_btn.style().polish(self.setup_btn)
        self.pause_btn.setText("Resume hotkeys" if self.ctl.paused else "Pause hotkeys"); self.pause_btn.setVisible(eng.is_configured())
        while self.hk_lay.count():
            w = self.hk_lay.takeAt(0).widget()
            if w: w.deleteLater()
        self.hk_lay.addWidget(_label("Your hotkeys", "h2"))
        for m in self.cfg["modes"]:
            if not m.get("enabled", True): continue
            txt = m["name"]
            extra = f" \u2192 {html.escape(self.cfg['target_language'])}" if m["id"] == "translate" else ""
            self.hk_lay.addWidget(_label(f"<b style='color:{c['accent']}'>{html.escape(m.get('hotkey', '') or '-')}</b>"
                                         f"&nbsp;&nbsp;&nbsp;{html.escape(txt)}{extra}", wrap=False))

    # ------------------------------------------------------------------ PROVIDER
    def _build_provider(self) -> QWidget:
        sc, lay = _page("AI Provider", "Choose who does the thinking. Paste a key, press Test connection - done. "
                                        "No model names to look up.")
        card, cl = _card()
        cl.addWidget(_label("Provider", "h2"))
        self.prov_combo = _WheelSafeComboBox()
        for p in PROVIDERS: self.prov_combo.addItem(p.name, p.id)
        cl.addWidget(self.prov_combo)
        self.prov_note = _label("", "hint"); cl.addWidget(self.prov_note)

        self.key_box = QWidget(); kl = QVBoxLayout(self.key_box); kl.setContentsMargins(0, 6, 0, 0); kl.setSpacing(6)
        kl.addWidget(_label("API key", "h2"))
        self.key_edit = QLineEdit(); self.key_edit.setEchoMode(QLineEdit.Password); self.key_edit.setPlaceholderText("Paste your API key here")
        self.key_show = QPushButton("Show"); self.key_paste = QPushButton("Paste")
        kl.addLayout(_row(self.key_edit, self.key_paste, self.key_show))
        self.key_link = _label("", "hint"); kl.addWidget(self.key_link)
        cl.addWidget(self.key_box)

        self.url_box = QWidget(); ul = QVBoxLayout(self.url_box); ul.setContentsMargins(0, 6, 0, 0); ul.setSpacing(6)
        ul.addWidget(_label("Server address (Base URL)", "h2"))
        self.url_edit = QLineEdit(); ul.addWidget(self.url_edit)
        cl.addWidget(self.url_box)

        cl.addSpacing(4); cl.addWidget(_label("Model", "h2"))
        self.model_combo = _WheelSafeComboBox(); self.model_combo.setEditable(True)
        self.model_combo.lineEdit().setPlaceholderText("Press Test connection to pick one automatically")
        self.refresh_btn = QPushButton("\u21BB  Refresh list")
        cl.addLayout(_row(self.model_combo, self.refresh_btn))
        cl.addWidget(_label("Tip: smaller models (\u201cflash-lite\u201d, \u201cmini\u201d, \u201chaiku\u201d, \u201cinstant\u201d) are the fastest and are "
                            "plenty good for grammar and translation.", "hint"))
        lay.addWidget(card)

        tcard, tl = _card()
        self.test_btn = QPushButton("Test connection"); self.test_btn.setObjectName("primary")
        self.test_prog = QProgressBar(); self.test_prog.setRange(0, 0); self.test_prog.hide()
        self.test_out = _label("", wrap=True)
        self.test_btn.setMinimumWidth(180)
        tl.addLayout(_row(self.test_btn, QLabel(""))); tl.addWidget(self.test_prog); tl.addWidget(self.test_out)
        lay.addWidget(tcard); lay.addStretch(1)

        for i in range(self.prov_combo.count()): pass
        self.prov_combo.currentIndexChanged.connect(self._on_provider_changed)
        self.key_show.clicked.connect(self._toggle_key)
        self.key_paste.clicked.connect(lambda: (self.key_edit.setText(QGuiApplication.clipboard().text().strip()), self._touch()))
        self.key_edit.textEdited.connect(self._touch)
        self.url_edit.textEdited.connect(self._touch)
        self.model_combo.editTextChanged.connect(self._touch)
        self.test_btn.clicked.connect(self._run_test)
        self.refresh_btn.clicked.connect(self._refresh_models)
        return sc

    def _toggle_key(self) -> None:
        shown = self.key_edit.echoMode() == QLineEdit.Normal
        self.key_edit.setEchoMode(QLineEdit.Password if shown else QLineEdit.Normal)
        self.key_show.setText("Show" if shown else "Hide")

    def _form_provider_id(self) -> str:
        return self.prov_combo.currentData()

    def _store_form(self) -> None:
        """Remember what's in the form for the provider that's currently displayed."""
        pid = self._cur_provider
        if not pid: return
        self._keys[pid] = self.key_edit.text().strip()
        pc = self.draft["providers"].setdefault(pid, {"model": "", "base_url": ""})
        pc["model"] = self.model_combo.currentText().strip()
        p = PROVIDER_BY_ID[pid]
        pc["base_url"] = self.url_edit.text().strip() if p.editable_url else ""

    def _on_provider_changed(self, *_) -> None:
        if self._loading: return
        self._store_form()
        self._cur_provider = self._form_provider_id()
        self._show_provider(self._cur_provider)
        self.test_out.setText("")
        self._touch()

    def _show_provider(self, pid: str) -> None:
        was = self._loading; self._loading = True
        p = PROVIDER_BY_ID[pid]
        pc = self.draft["providers"].setdefault(pid, {"model": "", "base_url": ""})
        self.key_edit.setText(self._keys[pid] if pid in self._keys else self.cfg.get_key(pid))
        self.model_combo.clear()
        if pc.get("model"): self.model_combo.addItem(pc["model"])
        self.model_combo.setEditText(pc.get("model", ""))
        self.url_edit.setText(pc.get("base_url") or p.base_url)
        self.key_box.setVisible(p.needs_key); self.url_box.setVisible(p.editable_url)
        self.prov_note.setText(p.note)
        self.key_link.setText(f"Don't have a key? <a href='{p.key_url}'>Get one here \u2197</a>" if p.key_url else "")
        self.key_edit.setPlaceholderText("Paste your API key here")
        self._loading = was

    def _current_params(self):
        pid = self._form_provider_id(); p = PROVIDER_BY_ID[pid]
        base = (self.url_edit.text().strip() if p.editable_url else "") or p.base_url
        return p, base.rstrip("/"), self.key_edit.text().strip(), self.model_combo.currentText().strip()

    def _fill_models(self, models: list[str], select: str = "") -> None:
        was = self._loading; self._loading = True
        cur = select or self.model_combo.currentText()
        self.model_combo.clear(); self.model_combo.addItems(models)
        self.model_combo.setEditText(cur)
        self._loading = was

    def _run_test(self) -> None:
        p, base, key, model = self._current_params()
        self.test_btn.setEnabled(False); self.test_prog.show(); self.test_out.setText("Testing...")
        client = self.ctl.client

        def done(res):
            self.test_btn.setEnabled(True); self.test_prog.hide()
            if isinstance(res, Exception):
                self.test_out.setText(self._fmt_line("error", f"Unexpected error: {res}")); return
            c = theme.colors()
            self.test_out.setText("<br>".join(self._fmt_line(l, t) for l, t in res.lines))
            if res.models: self._fill_models(res.models, res.model or model)
            if res.ok:
                self.model_combo.setEditText(res.model)
                self._touch()
                self.test_out.setText(self.test_out.text() + f"<br><br><span style='color:{c['muted']}'>Looks good - press <b>Save</b> to start using it.</span>")
        self._async(lambda: client.test(p, base, key, model), done)

    @staticmethod
    def _fmt_line(level: str, text: str) -> str:
        c = theme.colors()
        icon, col = {"ok": ("\u2714", c["ok"]), "warn": ("\u26A0", c["warn"]), "error": ("\u2716", c["err"])}[level]
        return f"<span style='color:{col}; font-weight:700'>{icon}</span>&nbsp; {html.escape(text)}"

    def _refresh_models(self) -> None:
        p, base, key, model = self._current_params()
        self.refresh_btn.setEnabled(False)

        def done(res):
            self.refresh_btn.setEnabled(True)
            if isinstance(res, AIError):
                self.test_out.setText(self._fmt_line("error", res.message))
            elif isinstance(res, Exception):
                self.test_out.setText(self._fmt_line("error", str(res)))
            else:
                self._fill_models(res, model or suggest_fast_model(res))
                self.test_out.setText(self._fmt_line("ok", f"{len(res)} models loaded."))
        self._async(lambda: self.ctl.client.list_models(p, base, key), done)

    # ------------------------------------------------------------------ MODES
    def _build_modes(self) -> QWidget:
        sc, lay = _page("Modes & Hotkeys", "Each mode is a hotkey + an instruction for the AI. Add your own - for example "
                                           "\u201cMake shorter\u201d or \u201cReply politely\u201d.")
        row = QHBoxLayout(); row.setSpacing(16)
        left = QVBoxLayout()
        self.mode_list = QListWidget(); self.mode_list.setObjectName("modes"); self.mode_list.setMinimumWidth(210); self.mode_list.setMaximumWidth(250); self.mode_list.setFixedHeight(330)
        bl = QHBoxLayout(); self.mode_add = QPushButton("+ Add"); self.mode_del = QPushButton("Delete"); self.mode_reset = QPushButton("Reset")
        bl.addWidget(self.mode_add); bl.addWidget(self.mode_del); bl.addWidget(self.mode_reset)
        left.addWidget(self.mode_list); left.addLayout(bl); left.addStretch(1)
        row.addLayout(left)

        card, cl = _card()
        self.m_enabled = QCheckBox("Enabled")
        self.m_name = QLineEdit(); self.m_hotkey = QKeySequenceEdit()
        if hasattr(self.m_hotkey, "setMaximumSequenceLength"): self.m_hotkey.setMaximumSequenceLength(1)
        self.m_hk_clear = QPushButton("Clear")
        self.m_hk_msg = _label("", "hint")
        self.m_verb = QLineEdit(); self.m_prompt = QPlainTextEdit(); self.m_prompt.setMinimumHeight(130)
        cl.addWidget(self.m_enabled)
        cl.addWidget(_label("Name", "h2")); cl.addWidget(self.m_name)
        cl.addWidget(_label("Hotkey", "h2")); cl.addLayout(_row(self.m_hotkey, self.m_hk_clear)); cl.addWidget(self.m_hk_msg)
        cl.addWidget(_label("Status message", "h2")); cl.addWidget(self.m_verb)
        cl.addWidget(_label("Instruction for the AI", "h2")); cl.addWidget(self.m_prompt)
        cl.addWidget(_label("You can use <b>{target}</b> and <b>{fallback}</b> - they're replaced by the languages from "
                            "Settings > General. The selected text is sent separately, so you only describe the task.", "hint"))
        row.addWidget(card, 1)
        lay.addLayout(row); lay.addStretch(1)

        self.mode_list.currentRowChanged.connect(self._load_mode)
        self.mode_add.clicked.connect(self._add_mode)
        self.mode_del.clicked.connect(self._del_mode)
        self.mode_reset.clicked.connect(self._reset_modes)
        self.m_enabled.toggled.connect(lambda v: self._edit_mode("enabled", v))
        self.m_name.textEdited.connect(lambda v: self._edit_mode("name", v))
        self.m_verb.textEdited.connect(lambda v: self._edit_mode("verb", v))
        self.m_prompt.textChanged.connect(lambda: self._edit_mode("prompt", self.m_prompt.toPlainText()))
        self.m_hotkey.keySequenceChanged.connect(self._hotkey_changed)
        self.m_hk_clear.clicked.connect(lambda: (self.m_hotkey.clear(), self._hotkey_changed(None)))
        return sc

    def _modes(self) -> list[dict]:
        return self.draft["modes"]

    def _refresh_mode_list(self, keep: int = 0) -> None:
        was = self._loading; self._loading = True
        self.mode_list.clear()
        for m in self._modes():
            tag = m.get("hotkey") or "no hotkey"
            it = QListWidgetItem(f"{m['name']}   \u00B7   {tag}" + ("" if m.get("enabled", True) else "   (off)"))
            self.mode_list.addItem(it)
        self._loading = was
        if self._modes():
            self.mode_list.setCurrentRow(min(keep, len(self._modes()) - 1))
        self._load_mode(self.mode_list.currentRow())

    def _cur_mode(self) -> dict | None:
        r = self.mode_list.currentRow()
        return self._modes()[r] if 0 <= r < len(self._modes()) else None

    def _load_mode(self, row: int) -> None:
        m = self._cur_mode()
        was = self._loading; self._loading = True
        for w in (self.m_enabled, self.m_name, self.m_hotkey, self.m_verb, self.m_prompt, self.m_hk_clear, self.mode_del):
            w.setEnabled(m is not None)
        if m:
            self.m_enabled.setChecked(m.get("enabled", True)); self.m_name.setText(m["name"])
            self.m_hotkey.setKeySequence(QKeySequence(m.get("hotkey", "")))
            self.m_verb.setText(m.get("verb", "")); self.m_prompt.setPlainText(m.get("prompt", ""))
            self._validate_hotkey(m)
        self._loading = was

    def _edit_mode(self, field: str, value) -> None:
        if self._loading: return
        m = self._cur_mode()
        if not m: return
        m[field] = value
        if field in ("name", "enabled"):
            self._relabel(self.mode_list.currentRow())
        self._touch()

    def _relabel(self, r: int) -> None:
        m = self._modes()[r]; it = self.mode_list.item(r)
        it.setText(f"{m['name']}   \u00B7   {m.get('hotkey') or 'no hotkey'}" + ("" if m.get("enabled", True) else "   (off)"))

    def _hotkey_changed(self, _seq) -> None:
        if self._loading: return
        m = self._cur_mode()
        if not m: return
        txt = self.m_hotkey.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        if txt:
            try: txt = normalize_hotkey(txt)
            except ValueError: pass
        m["hotkey"] = txt
        self._validate_hotkey(m); self._relabel(self.mode_list.currentRow()); self._touch()

    def _validate_hotkey(self, m: dict) -> bool:
        c = theme.colors(); txt = m.get("hotkey", "")
        if not txt:
            self.m_hk_msg.setText("Click the box, then press the keys you want (for example Alt+R)."); return not m.get("enabled", True)
        try:
            parse_hotkey(txt)
        except ValueError as e:
            self.m_hk_msg.setText(f"<span style='color:{c['err']}'>{html.escape(str(e))}</span>"); return False
        for o in self._modes():
            if o is not m and o.get("enabled", True) and m.get("enabled", True) and o.get("hotkey", "").lower() == txt.lower():
                self.m_hk_msg.setText(f"<span style='color:{c['err']}'>Already used by \u201c{html.escape(o['name'])}\u201d.</span>"); return False
        self.m_hk_msg.setText(f"<span style='color:{c['ok']}'>\u2714</span> {html.escape(txt)}")
        return True

    def _add_mode(self) -> None:
        self._modes().append({"id": uuid.uuid4().hex[:8], "name": "New mode", "hotkey": "", "verb": "Working",
                              "prompt": "Rewrite the text to be shorter and clearer.", "enabled": True})
        self._refresh_mode_list(len(self._modes()) - 1); self._touch()

    def _del_mode(self) -> None:
        r = self.mode_list.currentRow()
        if 0 <= r < len(self._modes()):
            del self._modes()[r]; self._refresh_mode_list(max(0, r - 1)); self._touch()

    def _reset_modes(self) -> None:
        if QMessageBox.question(self, APP_NAME, "Restore the five built-in modes and remove your custom ones?") == QMessageBox.Yes:
            self.draft["modes"] = prompts.default_modes(); self._refresh_mode_list(0); self._touch()

    # ------------------------------------------------------------------ GENERAL
    def _build_general(self) -> QWidget:
        sc, lay = _page("General")
        lc, ll = _card()
        ll.addWidget(_label("Translation", "h2"))
        self.g_target = _WheelSafeComboBox(); self.g_target.setEditable(True); self.g_target.addItems(LANGUAGES)
        self.g_fallback = _WheelSafeComboBox(); self.g_fallback.setEditable(True); self.g_fallback.addItems([""] + LANGUAGES)
        ll.addWidget(_label("Translate into", "muted")); ll.addWidget(self.g_target)
        ll.addWidget(_label("If the text is already in that language, translate it into (optional)", "muted")); ll.addWidget(self.g_fallback)
        ll.addWidget(_label("Example: Translate into <b>English</b>, fallback <b>Bengali</b> \u2192 one hotkey translates "
                            "Bengali\u2192English and English\u2192Bengali automatically.", "hint"))
        lay.addWidget(lc)

        sc2, sl = _card()
        sl.addWidget(_label("Behavior", "h2"))
        self.g_autostart = QCheckBox("Start with Windows (runs quietly in the tray)")
        self.g_toast = QCheckBox("Show status notifications near the cursor")
        self.g_restore = QCheckBox("Restore my clipboard after pasting")
        self.g_cache = QCheckBox("Remember recent results (instant if you repeat the same text)")
        sl.addWidget(self.g_autostart); sl.addWidget(self.g_toast); sl.addWidget(self.g_restore); sl.addWidget(self.g_cache)
        self.g_pos = _WheelSafeComboBox(); self.g_pos.addItem("Near the mouse cursor", "cursor"); self.g_pos.addItem("Top of the screen", "top"); self.g_pos.addItem("Bottom of the screen", "bottom")
        self.g_max = _SettingsSpinBox(); self.g_max.setRange(200, 50000); self.g_max.setSingleStep(500); self.g_max.setSuffix(" characters")
        sl.addWidget(_label("Notification position", "muted")); sl.addWidget(self.g_pos)
        sl.addWidget(_label("Longest selection to process", "muted")); sl.addWidget(self.g_max)
        pv = QPushButton("Preview notifications"); sl.addWidget(pv)
        lay.addWidget(sc2)

        fc, fl = _card()
        fl.addWidget(_label("Files", "h2"))
        b1, b2 = QPushButton("Open log folder"), QPushButton("Open settings folder")
        fl.addLayout(_row(b1, b2, stretch_last=False)); lay.addWidget(fc); lay.addStretch(1)

        cc, cl = _card()
        cl.addWidget(_label("Conversion chooser", "h2"))
        self.g_chooser_enabled = QCheckBox("Show the conversion menu")
        cl.addWidget(self.g_chooser_enabled)
        cl.addWidget(_label("Open menu with", "muted"))
        self.g_chooser_trigger = _WheelSafeComboBox()
        self.g_chooser_trigger.addItem("A keyboard shortcut", "hotkey")
        self.g_chooser_trigger.addItem("After selecting text", "selection")
        self.g_chooser_trigger.addItem("Auto Detect", "auto_detect")
        cl.addWidget(self.g_chooser_trigger)
        cl.addWidget(_label("After selecting text watches mouse selections. Auto Detect also recognizes Ctrl+A and Shift+Arrow/Home/End/Page Up/Down.", "hint"))
        self.g_chooser_hotkey = QKeySequenceEdit()
        if hasattr(self.g_chooser_hotkey, "setMaximumSequenceLength"): self.g_chooser_hotkey.setMaximumSequenceLength(1)
        cl.addWidget(_label("Menu shortcut", "muted"))
        cl.addWidget(self.g_chooser_hotkey)
        cl.addWidget(_label("Selection delay", "muted"))
        self.g_chooser_delay = _WheelSafeComboBox()
        for delay in (0.5, 1.0, 2.0):
            self.g_chooser_delay.addItem(f"{delay:g} seconds", delay)
        cl.addWidget(self.g_chooser_delay)
        self.g_chooser_show_hotkeys = QCheckBox("Show mode shortcuts in the menu")
        cl.addWidget(self.g_chooser_show_hotkeys)
        cl.addWidget(_label("Menu position", "muted"))
        self.g_chooser_position = _WheelSafeComboBox()
        for label, value in (("Above the selection", "above"), ("Near the cursor", "cursor"),
                             ("Center of screen", "center"), ("Top of screen", "top"),
                             ("Bottom of screen", "bottom")):
            self.g_chooser_position.addItem(label, value)
        cl.addWidget(self.g_chooser_position)
        lay.insertWidget(1, cc)

        for w in (self.g_target, self.g_fallback):
            w.editTextChanged.connect(self._touch)
        for w in (self.g_autostart, self.g_toast, self.g_restore, self.g_cache): w.toggled.connect(self._touch)
        self.g_pos.currentIndexChanged.connect(self._touch); self.g_max.valueChanged.connect(self._touch)
        self.g_chooser_enabled.toggled.connect(self._chooser_settings_changed)
        self.g_chooser_trigger.currentIndexChanged.connect(self._chooser_settings_changed)
        self.g_chooser_hotkey.keySequenceChanged.connect(self._chooser_settings_changed)
        self.g_chooser_delay.currentIndexChanged.connect(self._touch)
        self.g_chooser_show_hotkeys.toggled.connect(self._touch)
        self.g_chooser_position.currentIndexChanged.connect(self._touch)
        pv.clicked.connect(self.ctl.preview_toasts)
        b1.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir()))))
        b2.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        return sc

    def _chooser_settings_changed(self, *_):
        self._touch()
        enabled = self.g_chooser_enabled.isChecked()
        trigger = self.g_chooser_trigger.currentData()
        self.g_chooser_trigger.setEnabled(enabled)
        self.g_chooser_hotkey.setEnabled(enabled and trigger == "hotkey")
        self.g_chooser_delay.setEnabled(enabled and trigger in ("selection", "auto_detect"))
        self.g_chooser_show_hotkeys.setEnabled(enabled)
        self.g_chooser_position.setEnabled(enabled)
        if not enabled:
            return
        if trigger == "hotkey":
            sequence = self.g_chooser_hotkey.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            if sequence:
                try: sequence = normalize_hotkey(sequence)
                except ValueError: pass
            if not sequence:
                self.g_chooser_hotkey.setToolTip("Set a shortcut such as Alt+C.")
            else:
                try:
                    parse_hotkey(sequence)
                    self.g_chooser_hotkey.setToolTip("")
                except ValueError as e:
                    self.g_chooser_hotkey.setToolTip(str(e))

    # ------------------------------------------------------------------ TRY IT
    def _build_try(self) -> QWidget:
        sc, lay = _page("Try it", "Test your setup without leaving the app. Uses your saved settings.")
        card, cl = _card()
        self.t_mode = _WheelSafeComboBox()
        self.t_in = QPlainTextEdit(); self.t_in.setPlaceholderText("Type or paste some text here..."); self.t_in.setMinimumHeight(120)
        self.t_in.setPlainText("i has went to the store yesterday and buyed two apple")
        self.t_out = QPlainTextEdit(); self.t_out.setReadOnly(True); self.t_out.setMinimumHeight(120); self.t_out.setPlaceholderText("The result appears here")
        self.t_run = QPushButton("Run"); self.t_run.setObjectName("primary"); self.t_copy = QPushButton("Copy result")
        self.t_info = _label("", "hint")
        cl.addWidget(_label("Mode", "h2")); cl.addWidget(self.t_mode)
        cl.addWidget(_label("Your text", "h2")); cl.addWidget(self.t_in)
        cl.addLayout(_row(self.t_run, self.t_copy, stretch_last=False)); cl.addWidget(self.t_info)
        cl.addWidget(_label("Result", "h2")); cl.addWidget(self.t_out)
        lay.addWidget(card); lay.addStretch(1)
        self.t_run.clicked.connect(self._try_run)
        self.t_copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.t_out.toPlainText()))
        return sc

    def _refresh_try_modes(self) -> None:
        cur = self.t_mode.currentData()
        self.t_mode.clear()
        for m in self.cfg["modes"]: self.t_mode.addItem(m["name"], m["id"])
        i = self.t_mode.findData(cur)
        if i >= 0: self.t_mode.setCurrentIndex(i)
        self.t_info.setText("You have unsaved changes - this page uses the last saved settings." if self._dirty else "")

    def _try_run(self) -> None:
        text = self.t_in.toPlainText()
        mode = self.cfg.mode(self.t_mode.currentData())
        if not text.strip() or not mode: return
        if not self.ctl.engine.is_configured():
            self.t_info.setText(self._fmt_line("error", "Set up and save an AI provider first.")); return
        self.t_run.setEnabled(False); self.t_info.setText("Working...")
        t0 = time.perf_counter()

        def done(res):
            self.t_run.setEnabled(True)
            if isinstance(res, AIError): self.t_info.setText(self._fmt_line("error", res.message))
            elif isinstance(res, Exception): self.t_info.setText(self._fmt_line("error", str(res)))
            else:
                self.t_out.setPlainText(res); self.t_info.setText(self._fmt_line("ok", f"Done in {time.perf_counter() - t0:.2f}s"))
        self._async(lambda: self.ctl.engine.process(mode, text), done)

    # ------------------------------------------------------------------ ABOUT
    def _build_about(self) -> QWidget:
        sc, lay = _page(APP_NAME, f"Version {VERSION}")
        card, cl = _card()
        cl.addWidget(_label(f"\u00A9 {time.strftime('%Y')} {html.escape(COMPANY)}. All rights reserved.", "muted"))
        cl.addWidget(_label(f"Website: <a href='{WEBSITE}'>{WEBSITE}</a><br>Support: <a href='mailto:{SUPPORT_EMAIL}'>{SUPPORT_EMAIL}</a>", "muted"))
        cl.addWidget(_label("Privacy: text is sent only to the AI provider you choose, when you pick a conversion or press a mode hotkey. "
                            "API keys are stored in Windows Credential Manager. Selected text is never written to disk or logs.", "hint"))
        lay.addWidget(card); lay.addStretch(1)
        return sc

    # ------------------------------------------------------------------ load / save
    def load_from_config(self) -> None:
        self._loading = True
        self.draft = self.cfg.snapshot(); self._keys = {}
        i = self.prov_combo.findData(self.cfg["provider"]); self.prov_combo.setCurrentIndex(max(i, 0))
        self._cur_provider = self.prov_combo.currentData()
        self._show_provider(self._cur_provider)
        self.g_target.setEditText(self.cfg["target_language"]); self.g_fallback.setEditText(self.cfg["fallback_language"])
        self.g_autostart.setChecked(bool(self.cfg["autostart"])); self.g_toast.setChecked(bool(self.cfg["toast"]))
        self.g_restore.setChecked(bool(self.cfg["restore_clipboard"])); self.g_cache.setChecked(bool(self.cfg["cache"]))
        self.g_pos.setCurrentIndex(max(self.g_pos.findData(self.cfg["toast_position"]), 0)); self.g_max.setValue(int(self.cfg["max_chars"]))
        self.g_chooser_enabled.setChecked(bool(self.cfg.get("chooser_enabled", True)))
        self.g_chooser_trigger.setCurrentIndex(max(self.g_chooser_trigger.findData(self.cfg.get("chooser_trigger", "hotkey")), 0))
        self.g_chooser_hotkey.setKeySequence(QKeySequence(self.cfg.get("chooser_hotkey", "Alt+C")))
        self.g_chooser_delay.setCurrentIndex(max(self.g_chooser_delay.findData(float(self.cfg.get("chooser_delay", 0.5))), 0))
        self.g_chooser_show_hotkeys.setChecked(bool(self.cfg.get("chooser_show_hotkeys", True)))
        self.g_chooser_position.setCurrentIndex(max(self.g_chooser_position.findData(self.cfg.get("chooser_position", "above")), 0))
        self._chooser_settings_changed()
        self._refresh_mode_list(0)
        self._loading = False
        self._clean(); self.refresh_home(); self._refresh_try_modes()

    def revert(self) -> None:
        self.load_from_config()

    def save(self) -> bool:
        self._store_form()
        chooser_enabled = self.g_chooser_enabled.isChecked()
        chooser_hotkey = self.g_chooser_hotkey.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        if chooser_hotkey:
            try: chooser_hotkey = normalize_hotkey(chooser_hotkey)
            except ValueError: pass
        if chooser_enabled and self.g_chooser_trigger.currentData() == "hotkey":
            try:
                parse_hotkey(chooser_hotkey)
            except ValueError as e:
                self.goto("General"); QMessageBox.warning(self, APP_NAME, f"Conversion menu shortcut: {e}"); return False
        # validate modes
        seen: dict[str, str] = {}
        for m in self.draft["modes"]:
            if not m.get("enabled", True): continue
            try:
                parse_hotkey(m.get("hotkey", ""))
            except ValueError as e:
                self.goto("Modes & Hotkeys"); QMessageBox.warning(self, APP_NAME, f"\u201c{m['name']}\u201d: {e}"); return False
            k = normalize_hotkey(m["hotkey"]).lower()
            if k in seen:
                self.goto("Modes & Hotkeys"); QMessageBox.warning(self, APP_NAME, f"\u201c{m['name']}\u201d and \u201c{seen[k]}\u201d use the same hotkey."); return False
            seen[k] = m["name"]
        if chooser_enabled and self.g_chooser_trigger.currentData() == "hotkey":
            chooser_key = normalize_hotkey(chooser_hotkey).lower()
            if chooser_key in seen:
                self.goto("General"); QMessageBox.warning(self, APP_NAME,
                    f"The conversion menu and \u201c{seen[chooser_key]}\u201d use the same hotkey."); return False
        pid = self._form_provider_id(); p = PROVIDER_BY_ID[pid]
        d = self.draft
        d["provider"] = pid
        d["target_language"] = self.g_target.currentText().strip() or "English"
        d["fallback_language"] = self.g_fallback.currentText().strip()
        d["autostart"] = self.g_autostart.isChecked(); d["toast"] = self.g_toast.isChecked()
        d["restore_clipboard"] = self.g_restore.isChecked(); d["cache"] = self.g_cache.isChecked()
        d["toast_position"] = self.g_pos.currentData(); d["max_chars"] = self.g_max.value(); d["first_run_done"] = True
        d["chooser_enabled"] = chooser_enabled
        d["chooser_trigger"] = self.g_chooser_trigger.currentData()
        d["chooser_hotkey"] = chooser_hotkey or "Alt+C"
        d["chooser_delay"] = self.g_chooser_delay.currentData()
        d["chooser_show_hotkeys"] = self.g_chooser_show_hotkeys.isChecked()
        d["chooser_position"] = self.g_chooser_position.currentData()
        for k, v in self._keys.items(): self.cfg.set_key(k, v)
        self.cfg.data = d
        self.cfg.save()
        self._clean()
        self.ctl.apply_config()
        self.refresh_home(); self._refresh_try_modes()
        msg = "Saved."
        if not self.ctl.engine.is_configured():
            msg = "Saved - now press Test connection so a model is chosen." if p.needs_key and self.key_edit.text().strip() else "Saved - add your API key to start."
        self.dirty_lbl.setText(f"\u2714 {msg}")
        QTimer.singleShot(4000, lambda: (not self._dirty) and self.dirty_lbl.setText(""))
        self.saved.emit()
        return True
