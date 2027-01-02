"""Explicit window commands from the user. No model actions, screenshots or synthetic input."""
from __future__ import annotations

import re
import time
from collections.abc import Callable

from jester_core.datatypes import ActionResult

from . import native

# The only complete voice commands eligible to skip cloud transcription.
SPOKEN = tuple("minimize " + name for name in (
    "chrome", "google chrome", "file explorer", "windows explorer", "explorer", "firefox", "microsoft edge", "notepad", "chat g p t",
))

OPERATIONS = ("minimize", "maximize", "restore", "focus", "close")
CLOSE_S = 2.0


def named(op: str, app: str) -> tuple[str, str]:
    """The same for a program named exactly, not in a sentence (an external agent's request)."""
    name = " ".join(app.casefold().split()).removesuffix(".exe")
    return op, _ALIASES.get(name, name)


DESKTOP = ("desktop", "the desktop", "program manager", "progman")
NO_WINDOW = "The desktop is no window. show_desktop minimizes everything in front of it."


def spoken(platform: str) -> tuple[str, ...]:
    if platform == "win32":
        return SPOKEN
    if platform not in ("darwin", "linux"):
        return ()
    extra = ("finder", "safari") if platform == "darwin" else ("files", "file manager")
    return tuple("minimize " + name for name in ("chrome", "google chrome", "firefox", "microsoft edge", "chat g p t", *extra))


_VERB = r"minimi[sz]e|maximi[sz]e|restore|focus|switch to|मिनिमाइज़|मैक्सिमाइज़"
_EN = re.compile(rf"(?:please )?({_VERB})(?: (?:the )?(.+))?")
_HI = re.compile(rf"(.+?)(?: ko| को)? ({_VERB}) (?:kar do|karo|कर दो|करो)")
_ALIASES = {"file explorer": "explorer", "file manager": "explorer", "file-explorer": "explorer", "windows explorer": "explorer", "google chrome": "chrome",
            "mozilla firefox": "firefox", "microsoft edge": "msedge", "edge": "msedge",
            "chat gpt": "chatgpt", "chat g p t": "chatgpt", "chat-gpt": "chatgpt", "chatgpt app": "chatgpt",
            "chat gpt app": "chatgpt", "chat g p t app": "chatgpt",
            "word": "winword", "powerpoint": "powerpnt", "vs code": "code", "visual studio code": "code",
            "फाइल एक्सप्लोरर": "explorer", "फ़ाइल एक्सप्लोरर": "explorer"}
_CURRENT = {"window", "this", "this window", "current window", "active window", "it", "इस विंडो"}


def parse(text: str) -> tuple[str, str] | None:
    s = " ".join(text.casefold().split()).rstrip(".!?।")
    s = re.sub(r"^(?:(?:hey |ok |okay )?jester[,.:!]? )?(?:(?:can|could|would) you )?", "", s)
    s = re.sub(r",? please$", "", s).replace("please, ", "please ")
    if len(s) > 96:
        return None
    if m := _EN.fullmatch(s):
        op, name = m.groups()
    elif m := _HI.fullmatch(s):
        name, op = m.groups()
    else:
        return None
    op = {"minimise": "minimize", "maximise": "maximize", "switch to": "focus",
          "मिनिमाइज़": "minimize", "मैक्सिमाइज़": "maximize"}.get(op, op)
    if op == "minimize" and name:
        name = name.removesuffix(" for me")
    if name in _CURRENT or (not name and op in ("minimize", "maximize")):
        return op, ""
    if not name:
        return None
    name = name.removesuffix(" window")
    if name in _ALIASES:
        return op, _ALIASES[name]
    # Match executable names only. Leave multi-step commands and "restore files" to the planner.
    if re.fullmatch(r"[a-z0-9_+-]+(?:\.exe)?", name) and name not in ("files", "tabs", "session", "backup", "all"):
        return op, name.removesuffix(".exe")
    return None


# Speech services may return one sentence, a list, or no punctuation at all.
# Never infer a second "minimize" for an arbitrary clause or an unnamed window.
_SEPARATOR = re.compile(r"\s*(?:[,;!।]|\.(?!exe\b))+\s*(?:(?:and then|and|then)\s+)?|\s+(?:and then|and|then)\s+|\s+(?=minimi[sz]e\s)")
_LIST_NAMES = frozenset(_ALIASES.values()) | {"chrome", "firefox", "notepad", "chatgpt"}


_RESTORE_NAMES = _LIST_NAMES | {
    "finder", "safari", "nautilus", "dolphin", "thunar", "nemo", "caja", "pcmanfm",
    "chromium", "brave", "opera", "vivaldi", "mousepad", "gedit", "xterm", "terminal",
}


