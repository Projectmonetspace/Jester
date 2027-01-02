"""Tools → External agents: connect Codex, Claude Code and other programs, choose what each may do, and see what is true about each connection.

Every program has a card. What it is allowed is decided here and nowhere else; no tool of a program leads here.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from jester_core import settings
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from . import agent_home, agent_report, agent_tools, agent_work, client_files, clients, elevate
from .client_files import Trouble
from .widgets import FlowLayout, Later, button, label

log = logging.getLogger(__name__)
STAGES = ("found", "registered", "bridge", "connected", "listed", "called")
STAGE = {"found": "Found on this computer", "registered": "Registered in its configuration", "bridge": "Jester's connector answers", "connected": "The program connected",
         "listed": "It knows Jester's tools", "called": "It used a tool"}


def minutes(seconds: int) -> str:
    n = max(1, round(seconds / 60))
    return f"{n} min" if n < 60 else f"{n // 60} h {n % 60:02} min" if n % 60 else f"{n // 60} h"


def _when(t: float) -> str:
    then, now = time.localtime(t), time.localtime()
    return time.strftime("today %H:%M" if then[:3] == now[:3] else "%Y-%m-%d %H:%M", then)


def _head(lay: QVBoxLayout, text: str) -> None:
    lay.addSpacing(10)
    lay.addWidget(label(text, "name"))


def _flow(*items: QWidget) -> QWidget:
    w = QWidget()
    lay = FlowLayout(w)
    for i in items:
        lay.addWidget(i)
    return w


class Choice(QWidget):
    """A few big buttons, of which one holds."""

    def __init__(self, names: dict[str, str], chosen: Callable[[str], Any]) -> None:
        super().__init__()
        lay, group = QHBoxLayout(self), QButtonGroup(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.buttons: dict[str, QPushButton] = {}
        for key, name in names.items():
            self.buttons[key] = b = button(name, lambda key=key: chosen(key), "choice")
            b.setCheckable(True)
            group.addButton(b)
            lay.addWidget(b, 1)

    def show_choice(self, key: str) -> None:
        self.buttons[key].setChecked(True)

    @property
    def chosen(self) -> str:
        return next((k for k, b in self.buttons.items() if b.isChecked()), "")


class Card(QFrame):
    """One program."""

    def __init__(self, page: AgentsPage, client: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.page, self.client = page, client
        self.status = clients.Status(client)
        self.plan: clients.Plan | None = None
        self.bridge: str | None = None          # None: not tried since this window opened
        self.trouble = ""
        self.busy = ""
        self.panel: QWidget | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        self.title, self.state = label("", "name"), label("", "status")
        self.state.setAccessibleName("Connection")
        self.connect_btn = button("Connect", self.first, "primary")
        self.renew_btn = button("Renew access", self.renew, "primary")
        self.off_btn = button("Disconnect", self.disconnect_now)
        self.off_btn.setToolTip("Its access ends now, with everything it has running. It stays registered.")
        self.manage_btn = button("Manage", self.manage)
        self.manage_btn.setCheckable(True)
        lay.addWidget(self.title)
        lay.addWidget(self.state)
        lay.addWidget(_flow(self.connect_btn, self.renew_btn, self.off_btn, self.manage_btn))
        self.ask = QWidget()
        box = QVBoxLayout(self.ask)
        box.setContentsMargins(0, 4, 0, 0)
        self.lines = label("")
        self.lines.setTextFormat(Qt.TextFormat.PlainText)
        self.now = QCheckBox("Also give it access for 1 hour now")
        self.now.setChecked(True)
        self.sees = QCheckBox("Let it look at the window in front when it asks")
        self.sees.setToolTip("Without it, it works blind: it can open programs and press keys, and sees nothing. You can change this under Manage at any time.")
        self.go = button("Connect", self.apply, "primary")
        box.addWidget(self.lines)
        box.addWidget(self.now)
        box.addWidget(self.sees)
        box.addWidget(_flow(self.go, button("Cancel", self.cancel)))
        self.ask.hide()
        lay.addWidget(self.ask)
        self.note = label("", "dim")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.note.hide()
        lay.addWidget(self.note)
        self.todo = QWidget()
        box = QVBoxLayout(self.todo)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        _head(box, "What to do now")
        self.steps = label("")
        self.steps.setTextFormat(Qt.TextFormat.PlainText)
        self.steps.setAccessibleName("What to do now")
        box.addWidget(self.steps)
        box.addWidget(_flow(button("Copy the question", lambda: self.copy(clients.SAY, f"Copied. Paste it into {self.name} as your message."))))
        self.todo.hide()
        lay.addWidget(self.todo)
        self.lay = lay

    # ------------------------------------------------------------ what is true

    @property
    def link(self) -> Any:
        return self.page.link

    @property
    def program(self) -> Any:
        return self.link.programs.get(self.client) if self.link else None

    @property
    def name(self) -> str:
        return self.program.name if self.program else clients.of(self.client).name

    def action(self) -> str:
        """What its first button does: Connect, Replace old entry, Repair, Reconnect, Try again, or nothing."""
        s, p = self.status, self.program
        if clients.of(self.client).id == "custom":
            return ""
        if s.state in ("broken", "locked", "readonly", "unclear"):
            return "Try again"
        if s.state == "old":
            return "Replace old entry"
        if s.state in ("moved", "off", "twice"):
            return "Repair"
        if s.state == "none":
            return "Reconnect" if p else "Connect"
        return "" if p and agent_home.key_of(self.client) else "Reconnect"

    def stages(self) -> list[tuple[str, str, str]]:
        """(which, yes | no | unknown, in words). Each says only what was seen of it."""
        s, p = self.status, self.program
        last, name = p.last if p else {}, self.name
        custom = clients.of(self.client).id == "custom"
        out = [("found", "yes" if s.found else "unknown" if custom else "no", s.exe or ("Its configuration is there, its program wasn't found" if s.exists else
                "Jester doesn't know where it is" if custom else "Not found")),
               ("registered", "yes" if s.state == "ok" else "unknown" if custom else "no", clients._short(s.path) if s.state == "ok" and s.path else
                "You put the configuration there yourself" if custom else s.why or clients.STATES[s.state]),
               ("bridge", "unknown" if self.bridge is None else "no" if self.bridge else "yes", self.bridge or ("Not tried since this window opened" if self.bridge is None else
                "Tried by Jester itself. This says nothing about " + name))]
        here = bool(p and self.link.here(p))
        who = f"{last.get('name', '')} {last.get('version', '')}".strip()
        for key in ("connected", "listed", "called"):
            at = last.get(key)
            said = f"{who}, {_when(at)}" + (", connected now" if key == "connected" and here else f", {last['tool']}" if key == "called" and last.get("tool") else "") if at \
                else f"{name} hasn't done that yet"
            out.append((key, "yes" if at else "no", said))
        return out

    def refresh(self) -> None:
        s, p, act = self.status, self.program, self.action()
        on = bool(p and self.link.on(p))
        self.title.setText(self.name)
        if self.busy:
            said = self.busy
        elif p and p.unlike:
            said = f"Something that calls itself “{p.unlike}” used {self.name}'s connection. If that isn't {self.name}, press Repair under Manage → Advanced."
        elif act == "Try again":
            said = f"{clients.STATES[s.state]}: {s.why}. Nothing was changed."
        elif act and act != "Connect":
            said = (s.why or {"none": "Its configuration doesn't name Jester any more.", "ok": "It is registered, but its key is gone.",
                              "old": f"{self.name} still has the entry of an older Jester, which doesn't work any more."}.get(s.state, clients.STATES[s.state] + ".")) \
                + " " + {"moved": "One click lets it start the Jester that runs now.", "twice": "One click leaves one right entry.", "off": "One click switches it on.",
                         "old": "One click puts the right one in its place."}.get(s.state, "One click puts it right.") \
                + f" You don't have to open or edit any file: the rest of {self.name}'s settings stays as it is, and a copy is kept." \
                + ("" if p else " It also gets access for 1 hour. It can't see your screen unless you allow that afterwards, under Manage.")
        elif on:
            mode = self.link.current(p)
            said = f"Access for {minutes(p.left_s)} more. {agent_tools.RUNS[p.run]}, {agent_work.MODES[mode]}. Screen: {agent_tools.SHARES[p.share]}."
        elif p:
            seen = p.last.get("called") or p.last.get("connected")
            said = "No access now. " + ("It keeps its registration: nothing to copy, nothing to restart." if seen else "It hasn't connected yet.")
        elif act == "Connect":
            said = "Found on this computer. Not connected."
        else:
            said = ""
        self.state.setText(said)
        asking = not self.ask.isHidden()
        self.connect_btn.setText(act or "Connect")
        self.connect_btn.setVisible(bool(act) and not asking and not self.busy)
        self.renew_btn.setVisible(bool(p) and not on and not asking and not self.busy and act != "Reconnect")
        self.off_btn.setVisible(on and not self.busy)
        self.manage_btn.setVisible(bool(p))
        todo = self.next_steps() if p and not act and not asking and not self.busy and not p.unlike else []
        self.steps.setText("\n".join(f"{n}.  {x}" for n, x in enumerate(todo, 1)))
        self.todo.setVisible(bool(todo))
        if self.panel is not None and not p:
            self.manage_btn.setChecked(False)
            self.manage()
        if self.panel is not None and self.panel.isVisibleTo(self):
            self.panel.refresh()  # type: ignore[attr-defined]

    def next_steps(self) -> list[str]:
        """What is left for you to do until it has used Jester, in order."""
        p = self.program
        if p.last.get("called") or clients.of(self.client).id == "custom" and not p.last.get("connected"):
            return []                                           # the second has its text under Manage
        return [*([] if self.link.on(p) else ["Press Renew access above."]), *([] if p.last.get("connected") else [clients.of(self.client).again]),
                f"Write to {self.name}: “{clients.SAY}” This page notices by itself when it has worked."]

    def say(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def copy(self, text: str, said: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.say(said)

    # ------------------------------------------------------------ connect, repair, remove

    def first(self) -> None:
        """Its first button. Connect shows first what it would do and asks what it may see. Everything that only puts an entry of Jester's right is one click."""
        act = self.action()
        self.status = clients.status(self.client)
        now = self.action()
        if now == "Connect":
            return self.propose()
        if now and now == act and now != "Try again":           # else what stands above the button was about something else
            return self.replace()
        self.say(f"Nothing was changed: {self.status.why}." if now == "Try again" else "")
        self.refresh()

    def replace(self) -> None:
        """One click: Jester's own entry becomes the right one. What it does stands above the button."""
        new = self.program is None
        try:
            plan = clients.connect(self.client)
        except Trouble as e:
            self.say(f"Nothing was changed: {e}.")
            return self.refresh()
        self._do(plan, give=new, sees=False)

    def propose(self) -> None:
        """Show what would change. Nothing is written yet."""
        self.say("")
        self.status = clients.status(self.client)
        try:
            self.plan = clients.connect(self.client)
        except Trouble as e:
            self.plan = None
            self.say(f"Nothing was changed: {e}.")
            self.refresh()
            return
        self.lines.setText("\n".join("•  " + x for x in self.plan.lines))
        self.now.setVisible(not (self.program and self.link.on(self.program)))
        self.sees.setVisible(not self.program)
        self.ask.show()
        self.refresh()

    def cancel(self) -> None:
        self.plan = None
        self.ask.hide()
        self.refresh()

    def apply(self) -> None:
        plan, self.plan = self.plan, None
        if plan is None:
            return
        self.ask.hide()
        self._do(plan, give=self.now.isChecked() and not self.now.isHidden(), sees=self.sees.isChecked() and not self.sees.isHidden())

    def _do(self, plan: clients.Plan, give: bool, sees: bool) -> None:
        was = self.status.state

        def done(why: str) -> None:
            if why:
                self.status = clients.status(self.client)
                self.say(f"Nothing was changed: {why}")
                return self.refresh()
            p = self.link.connect_program(self.client, clients.of(self.client).name)
            self.link.forget_seen(p)
            if sees:
                self.link.choose(p, share="demand")
            if give:
                self.link.give(p)
            self.say("The old entry is replaced." if was == "old" else "Done.")
            self.check()

        def work() -> str:
            try:
                plan.apply()
                return ""
            except Trouble as e:
                return str(e) + "."
        self.later("Changing its configuration…", work, done)

    def remove(self) -> None:
        """Out of its configuration, its key gone, what you chose for it forgotten."""
        def work() -> str:
            try:
                clients.remove(self.client).apply()
                return ""
            except Trouble as e:
                return str(e) + "."

        def done(why: str) -> None:
            if self.program:
                self.link.remove_program(self.client)           # even then: without its key the entry opens nothing
            self.status = clients.status(self.client)
            self.say(f"Its key is gone, so it can't use Jester any more. The entry in its configuration is still there: {why}" if why else
                     "Removed. If it is open now, it drops Jester when it starts again.")
            self.page.arrange()
        self.later("Taking it out of its configuration…", work, done)

    def later(self, said: str, work: Callable[[], str], done: Callable[[str], Any]) -> None:
        """Beside the window, which stays usable."""
        self.busy = said
        self.refresh()
        call = Later(self)

        def finish(why: str) -> None:
            self.busy = ""
            done(why)
            self.page.changed()

        def run() -> None:
            try:
                why = work()
            except Exception as e:
                log.exception("external agent setup")
                why = f"{type(e).__name__}."
            try:
                call.call.emit(lambda: finish(why))
            except RuntimeError:
                pass                                            # the window is gone
        threading.Thread(target=run, name="jester-agent-setup", daemon=True).start()

    # ------------------------------------------------------------ access

    def renew(self) -> None:
        self.link.give(self.program)
        self.say("")

    def disconnect_now(self) -> None:
        self.link.take(self.program)

    def manage(self) -> None:
        show = self.manage_btn.isChecked()
        if show and self.panel is None:
            self.panel = Panel(self)
            self.lay.addWidget(self.panel)
        if self.panel is not None:
            self.panel.setVisible(show)
            if show:
                self.panel.refresh()  # type: ignore[attr-defined]

    # ------------------------------------------------------------ is it true?

    def check(self) -> None:
        """Jester's connector first, then the program itself as far as it goes without a model."""
        found: list[str] = []

        def work() -> str:
            self.status = clients.status(self.client)
            found.append(clients.bridge(self.client))
            return "" if found[0] or self.status.state != "ok" else clients.probe(self.client, self.status.exe)

        def done(why: str) -> None:
            self.bridge = found[0] if found else why
            p = self.program
            if p and why and not p.last.get("connected"):
                self.say(f"{self.name} couldn't reach Jester: {why}")
        self.later("Checking the connection…", work, done)

    def let_it_ask(self) -> None:
        self.later(f"{self.name} is asking Jester…", lambda: clients.ask(self.client, self.status.exe), lambda why: self.say(why and f"{self.name} says: {why}"))


