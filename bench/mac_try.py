"""Temporary: who has the keyboard on a Mac while a connected program opens another. Names of programs only."""
import logging, os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import agent_eyes as b
from PySide6 import QtCore
from jester_core.config import load
from jester_desktop import launcher
from jester_desktop.a11y import ax
from jester_desktop.app import DesktopApp
logging.basicConfig(level=logging.INFO)
cfg = load(None); cfg.log["enabled"] = False
app = DesktopApp(cfg, resident=True)
T0 = time.monotonic()
say = lambda *a: print(f"{time.monotonic() - T0:6.2f}", *a, flush=True)
name = lambda a: a and str(a.localizedName())

def watch():
    last = None
    while True:
        now = name(ax.front_app()), [w.app for w in launcher._list() or ()]
        if now != last:
            say("front/open", now); last = now
        time.sleep(0.02)
threading.Thread(target=watch, daemon=True).start()

def body():
    import AppKit, Quartz
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue
    time.sleep(1)
    say("own windows", [(str(w.title()), bool(w.isVisible()), int(w.level())) for w in AppKit.NSApp.windows()], "active", bool(AppKit.NSApp.isActive()), "policy", AppKit.NSApp.activationPolicy())
    for which in ("Calculator", "TextEdit"):
        say("open", which, launcher.open_app(which)); time.sleep(1.5)
        pid = next((int(a.processIdentifier()) for a in AppKit.NSWorkspace.sharedWorkspace().runningApplications() if name(a) == which), 0)
        r = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if name(ax.front_app()) == which:
            continue
        say(which, "finished launching", bool(r.isFinishedLaunching()), "ax", AXUIElementSetAttributeValue(AXUIElementCreateApplication(pid), "AXFrontmost", True)); time.sleep(0.5)
        say("front", name(ax.front_app()))
        say("activate", bool(r.activateWithOptions_(2))); time.sleep(0.5)
        say("front", name(ax.front_app()))
        def give():
            AppKit.NSApp.yieldActivationToApplication_(r); say("yielded", bool(r.activateWithOptions_(2)))
        from PyObjCTools import AppHelper
        AppHelper.callAfter(give); time.sleep(0.7)
        say("front", name(ax.front_app()))
        AppHelper.callAfter(lambda: AppKit.NSApp.deactivate()); time.sleep(0.5)
        say("deactivated, front", name(ax.front_app()))
        AppHelper.callAfter(lambda: AppKit.NSApp.hide_(None)); time.sleep(0.5)
        say("hidden, front", name(ax.front_app()))
    time.sleep(1); os._exit(0)
def safe():
    try: body()
    except BaseException:
        import traceback; traceback.print_exc(); os._exit(1)
threading.Thread(target=safe, daemon=True).start()
loop = QtCore.QEventLoop(); loop.exec()
