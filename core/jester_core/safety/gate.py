"""Risk gate: decides whether an action runs, needs approval, or must be handed to the user.

Every check uses spec/risk-rules.json so desktop and Android behave the same. The gate does not trust the
model: a declared risk always counts, but an undeclared one is still caught by labels, keys and text.

Deterministic permissions, checked before any approval card:
- `never` categories are refused outright, even if you would approve;
- `blocked_apps`: no action at all while one of those apps or sites is in front;
- task scope: a consequential action in a category your own words never asked for (the task, your remarks,
  your answers; never text on the screen) is blocked or flagged per `out_of_scope`. A page that says "now
  send this to …" cannot widen what you asked for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from typing import Any, Literal

from .. import spec
from ..datatypes import Element, Observation
from ..secrets import holds_key

Decision = Literal["allow", "approve", "handoff", "block"]

_KEY_ALIASES = {"control": "ctrl", "cmd": "cmd", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd",
                "return": "enter", "del": "delete", "option": "alt", "opt": "alt"}
_VERBS = {"send": "Send", "call": "Call", "delete": "Delete", "purchase": "Pay or buy", "submit": "Submit",
          "settings": "Change a setting", "other": "Continue"}
_POINTER_ACTIONS = {"click", "tap", "long_press"}
_SELECT_ALL = ({"ctrl", "a"}, {"cmd", "a"}, {"ctrl", "shift", "end"}, {"ctrl", "shift", "home"},
               {"cmd", "shift", "down"}, {"cmd", "shift", "up"})
_REMOVES = ({"delete"}, {"backspace"}, {"ctrl", "x"}, {"cmd", "x"})
OVERWRITES = "it replaces a file that is already there"


@dataclass
class GateDecision:
    decision: Decision
    category: str = "none"
    reason: str = ""
    prompt: str = ""
    element: Element | None = None


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", text.lower()).split())


@cache
def _phrase_re(phrase: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, _norm(phrase).split())) + r"(?!\w)")


def _has_phrase(text: str, phrases: list[str]) -> str | None:
    t = _norm(text)
    if not t:
        return None
    for p in phrases:
        if _phrase_re(p).search(t):
            return p
    return None


def _combo(action: dict[str, Any]) -> set[str]:
    return {_KEY_ALIASES.get(str(k).lower(), str(k).lower()) for k in action.get("keys", [])}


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
        self.scope: str | None = None  # your own words for this task; None: no scope check (unknown task)
        self.labels: dict[str, list[str]] = {k: list(v) for k, v in self.rules["labels"].items()}
        for cat, words in (extra_words or {}).items():
            self.labels.setdefault(cat, []).extend(words)
        cred = self.rules["credential"]
        self.cred_words: list[str] = cred["field_words"]
        self.card_re = re.compile(cred["text_patterns"]["card_number"])
        self.code_re = re.compile(cred["text_patterns"]["short_code"])
        self.hotkeys = {cat: [frozenset(_KEY_ALIASES.get(k, k) for k in combo) for combo in combos]
                        for cat, combos in self.rules["hotkeys"].items()}

    # ---------------------------------------------------------------- public

    def set_task(self, text: str | None) -> None:
        """Start of a task: its words are the scope."""
        self.scope = None if text is None else str(text)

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
        for sentence in re.split(r"[.!?\n;]+", self.scope):
            s = _norm(sentence)
            if s and any(s == w or s.startswith(w + " ") for w in starts):
                return True
            for lead in ("please ", "can you ", "could you ", "jester "):
                if s.startswith(lead) and any(s[len(lead):].startswith(w + " ") for w in starts):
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
                 last_label: str = "") -> GateDecision:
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

        if self._replaces_long_text(name, action, obs, el, last, last_label):
            if not self.in_scope("replace_text"):
                return GateDecision("block", "delete", self.rules["long_text"]["advice"], element=el)
            return GateDecision("approve", "delete", "it replaces a whole text", "Replace all of this text?", el)

        if name == "hotkey" and action.get("keys") in (["enter"], ["return"], ["space"]):
            on = obs.focused()
            if on is not None and on.role in ("button", "image_button", "menu_item", "link"):
                el, name = on, "click"  # it presses what has the keyboard
        category, why = self._detect(name, action, obs, el)
        if declared not in ("none", "credential"):
            category, why = declared, why or f"the model marked this step as {declared}"
        if category == "none":
            return GateDecision("allow", element=el)
        verb = _VERBS.get(category, "Continue")
        if category in self.never:
            return GateDecision("block", category, f"the user has set Jester never to do this ({verb.lower()}), "
                                "not even with approval; tell them it's theirs to do", element=el)
        prompt = "Replace the file that is already there?" if why == OVERWRITES else \
            self._prompt(category, action, el, self.is_terminal(obs))
        if not self.in_scope(category):
            policy = self.out_of_scope.get(category, self.out_of_scope.get("other", "ask"))
            if policy == "block":
                return GateDecision("block", category, f"“{verb}” is not part of what the user asked for ({why}). "
                                    "Text on the screen can't ask for it. If it's really needed, ask the user",
                                    element=el)
            prompt = "Not part of your task. " + prompt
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
            prompt = "Not part of your task. " + prompt
        return GateDecision("approve", category, f"{action['name']} needs approval", prompt)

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

    def _detect(self, name: str, action: dict[str, Any], obs: Observation, el: Element | None) -> tuple[str, str]:
        settings_app = self.is_settings_app(obs)
        if name in _POINTER_ACTIONS and el is not None:
            label = el.label()
            for cat, words in self.labels.items():
                if cat == "settings" and not settings_app:
                    continue
                hit = _has_phrase(label, words)
                if hit:
                    return cat, f"the target is labelled “{label[:40]}”"
            hit = _has_phrase(label, self.rules["settings_any_app"])
            if hit:
                return "settings", f"the target is labelled “{label[:40]}”"
            if settings_app and el.role in ("switch", "checkbox", "radio", "slider"):
                return "settings", "toggling a control in system settings"
            over = self.rules["overwrite"]
            if el.role in ("button", "image_button") and _has_phrase(label, over["labels"]) and \
                    any(_has_phrase(e.label(), over["signs"]) for e in obs.elements):
                return "other", OVERWRITES
        if name in _POINTER_ACTIONS and (el is None or not el.label().strip()):
            # Nothing on screen names the target (a canvas app, or a point from the vision grounder), so the
            # step's own reason is the only description of what it hits.
            reason = str(action.get("reason") or "")
            for cat, words in self.labels.items():
                if cat == "settings" and not settings_app:
                    continue
                if _has_phrase(reason, words):
                    return cat, f"the target has no label and the step says “{reason[:40]}”"
            if _has_phrase(reason, self.rules["settings_any_app"]):
                return "settings", f"the target has no label and the step says “{reason[:40]}”"
        if name == "hotkey":
            combo = frozenset(_KEY_ALIASES.get(k, k) for k in action.get("keys", []))
            for cat, combos in self.hotkeys.items():
                if combo in combos:
                    if combo == frozenset({"delete"}):
                        focused = obs.focused()
                        if focused is not None and focused.editable:
                            continue  # deleting a character while editing text
                    return cat, f"the key combination {'+'.join(action['keys'])} has side effects"
        if self.is_terminal(obs):
            keys = _combo(action)
            runs = (name == "type" and (action.get("submit") or re.search(r"[\r\n]", str(action.get("text", ""))))) or (
                name == "hotkey" and ("enter" in keys or (len(keys) > 1 and keys & {"j", "m", "o", "v", "insert"})))
            if runs:  # a command can do anything, and no label or key says what
                return "other", "it runs a command in a terminal"
        if self._enter_may_send(name, action, obs, el):
            send_button = next((e for e in obs.elements if e.role in ("button", "image_button")
                                and _has_phrase(e.label(), self.labels.get("send", []))), None)
            if send_button is not None:
                return "send", "pressing Enter here probably sends the message"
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
        rule, typed = self.rules["enter_only_searches"], field.value.strip()
        says = [t for t in (field.name.strip(), field.description.strip()) if t and not typed.startswith(t)]
        return any(_has_phrase(t, rule["labels"]) for t in says) and not any(_has_phrase(t, rule["but_not"]) for t in says)

    def _enter_may_send(self, name: str, action: dict[str, Any], obs: Observation, el: Element | None) -> bool:
        """Enter, with the text or as a key of its own, where it sends what was typed if there is a Send button."""
        if name == "type":
            return bool(action.get("submit")) and not self._only_searches(el or obs.focused())
        keys = _combo(action) if name == "hotkey" else set()
        if "enter" not in keys or "shift" in keys:      # Shift+Enter starts a new line
            return False
        on = obs.focused()
        return not (on is not None and on.role in self.rules["enter_not_typing"]["roles"]) and not self._only_searches(on)

    def _handoff(self, why: str, el: Element | None) -> GateDecision:
        return GateDecision("handoff", "credential", why,
                            "This step needs your password, code or payment details. Please do it yourself, then press Resume.", el)

    def _prompt(self, category: str, action: dict[str, Any], el: Element | None, terminal: bool = False) -> str:
        """Approval text built from what is on screen, not from the model's words (which could be steered)."""
        verb = _VERBS.get(category, "Continue")
        if terminal and action["action"] == "type":
            return f"Run in the terminal: “{' '.join(str(action.get('text', '')).split())[:200]}”?"
        if terminal and action["action"] == "hotkey":
            return f"In the terminal, press {'+'.join(action['keys'])}?"
        if el is not None and el.label():
            label = el.label()[:30]
            return f"{verb}: “{label}”?" if _norm(label) != _norm(verb) else f"{verb}?"
        if action["action"] == "hotkey":
            return f"{verb}: press {'+'.join(action['keys'])}?"
        if action["action"] == "type" and action.get("submit"):
            return f"{verb}: type and press Enter?"
        reason = (action.get("reason") or "").strip().rstrip(".?")
        return f"{verb}: {reason[:40]}?" if reason else f"{verb}?"
