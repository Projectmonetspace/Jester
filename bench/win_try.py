"""Temporary: who is in front on Windows while Jester opens a program from behind. Names of programs only."""
import logging, os, sys, threading, time
from jester_desktop import launcher
from jester_desktop.native import _win
logging.basicConfig(level=logging.INFO)
T0 = time.monotonic()
say = lambda *a: print(f"{time.monotonic() - T0:6.2f}", *a, flush=True)

def watch():
    last = None
    u = _win()[0]
    while True:
        try:
            k = launcher.with_keyboard()
            now = u.GetForegroundWindow(), k and k.app, [(w.id, w.app) for w in launcher._list() or ()][:6]
        except Exception as e:
            now = repr(e)
        if now != last:
            say("front/open", now); last = now
        time.sleep(0.02)
threading.Thread(target=watch, daemon=True).start()
time.sleep(1)
for which in ("Notepad", "Calculator", "Notepad", "Paint"):
    say("open", which, launcher.open_app(which)); time.sleep(3)
os._exit(0)
