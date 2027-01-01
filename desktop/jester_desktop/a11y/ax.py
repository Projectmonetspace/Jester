"""macOS accessibility through the AX API (pyobjc, MIT; already a pynput dependency on macOS).

Needs the Accessibility permission (System Settings → Privacy & Security → Accessibility), the
same one input control needs. Positions are global points, the space mss and pynput use.
"""
from __future__ import annotations

import logging
from collections import deque
from typing import Any

from . import Node, Snapshot, Timer

log = logging.getLogger(__name__)

ROLE = {
    "AXButton": "button", "AXMenuButton": "button", "AXLink": "link", "AXTextField": "text_field",
    "AXTextArea": "text_field", "AXComboBox": "combo_box", "AXPopUpButton": "combo_box",
    "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXMenuItem": "menu_item",
    "AXMenuBarItem": "menu_item", "AXRow": "list_item", "AXCell": "list_item", "AXImage": "image",
    "AXStaticText": "text", "AXHeading": "text", "AXSlider": "slider", "AXIncrementor": "slider",
    "AXDisclosureTriangle": "button", "AXTab": "tab",
}
ATTRS = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXHelp", "AXEnabled", "AXFocused",
         "AXPosition", "AXSize", "AXSelected", "AXChildren", "AXIdentifier"]


def trusted() -> bool:
    try:
        from ApplicationServices import AXIsProcessTrusted
        return bool(AXIsProcessTrusted())
    except Exception:
        return False


def front_app() -> Any:
    """The program that has the keyboard, as NSRunningApplication. NSWorkspace hears of a change only through Jester's main loop and can
    name the one before; the accessibility API asks the system itself."""
    from AppKit import NSWorkspace
    try:
        import ApplicationServices as AS
        from AppKit import NSRunningApplication
        err, app = AS.AXUIElementCopyAttributeValue(AS.AXUIElementCreateSystemWide(), "AXFocusedApplication", None)
        if not err and app is not None:
            err, pid = AS.AXUIElementGetPid(app, None)
            if not err and (got := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)) is not None:
                return got
    except Exception:
        log.debug("couldn't ask which program has the keyboard", exc_info=True)
    return NSWorkspace.sharedWorkspace().frontmostApplication()


def _told(v: Any) -> Any:
    """An attribute that a control doesn't have comes back as an error wrapped as a value, which is no name and not "yes"."""
    return None if v is not None and not isinstance(v, (str, int, float)) and repr(v).startswith("<AXValue") else v


class AxBackend:
    name = "ax"

    def __init__(self) -> None:
        import ApplicationServices  # noqa: F401

    def snapshot(self, max_nodes: int = 3000, budget_s: float = 0.8) -> Snapshot | None:
        timer = Timer(budget_s)
        try:
            import ApplicationServices as AS
        except Exception:
            return None
        if not trusted():
            log.warning("macOS Accessibility permission is off; Jester will use screenshots only")
            return None
        front = front_app()
        if front is None:
            return Snapshot(ms=timer.ms)
        app_name = str(front.localizedName() or "")
        app = AS.AXUIElementCreateApplication(front.processIdentifier())
        err, win = AS.AXUIElementCopyAttributeValue(app, "AXFocusedWindow", None)
        if err or win is None:
            return Snapshot(app=app_name, ms=timer.ms)
        _e, title = AS.AXUIElementCopyAttributeValue(win, "AXTitle", None)
        nodes: list[Node] = []
        q: deque[Any] = deque([win])
        visited = 0
        while q and visited < max_nodes and not timer.over:
            el = q.popleft()
            visited += 1
            err, vals = AS.AXUIElementCopyMultipleAttributeValues(el, ATTRS, 0, None)
            if err or vals is None:
                continue
            a = dict(zip(ATTRS, vals, strict=False))  # a missing attribute comes back as an AXError value
            try:
                q.extend(list(a.get("AXChildren") or []))
            except TypeError:
                pass
            n = self._node(AS, a)
            if n:
                nodes.append(n)
        return Snapshot(nodes, app_name, str(title or ""), timer.ms)

    def _node(self, AS: Any, a: dict[str, Any]) -> Node | None:
        a = {k: v if k in ("AXPosition", "AXSize", "AXChildren") else _told(v) for k, v in a.items()}
        role_ax = str(a.get("AXRole") or "")
        sub = str(a.get("AXSubrole") or "")
        role = ROLE.get(role_ax)
        if role == "checkbox" and sub == "AXSwitch":
            role = "switch"
        if role == "radio" and sub == "AXTabButton":
            role = "tab"
        if role is None:
            return None
        pos, size = a.get("AXPosition"), a.get("AXSize")
        try:
            _ok, p = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
            _ok, s = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
            bounds = (float(p.x), float(p.y), float(s.width), float(s.height))
        except Exception:
            return None
        if bounds[2] <= 0 or bounds[3] <= 0:
            return None
        password = sub == "AXSecureTextField"
        raw = a.get("AXValue")
        checked = None
        value = ""
        if role in ("checkbox", "radio", "switch"):
            checked = bool(raw) if isinstance(raw, (int, bool)) else None
        elif not password and isinstance(raw, (str, int, float)):
            value = str(raw)
        name = str(a.get("AXTitle") or "") or (value if role == "text" else "")
        return Node(role=role, bounds=bounds, name=name, value="" if role == "text" else value,
                    description=str(a.get("AXDescription") or a.get("AXHelp") or ""),
                    enabled=a.get("AXEnabled") is None or bool(a["AXEnabled"]), focused=bool(a.get("AXFocused")),
                    editable=role == "text_field", checked=checked, password=password,
                    filled=password and isinstance(raw, str) and bool(raw),      # dots, or nothing: never read further
                    selected=bool(a.get("AXSelected")), native_id=str(a.get("AXIdentifier") or ""))
