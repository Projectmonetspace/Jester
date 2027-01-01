"""What a program you connected may ask for in single steps, and what you allowed it to do without asking each time.

Every tool here names exactly one thing. Jester does it by itself: no model is asked, and the same safety rules, cards, Stop and blocked
apps hold as for your own tasks. Whether you are asked first is decided by the mode you chose:

- ask: every request is a question of its own. This is where every session starts.
- task: the program tells its goal, what it needs and in which programs. One yes covers that, for ten minutes and at most 40 steps.
- session: you choose what and where for 15, 30 or 60 minutes, for the one program that uses it first.

A program can only ask. It never gets more than what stands on the question you answered, and deleting, replacing, closing, private
addresses and keys that lead out of a program are asked every time.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from jester_core import apps, direct, privacy, tools
from jester_core.direct import Direct
from jester_core.loop import TaskResult
from jester_core.safety.gate import RiskGate
from jester_core.tools.browser import ask_open
from jester_core.usage import UsageTracker

from .mcp_stdio import tool

log = logging.getLogger(__name__)
CAPABILITIES = {"calculate": "Use the calculator", "apps": "Open programs", "windows": "Minimize, maximize and switch windows",
                "control": "Click, type and press keys", "browser": "Open web pages", "files": "Make, move and read files in your folders"}
NEEDS_APPS = ("apps", "windows", "control")
MODES = {"ask": "Ask every time", "task": "Ask once per task", "session": "Trust for this session"}
MINUTES = (15, 30, 60)
TASK_S, TASK_STEPS = 600.0, 40
MAX_APPS = 12
WINDOW = ("minimize", "maximize", "restore", "focus", "close")
PAGES = {"back": ["alt", "left"], "forward": ["alt", "right"], "reload": ["ctrl", "r"], "new_tab": ["ctrl", "t"]}
PAGES_MAC = {"back": ["cmd", "["], "forward": ["cmd", "]"], "reload": ["cmd", "r"], "new_tab": ["cmd", "t"]}
FILE_ACTIONS = ("write", "move", "copy", "delete", "open", "list", "read", "find")
END = " The answer is the result, or a task_id for jester_status if it takes longer."


def _text(most: int, about: str = "") -> dict[str, Any]:
    return {"type": "string", "minLength": 1, "maxLength": most, **({"description": about} if about else {})}


def _some(need: tuple[str, ...], doc: dict[str, Any]) -> dict[str, Any]:
    doc["inputSchema"]["required"] = list(need)
    return doc


_APP = _text(80, "The program's name, as in its menu")
TOOLS = {t["name"]: t for t in (
    _some(("expression",), tool("jester_calculate", "Work out a sum. With show_in, open that calculator program, type it there and read its display: one call does all of it." + END,
                                expression=_text(120, "For example 847 * 36"), show_in=_APP)),
    tool("jester_open_app", "Open a program, or bring it to the front." + END, app=_APP),
    tool("jester_window", "Minimize, maximize, restore, focus or close one window of an open program." + END,
         action={"type": "string", "enum": list(WINDOW)}, app=_APP),
    tool("jester_click", "Click the one control with exactly this name, in this program. It must be in front." + END,
         app=_APP, control=_text(120)),
    _some(("app", "text"), tool("jester_type", "Type text in this program, into the named field or where the keyboard is. submit presses Enter." + END,
                                app=_APP, text=_text(900), control=_text(120), submit={"type": "boolean"})),
    tool("jester_hotkey", "Press one key combination in this program, for example [\"ctrl\", \"s\"]." + END,
         app=_APP, keys={"type": "array", "minItems": 1, "maxItems": 4, "items": _text(12)}),
    _some(("action",), tool("jester_browser", "Open a web address in the user's browser, or go back, forward, reload, new_tab there." + END,
                            action={"type": "string", "enum": ["go_to", *PAGES]}, url=_text(1900))),
    _some(("action",), tool("jester_files", "One file operation inside the folders the user allowed. from/to are for move and copy, query for find. "
                            "What list, read and find say is shown to the user first." + END,
                            action={"type": "string", "enum": list(FILE_ACTIONS)}, path=_text(400), text={"type": "string", "maxLength": 9000},
                            to=_text(400), query=_text(200))),
)}
START = tool("jester_start", "Ask once for all single steps of one task: its goal, what it needs (capabilities) and in which programs (apps, may be empty). "
             "After the user's yes, use the other tools until jester_finish, ten minutes or 40 steps. Only in the mode “Ask once per task”.",
             goal=_text(300), capabilities={"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string", "enum": list(CAPABILITIES)}},
             apps={"type": "array", "maxItems": MAX_APPS, "items": _text(80)})
FINISH = tool("jester_finish", "Give back what jester_start was allowed.", task_id={"type": "string", "maxLength": 32})


@dataclass
class Work:
    """One request, as it will be done and as you are asked about it."""
    said: str                           # for the question: everything that matters stands in it
    capability: str = ""
    app: str = ""                       # must be among the programs you chose; "" when none matters
    what: Direct | None = None          # None: a model works it out
    always: str = ""                    # why it is asked each time, whatever was allowed
    reads: bool = False                 # its result is yours: shown to you before it is given away
    blocked: str = ""                   # why your settings never allow it
    lane: str = "screen"                # screen: one at a time, it has the mouse. files, sum: beside it


def _name(text: Any, most: int = 80) -> str:
    s = " ".join(str(text).split()) if isinstance(text, str) and text.isprintable() else ""
    if not s or len(s) > most:
        raise ValueError
    return s


def leaves(keys: set[str], mac: bool = sys.platform == "darwin") -> bool:
    """Keys that do something outside of the program in front, or end it."""
    if keys & {"win", "super", "meta", "printscreen", "power", "sleep"} and not (mac and keys & {"meta"}):
        return True
    if mac:
        return bool("cmd" in keys and keys & {"tab", "space", "q", "w", "`"}) or {"ctrl", "up"} <= keys or {"ctrl", "down"} <= keys \
            or {"cmd", "alt", "escape"} <= keys
    return bool("alt" in keys and keys & {"tab", "f4", "space", "escape", "f2", "f1"}) or {"ctrl", "alt"} <= keys or {"ctrl", "escape"} <= keys \
        or {"ctrl", "shift", "escape"} <= keys or ("cmd" in keys) or bool("ctrl" in keys and keys & {"w", "q", "f4"})


_KEYS = {"control": "ctrl", "command": "cmd", "option": "alt", "return": "enter", "esc": "escape", "windows": "win"}


def own(app: str) -> bool:
    return "jester" in apps.words(app)


def read(name: str, args: dict[str, Any]) -> Work:
    """The request in this tool call. ValueError: it isn't one."""
    props = TOOLS[name]["inputSchema"]
    if set(args) - set(props["properties"]) or set(props["required"]) - set(args):
        raise ValueError
    app = _name(args["app"]) if "app" in args else ""
    if own(app) or own(str(args.get("show_in") or "")):
        raise ValueError
    if name == "jester_calculate":
        show = _name(args["show_in"]) if "show_in" in args else ""
        d = direct.sum_of(_name(args["expression"], 120), show)
        if d is None or show and not direct.is_calculator(show):
            raise ValueError
        return Work(f"Calculate {d.said}" + (f" in {show}" if show else ""), "calculate" if show else "", show, d, lane="screen" if show else "sum")
    if name == "jester_open_app":
        return Work(f"Open {app}", "apps", app, Direct("app", app=app))
    if name == "jester_window":
        op = args["action"]
        if op not in WINDOW:
            raise ValueError
        return Work(f"{op.capitalize()} {app}", "windows", app, Direct("window", app=app, args={"op": op}),
                    "It closes a window. Work that isn't saved may be lost." if op == "close" else "")
    if name == "jester_click":
        control = _name(args["control"], 120)
        return Work(f"Click “{control}” in {app}", "control", app, Direct("control", app=app, steps=({"action": "click", "control": control},)))
    if name == "jester_type":
        text, control, submit = args["text"], args.get("control"), args.get("submit", False)
        if not isinstance(text, str) or not 0 < len(text) <= 900 or not text.replace("\n", " ").replace("\t", " ").isprintable() \
                or not isinstance(submit, bool):
            raise ValueError
        where = {"control": _name(control, 120)} if control is not None else {}
        return Work(f"Type “{text}” in {app}" + (f", field “{where['control']}”" if where else "") + (", then press Enter" if submit else ""), "control", app,
                    Direct("control", app=app, steps=({"action": "type", "text": text, **where, **({"submit": True} if submit else {})},)))
    if name == "jester_hotkey":
        keys = args["keys"]
        if not isinstance(keys, list) or not 1 <= len(keys) <= 4 or not all(isinstance(k, str) and 0 < len(k) <= 12 and k.isprintable() for k in keys):
            raise ValueError
        keys = [_KEYS.get(k.strip().lower(), k.strip().lower()) for k in keys]
        return Work(f"Press {'+'.join(keys)} in {app}", "control", app, Direct("control", app=app, steps=({"action": "hotkey", "keys": keys},)),
                    "These keys can lead out of the program, or close it." if leaves(set(keys)) else "")
    if name == "jester_browser":
        op = args["action"]
        if op == "go_to":
            url = args.get("url")
            if not isinstance(url, str) or not url.isprintable() or " " in url or not direct.address(url):
                raise ValueError
            ask = ask_open({"url": url})
            return Work(f"Open {url}", "browser", "", Direct("go_to", url=url), ask.prompt if ask else "")
        if op not in PAGES or "url" in args:
            raise ValueError
        keys = (PAGES_MAC if sys.platform == "darwin" else PAGES)[op]
        return Work({"back": "Go back", "forward": "Go forward", "reload": "Reload the page", "new_tab": "Open a new tab"}[op] + " in the browser", "browser", "",
                    Direct("control", app="browser", steps=({"action": "hotkey", "keys": keys},)))
    return _file(args)


