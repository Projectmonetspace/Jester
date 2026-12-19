"""Local fast path: obvious one-step commands run without calling a model.

"scroll down", "go back", "go home", "open Firefox", "click 12" / "tap 12" (after "show numbers"),
"press ctrl+c". Anything else returns None and goes to the model. Ideas from Opensky's local fast path,
reimplemented here.
"""

from __future__ import annotations

import re
from typing import Any

_SCROLL = re.compile(r"^(?:please\s+)?scroll\s+(up|down|left|right)(?:\s+(\d{1,2}))?(?:\s+times)?\.?$", re.I)
_OPEN = re.compile(r"^(?:please\s+)?(?:open|launch|start)\s+(?:the\s+)?([\w .+-]{1,40}?)(?:\s+app)?\.?$", re.I)
_CLICK_N = re.compile(r"^(?:please\s+)?(click|tap|press|select)\s+(?:on\s+)?(?:number\s+|#)?(\d{1,4})\.?$", re.I)
_KEYS = re.compile(r"^(?:please\s+)?(?:press|hit)\s+((?:[a-z0-9]+\s*\+\s*)+[a-z0-9]+|enter|escape|esc|tab)\.?$", re.I)
_BACK = re.compile(r"^(?:please\s+)?(?:go\s+)?back\.?$", re.I)
_HOME = re.compile(r"^(?:please\s+)?(?:go\s+)?(?:to\s+(?:the\s+)?)?home(?:\s*screen)?\.?$", re.I)
_RECENTS = re.compile(r"^(?:please\s+)?(?:show\s+)?(?:recent\s+apps|recents|app\s+switcher)\.?$", re.I)


def match(command: str, platform: str) -> list[dict[str, Any]] | None:
    """Return the actions for a trivial command (ending with done), or None when the model is needed."""
    actions = _match(command, platform)
    if actions and actions[-1]["action"] != "done":
        first, _, rest = actions[0]["reason"].partition(" ")
        summary = (_PAST.get(first, first) + " " + rest).strip()
        actions.append({"action": "done", "summary": summary, "success": True})
    return actions


_PAST = {"Scrolling": "Scrolled", "Going": "Went", "Pressing": "Pressed", "Click": "Clicked", "Tap": "Tapped",
         "Recent": "Showed recent"}


def _match(command: str, platform: str) -> list[dict[str, Any]] | None:
    c = " ".join(command.strip().split())
    if not c or len(c) > 60:
        return None
    if m := _SCROLL.match(c):
        direction, n = m.group(1).lower(), int(m.group(2) or 3)
        if platform == "android":
            opposite = {"up": "down", "down": "up", "left": "right", "right": "left"}[direction]
            return [{"action": "swipe", "direction": opposite, "reason": f"Scrolling {direction}"}]
        return [{"action": "scroll", "direction": direction, "amount": max(1, min(n, 20)), "reason": f"Scrolling {direction}"}]
    if m := _CLICK_N.match(c):
        verb = "tap" if platform == "android" else "click"
        return [{"action": verb, "target": {"element": int(m.group(2))}, "reason": f"{verb.title()} {m.group(2)}"}]
    if _BACK.match(c):
        if platform == "android":
            return [{"action": "back", "reason": "Going back"}]
        return [{"action": "hotkey", "keys": ["alt", "left"], "reason": "Going back"}]
    if platform == "android" and _HOME.match(c):
        return [{"action": "home", "reason": "Going home"}]
    if platform == "android" and _RECENTS.match(c):
        return [{"action": "recents", "reason": "Recent apps"}]
    if m := _KEYS.match(c):
        if platform != "desktop":
            return None
        keys = [k.strip().lower() for k in m.group(1).split("+")]
        keys = ["escape" if k == "esc" else k for k in keys]
        return [{"action": "hotkey", "keys": keys, "reason": "Pressing " + "+".join(keys)}]
    if m := _OPEN.match(c):
        name = m.group(1).strip()
        if len(name.split()) > 4 or re.search(r"\b(and|then|to|with)\b", name, re.I):
            return None  # "open mail and send..." needs the model
        return [{"action": "open_app", "name": name, "reason": f"Opening {name}"[:60]},
                {"action": "done", "summary": f"Opened {name}", "success": True}]
    return None
