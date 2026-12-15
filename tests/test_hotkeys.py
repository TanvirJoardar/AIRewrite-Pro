import pytest
from airewrite.hotkeys import parse_hotkey, normalize_hotkey, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN

def test_basic():
    assert parse_hotkey("Alt+R") == (MOD_ALT, ord("R"))
    assert parse_hotkey("ctrl + shift + f5") == (MOD_CONTROL | MOD_SHIFT, 0x74)
    assert parse_hotkey("Meta+Space") == (MOD_WIN, 0x20)
    assert parse_hotkey("Ctrl+Alt+;")[1] == 0xBA

@pytest.mark.parametrize("bad", ["", "R", "Alt", "Alt+R+T", "Alt+Banana"])
def test_invalid(bad):
    with pytest.raises(ValueError):
        parse_hotkey(bad)

def test_normalize():
    assert normalize_hotkey("alt+r") == "Alt+R"
    assert normalize_hotkey("shift+ctrl+f5") == "Ctrl+Shift+F5"
