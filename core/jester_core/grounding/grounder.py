"""Pixel grounding: ask a vision model where a described element is, in that model's own coordinate convention.

Used only when the accessibility tree has no usable target (canvas apps, games, custom-drawn UI). The planner
gives {"describe": "..."}; this turns it into {"x": fx, "y": fy} (0..1 of the screen) before the safety gate.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .. import spec
from ..config import ModelInfo
from ..prompts import PLATFORM_NAMES, fill
from .coords import middle, to_fraction
from .parse import _THINK, ParseError

_FORMATS = {
    "norm1000": 'Reply with JSON only: {"x": X, "y": Y} for the centre of the element, where X and Y are '
                'integers from 0 to 1000 (0,0 is the top-left corner, 1000,1000 the bottom-right).',
    "norm1000_yx": 'Reply with JSON only: {"box_2d": [ymin, xmin, ymax, xmax]} around the element, '
                   'normalised to 0-1000.',
    "norm1": 'Reply with JSON only: {"x": X, "y": Y} for the centre of the element, as fractions from 0 to 1 '
             'of the image width and height.',
    "pixels_sent": 'Reply with JSON only: {"x": X, "y": Y} for the centre of the element, in pixels of this '
                   '{{w}}x{{h}} image.',
    "pixels_qwen_resized": 'Reply with JSON only: {"x": X, "y": Y} for the centre of the element, in pixels of '
                           'the image as you see it.',
}
_FORMATS["none"] = _FORMATS["norm1"]


def grounder_prompt(description: str, info: ModelInfo, platform: str, image_size: tuple[int, int]) -> str:
    if info.prompt_style == "uitars":
        # UI-TARS grounding prompt: it answers with a point in its trained format.
        return ("Output only the coordinate of one point in your response. "
                f"What element matches the following task: {description}")
    fmt = _FORMATS.get(info.coords, _FORMATS["norm1"])
    fmt = fmt.replace("{{w}}", str(image_size[0])).replace("{{h}}", str(image_size[1]))
    return fill(spec.load_text("prompts/grounder.md"),
                {"platform_name": PLATFORM_NAMES.get(platform, platform), "description": description,
                 "format": fmt}).strip()


def parse_point(text: str, convention: str, image_size: tuple[int, int]) -> tuple[float, float] | None:
    """(fx, fy) in 0..1, or None when the model says the element is not there. Raises ParseError."""
    raw = _THINK.sub("", text or "").strip()
    if not raw:
        raise ParseError("empty grounder reply")
    decoder = json.JSONDecoder()
    for i, ch in enumerate(raw):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(raw, i)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("found") is False:
            return None
        pt = _point_from(obj, convention)
        if pt is not None:
            return to_fraction(pt, _conv_for(obj, convention), image_size)
    # Plain text such as "(512, 300)" or click(start_box='(512,300)'): first box or point.
    nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", raw)]
    if len(nums) >= 4 and ("box" in raw.lower() or convention == "norm1000_yx"):
        return to_fraction(nums[:4], convention, image_size)
    if len(nums) >= 2:
        return to_fraction(nums[:2], convention, image_size)
    raise ParseError(f"no coordinates in grounder reply: {raw[:80]!r}")



def _point_from(obj: dict[str, Any], convention: str) -> list[float] | None:
    if "x" in obj and "y" in obj:
        try:
            return [float(middle(obj["x"])), float(middle(obj["y"]))]  # type: ignore[arg-type]
        except (TypeError, ValueError):     # the numbers in it could mean anything: better none than a wrong place
            raise ParseError(f"cannot read the coordinates in {obj!r}"[:120]) from None
    for k in ("box_2d", "point_2d", "bbox", "box", "point", "coordinate", "coords"):
        v = obj.get(k)
        if isinstance(v, (list, tuple)) and len(v) in (2, 4):
            try:
                return [float(n) for n in v]
            except (TypeError, ValueError):
                return None
    return None


def _conv_for(obj: dict[str, Any], convention: str) -> str:
    """Keyed x/y fields are unambiguous; Gemini-style box_2d / point_2d are [y, x]."""
    if "x" in obj and "y" in obj:
        return "norm1000" if convention == "norm1000_yx" else convention
    if any(k in obj for k in ("box_2d", "point_2d")):
        return "norm1000_yx"
    return convention