def commands(text: str, *, unix: bool = False) -> list[tuple[str, str]] | None:
    """Recognize a whole request before acting. A mixed request stays with the normal planner."""
    if unix:
        # Never reinterpret "restore files", "restore Firefox" or "restore previous window".
        if len(text) <= 120 and re.search(r"\brestore\s", text, re.I):
            if not re.search(r"\swindow(?:,?\s+please)?[.!?।]*\s*$", text, re.I):
                return None
            item = parse(text)
            return [item] if item and item[0] == "restore" and item[1] in _RESTORE_NAMES else None
        # "Files" is a desktop file manager. Don't reinterpret "restore files".
        if not re.search(r"minimi[sz]e|मिनिमाइज़", text, re.I):
            return None
        text = re.sub(r"\bfiles\b", "file manager", text, flags=re.I)
    if one := parse(text):
        if unix and one[0] != "minimize":
            return None
        return [one]
    s = " ".join(text.casefold().split()).rstrip(".!?।")
    if len(s) > 512 or not re.search(r"\bminimi[sz]e\b", s):
        return None
    s = re.sub(r"^(?:hey |ok |okay )?jester[,.:!]? ", "", s)
    s = re.sub(r"\bjester[,.:!]? (?=minimi[sz]e )", "", s)
    # A final ", please" belongs to the request, not a fourth app.
    parts = _SEPARATOR.split(s.removesuffix(", please"))
    if len(parts) < 2:
        return None
    out = []
    for part in parts:
        item = parse(part)
        if item is None and out:
            item = parse("minimize " + part)
            if item is None or item[1] not in _LIST_NAMES and not (unix and item[1] in ("finder", "safari", "nautilus", "dolphin", "thunar")):
                return None
        if not item or item[0] != "minimize" or not item[1]:
            return None
        if item not in out:
            out.append(item)
    return out


def run(command: tuple[str, str], blocked: list[str], cancelled: Callable[[], bool], *,
        inventory: dict[int, tuple[str, str, int]] | None = None,
        wait: Callable[[], bool] | None = None, first: bool = False) -> ActionResult:
    """first: of several windows of this program take the front one that isn't so yet, instead of asking which (an external agent can't bring one to the front)."""
    op, name = command
    u, _ = native._win()
    front = u.GetForegroundWindow()
    # Blocked apps need fresh titles for each decision. Otherwise reuse
    # discovery only for this list, and check each window's owner before use.
    if inventory is None or blocked:
        windows = native.windows()
    else:
        if not inventory:
            inventory.update({h: (app, title, native._pid(h)) for h, app, title in native.windows()})
        windows = [(h, app, title) for h, (app, title, _) in inventory.items()]

    def allowed(h: int, app: str, title: str) -> bool:
        return bool(app and (app.lower() != "explorer" or native._class(h) in ("CabinetWClass", "ExploreWClass"))
                    and native._class(h) not in ("Progman", "WorkerW", "Shell_TrayWnd"))

    matches = [(h, app, title) for h, app, title in windows if (app.casefold() == name if name else h == front)
               and allowed(h, app, title)]
    if not matches and name:
        # A Store program (Calculator, Settings, Photos) runs in a frame that isn't called like it, and others say their name only in the title.
        from . import launcher
        matches = [(h, native.called(app, title), title) for h, app, title in windows
                   if app.casefold() not in native.BROWSERS and name in native._friendly(app, title) and allowed(h, app, title) and not launcher._asleep(h)]
    if not matches:
        return ActionResult(False, f"No open {name or 'active'} window found.")
    others = len(matches) - 1
    if first and others and op != "close":
        so = {"minimize": lambda h: u.IsIconic(h), "restore": lambda h: not u.IsIconic(h)}.get(op, lambda h: False)
        matches = ([w for w in matches if not so(w[0])] or matches)[:1]
    if len(matches) > 1:
        matches = [w for w in matches if w[0] == front]
        if not matches:
            return ActionResult(False, "Several windows match. Bring the one you want to the front and try again.")
    hwnd, app, title = matches[0]
    pid = native._pid(hwnd)
    if inventory is not None and not blocked and (inventory[hwnd][2] != pid or not u.IsWindowVisible(hwnd)):
        return ActionResult(False, "Window changed. No action taken.")
    if blocked:
        current = next((w for w in windows if w[0] == front), None)
        # Browser hostnames may only be visible to the extension. Fail closed without a page observation.
        if not current or not current[1] or any(
                a.casefold() in native.BROWSERS or any(b in f"{a} {t}".casefold() for b in blocked)
                for _, a, t in [current, matches[0]]):
            return ActionResult(False, "Can't confirm the windows are allowed by your blocked apps setting.")

    def reached() -> bool:
        if op == "close":
            return not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd)
        if op == "minimize":
            return bool(u.IsIconic(hwnd))
        if op == "focus":
            return not u.IsIconic(hwnd) and u.GetForegroundWindow() == hwnd
        return not u.IsIconic(hwnd) and bool(u.IsZoomed(hwnd)) == (op == "maximize")

    if not pid or not u.IsWindowEnabled(hwnd) or u.GetForegroundWindow() != front or cancelled():
        return ActionResult(False, "Window or task changed. No action taken.")
    if op == "minimize" and reached() and native._pid(hwnd) == pid:
        return ActionResult(True, data={"summary": f"{app} is already minimized.", "already": True})
    # Minimizing a named, non-active window needs neither keys nor focus.
    inactive = op == "minimize" and hwnd != front and bool(name)
    if wait and not inactive:
        if not wait() or cancelled() or u.GetForegroundWindow() != front or not u.IsWindowEnabled(hwnd):
            return ActionResult(False, "Window command interrupted.")
        if blocked:
            fresh = native.windows()
            if current not in fresh or (hwnd, app, title) not in fresh:
                return ActionResult(False, "Window changed. No action taken.")
    if cancelled() or u.GetForegroundWindow() != front or native._pid(hwnd) != pid:
        return ActionResult(False, "Window or task changed. No action taken.")
    if not reached():
        if op == "close":
            u.PostMessageW(hwnd, 0x0010, 0, 0)      # WM_CLOSE, as its own X button: it may still ask you to save
            if native.above(hwnd):
                u.PostMessageW(hwnd, 0x0112, 0xF060, 0)     # SC_CLOSE, the X button itself
        elif op == "focus":
            if u.IsIconic(hwnd):
                native.show(hwnd, 9)  # SW_RESTORE
            u.SetForegroundWindow(hwnd)
        else:
            # SW_SHOWMINNOACTIVE leaves the window you're typing in active.
            native.show(hwnd, 7 if inactive else {"minimize": 6, "maximize": 3, "restore": 9}[op])
    deadline = time.monotonic() + (CLOSE_S if op == "close" else 0.6)
    while not cancelled() and (op == "close" or native._pid(hwnd) == pid):
        if reached():
            more = f" {others} more of its windows {'is' if others == 1 else 'are'} open." if first and others else ""
            return ActionResult(True, data={"summary": f"{op.capitalize()}{'ed' if op == 'focus' else 'd'} {app}.{more}"})
        if time.monotonic() >= deadline:
            break
        time.sleep(0.01)
    return ActionResult(False, f"{app} is still open. It may be asking you something." if op == "close" else f"Windows didn't confirm {op} for {app}.")


