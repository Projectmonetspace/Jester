"""Risk gate: decides whether an action runs, needs approval, or must be handed to the user.

Every check uses spec/risk-rules.json so desktop and Android behave the same. The gate does not trust the
model: a declared risk always counts, but an undeclared one is still caught by labels, keys and text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from typing import Any, Literal

from .. import spec
from ..datatypes import Element, Observation

Decision = Literal["allow", "approve", "handoff", "block"]

_KEY_ALIASES = {"control": "ctrl", "cmd": "cmd", "command": "cmd", "meta": "cmd", "super": "cmd", "win": "cmd",
                "return": "enter", "del": "delete", "option": "alt", "opt": "alt"}
_VERBS = {"send": "Send", "call": "Call", "delete": "Delete", "purchase": "Pay or buy", "submit": "Submit",
          "settings": "Change a setting", "other": "Continue"}
_POINTER_ACTIONS = {"click", "tap", "long_press"}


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
    def __init__(self, extra_words: dict[str, list[str]] | None = None) -> None:
        self.rules = spec.risk_rules()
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

    def evaluate(self, action: dict[str, Any], obs: Observation) -> GateDecision:
        name = action["action"]
        declared = action.get("risk", "none") or "none"
        el = target_element(obs, action.get("target"))

        if declared == "credential":
            return self._handoff("the model says this step needs a credential", el)
        if name == "type":
            field = el or obs.focused()
            why = self._credential_text(action.get("text", ""), field)
            if why:
                return self._handoff(why, field)

        category, why = self._detect(name, action, obs, el)
        if declared not in ("none", "credential"):
            category, why = declared, why or f"the model marked this step as {declared}"
        if category == "none":
            return GateDecision("allow", element=el)
        return GateDecision("approve", category, why, self._prompt(category, action, el), el)

    def is_settings_app(self, obs: Observation) -> bool:
        app = (obs.app or "").lower()
        return any(app == s or app.endswith("." + s) or s in app for s in self.rules["settings_apps"])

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
        if name == "type" and action.get("submit"):
            send_button = next((e for e in obs.elements if e.role in ("button", "image_button")
                                and _has_phrase(e.label(), self.labels.get("send", []))), None)
            if send_button is not None:
                return "send", "pressing Enter here probably sends the message"
        if name == "drag":
            drop = target_element(obs, action.get("to"))
            if drop is not None and _has_phrase(drop.label(), self.labels.get("delete", [])):
                return "delete", f"dropping onto “{drop.label()[:40]}”"
        return "none", ""

    def _handoff(self, why: str, el: Element | None) -> GateDecision:
        return GateDecision("handoff", "credential", why,
                            "This step needs your password, code or payment details. Please do it yourself, then press Resume.", el)

    def _prompt(self, category: str, action: dict[str, Any], el: Element | None) -> str:
        """Approval text built from what is on screen, not from the model's words (which could be steered)."""
        verb = _VERBS.get(category, "Continue")
        if el is not None and el.label():
            label = el.label()[:30]
            return f"{verb}: “{label}”?" if _norm(label) != _norm(verb) else f"{verb}?"
        if action["action"] == "hotkey":
            return f"{verb}: press {'+'.join(action['keys'])}?"
        if action["action"] == "type" and action.get("submit"):
            return f"{verb}: type and press Enter?"
        reason = (action.get("reason") or "").strip().rstrip(".?")
        return f"{verb}: {reason[:40]}?" if reason else f"{verb}?"
