"""Generates assets/icon.png and assets/icon.ico from the code-drawn logo. Replace them with your own artwork any time."""
import os, sys, pathlib
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from PySide6.QtWidgets import QApplication
from airewrite.ui.icons import make_pixmap
from PIL import Image

app = QApplication([])
(root / "assets").mkdir(exist_ok=True)
make_pixmap(256).save(str(root / "assets" / "icon.png"))
Image.open(root / "assets" / "icon.png").save(root / "assets" / "icon.ico", sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print("icons written")
