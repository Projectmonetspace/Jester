"""The setup window: which model does each job (Models), and your keys (Providers).

It opens on Models, or on Providers when no key is saved yet. Every model name on it comes from the config in force,
so what you read is what Jester sends. Opening it, searching, filtering, sorting and choosing cost nothing: only
"Measure speed" and "Test this model" ask a model to answer, and both show the cost first.
"""
from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from jester_core import catalogue, keys, onboard, slots
from jester_core import config as jconfig
from jester_core.secrets import get_secret
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .hud.theme import BALLS, STATE_COLORS

STYLE = """
QDialog { background: #12121A; }
QLabel { color: #E8E8EE; font-size: 13px; }
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#dim { color: #A3A3B2; font-size: 12px; }
QLabel#status { color: #E8E8EE; font-size: 13px; padding: 8px 10px; background: rgba(255,255,255,0.05);
                border-radius: 10px; }
QLineEdit { background: rgba(255,255,255,0.07); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
            border-radius: 10px; padding: 8px 10px; font-size: 13px; selection-background-color: #A78BFA; }
QLineEdit:focus { border-color: #A78BFA; }
QListWidget { background: rgba(255,255,255,0.04); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.10);
              border-radius: 12px; padding: 4px; font-size: 13px; outline: 0; }
QListWidget::item { padding: 9px 10px; border-radius: 8px; margin: 2px; }
QListWidget::item:selected { background: rgba(167,139,250,0.28); color: #FFFFFF; }
QListWidget::item:hover:!selected { background: rgba(255,255,255,0.06); }
QPushButton { background: rgba(255,255,255,0.09); color: #F4F4F6; border: 0; border-radius: 10px;
              padding: 8px 14px; font-size: 13px; }
QPushButton:hover { background: rgba(255,255,255,0.16); }
QPushButton:disabled { color: #6B6B78; }
QPushButton#primary { background: #7C5CF0; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #8D70F5; }
QPushButton#primary:disabled { background: rgba(124,92,240,0.35); }
QCheckBox { color: #A3A3B2; font-size: 12px; }
QComboBox { background: rgba(255,255,255,0.07); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
            border-radius: 10px; padding: 7px 10px; font-size: 13px; }
QComboBox:focus { border-color: #A78BFA; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView { background: #1C1C26; color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
                              selection-background-color: rgba(167,139,250,0.35); outline: 0; padding: 4px; }
QPushButton:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #C4B5FD; }
QSpinBox, QDoubleSpinBox { background: rgba(255,255,255,0.07); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
            border-radius: 10px; padding: 6px 8px; font-size: 13px; }
QLabel#warn { color: #FBBF24; font-size: 13px; }
QWidget#pane { background: transparent; }
QScrollArea { background: transparent; }
QFrame#card, QFrame#picked { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.10); border-radius: 12px; }
QFrame#picked { border-color: #C4B5FD; }
QFrame#details { background: rgba(255,255,255,0.05); border-radius: 10px; }
QPushButton#pick { text-align: left; padding: 8px 10px; font-size: 12px; border: 1px solid rgba(255,255,255,0.12); border-radius: 12px; }
QPushButton#pick:focus { border-color: #C4B5FD; }
QPushButton#tab { background: transparent; border-radius: 0; border-bottom: 2px solid transparent; color: #A3A3B2; padding: 7px 10px; }
QPushButton#tab:checked { color: #FFFFFF; border-bottom: 2px solid #A78BFA; }
QPushButton#tab:focus { border: 1px solid #C4B5FD; }
QPushButton#chip { border: 1px solid rgba(255,255,255,0.16); border-radius: 14px; padding: 5px 12px; background: transparent; }
QPushButton#chip:checked { background: rgba(167,139,250,0.30); border-color: #C4B5FD; }
QPushButton#chip:focus { border: 1px solid #FFFFFF; }
QPushButton#link { background: transparent; color: #C4B5FD; padding: 5px 6px; }
QListView#models { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.10); border-radius: 12px; outline: 0; font-size: 13px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.22); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: transparent; height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; }
QScrollBar::handle:horizontal { background: rgba(255,255,255,0.22); border-radius: 4px; min-width: 30px; }
"""


