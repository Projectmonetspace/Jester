"""For test_workers.py: two buttons that change places once a file appears, and what was really pressed."""
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

app = QApplication(sys.argv)
folder = Path(sys.argv[1])
w = QWidget()
w.setWindowTitle("Moving")
box = QVBoxLayout(w)
buttons = [QPushButton(t) for t in sys.argv[2:4]]
for b in buttons:
    b.setMinimumHeight(80)
    b.clicked.connect(lambda _=False, b=b: (folder / "pressed").write_text(b.text(), encoding="utf-8"))
    box.addWidget(b)


def look():
    if (folder / "swap").exists() and box.itemAt(0).widget() is buttons[0]:
        box.removeWidget(buttons[0])
        box.addWidget(buttons[0])
        w.update()
        QTimer.singleShot(100, lambda: (folder / "swapped").touch())


t = QTimer()
t.timeout.connect(look)
t.start(20)
w.resize(400, 200)
w.show()
sys.exit(app.exec())
