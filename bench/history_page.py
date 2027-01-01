"""What an open History page costs while nothing happens: processor time and the delays of the window it is in, with a full history.

    python bench/history_page.py --entries 500 --seconds 20 [--hidden]

Made-up entries in a folder of its own, which is removed. PYTHONPATH=old/core:old/desktop runs the same on an older version.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time

HOME = tempfile.TemporaryDirectory(prefix="jester-history-")
os.environ["JESTER_HOME"] = HOME.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--entries", type=int, default=500)
    p.add_argument("--seconds", type=float, default=20)
    p.add_argument("--hidden", action="store_true", help="the window was opened and closed again")
    args = p.parse_args()
    from jester_core import settings
    from jester_core.config import load
    from jester_core.history import History
    from jester_core.tools.kit import Kit
    from jester_desktop.app import ensure_qapp
    from jester_desktop.tools_window import ToolsWindow
    from PySide6.QtCore import QTimer

    app = ensure_qapp()
    settings.save(load(None), {"log.conversation_days": 30})
    h = History(30)
    for n in range(args.entries):
        h.add(f"Made-up request number {n} " + "about nothing at all " * 5, f"Made-up answer number {n}. " + "It says nothing. " * 20)
    cfg = load(None)
    w = ToolsWindow(lambda: cfg, lambda: Kit(cfg), lambda: None)
    page = next(i for i in range(w.shell.pages.count()) if type(w.shell.pages.widget(i)).__name__ == "HistoryPage"
                or any(type(c).__name__ == "HistoryPage" for c in w.shell.pages.widget(i).findChildren(object)))
    w.shell.pages.setCurrentIndex(page)
    w.show()
    for _ in range(20):
        app.processEvents()
        time.sleep(0.05)
    if args.hidden:
        w.hide()
    gaps, last = [], time.perf_counter()

    def tick() -> None:
        nonlocal last
        now = time.perf_counter()
        gaps.append(max(0.0, now - last - 0.05) * 1000)
        last = now

    timer = QTimer(app, interval=50)
    timer.timeout.connect(tick)
    timer.start()
    QTimer.singleShot(int(args.seconds * 1000), app, app.quit)
    last, cpu = time.perf_counter(), time.process_time()
    app.exec()
    cpu = time.process_time() - cpu
    gaps.sort()
    print(json.dumps({"entries": args.entries, "window": "closed" if args.hidden else "open", "seconds": args.seconds, "cpu_s": round(cpu, 3),
                      "cpu_percent": round(100 * cpu / args.seconds, 2), "delay_p95_ms": round(gaps[int(len(gaps) * 0.95)], 1),
                      "delay_max_ms": round(gaps[-1], 1)}))


if __name__ == "__main__":
    main()
