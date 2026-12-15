from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap


def _star(cx: float, cy: float, r: float) -> QPainterPath:
    """Four-point sparkle."""
    k = r * 0.22
    p = QPainterPath()
    p.moveTo(cx, cy - r)
    p.quadTo(cx + k, cy - k, cx + r, cy)
    p.quadTo(cx + k, cy + k, cx, cy + r)
    p.quadTo(cx - k, cy + k, cx - r, cy)
    p.quadTo(cx - k, cy - k, cx, cy - r)
    return p


def make_pixmap(size: int = 256, paused: bool = False) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    s = float(size)
    g = QLinearGradient(0, 0, s, s)
    if paused:
        g.setColorAt(0, QColor("#8A8FA3")); g.setColorAt(1, QColor("#5E6275"))
    else:
        g.setColorAt(0, QColor("#6366F1")); g.setColorAt(1, QColor("#A855F7"))
    p.setBrush(QBrush(g)); p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(s * .04, s * .04, s * .92, s * .92), s * .22, s * .22)
    p.setBrush(QColor("white"))
    p.drawPath(_star(s * .45, s * .56, s * .30))
    p.drawPath(_star(s * .73, s * .27, s * .13))
    p.drawPath(_star(s * .76, s * .70, s * .07))
    if paused:
        p.setBrush(QColor("#1B1D27")); p.setPen(QPen(QColor("white"), s * .02))
        p.drawEllipse(QPointF(s * .76, s * .76), s * .17, s * .17)
        p.setPen(Qt.NoPen); p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(s * .70, s * .69, s * .028, s * .14), 2, 2)
        p.drawRoundedRect(QRectF(s * .77, s * .69, s * .028, s * .14), 2, 2)
    p.end()
    return pm


def app_icon(paused: bool = False) -> QIcon:
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(make_pixmap(sz, paused))
    return ic
