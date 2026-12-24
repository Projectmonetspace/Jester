"""Every colour, size and font Jester draws with. This is the one place they are set.

The look is Project Monet's: near-black, white and silver. Colour only ever means a status (needs approval, done, error),
and always comes with an icon or words. The browser extension (extension/popup.css) and the phone app (Theme.kt) hold the
same values; test_theme.py checks that they stay the same.
"""
from __future__ import annotations

BG = "#050505"
SURFACE = "#111112"          # cards, fields, the pill
SELECTED = "#191919"         # what is chosen: with a white border and a tick
CHIP = "#232325"             # buttons on the pill
HOVER = "#2b2b2e"

TEXT = "#fafafa"
SUPPORT = "#a7a6a6"          # supporting text
NAV = "#b6b5b5"              # navigation, and buttons at rest
MUTED = "#8b8a8a"            # hints in empty fields
WHITE = "#ffffff"

LINE = (250, 250, 250, 26)       # hairlines between things
BORDER = (250, 250, 250, 46)     # around fields, buttons and the pill

OK = "#a1d0b5"
WARN = "#e6c07a"
BAD = "#fda9a5"

SILVER = (WHITE, "#b6b5b5")      # the orb, from its light side to its dark one
BALLS = ("#fafafa", "#d4d4d4", "#a7a6a6")            # the juggler's three balls: Jester's own mark
BALLS_ON_LIGHT = ("#171717", "#404040", "#6b6b6b")
# where they sit in a 24 x 24 box: (x, y), and their radius
BALL_AT = ((12.0, 6.2), (5.4, 16.8), (18.6, 16.8))
BALL_R = 4.2

# Working, thinking, listening and pointing look different by what is drawn on the orb and how it moves, not by colour.
STATE_COLORS: dict[str, str] = {
    "hidden": NAV, "listening": NAV, "thinking": NAV, "acting": NAV, "pointing": NAV, "ready": NAV,
    "approval": WARN,
    "paused": MUTED,
    "done": OK,
    "error": BAD,
}

FONT = "Manrope"                 # bundled: assets/Manrope.ttf
FONT_FAMILIES = [FONT, "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", ".AppleSystemUIFont",
                 "Cantarell", "Ubuntu", "Noto Sans", "DejaVu Sans"]

EASE = (0.22, 1.0, 0.36, 1.0)    # the one easing curve
TARGET = 40                      # px: the smallest thing you are asked to click


def css(c: tuple[int, int, int, int]) -> str:
    return f"rgba({c[0]}, {c[1]}, {c[2]}, {c[3] / 255:.3f})"
