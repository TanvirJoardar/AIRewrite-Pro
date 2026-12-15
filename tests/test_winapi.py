from airewrite.winapi import _is_keyboard_selection_chord


def test_keyboard_selection_chords():
    assert _is_keyboard_selection_chord(True, False, {0x41})
    assert _is_keyboard_selection_chord(False, True, {0x25})
    assert _is_keyboard_selection_chord(True, True, {0x23})
    assert not _is_keyboard_selection_chord(False, False, {0x25})
    assert not _is_keyboard_selection_chord(True, False, {0x25})
