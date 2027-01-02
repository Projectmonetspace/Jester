"""The Providers page: one row per provider with its key, and Add / Replace / Test / Remove.

Each provider has its own entry in the OS keychain, so a second key never replaces the first. A key goes only to the
provider whose row you put it in; if its prefix belongs to another one, the page asks before doing anything with it.
"""
from __future__ import annotations

import contextlib
import html
import threading
from collections.abc import Callable
from typing import Any

from jester_core import catalogue, keys, onboard, one, sign_in, slots
from jester_core import config as jconfig
from jester_core.secrets import redact
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .hud import theme as th
from .look import link as look_link
from .look import put_icon
from .widgets import FlowLayout, Later, button, clear, label

GET_KEY = {"openrouter": "https://openrouter.ai/keys", "gemini": "https://aistudio.google.com/apikey",
           "groq": "https://console.groq.com/keys", "openai": "https://platform.openai.com/api-keys",
           "anthropic": "https://console.anthropic.com/settings/keys", "deepseek": "https://platform.deepseek.com/api_keys",
           "sarvam": "https://dashboard.sarvam.ai"}
SIGN_IN = {"openrouter": "Sign in", "chatgpt": "Continue with ChatGPT"}      # the providers that allow it in an app like this
BEFORE = ("OpenAI's page opens in your browser. If you agree there, Jester uses your ChatGPT plan: OpenAI then gets what you ask and what is on "
          "the screen, also as a picture, and it counts towards your plan's limits.")