def _file(args: dict[str, Any]) -> Work:
    op = args["action"]
    need = {"write": {"path", "text"}, "move": {"path", "to"}, "copy": {"path", "to"}, "find": {"query"}}.get(op, {"path"})
    if op not in FILE_ACTIONS or set(args) - {"action"} - need - ({"path"} if op == "find" else set()) or need - set(args):
        raise ValueError
    path = _name(args["path"], 400) if "path" in args else ""
    if op == "write":
        text = args["text"]
        if not isinstance(text, str) or len(text) > 9000:
            raise ValueError
        shown = text if len(text) <= 500 else f"{text[:500]}… ({len(text)} characters)"
        return Work(f"Write the file {path} with this text:\n{shown}", "files", "", Direct("files", tool="files.write", args={"path": path, "text": text}), lane="files")
    if op in ("move", "copy"):
        to = _name(args["to"], 400)
        return Work(f"{op.capitalize()} {path} to {to}", "files", "",
                    Direct("files", tool="files.move", args={"from": path, "to": to, **({"copy": True} if op == "copy" else {})}), lane="files")
    if op == "delete":
        return Work(f"Delete {path}", "files", "", Direct("files", tool="files.delete", args={"path": path}), lane="files")
    if op == "open":
        return Work(f"Open {path}", "files", "", Direct("files", tool="files.open", args={"path": path}))
    what = {"query": _name(args["query"], 200), **({"path": path} if path else {})} if op == "find" else {"path": path}
    said = {"list": f"See what is in {path}", "read": f"Read {path}", "find": f"Look for files like “{what.get('query')}”"}[op]
    return Work(said, "files", "", Direct("files", tool=f"files.{op}", args=what), reads=True, lane="files")


