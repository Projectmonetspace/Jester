"""The settings window: which model does each job (Models), your keys (Providers), and every setting (the pages after).

It opens on Models, or on Providers when no key is saved yet. Every model name on it comes from the config in force,
so what you read is what Jester sends. Opening it, searching, filtering, sorting and choosing cost nothing: only
"Measure speed" and "Test this model" ask a model to answer, and both show the cost first.
"""
from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

from jester_core import catalogue, keys, onboard, one, settings, sign_in, slots
from jester_core import config as jconfig
from jester_core.secrets import get_secret
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from . import look
from .commandbar import clear_history
from .hud import theme as th
from .shell import Shell
from .widgets import button, clear, fit, keep_in_sight, label, scrolled

STYLE = look.STYLE


# Page, result label, widget and search aliases. Navigation does not click a control.
_TOOL_LINKS = (
    ("Connections", "MCP servers", "paste", ("mcp", "connections", "tool server")),
    ("Parallel tasks", "Swarm and hardware", "allow_swarm", ("swarm", "hardware", "parallel", "pentium", "economy")),
    ("Parallel tasks", "Automatic research", "allow_team", ("orchestrat", "automatic research", "subagent", "sub-agent")),
    ("Parallel tasks", "Research models", "role_button", ("research model", "reader model", "coordinator", "faster model")),
    ("Parallel tasks", "Research estimate", "estimate_button", ("estimate", "research cost", "research speed")),
    ("Parallel tasks", "Background Windows apps", "allow_windows", ("desktop agent", "parallel desktop", "windows program")),
    ("Parallel tasks", "Review Maps results for Excel", "export_listings", ("excel", "maps", "leads")),
    ("Skills", "Suggest repeated workflows", "learn", ("workflow", "skill", "suggestion")),
    ("Schedule", "Morning briefing", "briefing_button", ("briefing", "calendar", "meeting notes", ".ics")),
    ("Phone", "Shared conversation", "chat_button", ("shared conversation", "shared history", "conversation history")),
    ("Phone", "Pair a phone", "phone_connect", ("pair", "phone link", "connect a phone", "android")),
)


