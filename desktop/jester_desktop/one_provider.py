"""“Use ChatGPT for all supported features”: what one provider would do, before it does, and the card that says it is so.
What it means is in core/jester_core/one.py."""
from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from jester_core import catalogue, one, slots, voice
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget,
)

from .hud import theme as th
from .look import link as look_link
from .widgets import button, label

SHORT = {"chatgpt": "ChatGPT"}


def short(cfg: Any, pid: str) -> str:
    return SHORT.get(pid) or catalogue.provider_name(pid, cfg.providers.get(pid))


class OneDialog(QDialog):
    """Every job, what would do it, and who gets what. Nothing changes before you press the button."""

    def __init__(self, cfg: Any, pid: str, cat: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cfg, self.pid, self.cat, self.name = cfg, pid, cat, short(cfg, pid)
        self.setWindowTitle(f"Use {self.name} for all supported features")
        self.resize(660, 620)
        outer = QVBoxLayout(self)
        outer.setSpacing(10)
        outer.addWidget(label(f"Use {self.name} for all supported features", "title"))
        outer.addWidget(label(f"{self.name} gets what you ask and what is on your screen. Nothing goes to any other AI provider, also when {self.name} "
                              "can't answer: Jester then tells you. You can go back to your own choice of models at any time."))
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("pane")
        self.grid = QGridLayout(inner)
        self.grid.setContentsMargins(0, 4, 8, 4)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)
        area.setWidget(inner)
        outer.addWidget(area, 1)
        self.again = button("Load its models again", self.load, "primary")
        self.asking = False
        outer.addWidget(self.again, 0, Qt.AlignmentFlag.AlignLeft)
        self.model, self.hear = QComboBox(), QComboBox()
        self.model.setAccessibleName("Model for everything")
        self.model.setPlaceholderText("No models yet")
        self.hear.setAccessibleName("What hears you")
        found = one.parts(cfg, pid, cat)
        for box, job in ((self.model, "plan"), (self.hear, "hear")):
            part = next(p for p in found if p.job == job)
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(32)
            for ref, words in part.others:
                box.addItem(words, ref)
            box.setCurrentIndex(max(0, box.findData(part.ref)))
            box.currentIndexChanged.connect(self.fill)
        self.cost = label("", "dim")
        self.cost.setTextFormat(Qt.TextFormat.RichText)
        self.cost.setOpenExternalLinks(True)
        outer.addWidget(self.cost)
        bb = QDialogButtonBox()
        self.go = bb.addButton(f"Use {self.name} for everything", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Not now", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self.rows: dict[str, tuple[Any, Any]] = {}
        self.fill()
        if not self.picked()[0]:
            self.load()

    def load(self) -> None:
        """Its models aren't here: ask for them now, so that nothing has to be done somewhere else first."""
        page = self.parent()
        if self.asking or not hasattr(page, "in_background"):
            return
        self.asking = True
        self.fill()
        cfg, pid = self.cfg, self.pid

        def got(_: Any) -> None:
            page.listed()
            self.asking, self.cat = False, catalogue.cached()
            part = next(p for p in one.parts(self.cfg, self.pid, self.cat) if p.job == "plan")
            try:
                self.model.blockSignals(True)
            except RuntimeError:                              # the window was closed meanwhile
                return
            self.model.clear()
            for ref, words in part.others:
                self.model.addItem(words, ref)
            self.model.setCurrentIndex(max(0, self.model.findData(part.ref)))
            self.model.blockSignals(False)
            self.fill()
        page.in_background(lambda: catalogue.load_again(cfg, pid), got)

    def picked(self) -> tuple[str, str]:
        return str(self.model.currentData() or ""), str(self.hear.currentData() or "")

    def fill(self) -> None:
        planner, hear = self.picked()
        found = one.parts(self.cfg, self.pid, self.cat, planner, hear)
        for a, b in self.rows.values():
            for x in (a, b):
                x.hide()                                      # gone at once, not a moment later
                x.deleteLater()
        self.rows = {}
        none = next(p.why for p in found if p.job == "plan")
        self.again.setVisible(not planner)
        self.again.setEnabled(not self.asking)
        self.model.setEnabled(bool(planner))
        same = [p for p in found if p.job in ("research", "coordinate", "helpers")]
        n = 0
        for p in found:
            if p in same[1:]:
                continue
            words = p.said(self.cfg)
            if not planner and p.job != "hear" and words and p.why == none:
                words = "Needs one of its models."            # the reason stands once, under Planning
            title = "Research, several tasks, helpers" if p in same else p.title
            if p.job in ("plan", "hear"):
                words = p.why if p.job == "hear" or not self.asking else f"Asking {self.name} for its models…"
            a = label(title, "name", False)
            b = label(words, "dim")
            if p.job in ("plan", "hear"):
                self.grid.addWidget(self.model if p.job == "plan" else self.hear, n, 1, Qt.AlignmentFlag.AlignLeft)
                self.grid.addWidget(a, n, 0, Qt.AlignmentFlag.AlignTop)
                b.setVisible(bool(words))
                self.grid.addWidget(b, n + 1, 1)
                n += 2
            else:
                self.grid.addWidget(a, n, 0, Qt.AlignmentFlag.AlignTop)
                self.grid.addWidget(b, n, 1)
                n += 1
            self.rows[p.job] = (a, b)
        speech = "Your voice stays on this computer." if not hear or hear.startswith("local:") else f"Your voice goes to {self.name}."
        more = f" {look_link('What OpenAI includes', one.LIMITS)}" if self.pid == "chatgpt" else ""
        self.cost.setText(html.escape(f"{speech} {one.charges(self.cfg, self.pid)}", quote=False) + more)
        self.go.setEnabled(bool(planner))


class OneCard(QFrame):
    """On top of Providers while one provider does everything."""

    def __init__(self, page: Any) -> None:
        super().__init__()
        self.page = page
        self.setObjectName("card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)
        self.text = label("", "name")
        lay.addWidget(self.text, 1)
        self.change = button("Change…", lambda: page.for_everything(one.active(page.cfg())))
        self.free = button("Choose models one by one", self.go_back)
        for b in (self.change, self.free):
            lay.addWidget(b)
        self.reload()

    def reload(self) -> None:
        cfg = self.page.cfg()
        pid = one.active(cfg)
        self.setVisible(bool(pid))
        if pid:
            name = short(cfg, pid)
            speech = voice.clouds(cfg)
            self.text.setText(f'<span style="color:{th.OK}">✓</span>&nbsp; {html.escape(name)} does everything: Jester uses no other AI provider. '
                              + ("Your voice goes there too." if speech else "Your voice stays on this computer." if slots.now(cfg, "stt").ref else "Voice is off."))

    def go_back(self) -> None:
        path = one.back(self.page.cfg())
        self.page.saved(path)
        self.page.say(f"Jester uses the models you had chosen before. {html.escape(slots.line(self.page.cfg()))}.", "ok")


def offer(page: Any, pid: str, done: Callable[[], None] | None = None) -> OneDialog:
    """Show it. What you choose is fetched first if it isn't here yet (speech on this computer, 40 MB), then saved in one go."""
    d = OneDialog(page.cfg(), pid, catalogue.cached(), page)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def save(hear: str, planner: str, note: str = "") -> None:
        try:
            page.saved(one.use(page.cfg(), pid, None, planner, hear))
        except (OSError, ValueError) as e:
            return page.say(html.escape(str(e)) or "Couldn't save it.", "error")
        page.say(f"{html.escape(d_name)} does everything it can from now on. {html.escape(slots.line(page.cfg()))}.{note}", "warn" if note else "ok")
        if done is not None:
            done()

    d_name = d.name

    def accepted() -> None:
        planner, hear = d.picked()
        if hear != one.DICTATION or voice.local_ready(hear):
            return save(hear, planner)
        page.say("Getting speech recognition for this computer (40 MB, once)…", "info")

        def get() -> Any:
            from jester_core import wake
            try:
                return wake.fetch_model(lang="early")
            except Exception as e:  # noqa: BLE001 - no network, a full disk
                return e

        def got(r: Any) -> None:
            if isinstance(r, Exception):
                return save("", planner, " Speech recognition couldn't be downloaded, so voice is off for now. Press Change to try again.")
            save(hear, planner)
        page.in_background(get, got)
    d.accepted.connect(accepted)
    d.open()
    return d
