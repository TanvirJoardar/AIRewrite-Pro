from airewrite.ui.chooser import mode_label


def test_builtin_chooser_labels():
    assert mode_label({"id": "fix", "name": "Fix grammar"}, "French") == "Rewrite"
    assert mode_label({"id": "professional"}, "French") == "Professional"
    assert mode_label({"id": "bangla"}, "French") == "To Bangla"
    assert mode_label({"id": "english"}, "French") == "To English"
    assert mode_label({"id": "translate"}, "French") == "Translate \u2192 French"


def test_custom_chooser_label_uses_mode_name():
    assert mode_label({"id": "custom", "name": "Make concise"}, "English") == "Make concise"
