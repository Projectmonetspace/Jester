"""A little app for test_workers.py: a field, a button, and what you did with them."""
import sys

from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

app = QApplication(sys.argv)
w = QWidget()
w.setWindowTitle("Orders")
box = QVBoxLayout(w)
field, button, said = QLineEdit(), QPushButton("Save order"), QLabel("Nothing saved")
field.setAccessibleName("Customer")
box.addWidget(field)
box.addWidget(button)
box.addWidget(said)


def save():
    said.setText(f"Saved for {field.text()}")
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        f.write(field.text())


button.clicked.connect(save)
w.resize(400, 200)
w.show()
sys.exit(app.exec())
