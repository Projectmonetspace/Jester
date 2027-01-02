"""The About page: what Jester is, where its code and credits are, and who makes it."""
from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainter
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import __version__, look, updater
from .hud import theme as t
from .widgets import Later, button, label

SOURCE = "https://github.com/Projectmonetspace/Jester"
LINKS = (("Source code and licence", SOURCE), ("Credits", f"{SOURCE}/blob/main/NOTICE.md"),
         ("Privacy: what goes where", f"{SOURCE}/blob/main/docs/PRIVACY.md"),
         ("Guide for Codex, Claude Code and other connected programs", f"{SOURCE}/blob/main/spec/agent-guide.md"),
         ("Report a problem", f"{SOURCE}/issues/new/choose"))


class LinkRow(QPushButton):
    def __init__(self, text: str, url: str) -> None:
        super().__init__(text)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(url)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QPushButton { max-height: 100px; min-height: 0; border: 0; }")
        self.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(320, 48)

    minimumSizeHint = sizeHint

    def paintEvent(self, _e: Any) -> None:  # noqa: N802
        p = QPainter(self)
        r = QRectF(self.rect())
        p.fillRect(QRectF(0, r.bottom() - 1, r.width(), 1), QColor(*t.LINE))
        p.setFont(look.font(15, QFont.Weight.Medium))
        p.setPen(QColor(t.TEXT))
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        look.draw_icon(p, "chevron-right", QRectF(r.right() - 22, r.center().y() - 9, 18, 18),
                       t.TEXT if self.underMouse() else t.NAV)
        p.end()


def _connected() -> str:
    """On Windows a program's files can't be replaced while it runs, so the connector that Codex and the others started ends with an update."""
    from . import agent_home
    names = [str(v.get("name") or k) for k, v in agent_home.programs().items()] if sys.platform == "win32" else []
    return f" If {' or '.join(names)} is open, start it again afterwards to use Jester there. Its configuration stays." if names else ""


