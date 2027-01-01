"""Everything Jester can use besides the screen, put together from your settings."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from ..config import Config
from . import Tool, ToolBox, browser
from .claims import Claims, View
from .files import BIN_DAYS, Files
from .mcp import CALL_S, Connections, Server
from .places import Lists


class Kit:
    """The tools you turned on. start() connects in the background; close() ends every server it started."""

    def __init__(self, cfg: Config, wait_s: float = 2.0, connections: Connections | None = None,
                 link: "browser.Link | None" = None) -> None:
        self.on = bool(cfg.tools.get("enabled", True))
        self.wait_s = wait_s     # how long a task may wait for servers that are still starting
        self.box = ToolBox()
        self.files = Files(list(cfg.files.get("folders") or []) if self.on else [],
                           keep_days=int(cfg.files.get("keep_deleted_days") or BIN_DAYS))
        self.claims = Claims()
        self.lists = Lists(self.files)
        self._own_files(self.box, self.files.tools())
        Server.call_s = float(cfg.tools.get("timeout_s") or CALL_S)
        self.mcp = connections if connections is not None else Connections(None if self.on else {})
        self.box.add_source(self._mcp_tools)
        self.extra: Callable[[], Iterable[Tool]] = lambda: []    # what the app adds (sending a file to your phone)
        self.box.add_source(lambda: self.extra())
        self.browser: browser.Link | None = None
        port = int(cfg.browser.get("port", 47831))
        if self.on and cfg.browser.get("enabled", True):
            # The link outlives a settings change: a browser stays connected through it.
            self.browser = link if link is not None and link.port == port else browser.Link(port)
        self._never = [str(a) for a in cfg.safety.get("blocked_apps") or []]
        self.box.add_source(lambda: browser.tools(self.browser, self._never) if self.browser else [], near=True)

    def _own_files(self, box: ToolBox, tools: Iterable[Tool]) -> None:
        view, tools = View(self.claims, self.files), list(tools)
        box.add(*view.tools([*tools, *(self.lists.tools() if tools else [])]))
        box.release = view.release

    def background_box(self, ask: Any) -> ToolBox:
        """The tools of a background task: files (but nothing that opens a window), connections, its own browser tab."""
        box = ToolBox()
        self._own_files(box, (t for t in self.files.tools() if t.name != "files.open"))
        box.add_source(self._mcp_tools)
        box.add_source(lambda: self.extra())
        box.add_source(lambda: browser.own_tab_tools(ask, self._never) if self.browser and self.browser.connected else [])
        return box

    def worker_box(self, files: bool) -> ToolBox:
        """The tools of a task on another screen: your connections, and your files if that screen is on this computer."""
        box = ToolBox()
        self._own_files(box, (t for t in self.files.tools() if files and t.name != "files.open"))
        box.add_source(self._mcp_tools)
        return box

    def _mcp_tools(self) -> list:
        self.mcp.wait(self.wait_s)
        return self.mcp.tools()

    def start(self) -> None:
        self.mcp.start()
        if self.browser is not None:
            self.browser.start()

    def close(self, keep: "browser.Link | None" = None) -> None:
        if self.browser is not None and self.browser is not keep:
            self.browser.stop()
        self.mcp.close()
