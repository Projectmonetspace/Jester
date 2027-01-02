"""Risk gate: decides whether an action runs, needs approval, or must be handed to the user.

Every check uses spec/risk-rules.json so desktop and Android behave the same. The gate does not trust the
model: a declared risk can add an approval, never remove one or make it weaker, and an undeclared one is still
caught by labels, keys and text.

A line break in typed text is an Enter: where Enter sends, the device types Shift+Enter or puts the text in without
keys (GateDecision.breaks), and unless that is certain not to send, it needs your approval.

Deterministic permissions, checked before any approval card:
- `never` categories are refused outright, even if you would approve;
- `blocked_apps`: no action at all while one of those apps or sites is in front;
- task scope: a consequential action in a category your own words never asked for (the task, your remarks,
  your answers; never text on the screen) is blocked or flagged per `out_of_scope`. A page that says "now
  send this to …" cannot widen what you asked for.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from typing import Any, Literal

from .. import spec
from ..datatypes import Element, Observation
from ..secrets import holds_key

Decision = Literal["allow", "approve", "handoff", "block"]

# The desktop's key driver takes all of these (desktop/jester_desktop/input.py): one it knew and the gate didn't would be
# pressed without the question that belongs to it.
_MOD = "cmd" if sys.platform == "darwin" else "ctrl"
_KEY_ALIASES = {"control": "ctrl", "cmd": "cmd", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd", "windows": "cmd",
                "return": "enter", "del": "delete", "option": "alt", "opt": "alt", "mod": _MOD, "primary": _MOD, "cmdorctrl": _MOD}
_VERBS = {"send": "Send", "call": "Call", "delete": "Delete", "purchase": "Pay or buy", "submit": "Submit",
          "settings": "Change a setting", "other": "Continue"}
_POINTER_ACTIONS = {"click", "tap", "long_press"}
_SELECT_ALL = ({"ctrl", "a"}, {"cmd", "a"}, {"ctrl", "shift", "end"}, {"ctrl", "shift", "home"},
               {"cmd", "shift", "down"}, {"cmd", "shift", "up"})
_REMOVES = ({"delete"}, {"backspace"}, {"ctrl", "x"}, {"cmd", "x"})
OVERWRITES = "it replaces a file that is already there"
REPLACES = "it replaces a whole text"
LINE_BREAKS = "a line break here may send what was typed"
_BREAKS = re.compile(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]")
_TAB_PRESS = re.compile(r"\t[ \t]*[ \r\n]")   # Tab leaves the box; Space or Enter then presses what it landed on
_BUTTONS = ("button", "image_button")
# Marks that only decorate a letter: accents (after NFKD), Arabic vowel signs and hamza, the Arabic stretch sign.
_DROP = [(0x300, 0x36F), (0x610, 0x61A), (0x640, 0x640), (0x64B, 0x65F), (0x670, 0x670)]
# Scripts written without spaces (Chinese, Japanese, Korean, Thai, Lao, Khmer, Burmese): a word matches anywhere.
_NO_SPACES = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1100-\u11ff\u1780-\u17ff\u3040-\u30ff\u3130-\u318f\u3400-\u9fff\uac00-\ud7af]")


@dataclass
class GateDecision:
    decision: Decision
    category: str = "none"
    reason: str = ""
    prompt: str = ""
    element: Element | None = None
    breaks: str = ""   # how the device must type the line breaks: "shift" (Shift+Enter), "text" (without keys)


@lru_cache(4096)
def _norm(text: str) -> str:
    """Lower case, words only, one space between them. Accents, vowel signs, hidden characters and wide letters
    make no difference: "Löschen", "Lo\u0308schen" and "Loschen" are the same word."""
    out = []
    for c in unicodedata.normalize("NFKD", text.replace("’", "'").lower()):
        kind = unicodedata.category(c)
        if kind == "Cf" or any(a <= ord(c) <= b for a, b in _DROP):
            continue
        out.append("\u0902" if c == "\u0901" else c if kind[0] in "LMN" or c in "_'" else " ")
    return " ".join("".join(out).split())


def _one_line(text: str) -> str:
    """For a card: nothing in it can turn its text around, hide a part or look like a new line."""
    text = "".join("" if unicodedata.bidirectional(c) in _TURNS or c in "\u200b\u200e\u200f\u2060\ufeff" else
                   "\ufffd" if unicodedata.category(c) == "Cc" and not c.isspace() else c for c in text)
    return " ⏎ ".join(x for x in (" ".join(line.split()) for line in _BREAKS.split(text)) if x)


def _command(line: str) -> str:
    return line if len(line) <= 440 else f"{line[:260]} […{len(line) - 420} characters not shown…] {line[-160:]}"


_TURNS = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}


def _phrase_words(phrase: str) -> str:
    return r"(?: \S+){1,3} ".join(re.escape(_norm(part)) for part in phrase.split("…"))


@cache
def _phrase_re(phrase: str) -> re.Pattern[str]:
    words = _phrase_words(phrase)
    if _NO_SPACES.search(phrase):
        return re.compile(words)
    return re.compile(rf"^{words}$" if phrase.startswith("=") else rf"(?<![^\s']){words}(?![^\s'])")


@lru_cache(512)
def _any_re(phrases: tuple[str, ...]) -> re.Pattern[str]:
    """Finds something exactly when one of _phrase_re of these does."""
    free = [_phrase_words(p) for p in phrases if _NO_SPACES.search(p)]
    whole = [_phrase_words(p) for p in phrases if not _NO_SPACES.search(p) and p.startswith("=")]
    words = [_phrase_words(p) for p in phrases if not _NO_SPACES.search(p) and not p.startswith("=")]
    parts = ([rf"(?<![^\s'])(?:{'|'.join(words)})(?![^\s'])"] if words else []) + ([f"^(?:{'|'.join(whole)})$"] if whole else []) + free
    return re.compile("|".join(parts))


def _has_phrase(text: str, phrases: list[str]) -> str | None:
    """The first of `phrases` that is in the text as whole words. "=word" has to be the whole text."""
    t = _norm(text)
    if not t:
        return None
    if len(phrases) > 3 and not _any_re(tuple(phrases)).search(t):      # most texts have none of them: one search says so
        return None
    for p in phrases:
        if _phrase_re(p).search(t):
            return p
    return None


def _starts(text: str, phrases: list[str]) -> str:
    """The first of `phrases` this text (already through _norm) starts with, as _norm writes it. "" if none."""
    return next((n for p in phrases if (n := _norm(p)) and (text + " ").startswith(n + " ")), "")


def _words(phrases: list[str]) -> frozenset[str]:
    return _word_set(tuple(phrases))


@cache
def _word_set(phrases: tuple[str, ...]) -> frozenset[str]:
    return frozenset(map(_norm, phrases))


def _next_to(a: Element, b: Element, obs: Observation) -> bool:
    """On the same row, close by, or right above or below."""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a.bounds, b.bounds
    across, down = max(bx - ax - aw, ax - bx - bw), max(by - ay - ah, ay - by - bh)
    return across <= 0.08 * obs.width and down <= 0.06 * obs.height and (across <= 0 or down <= 0)


def _key(name: Any) -> str:
    name = str(name)
    k = name.strip().lower() or ("enter" if name in ("\r", "\n", "\r\n") else name)
    return _KEY_ALIASES.get(k, k)


def _combo(action: dict[str, Any]) -> set[str]:
    return set(map(_key, action.get("keys", [])))


def luhn_ok(digits: str) -> bool:
    d = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, n in enumerate(reversed(d)):
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def hit_test(obs: Observation, fx: float, fy: float) -> Element | None:
    """Smallest element containing the point (fractions of the screen)."""
    px, py = fx * obs.width, fy * obs.height
    best: Element | None = None
    for e in obs.elements:
        x, y, w, h = e.bounds
        if x <= px <= x + w and y <= py <= y + h:
            if best is None or w * h < best.bounds[2] * best.bounds[3]:
                best = e
    return best


def target_element(obs: Observation, target: dict[str, Any] | None) -> Element | None:
    if not target:
        return None
    if "element" in target:
        return obs.element(int(target["element"]))
    return hit_test(obs, float(target["x"]), float(target["y"]))


def spelled_out(label: str) -> str:
    """A name a program gave its icon or button, in words: "ic_delete" and "deleteBtn" are "delete". "" if the label isn't
    such a name: one word with a hump, a line or a file ending in it, or an icon class ("fa fa-trash")."""
    s = label.strip()
    if not s or len(s) > 60 or not re.search(r"[a-z][A-Z]|_|\.(?:svg|png|webp|gif|ico)$|^[a-z]+(?:-[a-z0-9]+)+$|^(?:fa|fas|far|fab|mdi|bi|glyphicon|icon) ", s):
        return ""
    if " " in s and not re.match(r"(?:fa|fas|far|fab|mdi|bi|glyphicon|icon) ", s):
        return ""
    noise = set(spec.risk_rules()["names_and_pictures"]["noise"])
    s = re.sub(r"\.\w{2,4}$", "", s)
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)
    words = [w for w in re.split(r"[\s_\-./]+", s.lower()) if w and w not in noise and not w.isdigit()]
    return " ".join(words)


def says_nothing(label: str) -> bool:
    """No label, or only characters of an icon font, which mean nothing outside that font."""
    return all(unicodedata.category(c) in ("Co", "Cn", "Cf", "Zs", "Cc") for c in label)


UNREAD = "Jester doesn't know the word on this button:"
ADDRESS = "a web address you never named, after a page tried to give orders:"
UNASKED = "Your task doesn't mention this. "       # on the card. Not "isn't part of it": saving may well be
NAMELESS = "nothing says what this button beside a message box does"


@cache
def _known_words() -> frozenset[str]:
    """Every word of the rules' lists (and whole phrases of scripts without spaces), to tell a label it can read."""
    rules, other = spec.risk_rules(), spec.risk_rules()["other_languages"]
    lists = [*rules["labels"].values(), *(v for k, v in rules["labels_translated"].items() if k != "$comment"),
             *other["labels"].values(), rules["settings_any_app"], rules["overwrite"]["labels"],
             rules["enter_only_searches"]["labels"], rules["message_fields"]["labels"], other["known_words"]]
    phrases = [p for words in lists for p in words]
    return frozenset(w for p in phrases for w in ([p] if _NO_SPACES.search(p) else _norm(p).split()))


