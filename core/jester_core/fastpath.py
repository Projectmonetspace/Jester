"""Local fast path: obvious one-step commands run without calling a model.

"scroll down", "go back", "go home", "open Firefox", "click 12" / "tap 12" (after "show numbers"),
"press ctrl+c", "volume up", "next song", "new tab" (spec/shortcuts.json), and the same in Hindi or Hinglish ("YouTube kholo", "यूट्यूब खोलो", "peeche jao", "होम पर
जाओ", "neeche scroll karo"). Anything else returns None and goes to the model. Ideas from Opensky's local fast
path and Jiwa's Hindi commands, reimplemented here.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from typing import Any

from . import spec

_SCROLL = re.compile(r"^(?:please\s+)?scroll\s+(up|down|left|right)(?:\s+(\d{1,2}))?(?:\s+times)?\.?$", re.I)
_OPEN = re.compile(r"^(?:please\s+)?(?:open|launch|start)\s+(?:the\s+)?([\w .+-]{1,40}?)(?:\s+app)?\.?$", re.I)
_CLICK_N = re.compile(r"^(?:please\s+)?(click|tap|press|select)\s+(?:on\s+)?(?:number\s+|#)?(\d{1,4})\.?$", re.I)
_KEYS = re.compile(r"^(?:please\s+)?(?:press|hit)\s+((?:[a-z0-9]+\s*\+\s*)+[a-z0-9]+|enter|escape|esc|tab)\.?$", re.I)
_BACK = re.compile(r"^(?:please\s+)?(?:go\s+)?back\.?$", re.I)
_HOME = re.compile(r"^(?:please\s+)?(?:go\s+)?(?:to\s+(?:the\s+)?)?home(?:\s*screen)?\.?$", re.I)
_RECENTS = re.compile(r"^(?:please\s+)?(?:show\s+)?(?:recent\s+apps|recents|app\s+switcher)\.?$", re.I)
# Words that mean the command is more than "open X": "start the game by clicking Play" is not an app name.
_JOINER = re.compile(r"\b(and|then|to|with|by|for|in|on|at|from|into|using|via|until|after|before|while)\b", re.I)

# Hindi and Hinglish (Latin or Devanagari). Explicit character classes, not \w, so the Kotlin port matches
# exactly. Text is NFC-normalised first, so either spelling of a nukta letter (फ़) matches.
_PRE = r"(?:(?:please|plz|zara|kripya|ज़रा|जरा|कृपया)\s+)?"
_POST = r"(?:\s+(?:na|please|plz|ji|ना|जी))?[.!।]?"
_HI_OPEN = re.compile(
    r"^" + _PRE + r"([A-Za-z0-9\u0900-\u097F .+'-]{1,30}?)(?:\s+(?:app|ऐप|एप))?\s+(?:ko\s+|को\s+)?"
    r"(?:kholo|khol\s+do|kholiye|chalao|chala\s+do|chalu\s+karo|open\s+karo|open\s+kar\s+do|start\s+karo|"
    r"खोलो|खोल\s+दो|खोलिए|खोलें|चलाओ|चला\s+दो|चालू\s+करो|ओपन\s+करो|ओपन\s+कर\s+दो|स्टार्ट\s+करो)" + _POST + "$", re.I)
_HI_BACK = re.compile(r"^" + _PRE + r"(?:peeche|piche|wapas|vapas|back|पीछे|वापस)"
                      r"(?:\s+(?:jao|jaao|chalo|जाओ|चलो))?" + _POST + "$", re.I)
_HI_HOME = re.compile(r"^" + _PRE + r"(?:home|होम)(?:\s+(?:screen|स्क्रीन))?(?:\s+(?:pe|par|per|पे|पर))?"
                      r"\s+(?:jao|jaao|chalo|जाओ|चलो)" + _POST + "$", re.I)
_HI_SCROLL = re.compile(r"^" + _PRE + r"(neeche|niche|upar|oopar|नीचे|ऊपर)\s+(?:scroll|स्क्रॉल)"
                        r"(?:\s+(?:karo|kar\s+do|करो|कर\s+दो))?" + _POST + "$", re.I)
_HI_JOINER = re.compile(r"(?:^|\s)(?:aur|phir|fir|ko|ka|ki|ke|mein|se|par|और|फिर|को|का|की|के|में|से|पर)(?:\s|$)", re.I)
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# Everyday app names written in Devanagari (or Hinglish) -> the name the launcher knows.
HI_APPS = {unicodedata.normalize("NFC", k): v for k, v in {
    "यूट्यूब": "YouTube", "व्हाट्सएप": "WhatsApp", "व्हाट्सऐप": "WhatsApp", "कैमरा": "Camera",
    "सेटिंग्स": "Settings", "सेटिंग": "Settings", "घड़ी": "Clock", "ghadi": "Clock", "कैलकुलेटर": "Calculator",
    "क्रोम": "Chrome", "जीमेल": "Gmail", "मैप्स": "Maps", "नक्शा": "Maps", "फ़ोन": "Phone", "फोन": "Phone",
    "मैसेज": "Messages", "संदेश": "Messages", "गैलरी": "Gallery", "संपर्क": "Contacts", "कॉन्टैक्ट्स": "Contacts",
    "इंस्टाग्राम": "Instagram", "स्पॉटिफाई": "Spotify", "प्ले स्टोर": "Play Store", "फ़ोटो": "Photos",
    "फोटो": "Photos", "कैलेंडर": "Calendar"}.items()}
_HI_DIR = {"neeche": "down", "niche": "down", "नीचे": "down", "upar": "up", "oopar": "up", "ऊपर": "up"}


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


_S = spec.load_json("shortcuts.json")
_NO_APP = re.compile(_S["never_an_app"], re.I)
_SHORTCUTS = [(re.compile(_nfc(f"{_S['before']}(?:{'|'.join(row['say'])}){_S['after']}"), re.I), row) for row in _S["keys"]]


MAC = sys.platform == "darwin"      # "desktop" is the computer this runs on


def _shortcut(c: str) -> dict[str, Any] | None:
    return next((row for said, row in _SHORTCUTS if said.fullmatch(c)), None)


def _mac_back(c: str, platform: str) -> bool:
    """"Go back" where no key means that in every program."""
    return MAC and platform == "desktop" and bool(_BACK.match(c) or _HI_BACK.match(c))


def _press(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"action": "hotkey", "keys": list(row["keys"]), "reason": row["reason"]},
            {"action": "done", "summary": row["summary"], "success": True}]


def page_keys(command: str, platform: str) -> list[dict[str, Any]] | None:
    """The actions for an order to the browser in front ("new tab", "reload the page"), else None. Only for when one is in front."""
    c = _line(command)
    row = (_S["back_on_a_mac"] if _mac_back(c, platform) else _shortcut(c)) if platform == "desktop" and len(c) <= 60 else None
    return _press(row) if row and row.get("browser") else None


def match(command: str, platform: str) -> list[dict[str, Any]] | None:
    """Return the actions for a trivial command (ending with done), or None when the model is needed."""
    if platform in ("browser", "window", "files"):
        return None  # a background task has one tab or window: no apps to open, no keys to press
    actions = _match(command, platform)
    if actions and actions[-1]["action"] != "done":
        first, _, rest = actions[0]["reason"].partition(" ")
        summary = (_PAST.get(first, first) + " " + rest).strip()
        actions.append({"action": "done", "summary": summary, "success": True})
    return actions


_PAST = {"Scrolling": "Scrolled", "Going": "Went", "Pressing": "Pressed", "Click": "Clicked", "Tap": "Tapped",
         "Recent": "Showed recent"}


_NOW, _INSTEAD = {"back", "swipe", "scroll", "hotkey"}, {"home", "recents"}


def while_busy(command: str, platform: str) -> str | None:
    """What a plain order means while a task runs: "now" (go back, scroll down: do it at once, then go on with the task), "replace"
    (go to the home screen: that is the end of the task) or None (it needs thinking about)."""
    if _mac_back(_line(command), platform):
        return "now"            # the task gets it, as words: see Agent._run
    first = (_match(command, platform) or [{}])[0].get("action")
    return "now" if first in _NOW else "replace" if first in _INSTEAD else None


def _line(command: str) -> str:
    return " ".join(_nfc(command).split())


def _match(command: str, platform: str) -> list[dict[str, Any]] | None:
    c = _line(command)
    if not c or len(c) > 60:
        return None
    if row := _shortcut(c):         # before "... kholo" and "open ...": a new tab is not an app
        return _press(row) if platform == "desktop" and not row.get("browser") else None
    if _mac_back(c, platform):
        return None
    hindi = _match_hindi(c, platform)
    if hindi is not None:
        return hindi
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
        if len(name.split()) > 4 or _JOINER.search(name) or _NO_APP.fullmatch(name):
            return None  # "open mail and send...", "start the game by clicking Play" need the model
        return _open(name)
    return None


def _open(name: str) -> list[dict[str, Any]]:
    return [{"action": "open_app", "name": name, "reason": f"Opening {name}"[:60]},
            {"action": "done", "summary": f"Opened {name}", "success": True}]


def _scroll(direction: str, platform: str) -> list[dict[str, Any]]:
    if platform == "android":
        opposite = {"up": "down", "down": "up", "left": "right", "right": "left"}[direction]
        return [{"action": "swipe", "direction": opposite, "reason": f"Scrolling {direction}"}]
    return [{"action": "scroll", "direction": direction, "amount": 3, "reason": f"Scrolling {direction}"}]


def _match_hindi(c: str, platform: str) -> list[dict[str, Any]] | None:
    if m := _HI_SCROLL.match(c):
        return _scroll(_HI_DIR[m.group(1).lower()], platform)
    if _HI_BACK.match(c):
        if platform == "android":
            return [{"action": "back", "reason": "Going back"}]
        return [{"action": "hotkey", "keys": ["alt", "left"], "reason": "Going back"}]
    if _HI_HOME.match(c):
        return [{"action": "home", "reason": "Going home"}] if platform == "android" else None
    if m := _HI_OPEN.match(c):
        name = m.group(1).strip()
        if len(name.split()) > 3 or _HI_JOINER.search(name):
            return None  # "Mom ka message kholo" is not an app
        known = HI_APPS.get(name) or HI_APPS.get(name.lower())
        if known:
            return _open(known)
        if _DEVANAGARI.search(name):
            return None  # an app name we can't spell in Latin letters: let the model work it out
        return _open(name)
    return None


_TAB = re.compile(r"(?:please )?(?:click(?: on)?|select|switch to) (?:the )?([\w][\w +'-]{0,39}) tab[.!]?", re.I)


def tab_name(command: str) -> str:
    """Explicit tab selection only. No partial title matches or numbered guesses."""
    m = _TAB.fullmatch(" ".join(command.split()))
    if not m or _JOINER.search(m[1]) or m[1].isdecimal():
        return ""
    label = m[1].casefold()
    if label in {"next", "previous", "other", "that", "this", "current", "active", "first", "last", "new"}:
        return ""
    return label
