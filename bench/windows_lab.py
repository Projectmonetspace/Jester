"""A real Windows desktop with the real Calculator: what Jester sees there, and how long each part takes."""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

OUT = Path("lab")


def look() -> None:
    from jester_desktop import launcher
    from jester_desktop.device import DesktopDevice
    t = time.monotonic()
    names = [a.name for a in launcher.installed_apps()]
    print("apps", round(time.monotonic() - t, 2), [n for n in names if "alc" in n], len(names))
    dev = DesktopDevice()

    def see(what: str) -> None:
        t0 = time.monotonic()
        o = dev.observe()
        print(f"\n== {what}: app={o.app!r} title={o.window_title!r} {time.monotonic() - t0:.2f}s {dev.timings}")
        for e in o.elements:
            if e.role == "text" or "alculat" in e.native_id or e.value or "xpress" in e.name:
                print("  ", e.role, repr(e.native_id), repr(e.name), repr(e.value), repr(e.description), e.focused, e.bounds)
        o.image.save(OUT / (what.replace(" ", "-") + ".png"))
    see("desktop")
    for n in range(2):
        t0 = time.monotonic()
        print("open", launcher.open_app("Calculator"), round(time.monotonic() - t0, 2))
        for i in range(12):
            w = launcher.with_keyboard()
            print("   keyboard", round(time.monotonic() - t0, 2), w)
            time.sleep(0.15)
        see(f"opened {n}")
        dev.input.hotkey(["escape"])
        see(f"escaped {n}")
        t0 = time.monotonic()
        dev.input.type_text("847*36")
        print("typed", round(time.monotonic() - t0, 2))
        see(f"typed {n}")
        dev.input.hotkey(["enter"])
        see(f"entered {n}")
        time.sleep(1)
        see(f"later {n}")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    globals()[sys.argv[1]]()