class Panel(QWidget):
    """What Manage opens: whether the connection works, and everything you choose for this program."""

    def __init__(self, card: Card) -> None:
        super().__init__()
        self.card = card
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(8)
        link, custom = card.link, clients.of(card.client).id == "custom"

        _head(lay, "Connection")
        self.stages = {}
        for key in STAGES:
            self.stages[key] = line = label("")
            line.setTextFormat(Qt.TextFormat.PlainText)
            line.setAccessibleName(STAGE[key])
            lay.addWidget(line)
        self.verdict = label("", "status")
        lay.addWidget(self.verdict)
        self.check_btn = button("Check now", card.check)
        self.copy_btn = button("Copy the question", lambda: card.copy(clients.SAY, "Copied. Paste it into " + card.name + " as your message."))
        self.ask_btn = button(f"Let {card.name} ask now (a request on your plan there)", card.let_it_ask)
        lay.addWidget(_flow(self.check_btn, self.copy_btn, self.ask_btn))

        _head(lay, "Who thinks?")
        self.run = Choice(agent_tools.RUNS, lambda key: link.choose(card.program, run=key))
        self.run_about = label("", "dim")
        lay.addWidget(self.run)
        lay.addWidget(self.run_about)

        _head(lay, "When does Jester ask you?")
        self.modes = Choice(agent_work.MODES, self._mode)
        self.mode_about = label("", "dim")
        lay.addWidget(self.modes)
        lay.addWidget(self.mode_about)
        self.trust = QWidget()
        box = QVBoxLayout(self.trust)
        box.setContentsMargins(12, 0, 0, 0)
        box.setSpacing(4)
        self.caps = {}
        for key, name in agent_work.CAPABILITIES.items():
            self.caps[key] = tick = QCheckBox(name)
            tick.setChecked(key != "read")
            box.addWidget(tick)
        self.apps = QLineEdit()
        self.apps.setPlaceholderText("In every program. To limit it, name them: Notepad, Excel")
        self.apps.setToolTip("With names here, whole tasks for your models are asked about: where they work can’t be told beforehand.")
        self.apps.setAccessibleName("Only in these programs, separated by commas")
        box.addWidget(self.apps)
        self.minutes = QComboBox()
        self.minutes.setAccessibleName("For how long")
        for n in agent_work.MINUTES:
            self.minutes.addItem(f"For {n} minutes", n)
        self.minutes.setCurrentIndex(1)
        self.allow = button("Give full access", self._trust, "primary")
        box.addWidget(_flow(self.minutes, self.allow))
        self.trust.hide()
        lay.addWidget(self.trust)
        self.allowed = label("", "status")
        self.allowed.setTextFormat(Qt.TextFormat.PlainText)
        self.allowed.setAccessibleName("What is allowed now")
        self.revoke = button("Revoke", lambda: link.revoke(card.program))
        self.revoke.setToolTip("Nothing more without asking. What runs now goes on.")
        lay.addWidget(self.allowed)
        self.revoke_row = _flow(self.revoke)
        lay.addWidget(self.revoke_row)
        self.admin = QWidget()
        box = QVBoxLayout(self.admin)
        box.setContentsMargins(0, 6, 0, 6)
        box.addWidget(label("Full access stops at Windows' own line: Task Manager, installers and other windows with administrator rights. To work there too, Jester itself needs "
                            "these rights. Programs it opens then usually get them as well. It lasts until you close Jester; give access again afterwards.", "dim"))
        self.admin_btn = button("Restart as administrator", self._as_admin)
        box.addWidget(_flow(self.admin_btn))
        lay.addWidget(self.admin)
        self.admin.setVisible(elevate.can())
        lay.addWidget(label(agent_work.KEPT, "dim"))

        _head(lay, "What may it see of your screen?")
        self.share = Choice(agent_tools.SHARES, lambda key: link.choose(card.program, share=key))
        self.share_about = label("", "dim")
        lay.addWidget(self.share)
        lay.addWidget(self.share_about)
        self.more = QWidget()
        box = QVBoxLayout(self.more)
        box.setContentsMargins(12, 0, 0, 0)
        box.setSpacing(0)
        self.ticks = {}
        for key, name, tip in (("whole", "The whole screen too, not only the window in front", "Then other windows that are open can be seen as well."),
                               ("look_first", "Show me every picture before it is handed over", "Safest, and slow: nothing goes on until you have looked."),
                               ("console", "Also errors that a web page reports", "From the page in front in the connected browser, only while this program has access.")):
            self.ticks[key] = tick = QCheckBox(name)
            tick.setToolTip(tip)
            tick.clicked.connect(lambda on, key=key: link.choose(card.program, **{key: on}))
            box.addWidget(tick)
        lay.addWidget(self.more)

        _head(lay, "Your phone")
        self.phone = QComboBox()
        self.phone.setAccessibleName("Phone it may use")
        self.phone.activated.connect(lambda _: link.choose(card.program, phone=self.phone.currentData() or ""))
        self.phone_note = label("", "dim")
        lay.addWidget(self.phone)
        lay.addWidget(self.phone_note)

        _head(lay, "Renew access gives it")
        self.hours = QComboBox()
        self.hours.setAccessibleName("How long Renew access lasts")
        from .agent_link import HOURS
        for n in HOURS:
            self.hours.addItem(f"{n} hour{'s' if n > 1 else ''}", n)
        self.hours.activated.connect(lambda _: link.choose(card.program, hours=self.hours.currentData()))
        lay.addWidget(self.hours)
        self.remove_btn = button(f"Remove {card.name}", self._remove, "danger")
        lay.addWidget(_flow(self.remove_btn))

        self.more_btn = button("Advanced: troubleshooting, configuration as text", self._advanced, "link")
        self.more_btn.setCheckable(True)
        lay.addWidget(_flow(self.more_btn))
        self.advanced = QWidget()
        box = QVBoxLayout(self.advanced)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(label(("Add this to your program's MCP configuration once. It holds no key. Some programs call the first part differently; the command and its words stay the same."
                             if custom else "Jester writes this by itself. You don't need to copy it or open any file.")
                            + " Works for a program on this computer. One in a browser tab or in the cloud can’t reach Jester."))  # type: ignore[arg-type]
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("Configuration")
        self.text.setFixedHeight(150)
        box.addWidget(self.text)
        self.back_btn = button("Put its configuration back as it was before", self._restore)
        self.repair_btn = button("Repair: new key and a new entry", self._repair)
        box.addWidget(_flow(button("Copy", lambda: card.copy(self.text.toPlainText(), "Copied.")), self.repair_btn, self.back_btn))
        box.addWidget(label("It doesn’t see Jester? Press Check now. If Jester’s connector answers but the program never connected, it hasn’t read its configuration yet: "
                            + clients.of(card.client).again, "dim"))
        self.advanced.setVisible(custom)
        self.more_btn.setChecked(custom)
        lay.addWidget(self.advanced)
        if custom:
            self._advanced()

    def refresh(self) -> None:
        card, p, link = self.card, self.card.program, self.card.link
        if p is None:
            return
        marks = {"yes": "✓", "no": "✗", "unknown": "–"}
        states = card.stages()
        for key, ok, said in states:
            self.stages[key].setText(f"{marks[ok]}  {STAGE[key]}: {said}")
        ok = {key: value == "yes" for key, value, _ in states}
        self.verdict.setText(
            f"Verified: {p.name} itself used Jester." if ok["called"] else
            f"{p.name} sees Jester's tools. One step is left: let it use one. Ask it: “{clients.SAY}” This page notices by itself." if ok["listed"] else
            f"Only Jester's own side is checked. {p.name} hasn't connected yet." if ok["bridge"] else
            "Not verified yet.")
        self.copy_btn.setVisible(not ok["called"])
        self.ask_btn.setVisible(ok["listed"] and not ok["called"] and bool(clients.asks(card.client, card.status.exe)) and not card.busy)
        self.check_btn.setEnabled(not card.busy)
        self.run.show_choice(p.run)
        self.run_about.setText(agent_tools.RUNS_ABOUT[p.run])
        mode, now = link.current(p), link.grants(p)
        choosing = not self.trust.isHidden() and mode != "full"
        if not choosing:
            self.modes.show_choice(mode if p.until else p.mode)
            self.mode_about.setText(agent_work.ABOUT[mode if p.until else p.mode])
            self.trust.hide()
        self.allowed.setText("\n".join(f"Allowed now: {what}. {left // 60}:{left % 60:02} left." + (f" Last: {last[-1]}" if last else "") for what, left, last in now))
        self.allowed.setVisible(bool(now))
        self.revoke_row.setVisible(bool(now))
        self.share.show_choice(p.share)
        self.share_about.setText(agent_tools.SHARES_ABOUT[p.share] if p.run != "agent" or p.share == "off" else
                                 "Jester Agent hands over what a task ended with, not the screen. Choose Direct Control or Hybrid for that.")
        self.more.setVisible(p.share != "off")
        for key, tick in self.ticks.items():
            tick.setChecked(getattr(p, key))
        peers = getattr(getattr(link.runner, "together", None), "peers", None)
        phones = dict(peers.phones) if peers else {}
        self.phone.clear()
        self.phone.addItem("It may not use a phone", "")
        for who, name in phones.items():
            self.phone.addItem(name + ("" if peers.connected(who) else " (not connected now)"), who)
        self.phone.setCurrentIndex(max(0, self.phone.findData(p.phone)))
        self.phone.setEnabled(bool(phones))
        self.phone_note.setText("The phone itself asks you, on its own screen." if phones else "Pair one under Tools → Phone first.")
        self.hours.setCurrentIndex(max(0, self.hours.findData(p.hours)))
        self.text.setPlainText(clients.by_hand(card.client))
        self.back_btn.setVisible(bool(client_files.copies(card.client)))

    def _mode(self, mode: str) -> None:
        """Full access begins only with a click of its own, which says what, where and how long. The others begin at once."""
        p, link = self.card.program, self.card.link
        full = mode == "full" and link.current(p) != "full"
        self.trust.setVisible(full)
        self.mode_about.setText(agent_work.ABOUT[mode] + (" It begins with “Give full access”." if full else ""))
        if mode != "full":
            link.set_policy(p, mode)

    def _trust(self) -> None:
        caps = [key for key, tick in self.caps.items() if tick.isChecked()]
        if not caps:
            return self.card.say("Tick at least one thing it may do.")
        p, link = self.card.program, self.card.link
        if not link.on(p):
            link.give(p)                            # one click for both
        try:
            link.set_policy(p, "full", self.minutes.currentData(), caps, [a.strip() for a in self.apps.text().split(",") if a.strip()])
        except ValueError:
            return self.card.say("One of these programs' names can't be read.")
        self.card.say("")

    def _as_admin(self) -> None:
        """Windows asks you. This Jester quits only when the other one is on its way."""
        page, why = self.card.page, self.card.page.not_now()
        if why:
            return self.card.say(why)
        self.admin_btn.setEnabled(False)
        self.card.say("Windows asks you now.")

        window = int(self.window().winId())          # Windows puts its question in front of this

        def done(wrong: str) -> None:
            if not wrong:
                return page.quit()
            self.admin_btn.setEnabled(True)
            self.card.say(wrong)

        def go() -> None:
            try:
                wrong = elevate.start(window)
            except (OSError, AttributeError) as e:
                wrong = f"That didn't work ({type(e).__name__}). Nothing was changed."
            page.later.call.emit(lambda: done(wrong))
        threading.Thread(target=go, name="jester-as-admin", daemon=True).start()

    def _advanced(self) -> None:
        self.advanced.setVisible(self.more_btn.isChecked())

    def _repair(self) -> None:
        """A new key first: whoever held the old one is out. Then the entry, if something is wrong with it."""
        self.card.link.new_key(self.card.client)
        self.card.link.forget_seen(self.card.program)
        if clients.of(self.card.client).id == "custom":
            return self.card.say("It has a new key. Its configuration stays as it is.")
        self.card.replace()

    def _restore(self) -> None:
        try:
            clients.restore(self.card.client)
        except Trouble as e:
            return self.card.say(f"Nothing was changed: {e}.")
        self.card.status = clients.status(self.card.client)
        self.card.say("Its configuration is as it was before Jester's last change. What you changed there since then is in the newest copy.")
        self.card.page.changed()

    def _remove(self) -> None:
        if self.remove_btn.text().startswith("Remove"):
            self.remove_btn.setText("Really remove it? Click again")
            QTimer.singleShot(6000, self.remove_btn, lambda: self.remove_btn.setText(f"Remove {self.card.name}"))
            return
        self.card.remove()


