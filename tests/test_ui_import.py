import os, subprocess, sys, pathlib

def test_headless_ui_smoke():
    root = pathlib.Path(__file__).resolve().parent.parent
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    r = subprocess.run([sys.executable, str(root / "tools" / "ui_smoke.py"), str(root / ".smoke")], env=env, capture_output=True, text=True, timeout=120)
    assert "UI smoke OK" in r.stdout, r.stdout + r.stderr
