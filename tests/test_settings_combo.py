import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from airewrite.ui.settings import _WheelSafeComboBox


def test_wheel_does_not_change_closed_settings_dropdown():
    app = QApplication.instance() or QApplication([])
    combo = _WheelSafeComboBox()
    combo.addItems(["first", "second"])
    combo.setCurrentIndex(0)
    event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
        Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False,
    )

    QApplication.sendEvent(combo, event)

    assert combo.currentIndex() == 0
