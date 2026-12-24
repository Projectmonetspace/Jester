"""Exact values for the rest of a task: an order number, an address, a price.

The planner is shown its last 8 steps and 5 thoughts, so a value read early in a long task drops out. It may write such a
value into "facts" of its reply; Jester keeps a short list of them and shows it with every step. Nothing else fills the list.

- A value that isn't word for word on the screen, in your words or in what a tool returned is marked, so a slip or a sum
  doesn't pass for something that was read.
- Passwords, codes, card numbers and what Jester hides are never kept.
- It is information for the model. It approves nothing and doesn't widen what the task may do.
- With the task it goes to the (encrypted) task store, so a task that was cut off, or goes on on your other device, still
  has it. It ends with the task.

Limits and wording: spec/kept.json, shared with Kept.kt.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from . import memory, privacy, spec
from .grounding import som
from .secrets import redact


def rules() -> dict[str, Any]:
    return spec.load_json("kept.json")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _secret(name: str, value: str) -> bool:
    """The words of a secret, or a number that is one. A phone or order number is neither."""
    both = f"{name}: {value}"
    return bool(memory.sensitive(re.sub(r"\d", "", both))) or privacy.mark() in value or privacy.clean(both) != both or redact(both) != both


def _read(value: str, text: str) -> bool:
    """It stands there as a whole: "20.00" isn't in "120.00", nor "red" in "answered"."""
    at = text.find(value)
    while at >= 0:
        before, after = text[:at][-2:], text[at + len(value):][:2]
        if not (memory.wordy(value[0]) and (memory.wordy(before[-1:] or " ") or re.fullmatch(r"\d[.,]", before))) and \
                not (memory.wordy(value[-1]) and (memory.wordy(after[:1] or " ") or re.fullmatch(r"[.,]\d", after))):
            return True
        at = text.find(value, at + 1)
    return False


def clean(raw: Any) -> dict[str, str]:
    """What may be kept of a list that came from a model, the disk or your other device. An empty value stays: it takes one out."""
    r, out = rules(), {}
    if not isinstance(raw, dict):
        return {}
    for k, v in raw.items():
        if isinstance(v, bool) or not isinstance(v, (str, int, float, type(None))):
            continue
        name, value = _flat(str(k))[: r["max_name_chars"]], _flat("" if v is None else str(v))
        if name and len(value) <= r["max_value_chars"] + len(r["unsure"]) and not _secret(name, value):
            out[name] = value
    return out


def add(have: dict[str, str], facts: Any, said: Iterable[str]) -> dict[str, str]:
    """The list with what the model wrote down now. said: everything it could have read it from."""
    r, out, seen = rules(), dict(have), None
    for name, value in clean(facts).items():
        value = value.removesuffix(r["unsure"])
        old = out.pop(name, "")
        if not value or len(value) > r["max_value_chars"]:
            continue
        if old != value:
            seen = _flat(" ".join(said)).lower() if seen is None else seen
            value += "" if _read(value.lower(), seen) else r["unsure"]
        out[name] = value
    return dict(list(out.items())[-r["max_facts"]:])


def restore(raw: Any) -> dict[str, str]:
    """The list of a task that goes on here, marks and all."""
    return dict([(k, v) for k, v in clean(raw).items() if v][-rules()["max_facts"]:])


def block(have: dict[str, str]) -> str:
    """Its section of the per-turn prompt."""
    if not have:
        return ""
    return f"\n{rules()['head']}\n" + "".join(f"- {som.neutralise(f'{k}: {v}')}\n" for k, v in have.items())
