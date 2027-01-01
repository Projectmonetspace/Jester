"""A real Windows desktop with the real Calculator: what Jester sees there, and how long each part takes."""
from __future__ import annotations

import ctypes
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


def calc() -> None:
    """Jester's own way to the sum, without a model: the program closed, open, minimized, behind another, in other modes, with the
    same sum in its history, and again after it was closed."""
    import csv

    from jester_core.config import load
    from jester_core.loop import Agent
    from jester_core.providers.router import Router
    from jester_desktop import launcher
    from jester_desktop.device import DesktopDevice
    cfg = load(None)
    cfg.log["enabled"] = False

    class UI:
        def hud(self, state): pass
        def approve(self, prompt, *a): print("ASKED", prompt); return False         # noqa: E702
        def handoff(self, *a): return False
        def ask(self, *a): return None
        def point(self, *a): return False
    dev, rows = DesktopDevice(), []

    def windows(close: bool = False, minimize: bool = False) -> None:
        u = ctypes.windll.user32
        for w in launcher._list() or []:
            if "calculator" in w.title.lower():
                u.PostMessageW(w.id, 0x0010, 0, 0) if close else u.ShowWindow(w.id, 6)
        time.sleep(1.5)
    states = [("closed", lambda: windows(close=True)), ("open", lambda: None), ("open, the same sum before", lambda: None),
              ("minimized", lambda: windows(minimize=True)),
              ("behind another program", lambda: (launcher.open_app("Notepad"), time.sleep(2))),
              ("scientific", lambda: (launcher.open_app("Calculator"), time.sleep(1), dev.input.hotkey(["alt", "2"]), time.sleep(1))),
              ("programmer", lambda: (dev.input.hotkey(["alt", "4"]), time.sleep(1))), ("dates", lambda: (dev.input.hotkey(["alt", "5"]), time.sleep(1))),
              ("graphs", lambda: (dev.input.hotkey(["alt", "3"]), time.sleep(1))),
              ("closed in another mode", lambda: (dev.input.hotkey(["alt", "5"]), time.sleep(1), windows(close=True))),
              *((f"closed {s} s ago", lambda s=s: (windows(close=True), time.sleep(s - 1.5))) for s in (2, 2, 4, 8, 8, 15)),
              *(x for _ in range(2) for x in (("graphs again", lambda: (dev.input.hotkey(["alt", "3"]), time.sleep(1))), ("open after graphs", lambda: None)))]
    opened = []
    real = launcher.open_app

    def open_app(name, *a, **k):
        t = time.monotonic()
        got = real(name, *a, **k)
        opened.append(round(time.monotonic() - t, 2))
        return got
    for what, prepare in states:
        try:
            prepare()
        except Exception as e:
            print("prepare", what, e)
        agent = Agent(cfg, dev, UI(), Router(cfg, providers={}))
        agent.local_only = True
        opened.clear()
        launcher.open_app = open_app
        t0 = time.monotonic()
        r = agent.run("Open Calculator and calculate 847 × 36 and tell me the result")
        took = time.monotonic() - t0
        launcher.open_app = real
        o = dev.observe()
        o.image.save(OUT / ("calc-" + what.replace(" ", "-").replace(",", "") + ".png"))
        shown = [f"{e.name} {e.value}".strip() for e in o.elements if e.native_id in ("CalculatorResults", "150")]
        rows.append({"state": what, "done": r.success, "said": r.summary, "display": " ".join(shown), "total_s": round(took, 2), "model_calls": r.usage.calls,
                     **{f"{k}_s": round(r.spans.get(k, 0), 2) for k in ("start", "input", "verify")}, "window_after_s": opened[0] if opened else "", "steps": r.steps})
        print(rows[-1])
    with open(OUT / "calc.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, rows[0])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name in sys.argv[1:]:
        globals()[name]()
