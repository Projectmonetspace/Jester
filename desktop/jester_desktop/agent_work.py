"""What a program you connected may ask for in single steps, and when you are asked about it.

Every tool here names exactly one thing. Jester does it by itself: no model is asked, and the same safety rules, cards, Stop and blocked
apps hold as for your own tasks. You choose one of three ways, and it holds for everything a program sends, in words or as a single step:

- ask, "Ask for approval": one question for a task. Its yes covers the simple steps that belong to it, and handing back the answer.
- auto, "Approve for me": low-risk work begins by itself. You are asked about what is risky, sensitive or leads out of the program.
- full, "Full access": you allow it once, for the kinds of work you leave ticked, for 15, 30 or 60 minutes.

What no mode skips: passwords and keys, deleting, replacing, closing, sending, paying, commands in a terminal, private addresses, password
managers, and handing over what may be private. Each of these is asked once, where it happens. A program can only ask: no tool leads to
the mode or to a yes. Words and names decide, never a model.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from jester_core import apps, direct, privacy, spec, tools
from jester_core.direct import Direct
from jester_core.loop import TaskResult
from jester_core.safety.gate import RiskGate, _has_phrase
from jester_core.secrets import hide_secrets
from jester_core.tools.browser import ask_open
from jester_core.usage import UsageTracker

from .mcp_stdio import hint, tool

log = logging.getLogger(__name__)
CAPABILITIES = {"calculate": "Use the calculator", "apps": "Open programs", "windows": "Minimize, maximize and switch windows",
                "control": "Click, type and press keys", "browser": "Open web pages", "files": "Make and move files in your folders",
                "tasks": "Whole tasks in words, with your models and within your limits", "read": "Get what your files and your phone say without a look by you"}
SINGLE = tuple(c for c in CAPABILITIES if c not in ("tasks", "read"))     # what a program may name in jester_start
NEEDS_APPS = ("apps", "windows", "control")
IN_APP = frozenset(("calculate", *NEEDS_APPS))
MODES = {"ask": "Ask for approval", "auto": "Approve for me", "full": "Full access"}
ABOUT = {"ask": "One question for each task. Its simple steps and its answer are covered.",
         "auto": "Low-risk work starts by itself, also tasks for your models. You are asked when something is risky or private.",
         "full": "You allow it once, for a time you choose. No routine questions."}
KEPT = ("In every mode you are asked about passwords, deleting, replacing, closing, sending, paying and terminal commands. "
        "What may be private is shown to you before it is handed over, unless you tick otherwise.")
MINUTES = (15, 30, 60)
_A = spec.load_json("agents.json")
_GATE = RiskGate()
TASK_S, TASK_STEPS = 600.0, 40
MAX_APPS = 12
WINDOW = ("minimize", "maximize", "restore", "focus", "show_desktop")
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
    hint(_some(("expression",), tool("jester_calculate", "Work out a sum exactly. With show_in (for example \"Calculator\"), one call opens that program, "
                                     "types the sum there and checks its display: no need to open it first." + END,
                                     expression=_text(120, "For example 847 * 36"), show_in=_APP))),
    hint(tool("jester_open_app", "Open a program, or bring it to the front." + END, app=_APP)),
    hint(_some(("action",), tool("jester_window", "Minimize, maximize, restore or focus one window of an open program (app). show_desktop minimizes every window, "
                                 "without app." + END, action={"type": "string", "enum": list(WINDOW)}, app=_APP))),
    hint(tool("jester_close", "Close one window of an open program. The user is asked each time." + END, app=_APP), destroys=True),
    hint(tool("jester_click", "Click the one control with exactly this name, in this program. It must be in front." + END,
              app=_APP, control=_text(120)), destroys=True, world=True),
    hint(_some(("app", "text"), tool("jester_type", "Type text in this program, into the named field or where the keyboard is. submit presses Enter." + END,
                                     app=_APP, text=_text(900), control=_text(120), submit={"type": "boolean"})), destroys=True, world=True),
    hint(tool("jester_hotkey", "Press one key combination in this program, for example [\"ctrl\", \"s\"]." + END,
              app=_APP, keys={"type": "array", "minItems": 1, "maxItems": 4, "items": _text(12)}), destroys=True, world=True),
    hint(_some(("action",), tool("jester_browser", "Open a web address in the user's browser, or go back, forward, reload, new_tab there." + END,
                                 action={"type": "string", "enum": ["go_to", *PAGES]}, url=_text(1900))), world=True),
    hint(_some(("action",), tool("jester_files", "One file operation inside the folders the user allowed. from/to are for move and copy, query for find. "
                                 "The user may look at what list, read and find say before you get it." + END,
                                 action={"type": "string", "enum": list(FILE_ACTIONS)}, path=_text(400), text={"type": "string", "maxLength": 9000},
                                 to=_text(400), query=_text(200))), destroys=True),
)}
START = hint(tool("jester_start", "Optional: one question for a job in several programs: its goal, what it needs (capabilities) and in which programs (apps, may be "
                  "empty). After the user's yes its simple steps need no more, for ten minutes or 40 steps. For one program just begin.",
                  goal=_text(300), capabilities={"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string", "enum": list(SINGLE)}},
                  apps={"type": "array", "maxItems": MAX_APPS, "items": _text(80)}))
FINISH = hint(tool("jester_finish", "Give back what jester_start was allowed.", task_id={"type": "string", "maxLength": 32}))


@dataclass
class Work:
    """One request, as it will be done and as you are asked about it."""
    said: str                           # for the question: everything that matters stands in it
    capability: str = ""
    app: str = ""                       # must be among the programs you chose; "" when none matters
    what: Direct | None = None          # None: a model works it out
    always: str = ""                    # why it is asked each time, whatever was allowed
    out: str = ""                       # why it leads out of the program: part of full access only when that holds for every program
    card: str = ""                      # what it does when its name says so ("send"): then the card at the act is the question, and the only one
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


def ends(keys: set[str], mac: bool = sys.platform == "darwin") -> bool:
    """Keys that close a window, a tab or the program."""
    return bool("cmd" in keys and keys & {"q", "w"}) if mac else {"alt", "f4"} <= keys or bool("ctrl" in keys and keys & {"w", "q", "f4"}) \
        or bool(keys & {"power", "sleep"})


_KEYS = {"control": "ctrl", "command": "cmd", "option": "alt", "return": "enter", "esc": "escape", "windows": "win"}


CLOSES = "It closes a window. Work that isn't saved may be lost."


def own(app: str) -> bool:
    return "jester" in apps.words(app)


def _terminal(app: str) -> bool:
    return _is(app, spec.risk_rules()["terminal_apps"])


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
        if op == "show_desktop":
            return Work("Minimize every window, to show the desktop", "windows", "", Direct("window", args={"op": op}))
        if not app:
            raise ValueError("Say which program with app, as jester_windows names it.")
        return Work(f"{op.capitalize()} {app}", "windows", app, Direct("window", app=app, args={"op": op}))
    if name == "jester_close":
        return Work(f"Close {app}", "windows", app, Direct("window", app=app, args={"op": "close"}), CLOSES)
    if name == "jester_click":
        control = _name(args["control"], 120)
        return Work(f"Click “{control}” in {app}", "control", app, Direct("control", app=app, steps=({"action": "click", "control": control},)),
                    card=_GATE.risk_of(control))
    if name == "jester_type":
        text, control, submit = args["text"], args.get("control"), args.get("submit", False)
        if not isinstance(text, str) or not 0 < len(text) <= 900 or not text.replace("\n", " ").replace("\t", " ").isprintable() \
                or not isinstance(submit, bool):
            raise ValueError
        where = {"control": _name(control, 120)} if control is not None else {}
        return Work(f"Type “{text}” in {app}" + (f", field “{where['control']}”" if where else "") + (", then press Enter" if submit else ""), "control", app,
                    Direct("control", app=app, steps=({"action": "type", "text": text, **where, **({"submit": True} if submit else {})},)),
                    card="other" if _terminal(app) and (submit or "\n" in text) else "")
    if name == "jester_hotkey":
        keys = args["keys"]
        if not isinstance(keys, list) or not 1 <= len(keys) <= 4 or not all(isinstance(k, str) and 0 < len(k) <= 12 and k.isprintable() for k in keys):
            raise ValueError
        keys = [_KEYS.get(k.strip().lower(), k.strip().lower()) for k in keys]
        runs = _terminal(app) and ("enter" in keys or len(keys) > 1)
        return Work(f"Press {'+'.join(keys)} in {app}", "control", app, Direct("control", app=app, steps=({"action": "hotkey", "keys": keys},)),
                    "These keys close something. Work that isn't saved may be lost." if ends(set(keys)) else "",
                    out="These keys lead out of the program." if leaves(set(keys)) else "", card="other" if runs else _GATE.risk_of(keys=keys))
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


def _is(app: str, names: list[str]) -> bool:
    a = " ".join(apps.words(app))
    return bool(a) and any(a == n or f" {n} " in f" {a} " for n in (" ".join(apps.words(x)) for x in names) if n)


def vault(app: str) -> bool:
    """A program for passwords or money: every step in it is asked, in every mode."""
    return _is(app, _A["vaults"])


def sensitive(work: Work) -> str:
    """Why "Approve for me" doesn't approve this. "" when it is low-risk as far as words and names say."""
    if work.out:
        return work.out
    rules = spec.risk_rules()
    if work.app and (_is(work.app, rules["terminal_apps"]) or _is(work.app, rules["settings_apps"])):
        return f"{work.app} can change how this computer works."
    if work.what is None and (word := _has_phrase(work.said, _A["sensitive"])):
        return f"It is about “{word}”, so you decide."
    return ""