class UpdateBox(QWidget):
    """Look for a new version, get it, restart into it, go back. Each is a click."""

    def __init__(self) -> None:
        super().__init__()
        self.on_restart: Callable[[], None] = lambda: None   # quits Jester
        self.not_now: Callable[[], str] = lambda: ""         # why Jester can't restart this moment
        self.offer: updater.Offer | None = None
        self._busy = self._stop = False
        self._shown = -1
        self._later = Later(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.note = label("")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.main = button("Check for updates", self.check)
        self.main.setAutoDefault(False)
        self.stop = button("Stop", self._halt)
        self.back = button("", self._ask_back)
        self.free = button("", self._free, "link")
        row = QHBoxLayout()
        row.setSpacing(8)
        for w in (self.main, self.stop, self.back, self.free):
            row.addWidget(w)
        row.addStretch(1)
        lay.addWidget(self.note)
        lay.addWidget(self.bar)
        lay.addLayout(row)
        self.show_state()

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        if not self._busy and not e.spontaneous():      # what is ready or kept can have changed since this was built
            self.show_state()

    def show_state(self, text: str = "") -> None:
        now, back = updater.ready(), updater.previous()
        if now and not text:
            text = f"Jester {now} is ready. Restarting takes about half a minute; your settings, keys and memories stay." + _connected()
        self.note.setText(text)
        self.note.setVisible(bool(text))
        self.bar.setVisible(self._busy)
        self.stop.setVisible(self._busy)
        self.main.setVisible(not self._busy)
        offer = self.offer
        name, do = "Check for updates", self.check
        if now:
            name, do = f"Restart as {now}", self.restart
        elif offer is not None and offer.name and not updater.cannot(updater.root()):
            name, do = f"Get {offer.version} ({offer.size / 1e6:.0f} MB)", self.get
        elif offer is not None:
            name, do = "Open the download page", lambda: QDesktopServices.openUrl(QUrl(offer.page))
        self.main.setText(name)
        self.main.clicked.disconnect()
        self.main.clicked.connect(lambda: do())
        self.back.setText(f"Go back to {back}")
        self.back.setVisible(bool(back) and not self._busy)
        self.free.setText(f"Remove {back}")
        self.free.setVisible(bool(back) and not self._busy)

    def _run(self, work: Callable[[], str]) -> None:
        if self._busy:
            return
        self._busy, self._stop = True, False
        self.bar.setRange(0, 0)
        self.show_state("One moment…")

        def go() -> None:
            try:
                text = work()
            except updater.Stopped:
                text = "Stopped. Nothing was changed."
            except updater.UpdateError as e:
                text = str(e)
            except Exception as e:                  # the page must never stay busy
                text = f"That didn't work ({type(e).__name__}). Nothing was changed."
            self._later.call.emit(lambda: self._done(text))
        threading.Thread(target=go, name="jester-update", daemon=True).start()

    def _done(self, text: str) -> None:
        self._busy = False
        self.show_state(text)

    def _halt(self) -> None:
        self._stop = True
        self.note.setText("Stopping…")

    def check(self) -> None:
        def work() -> str:
            self.offer = offer = updater.look()
            if offer is None:
                return f"You have the newest version ({__version__})."
            why = updater.cannot(updater.root()) or ("" if offer.name else "It has no download for this computer yet.")
            return f"Jester {offer.version} is out. You have {__version__}." + (f" {why}" if why else "")
        self._run(work)

    def get(self) -> None:
        offer = self.offer
        if offer is None:
            return

        def step(text: str, part: float) -> None:
            def show() -> None:
                if self._busy and not self._stop:
                    loading = text == "Downloading"
                    self.bar.setRange(0, 100 if loading else 0)
                    self.bar.setValue(int(part * 100))
                    self.note.setText(f"{text}… {part:.0%}" if loading else f"{text}…")
            if text != "Downloading" or int(part * 100) != self._shown:
                self._shown = int(part * 100)
                self._later.call.emit(show)
        self._shown = -1

        def work() -> str:
            updater.get(offer, step, lambda: self._stop)
            return ""
        self._run(work)

    def restart(self) -> None:
        self._leave(updater.install)

    def _leave(self, start: Callable[[], Any]) -> None:
        why = self.not_now()
        if not why:
            try:
                start()
            except updater.UpdateError as e:
                why = str(e)
        if why:
            self.show_state(why)
        else:
            self.on_restart()

    def _ask_back(self) -> None:
        if self.back.text().startswith("Go back"):
            self.note.setText(f"Jester restarts as {updater.previous()}. Your settings, keys and memories stay; something new in {__version__} may be missing.")
            self.note.show()
            self.back.setText("Restart now")
        else:
            self._leave(updater.go_back)

    def _free(self) -> None:
        updater.forget_previous()
        self.show_state("Removed. You can't go back any more until the next update.")


class AboutPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("pane")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 16)
        lay.setSpacing(0)
        lay.addLayout(self._sign(look.balls_pixmap(44), "Jester", "big", f"Version {__version__}", 16))
        lay.addSpacing(24)
        what = label("An open-source assistant that sees your screen and does what you ask, with the AI model you choose.")
        what.setMaximumWidth(560)
        lay.addWidget(what)
        lay.addSpacing(20)
        self.updates = UpdateBox()
        self.updates.setMaximumWidth(560)
        lay.addWidget(self.updates)
        lay.addSpacing(20)
        for text, url in LINKS:
            row = LinkRow(text, url)
            row.setMaximumWidth(560)
            lay.addWidget(row)
        lay.addSpacing(40)
        lay.addLayout(self._sign(look.monet_mark(56), "Project Monet", "name",
                                 look.link("projectmonet.org", "https://projectmonet.org"), 20))
        lay.addStretch(1)

    @staticmethod
    def _sign(pm: Any, name: str, style: str, sub: str, gap: int) -> QHBoxLayout:
        row, text = QHBoxLayout(), QVBoxLayout()
        row.setSpacing(gap)
        pic = label()
        pic.setPixmap(pm)
        row.addWidget(pic)
        text.setSpacing(2)
        text.addWidget(label(name, style, False))
        second = label(sub, "dim", False)
        second.setOpenExternalLinks(True)
        text.addWidget(second)
        row.addLayout(text, 1)
        return row
