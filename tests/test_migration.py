import json, pathlib, tempfile
from airewrite.config import Config, SecretStore

V1 = [{"id": "fix", "name": "Fix grammar", "hotkey": "Alt+R", "verb": "Fixing grammar", "enabled": True,
       "prompt": "Fix grammar, spelling, punctuation and capitalization. Keep the same language, tone, meaning and wording - change only what is wrong."},
      {"id": "translate", "name": "Translate", "hotkey": "Alt+T", "verb": "x", "prompt": "p", "enabled": True},
      {"id": "professional", "name": "Make professional", "hotkey": "Alt+P", "verb": "x", "prompt": "p", "enabled": True}]

def load(modes):
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "c.json").write_text(json.dumps({"version": 1, "modes": modes, "target_language": "Bengali"}))
    return Config(d / "c.json", SecretStore(d / "s.json")).load()

def test_untouched_v1_modes_upgrade():
    c = load(V1)
    assert [m["id"] for m in c["modes"]] == ["fix", "bangla", "english", "translate", "professional"]
    assert c["target_language"] == "Bengali"

def test_customised_modes_are_kept():
    custom = [dict(V1[0], prompt="my own prompt")] + V1[1:]
    assert load(custom)["modes"][0]["prompt"] == "my own prompt"
