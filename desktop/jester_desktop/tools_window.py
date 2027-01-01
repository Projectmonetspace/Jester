"""The Tools window: what Jester may use besides the screen, and when. Browser, folders, connections, skills, schedule.

Everything here is off until you turn it on, and applies from the next task.
"""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jester_core import devices, onboard, schedule, settings, skills
from jester_core.config import Config
from jester_core.tools import mcp
from jester_core.tools.kit import Kit
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import autostart, capacity, firewall, look, peer
from .page import install_extension
from .shell import Shell
from .together import Together
from .widgets import scrolled

log = logging.getLogger(__name__)

def _label(text: str = "", name: str = "") -> QLabel:
    w = QLabel(look.rich(text))
    w.setWordWrap(True)
    if name:
        w.setObjectName(name)
    return w


def _button(text: str, fn: Callable[[], Any], primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    b.clicked.connect(lambda _=False: fn())
    return b


def _row(*items: Any) -> QHBoxLayout:
    r = QHBoxLayout()
    for i in items:
        if i is None:
            r.addStretch(1)
        else:
            r.addWidget(i)
    return r


def plain_command(server: dict[str, Any]) -> str:
    """What adding this connection means, in full, before you say yes."""
    if "url" in server:
        return f"talk to {server['url']}"
    return "run this program on your computer: " + " ".join([str(server.get("command", "")), *map(str, server.get("args") or [])])


class ToolsWindow(QDialog):
    def __init__(self, cfg: Callable[[], Config], kit: Callable[[], Kit], reload: Callable[[], None],
                 parent: QWidget | None = None, together: Together | None = None,
                 admission: capacity.Admission | None = None, runner: Any = None) -> None:
        """cfg and kit give the current ones (they change when something is saved); reload applies what was saved."""
        super().__init__(parent)
        self.cfg, self.kit, self.reload = cfg, kit, reload
        self.together = together
        self.runner = runner
        self.agent_link = None
        self._agent_copied = ""         # the address of the session whose key you copied, to clear it when that one ends
        self.admission = admission or capacity.Admission()
        self._filling = False
        self._adding: dict[str, dict[str, Any]] = {}
        self._shown: Any = None
        self.on_task: Callable[[str], Any] | None = None
        self._hardware: str | None = None
        self._team_hardware = ""
        self.on_schedules: Callable[[], None] = lambda: None    # they changed: the running app looks at once
        self.setWindowTitle("Jester tools")
        look.dress(self)
        self.setMinimumSize(520, 480)
        self.resize(980, 760)

        self.shell = Shell("Tools", "What Jester may use besides your screen. Anything that sends, deletes or replaces "
                           "something still asks you first.", look.balls_pixmap(36))
        for name, icon, build in (("Browser", "globe", self._browser_tab), ("Folders", "folder", self._folders_tab),
                                  ("Connections", "plug", self._mcp_tab), ("Skills", "wand-sparkles", self._skills_tab),
                                  ("Schedule", "calendar-clock", self._schedule_tab), ("History", "history", self._history_tab), ("Phone", "smartphone", self._phone_tab),
                                  ("Parallel tasks", "sliders-horizontal", self._parallel_tab),
                                  ("External agents", "plug", self._agents_tab)):
            page = QWidget()
            page.setObjectName("pane")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(4, 4, 4, 20)
            lay.setSpacing(12)
            lay.addWidget(_label(name, "title"))
            build(lay)
            self.shell.add_page(name, icon, scrolled(page))
        self.parallel_index = self.shell.pages.count() - 2
        self.agents_index = self.parallel_index + 1
        self.shell.pages.currentChanged.connect(self._page_changed)
        self.shell.add_to_bar(QWidget(), 1)
        done = _button("Done", self.accept)
        done.setAutoDefault(False)
        self.shell.add_to_bar(done)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.shell)
        self.refresh()
        self.on_agents: Callable[[str], None] = lambda said: None      # what connected programs may do now, for the tray
        self._timer = QTimer(self)  # browsers and servers come and go by themselves
        self._timer.setInterval(700)
        self._timer.timeout.connect(self.refresh)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()              # nothing is looked at for a window that isn't there
        super().hideEvent(event)

    def _page_changed(self, index: int) -> None:
        if index == self.parallel_index:
            self.check_pc()
        if index == self.history_index:
            self.history.refresh()

    def _show_tasks(self):
        if self.runner is not None:
            self.runner.on_tasks()

    def _parallel_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("Keep using Firefox or another desktop app while Jester works in its own browser tab. "
                             "Only the foreground task uses your mouse and keyboard."))
        lay.addLayout(_row(_button("Active tasks", self._show_tasks),
                           _label("Or click the numbered circle on the pill.", "dim"), None))
        self.single_state = _label("", "status")
        lay.addWidget(self.single_state)
        self.first_task = QLineEdit()
        self.first_task.setPlaceholderText("First web task, e.g. find bike shops in Pune")
        self.first_task.setAccessibleName("First web task")
        lay.addWidget(self.first_task)
        self.single_run = _button("Run in background", lambda: self._start_web(False))
        lay.addLayout(_row(self.single_run, None))
        lay.addWidget(_label("Swarm mode", "title"))
        self.allow_swarm = QCheckBox("Allow Swarm on request")
        self.allow_swarm.clicked.connect(lambda on: self._permission("swarm", on))
        lay.addWidget(self.allow_swarm)
        self.swarm_state = _label("", "status")
        self.hardware = _label("", "dim")
        self.hardware.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.swarm_state)
        lay.addWidget(self.hardware)
        lay.addWidget(_label("Two separate tabs, shared sign-ins. Both tasks use your model budget. "
                             "Requires 4 logical processors, 7.5 GiB usable RAM and 3 GiB available. "
                             "Off on Pentium and Celeron. Jester checks again before each start.", "dim"))
        self.second_task = QLineEdit()
        self.second_task.setPlaceholderText("Second independent web task")
        self.second_task.setAccessibleName("Second web task")
        lay.addWidget(self.second_task)
        self.swarm_run = _button("Run both tasks", lambda: self._start_web(True), primary=True)
        lay.addLayout(_row(self.swarm_run, _button("Check this PC again", self.check_pc), None))
        self.parallel_note = _label("", "dim")
        lay.addWidget(self.parallel_note)
        lay.addWidget(_label("Say “Jester, swarm” for a walkthrough. Try “swarm status”, "
                             "“stop task 1”, “stop task 2” or “stop swarm”.", "dim"))
        lay.addWidget(_label("Say “pause task 1”, “resume task 1” or “stop task 1”. "
                             "Pausing takes effect between actions. Say “stop everything” to include the foreground.", "dim"))
        self.allow_windows = QCheckBox("Run two named Windows programs in parallel")
        self.allow_windows.clicked.connect(lambda on: self._permission("parallel_windows", on))
        lay.addWidget(self.allow_windows)
        self.windows_state = _label("", "status")
        lay.addWidget(self.windows_state)
        lay.addWidget(_label("Several tasks in one request", "title"))
        self.allow_split = QCheckBox("Do the parts of one request at the same time")
        self.allow_split.clicked.connect(lambda on: self._permission("split", on))
        lay.addWidget(self.allow_split)
        lay.addWidget(_label("“Look up the opening hours of these five museums, and at the same time the prices of those four, then put them "
                             "into trip.xlsx”: two browser tabs at once, then the workbook. Several short look-ups are done sooner by one task, "
                             "so without your “at the same time” Jester splits only what it expects to be clearly faster. Then one short model call "
                             "names the parts. Commas and full stops count in every language, “and”, “then” and “at the same time” in about twenty; "
                             "what it can't take apart stays one task. Parts never share a program, a file they change or your screen, "
                             "and each asks you before anything risky. Say “swarm status”, “stop task 2”, or “task results” afterwards.", "dim"))
        self.split_state = _label("", "status")
        lay.addWidget(self.split_state)
        lay.addWidget(_label("Orchestrator", "title"))
        self.allow_team = QCheckBox("Allow automatic Orchestrator research")
        self.allow_team.clicked.connect(lambda on: self._permission("orchestrator", on))
        lay.addWidget(self.allow_team)
        lay.addWidget(_label("Automatically research public comparisons like “Compare admission prices at the Louvre and the Prado”. "
                             "A coordinator splits it across two or three tabs and compares their reports. "
                             "Planning and comparison can cost two extra model calls. All tabs share sign-ins. "
                             "Separate lookups with | to skip both extra calls. Say “orchestrator results” to recall the answer.", "dim"))
        self.role_button = _button("Research models…", self._research_models)
        lay.addLayout(_row(self.role_button, _label("Set readers, coordinator and faster alternatives", "dim"), None))
        self.team_state = _label("", "status")
        lay.addWidget(self.team_state)
        self.research_goal = QLineEdit()
        self.research_goal.setAccessibleName("Web research goal")
        self.research_goal.setPlaceholderText("Compare opening hours at the British Museum and the National Gallery")
        self.research_goal.setMaxLength(4000)
        lay.addWidget(self.research_goal)
        self.team_run = _button("Start research", self._start_research)
        self.estimate_button = _button("Estimate time and cost", self._estimate_research)
        self.estimate_note = _label("", "dim")
        self.estimate_note.setTextFormat(Qt.TextFormat.PlainText)
        self.research_goal.textChanged.connect(lambda: self.estimate_note.clear())
        lay.addLayout(_row(self.team_run, self.estimate_button, None))
        lay.addWidget(self.estimate_note)
        lay.addLayout(_row(_button("Swarm status", lambda: self._control("swarm status")),
                           _button("Stop Swarm", lambda: self._control("stop swarm")), None))
        self.export_listings = _button("Review Maps results for Excel…", self._export_listings)
        self.writing_listings = False
        self.export_listings.setEnabled(False)
        self.export_state = _label("", "dim")
        lay.addLayout(_row(self.export_listings, None))
        lay.addWidget(self.export_state)
        lay.addStretch(1)

    def _listings(self):
        return getattr(getattr(self.runner, "background", None), "last_listings", None)

    def _export_listings(self):
        from .widgets import Later
        items = self._listings()
        if not items or self.writing_listings:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Review Maps results")
        dialog.resize(580, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_label(items.title, "title"))
        layout.addWidget(_label("Names and addresses matched nearby page text. They can still be incorrect. "
                                "Save a new, unencrypted workbook with these rows and their source hosts."))
        preview = QPlainTextEdit()
        preview.setAccessibleName("Listings for export")
        preview.setReadOnly(True)
        preview.setPlainText(items.preview())
        layout.addWidget(preview)
        layout.addLayout(_row(_button("Cancel", dialog.reject), None, _button("Choose new file…", dialog.accept)))
        accepted = dialog.exec()
        dialog.deleteLater()
        if not accepted:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Save a new workbook", "Listings.xlsx", "Excel (*.xlsx)",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
        if not filename:
            return
        if self._listings() is not items:
            self.export_state.setText("Research changed. Review the latest results before saving.")
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".xlsx")
        self.writing_listings = True
        self.export_listings.setEnabled(False)
        self.export_state.setText("Checking the workbook…")
        later = Later(self)

        def finish(text):
            self.writing_listings = False
            self.export_state.setText(text)
            self.export_listings.setEnabled(bool(self._listings()))
            later.deleteLater()

        def write():
            try:
                items.write(path)
                message = "Saved and checked. " + items.title
            except FileExistsError:
                message = "File already exists. Choose a new name."
            except Exception:
                message = "Could not save a checked workbook. Check the folder, free space and .xlsx extension."
            later.call.emit(lambda: finish(message))

        threading.Thread(target=write, name="jester-listings", daemon=True).start()

    def _control(self, command: str) -> None:
        if self.on_task:
            self.hide()
            self.on_task(command)

    def _research_models(self) -> None:
        from .research_dialog import ResearchDialog
        dialog = ResearchDialog(self.cfg(), self)
        if dialog.exec():
            self.reload()
            self.estimate_note.clear()
            self.check_pc()
        dialog.deleteLater()

    def _estimate_research(self) -> None:
        from .research_estimate import estimate
        goal = self.research_goal.text().strip()
        if not goal:
            self.estimate_note.setText("Enter a web research goal above. Estimating starts no tasks.")
            self.research_goal.setFocus()
            return
        try:
            self.estimate_note.setText(estimate(self.cfg(), goal).describe())
        except (KeyError, ValueError, IndexError, TypeError, AttributeError, OSError, OverflowError):
            self.estimate_note.setText("Check the research goal, model selections and prices. No task started.")

    def _start_research(self) -> None:
        self.check_pc()
        if not self.team_run.isEnabled():
            return
        if not self.research_goal.text().strip():
            self.research_goal.setFocus()
            return
        self._control("orchestrate: " + self.research_goal.text().strip())

    def _permission(self, key: str, enabled: bool) -> None:
        try:
            settings.save(self.cfg(), {"browser." + key: enabled})
            self.reload()
            self.parallel_note.clear()
        except (OSError, ValueError) as exc:
            self.parallel_note.setText(f"Could not save the Swarm setting: {exc}")
        self.check_pc()

    def check_pc(self) -> None:
        details: list[str] = []
        policy = self.cfg().browser.get("capacity", "auto")
        self._hardware = capacity.swarm_problem(details, policy=policy) or self.admission.check(policy)
        self._team_hardware = self._hardware or capacity.swarm_problem(orchestrator=True, policy=policy)
        if self.admission.graphics_note:
            details.append(self.admission.graphics_note)
        self.hardware.setText(" ".join(details))
        self._parallel_state()

    def _parallel_state(self) -> None:
        items = self._listings()
        self.export_listings.setEnabled(bool(items) and not self.writing_listings)
        self.export_listings.setToolTip(items.title if items else
            "Available after a local two-city Maps research task returns matching listings.")
        cfg, link = self.cfg(), self.kit().browser
        reason = ""
        if self.on_task is None or not cfg.desktop.get("stay_open", True):
            reason = "Turn on “Stay ready after a task” in Settings and restart Jester."
        elif cfg.mode != "act":
            reason = "Switch to Act mode."
        elif not link or not link.connected:
            reason = "Connect the extension under Tools → Browser."
        self.single_state.setText("Background task disabled. " + reason if reason else "Background task available")
        self.single_run.setEnabled(not reason)
        self.first_task.setEnabled(not reason)
        allowed = cfg.browser.get("swarm", False)
        self.allow_swarm.setChecked(allowed)
        self.allow_swarm.setEnabled(allowed or not self._hardware)
        why = self._hardware or ("Allow Swarm above to start new pairs." if not allowed else reason)
        self.swarm_state.setText("Disabled. " + why if why else "Available on this PC. Starts only when requested.")
        self.swarm_run.setEnabled(not why)
        self.second_task.setEnabled(not why)
        windows = cfg.browser.get("parallel_windows", False)
        self.allow_windows.setChecked(windows)
        blocked = self._team_hardware.replace("Orchestrator", "Parallel desktop work")
        if capacity.sys.platform != "win32":
            blocked = "Requires Windows UI Automation."
        elif cfg.mode != "act" or self.on_task is None or not cfg.desktop.get("stay_open", True):
            blocked = "Requires Act mode and Stay ready."
        self.allow_windows.setEnabled(windows or not blocked)
        self.windows_state.setText("Disabled. " + blocked if blocked else
            "Off. Enable parallel Windows programs above to run independent tasks." if not windows else
            "Say “in the background, in Notepad, …” for each open program. Same-process requests queue. "
            "Clicks, scrolling and typing in that program pause its task when input monitoring is available. "
            "Resume in Active tasks. No file or MCP tools. Each job can use model calls.")
        split = cfg.browser.get("split", False)
        self.allow_split.setChecked(split)
        self.allow_split.setEnabled(split or (allowed and not self._hardware))
        self.split_state.setText("Disabled. " + why if why else "Requests are split when you say “at the same time”, or when that should be clearly faster." if split else "Off.")
        team = cfg.browser.get("orchestrator", False)
        self.allow_team.setChecked(team)
        self.allow_team.setEnabled(team or (allowed and not self._team_hardware))
        reason = self._team_hardware or why or ("" if team else "Allow Orchestrator above to start research.")
        self.team_state.setText("Disabled. " + reason if reason else "Automatic public comparisons enabled. Browser research only.")
        self.team_run.setEnabled(not reason)
        self.research_goal.setEnabled(not reason)

    def _start_web(self, pair: bool) -> None:
        self.check_pc()
        if self.on_task is None or not (self.swarm_run if pair else self.single_run).isEnabled():
            return
        first, second = self.first_task.text().strip(), self.second_task.text().strip()
        if not first or (pair and not second):
            self.parallel_note.setText("Enter both tasks." if pair else "Enter the first task.")
            return
        self.parallel_note.clear()
        self.hide()
        self.on_task(f"swarm: {first} | {second}" if pair else f"in the background, {first}")

    # ------------------------------------------------------------ browser

    def _browser_tab(self, lay: QVBoxLayout) -> None:
        self.browser_state = _label("", "status")
        self.steps = _label("Jester can see and use the page in Chrome, Edge, Brave or Opera directly: quicker, more exact, "
                            "and your mouse stays free.<br><br>"
                            "<b>1.</b> Open the browser's extensions page: type <b>chrome://extensions</b> (Edge: "
                            "<b>edge://extensions</b>) in its address bar.<br>"
                            "<b>2.</b> Turn on <b>Developer mode</b>, press <b>Load unpacked</b> and choose the folder "
                            "below.<br>"
                            "<b>3.</b> Press <b>Connect a browser</b> here, click Jester's icon in the browser "
                            "(under the puzzle piece) and type the code.")
        self.steps.setTextFormat(Qt.TextFormat.RichText)
        self.folder = _label("", "dim")
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.code = _label("", "code")
        self.code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code.setAccessibleName("Pairing code")
        self.code.hide()
        self.connect_btn = _button("Connect a browser", self.new_code, primary=True)
        self.unpair_btn = _button("Disconnect all", self.unpair)
        lay.addWidget(self.browser_state)
        lay.addWidget(self.steps)
        lay.addWidget(self.folder)
        lay.addLayout(_row(_button("Copy folder path", self.copy_folder), _button("Show folder", self.show_folder), None))
        lay.addWidget(self.code)
        lay.addStretch(1)
        lay.addLayout(_row(self.unpair_btn, None, self.connect_btn))
        try:
            self.folder_path = install_extension()
            self.folder.setText(str(self.folder_path))
        except OSError as e:
            self.folder_path = None
            self.folder.setText(f"Couldn't write the extension's folder: {e}")

    def new_code(self) -> None:
        link = self.kit().browser
        if link is not None:
            code = link.new_code()
            self.code.setText(f"{code[:3]} {code[3:]}")
            self.code.show()
            self._before = set(link._keys)

    def unpair(self) -> None:
        link = self.kit().browser
        if link is not None:
            link.forget_all()
            self.refresh()

    def copy_folder(self) -> None:
        if self.folder_path:
            QGuiApplication.clipboard().setText(str(self.folder_path))

    def show_folder(self) -> None:
        if self.folder_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder_path)))

    # ------------------------------------------------------------ folders

    def _folders_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("Jester may find, read, create and tidy files in these folders, and nowhere else. Replacing "
                             "or deleting a file asks you first, and what it removes is kept for 30 days."))
        self.folders = QListWidget()
        self.folders.setAccessibleName("Folders")
        lay.addWidget(self.folders, 1)
        self.folder_error = _label("", "error")
        lay.addWidget(self.folder_error)
        lay.addLayout(_row(_button("Remove", self.remove_folder), None, _button("Add a folder…", self.pick_folder, primary=True)))

    def _folder_list(self) -> list[str]:
        return [str(f) for f in self.cfg().files.get("folders") or []]

    def pick_folder(self) -> None:
        got = QFileDialog.getExistingDirectory(self, "A folder Jester may use", str(Path.home()))
        if got:
            self.add_folder(got)

    def add_folder(self, folder: str) -> None:
        p = Path(folder).expanduser().resolve()
        if p == Path(p.anchor) or p == Path.home().resolve():
            self.folder_error.setText("Choose a folder inside it: a whole drive or your whole home folder is too much to hand over.")
            return
        self.folder_error.setText("")
        self._save_folders(list(dict.fromkeys([*self._folder_list(), str(p)])))

    def remove_folder(self) -> None:
        item = self.folders.currentItem()
        if item is not None:
            gone = item.data(Qt.ItemDataRole.UserRole)
            self._save_folders([f for f in self._folder_list() if f != gone])

    def _save_folders(self, folders: list[str]) -> None:
        try:
            onboard.save_folders(folders, self.cfg().source or None)
        except (OSError, ValueError) as e:
            self.folder_error.setText(f"Couldn't save: {e}")
            return
        self.reload()
        self.refresh()

    # ------------------------------------------------------------ connections (MCP)

    def _agents_tab(self, lay):
        from .agent_link import CLIENTS
        lay.setSpacing(8)
        from .agent_work import CAPABILITIES, KEPT, MINUTES, MODES
        lay.addWidget(_label("Let a program on this computer, such as Codex or Claude Code, use this Jester. Your models and spending limits apply."))
        self.agent_status = _label("Off", "status")
        self.agent_enable = _button("Start session", self.enable_agents, True)
        self.agent_disable = _button("Disconnect", self.disconnect_agents)
        self.agent_disable.setEnabled(False)
        lay.addLayout(_row(self.agent_status, None, self.agent_enable, self.agent_disable))
        lay.addWidget(_label("When does Jester ask you?", "name"))
        self.agent_modes, group, modes = {}, QButtonGroup(self), QHBoxLayout()
        modes.setSpacing(8)
        for key, name in MODES.items():
            self.agent_modes[key] = b = _button(name, lambda key=key: self._agent_mode_chosen(key))
            b.setObjectName("choice")
            b.setCheckable(True)
            group.addButton(b)
            modes.addWidget(b, 1)
        lay.addLayout(modes)
        self.agent_about = _label("")
        lay.addWidget(self.agent_about)
        self.agent_trust = QWidget()
        box = QVBoxLayout(self.agent_trust)
        box.setContentsMargins(12, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(_label("It holds for every program connected in this session.", "dim"))
        self.agent_caps = {}
        for key, name in CAPABILITIES.items():
            self.agent_caps[key] = tick = QCheckBox(name)
            tick.setChecked(key != "read")
            box.addWidget(tick)
        self.agent_apps = QLineEdit()
        self.agent_apps.setPlaceholderText("In every program. To limit it, name them: Notepad, Excel")
        self.agent_apps.setToolTip("With names here, whole tasks for your models are asked about: where they work can’t be told beforehand.")
        self.agent_apps.setAccessibleName("Only in these programs, separated by commas")
        box.addWidget(self.agent_apps)
        self.agent_minutes = QComboBox()
        self.agent_minutes.setAccessibleName("For how long")
        for n in MINUTES:
            self.agent_minutes.addItem(f"For {n} minutes", n)
        self.agent_minutes.setCurrentIndex(1)
        self.agent_allow = _button("Give full access", self.trust_agent, True)
        box.addLayout(_row(self.agent_minutes, self.agent_allow, None))
        self.agent_trust.hide()
        lay.addWidget(self.agent_trust)
        self.agent_allowed = _label("", "status")
        self.agent_allowed.setTextFormat(Qt.TextFormat.PlainText)
        self.agent_allowed.setAccessibleName("What is allowed now")
        self.agent_allowed.hide()
        lay.addWidget(self.agent_allowed)
        self.agent_revoke = _button("Revoke access", self.revoke_agents)
        self.agent_revoke.setToolTip("Nothing more without asking. What runs now goes on.")
        self.agent_revoke.hide()
        self.agent_stop = _button("Stop everything now", self.stop_agents)
        self.agent_stop.setObjectName("danger")
        self.agent_stop.setToolTip("Ends what runs and what waits, and takes back what you allowed. Esc twice stops too, from anywhere.")
        self.agent_stop.setEnabled(False)
        lay.addLayout(_row(self.agent_revoke, self.agent_stop, None))
        lay.addWidget(_label(KEPT, "dim"))
        self.agent_preview = QCheckBox("Allow screenshots and control names, shown to you first")
        lay.addWidget(self.agent_preview)
        lay.addWidget(_label("Blocked apps disable previews. Your screenshot privacy setting also applies.", "dim"))
        self.agent_phone = QCheckBox("Allow requests on one connected Android phone")
        self.agent_phone.setToolTip("Connect exactly one phone under Tools → Phone. Each task is asked on that phone, and not here as well.")
        lay.addWidget(self.agent_phone)
        lay.addWidget(_label("MCP client", "dim"))
        self.agent_client = QComboBox()
        self.agent_client.setAccessibleName("MCP client")
        self.agent_client.addItems(CLIENTS)
        self.agent_client.currentTextChanged.connect(self.agent_config)
        lay.addWidget(self.agent_client)
        self.agent_hint = _label("")
        self.agent_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.agent_hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.agent_hint.setAccessibleName("How to connect it")
        lay.addWidget(self.agent_hint)
        self.agent_text = QPlainTextEdit()
        self.agent_text.setReadOnly(True)
        self.agent_text.setAccessibleName("External client configuration")
        self.agent_text.setFixedHeight(112)
        self.agent_text.setPlaceholderText("Start a session to generate a temporary configuration.")
        lay.addWidget(self.agent_text, 1)
        self.agent_start = _button("Copy start command", self.copy_agent_start)
        self.agent_copy = _button("Copy configuration", self.copy_agents)
        self.agent_test = _button("Test connection", self.test_agents)
        lay.addLayout(_row(self.agent_start, self.agent_copy, self.agent_test, None))
        self.agent_note = _label("", "dim")
        lay.addWidget(self.agent_note)
        lay.addWidget(_label("Copy configuration includes a private key hidden above. Sessions expire in one hour. Disconnect or quit "
                             "Jester to revoke access. Each session needs a fresh configuration.", "dim"))
        self._agent_mode_chosen("ask")
        self.agent_config()

    def agent_config(self):
        from .agent_link import FILES, snippet, steps
        client = self.agent_client.currentText()
        self.agent_hint.setText("\n".join(f"{n}. {step}" for n, step in enumerate(steps(client), 1)) + (
            "\nThis is for Claude Code on this computer. Claude in a browser tab can’t reach Jester." if client == "Claude Code" else ""))
        address = self.agent_link.address if self.agent_link else ""
        self.agent_text.setPlainText(snippet(client, address, "<hidden>") if address else "")
        self.agent_start.setVisible(client in FILES)
        self.agent_start.setEnabled(bool(address))
        self.agent_copy.setEnabled(bool(address))
        self.agent_test.setEnabled(bool(address))
        self.agent_note.clear()

    def enable_agents(self):
        from .agent_link import AgentLink
        if self.runner is None:
            self.agent_note.setText("Open Tools from the running Jester desktop app.")
            return
        if not self.agent_link:
            self.agent_link = AgentLink(self.runner, self)
            self.agent_link.changed.connect(self.agent_status.setText)
            self.agent_link.changed.connect(self._agent_state)
            self.agent_link.granted.connect(self._agent_grants)
        phone = ""
        if self.agent_phone.isChecked():
            t = self.runner.together
            connected = [who for who in t.peers.phones if t.peers.connected(who)] if t else []
            if len(connected) != 1 or not self.cfg().devices.get("enabled", True):
                self.agent_note.setText("Connect exactly one phone under Tools → Phone, then start a new session.")
                return
            phone = connected[0]
        try:
            self.agent_link.enable(self.agent_preview.isChecked(), phone)
        except OSError as e:
            self.agent_note.setText(str(e))
            return
        self.agent_phone.setEnabled(False)
        self.agent_preview.setEnabled(False)
        self.agent_enable.setEnabled(False)
        self.agent_disable.setEnabled(True)
        self.agent_stop.setEnabled(True)
        if self.agent_modes["auto"].isChecked():        # chosen before the session began
            self.agent_link.set_policy("auto")
        self.agent_config()

    def _agent_mode_chosen(self, mode):
        """Full access begins only with a click of its own, which says what, where and how long. The others begin at once."""
        from .agent_work import ABOUT
        self.agent_trust.setVisible(mode == "full")
        self.agent_modes[mode].setChecked(True)
        self.agent_note.clear()
        if self.agent_link and self.agent_link.address and not (mode == "full" == self.agent_link.mode):
            self.agent_link.set_policy("ask" if mode == "full" else mode)
        self.agent_about.setText(ABOUT[mode] + (" It begins with “Give full access”." if mode == "full" else ""))

    def trust_agent(self):
        caps = [key for key, tick in self.agent_caps.items() if tick.isChecked()]
        names = [a.strip() for a in self.agent_apps.text().split(",") if a.strip()]
        if not caps:
            self.agent_note.setText("Tick at least one thing it may do.")
            return
        if not (self.agent_link and self.agent_link.address):
            self.enable_agents()                # one click for both
            if not (self.agent_link and self.agent_link.address):
                return
        try:
            self.agent_link.set_policy("full", self.agent_minutes.currentData(), caps, names)
        except ValueError:
            self.agent_note.setText("One of these programs' names can't be read.")
            return
        self.agent_note.clear()

    def revoke_agents(self):
        if self.agent_link:
            self.agent_link.revoke()

    def stop_agents(self):
        if self.agent_link:
            self.agent_link.stop_all()
            self.agent_note.setText("Stopped. Nothing is allowed without asking.")

    def _agent_grants(self):
        """What is allowed now, and for how long still."""
        from .agent_work import ABOUT, MODES
        link = self.agent_link
        on = bool(link and link.address)
        now = link.grants() if on else []
        mode = link.mode if on else "ask"
        self.agent_allowed.setText("\n".join(f"Active now: {what}. {left // 60}:{left % 60:02} left." + (
            f" Last: {last[-1]}" if last else "") for what, left, last in now))
        self.agent_revoke.setVisible(bool(now))
        self.agent_allowed.setVisible(bool(now))
        self.on_agents(f"{MODES[mode]} for connected programs, {max(1, now[0][1] // 60)} min left" if mode != "ask" and now else "")
        if on and not (mode == "ask" and self.agent_trust.isVisibleTo(self)):       # not while you are still choosing
            self.agent_modes[mode].setChecked(True)
            self.agent_about.setText(ABOUT[mode])
            self.agent_trust.hide()

    def disconnect_agents(self):
        if self.agent_link:
            self.agent_link.disable()

    def _agent_state(self, state):
        if state != "Off":
            return
        self._forget_copied_key()
        self.agent_disable.setEnabled(False)
        self.agent_phone.setEnabled(True)
        self.agent_phone.setChecked(False)
        self.agent_preview.setEnabled(True)
        self.agent_preview.setChecked(False)
        self.agent_enable.setEnabled(True)
        self.agent_stop.setEnabled(False)
        self._agent_mode_chosen("ask")
        self._agent_grants()
        self.agent_config()

    def copy_agents(self):
        if self.agent_link and self.agent_link.address:
            from .agent_link import private_text, snippet
            client = self.agent_client.currentText()
            QGuiApplication.clipboard().setMimeData(private_text(snippet(client, self.agent_link.address, self.agent_link.token)))
            self._agent_copied = self.agent_link.address
            self.agent_note.setText("Copied with a temporary key. Paste only in private settings. "
                                    "It leaves the clipboard when the session ends.")

    def copy_agent_start(self):
        if self.agent_link and self.agent_link.address:
            from .agent_link import start_command
            client = self.agent_client.currentText()
            try:
                path = self.agent_link.save(client)
            except OSError as e:
                self.agent_note.setText(f"Couldn’t save the configuration file: {e.strerror or e}. Use Copy configuration.")
                return
            QGuiApplication.clipboard().setText(start_command(client, path))
            self.agent_note.setText("Copied. Paste it in " + ("PowerShell" if sys.platform == "win32" else "a terminal") + ". It points to a private "
                                    f"file with the temporary key, {path}, which Jester deletes when the session ends.")

    def _forget_copied_key(self):
        """The session is over: take its key off the clipboard, unless you copied something else since."""
        copied, self._agent_copied = self._agent_copied, ""
        clipboard = QGuiApplication.clipboard()
        if copied and copied in clipboard.text():
            clipboard.clear()

    def test_agents(self):
        from .agent_link import SESSION_ENV, command
        from .widgets import Later
        from jester_core.tools.mcp import Server
        link = self.agent_link
        if not link or not link.address:
            return
        if link.pipe:
            self.agent_note.setText("A client is connected. Ask it to call jester_info or close it to run this test.")
            return
        address = link.address
        cmd = command(address)
        token = link.token
        self.agent_test.setEnabled(False)
        self.agent_note.setText("Checking the local MCP connection…")
        later = Later(self)

        def finish(ok):
            if address == link.address:
                self.agent_test.setEnabled(True)
                self.agent_note.setText("Connected. The client can request tasks." if ok else
                                        "Connection failed. Check that the Jester CLI is installed and no client is connected.")
            later.deleteLater()

        def check():
            ok = False
            server = Server("jester-check", {"command": cmd[0], "args": cmd[1:], "env": {SESSION_ENV: token}})
            try:
                server.connect()
                tools = {t["name"]: t for t in server.raw_tools}
                ok = "jester_task" in tools and json.loads(server.call(tools["jester_info"], {})).get("tasks") is True
            except Exception:
                pass
            finally:
                server.close()
                later.call.emit(lambda: finish(ok))

        threading.Thread(target=check, daemon=True).start()

    def _mcp_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("Let Jester use tools from other MCP servers. Paste the server’s JSON, web address or "
                             "command. Every use of a connected tool asks you first."))
        lay.addLayout(_row(_button("External agents · Let an MCP client use Jester…", lambda: self.shell.show_page(self.agents_index)), None))
        self.servers = QListWidget()
        self.servers.setWordWrap(True)
        self.servers.setAccessibleName("Connections")
        lay.addWidget(self.servers, 1)
        self.paste = QPlainTextEdit()
        self.paste.setPlaceholderText('npx -y @modelcontextprotocol/server-everything\nor https://example.com/mcp\nor {"mcpServers": …}')
        self.paste.setAccessibleName("New connection")
        self.paste.setTabChangesFocus(True)
        self.paste.setFixedHeight(74)
        lay.addWidget(self.paste)
        self.mcp_note = _label("", "dim")
        lay.addWidget(self.mcp_note)
        self.add_btn = _button("Add", self.add_server, primary=True)
        self.no_btn = _button("Cancel", self.cancel_server)
        self.no_btn.hide()
        lay.addLayout(_row(_button("Remove", self.remove_server), None, self.no_btn, self.add_btn))

    def add_server(self) -> None:
        """First press: say exactly what it means. Second press: add it."""
        try:
            if not self._adding:
                self._adding = mcp.parse_paste(self.paste.toPlainText())
                self.mcp_note.setText("Only add servers you trust. Jester will " + "; ".join(
                    f"{plain_command(s)}  ({name})" for name, s in self._adding.items()))
                self.add_btn.setText("Yes, add it")
                self.no_btn.show()
                self.paste.setReadOnly(True)
                return
            servers, notes = mcp.load(), []
            for name, server in self._adding.items():
                server, moved = mcp.hide_keys(server, onboard.keychain_save)
                servers[name] = server
                notes.append(f"Added {name}." + (f" {', '.join(moved)} went to your keychain." if moved else ""))
            mcp.save(servers)
        except (ValueError, OSError) as e:
            self.cancel_server()
            self.mcp_note.setText(str(e))
            return
        self.cancel_server()
        self.paste.clear()
        self.mcp_note.setText(" ".join(notes))
        self.reload()
        self.refresh()

    def cancel_server(self) -> None:
        self._adding = {}
        self.add_btn.setText("Add")
        self.no_btn.hide()
        self.paste.setReadOnly(False)
        self.mcp_note.setText("")

    def remove_server(self) -> None:
        item = self.servers.currentItem()
        if item is None:
            return
        try:
            servers = mcp.load()
            servers.pop(item.data(Qt.ItemDataRole.UserRole), None)
            mcp.save(servers)
            mcp.forget_pins(str(item.data(Qt.ItemDataRole.UserRole)))
        except (ValueError, OSError) as e:
            self.mcp_note.setText(str(e))
            return
        self.reload()
        self.refresh()

    # ------------------------------------------------------------ skills

    def _skills_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("When a task went well, say <b>“save this as a skill called weekly report”</b>. Then just say "
                             "<b>“weekly report”</b>: Jester repeats it with the steps that worked."))
        self.learn = QCheckBox("Suggest repeated workflows until Jester exits")
        self.learn.clicked.connect(self._learn)
        self.review = _button("Review suggestion…", self._review)
        self.discard = _button("Discard", self._discard)
        lay.addLayout(_row(self.learn, None, self.review, self.discard))
        lay.addWidget(_label("After two matching successful tasks, review the request and steps here. "
                             "Click labels may contain private information. Turn off to clear suggestions. "
                             "Only saved skills persist. Nothing runs automatically.", "dim"))
        self.skill_list = QListWidget()
        self.skill_list.setWordWrap(True)
        self.skill_list.setAccessibleName("Skills")
        lay.addWidget(self.skill_list, 1)
        self.skill_note = _label("", "dim")
        lay.addWidget(self.skill_note)
        lay.addLayout(_row(_button("Delete", self.delete_skill), None, _button("Import SKILL.md…", self.pick_skill)))

    def _learn(self, enabled):
        if self.runner is None:
            return
        if enabled and self.cfg().skills.get("enabled", True):
            from .suggestions import Suggestions
            self.runner.suggestions = Suggestions()
        else:
            self.runner.suggestions = None
        self.refresh()

    def _discard(self):
        if tracker := getattr(self.runner, "suggestions", None):
            tracker.draft = None
        self.refresh()

    def _review(self):
        tracker = getattr(self.runner, "suggestions", None)
        if not tracker or not tracker.draft:
            return
        draft = tracker.draft
        dialog = QDialog(self)
        dialog.setWindowTitle("Review a repeated workflow")
        dialog.resize(530, 480)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_label("Original request · kept with this skill"))
        task = QPlainTextEdit()
        task.setPlainText(draft.task)
        task.setReadOnly(True)
        task.setAccessibleName("Original request")
        layout.addWidget(task)
        name = QLineEdit()
        name.setPlaceholderText("Skill name, at least two words")
        name.setAccessibleName("New skill name")
        name.setMaxLength(skills.rules()["max_name_chars"])
        layout.addWidget(name)
        layout.addWidget(_label("Edit the steps before saving. Remove anything private or unexpected."))
        guide = QPlainTextEdit()
        guide.setPlainText("\n".join(draft.steps))
        guide.setAccessibleName("Suggested steps")
        layout.addWidget(guide)
        layout.addWidget(_label("Saved locally until deleted. Your planner can receive the guide when you use "
                                "the skill. Normal approvals still apply. Saving does not run it.", "dim"))
        status = _label("")
        status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(status)

        def save():
            if self.runner.suggestions is not tracker or not self.cfg().skills.get("enabled", True):
                dialog.reject()
                return
            ok, message = tracker.save(draft, name.text(), guide.toPlainText())
            if ok:
                dialog.accept()
            else:
                status.setText(message)
        layout.addLayout(_row(_button("Cancel", dialog.reject), None, _button("Save skill", save, True)))
        if dialog.exec():
            self.skill_note.setText("Saved. Say the skill name to run it.")
        dialog.deleteLater()
        self.refresh()

    def pick_skill(self) -> None:
        got, _ = QFileDialog.getOpenFileName(self, "A skill file", str(Path.home()), "Skills (*.md)")
        if got:
            self.import_skill(got)

    def import_skill(self, path: str) -> None:
        try:
            d = skills.from_markdown(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            self.skill_note.setText(f"Couldn't read it: {e}")
            return
        ok, msg = skills.Skills().save(d["name"] or Path(path).parent.name, "", guide=d["body"], check=d["check"])
        self.skill_note.setText(msg if not ok else msg + " It came from a file, so it only guides Jester: say what you want "
                                "along with its name.")
        self.refresh()

    def delete_skill(self) -> None:
        item = self.skill_list.currentItem()
        if item is not None:
            skills.Skills().forget(item.data(Qt.ItemDataRole.UserRole))
            self.refresh()

    # ------------------------------------------------------------ schedule

    def _briefing(self):
        from .briefing_window import BriefingWindow
        dialog = BriefingWindow(self, self.plan)
        dialog.exec()
        dialog.deleteLater()
        self.on_schedules()
        self.refresh()

    def _schedule_tab(self, lay: QVBoxLayout) -> None:
        self.briefing_button = _button("Morning briefing…", self._briefing)
        lay.addLayout(_row(self.briefing_button,
                           _label("Your day from a calendar file or link, now or by itself, and meeting notes", "dim"), None))
        lay.addWidget(_label("Say or type when: <b>“every morning at 9 check my email”</b>, <b>“remind me at 6 to call "
                             "Mum”</b>, <b>“whenever a new file appears in Downloads, sort it”</b>. Start the task with "
                             "<b>“in the background”</b> and it leaves your screen alone. Schedules run while Jester is open."))
        self.plan = schedule.Schedules()
        self.schedule_list = QListWidget()
        self.schedule_list.setWordWrap(True)
        self.schedule_list.setAccessibleName("Schedules")
        self.schedule_list.itemChanged.connect(self._tick_schedule)
        lay.addWidget(self.schedule_list, 1)
        self.new_schedule = QLineEdit()
        self.new_schedule.setPlaceholderText("every weekday at 9:30 open my calendar")
        self.new_schedule.setAccessibleName("New schedule")
        self.new_schedule.returnPressed.connect(self.add_schedule)
        add = _button("Add", self.add_schedule, primary=True)
        add.setAutoDefault(False)
        row = QHBoxLayout()
        row.addWidget(self.new_schedule, 1)
        row.addWidget(add)
        lay.addLayout(row)
        self.schedule_note = _label("", "dim")
        lay.addWidget(self.schedule_note)
        self.at_login = QCheckBox("Start Jester when I sign in")
        self.at_login.setChecked(autostart.enabled())
        self.at_login.toggled.connect(self.set_at_login)
        self.pause_btn = _button("Pause all", self.pause_schedules)
        lay.addLayout(_row(_button("Remove", self.remove_schedule), self.pause_btn, None, self.at_login))

    def add_schedule(self) -> None:
        text = self.new_schedule.text().strip()
        if not text:
            return
        got = schedule.parse(text, self.plan.now())
        if got is None or got.intent not in ("add", "unclear"):
            self.schedule_note.setText("I couldn't find a time in that. Start with it: “every day at 9 …” or “at 6 pm …”.")
            return
        before = len(self.plan.items)
        self.schedule_note.setText(self.plan.handle(text, self._folder_list()) or "")
        if len(self.plan.items) > before:
            self.new_schedule.clear()
        self.on_schedules()
        self.refresh()

    def remove_schedule(self) -> None:
        item = self.schedule_list.currentItem()
        if item is not None:
            self.plan.remove({item.data(Qt.ItemDataRole.UserRole)})
            self.refresh()

    def _tick_schedule(self, item: QListWidgetItem) -> None:
        if not self._filling:
            self.plan.switch(item.data(Qt.ItemDataRole.UserRole), item.checkState() == Qt.CheckState.Checked)
            self.on_schedules()

    def pause_schedules(self) -> None:
        self.plan.set_paused(not self.plan.paused)
        self.on_schedules()
        self.refresh()

    def set_at_login(self, on: bool) -> None:
        try:
            autostart.turn(on)
        except OSError as e:
            self.schedule_note.setText(f"Couldn't change that: {e}")

    def _history_tab(self, lay: QVBoxLayout) -> None:
        from .history_page import HistoryPage
        self.history = HistoryPage(self.cfg, self.reload, lambda: self.together is not None and bool(self.together.peers.phones))
        self.history_index = self.shell.pages.count()
        lay.addWidget(self.history, 1)

    def _schedule_rows(self) -> list[tuple[str, str, bool]]:
        self.plan.reload()
        rows = []
        for i, line in zip(self.plan.items, self.plan.lines(), strict=True):
            last = i.get("last") or {}
            how = "" if not last else "\nLast time: " + ("done" if last.get("ok") else str(last.get("note") or "it failed"))
            rows.append((i["id"], line.removesuffix(" (off)") + how[:160], bool(i["on"])))
        return rows

    # ------------------------------------------------------------ phone

    def _phone_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("Connect the Jester app on your Android phone. Then say <b>“on my phone, …”</b> here or "
                             "<b>“on my computer, …”</b> there, <b>“continue this on my phone”</b>, or <b>“send report.pdf to my "
                             "phone”</b>. The two talk directly on your own network, encrypted; nothing goes through a server."))
        self.phone_list = QListWidget()
        self.phone_list.setAccessibleName("Phones")
        lay.addWidget(self.phone_list, 1)
        self.phone_code = _label("", "code")
        self.phone_code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.phone_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.phone_code.hide()
        lay.addWidget(self.phone_code)
        self.phone_note = _label("", "dim")
        lay.addWidget(self.phone_note)
        self.phone_wall = _button("Let my phone in…", self.let_phone_in)
        self.phone_wall.setAccessibleDescription("Windows asks for an administrator, then lets devices on your own network reach Jester")
        self.phone_wall.hide()
        lay.addLayout(_row(self.phone_wall, None))
        self._wall, self._wall_note, self._wall_busy, self._shown_at = "", "", False, 0.0
        self.phone_boxes: dict[str, QCheckBox] = {}
        for key, text in (("share_memory", "Share what I ask Jester to remember"),
                          ("approve_from_phone", "I can approve steps from the phone"),
                          ("notify_phone", "Tell me on the phone when I'm not at the computer")):
            box = self.phone_boxes[key] = QCheckBox(text)
            box.setChecked(bool(self.cfg().devices.get(key, True)))
            box.toggled.connect(lambda on, k=key: self._set_device(k, on))
            lay.addWidget(box)
        self.chat_button = _button("Shared conversation…", self._conversation)
        lay.addLayout(_row(self.chat_button, _label("Review text with one connected phone", "dim"), None))
        self.phone_connect = _button("Connect a phone", self.connect_phone, primary=True)
        self.phone_forget = _button("Forget", self.forget_phone)
        self.phone_send = _button("Send a file…", self.send_to_phone)
        lay.addLayout(_row(self.phone_forget, self.phone_send, None, self.phone_connect))

    def _conversation(self) -> None:
        from .conversation_window import ConversationWindow
        item = self.phone_list.currentItem()
        who = item.data(Qt.ItemDataRole.UserRole) if item else ""
        t = self.together
        if not t or not who or not t.peers.connected(who):
            self.phone_note.setText("Select a connected phone for Shared conversation.")
            return
        if t.locked() or not (session := t.open_conversation(who)):
            self.phone_note.setText("Unlock this computer and finish any current task first.")
            return
        t.session._review_window = True
        try:
            dialog = ConversationWindow(t, session, self)
            dialog.exec()
            dialog.deleteLater()
        finally:
            t.clear_conversation(session)
            t.session._review_window = False

    def connect_phone(self) -> None:
        t = self.together
        if t is None:
            return
        if t.peers.pairing:
            t.peers.close_pairing()
            self.refresh()
            return
        t.start()
        self._phones_before = set(t.peers.phones)
        code = t.peers.open_pairing()
        self._wall, self._wall_note = firewall.state(t.peers.port) if code else "", ""
        self._shown_at = time.monotonic()
        self.phone_code.setText(devices.show_code(code))
        self.phone_note.setText(f"Can't do that: {t.peers.error}." if not code else "")
        self.refresh()

    def let_phone_in(self) -> None:
        """Your click: Windows itself then asks for an administrator, and only its firewall's rules for Jester change."""
        t = self.together
        if t is None or self._wall_busy:
            return
        self._wall_busy, self._wall_note = True, "Windows is asking whether Jester may change the firewall…"
        port, far = t.peers.port, bool(t.peers.away)

        def ask() -> None:                                 # it waits for your answer; the timer shows what came of it
            try:
                wrong = firewall.allow(port, far)
            except OSError as e:
                wrong = str(e)
            self._wall_note = f"That didn't work: {wrong}." if wrong else "✓ Windows lets your phone in now. Press Connect on the phone again."
            self._wall_busy = False

        threading.Thread(target=ask, name="jester-firewall", daemon=True).start()
        self.refresh()

    def _wall_text(self, reached: bool) -> str:
        """What stands between the phone and this computer, as far as can be told from here."""
        if reached:
            return ""
        if self._wall_note:
            return "\n\n" + self._wall_note
        if self._wall == "closed":
            return ("\n\nWindows' firewall turns your phone away now, so the phone would say “No answer”. Press Let my phone in: Windows "
                    "asks for an administrator, and then only devices on your own network can reach Jester.")
        if time.monotonic() - self._shown_at < 25:
            return ""
        more = " Windows' firewall lets it in on some kinds of network only: press Let my phone in." if self._wall == "partly" else ""
        return ("\n\nNothing from your phone has reached this computer yet." + more + " Is the phone on the same Wi-Fi, not a guest network, "
                "and without a VPN? Another security program's firewall can block it too.")

    def forget_phone(self) -> None:
        item = self.phone_list.currentItem()
        if item is not None and self.together is not None:
            self.together.peers.forget(item.data(Qt.ItemDataRole.UserRole))
            self.refresh()

    def send_to_phone(self) -> None:
        if self.together is None:
            return
        got, _ = QFileDialog.getOpenFileName(self, "Send to your phone", str(Path.home()))
        if got:
            item = self.phone_list.currentItem()
            self.phone_note.setText(self.together.send_file(Path(got), item.data(Qt.ItemDataRole.UserRole) if item else ""))

    def _set_device(self, key: str, on: bool) -> None:
        try:
            onboard.save_devices(self.cfg().source or None, **{key: on})
        except (OSError, ValueError) as e:
            self.phone_note.setText(f"Couldn't save: {e}")
            return
        self.reload()

    def _phone_rows(self) -> list[tuple[str, str]]:
        t = self.together
        if t is None:
            self.phone_connect.setEnabled(False)
            self.phone_note.setText("Off: [devices] is disabled in config.toml, or this isn't the running Jester app.")
            return []
        left = t.peers.pairing
        phones = t.peers.phones
        was, self._pairing = getattr(self, "_pairing", False), bool(left)
        if left:
            if not t.peers.reached and not self._wall_busy:
                self._wall = firewall.state(t.peers.port)              # you may have answered Windows' own question by now
            where = " or ".join(peer.addresses()[:2]) or "this computer's address"
            self.phone_note.setText(f"On the phone, open Jester → Your computer → Connect, and type this code. If it doesn't find the "
                                    f"computer by itself, its address is {where}. The code lasts {int(left // 60)}:{int(left % 60):02d}."
                                    + self._wall_text(t.peers.reached))
        elif was:
            new = [n for k, n in phones.items() if k not in getattr(self, "_phones_before", set())]
            self.phone_note.setText(f"✓ {new[0]} is connected." if new else "The code is no longer valid.")
        self.phone_code.setVisible(bool(left))
        self.phone_wall.setVisible(bool(left) and not t.peers.reached and self._wall in ("closed", "partly"))
        self.phone_wall.setEnabled(not self._wall_busy)
        self.phone_connect.setText("Cancel" if left else "Connect a phone")
        self.phone_forget.setEnabled(bool(phones))
        self.phone_send.setEnabled(bool(phones))
        return [(k, f"{n}   " + ("● connected" if t.peers.connected(k) else "○ not connected now")) for k, n in phones.items()]

    # ------------------------------------------------------------ keeping it current

    def refresh(self) -> None:
        cfg, kit = self.cfg(), self.kit()
        available = self.runner is not None and cfg.skills.get("enabled", True)
        tracker = getattr(self.runner, "suggestions", None)
        if tracker and not available:
            self.runner.suggestions = tracker = None
        self.learn.setEnabled(available)
        self.learn.setChecked(bool(tracker))
        self.learn.setToolTip("" if available else "Requires a running session with skills enabled.")
        self.review.setVisible(bool(tracker and tracker.draft))
        self.discard.setVisible(bool(tracker and tracker.draft))
        if self.shell.pages.currentIndex() == self.parallel_index:
            self._parallel_state()
        if self.agent_link and self.shell.pages.currentIndex() == self.agents_index:
            self._agent_grants()
        if self.shell.pages.currentIndex() == self.history_index:
            self.history.refresh()
        link = kit.browser
        if link is None:
            state = "Off: [browser] or [tools] is disabled in config.toml."
        elif link.error:
            state = f"Can't connect: {link.error}."
        elif link.connected:
            state = f"✓ Connected: {', '.join(link.paired)}"
        elif link.paired:
            state = f"Paired with {', '.join(link.paired)}, waiting for it to open."
        else:
            state = "No browser connected yet."
        self.browser_state.setText(state)
        self.connect_btn.setEnabled(link is not None and not link.error)
        self.unpair_btn.setEnabled(bool(link and link.paired))
        if link is not None and self.code.isVisible() and set(link._keys) - getattr(self, "_before", set()):
            self.code.hide()  # used

        servers: list[tuple[str, str]] = []
        for name, s in kit.mcp.servers.items():
            servers.append((name, f"{name}: " + (f"{len(s.raw_tools)} tools" if s.state == "on" else
                                                 "connecting…" if s.state in ("off", "connecting") else s.error)))
        saved = [(s["name"], f"{s['name']}\n{(s.get('task') or 'A guide from a file')[:90]}") for s in skills.Skills().items]
        folders = [(f, f if Path(f).expanduser().is_dir() else f"{f}  (not found)") for f in map(str, cfg.files.get("folders") or [])]
        plans = self._schedule_rows()
        self.pause_btn.setText("Resume all" if self.plan.paused else "Pause all")
        self.pause_btn.setEnabled(bool(plans))
        phones = self._phone_rows()
        now = (servers, saved, folders, plans, phones)
        if now == self._shown:
            return  # leave the selection alone
        self._shown = now
        self._filling = True
        for box, rows in ((self.phone_list, phones), (self.servers, servers), (self.skill_list, saved), (self.folders, folders),
                          (self.schedule_list, [(i, text) for i, text, _ in plans])):
            keep = box.currentItem().data(Qt.ItemDataRole.UserRole) if box.currentItem() else None
            box.clear()
            for key, text in rows:
                it = QListWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, key)
                box.addItem(it)
                if key == keep:
                    box.setCurrentItem(it)
        for n, (_, _, on) in enumerate(plans):
            self.schedule_list.item(n).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._filling = False

