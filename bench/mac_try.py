"""Temporary: who has the keyboard on a Mac while a connected program opens another. Names of programs only."""
import sys, threading, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import agent_eyes as b
T0 = time.monotonic()
say = lambda *a: print(f"{time.monotonic() - T0:6.2f}", *a, flush=True)
name = lambda a: a and str(a.localizedName())
main = threading.main_thread().ident

def watch():
    import AppKit
    from jester_desktop import launcher
    from jester_desktop.a11y import ax
    from PySide6 import QtCore
    while QtCore.QCoreApplication.instance() is None:
        time.sleep(0.05)
    time.sleep(0.5)
    last = None
    while True:
        wins = [(str(w.className()), str(w.title()), int(w.level()), bool(w.isKeyWindow()), bool(w.canBecomeKeyWindow())) for w in (AppKit.NSApp.windows() if AppKit.NSApp else ()) if w.isVisible()]
        now = name(ax.front_app()), bool(AppKit.NSApp and AppKit.NSApp.isActive()), AppKit.NSApp and int(AppKit.NSApp.activationPolicy()), [w.app for w in launcher._list() or ()], wins
        if now != last:
            say("front/open", now)
            if now[1] and not (last and last[1]):
                print("".join(traceback.format_stack(sys._current_frames()[main])[-6:]), flush=True)
            last = now
        time.sleep(0.01)
threading.Thread(target=watch, daemon=True).start()
sys.argv = ["x", "--rounds", "2", "--out", "lab0"]
b.main()