def show_desktop(blocked: list[str], cancelled: Callable[[], bool], limit: float = 1.5) -> ActionResult:
    """Minimize what is on the taskbar, Jester's own settings too. Programs you blocked aren't touched, and a question of Jester's stays:
    it has no button to minimize it."""
    import os

    from . import launcher
    u, _ = native._win()
    desktop, todo, kept = 0, [], 0
    for h in native._top_level():
        kind = native._class(h)
        if kind == "Progman":
            desktop = h
        # Without an owner, or marked for the taskbar: one that isn't there could not be brought back.
        style = u.GetWindowLongW(h, -20)
        if kind in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd") or u.IsIconic(h) or style & 0x80 \
                or u.GetWindow(h, 4) and not style & 0x40000 or launcher._asleep(h):
            continue
        app, title = native.named(h)
        if not title or native._pid(h) == os.getpid() and not u.GetWindowLongW(h, -16) & 0x20000:
            continue
        if blocked and (app.casefold() in native.BROWSERS or any(b.casefold() in f"{app} {title}".casefold() for b in blocked)):
            kept += 1
            continue
        todo.append((h, native._pid(h)))
    if cancelled():
        return ActionResult(False, "Window command interrupted.")
    for h, _ in todo:
        native.show(h, 7)
    end = time.monotonic() + limit
    while (left := [h for h, pid in todo if u.IsWindow(h) and native._pid(h) == pid and not u.IsIconic(h)]) and time.monotonic() < end and not cancelled():
        time.sleep(0.02)
    if desktop and not left and not kept:
        launcher._front_windows(desktop)
    got = shown(len(todo), len(left), kept)
    front = u.GetForegroundWindow()
    if got.ok and front and front != desktop and native._class(front) not in ("WorkerW", "Shell_TrayWnd"):        # a dialog of Windows, for example
        got.data["summary"] = got.data["summary"].replace("The desktop is in front.", "One window can't be minimized and is still in front of the desktop.")
    return got


def shown(all_: int, left: int, kept: int, done: str = "minimized", what: str = "window") -> ActionResult:
    open_ = ([f"{left} {what}{'s are' if left > 1 else ' is'} still open"] if left else []) + (
        [f"{kept} stay{'s' if kept == 1 else ''} open because of your blocked apps setting"] if kept else [])
    said = f"{all_ - left} {what}{'' if all_ - left == 1 else 's'} {done}" if all_ else "No window was open" if not kept else "Nothing was minimized"
    if open_:
        return ActionResult(False, f"{said}, but {' and '.join(open_)}.")
    return ActionResult(True, data={"summary": f"{said}. The desktop is in front.", "already": not all_})
