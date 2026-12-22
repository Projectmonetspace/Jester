"""Render Jester's icon (three juggled balls on a dark tile) to PNG, ICO and ICNS for the packaged app."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BALLS = ("#22D3EE", "#F472B6", "#FBBF24")


def tile(size: int) -> Image.Image:
    s = size * 4  # draw large, then downsample for smooth edges
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=(22, 22, 32, 255))
    r = s * 0.13
    for (cx, cy), color in zip(((0.30, 0.62), (0.50, 0.34), (0.70, 0.62)), BALLS):
        d.ellipse((cx * s - r, cy * s - r, cx * s + r, cy * s + r), fill=color)
    return im.resize((size, size), Image.LANCZOS)


def main(out: str) -> None:
    o = Path(out)
    o.mkdir(parents=True, exist_ok=True)
    big = tile(1024)
    big.save(o / "jester.png")
    big.resize((512, 512), Image.LANCZOS).save(o / "jester-512.png")
    big.save(o / "jester.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(o / "jester.icns")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/icons")