class RemoveDialog(QDialog):
    """Which jobs use this provider, and what should do them instead."""

    def __init__(self, page: ProvidersPage, row: keys.Row, cat: catalogue.Catalogue) -> None:
        super().__init__(page)
        self.setWindowTitle(f"Sign out of your {row.name}" if row.signs_in else f"Remove the {row.name} key")
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        self.combos: dict[str, QComboBox] = {}
        cfg = page.cfg()
        busy = {s: refs for s, refs in row.uses.items() if slots.now(cfg, s).ref in refs}
        if busy:
            lay.addWidget(label(f"{row.name} does these jobs now. Choose what should do them instead:"))
        for s in busy:
            r = QHBoxLayout()
            r.addWidget(label(f"{slots.TITLES[s]}\n{slots.now(cfg, s).name}", "", False), 1)
            c = QComboBox()
            c.setAccessibleName(f"New {slots.TITLES[s].lower()}")
            c.setMinimumContentsLength(28)
            for ref, text in slots.replacements(cfg, s, row.id, cat):
                c.addItem(text, ref)
            if not c.count():
                c.addItem("Nothing else is set up yet", "")
            self.combos[s] = c
            r.addWidget(c)
            lay.addLayout(r)
        if "planner" in busy and self.combos["planner"].itemText(0).startswith("Nothing"):
            lay.addWidget(label("Without a planner Jester can't do tasks until you add another key.", "warn"))
        if not busy:
            lay.addWidget(label(f"No job uses {row.name} right now."))
        bb = QDialogButtonBox()
        bb.addButton("Sign out" if row.signs_in else "Remove key", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Stay signed in" if row.signs_in else "Keep it", QDialogButtonBox.ButtonRole.RejectRole).setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def choice(self) -> dict[str, str]:
        return {s: c.currentData() for s, c in self.combos.items() if c.currentData()}


class ProvidersPage(QWidget):
    """saved(path) after any change; say(text, tone, link) shows a message; first_key(pid, check) after a new key."""

    def __init__(self, cfg: Callable[[], jconfig.Config], saved: Callable[[Any], None], say: Callable[..., None],
                 key_added: Callable[[str, keys.Check], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cfg, self.saved, self.say, self.key_added = cfg, saved, say, key_added
        self.editing = ""                 # the provider whose key field is open
        self.busy = ""                    # the provider being asked
        self.more = False
        self.pending: tuple[str, str] | None = None   # (provider, key) held in memory: no keychain here
        self.field: QLineEdit | None = None
        self._ask: tuple[str, str] | None = None      # (typed for, probably belongs to)
        self.waiting: threading.Event | None = None   # a browser is open for a sign-in: set() stops waiting
        self._address = ""
        self.open_url: Callable[[str], bool] = lambda url: QDesktopServices.openUrl(QUrl(url))
        self._later = Later(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 0)
        outer.setSpacing(6)
        outer.addWidget(label("Providers", "title"))
        intro = label("For a hosted model, add its provider key. For a compatible server, choose Your own provider. "
                      "Local models need an installed server and enough memory. A local server can forward requests. "
                      "Review voice and fallback destinations in Models.", "dim")
        outer.addWidget(intro)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("pane")
        from .setup_guide import Guide
        self.browse = lambda kind: None
        self.listed: Callable[[], None] = lambda: None     # a provider's models came just now
        content = QVBoxLayout(inner)
        content.setContentsMargins(0, 0, 0, 0)
        from .one_provider import OneCard
        self.everything = OneCard(self)
        content.addWidget(self.everything)
        self.guide = Guide(self, onboard.needs_setup(self.cfg()))
        content.addWidget(self.guide)
        self.lay = QVBoxLayout()
        content.addLayout(self.lay)
        self.lay.setContentsMargins(0, 6, 10, 16)
        self.lay.setSpacing(0)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.reload()

    # ------------------------------------------------------------ rows

    def reload(self) -> None:
        typed = self.field.text() if self.field is not None else ""
        self.field = None
        clear(self.lay)
        self.everything.reload()
        main, more = keys.rows(self.cfg())
        self.provider_rows = {}
        for r in main:
            self.provider_rows[r.id] = self._row(r)
            self.lay.addWidget(self.provider_rows[r.id])
        self.lay.addWidget(self._custom())
        b = button("Hide other providers" if self.more else f"Show {len(more)} other providers", self._toggle_more, "link")
        put_icon(b, "chevron-up" if self.more else "chevron-down", th.NAV)
        self.lay.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        for r in more:
            if self.more or r.source or self.editing == r.id:
                self.lay.addWidget(self._row(r))
        self.lay.addStretch(1)
        if self.field is not None and typed:
            self.field.setText(typed)

    def _toggle_more(self) -> None:
        self.more = not self.more
        self.reload()

    def _row(self, r: keys.Row) -> QWidget:
        box = QFrame()
        box.setObjectName("row")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 13, 0, 13)
        lay.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(label(html.escape(r.name), "name", False))
        mark = f'<span style="color:{th.OK}">✓</span>&nbsp; ' if r.source or not r.key_env else ""
        uses = ", ".join(slots.TITLES[s] for s, refs in r.uses.items() if slots.now(self.cfg(), s).ref in refs)
        status = label(mark + r.status[:1].upper() + r.status[1:] + (f" · used for: {uses}" if uses else "") + (f" · {r.note}" if r.note else ""), "dim")
        text.addWidget(status)
        top.addLayout(text, 1)
        free = not self.busy
        acts: list[tuple[str, Callable[[], None]]] = []
        waiting = self.waiting is not None and self.busy == r.id
        if waiting:
            acts += [("Copy the page's address", self.copy_address), ("Stop", self.stop_waiting)]
        elif r.id in SIGN_IN and not r.source:
            acts.append((SIGN_IN[r.id], lambda: self.sign_in(r.id)))
        if r.key_env and not r.signs_in and not waiting:
            acts.append(("Replace" if r.source else "Add key", lambda: self.edit(r.id)))
        if (r.source or not r.key_env) and not waiting:
            acts.append(("Test", lambda: self.test(r.id)))
        if r.source and not waiting and one.active(self.cfg()) != r.id and one.able(self.cfg(), r.id):
            acts.append(("Use for everything", lambda: self.for_everything(r.id)))
        if r.source and r.signs_in:
            acts.append(("Manage usage", lambda: self.open_url(sign_in.USAGE)))
        if (r.source or r.custom) and not waiting:
            acts.append(("Sign out" if r.signs_in else "Remove", lambda: self.remove(r.id)))
        if r.signs_in and not r.source and not waiting and sign_in.known():
            acts.append(("Use another account", lambda: self.sign_in(r.id, another=True)))
        for words, fn in acts:
            b = button("Testing…" if words == "Test" and self.busy == r.id else words, fn)
            b.setEnabled(free or waiting)
            b.setAccessibleName(f"{words}: {r.name}")
            top.addWidget(b)
        lay.addLayout(top)
        if self.editing == r.id:
            lay.addWidget(self._key_field(r))
        return box

    def _key_field(self, r: keys.Row) -> QWidget:
        box = QFrame()
        box.setObjectName("card")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        f = self.field = QLineEdit()
        f.setEchoMode(QLineEdit.EchoMode.Password)
        f.setPlaceholderText(f"Paste your {r.name} key")
        f.setAccessibleName(f"{r.name} key")
        f.returnPressed.connect(self.save_key)
        show = QCheckBox("Show")
        show.toggled.connect(lambda on: f.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        row.addWidget(f, 1)
        row.addWidget(show)
        save = button("Save", self.save_key, "primary")
        save.setEnabled(not self.busy)
        row.addWidget(save)
        row.addWidget(button("Cancel", lambda: self.edit("")))
        lay.addLayout(row)
        if self._ask and self._ask[0] == r.id:
            other = self._ask[1]
            name = catalogue.provider_name(other, self.cfg().providers.get(other))
            lay.addWidget(label(f"This looks like a key for {name}. Nothing has been sent or saved yet. Which provider is it for?", "warn"))
            choice = QWidget()
            flow = FlowLayout(choice, 8)
            flow.addWidget(button(f"It's for {name}", lambda: self._confirmed(other), "primary"))
            flow.addWidget(button(f"It's for {r.name}", lambda: self._confirmed(r.id)))
            lay.addWidget(choice)
        elif r.id in GET_KEY:
            link = QLabel(look_link(f"Get a {r.name} key", GET_KEY[r.id]))
            link.setOpenExternalLinks(True)
            lay.addWidget(link)
        return box

    def _custom(self) -> QWidget:
        box = QFrame()
        box.setObjectName("row")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 13, 0, 13)
        lay.setSpacing(10)
        head = QHBoxLayout()
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(label("Your own provider", "name", False))
        text.addWidget(label("Any service or server with an OpenAI-compatible API.", "dim"))
        head.addLayout(text, 1)
        head.addWidget(button("Cancel" if self.editing == "+" else "Add", lambda: self.edit("" if self.editing == "+" else "+")))
        lay.addLayout(head)
        if self.editing == "+":
            self.c_name, self.c_url, self.c_key = QLineEdit(), QLineEdit(), QLineEdit()
            self.c_name.setPlaceholderText("Name")
            self.c_url.setPlaceholderText("Base URL, e.g. https://api.example.com/v1")
            self.c_key.setPlaceholderText("Key (leave empty if it needs none)")
            self.c_key.setEchoMode(QLineEdit.EchoMode.Password)
            for w in (self.c_name, self.c_url, self.c_key):
                w.setAccessibleName(w.placeholderText())
                lay.addWidget(w)
            lay.addWidget(button("Save provider", self.add_custom, "primary"), 0, Qt.AlignmentFlag.AlignLeft)
        return box

    # ------------------------------------------------------------ actions

    def edit(self, pid: str) -> None:
        if self.field is not None:
            self.field.clear()             # what was typed for one provider never lands in another's field
        self.editing, self._ask = pid, None
        self.reload()
        if self.field is not None:
            self.field.setFocus()
        elif pid == "+":
            self.c_name.setFocus()

    def sign_in(self, pid: str, another: bool = False) -> None:
        """Opens the provider's page in your browser and waits for its answer; you can stop it here."""
        if self.busy:
            return
        cancel = self.waiting = threading.Event()
        self.editing = ""
        self._address = ""

        def browse(url: str) -> None:
            def go() -> None:
                self._address = url                       # it holds this attempt's secret: only shown when you ask for it
                if not self.open_url(url):
                    self.say("Your browser couldn't be opened. Copy the page's address and open it yourself.", "warn")
            self._later.call.emit(go)

        def run() -> Any:
            try:
                if pid == "openrouter":
                    return sign_in.openrouter(browse, cancel)
                return sign_in.chatgpt(browse, cancel, another=another)
            except sign_in.SignInError as e:
                return e

        def done(got: Any) -> None:
            self.waiting, self._address = None, ""
            if isinstance(got, sign_in.SignInError):
                self.reload()
                self.say(html.escape(str(got)), "info" if isinstance(got, sign_in.Stopped) else "error")
            elif isinstance(got, keys.Check):                # something nobody expected
                self.reload()
                self.say(html.escape(got.text), "error")
            elif pid == "openrouter":
                self._run(pid, lambda: keys.test(self.cfg(), pid, value=got), lambda check: self._checked(pid, got, check))
            else:
                self.saved(None)
                self.key_added(pid, keys.Check(True, "" if got.kept else " There is no keychain here, so it lasts until Jester closes."))
        self._run(pid, run, done)
        self.say(f"Waiting for your browser. {BEFORE}" if pid == "chatgpt" else
                 "Waiting for your browser. OpenRouter's page opens and makes a key for Jester; you can give it a spending limit there.", "info")

    def for_everything(self, pid: str) -> Any:
        """Show what this provider can do for Jester, and let you hand it every job."""
        from .one_provider import offer
        return offer(self, pid)

    def in_background(self, fn: Callable[[], Any], done: Callable[[Any], None]) -> None:
        def run() -> None:
            got = fn()
            with contextlib.suppress(RuntimeError):          # the window was closed meanwhile
                self._later.call.emit(lambda: done(got))
        threading.Thread(target=run, name="jester-provider", daemon=True).start()

    def stop_waiting(self) -> None:
        if self.waiting is not None:
            self.waiting.set()

    def copy_address(self) -> None:
        if self._address:
            QGuiApplication.clipboard().setText(self._address)
            self.say("Copied. Open it in a browser on this computer; it works once.", "info")

    def save_key(self) -> None:
        if self.field is None or self.busy:
            return
        value = self.field.text().strip()
        if not value:
            return
        if any(c.isspace() for c in value):
            self.say("A key has no spaces in it. Copy it again.", "error")
            return
        other = keys.suggest(self.cfg(), value)
        if other and other != self.editing:
            self._ask = (self.editing, other)
            self.reload()
            return
        self._confirmed(self.editing)

    def _confirmed(self, pid: str) -> None:
        """You said who this key is for: ask that provider about it, then keep it."""
        value = self.field.text().strip() if self.field is not None else ""
        if not value:
            return
        self._ask = None
        name = catalogue.provider_name(pid, self.cfg().providers.get(pid))
        self._run(pid, lambda: keys.test(self.cfg(), pid, value=value), lambda got: self._checked(pid, value, got))
        self.say(f"Checking the key with {name}…", "info")

    def _checked(self, pid: str, value: str, got: Any) -> None:
        name = catalogue.provider_name(pid, self.cfg().providers.get(pid))
        if got.refused:
            self.say(f"{name} refused this key, so it wasn't saved. Copy it again.", "error")
            self.reload()
            return
        where = keys.save(self.cfg(), pid, value)
        self.pending = (pid, value) if where == "session" else None
        if self.field is not None:
            self.field.clear()
        self.editing = ""
        self.saved(None)
        self.say(f"{name} key saved ({self.where(where)}). {html.escape(got.text)}{self.session_note()}",
                 "warn" if where == "session" or not got.ok or not got.has_credits else "ok")
        self.key_added(pid, got)

    @staticmethod
    def where(where: str) -> str:
        return {"keychain": "in the keychain", "session": "no keychain here, so only until Jester closes"}.get(
            where, f"in {where}, a private file")

    def session_note(self) -> str:
        return ('' if self.pending is None else
                f' {look_link("Save it in a private file", "jester:save-file")} to keep it.')

    def save_file(self) -> None:
        """The key that is only in memory, kept in a private file because you asked for it."""
        if self.pending is None:
            return
        path = keys.save(self.cfg(), *self.pending, store="file")
        self.pending = None
        self.reload()
        self.say(f"Key saved in {html.escape(path)}, readable only by your account.", "ok")

    def test(self, pid: str) -> None:
        self._run(pid, lambda: keys.test(self.cfg(), pid), lambda got: self._told(pid, got))

    def _told(self, pid: str, got: Any) -> None:
        self.reload()
        name = catalogue.provider_name(pid, self.cfg().providers.get(pid))
        more = ""
        if got.ok:
            self.listed()
            if pid == "chatgpt" and one.active(self.cfg()) != pid and not any(
                    r.startswith("chatgpt:") for refs in self.cfg().roles.values() for r in refs or []):
                more = " Choose one in Models, or press “Use for everything” beside it."
        self.say(f"<b>{html.escape(name)}</b>: {html.escape(got.text)}{more}", "ok" if got.ok else "error")

    def remove(self, pid: str) -> None:
        r = keys.row(self.cfg(), pid)
        d = RemoveDialog(self, r, catalogue.cached())
        if d.exec() == QDialog.DialogCode.Accepted:
            self.do_remove(pid, d.choice())

    def do_remove(self, pid: str, instead: dict[str, str]) -> None:
        cfg = self.cfg()
        name = catalogue.provider_name(pid, cfg.providers.get(pid))
        try:
            for slot, ref in instead.items():
                cfg = jconfig.load(slots.choose(cfg, slot, ref))
            if pid.startswith(keys.CUSTOM):
                for slot, refs in slots.uses_of(cfg, pid).items():       # it no longer exists: out of every list
                    left = [r for r in slots.chain(cfg, slot) if r not in refs]
                    if left or slot != "planner":
                        cfg = jconfig.load(slots.set_chain(cfg, slot, left))
                    else:
                        cfg = jconfig.load(onboard.save_roles({"planner": None}, cfg.source or None))
                path = keys.remove_custom(cfg, pid)
                left_at = ""
            elif keys.row(cfg, pid).signs_in:                            # asks OpenAI: not while the window waits
                self.saved(cfg.source or None)
                self._run(pid, lambda: keys.Check(not keys.remove(cfg, pid), ""), lambda got: self._signed_out(name, got.ok))
                return
            else:
                path, left_at = (cfg.source or None), keys.remove(cfg, pid)
        except (ValueError, OSError) as e:
            self.say(html.escape(redact(str(e))), "error")
            return
        self.pending = None
        self.saved(path)
        if left_at:
            self.say(f"This {name} key comes from {html.escape(left_at)}, which Jester doesn't manage: remove it there.", "warn")
        else:
            self.say(f"{html.escape(name)} removed. {html.escape(slots.line(self.cfg()))}.", "ok")

    def _signed_out(self, name: str, sure: bool) -> None:
        self.saved(None)
        if sure:
            self.say(f"Signed out of your {html.escape(name)}. {html.escape(slots.line(self.cfg()))}.", "ok")
        else:
            self.say(f"Signed out here, but OpenAI didn't confirm it. {look_link('Remove Jester in ChatGPT too', sign_in.USAGE)}.", "warn")

    def add_custom(self) -> None:
        name, url, key = self.c_name.text(), self.c_url.text(), self.c_key.text()
        try:
            pid, path = keys.add_custom(self.cfg(), name, url, key)
        except (ValueError, OSError) as e:
            self.say(html.escape(redact(str(e))), "error")
            return
        self.c_key.clear()
        self.editing = ""
        self.saved(path)
        self.say(f"<b>{html.escape(name)}</b> added.", "ok")
        self.key_added(pid, keys.Check(True, ""))

    def _run(self, pid: str, fn: Callable[[], Any], done: Callable[[Any], None]) -> None:
        if self.busy:
            return
        self.busy = pid
        self.reload()

        def finish(got: Any) -> None:
            self.busy = ""
            done(got)

        def run() -> None:
            try:
                got = fn()
            except Exception as e:  # noqa: BLE001 - show it, never crash the window
                got = keys.Check(False, redact(str(e))[:120])
            try:
                self._later.call.emit(lambda: finish(got))
            except RuntimeError:
                pass                       # the window was closed meanwhile
        threading.Thread(target=run, name="jester-key", daemon=True).start()