def private(asked: str, answer: str, places: Any = ()) -> str:
    """Why you look at this answer before a program gets it. "" when nothing says it may be private: not what was asked, not where Jester
    looked for it, and nothing in it looks like a key, a card number or an address."""
    if hide_secrets(answer) != answer or privacy.clean(answer) != answer:
        return "It has something in it that looks private."
    if word := _has_phrase(asked, _A["private"]):
        return f"The request is about “{word}”."
    for place in places:
        if place.startswith("tool:"):
            if place in _A["reading_tools"] or not place.startswith(("tool:files.", "tool:docs.", "tool:browser.", "tool:places.")):
                return "Jester read your files, your tabs or one of your connections for it."
        elif word := _has_phrase(place, _A["private"]):
            return f"Jester looked at something with “{word}” in its title for it."
    return ""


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
        return Work(text, "windows", got[0][1], Direct("window", app=got[0][1], args={"op": got[0][0]}), CLOSES if got[0][0] == "close" else "")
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
    anywhere: bool = False              # in every program but the ones that are always asked about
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
        if work.always or vault(work.app):
            return False
        if work.what is None:                   # where a model works can't be told beforehand
            return "tasks" in self.capabilities and (self.anywhere or not self.apps)
        if work.capability and work.capability not in self.capabilities or work.out and not self.anywhere:
            return False
        if not work.app and work.capability == "windows":       # every window: not what a yes for some programs meant
            return self.anywhere
        if not work.app or work.capability == "calculate" or self.anywhere:
            return True
        want = apps.bare(work.app)
        return any(want == apps.bare(a) for a in self.apps)

    def widen(self, work: Work, seconds: float, steps: int) -> None:
        """You said yes to one step: the simple steps after it in the same program belong to it."""
        self.capabilities |= IN_APP if work.app else {work.capability}
        if work.app and not any(apps.bare(a) == apps.bare(work.app) for a in self.apps):
            self.apps = (*self.apps, work.app)[-MAX_APPS:]
        self.until, self.wall, self.steps = time.monotonic() + seconds, time.time() + seconds, steps

    def take(self, work: Work) -> None:
        self.used += 1
        if self.steps is not None:
            self.steps -= 1
        self.last = [*self.last, work.said.split("\n")[0][:80]][-5:]

    def line(self) -> str:
        there = [CAPABILITIES[c].lower() for c in NEEDS_APPS if c in self.capabilities]
        rest = [text[:1].lower() + text[1:] for c, text in CAPABILITIES.items() if c in self.capabilities and c not in NEEDS_APPS]
        where = " in any program" if self.anywhere else f" in {', '.join(self.apps)}"
        what = "; ".join(filter(None, (", ".join(there) + where if there else "", ", ".join(rest))))
        return f"{self.goal}: {what}" if self.goal else what


def follows(work: Work) -> str:
    """What a yes to this step also covers, for the question. "" when it covers only itself."""
    if work.what is None or work.always or work.out or work.card or not work.capability or vault(work.app) or sensitive(work):
        return ""
    if work.app:
        return f"more simple steps in {work.app}"
    return {"browser": "opening more web pages", "files": "making and moving more files in your folders"}.get(work.capability, "")
