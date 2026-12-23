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
    QDialog,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import look
from .hud import theme as th
from .shell import Shell
from .widgets import scrolled

STYLE = look.STYLE


class SetupWindow(QDialog):
    def __init__(self, cfg: jconfig.Config | None = None, on_saved: Callable[[], None] | None = None,
                 on_mic: Callable[[bool], None] = lambda on: None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from .models_page import ModelsPage            # these use STYLE's names; imported late, tools_window reads STYLE
        from .about_page import AboutPage
        from .providers_page import ProvidersPage
        from .voice_page import VoicePage

        self.setWindowTitle("Jester setup")
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setSizeGripEnabled(True)
        look.dress(self)
        self.setMinimumSize(520, 480)
        self.resize(1240, 900)
        self.cfg = cfg or jconfig.load()
        self.on_saved = on_saved

        self.shell = Shell("Set up Jester", "Jester sees your screen and does what you ask, with the AI model you choose",
                           look.monet_mark(56),
                           "Jester sends screen text, and screenshots when the model can see them, to the models you choose.")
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
        self.voice = VoicePage(lambda: self.cfg, self._saved, self.say, on_mic)
        for name, icon, page in (("Models", "brain", self.models), ("Providers", "key-round", self.providers),
                                 ("Voice", "mic", scrolled(self.voice))):
            self.shell.add_page(name, icon, page)
        self.shell.add_page("About Jester", "info", scrolled(AboutPage()), low=True)
        self.shell.on_page = self.show_page
        self.pages, self.page_btns = self.shell.pages, self.shell.rows
        self._ask_voice = onboard.needs_setup(self.cfg)     # a first setup also asks how you want to talk

        done = QPushButton("Done")
        done.setAutoDefault(False)
        done.clicked.connect(self._done)
        # What just happened stays in sight, next to Done, wherever the page is scrolled.
        said = QWidget()
        text = QVBoxLayout(said)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        text.addWidget(self.status)
        text.addWidget(self.line)
        self.shell.add_to_bar(said, 1)
        self.shell.add_to_bar(done)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.shell)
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
        self.shell.show_page(i)
        if i == 2:
            self._ask_voice = False
            self.status.hide()
            self.voice.asked()
        self.line.setVisible(i == 1)              # the Models page shows the same with a Change button each

    def say(self, text: str, tone: str = "info") -> None:
        color, mark = {"ok": (th.OK, "✓"), "warn": (th.WARN, "!"), "error": (th.BAD, "✕")}.get(tone, (th.NAV, "●"))
        self.status.setText(f'<span style="color:{color}">{mark}</span>&nbsp; {look.rich(text)}')
        self.status.show()

    def _fill_line(self) -> None:
        self.line.setText(html.escape(slots.line(self.cfg)))
        planner = slots.now(self.cfg, "planner")
        self.page_btns[0].set_sub(planner.name if planner.ref else "Not chosen yet")
        saved = list({r.key_env: r.name for rows in keys.rows(self.cfg)[::-1] for r in rows if r.source}.values())
        self.page_btns[1].set_sub(saved[0] if len(saved) == 1 else f"{len(saved)} keys" if saved else "No key yet")
        self.page_btns[2].set_sub("Hands-free" if self.voice.on() else "Hold a key to talk")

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
                         f'{html.escape(slots.line(self.cfg))}. <a style="color:{th.TEXT}" '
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
