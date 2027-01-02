"""Linux accessibility over AT-SPI 2, spoken directly on D-Bus with jeepney (pure Python, MIT).

No PyGObject needed. Reads the active window of the focused application: tries the app's
Cache.GetItems (one call for the whole tree), else walks the tree, pruning hidden subtrees.
Wayland apps expose AT-SPI too, but coordinates may be window-relative there (documented).
"""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Any

from jester_core.secrets import hide_secrets

from . import Node, Snapshot, Timer

log = logging.getLogger(__name__)

ACC = "org.a11y.atspi.Accessible"
COMP = "org.a11y.atspi.Component"
TEXT = "org.a11y.atspi.Text"
VALUE = "org.a11y.atspi.Value"
TABLE = "org.a11y.atspi.Table"
PROPS = "org.freedesktop.DBus.Properties"
ROOT = "/org/a11y/atspi/accessible/root"
NULL = "/org/a11y/atspi/null"

# AtspiStateType bit numbers
S_ACTIVE, S_CHECKED, S_EDITABLE, S_ENABLED, S_FOCUSED = 1, 4, 7, 8, 12
S_SELECTED, S_SENSITIVE, S_SHOWING, S_VISIBLE, S_CHECKABLE = 23, 24, 25, 30, 41

# AtspiRole numbers → spec roles
ROLE = {
    7: "checkbox", 8: "checkbox", 11: "combo_box", 27: "image", 26: "image", 29: "text", 32: "list_item",
    35: "menu_item", 37: "tab", 40: "text_field", 43: "button", 44: "radio", 45: "radio", 51: "slider",
    52: "text_field", 56: "list_item", 60: "text", 61: "text_field", 62: "switch", 73: "text", 76: "text_field",
    79: "text_field", 83: "text", 88: "link", 91: "list_item", 116: "text", 129: "button", 33: "menu_item",
}
WINDOW_ROLES = {16, 23, 69, 28}  # dialog, frame, window, internal frame
PASSWORD_ROLE = 40
TOGGLE_ROLE = 62
TERMINAL_ROLE = 60
CELL = 56
MANY = {31, 55, 65, 66, 97}  # list, table, tree, tree table, spreadsheet: these can have millions of parts
MOST_CHILDREN = 1000


def _bits(states: Any) -> int:
    lo = states[0] if len(states) > 0 else 0
    hi = states[1] if len(states) > 1 else 0
    return lo | (hi << 32)


def _has(bits: int, n: int) -> bool:
    return bool(bits >> n & 1)


def in_front() -> tuple[str, str]:
    """(app, title) of the window in front, from the X window manager ("" on Wayland or without one)."""
    try:
        from Xlib import X
        from Xlib.display import Display
        d = Display()
        try:
            root = d.screen().root
            got = root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
            win = d.create_resource_object("window", int(got.value[0]))
            name = win.get_full_property(d.intern_atom("_NET_WM_NAME"), X.AnyPropertyType)
            title = name.value.decode("utf-8", "replace") if name is not None else str(win.get_wm_name() or "")
            return str((win.get_wm_class() or ("", ""))[1]), title
        finally:
            d.close()
    except Exception:
        return "", ""


def window_box() -> tuple[int, int, int, int] | None:
    """Where the window in front is on the screen (x, y, w, h), without the shadow some draw around themselves."""
    try:
        from Xlib import X
        from Xlib.display import Display
        d = Display()
        try:
            root = d.screen().root
            got = root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
            win = d.create_resource_object("window", int(got.value[0]))
            size, at = win.get_geometry(), root.translate_coords(win, 0, 0)
            edge = win.get_full_property(d.intern_atom("_GTK_FRAME_EXTENTS"), X.AnyPropertyType)
            left, right, top, bottom = list(edge.value)[:4] if edge is not None else (0, 0, 0, 0)
            return at.x + left, at.y + top, size.width - left - right, size.height - top - bottom
        finally:
            d.close()
    except Exception:
        return None


