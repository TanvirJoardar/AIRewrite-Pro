from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap

LIGHT = dict(bg="#F4F5FA", surface="#FFFFFF", surface2="#EEF0F7", border="#DFE2EC", text="#1B1D27", muted="#6A7088",
             accent="#5B63F5", accent_hover="#4A52E0", accent_soft="#E8EAFF", ok="#059669", warn="#B45309", err="#DC2626",
             side="#ECEEF6", side_sel="#FFFFFF")
DARK = dict(bg="#15161C", surface="#1E2029", surface2="#272A35", border="#343847", text="#E9EAF0", muted="#9AA0B4",
            accent="#7C83FF", accent_hover="#9399FF", accent_soft="#2B2E52", ok="#34D399", warn="#FBBF24", err="#F87171",
            side="#101117", side_sel="#1E2029")


def is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def colors() -> dict:
    return DARK if is_dark() else LIGHT


def _check_png() -> str:
    """White tick used inside checked checkboxes (QSS can only reference image files)."""
    path = Path(tempfile.gettempdir()) / "airewrite_check.png"
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor("white"), 4.5)
    pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawPolyline([QPoint(9, 19), QPoint(15, 25), QPoint(27, 11)])
    p.end()
    pm.save(str(path), "PNG")
    return path.as_posix()


def _dropdown_arrow(c: dict, opened: bool = False) -> str:
    direction = "up" if opened else "down"
    path = Path(tempfile.gettempdir()) / f"airewrite_dropdown_{c['muted'].lstrip('#')}_{direction}.png"
    pm = QPixmap(10, 7)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(c["muted"]), 1.4)
    pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    points = [QPoint(2, 2), QPoint(5, 5), QPoint(8, 2)] if not opened else [QPoint(2, 5), QPoint(5, 2), QPoint(8, 5)]
    p.drawPolyline(points)
    p.end()
    pm.save(str(path), "PNG")
    return path.as_posix()


def qss(c: dict | None = None) -> str:
    c = c or colors()
    tick = _check_png()
    arrow = _dropdown_arrow(c)
    arrow_up = _dropdown_arrow(c, opened=True)
    return f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif; font-size: 10pt; color: {c['text']}; }}
QMainWindow, QWidget#root {{ background: {c['bg']}; }}
QWidget#page {{ background: transparent; }}
QToolTip {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px 8px; }}

QListWidget#nav {{ background: {c['side']}; border: none; outline: none; padding: 14px 10px; }}
QListWidget#nav::item {{ padding: 10px 14px; border-radius: 8px; margin: 2px 0; color: {c['muted']}; }}
QListWidget#nav::item:hover {{ background: {c['surface2']}; color: {c['text']}; }}
QListWidget#nav::item:selected {{ background: {c['side_sel']}; color: {c['accent']}; font-weight: 600; }}

QLabel#h1 {{ font-size: 19pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 11.5pt; font-weight: 600; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#hint {{ color: {c['muted']}; font-size: 9pt; }}
QLabel#brand {{ font-size: 13pt; font-weight: 700; color: {c['text']}; padding: 6px 14px 10px 14px; }}

QFrame#card {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QFrame#card QLabel {{ background: transparent; }}
QFrame#cardAccent {{ background: {c['accent_soft']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QFrame#cardAccent QLabel {{ background: transparent; }}
QFrame#footer {{ background: {c['surface']}; border-top: 1px solid {c['border']}; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{
  background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 7px 10px;
  selection-background-color: {c['accent']}; selection-color: white; }}
QKeySequenceEdit {{ background: transparent; border: none; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{ border: 1px solid {c['accent']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url({arrow}); width: 10px; height: 7px; }}
QComboBox::down-arrow:on {{ image: url({arrow_up}); }}
QSpinBox {{ padding-right: 30px; }}
QSpinBox::up-button, QSpinBox::down-button {{
  subcontrol-origin: border; subcontrol-position: top right; width: 24px;
  background: {c['surface']}; border-left: 1px solid {c['border']}; border-right: 1px solid {c['border']}; }}
QSpinBox::up-button {{ border-top: 1px solid {c['border']}; border-bottom: 1px solid {c['border']}; border-top-right-radius: 7px; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom: 1px solid {c['border']}; border-bottom-right-radius: 7px; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {c['surface2']}; }}
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
  background: {c['accent_soft']}; border-left-color: {c['accent']}; }}
QSpinBox[focused="true"]::up-button {{ border-top-color: {c['accent']}; border-right-color: {c['accent']}; }}
QSpinBox[focused="true"]::down-button {{ border-right-color: {c['accent']}; border-bottom-color: {c['accent']}; }}
QSpinBox::up-arrow {{ image: url({arrow_up}); width: 10px; height: 7px; }}
QSpinBox::down-arrow {{ image: url({arrow}); width: 10px; height: 7px; }}
QComboBox QAbstractItemView {{ background: {c['surface']}; border: 1px solid {c['border']}; selection-background-color: {c['accent_soft']};
  selection-color: {c['text']}; outline: none; padding: 4px; }}
QListWidget#modes {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 6px; outline: none; }}
QListWidget#modes::item {{ padding: 9px 10px; border-radius: 7px; }}
QListWidget#modes::item:selected {{ background: {c['accent_soft']}; color: {c['text']}; }}

QPushButton {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 8px 16px; }}
QPushButton:hover {{ background: {c['surface2']}; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton#primary {{ background: {c['accent']}; border: 1px solid {c['accent']}; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: {c['accent_hover']}; }}
QPushButton#primary:disabled {{ background: {c['border']}; border-color: {c['border']}; color: {c['muted']}; }}
QPushButton#link {{ border: none; background: transparent; color: {c['accent']}; padding: 4px 6px; }}
QPushButton#link:hover {{ text-decoration: underline; background: transparent; }}

QCheckBox {{ spacing: 10px; padding: 4px 0; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {c['border']}; background: {c['surface']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url({tick}); }}
QProgressBar {{ background: {c['surface2']}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 2px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 6px; }}
QMenu::item {{ padding: 7px 22px 7px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {c['accent_soft']}; }}
QMenu::item:disabled {{ color: {c['muted']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 5px 8px; }}
"""
