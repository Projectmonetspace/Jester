"""Coordinate conventions: turn whatever a model emits into 0..1 screen fractions.

Conventions (see spec/models/catalog.json "coord_conventions"):
  none                - set-of-marks ids only; raw coordinates are treated as norm1 if <= 1
  norm1               - x, y in 0..1
  norm1000            - x, y in 0..1000 (Qwen3-VL, GUI-Owl, AutoGLM, UI-TARS v1)
  norm1000_yx         - [y, x] / [ymin, xmin, ymax, xmax] in 0..1000 (Gemini)
  pixels_sent         - absolute pixels of the image sent (Claude)
  pixels_qwen_resized - absolute pixels of the Qwen smart-resized image (Qwen2.5-VL, UI-TARS-1.5)
"""

from __future__ import annotations

import math

# smart_resize constants published in bytedance/UI-TARS README_coordinates.md (Apache-2.0).
IMAGE_FACTOR = 28
MIN_PIXELS = 100 * 28 * 28
MAX_PIXELS = 16384 * 28 * 28
MAX_RATIO = 200

CONVENTIONS = ("none", "norm1", "norm1000", "norm1000_yx", "pixels_sent", "pixels_qwen_resized")


def smart_resize(height: int, width: int, factor: int = IMAGE_FACTOR,
                 min_pixels: int = MIN_PIXELS, max_pixels: int = MAX_PIXELS) -> tuple[int, int]:
    """Size (h, w) the Qwen-VL preprocessor resizes an image to. Same maths as the UI-TARS reference."""
    if max(height, width) / min(height, width) > MAX_RATIO:
        raise ValueError(f"aspect ratio over {MAX_RATIO}")
    h_bar = max(factor, round(height / factor) * factor)
    w_bar = max(factor, round(width / factor) * factor)
    if h_bar * w_bar > max_pixels:
        beta = math.sqrt((height * width) / max_pixels)
        h_bar = math.floor(height / beta / factor) * factor
        w_bar = math.floor(width / beta / factor) * factor
    elif h_bar * w_bar < min_pixels:
        beta = math.sqrt(min_pixels / (height * width))
        h_bar = math.ceil(height * beta / factor) * factor
        w_bar = math.ceil(width * beta / factor) * factor
    return h_bar, w_bar


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, v))


def middle(v: object) -> object:
    """Some models give each axis as a range, {"x": [658, 659], "y": [530, 531]}: its middle. Else `v` as it is."""
    if isinstance(v, (list, tuple)) and len(v) in (1, 2) and all(type(n) in (int, float) for n in v):
        return sum(v) / len(v)
    return v


def to_fraction(values: list[float] | tuple[float, ...], convention: str,
                image_size: tuple[int, int] | None = None) -> tuple[float, float]:
    """Convert a point [x, y] (or a box [x1, y1, x2, y2]) to (fx, fy) in 0..1.

    For norm1000_yx the order is [y, x] / [ymin, xmin, ymax, xmax].
    image_size is (width, height) of the image the model saw; needed for pixel conventions.
    """
    vals = [float(v) for v in values]
    if len(vals) == 4:
        a, b, c, d = vals
        vals = [(a + c) / 2, (b + d) / 2]
    if len(vals) != 2:
        raise ValueError(f"expected 2 or 4 numbers, got {len(values)}")
    p, q = vals
    if convention == "norm1000_yx":
        return _clamp(q / 1000), _clamp(p / 1000)
    x, y = p, q
    if convention in ("none", "norm1"):
        if x <= 1 and y <= 1:
            return _clamp(x), _clamp(y)
        # The model was asked for fractions but sent bigger numbers. Most models that do this
        # use 0..1000; anything larger can only be pixels of the image it saw.
        if x <= 1000 and y <= 1000:
            return _clamp(x / 1000), _clamp(y / 1000)
        convention = "pixels_sent"
    if convention == "norm1000":
        return _clamp(x / 1000), _clamp(y / 1000)
    if image_size is None:
        raise ValueError(f"{convention} needs the image size")
    w, h = image_size
    if convention == "pixels_sent":
        return _clamp(x / w), _clamp(y / h)
    if convention == "pixels_qwen_resized":
        rh, rw = smart_resize(h, w)
        return _clamp(x / rw), _clamp(y / rh)
    raise ValueError(f"unknown coordinate convention {convention!r}")


def to_pixels(fx: float, fy: float, screen: tuple[int, int]) -> tuple[int, int]:
    """Fractions to integer screen pixels, kept inside the screen."""
    w, h = screen
    return min(w - 1, max(0, round(fx * w))), min(h - 1, max(0, round(fy * h)))
