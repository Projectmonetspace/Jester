"""A bug report that a connected program writes and you send, or don't. Jester sends nothing: the button opens GitHub's own form in your browser, filled in."""
from __future__ import annotations

import platform
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from jester_core import spec
from jester_core.secrets import hide_secrets
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout

from . import __version__, look
from .hud.platform import exclude_from_capture
from .widgets import button, fit, label

SOURCE = "https://github.com/Projectmonetspace/Jester"
GUIDE = f"{SOURCE}/blob/main/spec/agent-guide.md"
MOST = {"tried": 600, "happened": 1500}


def guide() -> str:
    return spec.load_text("agent-guide.md")


def clean(text: str) -> str:
    """Without what never belongs in public. It can't know everything private: you read it before it goes anywhere."""
    return hide_secrets(text).replace(str(Path.home()), "~").strip()


def system() -> tuple[str, str]:
    """As the form names them: which system, and its version."""
    kind = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux (X11)")
    return kind, f"{platform.system()} {platform.release()} {platform.version() if sys.platform == 'win32' else ''}".strip()


def link(tried: str, happened: str, program: str) -> str:
    kind, version = system()
    return f"{SOURCE}/issues/new?" + urlencode({"template": "bug_report.yml", "asked": clean(tried), "happened": clean(happened), "system": kind,
                                                "version": __version__, "device": version, "model": f"External agent: {program}" if program else ""})


class Report(QDialog):
    """Shown without taking your keyboard away from what you do."""

    def __init__(self, tried: str, happened: str, program: str, over: Callable[[], Any] = lambda: None) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.program = program
        self.finished.connect(lambda _: over())
        self.setWindowTitle("Jester · Report a problem")
        self.setWindowIcon(look.app_icon())
        look.dress(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(10)
        lay.addWidget(label("Report a problem", "title"))
        lay.addWidget(label((f"{program} wrote this because something didn't work. " if program else "") + "Nothing is sent from here. Read it, and take out what is private: "
                            "a report on GitHub is public. The button opens GitHub's form in your browser with this text, and you send it there. That needs a GitHub account."))
        self.parts = {}
        for key, name, text in (("tried", "What should it do?", tried), ("happened", "What happened?", happened)):
            lay.addWidget(label(name))
            self.parts[key] = box = QPlainTextEdit(clean(text))
            box.setAccessibleName(name)
            box.setTabChangesFocus(True)
            lay.addWidget(box, 1 if key == "tried" else 2)
        lay.addWidget(label(f"Also in it: Jester {__version__}, {system()[1]}" + (f", {program}." if program else "."), "dim"))
        self.open_btn = button("Open on GitHub", self.send, "primary")
        self.copy_btn = button("Copy", self.copy)
        self.no_btn = button("Don't report", self.close)
        from .agents_page import _flow
        lay.addWidget(_flow(self.open_btn, self.copy_btn, self.no_btn))
        fit(self, 620, 560)

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        exclude_from_capture(int(self.winId()))

    def words(self) -> tuple[str, str]:
        return self.parts["tried"].toPlainText()[:MOST["tried"]], self.parts["happened"].toPlainText()[:MOST["happened"]]

    def send(self) -> None:
        QDesktopServices.openUrl(QUrl(link(*self.words(), self.program)))
        self.close()

    def copy(self) -> None:
        tried, happened = map(clean, self.words())
        QGuiApplication.clipboard().setText(f"What should it do?\n{tried}\n\nWhat happened?\n{happened}\n\nJester {__version__}, {system()[1]}"
                                            + (f", {self.program}" if self.program else ""))
