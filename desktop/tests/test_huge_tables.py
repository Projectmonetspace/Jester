"""LibreOffice Calc's sheet on Linux: asked for all its cells it never answers again, and a person's window stands still."""
import pytest

pytest.importorskip("jeepney")
from jester_desktop.a11y import Timer, atspi  # noqa: E402

COLUMNS, WIDE, HIGH = 16384, 80, 20
WRITTEN = {(0, 0): "Hello", (1, 0): "42", (3, 2): "828", (900, 0): "far below"}
SEEN = (1 << atspi.S_SHOWING) | (1 << atspi.S_VISIBLE)


class Sheet(atspi.AtspiBackend):
    """Window > table. Its headings lie along the edge, as in the real one."""

    def __init__(self, count):
        self.count, self.asked = count, []

    def _many(self, asks, timeout=1.0):
        return [self._call(*a) for a in asks]

    def _call(self, bus, path, iface, method, sig=None, args=(), timeout=0.5):
        self.asked.append((path, method))
        cell = tuple(map(int, path.split(",")[1:])) if path.startswith("cell") else None
        if method == "GetState":
            bits = SEEN | (1 << atspi.S_FOCUSED if cell == (4, 0) else 0)
            return [(bits & 0xFFFFFFFF, bits >> 32)]
        if method == "GetRole":
            return [{"window": 23, "table": 55}.get(path, 56 if cell else 26)]
        if method == "GetChildren":
            assert path != "table" or self.count < 1000, "asked for every cell"
            return [[("app", "table")] if path == "window" else [("app", "cell,0,0")] if path == "table" else []]
        if method == "GetExtents":
            return [(100, 100, 400, 200) if cell is None else (130 + cell[1] * WIDE, 120 + cell[0] * HIGH, WIDE, HIGH)]
        if method == "GetAccessibleAtPoint":
            x, y = args[0] - 130, args[1] - 120
            return [("app", f"cell,{y // HIGH},{x // WIDE}" if x >= 0 and y >= 0 else "heading")]
        if method == "GetAccessibleAt":
            return [("app", "cell,{},{}".format(*args))]
        if method == "GetIndexInParent":
            return [cell[0] * COLUMNS + cell[1]]
        if method == "GetText":
            return [WRITTEN.get(cell, "")]
        name = args[1]
        return [("x", {"Name": f"{chr(65 + cell[1])}{cell[0] + 1}" if cell else path, "ChildCount": self.count, "NColumns": COLUMNS}[name])]


def test_only_what_is_written_in_the_part_you_see_is_read():
    b = Sheet(2147483647)
    got = b._walk(("app", "window"), Timer(5), 3000)
    assert [(n.name, n.value) for n in got] == [("A1", "Hello"), ("A2", "42"), ("C4", "828"), ("A5", "")]       # and the cell you are in
    assert got[2].bounds == (290, 180, 80, 20) and got[3].focused and len(b.asked) < 400


def test_a_small_table_is_read_as_before():
    b = Sheet(40)
    b._walk(("app", "window"), Timer(5), 3000)
    assert ("table", "GetChildren") in b.asked and ("table", "GetAccessibleAtPoint") not in b.asked
