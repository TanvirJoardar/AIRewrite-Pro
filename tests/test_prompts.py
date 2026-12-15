from airewrite import prompts

def test_modes_and_hotkeys():
    m = {x["id"]: x for x in prompts.default_modes()}
    assert {k: v["hotkey"] for k, v in m.items()} == {"fix": "Alt+R", "bangla": "Alt+B", "english": "Alt+E", "translate": "Alt+T", "professional": "Alt+P"}

def test_rendering():
    m = {x["id"]: x for x in prompts.default_modes()}
    p = prompts.render_prompt(m["translate"], "French", "Bengali")
    assert "into French" in p and "into Bengali instead" in p and "{" not in p
    assert "Bengali script" in prompts.render_prompt(m["bangla"], "English", "")
    assert "stays Bangla-English" in prompts.render_prompt(m["fix"], "English", "")
    assert prompts.render_verb(m["translate"], "French") == "Translating to French"
