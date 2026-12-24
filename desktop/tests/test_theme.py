"""The look is set in hud/theme.py; the browser extension and the phone app hold the same values, and all of it can be read."""
import re
from pathlib import Path

import pytest
from jester_desktop.hud import theme as t

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "desktop/jester_desktop/extension/popup.css").read_text(encoding="utf-8")
APP = ROOT / "android/app/src/main"
KT = (APP / "kotlin/dev/jester/app/Theme.kt").read_text(encoding="utf-8")


def light(color: str) -> float:
    c = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("name", ["BG", "SURFACE", "TEXT", "SUPPORT", "NAV", "MUTED", "WHITE", "OK", "WARN", "BAD"])
def test_the_extension_and_the_phone_hold_the_same_values(name):
    want = getattr(t, name)
    assert re.search(rf"--{name.lower()}: (#\w{{6}});", CSS)[1] == want
    assert "#" + re.search(rf"val {name.lower()} = Color\(0xFF(\w{{6}})\)", KT)[1].lower() == want


def test_hairlines_marks_and_the_rest_match_too():
    for name in ("SELECTED", "CHIP"):
        assert "#" + re.search(rf"val {name.lower()} = Color\(0xFF(\w{{6}})\)", KT)[1].lower() == getattr(t, name)
    for name in ("LINE", "BORDER"):
        c = getattr(t, name)
        assert f"val {name.lower()} = Color({c[0]}, {c[1]}, {c[2]}, {c[3]})" in KT
        alpha = float(re.search(rf"--{name.lower()}: rgba\(250, 250, 250, ([.\d]+)\)", CSS)[1])
        assert abs(alpha - c[3] / 255) < 0.002
    balls = re.search(r"val balls = listOf\((.*)\)", KT)[1]
    assert tuple("#" + x.lower() for x in re.findall(r"0xFF(\w{6})", balls)) == t.BALLS
    html = (ROOT / "desktop/jester_desktop/extension/popup.html").read_text(encoding="utf-8")
    assert tuple(re.findall(r'<circle[^>]*fill="(#\w+)"', html)) == t.BALLS
    icon = (APP / "res/drawable/ic_launcher_foreground.xml").read_text(encoding="utf-8")
    assert tuple(x.lower() for x in re.findall(r'fillColor="(#\w+)"', icon)) == t.BALLS


def test_text_can_be_read_everywhere():
    for text in (t.TEXT, t.SUPPORT, t.NAV, t.MUTED, t.OK, t.WARN, t.BAD):
        for behind in (t.BG, t.SURFACE, t.SELECTED):
            assert contrast(text, behind) >= 4.5, (text, behind)
    assert contrast(t.TEXT, t.CHIP) >= 4.5 and contrast(t.TEXT, t.HOVER) >= 4.5
    for fill in (t.WHITE, t.OK, t.WARN, t.BAD, t.MUTED, *t.SILVER):       # dark words and signs on light shapes
        assert contrast(t.BG, fill) >= 4.5, fill


def test_no_colour_is_set_anywhere_else():
    """Greys, white and the three status colours only: no purple, blue, cyan, pink or gold left behind."""
    def coloured(h: str) -> bool:
        v = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
        return max(v) - min(v) > 12
    allowed = {t.OK[1:], t.WARN[1:], t.BAD[1:]}
    files = [*(ROOT / "desktop/jester_desktop").rglob("*.py"), *(ROOT / "desktop/jester_desktop/extension").glob("popup.*"),
             *(APP / "kotlin").rglob("*.kt"), *(APP / "res").rglob("*.xml"), ROOT / "packaging/make_icons.py"]
    found = {(f.name, m) for f in files if f.name != "demo.py"
             for m in re.findall(r"(?:#|0xFF)([0-9a-fA-F]{6})\b", f.read_text(encoding="utf-8")) if coloured(m) and m.lower() not in allowed}
    assert not found


def test_the_mark_is_the_file_it_was():
    desktop = ROOT / "desktop/jester_desktop/assets/project-monet-mark-white.png"
    phone = APP / "res/drawable-nodpi/project_monet_mark_white.png"
    assert desktop.read_bytes() == phone.read_bytes()
