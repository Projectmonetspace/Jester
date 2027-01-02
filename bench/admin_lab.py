"""What a connected program can see and do while a program with administrator rights is in front, on a real Windows. Without any model.

python bench/admin_lab.py --out lab          (from an administrator's console, as GitHub's machines have)

Windows runs Task Manager with administrator rights and Jester without them, as on your own PC. This starts Task Manager, then itself once more at an
ordinary program's level: that one is Jester, its bridge and a played program that asks. Nothing of the machine is sent anywhere; the pictures go to --out.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path


def lowered(command: str, out: Path) -> int:
    """Run it at an ordinary program's level on this same desktop: that level is what Windows compares. Its exit code.
    The groups stay, because GitHub's desktop belongs to administrators and a program without them can't draw on it."""
    adv, k = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE

    def need(ok, what):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error(), what)
    mine, low, sid = wintypes.HANDLE(), wintypes.HANDLE(), ctypes.c_void_p()
    need(adv.OpenProcessToken(wintypes.HANDLE(k.GetCurrentProcess()), 0x01FF, ctypes.byref(mine)), "OpenProcessToken")
    need(adv.DuplicateTokenEx(mine, 0x01FF, None, 2, 1, ctypes.byref(low)), "DuplicateTokenEx")
    need(adv.ConvertStringSidToSidW("S-1-16-8192", ctypes.byref(sid)), "medium")

    class Label(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]
    label = Label(sid, 0x20)
    need(adv.SetTokenInformation(low, 25, ctypes.byref(label), ctypes.sizeof(label) + 12), "SetTokenInformation")

    class Startup(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("a", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR), ("n", wintypes.DWORD * 7), ("flags", wintypes.DWORD),
                    ("show", wintypes.WORD), ("cb2", wintypes.WORD), ("b", ctypes.c_void_p), ("i", wintypes.HANDLE), ("o", wintypes.HANDLE), ("e", wintypes.HANDLE)]

    class Started(ctypes.Structure):
        _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("pid", wintypes.DWORD), ("tid", wintypes.DWORD)]
    si, pi = Startup(), Started()
    si.cb = ctypes.sizeof(si)
    need(adv.CreateProcessAsUserW(low, None, ctypes.create_unicode_buffer(f'cmd /c "{command} > "{out}" 2>&1"'), None, None, False, 0x08000000, None, None,
                                  ctypes.byref(si), ctypes.byref(pi)), "CreateProcessAsUser")
    k.WaitForSingleObject(pi.process, 240_000)
    code = wintypes.DWORD()
    k.GetExitCodeProcess(pi.process, ctypes.byref(code))
    return code.value


def raw(u) -> None:
    """What Windows itself allows with that window."""
    from jester_desktop import launcher, native
    from jester_desktop.input import InputDriver
    k, adv, e = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("user32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    e.PostMessageW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    task = next(h for h, app, _ in native.windows() if app.lower() == "taskmgr")
    other = subprocess.Popen(["notepad.exe"])
    time.sleep(4)
    pad = next((h for h, app, _ in native.windows() if app.lower() == "notepad"), 0)
    for name, h in (("task manager", task), ("notepad", pad)):
        ctypes.set_last_error(0)
        posted = e.PostMessageW(h, e.RegisterWindowMessageW("Jester.MayI"), 0, 0), ctypes.get_last_error()
        p = k.OpenProcess(0x1000, False, native._pid(h))
        t = wintypes.HANDLE()
        ctypes.set_last_error(0)
        token = adv.OpenProcessToken(wintypes.HANDLE(p), 8, ctypes.byref(t)), ctypes.get_last_error()
        print(f"raw: {name}: a message {posted}, its token {token}", flush=True)
    where = lambda: u.GetForegroundWindow() == task and "task manager" or u.GetForegroundWindow() == pad and "notepad" or native._class(u.GetForegroundWindow())  # noqa: E731
    small = lambda h: bool(u.IsIconic(h))      # noqa: E731

    def back():
        u.ShowWindowAsync(task, 9)
        u.SetForegroundWindow(task)
        time.sleep(0.6)
        return f"task manager small {small(task)}, notepad small {small(pad)}, in front {where()}"
    print("raw: to task manager:", back(), flush=True)
    hand = InputDriver()
    box = launcher.bounds([task, pad])
    print("raw: places", box, flush=True)
    x, y, w, h = box[task]
    hand.move(x + w / 2, y + h / 2)
    print("raw: pointer over it", hand.position(), "wanted", (x + w / 2, y + h / 2), flush=True)
    u.SetForegroundWindow(pad)
    time.sleep(0.5)
    print("raw: notepad asked to the front from it:", where(), flush=True)
    launcher._front_windows(pad)
    print("raw: the long way:", where(), flush=True)
    for name, do in (("ShowWindowAsync 6", lambda: u.ShowWindowAsync(task, 6)), ("ShowWindowAsync 7", lambda: u.ShowWindowAsync(task, 7)),
                     ("SC_MINIMIZE", lambda: e.PostMessageW(task, 0x112, 0xF020, 0)),
                     ("the taskbar's minimize all", lambda: e.PostMessageW(e.FindWindowW("Shell_TrayWnd", None), 0x111, 419, 0)),
                     ("win+d", lambda: hand.hotkey(["win", "d"]))):
        before = back()
        ctypes.set_last_error(0)
        got = do(), ctypes.get_last_error()
        time.sleep(1)
        print(f"raw: {name}: {got}; before: {before}; after: task manager small {small(task)}, notepad small {small(pad)}, in front {where()}", flush=True)
    other.kill()
    print("raw: at the end:", back(), flush=True)


def probe(out: Path) -> int:
    home = tempfile.mkdtemp(prefix="jester-admin-")
    os.environ["JESTER_HOME"] = home
    os.environ.pop("OPENROUTER_API_KEY", None)
    logging.basicConfig(level=logging.ERROR)
    sys.path.insert(0, str(Path(__file__).parent))
    from agent_eyes import Program
    os.environ["JESTER_HOME"] = home                    # agent_eyes has one of its own
    from jester_core.config import load
    from jester_desktop import agent_home, agent_work, native
    from jester_desktop.agent_link import AgentLink
    from jester_desktop.app import DesktopApp
    from PySide6 import QtCore
    cfg = load(None)
    cfg.log["enabled"] = False
    app = DesktopApp(cfg, resident=True)

    def run(job):
        loop, got = QtCore.QEventLoop(), []

        def body():
            try:
                got.append((True, job()))
            except Exception as e:  # noqa: BLE001
                got.append((False, e))
            QtCore.QMetaObject.invokeMethod(loop, "quit", QtCore.Qt.ConnectionType.QueuedConnection)
        QtCore.QTimer.singleShot(0, threading.Thread(target=body, daemon=True).start)
        loop.exec()
        if not got[0][0]:
            raise got[0][1]
        return got[0][1]
    link = AgentLink(app.session)
    p = link.connect_program("codex")
    link.choose(p, run="direct", share="live", whole=True)
    link.give(p)
    link.set_policy(p, "full", 60, agent_work.SINGLE)
    c = run(lambda: Program(agent_home.command("codex")))
    u, n = native._win()[0], [0]

    def front():
        from jester_desktop.a11y.uia import _window_info
        return _window_info(u.GetForegroundWindow())

    def ask(name, tool, **args):
        t0 = time.monotonic()
        got = run(lambda: c.ask("tools/call", name=tool, arguments=args))
        try:
            said = json.loads(got["content"][0]["text"])
        except ValueError:
            said = {"error": got["content"][0]["text"]}
        while said.get("state") in ("queued", "running", "waiting"):
            got = run(lambda: c.ask("tools/call", name="jester_status", arguments={"task_id": said["task_id"]}))  # noqa: B023
            said = json.loads(got["content"][0]["text"])
        for x in got["content"]:
            if x["type"] == "image":
                n[0] += 1
                (out / f"{n[0]:02d}-{name.replace(' ', '-')}.jpg").write_bytes(base64.b64decode(x["data"]))
                said["a picture"] = n[0]
        said.pop("task_id", None)
        print(f"{name}: {round(1000 * (time.monotonic() - t0))} ms, in front then: {front()}\n    {json.dumps(said, ensure_ascii=False)[:1500]}", flush=True)
        return said
    time.sleep(1)
    print("in front:", front(), flush=True)
    raw(u)
    print("in front:", front(), flush=True)
    ask("look", "jester_observe")
    ask("look with picture", "jester_observe", detail="both")
    ask("whole screen", "jester_observe", area="screen")
    ask("windows", "jester_windows")
    ask("keys", "jester_act", steps=[{"do": "keys", "keys": ["down"]}])
    ask("click", "jester_act", steps=[{"do": "click", "x": 30, "y": 130}])
    ask("type", "jester_type", text="calc")
    ask("hotkey", "jester_hotkey", keys=["tab"])
    ask("minimize", "jester_window", action="minimize", app="Task Manager")
    ask("show desktop", "jester_window", action="show_desktop")
    ask("open notepad", "jester_open_app", app="Notepad")
    ask("type there", "jester_act", steps=[{"do": "type", "text": "hello"}])
    ask("task manager again", "jester_open_app", app="Task Manager")
    ask("look again", "jester_observe")
    c.proc.kill()
    os._exit(0)                                         # Qt's own end isn't what is looked at here


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("lab"))
    ap.add_argument("--probe", action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out.resolve()
    if args.probe:
        return probe(out)
    print("administrator here:", bool(ctypes.windll.shell32.IsUserAnAdmin()), flush=True)
    subprocess.Popen(["taskmgr.exe"])
    time.sleep(6)
    subprocess.run(["icacls", str(out), "/grant", "*S-1-5-32-545:(OI)(CI)F"], capture_output=True)
    log = out / "probe.txt"
    code = lowered(f'"{sys.executable}" -X utf8 "{Path(__file__).resolve()}" --probe --out "{out}"', log)
    print(log.read_text(encoding="utf-8", errors="replace") if log.exists() else "nothing was said")
    print("ended with", code)
    return 0 if code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
