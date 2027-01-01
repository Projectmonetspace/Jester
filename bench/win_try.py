"""Temporary: who is in front while a connected program opens others through Jester, and the same called directly in the same process."""
import logging, os, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import agent_eyes as b
from PySide6 import QtCore
from jester_core.config import load
from jester_desktop import agent_home, agent_work, launcher
from jester_desktop.agent_link import AgentLink
from jester_desktop.app import DesktopApp
from jester_desktop.native import _win, _pid
logging.basicConfig(level=logging.ERROR); logging.getLogger("jester_desktop.launcher").setLevel(logging.INFO)
import ctypes
T0 = time.monotonic()
say = lambda *a: print(f"{time.monotonic() - T0:6.2f}", *a, flush=True)
cfg = load(None); cfg.log["enabled"] = False
app = DesktopApp(cfg, resident=True)

def watch():
    last, u = None, _win()[0]
    while True:
        h = u.GetForegroundWindow()
        if h != last:
            c, t = ctypes.create_unicode_buffer(80), ctypes.create_unicode_buffer(60)
            u.GetClassNameW(h, c, 80); ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(h), t, 60)
            say("   front", h, c.value, "me" if _pid(h) == os.getpid() else "", repr(t.value[:40])); last = h
        time.sleep(0.005)
threading.Thread(target=watch, daemon=True).start()

def run(job):
    loop, out = QtCore.QEventLoop(), []
    def body():
        try: out.append(job())
        except Exception as e: out.append(repr(e))
        QtCore.QMetaObject.invokeMethod(loop, "quit", QtCore.Qt.ConnectionType.QueuedConnection)
    QtCore.QTimer.singleShot(0, threading.Thread(target=body, daemon=True).start)
    loop.exec(); return out[0]
run(lambda: time.sleep(1))
shown = lambda: [(type(w).__name__, int(w.winId())) for w in app.qapp.topLevelWidgets() if w.isVisible()]
def directly(text):
    say(text, "| Jester shows", shown())
    for one in ("Notepad", "Calculator"):
        say("direct", one, run(lambda: launcher.open_app(one))); run(lambda: time.sleep(2))
        os.system("taskkill /F /IM notepad.exe >NUL 2>&1")
        run(lambda: time.sleep(1))
directly("no window of Jester's")
app.open_tools(agents=True); run(lambda: time.sleep(2)); app._tools.close(); run(lambda: time.sleep(1))
directly("Tools opened and closed")
link = AgentLink(app.session); p = link.connect_program("codex")
link.choose(p, run="direct", share="demand", whole=False); link.give(p); link.set_policy(p, "full", 60, agent_work.SINGLE)
c = run(lambda: b.Program(agent_home.command("codex"))); run(lambda: time.sleep(1))
directly("a program is connected")
for one in ("Notepad", "Calculator", "Paint", "Notepad"):
    said = run(lambda: c.call("jester_open_app", app=one)[0]); say("through Jester", one, said.get("summary")); run(lambda: time.sleep(2.5))
    seen = run(lambda: c.call("jester_observe", detail="image")[0]); say("sees", seen.get("app"), (seen.get("window") or "")[:40], seen.get("error"))
c.proc.stdin.close(); os._exit(0)
