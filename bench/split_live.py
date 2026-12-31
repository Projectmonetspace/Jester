"""One spoken-style request with several tasks in it, for real: a real model, a real browser with Jester's extension on public pages,
a real file at the end. Split by Jester, and the same request as one background task. Costs about a cent.

    OPENROUTER_API_KEY=… xvfb-run -a python bench/split_live.py --out new.csv [--rounds N] [--only one|split]

Needs openbox, node, Playwright and its Chromium. The screen and the pill are stand-ins; the hardware check is told that this
computer is fast enough. It opens a fresh browser profile and writes only into a folder it makes and removes.
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-live-")
KEEP = os.environ.get("JESTER_HOME")
os.environ["JESTER_HOME"] = HOME
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop/tests"))

from jester_core.config import load  # noqa: E402
from jester_core.providers.router import Router  # noqa: E402
from jester_core.tools.kit import Kit  # noqa: E402
from jester_desktop import capacity, runner  # noqa: E402
from jester_desktop.page import shipped_extension  # noqa: E402
from test_background import Device, Hud  # noqa: E402
from test_extension import Browser  # noqa: E402

# (request, what the file must hold: every one of these groups, any spelling in a group)
ASKS = [
    ("Look up on Wikipedia how high Mount Kenya is, look up on Wikipedia how high Mont Blanc is, then write both heights in metres into heights.csv",
     "heights.csv", [("5199", "5,199"), ("4805", "4,805", "4806", "4,806", "4807", "4,807", "4808", "4,808", "4809", "4,809", "4810", "4,810")]),
    ("Find out on Wikipedia in which year the Eiffel Tower opened, find out on Wikipedia who designed the Sydney Opera House, and put both answers into notes.txt",
     "notes.txt", [("1889",), ("utzon",)]),
    ("विकिपीडिया पर देखो कि ताज महल किस शहर में है, विकिपीडिया पर देखो कि गंगा नदी कितनी लंबी है, और फिर दोनों को india.txt में लिख दो",
     "india.txt", [("आगरा", "agra"), ("2525", "2,525", "2510", "2,510", "2704", "2,704", "२५२५", "२५१०", "2,500", "2500", "2600", "2,600")]),
    ("Look up on Wikipedia when the Golden Gate Bridge opened, look up on Wikipedia who wrote The Hobbit, look up on Wikipedia how long the Nile is "
     "in kilometres, look up on Wikipedia the capital of Mongolia, then write all four answers into facts.txt",
     "facts.txt", [("1937",), ("tolkien",), ("6650", "6,650", "6695", "6,695", "6853", "6,853", "7088", "7,088"), ("ulaanbaatar", "ulan bator")]),
]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--only", default="")
    p.add_argument("--ask", type=int, default=0, help="only this request (1, 2, …)")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    wm = subprocess.Popen(["openbox"], stderr=subprocess.DEVNULL)
    os.environ.setdefault("BROWSER_ARGS", f"--proxy-server={os.environ['HTTPS_PROXY']}" if os.environ.get("HTTPS_PROXY") else "")
    capacity.swarm_problem = lambda *a, **k: ""
    rows = []
    b = Browser(shipped_extension(), Path(HOME) / "profile")
    cfg = load(None)
    cfg.browser.update(split=True, swarm=True, capacity="full", port=47890 + args.ask)
    cfg.mode = "act"
    link_kit = Kit(cfg)
    link_kit.start()
    try:
        assert b.do("pair", code=link_kit.browser.new_code(), port=link_kit.browser.port)["state"] == "Connected"
        for n in range(args.rounds):
            for i, (ask, name, wants) in enumerate(ASKS, 1):
                for how in ("split", "one") if (n + i) % 2 else ("one", "split"):
                    if args.only and how != args.only or args.ask and i != args.ask:
                        continue
                    with tempfile.TemporaryDirectory(prefix="jester-files-") as folder:
                        rows.append({"round": n + 1, "request": i, "how": how, **once(cfg, link_kit.browser, ask, Path(folder) / name, wants, how)})
                        print(rows[-1], flush=True)
    finally:
        b.do("close")
        link_kit.close()
        wm.terminate()
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


def once(cfg, link, ask: str, file: Path, wants: list, how: str) -> dict:  # noqa: ANN001
    cfg.files["folders"] = [str(file.parent)]
    cfg.browser["split"] = how == "split"
    kit, told, spent = Kit(cfg, link=link), [], []
    runner._pointer = lambda: (0, 0)
    router = Router(cfg)
    s = runner.Session(cfg, Hud(), router=router, device=Device(), resident=True, kit=kit)
    s.notify = lambda t, x: told.append((t, x))
    start, most, tasks = time.monotonic(), 0, 0
    s.submit(ask if how == "split" else "in the background, " + ask)
    while not told and time.monotonic() - start < 170:
        team = s.background.current.team if s.background.current is not None else None
        if team is not None and hasattr(team, "parts"):
            tasks, most = len(team.parts), max(most, len(team._running))
            parts = [c.active_usage for c in team.children if c.active_usage is not None]
            spent.append((sum(u.calls for u in parts), sum(u.cost_usd for u in parts)))
        usage = s.background.active_usage
        if usage is not None:
            spent.append((usage.calls, usage.cost_usd))
        time.sleep(0.05)
    seconds = time.monotonic() - start
    text = file.read_text(encoding="utf-8", errors="replace").casefold() if file.is_file() else ""
    right = sum(any(w in text for w in group) for group in wants)
    if os.environ.get("SHOW"):
        print("   told:", told, "\n   file:", repr(text[:300]))
    s.background.stop()
    time.sleep(0.5)
    calls, usd = max(spent, default=(0, 0.0))
    return {"seconds": round(seconds, 1), "tasks": tasks, "at_once": most, "said": told[0][0] if told else "nothing in 170 s", "facts_right": right,
            "facts": len(wants), "calls": calls, "usd": round(usd, 5)}


if __name__ == "__main__":
    main()
