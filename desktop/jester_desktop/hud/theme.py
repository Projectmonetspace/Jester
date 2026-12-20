"""Jester's own look: a dark or light frosted surface, one colour per state and
three 'juggling ball' brand colours (cyan, rose, gold)."""
from __future__ import annotations

from dataclasses import dataclass

STATE_COLORS: dict[str, str] = {
    "hidden": "#94A3B8",
    "listening": "#22D3EE",
    "thinking": "#A78BFA",
    "acting": "#60A5FA",
    "pointing": "#F472B6",
    "approval": "#F59E0B",
    "paused": "#94A3B8",
    "done": "#22C55E",
    "ready": "#22D3EE",
    "error": "#EF4444",
}

BALLS = ("#22D3EE", "#F472B6", "#FBBF24")  # the juggler's three balls: Jester's mark

FONT_FAMILIES = ["Inter", "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", ".AppleSystemUIFont",
                 "Cantarell", "Ubuntu", "Noto Sans", "DejaVu Sans"]


@dataclass(frozen=True)
class Theme:
    dark: bool
    surface: tuple[int, int, int, int]       # pill and panel fill (RGBA) over the frosted backdrop
    surface_hi: tuple[int, int, int, int]    # top highlight of the glass
    border: tuple[int, int, int, int]
    text: str
    text_dim: str
    chip: tuple[int, int, int, int]          # button background
    chip_hover: tuple[int, int, int, int]
    shadow: tuple[int, int, int, int]
    field: tuple[int, int, int, int]         # steering box
    frost_tint: tuple[int, int, int, int]    # laid over the blurred backdrop


DARK = Theme(
    dark=True,
    surface=(18, 18, 26, 168),
    surface_hi=(255, 255, 255, 22),
    border=(255, 255, 255, 34),
    text="#F4F4F6",
    text_dim="#A3A3B2",
    chip=(255, 255, 255, 22),
    chip_hover=(255, 255, 255, 40),
    shadow=(0, 0, 0, 70),
    field=(255, 255, 255, 16),
    frost_tint=(14, 14, 22, 120),
)

LIGHT = Theme(
    dark=False,
    surface=(252, 252, 255, 176),
    surface_hi=(255, 255, 255, 120),
    border=(15, 15, 40, 26),
    text="#14141C",
    text_dim="#5B5B6B",
    chip=(20, 20, 40, 16),
    chip_hover=(20, 20, 40, 30),
    shadow=(20, 20, 40, 46),
    field=(20, 20, 40, 10),
    frost_tint=(250, 250, 255, 120),
)


def theme(dark: bool) -> Theme:
    return DARK if dark else LIGHT
