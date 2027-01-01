"""One spoken-style request with several tasks in it, for real: a real model, a real browser with Jester's extension on public pages,
a real file at the end. As Jester decides itself (auto), split because you say "at the same time" (split), and as one
background task (one). Everything is counted: the plan, its tasks, retries and the task it falls back to. Costs about two cents a round.

    OPENROUTER_API_KEY=… xvfb-run -a python bench/split_live.py --out new.csv [--rounds N] [--only auto|split|one]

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
import threading
import time
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="jester-live-")
KEEP = os.environ.get("JESTER_HOME")
os.environ["JESTER_HOME"] = HOME
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop/tests"))

from jester_core.budget import Budget  # noqa: E402
from jester_core.config import load  # noqa: E402
from jester_core.providers.router import Router  # noqa: E402
from jester_core.tools.kit import Kit  # noqa: E402
from jester_desktop import capacity, crew, runner  # noqa: E402
from jester_desktop.page import shipped_extension  # noqa: E402
from test_background import Device, Hud  # noqa: E402
from test_extension import Browser  # noqa: E402

# (request, its files, what they must hold together: every one of these groups, any spelling in a group). 5 to 7 are longer pieces of work.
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
    ("Look up on Wikipedia the birth years of Marie Curie, Ada Lovelace, Alan Turing and Grace Hopper, look up on Wikipedia the heights in metres of "
     "Kilimanjaro, Denali, Aconcagua and Mount Fuji, then write all eight into table.csv",
     "table.csv", [("1867",), ("1815",), ("1912",), ("1906",), ("5895", "5,895"), ("6190", "6,190"), ("6961", "6,961", "6962", "6,962", "6967", "6,967"),
                   ("3776", "3,776")]),
    ("Look up on Wikipedia the founding years of Nokia, Philips, Toyota, Siemens and Sony, and look up on Wikipedia the capitals of Bhutan, Laos, Malawi, "
     "Suriname and Estonia, then write everything into both.csv",
     "both.csv", [("1865",), ("1891",), ("1937",), ("1847",), ("1946",), ("thimphu",), ("vientiane",), ("lilongwe",), ("paramaribo",), ("tallinn",)]),
    ("Look up on Wikipedia the birth years of Frida Kahlo, Nelson Mandela, Albert Einstein and Jane Austen and write them into people.txt, and look up on "
     "Wikipedia the lengths in kilometres of the Danube, the Rhine, the Mekong and the Volga and write them into rivers.txt",
     "people.txt rivers.txt", [("1907",), ("1918",), ("1879",), ("1775",), ("2850", "2,850", "2860", "2,860"), ("1230", "1,230", "1233", "1,233", "1232", "1,232"),
                               ("4350", "4,350", "4909", "4,909", "4900", "4,900"), ("3530", "3,530", "3531", "3,531", "3692", "3,692")]),
]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--only", default="", help="auto (as Jester decides), split (asked to work at the same time) or one")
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
                for how in [("split", "one", "auto"), ("one", "auto", "split"), ("auto", "split", "one")][(n + i) % 3]:
                    if args.only and how != args.only or args.ask and i != args.ask:
                        continue
                    with tempfile.TemporaryDirectory(prefix="jester-files-") as folder:
                        rows.append({"round": n + 1, "request": i, "how": how, **once(cfg, link_kit.browser, ask, Path(folder), name.split(), wants, how)})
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


def once(cfg, link, ask: str, folder: Path, names: list, wants: list, how: str) -> dict:  # noqa: ANN001
    cfg.files["folders"] = [str(folder)]
    cfg.browser["split"] = how != "one"
    kit, told, budgets = Kit(cfg, link=link), [], []

    def request(limits=None, usage=None):  # noqa: ANN001, ANN202
        budgets.append(Budget(limits, shared=True, usage=usage))         # of the whole request: the plan, its tasks, retries, the fallback
        return budgets[-1]

    Budget.request = request
    runner._pointer = lambda: (0, 0)
    router = Router(cfg)
    s = runner.Session(cfg, Hud(), router=router, device=Device(), resident=True, kit=kit)
    s.notify = lambda t, x: told.append((t, x))
    start, most, tasks, began, alone = time.monotonic(), 0, 0, 0.0, None
    alone_text = "in the background, " + ask                       # the screen here is a stand-in, so one task works in the background
    s._launch = lambda *a, **k: threading.Thread(target=s.submit, args=(alone_text,)).start()       # the plan was no good, or not faster
    s.submit("At the same time: " + ask if how == "split" else ask if how == "auto" and crew.allowed(s, ask) else alone_text)
    while not told and time.monotonic() - start < 170:
        team = s.background.current.team if s.background.current is not None else None
        if team is not None and hasattr(team, "parts"):
            tasks, most = len(team.parts), max(most, len(team._running))
            began = began or time.monotonic() - start
        if s.background.active_usage is not None:
            alone = s.background.active_usage                        # one background task pays from its own count
        time.sleep(0.05)
    seconds = time.monotonic() - start
    text = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in (folder / n for n in names) if f.is_file()).casefold()
    right = sum(any(w in text for w in group) for group in wants)
    if os.environ.get("SHOW"):
        print("   told:", told, "\n   file:", repr(text[:300]))
    s.background.stop()
    time.sleep(0.5)
    counts = [b.usage for b in budgets]
    if alone is not None and not tasks and all(u is not alone for u in counts):
        counts.append(alone)
    calls, usd = sum(u.calls for u in counts), sum(u.cost_usd for u in counts)
    return {"seconds": round(seconds, 1), "plan_s": round(began, 1), "tasks": tasks, "at_once": most, "said": told[0][0] if told else "nothing in 170 s", "facts_right": right,
            "facts": len(wants), "calls": calls, "usd": round(usd, 5), "unpriced": sum(u.unknown_cost_calls for u in counts)}


if __name__ == "__main__":
    main()
