"""Floating status pill. Never takes focus (so it can't break the user's text selection) and is click-through."""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPropertyAnimation, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..engine import Status
from ..winapi import set_noactivate

BG = QColor(24, 25, 33, 238)
BORDER = QColor(255, 255, 255, 28)
COLORS = {"working": QColor("#8B91FF"), "success": QColor("#34D399"), "error": QColor("#F87171"), "info": QColor("#60A5FA")}
HIDE_MS = {"success": 1600, "info": 3200, "error": 6500, "working": 60000}


class Toast(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._st: Status | None = None
        self._angle = 0.0
        self._pos_mode = "cursor"
        self._anchor: QPoint | None = None
        self._styled = False
        self._tf, self._df = QFont("Segoe UI", 10), QFont("Segoe UI", 9)
        self._tf.setBold(True)
        self._spin = QTimer(self, interval=16, timeout=self._tick)
        self._hide = QTimer(self, singleShot=True, timeout=self._fade_out)
        self._anim = QPropertyAnimation(self, b"windowOpacity", self, duration=140)
        self._anim.finished.connect(self._after_anim)
        self._fading_out = False

    # -- public ------------------------------------------------------------
    def show_status(self, st: Status, position: str = "cursor") -> None:
        self._st, self._pos_mode = st, position
        if not self.isVisible() or self._fading_out:
            self._anchor = QCursor.pos()
        self._layout()
        self._fading_out = False
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            if not self._styled:
                set_noactivate(int(self.winId()))
                self._styled = True
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity()); self._anim.setEndValue(1.0); self._anim.start()
        if st.kind == "working":
            self._spin.start()
        else:
            self._spin.stop()
        self._hide.start(HIDE_MS.get(st.kind, 3000))
        self.update()

    def hide_now(self) -> None:
        self._hide.stop(); self._spin.stop(); self.hide()

    # -- internals -----------------------------------------------------------
    def _layout(self) -> None:
        st = self._st
        pad, icon, gap = 16, 28, 12
        max_text = 300
        tm, dm = QFontMetrics(self._tf), QFontMetrics(self._df)
        tr = tm.boundingRect(QRect(0, 0, max_text, 400), Qt.TextWordWrap, st.text)
        dr = dm.boundingRect(QRect(0, 0, max_text, 400), Qt.TextWordWrap, st.detail) if st.detail else QRect()
        text_w = max(tr.width(), dr.width(), 120)
        h = max(pad * 2 + tr.height() + (dr.height() + 3 if st.detail else 0), 56)
        self._tr, self._dr = tr, dr
        self.resize(pad + icon + gap + text_w + pad + 4, h)
        scr = QGuiApplication.screenAt(self._anchor or QCursor.pos()) or QGuiApplication.primaryScreen()
        a = scr.availableGeometry()
        if self._pos_mode == "cursor" and self._anchor is not None:
            x, y = self._anchor.x() + 18, self._anchor.y() + 22
            if x + self.width() > a.right() - 8: x = self._anchor.x() - self.width() - 18
            if y + self.height() > a.bottom() - 8: y = self._anchor.y() - self.height() - 18
        else:
            x = a.center().x() - self.width() // 2
            y = a.top() + 36 if self._pos_mode == "top" else a.bottom() - self.height() - 56
        self.move(max(a.left() + 8, x), max(a.top() + 8, y))

    def _tick(self) -> None:
        self._angle = (self._angle + 7) % 360
        self.update()

    def _fade_out(self) -> None:
        self._fading_out = True
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity()); self._anim.setEndValue(0.0); self._anim.start()

    def _after_anim(self) -> None:
        if self._fading_out:
            self._spin.stop(); self.hide(); self._fading_out = False

    def paintEvent(self, _):
        if not self._st:
            return
        st = self._st
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(BG); p.setPen(QPen(BORDER, 1))
        p.drawRoundedRect(r, 14, 14)
        col = COLORS.get(st.kind, COLORS["info"])
        pad, size = 16, 28
        cx, cy = pad + size / 2, self.height() / 2
        ir = QRectF(cx - size / 2 + 3, cy - size / 2 + 3, size - 6, size - 6)
        if st.kind == "working":
            p.setPen(QPen(QColor(255, 255, 255, 30), 3)); p.setBrush(Qt.NoBrush); p.drawEllipse(ir)
            pen = QPen(col, 3); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
            p.drawArc(ir, int(-self._angle * 16), 110 * 16)
        else:
            p.setPen(Qt.NoPen); p.setBrush(QColor(col.red(), col.green(), col.blue(), 45)); p.drawEllipse(ir.adjusted(-3, -3, 3, 3))
            pen = QPen(col, 2.6); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen); p.setBrush(Qt.NoBrush)
            if st.kind == "success":
                p.drawPolyline([QPoint(int(cx - 6), int(cy + 1)), QPoint(int(cx - 2), int(cy + 5)), QPoint(int(cx + 7), int(cy - 5))])
            elif st.kind == "error":
                p.drawLine(int(cx), int(cy - 6), int(cx), int(cy + 1)); p.drawPoint(int(cx), int(cy + 6))
            else:
                p.drawLine(int(cx), int(cy - 1), int(cx), int(cy + 6)); p.drawPoint(int(cx), int(cy - 6))
        tx = pad + size + 12
        top = (self.height() - (self._tr.height() + (self._dr.height() + 3 if st.detail else 0))) / 2
        p.setFont(self._tf); p.setPen(QColor("white"))
        p.drawText(QRectF(tx, top, self.width() - tx - pad, self._tr.height() + 2), Qt.TextWordWrap, st.text)
        if st.detail:
            p.setFont(self._df); p.setPen(QColor(255, 255, 255, 150))
            p.drawText(QRectF(tx, top + self._tr.height() + 3, self.width() - tx - pad, self._dr.height() + 2), Qt.TextWordWrap, st.detail)
