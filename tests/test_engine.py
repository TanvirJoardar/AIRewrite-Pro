import tempfile, pathlib
import httpx
from airewrite.config import Config, SecretStore
from airewrite.engine import Engine, clean_output
from airewrite.providers import AIClient

class FakeIO:
    def __init__(self, selection="teh cat sat", fg=(1,)):
        self.selection, self.fg, self.pasted, self.clip, self.restored = selection, list(fg), None, None, False
    def foreground(self): return self.fg.pop(0) if len(self.fg) > 1 else self.fg[0]
    def copy_selection(self): return self.selection
    def paste(self, t): self.pasted = t
    def set_clipboard(self, t): self.clip = t
    def restore(self): self.restored = True

def make(handler, io=None, key="K", model="m"):
    d = pathlib.Path(tempfile.mkdtemp())
    cfg = Config(d / "c.json", SecretStore(d / "s.json")); cfg.load()
    cfg.set_key("gemini", key); cfg.provider_cfg("gemini")["model"] = model
    st = []
    eng = Engine(cfg, AIClient(transport=httpx.MockTransport(handler)), io or FakeIO(), st.append)
    return eng, st

def run(eng, mode="fix"):
    assert eng._busy.acquire(blocking=False)
    eng._job(eng.cfg.mode(mode))

def ok(text): return lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]})

def test_happy_path_paste_and_status_sequence():
    eng, st = make(ok("the cat sat"))
    run(eng)
    assert eng.io.pasted == "the cat sat"
    assert [s.kind for s in st] == ["working", "working", "success"]
    assert st[-1].text == "Done"

def test_chooser_selection_uses_captured_text_and_restores_clipboard():
    class CapturedIO(FakeIO):
        def copy_selection(self):
            raise AssertionError("chooser should use its captured selection")

    io = CapturedIO(selection="not the chooser text")
    eng, st = make(ok("rewritten text"), io)
    assert eng._busy.acquire(blocking=False)
    eng._job(eng.cfg.mode("fix"), "chooser text", 1)
    assert io.pasted == "rewritten text"
    assert st[-1].kind == "success"

def test_translate_status_mentions_language():
    eng, st = make(ok("x")); eng.cfg["target_language"] = "Bengali"
    run(eng, "translate")
    assert "Translating to Bengali" in st[1].text

def test_no_selection():
    eng, st = make(ok("x"), FakeIO(selection=None)); run(eng)
    assert st[-1].kind == "error" and st[-1].text == "No text selected" and "Alt+R" in st[-1].detail

def test_missing_key_opens_settings():
    eng, st = make(ok("x"), key=""); run(eng)
    assert st[-1].kind == "error" and st[-1].action == "open_settings"

def test_missing_key_restores_captured_chooser_clipboard():
    io = FakeIO()
    eng, st = make(ok("x"), io, key="")
    assert eng._busy.acquire(blocking=False)
    eng._job(eng.cfg.mode("fix"), "captured selection", 1)
    assert st[-1].action == "open_settings" and io.restored

def test_auth_error_restores_clipboard_and_offers_settings():
    eng, st = make(lambda r: httpx.Response(401, json={"error": {"message": "no"}})); run(eng)
    assert st[-1].kind == "error" and st[-1].action == "open_settings" and eng.io.restored and eng.io.pasted is None

def test_too_long():
    eng, st = make(ok("x"), FakeIO(selection="a" * 9000)); run(eng)
    assert st[-1].text == "Selection too long" and eng.io.restored

def test_window_changed_does_not_paste():
    eng, st = make(ok("fixed"), FakeIO(fg=(1, 2))); run(eng)
    assert eng.io.pasted is None and eng.io.clip == "fixed" and st[-1].kind == "info"

def test_no_change_needed():
    eng, st = make(ok("teh cat sat")); run(eng)
    assert eng.io.pasted is None and "Already good" in st[-1].text and eng.io.restored

def test_cache_saves_second_call():
    n = {"c": 0}
    def h(r):
        if r.method == "POST": n["c"] += 1      # ignore the background connection warm-up (GET)
        return ok("A")(r)
    eng, _ = make(h); run(eng); run(eng)
    assert n["c"] == 1

def test_busy_guard():
    eng, st = make(ok("x")); eng._busy.acquire(); eng.trigger("fix")
    assert st[-1].kind == "info"

def test_clean_output():
    assert clean_output("hi", '"Hello"') == "Hello"
    assert clean_output('"hi"', '"Hello"') == '"Hello"'
    assert clean_output("hi", "```\nHello\n```") == "Hello"
    assert clean_output("  hi\n", "Hello") == "  Hello\n"