class SetupWindow(QDialog):
    def __init__(self, cfg: jconfig.Config | None = None, on_saved: Callable[[], None] | None = None,
                 on_mic: Callable[[bool], None] = lambda on: None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from .models_page import ModelsPage            # these use STYLE's names; imported late, tools_window reads STYLE
        from .providers_page import ProvidersPage
        from .voice_page import VoicePage

        self.setWindowTitle("Jester setup")
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setSizeGripEnabled(True)
        self.setStyleSheet(STYLE)
        self.setMinimumSize(520, 480)
        self.resize(1040, 900)
        self.cfg = cfg or jconfig.load()
        self.on_saved = on_saved

        dots = "".join(f'<span style="color:{c}">●</span>' for c in BALLS)
        title = QLabel(f"{dots}&nbsp; Set up Jester")
        title.setObjectName("title")
        head = QHBoxLayout()
        head.addWidget(title)
        head.addStretch(1)
        self.page_btns: list[QPushButton] = []
        group = QButtonGroup(self)
        for i, name in enumerate(("Models", "Providers", "Voice")):
            b = QPushButton(name)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, i=i: self.show_page(i))
            group.addButton(b)
            head.addWidget(b)
            self.page_btns.append(b)

        self.line = QLabel()
        self.line.setObjectName("dim")
        self.line.setWordWrap(True)
        self.status = QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.linkActivated.connect(self._link)
        self.status.hide()

        self.models = ModelsPage(lambda: self.cfg, self._saved, self.say)
        self.providers = ProvidersPage(lambda: self.cfg, self._saved, self.say, self._key_added)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.models)
        self.pages.addWidget(self.providers)
        self.voice = VoicePage(lambda: self.cfg, self._saved, self.say, on_mic)
        self.pages.addWidget(self.voice)
        self._ask_voice = onboard.needs_setup(self.cfg)     # a first setup also asks how you want to talk

        done = QPushButton("Done")
        done.setAutoDefault(False)
        done.clicked.connect(self._done)
        note = QLabel("Jester sends screen text, and screenshots when the model can see them, to the models you choose.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        foot = QHBoxLayout()
        foot.addWidget(note, 1)
        foot.addWidget(done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)
        lay.addLayout(head)
        lay.addWidget(self.line)
        lay.addWidget(self.status)
        lay.addWidget(self.pages, 1)
        lay.addLayout(foot)
        self._started = False
        self._fill_line()
        if slots.now(self.cfg, "planner").ref:
            self.show_page(0)
        else:
            self.show_page(1)
            self.say("Add a key to start. One OpenRouter key gives you every model, paid per use; Gemini and Groq have "
                     "free tiers.", "info")
            if not any(r.source for r in keys.rows(self.cfg)[0]):
                self.providers.edit("openrouter")

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        if not self._started:
            self._started = True
            QTimer.singleShot(0, self.models.open_list)      # free list calls, and only when the cache is a day old

    def _done(self) -> None:
        if self._ask_voice and not onboard.needs_setup(self.cfg):
            self.show_page(2)
        elif self.pages.currentIndex() == 2 and self.voice.hindi_open():
            self.voice.ask_hindi()
        else:
            self.accept()

    def show_page(self, i: int) -> None:
        self.pages.setCurrentIndex(i)
        self.page_btns[i].setChecked(True)
        if i == 2:
            self._ask_voice = False
            self.status.hide()
            self.voice.asked()
        self.line.setVisible(i == 1)              # the Models page shows the same with a Change button each

    def say(self, text: str, tone: str = "info") -> None:
        color, mark = {"ok": (STATE_COLORS["done"], "✓"), "warn": (STATE_COLORS["approval"], "!"),
                       "error": (STATE_COLORS["error"], "✕")}.get(tone, (STATE_COLORS["thinking"], "●"))
        self.status.setText(f'<span style="color:{color}">{mark}</span>&nbsp; {text}')
        self.status.show()

    def _fill_line(self) -> None:
        self.line.setText(html.escape(slots.line(self.cfg)))

    def _saved(self, path: Any = None) -> None:
        """Something changed: read the config again, show it, and tell the running app."""
        self.cfg = jconfig.load(path or self.cfg.source or None)
        self._fill_line()
        self.models.reload()
        self.providers.reload()
        self.voice.reload()
        if self.on_saved:
            self.on_saved()

    def _key_added(self, pid: str, check: keys.Check) -> None:
        """A first key should be enough to start; after that, your choices are yours."""
        said = self.status.text()
        name = catalogue.provider_name(pid, self.cfg.providers.get(pid))
        if pid == "openrouter":
            self.models.has_credits = check.has_credits
            if not check.has_credits and slots.current_preset(self.cfg) not in ("instant-free", "local-free"):
                self._saved(slots.use_preset(self.cfg, "instant-free"))
                planner = slots.now(self.cfg, "planner")
                if planner.ref.split(":", 1)[0] != "openrouter" and not get_secret("GEMINI_API_KEY"):
                    free = next((m for labels, m in self.models.picks if "free" in labels), None)
                    if free is not None:
                        self._saved(slots.choose(self.cfg, "planner", free.ref))
                        if not slots.accepts(self.cfg, "grounder", free):
                            self._saved(slots.choose(self.cfg, "grounder", free.ref))
                self.say("This account has no credits, so Jester uses free models for now (they have a daily limit). "
                         f'{html.escape(slots.line(self.cfg))}. <a style="color:#C4B5FD" '
                         'href="https://openrouter.ai/credits">Add credits</a> to use the others.'
                         + self.providers.session_note(), "warn")
        elif pid == "gemini" and not slots.now(self.cfg, "planner").ref.startswith("openrouter:"):
            self._saved(onboard.save_roles(onboard.gemini_only_roles(), self.cfg.source or None))
            self.say(f"{name} key saved. {html.escape(slots.line(self.cfg))}.{self.providers.session_note()}",
                     "warn" if self.providers.pending else "ok")
        self.models.refresh()
        if slots.now(self.cfg, "planner").ref:
            if said and pid == "openrouter":
                self.show_page(0)
        elif pid != "sarvam":
            self.show_page(0)
            self.models.search.setText(f"{pid}:")
            self.say(f"{name} is ready. Now choose one of its models as the planner.", "info")

    def _link(self, url: str) -> None:
        if url == "jester:save-file":
            self.providers.save_file()
        else:
            QDesktopServices.openUrl(QUrl(url))


def run_setup(cfg: jconfig.Config | None = None) -> int:
    """`jester setup`: the window on its own."""
    from .app import ensure_qapp, jester_icon

    app = ensure_qapp()
    w = SetupWindow(cfg)
    w.setWindowIcon(jester_icon())
    w.show()
    w.raise_()
    w.activateWindow()
    w.finished.connect(app.quit)
    return app.exec()
