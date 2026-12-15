"""Headless UI smoke test + screenshot generator:  QT_QPA_PLATFORM=offscreen python tools/ui_smoke.py <outdir> [dark]"""
import os, sys, tempfile, pathlib, json
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import httpx
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtWidgets import QApplication
from airewrite.config import Config, SecretStore
from airewrite.main import Controller
from airewrite.providers import AIClient
from airewrite.engine import Status
from airewrite.ui.chooser import create_chooser_menu
from airewrite.ui import theme

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
dark = len(sys.argv) > 2 and sys.argv[2] == "dark"
if dark: theme.is_dark = lambda: True
app = QApplication([])
d = pathlib.Path(tempfile.mkdtemp())
cfg = Config(d / "c.json", SecretStore(d / "s.json")); cfg.load()

def handler(req):
    if req.method == "GET" and "models" in str(req.url):
        return httpx.Response(200, json={"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]} for n in ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]]})
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "I went to the store yesterday and bought two apples."}]}, "finishReason": "STOP"}]})

ctl = Controller(app, cfg)
ctl.client = AIClient(transport=httpx.MockTransport(handler)); ctl.engine.client = ctl.client
chooser = create_chooser_menu(cfg["modes"], "French", True)
assert len(chooser.actions()) == 5
assert any("Rewrite" in action.text() and "Alt+R" in action.text() for action in chooser.actions())
assert any("To &Bangla" in action.text() for action in chooser.actions())
assert any("To &English" in action.text() for action in chooser.actions())
custom_modes = cfg["modes"] + [{"id": "custom", "name": "Make concise", "hotkey": "Alt+M", "enabled": True}]
chooser = create_chooser_menu(custom_modes, "French", False)
assert any("Make concise" in action.text() and "Alt+M" not in action.text() for action in chooser.actions())
ctl._chooser_menu = chooser
ctl._chooser_committed = True
chooser.aboutToHide.connect(ctl._chooser_menu_closed)
chooser.popup(QPoint(50, 50)); app.processEvents()
chooser.hide(); app.processEvents()
ctl._chooser_committed = False
ctl.open_settings(); w = ctl.settings
suffix = "_dark" if dark else ""
def grab(name): app.processEvents(); w.grab().save(str(out / f"{name}{suffix}.png"))

grab("1_home_setup_needed")
w.goto("AI Provider"); w.key_edit.setText("AIzaSyFAKEKEY"); w._touch(); grab("2_provider_before_test")
w._run_test()
import time
for _ in range(100):
    app.processEvents(); time.sleep(0.02)
grab("3_provider_after_test")
assert w.model_combo.currentText() == "gemini-flash-lite-latest", w.model_combo.currentText()
assert w.save()
assert ctl.engine.is_configured()
grab("4_home_ready")
w.goto("Modes & Hotkeys"); grab("5_modes")
w.goto("General")
auto_detect_index = w.g_chooser_trigger.findData("auto_detect")
assert auto_detect_index >= 0
assert w.g_chooser_trigger.itemText(w.g_chooser_trigger.findData("selection")) == "After selecting text"
w._loading = True
w.g_chooser_trigger.setCurrentIndex(auto_detect_index)
w._chooser_settings_changed()
assert w.g_chooser_delay.isEnabled()
w.g_chooser_trigger.setCurrentIndex(w.g_chooser_trigger.findData("hotkey"))
w._chooser_settings_changed()
w._loading = False
grab("6_general")
w.goto("Try it"); w._try_run()
for _ in range(100):
    app.processEvents(); time.sleep(0.02)
grab("7_try")
# switching providers keeps edits
w.goto("AI Provider"); i = w.prov_combo.findData("ollama"); w.prov_combo.setCurrentIndex(i); grab("8_provider_local")
w.prov_combo.setCurrentIndex(w.prov_combo.findData("gemini")); assert w.key_edit.text() == "AIzaSyFAKEKEY"
# toasts
for k, t, dt in [("working", "Translating to English...", "Google Gemini - gemini-flash-lite-latest"), ("success", "Done", "0.6s - Ctrl+Z to undo"),
                 ("error", "No text selected", "Select some text first, then press Alt+R."), ("info", "Window changed - result copied", "Press Ctrl+V where you want it.")]:
    ctl.toast.show_status(Status(k, t, dt), "bottom"); ctl.toast._anim.stop(); ctl.toast.setWindowOpacity(1); app.processEvents()
    ctl.toast.grab().save(str(out / f"toast_{k}{suffix}.png"))
# tray menu builds
ctl.tray.rebuild(); print("tray actions:", [a.text() for a in ctl.tray.menu.actions() if a.text()][:8])
from airewrite.ui.icons import make_pixmap
make_pixmap(256).save(str(out / "icon.png")); make_pixmap(64, True).save(str(out / "icon_paused.png"))
print("UI smoke OK")