class SetupWindow(QDialog):
    def __init__(self, cfg: jconfig.Config | None = None, on_saved: Callable[[], None] | None = None,
                 on_mic: Callable[[bool], None] = lambda on: None,
                 forget_history: Callable[[], None] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from .models_page import ModelsPage            # these use STYLE's names; imported late, tools_window reads STYLE
        from .about_page import AboutPage
        from .providers_page import ProvidersPage
        from .voice_page import VoicePage

        from .settings_page import Edits, PrivacyTop, SettingsPane, locked_card, remove_box, share_box

        self.cfg = cfg or jconfig.load()
        first = onboard.needs_setup(self.cfg)
        self.setWindowTitle("Jester setup" if first else "Jester settings")
        from . import autostart
        settings.external["startup.autostart"] = (autostart.enabled, autostart.turn)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setSizeGripEnabled(True)
        look.dress(self)
        self.setMinimumSize(520, 420)
        fit(self, 1240, 900)
        self.on_saved = on_saved

        self.shell = Shell("Set up Jester" if first else "Settings",
                           "Jester sees your screen and does what you ask, with the AI model you choose",
                           look.monet_mark(56) if first else look.balls_pixmap(28),
                           "Jester sends screen text, and screenshots when the model can see them, to the models you choose."
                           if first else "", beside=not first, on_search=self._search)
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
        self.providers.browse = self._browse_models
        self.providers.listed = self.models.take
        self.voice = VoicePage(lambda: self.cfg, self._saved, self.say, on_mic)
        self.edits = Edits(lambda: self.cfg)
        self.edits.changed.connect(self._count)
        both = QWidget()                              # how you talk, and under it the settings of voice
        both.setObjectName("pane")
        stack = QVBoxLayout(both)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        more_voice = SettingsPane("voice", self.edits, head=False)
        stack.addWidget(self.voice)
        stack.addWidget(more_voice, 1)
        for name, icon, page in (("Models", "brain", self.models), ("Providers", "key-round", self.providers),
                                 ("Voice", "mic", scrolled(both))):
            self.shell.add_page(name, icon, page)
        self.panes = {"voice": more_voice}
        self.privacy = PrivacyTop(lambda: self.cfg)
        self.on_performance = None
        extra = {"privacy": dict(above=[self.privacy],
                                 below=[remove_box(lambda: self.cfg, self.say, forget_history or clear_history)]),
                 "safety": dict(above=[self._always_on(locked_card)]),
                 "advanced": dict(above=[button("Open performance profiler", self.open_performance)],
                                  below=[share_box(lambda: self.cfg, self.edits, self._saved, self.say)])}
        self.page_ids = ["models", "providers", "voice"]
        for info in settings.pages()[3:]:
            pane = self.panes[info["id"]] = SettingsPane(info["id"], self.edits, **extra.get(info["id"], {}))
            self.shell.add_page(info["title"], info["icon"], scrolled(pane))
            self.page_ids.append(info["id"])
        from .clients import CLIENTS
        self.agent_clients = [c.name for c in CLIENTS.values() if c.id != "custom"]
        self.on_agents = None
        self.on_tool_link = None
        agents = QWidget()
        agents.setObjectName("pane")
        panel = QVBoxLayout(agents)
        panel.addWidget(label("External agents", "big"))
        panel.addWidget(label(f"Use Jester from {', '.join(self.agent_clients)} or another local MCP client. "
                              "Connect each once, and choose here on the computer what it may do and see. Access starts off."))
        panel.addWidget(button("Open external agent setup", self.open_agents, "primary"))
        panel.addWidget(label("To give Jester tools from another MCP server, use Tools → Connections instead.", "dim"))
        panel.addStretch()
        self.shell.add_page("External agents", "plug", scrolled(agents))
        self.page_ids.append("agents")
        self.about = AboutPage()
        self.shell.add_page("About Jester", "info", scrolled(self.about), low=True)
        self.page_ids.append("about")
        self.found = QWidget()                        # what the search found; not in the sidebar
        self.found.setObjectName("pane")
        self.found_lay = QVBoxLayout(self.found)
        self.found_lay.setContentsMargins(4, 4, 16, 20)
        self._results = self.shell.pages.addWidget(scrolled(self.found))
        self._before = 0
        self.shell.on_page = self.show_page
        self.pages, self.page_btns = self.shell.pages, self.shell.rows
        self._ask_voice = onboard.needs_setup(self.cfg)     # a first setup also asks how you want to talk

        self.done_btn = done = button("Done", self._done)
        self.discard_btn = button("Discard", self._discard)
        self.save_btn = button("Save", self._save, "primary")
        # What just happened stays in sight, next to Done, wherever the page is scrolled.
        said = QWidget()
        text = QVBoxLayout(said)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        text.addWidget(self.status)
        text.addWidget(self.line)
        self.shell.add_to_bar(said, 1)
        for b in (done, self.discard_btn, self.save_btn):
            self.shell.add_to_bar(b)
        self._count()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.shell)
        self._started = False
        self._fill_line()
        if slots.now(self.cfg, "planner").ref:
            self.show_page(0)
        else:
            self.show_page(1)
            self.say("Choose a setup above or add a provider key. Review the model and its fallbacks before use.", "info")
            if not any(r.source for r in keys.rows(self.cfg)[0]):
                self.providers.edit("openrouter")

    def showEvent(self, e: Any) -> None:  # noqa: N802
        super().showEvent(e)
        QTimer.singleShot(0, self, lambda: keep_in_sight(self))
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

    # ---------------------------------------------------------------- the settings pages

    @staticmethod
    def _always_on(card: Callable[[Any], QWidget]) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(label("Always on", "title"))
        lay.addWidget(label("These protect you from mistakes and from pages that try to give Jester orders", "dim"))
        lay.addSpacing(8)
        lay.addWidget(card(settings.locked()))
        return box

    def _count(self) -> None:
        """The bar: Done, or what isn't saved yet with Discard and Save."""
        n = len(self.edits.pending)
        self.done_btn.setVisible(not n)
        self.discard_btn.setVisible(bool(n))
        self.save_btn.setVisible(bool(n))
        if n:
            self.say(f"{n} {'change' if n == 1 else 'changes'} not saved", "info")
        elif "not saved" in self.status.text():
            self.status.hide()

    def _save(self) -> bool:
        try:
            for key, v in self.edits.pending.items():
                self.edits.rows[key].problem("")
                settings.check(key, v)
        except settings.SettingError as e:
            self.edits.rows[key].problem(str(e))
            self.show_setting(key)
            self.say(html.escape(str(e)), "error")
            return False
        try:
            path = settings.save(self.cfg, dict(self.edits.pending))
        except (settings.SettingError, OSError, ValueError) as e:
            self.say(f"Nothing was saved: {html.escape(str(e))}", "error")
            return False
        self.edits.pending = {}
        self._saved(path)
        self._count()
        self.say("Saved.", "ok")
        return True

    def _discard(self) -> None:
        self.edits.discard()
        self.say("Your changes were dropped.", "info")

    def show_setting(self, key: str) -> None:
        """Go to one setting and put the keyboard on it."""
        page = settings.find(key)["page"]
        if page not in self.panes:
            return
        row = self.panes[page].row(key)
        self.show_page(self.page_ids.index(page))

        def there() -> None:
            area = self.shell.pages.currentWidget()
            area.ensureWidgetVisible(row, 0, 80)
            first = row.nextInFocusChain()
            while first is not None and first is not row and row.isAncestorOf(first):
                if first.focusPolicy() != Qt.FocusPolicy.NoFocus and first.isVisibleTo(row) and first is not row.back:
                    first.setFocus(Qt.FocusReason.TabFocusReason)
                    break
                first = first.nextInFocusChain()
        QTimer.singleShot(0, there)

    def open_performance(self):
        if self.on_performance:
            self.on_performance()
        else:
            self.say("Choose Performance in the running Jester tray menu to inspect this session.")

    def open_agents(self):
        if self.on_agents:
            self.on_agents()
        else:
            self.say("Start Jester and choose Tools → External agents in the tray menu.")

    def _tool_link(self, page: str, widget: str):
        if self.on_tool_link:
            self.on_tool_link(page, widget)
        else:
            self.say(f"Start Jester and choose Tools → {page} in the tray menu.")

    def _browse_models(self, kind: str) -> None:
        from jester_core.catalogue import View
        self.show_page(0)
        m = self.models
        if m.slot != "planner":
            m.choose_for("planner")
        m.look = View("local" if kind == "local" else "all",
                      frozenset() if kind == "local" else frozenset({"free"}), "", "cost")
        m._set_controls()
        m._view_changed()
        self.say("Choose an installed Ollama planner. Check every fallback and voice setting for hosted models."
                 if kind == "local" else "Check the provider's free tier and add its key in Providers. Voice and fallbacks can cost extra.")

    def _open_guide(self) -> None:
        self.show_page(1)
        self.providers.guide.body.show()
        self.providers.scroll.verticalScrollBar().setValue(0)
        self.providers.guide.choice.setFocus()

    def _search(self, text: str) -> None:
        if not text.strip():
            self.show_page(self._before)
            return
        from .settings_page import plain

        clear(self.found_lay)
        hits = settings.search(text)
        titles = {p["id"]: p["title"] for p in settings.pages()}
        self.found_lay.addWidget(label("Search", "big"))
        count = len(hits)
        if any(w in text.casefold() for w in ("setup", "subscription", "free", "ollama", "server", "local model")):
            self.found_lay.addWidget(button("Choose how to run Jester", self._open_guide, "found"))
            count += 1
        if any(word in text.casefold() for word in ("performance", "profiler", "speed", "latency", "timing")):
            self.found_lay.addWidget(button("Performance profiler", self.open_performance, "found"))
            count += 1
        if (any(word in text.casefold() for word in ("agent", "mcp"))
                or any(client.partition(" ")[0].casefold() in text.casefold() for client in self.agent_clients)):
            self.found_lay.addWidget(button("External agents (MCP)", self.open_agents, "found"))
            count += 1
        query = text.casefold()
        for page, title, widget, aliases in _TOOL_LINKS:
            if any(alias in query for alias in aliases):
                jump = lambda p=page, w=widget: self._tool_link(p, w)
                self.found_lay.addWidget(button(f"{page} → {title}", jump, "found"))
                count += 1
        self.found_lay.addWidget(label(f"{count} {'setting' if count == 1 else 'settings'}" if count else
                                       "No setting has these words. Models and keys are on their own pages", "dim"))
        self.found_lay.addSpacing(16)
        for s in hits[:40]:
            b = button(f"{s['label']}", lambda k=s["key"]: self.show_setting(k), "found")
            b.setAccessibleDescription(f"{titles[s['page']]}. {s['help']}")
            row = QVBoxLayout()
            row.setSpacing(0)
            row.addWidget(b)
            note = plain(f"{titles[s['page']]}  ·  {s['help']}" if s["help"] else titles[s["page"]], "small")
            note.setContentsMargins(17, 0, 0, 12)
            row.addWidget(note)
            self.found_lay.addLayout(row)
        self.found_lay.addStretch(1)
        self.shell.pages.setCurrentIndex(self._results)
        self.line.hide()

    def reject(self) -> None:
        """Closing with changes that aren't saved: ask, once."""
        if self.edits.pending and not self._leaving():
            return
        super().reject()

    def _leaving(self) -> bool:
        from PySide6.QtWidgets import QMessageBox
        n = len(self.edits.pending)
        box = QMessageBox(self)
        box.setWindowTitle("Jester settings")
        box.setText(f"Save your {'change' if n == 1 else f'{n} changes'} before you go?")
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        drop = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Stay here", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is save:
            return self._save()
        return box.clickedButton() is drop

    def show_page(self, i: int) -> None:
        self.shell.show_page(i)
        if i == 2:
            self._ask_voice = False
            self.status.hide()
            self.voice.asked()
        self._before = i if i < len(self.page_ids) else self._before
        if i < len(self.page_ids):
            for box in (self.shell.search, self.shell.search_small):
                box.clear()
        self._count()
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
        self.edits.reload()
        self.privacy.reload()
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
        elif pid == "chatgpt":
            self._plan_added(check.text)
            return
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

    def _plan_added(self, note: str) -> None:
        """You signed in with ChatGPT: say what that means, and use its first model when nothing else can plan yet."""
        def told() -> None:
            mine = [m for m in self.models.cat.models if m.provider == "chatgpt"]
            why = catalogue.problem("chatgpt")
            if mine and why:                                  # the models are from last time; what OpenAI says now comes first
                self.say(f"<b>You're signed in, but the list of ChatGPT models is from last time.</b> {html.escape(why)}{html.escape(note)} "
                         f'<a style="color:{th.TEXT}" href="jester:chatgpt-models">Try again</a>', "warn")
                return
            if mine and one.active(self.cfg) != "chatgpt":
                self.say(f"<b>You're signed in with ChatGPT.</b>{html.escape(note)}", "ok")
                self.providers.for_everything("chatgpt").rejected.connect(lambda: plain(mine))
                return
            plain(mine)

        def plain(mine: list[catalogue.Model]) -> None:
            if not mine:
                why = catalogue.problem("chatgpt") or "OpenAI's list of its models didn't come."
                self.say(f"<b>You're signed in, but there are no ChatGPT models to choose from.</b> {html.escape(why)} "
                         f"Jester goes on with the models you had.{html.escape(note)} "
                         f'<a style="color:{th.TEXT}" href="jester:chatgpt-models">Try again</a>', "warn")
                return
            if mine and not slots.now(self.cfg, "planner").ref:
                self._saved(slots.choose(self.cfg, "planner", mine[0].ref))
            use = (f"{html.escape(slots.line(self.cfg))}." if slots.now(self.cfg, "planner").ref.startswith("chatgpt:") else
                   "Choose one of its models in Models to use it.")
            self.say(f"<b>You're using your ChatGPT plan.</b> What Jester asks counts towards it. {use}{html.escape(note)} "
                     f'<a style="color:{th.TEXT}" href="{sign_in.USAGE}">Manage usage</a>', "ok")
            if not slots.now(self.cfg, "planner").ref.startswith("chatgpt:"):
                self.show_page(0)
                self.models.search.setText("chatgpt:")
        self.models.refresh(told)

    def _link(self, url: str) -> None:
        if url == "jester:save-file":
            self.providers.save_file()
        elif url == "jester:chatgpt-models":
            self.say("Asking OpenAI for your ChatGPT plan's models…", "info")
            self._plan_added("")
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
