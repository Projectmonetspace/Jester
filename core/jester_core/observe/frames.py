"""Frame handling: change detection (difference hash) and downscale/compress before sending."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from PIL import Image, ImageChops


def dhash(img: Image.Image, size: int = 16) -> str:
    """Frame fingerprint (hex): a size*size difference hash (edges, layout) followed by an 8x8 average hash
    (brightness per region, which catches flat changes such as a page turning dark that edges miss).
    Robust to compression noise and cheap. The Android core computes the same thing."""
    gray = img.convert("L")
    small = gray.resize((size + 1, size), Image.Resampling.BILINEAR)
    px = small.load()
    bits = 0
    for y in range(size):
        for x in range(size):
            bits = (bits << 1) | (1 if px[x, y] > px[x + 1, y] else 0)
    tiny = gray.resize((8, 8), Image.Resampling.BILINEAR)
    tpx = tiny.load()
    vals = [tpx[x, y] for y in range(8) for x in range(8)]
    mean = sum(vals) / len(vals)
    for v in vals:
        bits = (bits << 1) | (1 if v > mean else 0)
    return f"{bits:0{(size * size + 64) // 4}x}"


def hamming(a: str, b: str) -> int:
    if not a or not b or len(a) != len(b):
        return 10**6
    return bin(int(a, 16) ^ int(b, 16)).count("1")


SMALL_CHANGE = 20  # pixels: a blinking cursor is 4, one typed letter 33, a file leaving a folder's window 50 or more


def small_change(a: Image.Image, b: Image.Image) -> bool:
    """Something small changed that the fingerprint can't see: compared at 320 pixels wide, in grey."""
    if a.size != b.size:
        return True
    size = (320, max(1, round(a.height * 320 / a.width)))
    x, y = (i.convert("L").resize(size, Image.Resampling.BOX) for i in (a, b))
    return sum(ImageChops.difference(x, y).histogram()[25:]) >= SMALL_CHANGE


class FrameGate:
    """Decides whether a frame differs enough from the last one sent to be worth sending again."""

    def __init__(self, threshold: int = 6) -> None:
        self.threshold = threshold
        self.last_hash = ""

    def check(self, img: Image.Image) -> tuple[bool, str]:
        h = dhash(img)
        changed = hamming(h, self.last_hash) > self.threshold
        return changed, h

    def mark_sent(self, h: str) -> None:
        self.last_hash = h

    def reset(self) -> None:
        self.last_hash = ""


@dataclass
class EncodedFrame:
    data: bytes
    mime: str
    width: int
    height: int

    @property
    def data_url(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.data).decode()}"

    @property
    def b64(self) -> str:
        return base64.b64encode(self.data).decode()


def encode(img: Image.Image, max_edge: int = 1280, fmt: str = "jpeg", quality: int = 70) -> EncodedFrame:
    """Downscale so the long edge is at most max_edge, then compress."""
    w, h = img.size
    scale = min(1.0, max_edge / max(w, h))
    if scale < 1.0:
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = io.BytesIO()
    fmt = fmt.lower()
    if fmt == "png":
        img.save(buf, "PNG", optimize=True)
        mime = "image/png"
    elif fmt == "webp":
        img.save(buf, "WEBP", quality=quality)
        mime = "image/webp"
    else:
        img.save(buf, "JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
    return EncodedFrame(buf.getvalue(), mime, img.size[0], img.size[1])