def from_words(text: str) -> Work | None:
    """A request in words that means exactly one of these, and nothing else. None: it takes a model."""
    d = direct.match(text)
    if d is not None:
        if d.kind == "sum":
            return Work(text, "", "", d, lane="sum")
        if d.kind == "calculator":
            return Work(text, "calculate", d.app, d)
        if d.kind == "go_to":
            ask = ask_open({"url": d.url})
            return Work(text, "apps" if d.app else "browser", d.app, d, ask.prompt if ask else "")
        reads = d.tool in ("files.list", "files.read", "files.find")
        return Work(text, "files", "", d, "", reads, lane="screen" if d.tool == "files.open" else "files")
    from jester_core import fastpath

    from .window_commands import OPERATIONS, commands
    steps = [a for a in fastpath.match(text, "desktop") or [] if a["action"] != "done"]
    if len(steps) == 1 and steps[0]["action"] == "open_app" and not own(steps[0]["name"]):
        return Work(text, "apps", steps[0]["name"], Direct("app", app=steps[0]["name"]))
    got = commands(text, unix=sys.platform != "win32")
    if got and len(got) == 1 and got[0][1] and got[0][0] in OPERATIONS and not own(got[0][1]):
        return Work(text, "windows", got[0][1], Direct("window", app=got[0][1], args={"op": got[0][0]}))
    return None