class AgentsPage(QWidget):
    """All of them. Looks for programs when it is first shown, never in the background."""

    def __init__(self, cfg: Callable[[], Any], reload: Callable[[], Any], get_link: Callable[[], Any],
                 quit: Callable[[], Any] = lambda: None, not_now: Callable[[], str] = lambda: "") -> None:
        """get_link: the one AgentLink of the running app, or None without one. quit ends Jester; not_now says why it can't just now."""
        super().__init__()
        self.quit, self.not_now = quit, not_now
        self.later = Later(self)
        self.cfg, self.reload, self.get_link = cfg, reload, get_link
        self.link: Any = None
        self.cards: dict[str, Card] = {}
        self.scanned = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(label("Let Codex, Claude Code and other AI programs on this computer see and use it through Jester. Connect each once. "
                            "After that, one click renews its access; its configuration stays."))
        self.stop_btn = button("Stop everything now", self.stop, "danger")
        self.stop_btn.setToolTip("Ends what runs and what waits, and takes back every access. Esc twice stops too, from anywhere.")
        self.stop_row = _flow(self.stop_btn)
        lay.addWidget(self.stop_row)
        self.note = label("", "dim")
        self.note.hide()
        lay.addWidget(self.note)
        self.raised = label("Jester runs with administrator rights now. A connected program can work in every window, Task Manager too, and programs that Jester opens get "
                            "these rights as well. When you no longer need that, quit Jester and open it the usual way.", "dim")
        lay.addWidget(self.raised)
        self.raised.setVisible(elevate.raised())            # in its place first: shown before, it would be a window of its own for a moment
        self.list = QVBoxLayout()
        self.list.setSpacing(12)
        lay.addLayout(self.list)
        self.missing = label("", "dim")
        self.again = button("Look again", self.scan)
        lay.addWidget(self.missing)
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Name of another program that speaks MCP")
        self.new_name.setAccessibleName("Another program's name")
        self.new_name.setMinimumWidth(320)
        lay.addWidget(_flow(self.again, self.new_name, button("Add it", self.add_custom)))
        _head(lay, "Never show these programs")
        lay.addWidget(label("Part of a name or window title, separated by commas. Password managers, banking and Jester's own windows are always left out.", "dim"))
        self.never = QLineEdit()
        self.never.setAccessibleName("Programs never shown")
        self.never.setPlaceholderText("WhatsApp, Payroll")
        self.never.editingFinished.connect(self._never)
        lay.addWidget(self.never)
        _head(lay, "Something doesn't work?")
        lay.addWidget(_flow(button("Report a problem", self.report), button("Guide for connected programs", lambda: QDesktopServices.openUrl(QUrl(agent_report.GUIDE)), "link")))
        lay.addStretch(1)
        self.clock = QTimer(self)               # the minutes that are left, only while you look at them
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.changed)

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        if not self.scanned:
            QTimer.singleShot(0, self, self.scan)
        self.changed()

    def hideEvent(self, e: Any) -> None:  # noqa: N802
        super().hideEvent(e)
        self.clock.stop()

    def say(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _linked(self) -> bool:
        if self.link is None:
            self.link = self.get_link()
            if self.link is not None:
                self.link.changed.connect(self.changed)
        return self.link is not None

    def scan(self) -> None:
        """Which are there, and what their configurations say."""
        if not self._linked():
            self.say("Open Tools from the running Jester desktop app.")
            return
        self.scanned = True
        for client in [*(c for c in clients.CLIENTS if c != "custom"), *(c for c in self.link.programs if c not in clients.CLIENTS)]:
            card = self.cards.get(client) or Card(self, client)
            self.cards[client] = card
            card.status = clients.status(client)
        self.never.setText(", ".join(self.cfg().observation.get("never_share") or []))
        self.arrange()

    def arrange(self) -> None:
        """Connected ones first, then the ones found. The others are only named."""
        for card in self.cards.values():        # not takeAt: its item would live on, and the card would keep the height it has now for good
            self.list.removeWidget(card)
        for client in [c for c in self.cards if clients.of(c).id == "custom" and c not in self.link.programs]:
            card = self.cards.pop(client)
            card.hide()
            card.deleteLater()
        shown = [c for c in self.cards.values() if c.program or c.status.found]
        for card in sorted(shown, key=lambda c: not c.program):
            self.list.addWidget(card)
        for card in self.cards.values():
            card.setVisible(card in shown)
        gone = [c.name for c in self.cards.values() if c not in shown]
        self.missing.setText(f"Not found on this computer: {', '.join(gone)}." if gone else "")
        self.missing.setVisible(bool(gone))
        self.changed()

    def changed(self) -> None:
        if self.link is None:
            self.stop_row.hide()
            return
        for card in self.cards.values():
            card.refresh()
        any_on = any(self.link.on(p) for p in self.link.programs.values())
        self.stop_row.setVisible(any_on)
        if any_on and self.isVisible():
            self.clock.start()
        else:
            self.clock.stop()

    def report(self) -> None:
        self.bug = agent_report.Report("", "", "")
        self.bug.show()
        self.bug.activateWindow()

    def add_custom(self) -> None:
        name = " ".join(self.new_name.text().split())[:40]
        slug = "x-" + "".join(c if c.isascii() and c.isalnum() else "-" for c in name.lower()).strip("-")[:28].strip("-")
        if not name or slug == "x-" or not self._linked():
            self.say("Write the program's name first, with letters or digits.")
            return
        self.say("")
        self.new_name.clear()
        self.link.connect_program(slug, name)
        card = self.cards[slug] = self.cards.get(slug) or Card(self, slug)
        self.arrange()
        card.manage_btn.setChecked(True)
        card.manage()
        card.say("Put the configuration under Advanced into this program once, then press Renew access.")

    def stop(self) -> None:
        self.link.stop_all()
        self.say("Stopped. No program has access now.")

    def _never(self) -> None:
        names = list(dict.fromkeys(n.strip() for n in self.never.text().split(",") if n.strip()))
        if names == list(self.cfg().observation.get("never_share") or []):
            return
        try:
            settings.save(self.cfg(), {"observation.never_share": names})
            self.reload()
            self.say("Saved. It holds from the next look.")
        except (OSError, ValueError) as e:
            self.say(f"Couldn't save: {e}")