class AtspiBackend:
    name = "at-spi"
    _shift: tuple[int, int] | None = None      # where the window is, for an app that only knows places inside it

    def __init__(self) -> None:
        from jeepney import DBusAddress, new_method_call  # noqa: F401  (import check)
        self._conn: Any = None

    # ---------------------------------------------------------------- D-Bus

    def _connect(self) -> Any:
        if self._conn is not None:
            return self._conn
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection
        with open_dbus_connection(bus="SESSION") as sess:
            msg = new_method_call(DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.a11y.Bus"),
                                  "GetAddress")
            addr = sess.send_and_get_reply(msg, timeout=1.0).body[0]
        self._conn = open_dbus_connection(bus=addr)
        return self._conn

    def _call(self, bus: str, path: str, iface: str, method: str, sig: str | None = None,
              args: tuple = (), timeout: float = 0.5) -> Any:
        from jeepney import DBusAddress, MessageType, new_method_call
        msg = new_method_call(DBusAddress(path, bus_name=bus, interface=iface), method, sig, args)
        reply = self._connect().send_and_get_reply(msg, timeout=timeout)
        if reply.header.message_type == MessageType.error:
            raise RuntimeError(f"{iface}.{method}: {reply.body}")
        return reply.body

    def _many(self, asks: list[tuple[str, str, str, str, str | None, tuple]], timeout: float = 1.0) -> list[Any]:
        """Many questions at once: all are sent, then the answers are collected. Six times as fast as one after the other. None: an error."""
        from jeepney import DBusAddress, HeaderFields, MessageType, new_method_call
        conn, out = self._connect(), [None] * len(asks)
        for start in range(0, len(asks), 200):                      # so that neither side's buffer fills up
            waiting = {}
            for i, (bus, path, iface, method, sig, args) in enumerate(asks[start:start + 200], start):
                serial = next(conn.outgoing_serial)
                waiting[serial] = i
                conn.send(new_method_call(DBusAddress(path, bus_name=bus, interface=iface), method, sig, args), serial=serial)
            end = time.monotonic() + timeout
            while waiting:
                reply = conn.receive(timeout=max(0.01, end - time.monotonic()))
                i = waiting.pop(reply.header.fields.get(HeaderFields.reply_serial), None)
                if i is not None and reply.header.message_type != MessageType.error:
                    out[i] = reply.body
        return out

    def _prop(self, bus: str, path: str, iface: str, name: str) -> Any:
        body = self._call(bus, path, PROPS, "Get", "ss", (iface, name))
        v = body[0]
        return v[1] if isinstance(v, tuple) and len(v) == 2 else v

    def _children(self, ref: tuple[str, str]) -> list[tuple[str, str]]:
        return [tuple(c) for c in self._call(ref[0], ref[1], ACC, "GetChildren")[0]]

    def _state(self, ref: tuple[str, str]) -> int:
        return _bits(self._call(ref[0], ref[1], ACC, "GetState")[0])

    def _role(self, ref: tuple[str, str]) -> int:
        return int(self._call(ref[0], ref[1], ACC, "GetRole")[0])

    def _name(self, ref: tuple[str, str]) -> str:
        try:
            return str(self._prop(ref[0], ref[1], ACC, "Name") or "")
        except Exception:
            return ""

    def _extents(self, ref: tuple[str, str]) -> tuple[float, float, float, float] | None:
        try:
            if self._shift is None:
                x, y, w, h = self._call(ref[0], ref[1], COMP, "GetExtents", "u", (0,))[0]  # 0 = screen coords
                return float(x), float(y), float(w), float(h)
            x, y, w, h = self._call(ref[0], ref[1], COMP, "GetExtents", "u", (1,))[0]      # 1 = from the window's corner
            return float(x + self._shift[0]), float(y + self._shift[1]), float(w), float(h)
        except Exception:
            return None

    def _text(self, ref: tuple[str, str], end: int = 0) -> str:
        """Its first 400 characters, or its last `end`."""
        try:
            text = str(self._call(ref[0], ref[1], TEXT, "GetText", "ii", (0, -1))[0])
            return text.rstrip("\r\n")[-end:] if end else text[:400]
        except Exception:
            return ""

    def _has_text(self, ref: tuple[str, str]) -> bool:
        """For a password field: whether there is something in it. Its text is never asked for."""
        try:
            return int(self._prop(ref[0], ref[1], TEXT, "CharacterCount")) > 0
        except Exception:
            return False

    def _value(self, ref: tuple[str, str]) -> str:
        try:
            return f"{float(self._prop(ref[0], ref[1], VALUE, 'CurrentValue')):g}"
        except Exception:
            return ""

    # ---------------------------------------------------------------- snapshot

    def active_window(self) -> tuple[tuple[str, str], str, str] | None:
        """(window ref, app name, window title) of the active top-level window.

        A browser that was already in front when something first read it never says it is active, and one that was says so long after
        another program came to the front. So the window manager's word counts first, by the window's title. Some window managers
        (Xfce's) have an active window of their own, always and without a name: it counts only when nothing better is found."""
        title: str | None = None
        says: tuple[tuple[str, str], str, str] | None = None
        nameless: tuple[tuple[str, str], str, str] | None = None
        showing: list[tuple[tuple[str, str], tuple[str, str]]] = []
        for app in self._children(("org.a11y.atspi.Registry", ROOT)):
            if app[1] == NULL:
                continue
            try:
                wins = self._children(app)
            except Exception:
                continue
            for w in wins:
                try:
                    bits = self._state(w)
                    if _has(bits, S_ACTIVE):
                        found = w, self._name(app), self._name(w)
                        if found[2]:
                            if title is None:
                                title = in_front()[1]
                            if not title or found[2] == title:
                                return found
                            says = says or found
                        else:
                            nameless = nameless or found
                        continue
                    if _has(bits, S_SHOWING):
                        showing.append((app, w))
                except Exception:
                    continue
        if title is None and showing:
            title = in_front()[1]
        if title:
            for app, w in showing:
                try:
                    if self._name(w) == title:
                        return w, self._name(app), title
                except Exception:
                    continue
        return says or nameless

    def snapshot(self, max_nodes: int = 3000, budget_s: float = 0.8) -> Snapshot | None:
        timer = Timer(budget_s)
        try:
            found = self.active_window()
        except Exception as e:
            log.debug("AT-SPI unavailable: %s", e)
            self._conn = None
            return None
        if not found:
            app, title = in_front()     # an app without accessibility still has a name (a terminal, say)
            return Snapshot(app=app, title=title, ms=timer.ms)
        win, app, title = found
        self._shift = self._window_corner(win)
        nodes = self._from_cache(win, timer, max_nodes)
        if nodes is None:
            nodes = self._walk(win, timer, max_nodes)
        if any(n.shown is not None for n in nodes):      # a terminal's tab is often named after the command in it
            for n in nodes:
                n.name, n.description = hide_secrets(n.name), hide_secrets(n.description)
        return Snapshot(nodes, app, title, timer.ms)

    def _window_corner(self, win: tuple[str, str]) -> tuple[int, int] | None:
        """GTK 4 apps (GNOME's Calculator, Files, Settings…) don't know where they are on the screen: they say every part
        is at 0, 0, and clicks went beside the window. Then its place comes from the window manager."""
        self._shift = None
        said = self._extents(win)
        if said is None or said[:2] != (0.0, 0.0):
            return None
        box = window_box()
        if box is None or abs(box[2] - said[2]) > 4 or abs(box[3] - said[3]) > 4:
            return None
        return box[0], box[1]

    def _node(self, ref: tuple[str, str], role_n: int, bits: int, name: str, desc: str = "") -> Node | None:
        role = ROLE.get(role_n)
        if role is None:
            return None
        ext = self._extents(ref)
        if ext is None or ext[2] <= 0 or ext[3] <= 0:
            return None
        editable = _has(bits, S_EDITABLE) or role == "text_field"
        value, shown = "", None
        if role == "text_field" and role_n != PASSWORD_ROLE:
            value = self._text(ref)
        elif role_n == TERMINAL_ROLE:   # its last lines: the command that waits there is on the approval card
            text = self._text(ref, 8000)
            value, shown = text[-400:], hide_secrets(text)[-400:]     # hidden before it is cut: half a key can't be told
        elif role == "slider":
            value = self._value(ref)
        checked = None
        if role in ("checkbox", "radio", "switch") or _has(bits, S_CHECKABLE):
            checked = _has(bits, S_CHECKED)
        return Node(role=role, bounds=ext, name=name, value=value, description=desc,
                    enabled=_has(bits, S_ENABLED) and _has(bits, S_SENSITIVE), focused=_has(bits, S_FOCUSED),
                    editable=editable, checked=checked, password=role_n == PASSWORD_ROLE,
                    filled=role_n == PASSWORD_ROLE and self._has_text(ref),
                    selected=_has(bits, S_SELECTED), native_id=ref[1], shown=shown)

    def _walk(self, win: tuple[str, str], timer: Timer, max_nodes: int) -> list[Node]:
        out: list[Node] = []
        q: deque[tuple[tuple[str, str], int]] = deque()
        visited = 0
        try:
            q.append((win, self._state(win)))
        except Exception:
            return out
        while q and visited < max_nodes and not timer.over:
            ref, bits = q.popleft()
            visited += 1
            try:
                role_n = self._role(ref)
                if ROLE.get(role_n):
                    n = self._node(ref, role_n, bits, self._name(ref))
                    if n:
                        out.append(n)
                if role_n in MANY and int(self._prop(ref[0], ref[1], ACC, "ChildCount")) > MOST_CHILDREN:
                    out.extend(self._cells(ref, timer))
                    continue
                kids = self._children(ref)
                for kid, state in zip(kids, self._many([(*k, ACC, "GetState", None, ()) for k in kids]), strict=True):
                    now = _bits(state[0]) if state else 0
                    if _has(now, S_SHOWING) and _has(now, S_VISIBLE):        # else a hidden subtree: a closed menu, another tab
                        q.append((kid, now))
            except Exception:
                continue
        return out

    def _cells(self, table: tuple[str, str], timer: Timer) -> list[Node]:
        """What is written in the part of a huge table that you see. LibreOffice Calc's sheet has more cells than a number here can
        say, and asked for all of them, as for the parts of any other control, it makes that list and never answers again."""
        out: list[Node] = []
        box = self._extents(table)
        columns = int(self._prop(table[0], table[1], TABLE, "NColumns"))
        if box is None or columns < 1:
            return out

        def at(x: float, y: float) -> tuple[int, int]:
            cell = self._call(table[0], table[1], COMP, "GetAccessibleAtPoint", "iiu", (int(x), int(y), 0))[0]
            if cell[1] == NULL or self._role(tuple(cell)) != CELL:
                raise LookupError
            return divmod(int(self._call(cell[0], cell[1], ACC, "GetIndexInParent")[0]), columns)

        def corner(x: float, y: float, step: int) -> tuple[int, int]:
            for off in (4, 30, 60):                 # its headings lie along the edge
                try:
                    return at(x + step * off, y + step * off)
                except (LookupError, RuntimeError):
                    continue
            raise LookupError
        try:
            (top, left), (bottom, right) = corner(box[0], box[1], 1), corner(box[0] + box[2], box[1] + box[3], -1)
        except LookupError:
            return out
        got = self._many([(*table, TABLE, "GetAccessibleAt", "ii", (row, column)) for row in range(top, bottom + 1) for column in range(left, right + 1)])
        cells = [tuple(x[0]) for x in got if x and x[0][1] != NULL]
        texts = self._many([(*c, TEXT, "GetText", "ii", (0, -1)) for c in cells])
        states = self._many([(*c, ACC, "GetState", None, ()) for c in cells])
        for cell, said, state in zip(cells, texts, states, strict=True):
            if timer.over:
                break
            text, focused = str(said[0]).rstrip("\r\n")[:400] if said else "", bool(state) and _has(_bits(state[0]), S_FOCUSED)
            if text or focused:
                where = self._extents(cell)
                if where is not None and where[2] > 0 and where[3] > 0:
                    out.append(Node(role="list_item", bounds=where, name=self._name(cell), value=text, focused=focused, native_id=cell[1]))
        return out

    def _from_cache(self, win: tuple[str, str], timer: Timer, max_nodes: int) -> list[Node] | None:
        try:
            items = self._call(win[0], "/org/a11y/atspi/cache", "org.a11y.atspi.Cache", "GetItems", timeout=1.0)[0]
        except Exception:
            return None
        if not items:
            return None
        parent: dict[tuple[str, str], tuple[str, str]] = {}
        info: dict[tuple[str, str], tuple[int, int, str, str]] = {}
        for it in items:
            try:
                ref, par = tuple(it[0]), tuple(it[2])
                name, role_n, desc, states = it[-4], it[-3], it[-2], it[-1]
            except Exception:
                return None
            parent[ref] = par
            info[ref] = (int(role_n), _bits(states), str(name), str(desc))

        def under_window(ref: tuple[str, str]) -> bool:
            seen = 0
            while ref in parent and seen < 200:
                if ref == win:
                    return True
                ref = parent[ref]
                seen += 1
            return ref == win

        out: list[Node] = []
        for ref, (role_n, bits, name, desc) in info.items():
            if len(out) >= max_nodes or timer.over:
                break
            if ref == win or role_n not in ROLE or not (_has(bits, S_SHOWING) and _has(bits, S_VISIBLE)):
                continue
            if not under_window(ref):
                continue
            n = self._node(ref, role_n, bits, name, desc)
            if n:
                out.append(n)
        return out