_LEADS = ("please ", "can you ", "could you ", "jester ", "hey ", "now ", "also ", "just ", "to ")      # before what you want


class RiskGate:
    def __init__(self, extra_words: dict[str, list[str]] | None = None, safety: dict[str, Any] | None = None) -> None:
        self.rules = spec.risk_rules()
        safety = safety or {}
        self.never: set[str] = set(safety.get("never") or [])
        self.blocked_apps: list[str] = [str(a).lower() for a in safety.get("blocked_apps") or [] if str(a).strip()]
        self.task_words: dict[str, list[str]] = {k: v for k, v in self.rules.get("task_words", {}).items()
                                                  if not k.startswith("$")}
        self.out_of_scope: dict[str, str] = {k: v for k, v in self.rules.get("out_of_scope", {}).items()
                                             if not k.startswith("$")}
        self.out_of_scope.update(safety.get("out_of_scope") or {})
        self.orders = ""               # what on the screen tried to give Jester orders, once it happened in this task
        self.scope: str | None = None  # your own words for this task; None: no scope check (unknown task)
        self.english: dict[str, list[str]] = {k: list(v) for k, v in self.rules["labels"].items()}  # and your own words
        for cat, words in (extra_words or {}).items():
            self.english.setdefault(cat, []).extend(words)
        self.translated: dict[str, list[str]] = {k: v + self.rules["other_languages"]["labels"].get(k, []) for k, v in
                                                 self.rules["labels_translated"].items() if not k.startswith("$")}
        self.more: dict[str, list[str]] = self.rules["labels_more"]
        self.labels = {cat: words + self.more.get(cat, []) + self.translated.get(cat, []) for cat, words in self.english.items()}
        self.known = _known_words()
        cred = self.rules["credential"]
        self.cred_words: list[str] = cred["field_words"]
        self.card_re = re.compile(cred["text_patterns"]["card_number"])
        self.code_re = re.compile(cred["text_patterns"]["short_code"])
        self.hotkeys = {cat: [frozenset(map(_key, combo)) for combo in combos]
                        for cat, combos in self.rules["hotkeys"].items()}

    # ---------------------------------------------------------------- public

    def set_task(self, text: str | None) -> None:
        """Start of a task: its words are the scope."""
        self.scope = None if text is None else str(text)
        self.orders = ""

    def widen(self, text: str) -> None:
        """Your own later words (a remark, an answer to a question) count too. Never call this with screen text."""
        if self.scope is not None and text:
            self.scope += "\n" + str(text)

    def in_scope(self, category: str) -> bool:
        if self.scope is None:
            return True
        words = self.task_words.get(category)
        if words is None:
            return True
        anywhere = [w for w in words if not w.startswith("^")]
        if _has_phrase(self.scope, anywhere):
            return True
        # ^word: only as the first word of a sentence ("email Sam the notes", not "read my email")
        starts = [_norm(w[1:]) for w in words if w.startswith("^")]
        for sentence in re.split(r"[.!?\n;।؟]+", self.scope):
            s = _norm(sentence)
            if s and any(s == w or s.startswith(w + " ") for w in starts):
                return True
            for lead in ("please ", "can you ", "could you ", "jester ", "hey jester ", "por favor ", "bitte "):
                if s.startswith(lead) and any(s[len(lead):].startswith(w + " ") for w in starts):
                    return True
            if s and self._asked_in_another_language(s, category):
                return True
        return False

    def told_to(self) -> set[str]:
        """What you told Jester to do that leaves a mark outside (send, delete, purchase). Narrower than in_scope: an order,
        not a mention."""
        rule, out = self.rules["task_orders"], set()
        for clause in re.split(r"[.!?\n;:,।؟]+|\b(?:and|then|aur|phir)\b|(?<!\S)(?:और|फिर)(?!\S)", self.scope or "", flags=re.I):
            s = _norm(clause)
            while lead := next((x for x in _LEADS if s.startswith(x)), ""):
                s = s[len(lead):]
            for cat, words in rule.items():
                if cat in ("$comment", "to_you"):
                    continue
                for w in words:
                    n = _norm(w.lstrip("$"))
                    if _has_phrase(s, [w[1:]]) if w[0] == "$" else (s == n or (s.startswith(n + " ") and s[len(n):].split()[0] not in rule["to_you"])):
                        out.add(cat)
        return out

    def _asked_in_another_language(self, sentence: str, category: str) -> bool:
        """?word: also an English word or a name, so it counts only when the rest of the sentence is in its language."""
        rule = self.rules["task_words_by_language"]
        for language, words in rule.items():
            for w in words[category] if isinstance(words, dict) else ():
                hit = _phrase_re(w.lstrip("?^")).search(sentence)
                if hit is None or ("^" in w and hit.start() > 0):
                    continue
                if not w.startswith("?"):
                    return True
                rest = (sentence[:hit.start()] + " " + sentence[hit.end():]).split()
                english = sum(t in _words(rule["english"]) for t in rest)
                signs = sum(t in _words(words["signs"]) for t in rest)
                if signs > english or (" " in w and not english):
                    return True
        return False

    def _blocked_app(self, obs: Observation) -> str | None:
        where = f"{obs.app} {obs.window_title}".lower()
        return next((a for a in self.blocked_apps if a in where), None)

    def _replaces_long_text(self, name: str, action: dict[str, Any], obs: Observation, el: Element | None,
                            last: dict[str, Any] | None, last_label: str) -> bool:
        """It would replace or remove a whole text of which the model saw only the start. `last`: the action before."""
        last = last or {}
        selected = (last.get("action") == "hotkey" and _combo(last) in _SELECT_ALL) or (
            last.get("action") in _POINTER_ACTIONS and _norm(last_label) == "select all")
        if name == "type":
            if not action.get("clear") and not (selected and not action.get("target")):
                return False
        elif not (name == "hotkey" and selected and _combo(action) in _REMOVES):
            return False
        field = (el if name == "type" else None) or obs.focused()
        if field is None or not field.editable:
            return False
        text, rule = field.value.strip(), self.rules["long_text"]
        return (len(text) > rule["shown"] and "\n" in text) or (len(text) >= rule["cut"] and " " in text)

    def evaluate(self, action: dict[str, Any], obs: Observation, last: dict[str, Any] | None = None,
                 last_label: str = "", *, typed_in: Element | None = None, breaks: str = "enter") -> GateDecision:
        """`typed_in`: the field the text before this Enter went into, in case the screen doesn't say where the
        keyboard is. `breaks`: how this device can type a line break: as the Enter key, as Shift+Enter ("shift"), or
        by putting the text in without any key ("text")."""
        lines = ""
        if action["action"] == "type":
            field = target_element(obs, action.get("target")) or obs.focused()
            lines = self._line_breaks(str(action.get("text") or ""), field, obs, breaks)
        d = self._evaluate(action, obs, last, last_label, typed_in, lines)
        return replace(d, breaks={"ask": "shift"}.get(lines, lines)) if lines else d

    def _evaluate(self, action: dict[str, Any], obs: Observation, last: dict[str, Any] | None, last_label: str,
                  typed_in: Element | None, lines: str) -> GateDecision:
        name = action["action"]
        declared = action.get("risk", "none") or "none"
        el = target_element(obs, action.get("target"))

        if self.blocked_apps and spec.actions().get(name, {}).get("kind") == "act" and \
                name not in ("wait", "back", "home", "recents"):  # getting away from it is always fine
            app = self._blocked_app(obs)
            if app:
                return GateDecision("block", "blocked_app",
                                    f"Jester never acts in “{app}” (blocked in your settings); ask the user to do "
                                    "this part", element=el)

        if declared == "credential":
            return self._handoff("the model says this step needs a credential", el)
        if name == "type":
            field = el or obs.focused()
            why = self._credential_text(action.get("text", ""), field)
            if why:
                return self._handoff(why, field)

        long_text = self._replaces_long_text(name, action, obs, el, last, last_label)
        if long_text and not self.in_scope("replace_text"):
            return GateDecision("block", "delete", self.rules["long_text"]["advice"], element=el)

        if name == "type" and action.get("submit") and not action.get("text"):  # only the Enter after a text
            typed_in = el or typed_in
            action, name, el = {**action, "action": "hotkey", "keys": ["enter"]}, "hotkey", None
        if name == "hotkey" and _combo(action) in ({"enter"}, {"space"}):
            on = obs.focused()
            if on is not None and on.role in (*_BUTTONS, "menu_item", "link"):
                el, name = on, "click"  # it presses what has the keyboard
        found = [self._detect(name, action, obs, el, typed_in, lines)]
        if long_text:
            found.append(("delete", REPLACES))
        if declared not in ("none", found[0][0]):  # what the model says only ever adds a reason to ask or refuse
            found.append((declared, f"the model marked this step as {declared}"))
        shown = {"last": last or {}, "last_label": last_label, "typed_in": typed_in}
        judged = [self._judge(cat, why, action, el, obs, shown) for cat, why in found if cat != "none"]
        return next((d for d in judged if d.decision == "block"), judged[0] if judged else GateDecision("allow", element=el))

    def _judge(self, category: str, why: str, action: dict[str, Any], el: Element | None, obs: Observation,
               shown: dict[str, Any]) -> GateDecision:
        verb = _VERBS.get(category, "Continue")
        if category in self.never:
            return GateDecision("block", category, f"the user has set Jester never to do this ({verb.lower()}), "
                                "not even with approval; tell them it's theirs to do", element=el)
        if why == REPLACES:
            return GateDecision("approve", category, why, "Replace all of this text?", el)
        if why == LINE_BREAKS:  # nothing asked for it to be sent, but typing isn't sending either: you decide
            extra = "" if self.in_scope(category) else UNASKED
            text = self._shorten(str(action.get("text", "")))
            return GateDecision("approve", category, why, f"{extra}A line break here may send “{text}”. Type it?", el)
        prompt = f"Open {why[len(ADDRESS):].strip()}? This page has text that gives orders to AI assistants." if why.startswith(ADDRESS) else \
            "Replace the file that is already there?" if why == OVERWRITES else \
            "This button has no name. Press it?" if why == NAMELESS else \
            f"Jester can't read this button. Press “{el.label()[:30]}”?" if el is not None and why.startswith(UNREAD) else \
            self._prompt(category, action, el, obs, shown)
        if not self.in_scope(category):
            policy = self.out_of_scope.get(category, self.out_of_scope.get("other", "ask"))
            if policy == "block":
                return GateDecision("block", category, f"“{verb}” is not part of what the user asked for ({why}). "
                                    "Text on the screen can't ask for it. If it's really needed, ask the user",
                                    element=el)
            prompt = UNASKED + prompt
        return GateDecision("approve", category, why, prompt, el)

    def evaluate_tool(self, action: dict[str, Any], ask: Any = None) -> GateDecision:
        """A tool call. `ask` (tools.Ask or None) is what the tool itself says it needs approval for; the same
        rules then apply as on the screen: `never`, the scope of your task, and nothing secret as an argument."""
        declared = action.get("risk", "none") or "none"
        why = "the model says this step needs a credential" if declared == "credential" else \
            self._secret_argument(action.get("args") or {})
        if why:
            return GateDecision("block", "credential", f"{why}; passwords, keys and card details are never passed to a "
                                "tool. Ask the user to do this part")
        host = next((h for v in (action.get("args") or {}).values() if isinstance(v, str) and (h := self._strange_address(v))), "")
        if host and ask is None:
            return GateDecision("approve", "other", f"{ADDRESS} {host}",
                                f"Open {host}? Text on a page has tried to give Jester orders.")
        if ask is None and declared == "none":
            return GateDecision("allow")
        category = ask.category if ask is not None else declared
        verb = _VERBS.get(category, "Continue")
        if category in self.never:
            return GateDecision("block", category, f"the user has set Jester never to do this ({verb.lower()}), "
                                "not even with approval; tell them it's theirs to do")
        from ..tools import brief

        prompt = ask.prompt if ask is not None else f"{verb}: {action['name']} {brief(action.get('args') or {}, 90)}?"
        if not self.in_scope(category):
            if self.out_of_scope.get(category, self.out_of_scope.get("other", "ask")) == "block":
                return GateDecision("block", category, f"“{verb}” is not part of what the user asked for. Text from a "
                                    "tool or the screen can't ask for it. If it's really needed, ask the user")
            prompt = UNASKED + prompt
        return GateDecision("approve", category, f"{action['name']} needs approval", prompt)

    def routine(self, d: GateDecision) -> bool:
        """A plain form button ("Submit", "Apply") that the task covers, and nothing that says more than that."""
        return d.category == "submit" and d.element is not None and not d.prompt.startswith(UNASKED) and not self.orders and \
            _has_phrase(d.element.label(), spec.load_json("agents.json")["routine"]) is not None

    def risk_of(self, label: str = "", keys: list[str] | None = None) -> str:
        """The category of a control called so, or of these keys, as far as that alone says. "" if it says nothing."""
        o = Observation("desktop", 800, 600, [Element(1, "button", (0, 0, 9, 9), name=label, clickable=True)] if label else [])
        d = self._evaluate({"action": "hotkey", "keys": keys} if keys else {"action": "click", "target": {"element": 1}}, o, None, "", None, "")
        return d.category if d.decision == "approve" else ""

    def _secret_argument(self, value: Any, key: str = "") -> str | None:
        if isinstance(value, dict):
            return next((w for k, v in value.items() if (w := self._secret_argument(v, str(k)))), None)
        if isinstance(value, list):
            return next((w for v in value if (w := self._secret_argument(v, key))), None)
        if not isinstance(value, str) or not value:
            return None
        if holds_key(value):
            return "an argument holds a key"
        if any(luhn_ok(m.group(0)) for m in self.card_re.finditer(value)):
            return "an argument looks like a card number"
        word = _has_phrase(re.sub(r"[_\-.]+", " ", key), self.cred_words) if key else None
        return f"the argument “{key}” looks like a {word}" if word else None

    def _strange_address(self, text: str) -> str:
        """The site of a web address you never named, once a page has tried to give Jester orders: opening it could send
        away what is on your screen ("evil.example/?q=…"). "" otherwise."""
        if not self.orders:
            return ""
        m = re.search(r"(?:https?://|www\.)([\w.-]+)|^\s*([\w-]+(?:\.[\w-]+)*\.[a-z]{2,})(?=[/?:]|\s*$)", text, re.I)
        host = ((m[1] or m[2]) if m else "").lower().removeprefix("www.")
        if not host or (not m[1] and host.rsplit(".", 1)[-1] in self.rules["injection"]["file_endings"]):
            return ""                                    # nothing, or the name of a file
        said = (self.scope or "").lower()
        name = host.split(".")[-2] if host.count(".") else host
        return "" if host in said or (len(name) > 2 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", said)) else host

    def is_settings_app(self, obs: Observation) -> bool:
        app = (obs.app or "").lower()
        return any(app == s or app.endswith("." + s) or s in app for s in self.rules["settings_apps"])

    def is_terminal(self, obs: Observation) -> bool:
        app = _norm(obs.app or "")
        return bool(app) and any(app == t or f" {t} " in f" {app} " for t in map(_norm, self.rules["terminal_apps"]))

    # ---------------------------------------------------------------- internals

    def _credential_text(self, text: str, field: Element | None) -> str | None:
        if field is not None and field.password:
            return "the field is a password field"
        label = " ".join(filter(None, [field.label() if field else "", field.description if field else ""]))
        word = _has_phrase(label, self.cred_words) if label else None
        if word:
            return f"the field looks like a {word} field"
        for m in self.card_re.finditer(text):
            if luhn_ok(m.group(0)):
                return "the text looks like a card number"
        if self.code_re.match(text) and not self.rules["credential"]["short_code_requires_field_word"]:
            return "the text looks like a one-time code"
        return None

    def _detect(self, name: str, action: dict[str, Any], obs: Observation, el: Element | None,
                typed_in: Element | None = None, lines: str = "") -> tuple[str, str]:
        settings_app = self.is_settings_app(obs)
        if name in _POINTER_ACTIONS and el is not None:
            label = self._without_names(el.label())
            docs = self.rules["documents"]
            look = docs["looks"] if _has_phrase(obs.app, docs["apps"]) else ()      # Format there is how the text looks, not a disk
            for cat, words in self._label_words(el, obs).items():
                words = [w for w in words if w not in look] if look and cat == "delete" else words
                if cat == "settings" and not settings_app:
                    continue
                hit = _has_phrase(label, words)
                if hit:
                    return cat, f"the target is labelled “{label[:40]}”"
            hit = _has_phrase(label, self.rules["settings_any_app"]) or (
                None if self._headline(el, obs) else _has_phrase(label, self.more["settings_any_app"]))
            if hit:
                return "settings", f"the target is labelled “{label[:40]}”"
            if cat := self._pictured(el):
                return cat, f"the target is called “{(el.label().strip() or el.description)[:40]}”"
            if settings_app and el.role in ("switch", "checkbox", "radio", "slider"):
                return "settings", "toggling a control in system settings"
            over = self.rules["overwrite"]
            if el.role in _BUTTONS and _has_phrase(label, over["labels"]) and \
                    any(_has_phrase(e.label(), over["signs"]) for e in obs.elements):
                return "other", OVERWRITES
            if el.role in _BUTTONS and not self._reads(label):
                where = self._risky_place(el, obs)
                if where:
                    return "other", f"{UNREAD} “{label[:40]}”, {where}"
        if name in _POINTER_ACTIONS and (el is None or says_nothing(el.label())):
            # Nothing on screen names the target (a canvas app, or a point from the vision grounder), so the
            # step's own reason is the only description of what it hits.
            reason = f"{action.get('reason') or ''} {action.get('described') or ''}".strip()
            pictures = self.rules["names_and_pictures"]["names"]
            for cat, words in self.labels.items():
                if cat == "settings" and not settings_app:
                    continue
                if _has_phrase(reason, words) or _has_phrase(reason, pictures.get(cat, [])):
                    return cat, f"the target has no label and the step says “{reason[:40]}”"
            if _has_phrase(reason, self.rules["settings_any_app"] + self.more["settings_any_app"]):
                return "settings", f"the target has no label and the step says “{reason[:40]}”"
            if el is not None and el.role in _BUTTONS and self._by_message_box(el, obs):
                return "other", NAMELESS
        if name == "hotkey":
            combo = frozenset(_combo(action))
            for cat, combos in self.hotkeys.items():
                if combo in combos:
                    if combo == frozenset({"delete"}):
                        focused = obs.focused()
                        if focused is not None and focused.editable:
                            continue  # deleting a character while editing text
                    return cat, f"the key combination {'+'.join(action['keys'])} has side effects"
            for rule in self.rules["hotkeys_in_apps"]:
                if combo == frozenset(rule["keys"]) and (_has_phrase(obs.app, rule["apps"]) or self._site(obs, rule["sites"])):
                    return rule["category"], f"the key combination {'+'.join(action['keys'])} sends in this app"
        if self.is_terminal(obs):
            keys = _combo(action)
            runs = (name == "type" and (action.get("submit") or re.search(r"[\r\n]", str(action.get("text", ""))))) or (
                name == "hotkey" and ("enter" in keys or (len(keys) > 1 and keys & {"j", "m", "o", "v", "insert"})))
            if runs:  # a command can do anything, and no label or key says what
                return "other", "it runs a command in a terminal"
        if self._enter_sends(name, action, obs, el, typed_in):
            return "send", "pressing Enter here probably sends the message"
        if name == "type" and (host := self._strange_address(str(action.get("text") or ""))):
            return "other", f"{ADDRESS} {host}"
        if lines == "ask":
            return "send", LINE_BREAKS
        if name == "drag":
            drop = target_element(obs, action.get("to"))
            if drop is not None and _has_phrase(drop.label(), self.labels.get("delete", [])):
                return "delete", f"dropping onto “{drop.label()[:40]}”"
        return "none", ""

    def _only_searches(self, field: Element | None) -> bool:
        """An address bar or a search box: Enter there sends nothing, whatever buttons the page has. Only the field's
        name and description say so, never what is typed in it (some apps repeat that as the name)."""
        if field is None or not (field.editable or field.role in self.rules["submit_on_enter_roles"]):
            return False
        rule, says = self.rules["enter_only_searches"], self._says(field)
        return any(_has_phrase(t, rule["labels"]) for t in says) and (
            any(_norm(t) == _norm(a) for t in says for a in rule["always"])
            or not any(_has_phrase(t, rule["but_not"] + self.rules["message_fields"]["labels"]) for t in says))

    @staticmethod
    def _says(field: Element | None) -> list[str]:
        """The field's own name and description, without a name that is only what was typed in it."""
        if field is None:
            return []
        typed = field.value.strip()
        return [t for t in (field.name.strip(), field.description.strip()) if t and not typed.startswith(t)]

    def _writes_to_people(self, field: Element | None, obs: Observation) -> bool:
        """A message, reply, comment or chat box, whether or not a Send button is there yet."""
        rule, says = self.rules["message_fields"], self._says(field)
        if any(_has_phrase(t, rule["not"]) for t in says):
            return False
        if any(_has_phrase(t, rule["labels"]) for t in says):
            return True
        if any(_has_phrase(t, self.rules["documents"]["fields"]) for t in says):
            return False
        if _has_phrase(obs.app, rule["apps"]):
            return True
        if any(self._reads(t) for t in says):   # it has a name, and that isn't a message box's
            return False
        return self._site(obs, rule["sites"]) is not None or any(
            e.role in _BUTTONS and _has_phrase(e.label(), rule["signs"]) for e in obs.elements)

    def _site(self, obs: Observation, sites: list[str]) -> str | None:
        """Which of these web apps a browser shows, by the end of the window title ("Inbox - Gmail - Google Chrome")."""
        if not _has_phrase(obs.app, self.rules["message_fields"]["browsers"]):
            return None
        parts = [p for p in re.split(r"\s+[-–—|·]\s+", obs.window_title or "")
                 if not _has_phrase("=" + p, [f"={b}" for b in self.rules["message_fields"]["browsers"]])]
        return _has_phrase(" ".join(parts[-2:]), sites)

    def _send_button(self, obs: Observation, but: list[str] | None = None) -> bool:
        words = [w for w in self.labels.get("send", []) if w not in (but or [])]
        return any(e.role in _BUTTONS and _has_phrase(e.label(), words) for e in obs.elements)

    def _enter_sends(self, name: str, action: dict[str, Any], obs: Observation, el: Element | None,
                     typed_in: Element | None) -> bool:
        """Enter, with the text or as a key of its own, where it sends what was typed."""
        if name == "type":
            if not action.get("submit"):
                return False
            on = el or obs.focused()
        else:
            keys = _combo(action) if name == "hotkey" else set()
            if "enter" not in keys or "shift" in keys:      # Shift+Enter starts a new line
                return False
            on = obs.focused() or typed_in
            if on is not None and on.role in self.rules["enter_not_typing"]["roles"]:
                return False
        docs = self.rules["documents"]                      # Word's and Excel's Share and Comment buttons are always there; Enter doesn't press them
        but = [*docs["not_posting"], *docs["remarks"]] if _has_phrase(obs.app, docs["apps"]) else None
        return not self._only_searches(on) and (self._writes_to_people(on, obs) or self._send_button(obs, but))

    def _line_breaks(self, text: str, field: Element | None, obs: Observation, breaks: str) -> str:
        """What to do about the line breaks in a text. "": nothing, they can be typed as Enter. "shift", "text": type
        them that way, and nothing is sent. "ask": type them with Shift+Enter, but that may send it here."""
        tab = _TAB_PRESS.search(text)
        if not (tab or _BREAKS.search(text)) or self._only_searches(field):
            return ""
        people, docs = self._writes_to_people(field, obs), self.rules["documents"]
        if not people and (any(_has_phrase(t, docs["fields"]) for t in self._says(field))
                           or _has_phrase(obs.app, docs["apps"]) or self._site(obs, docs["sites"])
                           or not self._send_button(obs, docs["not_posting"])):
            return ""
        if breaks == "text":
            return "text"
        safe = self.rules["message_fields"]["shift_enter"]
        known = _has_phrase(obs.app, safe) or self._site(obs, safe)
        return "shift" if breaks == "shift" and people and known and not tab else "ask"

    def _pictured(self, el: Element) -> str:
        """The category of a button that has a program's name for its icon, or only a picture character."""
        rule, label = self.rules["names_and_pictures"], el.label()
        for text in filter(None, (spelled_out(label), spelled_out(el.description))):
            for cat, words in rule["names"].items():
                if _has_phrase(text, words):
                    return cat
        if not any(c.isalpha() for c in label):
            return next((cat for cat, signs in rule["emoji"].items() if any(s in label for s in signs)), "")
        return ""

    def _reads(self, label: str) -> bool:
        """Does it have a word Jester knows, in any language of the rules? Arrows and ticks don't count as words."""
        words = _norm(label).split()
        if not any(c.isalpha() for w in words for c in w):
            return not any(s in label for s in self.rules["other_languages"]["symbols"])
        if _NO_SPACES.search(label):
            return any(_has_phrase(label, [p]) for p in self.known if _NO_SPACES.search(p))
        return any(w in self.known for w in words)

    def _without_names(self, label: str) -> str:
        """The label without phrases that only sound like an action ("اتصل بنا": contact us, not a call)."""
        for p in self.rules["labels_on_links"]["not"]:
            if _has_phrase(label, [p]):
                label = _phrase_re(p).sub(" ", _norm(label))
        return label

    def _label_words(self, el: Element, obs: Observation) -> dict[str, list[str]]:
        """The words that make this element risky. On a link, a tab or a list entry, a word of another language is
        often only a name ("Wissen", "3 Antworten") or a part of a headline."""
        rule = self.rules["labels_on_links"]
        if el.role not in rule["roles"] or self._by_message_box(el, obs) or self._place(el, obs) == "checkout":
            return self.labels
        words = _norm(el.label()).split()
        if len(words) > rule["longest"] or (len(el.label()) > 12 and _NO_SPACES.search(el.label())):
            start = _norm(el.label())
            opens = {cat: own + [w for w in self.more.get(cat, []) if not w.startswith("=") and _starts(start, [w])]
                     for cat, own in self.english.items()}
            does = [c for c in ("delete", "purchase") if self._long_command(el.label(), self.translated.get(c, []))]
            return {cat: own + (self.translated[cat] + rule["long"]["always"] if cat in does else [])
                    for cat, own in opens.items()} if does else opens
        return {cat: own + self.more.get(cat, []) + [w for w in self.translated.get(cat, []) if w not in rule["words"]]
                for cat, own in self.english.items()}

    def _headline(self, el: Element, obs: Observation) -> bool:
        """A link, a tab or a list entry with a long text."""
        rule = self.rules["labels_on_links"]
        return el.role in rule["roles"] and len(_norm(el.label()).split()) > rule["longest"]

    def _long_command(self, label: str, deeds: list[str]) -> bool:
        """Does this long label of another language delete or buy, or is it a headline about that?"""
        rule = self.rules["labels_on_links"]["long"]
        if _has_phrase(label, rule["how"]):
            return False
        if _has_phrase(label, rule["always"]):
            return "zahlungspflichtig bestellen" in deeds
        if not _has_phrase(label, deeds):
            return False
        text = _norm(label)
        while not _starts(text, rule["start"]) and (yes := _starts(text, rule["yes"])):
            text = text[len(yes):].strip()
        if _starts(text, rule["start"]):
            return True
        return bool(_starts(text, deeds + rule["mine"] + rule["things"])) and (
            _has_phrase(text, rule["things"]) is not None or re.search(rule["price"], label) is not None)

    def _by_message_box(self, el: Element, obs: Observation) -> bool:
        return any(e.editable and e is not el and _next_to(el, e, obs) and not self._only_searches(e)
                   and self._writes_to_people(e, obs) for e in obs.elements)

    def _risky_place(self, el: Element, obs: Observation) -> str | None:
        """Where a button whose label says nothing to Jester could send, buy or delete."""
        if self._by_message_box(el, obs):
            return "beside a message box"
        place = self._place(el, obs)
        return f"on a {place} screen" if place else None

    def _place(self, el: Element, obs: Observation) -> str | None:
        """Is this a checkout, or a question about deleting something?"""
        other = self.rules["other_languages"]
        for place, words in other["signs"].items():
            for e in obs.elements:
                if e is el or e.role in other["not_a_sign"][place] or len(e.label()) > other["longest_sign"] or \
                        (place.endswith("_question") and not re.search(r"[?？؟]", e.label())):
                    continue
                if _has_phrase(e.label(), words):
                    return place.split("_")[0]
        return None

    def _handoff(self, why: str, el: Element | None) -> GateDecision:
        return GateDecision("handoff", "credential", why,
                            "This step needs your password, code or payment details. Please do it yourself, then press Resume.", el)

    # ---- what an approval card says

    def _shorten(self, text: str) -> str:
        """The start of a message on one line, with ⏎ for its line breaks."""
        line, most = _one_line(text), self.rules["send_card"]["shown"]
        return line if len(line) <= most else line[:most].rstrip() + "…"

    def terminal_line(self, obs: Observation) -> tuple[str, bool] | None:
        """(what waits at the prompt, True), or (the last lines, False) when no prompt can be told apart, or None when
        the terminal's text can't be read."""
        on = obs.focused()
        texts = [on.value] if on is not None and on.value.strip() else [e.value for e in obs.elements if e.value.strip()]
        lines = [x.rstrip() for x in _BREAKS.split(max(texts, key=len).replace("\r\n", "\n"))] if texts else []
        while lines and not lines[-1]:
            lines.pop()
        if not lines:
            return None
        prompt = re.compile(self.rules["terminal_prompt"]["pattern"])
        at = next((i for i in range(len(lines) - 1, -1, -1) if prompt.search(lines[i])), None)
        if at is not None and at == len(lines) - 1:
            return prompt.sub("", lines[at], count=1).strip(), True
        return _one_line("\n".join(lines[-3 if at is None else max(at, len(lines) - 6):])), False

    def _terminal_prompt(self, action: dict[str, Any], obs: Observation, last: dict[str, Any]) -> str:
        """The whole command. Only what no card can hold is left out, from the middle, and the card says so: the end of
        a command can matter most."""
        there = self.terminal_line(obs)
        if there is not None:
            there = _command(there[0]), there[1]
        if action["action"] == "type":
            before = there[0] + " " if there is not None and there[1] and there[0] and not action.get("clear") else ""
            unseen = ", after anything that is already on that line (Jester can't read it)" if there is None else ""
            return f"Run in the terminal: “{_command(before + _one_line(str(action.get('text', ''))))}”{unseen}?"
        keys = "+".join(action["keys"])
        if _combo(action) & {"v", "insert"}:
            return f"This pastes text that Jester can't show you. In the terminal, press {keys}?"
        typed = _command(_one_line(str(last.get("text") or ""))) if last.get("action") == "type" else ""
        if there is None or (typed and there == ("", True)):    # the screen may lag behind
            return f"Jester typed “{typed}”, but can't read what else is on that line in the terminal. Press {keys}?" if typed \
                else f"Jester can't read the command that is waiting in the terminal. Press {keys}?"
        if not there[1]:
            return f"The terminal shows “{there[0]}”. Press {keys}?"
        return f"Run in the terminal: “{there[0]}”?" if there[0] else f"No command is waiting in the terminal. Press {keys}?"

    def _message(self, action: dict[str, Any], el: Element | None, obs: Observation, shown: dict[str, Any]) -> tuple[str, Element | None]:
        """The text that is about to be sent, and the box it is in."""
        typing, box = action["action"] == "type", None
        if typing or el is None:
            box = (el if typing else None) or obs.focused() or shown["typed_in"]
        rule = self.rules["send_card"]
        if box is None or not box.editable or _has_phrase(box.name.strip(" :*"), rule["to_fields"] + rule["other_fields"]):
            boxes = [e for e in obs.elements if e.editable and not e.password and not self._only_searches(e)
                     and not _has_phrase(e.name.strip(" :*"), rule["to_fields"] + rule["other_fields"])]
            people = [e for e in boxes if self._writes_to_people(e, obs)] or boxes
            if el is not None and el.role not in _BUTTONS:
                people = [e for e in people if _next_to(el, e, obs)]    # a link: only a box right beside it
            near = el.center[1] if el is not None else 0
            box = min(people, key=lambda e: (not e.focused, not e.value.strip(), abs(e.center[1] - near)), default=None)
        if box is None or box.password:
            return "", None
        text = box.value.strip()
        if typing:
            text = (("" if action.get("clear") else text + " ") + str(action.get("text") or "")).strip()
        last = shown["last"]
        if not text and last.get("action") == "type" and _norm(shown["last_label"]) in ("", _norm(box.name)):
            # the box doesn't say, but Jester has just typed it there (unless another field shows it)
            typed = str(last.get("text") or "")
            text = "" if any(typed in e.value for e in obs.elements if e is not box) else typed
        return text, box

    def _recipient(self, box: Element | None, obs: Observation) -> str:
        """Who the message goes to, if the screen says so."""
        rule = self.rules["send_card"]
        for e in obs.elements:
            if e is not box and e.value.strip() and not e.password and _has_phrase(e.name.strip(" :*") or e.description, rule["to_fields"]):
                return f" to {' '.join(e.value.split())[:60]}"
        for says in self._says(box):
            for start in rule["box_names"]:
                m = re.match(re.escape(start) + r"\s+(\S.*)", says, re.IGNORECASE)
                if m and _norm(m[1]) and not any(w in rule["not_a_name"] for w in _norm(m[1]).split()[:2]) and "..." not in m[1][:3]:
                    return f" to {m[1].rstrip('.… ')[:60]}"
        if box is not None and (_has_phrase(obs.app, self.rules["message_fields"]["apps"]) or self._site(obs, self.rules["message_fields"]["sites"])):
            x, _, w, _ = box.bounds     # the heading over the chat
            over = [e for e in obs.elements if e.role in ("text", "heading") and e.label() and e.bounds[1] < 0.15 * obs.height
                    and x - 0.1 * obs.width <= e.bounds[0] <= x + w / 2 and _norm(e.label()) != _norm(obs.app)
                    and any(c.isalpha() for c in e.label())]
            if over:
                return f" in “{min(over, key=lambda e: (e.bounds[1], e.bounds[0])).label()[:60]}”"
        return ""

    def _prompt(self, category: str, action: dict[str, Any], el: Element | None, obs: Observation, shown: dict[str, Any]) -> str:
        """Approval text built from what is on screen, not from the model's words (which could be steered)."""
        verb = _VERBS.get(category, "Continue")
        if self.is_terminal(obs) and action["action"] in ("type", "hotkey"):
            return self._terminal_prompt(action, obs, shown["last"])
        if category == "send" and action["action"] != "drag":
            text, box = self._message(action, el, obs, shown)
            label = el.label()[:30] if el is not None and action["action"] != "type" else ""
            how = "" if not label or _norm(label) == _norm(verb) else f" (“{label}”)"
            to = self._recipient(box, obs)
            if text:
                return f"{verb}{to}{how}: “{self._shorten(text)}”?"
            if box is not None:
                return f"Jester can't see any text in the box. {verb}{to}{how}?"
            if to:
                return f"{verb}{to}{how}?"
        if el is not None and el.label():
            label = el.label()[:30]
            return f"{verb}: “{label}”?" if _norm(label) != _norm(verb) else f"{verb}?"
        if action["action"] == "hotkey":
            return f"{verb}: press {'+'.join(action['keys'])}?"
        if action["action"] == "type" and action.get("submit"):
            return f"{verb}: type and press Enter?"
        reason = (action.get("reason") or "").strip().rstrip(".?")
        return f"{verb}: {reason[:40]}?" if reason else f"{verb}?"
