from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QMenu


_BUILTIN_LABELS = {
    "fix": "Rewrite",
    "professional": "Professional",
    "bangla": "To Bangla",
    "english": "To English",
    "translate": "Translate",
}
_BUILTIN_MNEMONICS = {"fix": "R", "professional": "P", "bangla": "B", "english": "E", "translate": "T"}


def mode_label(mode: dict, target_language: str) -> str:
    mode_id = mode.get("id")
    if mode_id == "translate":
        return f"Translate \u2192 {target_language or 'English'}"
    return _BUILTIN_LABELS.get(mode_id, mode.get("name") or "Mode")


def _mnemonic_title(label: str, mnemonic: str) -> str:
    index = label.casefold().find(mnemonic.casefold()) if mnemonic else -1
    title = []
    for i, char in enumerate(label):
        if i == index:
            title.append("&")
        title.append("&&" if char == "&" else char)
    return "".join(title)


def create_chooser_menu(modes: list[dict], target_language: str, show_hotkeys: bool) -> QMenu:
    menu = QMenu()
    for mode in modes:
        if not mode.get("enabled", True):
            continue
        label = mode_label(mode, target_language)
        mnemonic = _BUILTIN_MNEMONICS.get(mode.get("id"), next((char.upper() for char in label if char.isalpha()), ""))
        title = _mnemonic_title(label, mnemonic)
        hotkey = (mode.get("hotkey") or "").strip()
        suffix = f"\t{hotkey}" if show_hotkeys and hotkey else ""
        action = QAction(title + suffix, menu)
        action.setData(mode.get("id"))
        menu.addAction(action)
    return menu


def chooser_position(menu: QMenu, anchor: QPoint, position: str) -> QPoint:
    menu.ensurePolished()
    size = menu.sizeHint()
    screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
    if screen is None:
        return anchor
    bounds = screen.availableGeometry()
    if position == "center":
        point = QPoint(bounds.center().x() - size.width() // 2, bounds.center().y() - size.height() // 2)
    elif position == "top":
        point = QPoint(bounds.center().x() - size.width() // 2, bounds.top() + 16)
    elif position == "bottom":
        point = QPoint(bounds.center().x() - size.width() // 2, bounds.bottom() - size.height() - 16)
    elif position == "cursor":
        point = anchor + QPoint(12, 12)
    else:
        point = anchor - QPoint(size.width() // 2, size.height() + 8)
    return QPoint(
        min(max(point.x(), bounds.left() + 8), bounds.right() - size.width() - 8),
        min(max(point.y(), bounds.top() + 8), bounds.bottom() - size.height() - 8),
    )
