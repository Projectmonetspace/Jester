"""Make Jester's font files from the variable Manrope in packaging/fonts.

Qt draws a variable font at its lightest weight whatever weight is asked for, so the desktop app gets one file per
weight. The browser extension and the Android app read the variable font itself.

Run: uv run --no-project --with "fonttools[woff]" python packaging/make_fonts.py
"""
import shutil
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "packaging/fonts/Manrope.ttf"
DESKTOP = ROOT / "desktop/jester_desktop/assets"
EXTENSION = ROOT / "desktop/jester_desktop/extension"
ANDROID = ROOT / "android/app/src/main/res/font"

for name, weight in (("Regular", 400), ("Medium", 500), ("SemiBold", 600)):
    f = instancer.instantiateVariableFont(TTFont(SRC), {"wght": weight})
    f["OS/2"].usWeightClass = weight
    names = f["name"]
    for i in (21, 22, 25):
        names.removeNames(nameID=i)
    for i, text in ((1, "Manrope" if weight == 400 else f"Manrope {name}"), (2, "Regular"), (3, f"Manrope-{name}"),
                    (4, f"Manrope {name}"), (6, f"Manrope-{name}"), (16, "Manrope"), (17, name)):
        names.setName(text, i, 3, 1, 0x409)
    f.save(DESKTOP / f"Manrope-{name}.ttf")

web = TTFont(SRC)
web.flavor = "woff2"
web.save(EXTENSION / "Manrope.woff2")
ANDROID.mkdir(exist_ok=True)
shutil.copy(SRC, ANDROID / "manrope.ttf")
