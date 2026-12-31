"""Parse model output into one normalised, schema-valid Jester action.

Three output styles are understood:
  json    - {"action": "click", "target": {"element": 3}, ...} (default; any LLM)
  uitars  - "Thought: ...\nAction: click(start_box='(x,y)')" (UI-TARS family)
  autoglm - 'do(action="Tap", element=[x,y])' / 'finish(message="...")' (AutoGLM-Phone)

Coordinates are converted to 0..1 fractions using the model's convention, so everything
downstream only ever sees {"element": id} or {"x": fx, "y": fy}.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from .. import spec
from .coords import middle, to_fraction


class ParseError(ValueError):
    """The model output could not be turned into a valid action. The message is fed back to the model."""


_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_ANSWER = re.compile(r"<answer>(.*?)</answer>", re.S | re.I)
_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}
_TARGET_KEYS = ("target", "from", "to")


def parse_action(text: str, *, platform: str, prompt_style: str = "json", convention: str = "none",
                 image_size: tuple[int, int] | None = None) -> dict[str, Any]:
    """Return a normalised action dict, or raise ParseError explaining what was wrong."""
    if not text or not text.strip():
        raise ParseError("empty reply; reply with one JSON action")
    raw = _THINK.sub("", text)
    m = _ANSWER.search(raw)
    if m:
        raw = m.group(1)
    raw = raw.strip()

    if prompt_style == "autoglm" or re.match(r"^\s*(do|finish)\s*\(", raw):
        action = _parse_autoglm(raw)
        convention = "norm1000"
    elif prompt_style == "uitars" or re.search(r"(?im)^\s*Action\s*:", raw):
        action = _parse_uitars(raw, platform)
    else:
        action = _parse_json(raw)
    return normalise(action, platform=platform, convention=convention, image_size=image_size)


# ---------------------------------------------------------------- JSON style

def _parse_json(raw: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    for i, ch in enumerate(raw):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(raw, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and ("action" in obj or "type" in obj or "name" in obj):
            if "action" not in obj:
                obj["action"] = obj.pop("type", None) or obj.pop("name")
            return obj
    raise ParseError("no JSON object with an \"action\" field found; reply with exactly one JSON object")


# ---------------------------------------------------------------- UI-TARS style

def _call_parts(call: str) -> tuple[str, dict[str, Any]]:
    """Split name(k='v', ...) into (name, kwargs). Tolerates unescaped quotes inside values."""
    m = re.match(r"^\s*([A-Za-z_][\w ]*?)\s*\((.*)\)\s*$", call, re.S)
    if not m:
        raise ParseError(f"cannot read action call: {call[:80]!r}")
    name, body = m.group(1).strip(), m.group(2)
    kwargs: dict[str, Any] = {}
    try:
        node = ast.parse(f"f({body})", mode="eval").body
        assert isinstance(node, ast.Call)
        for kw in node.keywords:
            kwargs[kw.arg or ""] = ast.literal_eval(kw.value)
        return name, kwargs
    except (SyntaxError, ValueError, AssertionError):
        pass
    for km in re.finditer(r"(\w+)\s*=\s*(['\"])(.*?)\2(?=\s*,\s*\w+\s*=|\s*$)", body, re.S):
        kwargs[km.group(1)] = km.group(3)
    return name, kwargs


def _box(v: Any) -> list[float]:
    nums = [float(n) for n in _NUM.findall(str(v))]
    if len(nums) not in (2, 4):
        raise ParseError(f"bad coordinates {v!r}")
    return nums


def _parse_uitars(raw: str, platform: str) -> dict[str, Any]:
    thought = ""
    tm = re.search(r"(?is)Thought\s*:(.*?)(?:\n\s*Action\s*:|$)", raw)
    if tm:
        thought = tm.group(1).strip()
    am = re.search(r"(?is)Action\s*:\s*(.+)$", raw)
    if not am:
        raise ParseError("no 'Action:' line found")
    call = am.group(1).strip()
    if ")" in call:
        call = call[: call.rfind(")") + 1]
    name, kw = _call_parts(call)
    name = name.lower()
    out: dict[str, Any]
    start = kw.get("start_box") or kw.get("point") or kw.get("start_point")
    end = kw.get("end_box") or kw.get("end_point")
    tap = "tap" if platform == "android" else "click"
    if name in ("click", "left_single"):
        out = {"action": tap, "target": _box(start)}
    elif name == "left_double":
        out = {"action": "click", "target": _box(start), "count": 2}
    elif name == "right_single":
        out = {"action": "click", "target": _box(start), "button": "right"}
    elif name == "long_press":
        out = {"action": "long_press", "target": _box(start)}
    elif name in ("drag", "select"):
        key = "swipe" if platform == "android" else "drag"
        out = {"action": key, "from": _box(start), "to": _box(end)}
    elif name == "hotkey":
        out = {"action": "hotkey", "keys": str(kw.get("key", "")).replace("+", " ").split()}
    elif name == "type":
        content = str(kw.get("content", ""))
        submit = content.endswith("\n") or content.endswith("\\n")
        content = content.rstrip("\n")
        if content.endswith("\\n"):
            content = content[:-2]
        out = {"action": "type", "text": content}
        if submit:
            out["submit"] = True
    elif name == "scroll":
        direction = str(kw.get("direction", "down")).lower()
        if platform == "android":
            # UI-TARS names the scroll direction; our swipe names the finger movement.
            out = {"action": "swipe", "direction": _OPPOSITE.get(direction, direction)}
        else:
            out = {"action": "scroll", "direction": direction}
        if start:
            out["target"] = _box(start)
    elif name == "open_app":
        out = {"action": "open_app", "name": str(kw.get("app_name", ""))}
    elif name == "press_home":
        out = {"action": "home"}
    elif name == "press_back":
        out = {"action": "back"}
    elif name == "wait":
        out = {"action": "wait", "ms": 1000}
    elif name == "finished":
        out = {"action": "done", "summary": str(kw.get("content", "")), "success": True}
    elif name == "call_user":
        out = {"action": "ask_user", "question": "Jester needs you to do this step.", "kind": "takeover"}
    else:
        raise ParseError(f"unknown action {name!r}")
    if thought:
        out["thought"] = thought
    return out


# ---------------------------------------------------------------- AutoGLM style

def _parse_autoglm(raw: str) -> dict[str, Any]:
    first = raw.strip()
    name, kw = _call_parts(first)
    if name == "finish":
        return {"action": "done", "summary": str(kw.get("message", "")), "success": True}
    if name != "do":
        raise ParseError(f"unknown call {name!r}")
    act = str(kw.get("action", ""))
    out: dict[str, Any]
    if act == "Tap":
        out = {"action": "tap", "target": kw.get("element")}
    elif act == "Long Press":
        out = {"action": "long_press", "target": kw.get("element")}
    elif act == "Swipe":
        out = {"action": "swipe", "from": kw.get("start"), "to": kw.get("end")}
    elif act in ("Type", "Type_Name"):
        out = {"action": "type", "text": str(kw.get("text", ""))}
    elif act == "Launch":
        out = {"action": "open_app", "name": str(kw.get("app", ""))}
    elif act == "Back":
        out = {"action": "back"}
    elif act == "Home":
        out = {"action": "home"}
    elif act == "Wait":
        secs = _NUM.findall(str(kw.get("duration", "1")))
        out = {"action": "wait", "ms": int(min(10000, max(100, float(secs[0]) * 1000 if secs else 1000)))}
    elif act == "Take_over":
        out = {"action": "ask_user", "question": str(kw.get("message", "Please do this step.")), "kind": "takeover"}
    elif act == "Interact":
        out = {"action": "ask_user", "question": str(kw.get("message", "Which option should I pick?")), "kind": "question"}
    else:
        raise ParseError(f"AutoGLM action {act!r} is not supported")
    if "message" in kw and out["action"] in ("tap", "long_press", "swipe", "type"):
        out["risk"] = "other"  # AutoGLM flags sensitive taps by attaching a message
        out["reason"] = str(kw["message"])[:200]
    return out


# ---------------------------------------------------------------- normalisation

def _fraction(pt: list[Any], convention: str, image_size: tuple[int, int] | None) -> dict[str, Any]:
    try:
        fx, fy = to_fraction(pt, convention, image_size)
    except (TypeError, ValueError) as e:
        raise ParseError(f"bad coordinates {pt!r}: {e}"[:200]) from None
    return {"x": round(fx, 4), "y": round(fy, 4)}


def _target(v: Any, convention: str, image_size: tuple[int, int] | None) -> dict[str, Any]:
    if isinstance(v, bool):
        raise ParseError("bad target")
    if isinstance(v, int):
        return {"element": v}
    if isinstance(v, str):
        s = v.strip().lstrip("[#").rstrip("]")
        if s.isdigit():
            return {"element": int(s)}
        return _target(_box(v), convention, image_size)
    if isinstance(v, dict):
        if isinstance(v.get("describe"), str) and v["describe"].strip():
            return {"describe": v["describe"].strip()[:200]}
        for k in ("element", "element_id", "id", "index", "mark"):
            if k in v:
                try:
                    return {"element": int(v[k])}
                except (TypeError, ValueError):
                    raise ParseError(f"bad element id {v[k]!r}") from None
        if "x" in v and "y" in v:
            pt = [middle(v["x"]), middle(v["y"])]
            if convention == "norm1000_yx":
                pt = pt[::-1]  # keyed fields are unambiguous
            return _fraction(pt, convention, image_size)
        for k in ("coordinate", "coords", "point", "box", "bbox", "box_2d"):
            if k in v:
                return _target(v[k], convention, image_size)
        raise ParseError(f"cannot read target {v!r}")
    if isinstance(v, (list, tuple)):
        if len(v) == 1 and isinstance(v[0], int):
            return _target(v[0], convention, image_size)       # "[12]", the way the list of elements writes it
        return _fraction(list(v), convention, image_size)
    raise ParseError(f"cannot read target {v!r}")


def normalise(action: dict[str, Any], *, platform: str, convention: str = "none",
              image_size: tuple[int, int] | None = None) -> dict[str, Any]:
    """Apply aliases, platform translation and coordinate conversion, then validate against the spec."""
    if not isinstance(action, dict) or not action.get("action"):
        raise ParseError("missing \"action\"")
    a = dict(action)
    doc = spec.load_json("actions.json")
    name = str(a["action"]).strip().lower().replace(" ", "_").replace("-", "_")
    alias = doc["aliases"].get(name)
    if alias:
        name = alias["action"]
        for k, v in alias.get("set", {}).items():
            a.setdefault(k, v)
    name = doc["platform_translation"].get(platform, {}).get(name, name)
    if name not in doc["actions"]:
        raise ParseError(f"unknown action {name!r}; use one of: {', '.join(spec.platform_actions(platform))}")
    if platform not in doc["actions"][name]["platforms"]:
        raise ParseError(f"{name!r} is not available on {platform}; use one of: {', '.join(spec.platform_actions(platform))}")
    a["action"] = name

    # Flattened target forms: {"element": 3} / {"element_id": 3} / {"x":..,"y":..} / {"coordinate": [..]}
    if "target" not in a:
        for k in ("element", "element_id", "index", "mark"):
            if k in a:
                a["target"] = {"element": a.pop(k)}
                break
        else:
            if "x" in a and "y" in a:
                a["target"] = {"x": a.pop("x"), "y": a.pop("y")}
            elif isinstance(a.get("describe"), str):
                a["target"] = {"describe": a.pop("describe")}
            else:
                for k in ("coordinate", "point", "box", "start_box", "position"):
                    if k in a:
                        a["target"] = a.pop(k)
                        break
    if "start" in a and "from" not in a:
        a["from"] = a.pop("start")
    if "end" in a and "to" not in a:
        a["to"] = a.pop("end")
    for k in _TARGET_KEYS:
        if k in a and a[k] is not None:
            a[k] = _target(a[k], convention, image_size)
        elif k in a:
            del a[k]
    if name == "hotkey" and isinstance(a.get("keys"), str):
        a["keys"] = [p for p in re.split(r"[+\s]+", a["keys"].lower()) if p]
    if name == "hotkey" and "keys" in a:
        a["keys"] = [str(k).lower() for k in a["keys"]]
    if name in ("scroll", "swipe") and isinstance(a.get("direction"), str):
        a["direction"] = a["direction"].lower()
    if name == "done":
        if "summary" not in a:
            a["summary"] = a.pop("text", None) or a.pop("message", None) or ""
        a.setdefault("summary", "")
        a.setdefault("success", True)
    if name == "point":
        a.setdefault("label", a.pop("text", "") or a.get("reason", "") or "Here")
    if name == "note" and "text" not in a:
        a["text"] = a.pop("message", None) or a.pop("label", None) or a.get("reason", "") or ""
    if name == "note" and a.get("shape") not in (None, "circle", "arrow", "box", "underline"):
        a.pop("shape")
    if name == "tool":
        args = a.get("args", a.pop("arguments", a.pop("input", None)))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                raise ParseError("args must be a JSON object") from None
        a["args"] = {} if args is None else args
    if name == "ask_user" and "question" not in a and "text" in a:
        a["question"] = a.pop("text")
    if "risk" in a:
        risk = str(a["risk"] or "none").lower()
        a["risk"] = risk if risk in spec.load_json("schema/action.schema.json")["definitions"]["risk"]["enum"] else "other"
    for k in ("wait", "ms", "amount", "count"):
        if k in a and isinstance(a[k], float) and a[k].is_integer():
            a[k] = int(a[k])
    allowed = _allowed_fields(name)
    a = {k: v for k, v in a.items() if k in allowed}
    try:
        spec.validate("action", a)
    except spec.SpecError as e:
        raise ParseError(str(e)) from None
    return a


def _allowed_fields(name: str) -> set[str]:
    schema = spec.load_json("schema/action.schema.json")
    for clause in schema["allOf"]:
        if clause["if"]["properties"]["action"]["const"] == name:
            return set(clause["then"]["propertyNames"]["enum"])
    return {"action"}
