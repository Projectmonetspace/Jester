"""uiautomator XML → Jester elements.

Mirrors the Android app's A11yTree (android/app/.../A11yTree.kt): the same roles, the same merged label for
unlabelled clickable containers, and the same rule for leaving out empty layout nodes, so a model sees the
same element list whether Jester runs on the phone or drives it over ADB.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from jester_core.datatypes import Element

_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
# The keyboard and the status bar are not part of the task.
_SKIP_PACKAGES = ("com.android.systemui",)


@dataclass
class Tree:
    elements: list[Element]
    app: str


def _flag(n: ET.Element, name: str) -> bool:
    return n.get(name) == "true"


def role(cls: str, editable: bool, clickable: bool, checkable: bool) -> str:
    c = cls.rsplit(".", 1)[-1]
    if editable or "EditText" in c or "AutoComplete" in c:
        return "text_field"
    if "Switch" in c or c == "ToggleButton":
        return "switch"
    if "CheckBox" in c or c == "CheckedTextView":
        return "checkbox"
    if "RadioButton" in c:
        return "radio"
    if "SeekBar" in c or "Slider" in c:
        return "slider"
    if "Spinner" in c:
        return "combo_box"
    if c == "ImageButton" or "FloatingActionButton" in c:
        return "image_button"
    if "Button" in c:
        return "button"
    if "Tab" in c and clickable:
        return "tab"
    if any(k in c for k in ("RecyclerView", "ListView", "ScrollView", "GridView")):
        return "list"
    if "WebView" in c:
        return "other"
    if "Image" in c:
        return "image_button" if clickable else "image"
    if "TextView" in c:
        return ("checkbox" if checkable else "button") if clickable else "text"
    if clickable:
        return "checkbox" if checkable else "button"
    return "other"


def _child_text(n: ET.Element, limit: int = 80) -> str:
    parts: list[str] = []

    def walk(c: ET.Element, depth: int) -> None:
        if depth > 4 or sum(len(p) for p in parts) > limit:
            return
        t = (c.get("text") or c.get("content-desc") or "").strip()
        if t:
            parts.append(t)
        for k in c:
            walk(k, depth + 1)

    for k in n:
        walk(k, 0)
    return " · ".join(parts)[:limit]


def parse(xml: str, max_nodes: int = 800) -> Tree:
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        raise ValueError("unexpected DTD in uiautomator output")
    root = ET.fromstring(xml)
    elements: list[Element] = []
    app = ""

    def visit(n: ET.Element, depth: int) -> None:
        nonlocal app
        if len(elements) >= max_nodes or depth > 60:
            return
        pkg = n.get("package", "")
        if n.tag == "node" and pkg not in _SKIP_PACKAGES:
            if not app and pkg:
                app = pkg
            el = _element(n, len(elements) + 1)
            if el is not None:
                elements.append(el)
        if pkg in _SKIP_PACKAGES and n.tag == "node":
            return
        for k in n:
            visit(k, depth + 1)

    visit(root, 0)
    return Tree(elements, app)


def _element(n: ET.Element, eid: int) -> Element | None:
    m = _BOUNDS.fullmatch(n.get("bounds", ""))
    if not m:
        return None
    x1, y1, x2, y2 = (int(v) for v in m.groups())
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    cls = n.get("class", "")
    text = n.get("text", "")
    desc = n.get("content-desc", "")
    hint = n.get("hint", "")
    checkable = _flag(n, "checkable")
    clickable = _flag(n, "clickable") or _flag(n, "long-clickable") or checkable
    editable = "EditText" in cls or "AutoComplete" in cls
    password = _flag(n, "password")
    # Only that there is something in it. An older phone gives the hint as the text and doesn't say so: then only dots count.
    filled = password and bool(text) and (text != hint if hint else not text.strip("•●∙·*"))
    r = role(cls, editable, clickable, checkable)
    if editable:
        # An empty field reports its hint as its text; don't present the hint as typed text.
        showing_hint = bool(hint) and text == hint
        name = hint or desc
        value = "" if password or showing_hint else text
        description = desc if desc != name else ""
    else:
        name = text or desc
        if not name and clickable:
            name = _child_text(n)
        value = ""
        description = desc if text and desc and desc != text else ""
    if not clickable and not editable and not name and not description and r in ("other", "list"):
        return None
    return Element(
        id=eid, role=r, bounds=(float(x1), float(y1), float(x2 - x1), float(y2 - y1)),
        name=name[:200], value=value[:200], description=description[:200],
        enabled=n.get("enabled", "true") == "true", focused=_flag(n, "focused"), editable=editable,
        clickable=clickable, checked=_flag(n, "checked") if checkable else None, password=password,
        filled=filled,
        selected=_flag(n, "selected"), native_id=n.get("resource-id", ""),
    )
