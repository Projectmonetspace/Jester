"""Everything Jester can use besides the screen, put together from your settings."""

from __future__ import annotations

from ..config import Config
from . import ToolBox
from .files import Files
from .mcp import Connections


class Kit:
    """The tools you turned on. start() connects in the background; close() ends every server it started."""

    def __init__(self, cfg: Config, wait_s: float = 2.0, connections: Connections | None = None) -> None:
        self.on = bool(cfg.tools.get("enabled", True))
        self.wait_s = wait_s     # how long a task may wait for servers that are still starting
        self.box = ToolBox()
        self.files = Files(list(cfg.files.get("folders") or []) if self.on else [])
        self.box.add(*self.files.tools())
        self.mcp = connections if connections is not None else Connections(None if self.on else {})
        self.box.add_source(self._mcp_tools)

    def _mcp_tools(self) -> list:
        self.mcp.wait(self.wait_s)
        return self.mcp.tools()

    def start(self) -> None:
        self.mcp.start()

    def close(self) -> None:
        self.mcp.close()
