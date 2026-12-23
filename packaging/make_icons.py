"""Draw Jester's icon (three silver balls on a near-black tile) for the packaged app and the browser extension."""
import runpy
import sys
from pathlib import Path

from PIL import Image, ImageDraw

DESKTOP = Path(__file__).resolve().parents[1] / "desktop" / "jester_desktop"
T = runpy.run_path(str(DESKTOP / "hud" / "theme.py"))        # the one place colours are set


def tile(size: int) -> Image.Image:
    """The same drawing as look.app_icon()."""
    s = size * 8 if size < 64 else size * 4                  # draw large, then downsample for smooth edges
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    edge = max(1.0, size / 64) * s / size
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.225), fill="#2f2f2f")
    d.rounded_rectangle((edge, edge, s - 1 - edge, s - 1 - edge), radius=int(s * 0.225 - edge), fill=T["BG"])
    g = s * (0.62 if size > 24 else 0.76)
    k, x0, y0, r = g / 24, (s - g) / 2, (s - g) / 2 + s * 0.01, T["BALL_R"] * g / 24
    for (x, y), color in zip(T["BALL_AT"], T["BALLS"], strict=True):
        d.ellipse((x0 + x * k - r, y0 + y * k - r, x0 + x * k + r, y0 + y * k + r), fill=color)
    return im.resize((size, size), Image.LANCZOS)


def main(out: str) -> None:
    o = Path(out)
    o.mkdir(parents=True, exist_ok=True)
    big = tile(1024)
    big.save(o / "jester.png")
    big.resize((512, 512), Image.LANCZOS).save(o / "jester-512.png")
    sizes = (256, 128, 64, 48, 32, 24, 16)
    first, *rest = [tile(n) for n in sizes]
    first.save(o / "jester.ico", sizes=[(n, n) for n in sizes], append_images=rest)
    big.save(o / "jester.icns")


if __name__ == "__main__":
    if sys.argv[1:] == ["--extension"]:
        for n in (16, 48, 128):
            tile(n).save(DESKTOP / "extension" / f"icon{n}.png")
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else "build/icons")