# ------------------------------------------------------------------------------------------------ files, without the screen

def question(box: Any, cfg: Any, work: Work) -> str:
    """What has to be asked before this file operation, by the same rules as for your own tasks. "" if nothing."""
    d = work.what
    tool = box.own(d.tool) if box is not None and d is not None else None
    if d is None or tool is None or tools.missing(tool, d.args):
        return ""
    got = RiskGate(cfg.safety.get("extra_risk_words") or None, cfg.safety).evaluate_tool({"action": "tool", "name": d.tool, "args": d.args}, tool.check(d.args))
    work.blocked = got.reason if got.decision == "block" else ""
    return got.prompt if got.decision == "approve" else ""


def do_files(box: Any, work: Work, cancel: threading.Event, hide: bool = True) -> TaskResult:
    """One file operation in a thread of its own. What was asked about is what is done: nothing is checked anew in between."""
    d, usage = work.what, UsageTracker()

    def end(ok: bool, said: str) -> TaskResult:
        if cancel.is_set() and not ok:
            return TaskResult("", "stopped", "Stopped by you", False, 0, usage, plain=True)
        return TaskResult("", "done" if ok else "failed", said, ok, 1, usage, verified=ok or None, plain=ok and not work.reads or not ok)
    tool = box.own(d.tool) if box is not None and d is not None else None
    if d is None or tool is None:
        return end(False, "Jester may not use any folder. The user can allow one in Tools.")
    try:
        if work.blocked:
            raise tools.ToolError(work.blocked)
        if cancel.is_set():
            return end(False, "")
        if d.folder and box.own("files.list").run({"path": d.folder}, cancel) is None:
            raise tools.ToolError("no such folder")
        got = str(tool.run(d.args, cancel))
    except tools.ToolError as e:
        return end(False, f"Not done: {e}"[:300])
    except Exception as e:
        log.exception("a file operation failed")
        return end(False, f"Not done: {type(e).__name__}")
    finally:
        box.release()                       # its file is free for the next one
    return end(True, (privacy.clean(got) if hide else got) if work.reads else got.split("\n")[0][:300])


# ------------------------------------------------------------------------------------------------ what you allowed

@dataclass(eq=False)
class Grant:
    """What you said yes to. Made only from a question you answered or from the window where you chose it."""
    capabilities: frozenset[str]
    apps: tuple[str, ...]
    until: float                        # time.monotonic()
    wall: float                         # the same by the clock on the wall: the other one stands still while the computer sleeps
    epoch: int                          # Stop ends it
    task_id: str = ""                   # "" for a session
    goal: str = ""
    steps: int | None = None            # how many are left
    owner: Any = None                   # the one connection it holds for; None: whoever uses it first
    used: int = 0
    last: list[str] = field(default_factory=list)       # what it was used for, for you to see

    @classmethod
    def make(cls, capabilities: Any, names: Any, seconds: float, epoch: int, **more: Any) -> Grant:
        caps = frozenset(c for c in capabilities if c in CAPABILITIES)
        return cls(caps, tuple(_name(a) for a in names)[:MAX_APPS], time.monotonic() + seconds, time.time() + seconds, epoch, **more)

    def over(self, epoch: int) -> bool:
        left = self.wall - time.time()
        return epoch != self.epoch or time.monotonic() >= self.until or left <= 0 or left > 3700 or self.steps is not None and self.steps <= 0

    @property
    def left_s(self) -> int:
        return max(0, int(min(self.until - time.monotonic(), self.wall - time.time())))

    def covers(self, work: Work) -> bool:
        if work.what is None or work.always or work.capability not in self.capabilities:
            return False
        if not work.app or work.capability == "calculate":
            return True
        want = apps.bare(work.app)
        return any(want == apps.bare(a) for a in self.apps)

    def take(self, work: Work) -> None:
        self.used += 1
        if self.steps is not None:
            self.steps -= 1
        self.last = [*self.last, work.said.split("\n")[0][:80]][-5:]

    def line(self) -> str:
        there = [CAPABILITIES[c].lower() for c in NEEDS_APPS if c in self.capabilities]
        rest = [text.lower() for c, text in CAPABILITIES.items() if c in self.capabilities and c not in NEEDS_APPS]
        what = "; ".join(filter(None, (", ".join(there) + f" in {', '.join(self.apps)}" if there else "", ", ".join(rest))))
        return f"{self.goal}: {what}" if self.goal else what
