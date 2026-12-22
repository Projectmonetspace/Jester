"""The Tools window: what Jester may use besides the screen. Browser, folders, connections, skills.

Everything here is off until you turn it on, and applies from the next task.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jester_core import onboard, skills
from jester_core.config import Config
from jester_core.tools import mcp
from jester_core.tools.kit import Kit
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .hud.theme import BALLS
from .page import install_extension
from .setup_window import STYLE

log = logging.getLogger(__name__)

EXTRA = """
QTabWidget::pane { border: 0; border-top: 1px solid rgba(255,255,255,0.10); }
QTabBar::tab { background: transparent; color: #A3A3B2; padding: 9px 16px; font-size: 13px; border: 0;
               border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #FFFFFF; border-bottom: 2px solid #A78BFA; }
QTabBar::tab:focus { color: #FFFFFF; }
QLabel#code { font-size: 30px; font-weight: 600; letter-spacing: 6px; color: #FBBF24; }
QLabel#error { color: #FCA5A5; font-size: 12px; }
QPlainTextEdit { background: rgba(255,255,255,0.07); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
                 border-radius: 10px; padding: 6px 8px; font-size: 13px; }
QPlainTextEdit:focus { border-color: #A78BFA; }
QTabWidget QWidget#pane { background: #12121A; }
"""


def _label(text: str = "", name: str = "") -> QLabel:
    w = QLabel(text)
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
                 parent: QWidget | None = None) -> None:
        """cfg and kit give the current ones (they change when something is saved); reload applies what was saved."""
        super().__init__(parent)
        self.cfg, self.kit, self.reload = cfg, kit, reload
        self._adding: dict[str, dict[str, Any]] = {}
        self._shown: Any = None
        self.setWindowTitle("Jester tools")
        self.setStyleSheet(STYLE + EXTRA)
        self.setMinimumSize(600, 540)
        self.resize(640, 580)

        dots = "".join(f'<span style="color:{c}">●</span>' for c in BALLS)
        title = _label(f"{dots}&nbsp; Tools", "title")
        intro = _label("What Jester may use besides your screen. Anything that sends, deletes or replaces something "
                       "still asks you first.", "dim")
        self.tabs = QTabWidget()
        for name, build in (("Browser", self._browser_tab), ("Folders", self._folders_tab),
                            ("Connections", self._mcp_tab), ("Skills", self._skills_tab)):
            page = QWidget()
            page.setObjectName("pane")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(16, 16, 16, 14)
            lay.setSpacing(10)
            build(lay)
            self.tabs.addTab(page, name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(title)
        lay.addWidget(intro)
        lay.addWidget(self.tabs, 1)
        lay.addLayout(_row(None, _button("Done", self.accept)))
        self.refresh()
        self._timer = QTimer(self)  # browsers and servers come and go by themselves
        self._timer.timeout.connect(lambda: self.isVisible() and self.refresh())
        self._timer.start(700)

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

    def _mcp_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("Connect apps through MCP servers. Paste what the server's page shows: its JSON, a web address or a "
                             "command. Every use of a connected tool asks you first."))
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
        except (ValueError, OSError) as e:
            self.mcp_note.setText(str(e))
            return
        self.reload()
        self.refresh()

    # ------------------------------------------------------------ skills

    def _skills_tab(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_label("When a task went well, say <b>“save this as a skill called weekly report”</b>. Then just say "
                             "<b>“weekly report”</b>: Jester repeats it with the steps that worked."))
        self.skill_list = QListWidget()
        self.skill_list.setWordWrap(True)
        self.skill_list.setAccessibleName("Skills")
        lay.addWidget(self.skill_list, 1)
        self.skill_note = _label("", "dim")
        lay.addWidget(self.skill_note)
        lay.addLayout(_row(_button("Delete", self.delete_skill), None, _button("Import SKILL.md…", self.pick_skill)))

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
        ok, msg = skills.Skills().save(d["name"] or Path(path).parent.name, "", guide=d["body"])
        self.skill_note.setText(msg if not ok else msg + " It came from a file, so it only guides Jester: say what you want "
                                "along with its name.")
        self.refresh()

    def delete_skill(self) -> None:
        item = self.skill_list.currentItem()
        if item is not None:
            skills.Skills().forget(item.data(Qt.ItemDataRole.UserRole))
            self.refresh()

    # ------------------------------------------------------------ keeping it current

    def refresh(self) -> None:
        cfg, kit = self.cfg(), self.kit()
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
        now = (servers, saved, folders)
        if now == self._shown:
            return  # leave the selection alone
        self._shown = now
        for box, rows in ((self.servers, servers), (self.skill_list, saved), (self.folders, folders)):
            keep = box.currentItem().data(Qt.ItemDataRole.UserRole) if box.currentItem() else None
            box.clear()
            for key, text in rows:
                it = QListWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, key)
                box.addItem(it)
                if key == keep:
                    box.setCurrentItem(it)

