"""Pick authorized research models. Opening this dialog makes no provider requests."""
from dataclasses import replace

from jester_core import settings, speedtest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout,
)

from .research_models import ROLES, select


class ResearchDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Research models")
        self.resize(540, 430)
        self.saved = speedtest.saved()
        self.choices = {}
        layout = QVBoxLayout(self)
        self.note(layout, "Readers receive tasks and page text. The coordinator receives your goal and reports. "
                  "Saving authorizes both choices for each role. A provider may route to another host. "
                  "Leave the primary empty to keep the planner chain. Pinning a model disables that role’s fallbacks.")
        self.note(layout, "Use Settings → Models to measure models. An alternative needs the same provider, "
                  "at least 20% less time on the short test and no higher input or output token rates. "
                  "Speed does not measure answer quality. Measurements expire after seven days.")
        options = set(cfg.roles.get("planner", [])) | set(self.saved)
        for role, _ in ROLES:
            options.update(cfg.browser.get(role + suffix, "") for suffix in ("_model", "_alternate"))
        form = QFormLayout()
        layout.addLayout(form)
        for role, label in ROLES:
            for suffix, desc, default in (("_model", "", "Planner chain"), ("_alternate", " alternative", "Off")):
                key = role + suffix
                box = QComboBox()
                box.setAccessibleName(label + desc)
                box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                box.setMinimumContentsLength(15)
                box.addItem(default, "")
                for ref in sorted(options - {""}):
                    if ref == cfg.browser.get(key) or ref.partition(":")[0] in cfg.providers:
                        box.addItem(ref, ref)
                box.setCurrentIndex(max(0, box.findData(cfg.browser.get(key, ""))))
                self.choices[key] = box
                form.addRow(label + desc, box)
                box.currentIndexChanged.connect(self.refresh)
        self.preview = self.note(layout, "")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.refresh()

    @staticmethod
    def note(layout, text):
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setText(text)
        layout.addWidget(label)
        return label

    def values(self):
        return {key: box.currentData() for key, box in self.choices.items()}

    def refresh(self):
        for box in self.choices.values():
            box.setToolTip(box.currentText())
        proposed = replace(self.cfg, browser={**self.cfg.browser, **self.values()})
        _, note = select(proposed, self.saved)
        self.preview.setText(note or "Automatic model changes are off. No tests or tasks run here.")

    def save(self):
        try:
            settings.save(self.cfg, {"browser." + key: value for key, value in self.values().items()})
        except (OSError, ValueError):
            self.preview.setText("Could not save these models. Check Settings → Advanced and file permissions.")
            return
        self.accept()
