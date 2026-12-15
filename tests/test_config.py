import tempfile, pathlib, json
from airewrite.config import Config, SecretStore

def test_defaults_roundtrip_and_forward_compat():
    d = pathlib.Path(tempfile.mkdtemp())
    c = Config(d / "c.json", SecretStore(d / "s.json")).load()
    assert {m["id"] for m in c["modes"]} == {"fix", "bangla", "english", "translate", "professional"}
    assert c["chooser_hotkey"] == "Alt+C" and c["chooser_enabled"] is True
    assert c["chooser_trigger"] == "hotkey"
    c["target_language"] = "Bengali"; c.save()
    (d / "c.json").write_text(json.dumps({**json.loads((d / "c.json").read_text()), "future_field": 1}))
    c2 = Config(d / "c.json", SecretStore(d / "s.json")).load()
    assert c2["target_language"] == "Bengali" and c2["autostart"] is True   # new defaults fill gaps

def test_corrupt_config_falls_back():
    d = pathlib.Path(tempfile.mkdtemp()); (d / "c.json").write_text("{not json")
    assert Config(d / "c.json", SecretStore(d / "s.json")).load()["provider"] == "gemini"

def test_secret_fallback_file():
    d = pathlib.Path(tempfile.mkdtemp()); s = SecretStore(d / "s.json"); s._use_keyring = False
    s.set("gemini", "abc"); assert s.get("gemini") == "abc"
    s.set("gemini", ""); assert s.get("gemini") == ""
