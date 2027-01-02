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
    for _ in range(40):
        time.sleep(0.5)
        if pad := next((h for h, app, _ in native.windows() if app.lower() == "notepad"), 0):
            break
    time.sleep(1)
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
    # Is the mouse lost everywhere while that window is in front, or only over it? Notepad beside it, pointer on its title.
    back()
    u.SetWindowPos(pad, None, 0, 0, 400, 120, 0x4 | 0x10)
    time.sleep(0.5)
    px, py, pw, _ = launcher.bounds([pad])[pad]
    hand.move(px + pw / 2, py + 12)
    print("raw: pointer over notepad", hand.position(), "wanted", (px + pw / 2, py + 12), "in front", where(), flush=True)
    hand.click(px + pw / 2, py + 12)
    time.sleep(0.5)
    print("raw: after a click there, in front", where(), flush=True)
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
    from jester_desktop import agent_home, agent_report, agent_work, elevate, native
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
    wrong = []

    def check(what, ok):
        print("    " + ("as it should be: " if ok else "WRONG: ") + what, flush=True)
        if not ok:
            wrong.append(what)
    task = next(h for h, app, _ in native.windows() if app.lower() == "taskmgr")
    time.sleep(1)
    print("started as administrator, by Windows:", elevate.raised(), "(the lab lowers the level, not the group, so True here)", flush=True)
    print("in front:", front(), flush=True)
    raw(u)
    from jester_desktop import launcher
    for _ in range(10):                                  # a fresh Windows 11 opens windows of its own in these minutes
        if u.GetForegroundWindow() == task:
            break
        launcher._front_windows(task)
        time.sleep(0.5)
    print("in front:", front(), flush=True)
    said = ask("look", "jester_observe")
    check("a picture, and why there are no controls", "a picture" in said and "administrator" in said.get("note", "") and "jester_load" in said["note"])
    said = ask("keys", "jester_act", steps=[{"do": "keys", "keys": ["down"]}])
    check("a key isn't called done", said.get("state") == "failed" and "administrator" in said.get("summary", ""))
    said = ask("click", "jester_act", steps=[{"do": "click", "x": 30, "y": 130}])
    check("nor a click", said.get("state") == "failed" and "administrator" in said.get("summary", ""))
    said = ask("minimize", "jester_window", action="minimize", app="Taskmgr")
    check("minimized", said.get("state") == "done" and bool(u.IsIconic(task)))
    said = ask("open again", "jester_open_app", app="Task Manager")
    check("it is there again, with a picture", said.get("state") == "done" and not u.IsIconic(task) and "a picture" in said)
    said = ask("show desktop", "jester_window", action="show_desktop")
    check("the desktop", said.get("state") == "done" and bool(u.IsIconic(task)))
    said = ask("restore", "jester_window", action="restore", app="Taskmgr")
    check("restored", said.get("state") == "done" and not u.IsIconic(task))
    busy = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(2)]
    hog = subprocess.Popen([sys.executable, "-c", "import time; x = bytearray(700 << 20); time.sleep(99)"])
    time.sleep(3)
    said = ask("what is slow", "jester_load")
    top = said.get("programs") or [{}]
    share = 200 / (os.cpu_count() or 1)
    check("the busy program is first, with its share", "python" in top[0].get("app", "") and abs(top[0]["processor_percent"] - share) < 12 and top[0]["memory_mb"] >= 700)
    check("the whole computer", {"processor_percent", "memory", "disk", "running_for_days", "programs"} <= set(said) and said["processor_percent"] >= share - 12)
    print("    Windows itself:", subprocess.run(["powershell", "-NoProfile", "-c", "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 6 | ForEach-Object { $_.Name + ' ' + [int]($_.WorkingSet64/1MB) }; "
          "$o = Get-CimInstance Win32_OperatingSystem; 'used GB ' + [math]::Round(($o.TotalVisibleMemorySize - $o.FreePhysicalMemory)/1MB, 1)"], capture_output=True, text=True).stdout.split("\n"), flush=True)
    for x in (*busy, hog):
        x.kill()
    ask("open notepad", "jester_open_app", app="Notepad")
    said = ask("type there", "jester_act", steps=[{"do": "type", "text": "hello"}])
    check("an ordinary program works as before", said.get("state") == "done" and said.get("window", "").startswith("*"))
    opened = []
    agent_report.QDesktopServices.openUrl = lambda url: opened.append(url)
    said = ask("report a bug", "jester_report", tried="Try the report", happened="Nothing happened")
    check("shown, and nothing opened by itself", said.get("state") == "shown" and link.bug is not None and link.bug.isVisible() and not opened)
    ask("notepad in front", "jester_window", action="focus", app="Notepad")
    u.SetWindowPos(int(link.bug.winId()), -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)      # above the others without the keyboard, wherever Windows put it
    time.sleep(1)
    spot = wintypes.RECT()
    u.GetWindowRect(int(link.bug.winId()), ctypes.byref(spot))
    where = link.bug.open_btn.mapTo(link.bug, link.bug.open_btn.rect().center())
    ratio = link.bug.devicePixelRatioF()
    at = (spot.left + (link.bug.geometry().x() - link.bug.frameGeometry().x() + where.x()) * ratio, spot.top + (link.bug.geometry().y() - link.bug.frameGeometry().y() + where.y()) * ratio)
    from jester_desktop.launcher import mine_at
    check("its button is there, above what is behind it", run(lambda: mine_at(*at)))
    ask("look at the whole screen", "jester_observe", area="screen", detail="image")
    wide, high = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    said = ask("press its button", "jester_act", places="thousandths", steps=[{"do": "click", "x": round(1000 * at[0] / wide), "y": round(1000 * at[1] / high)}])
    check("no agent presses it", said.get("state") == "failed" and not opened and link.bug is not None)      # its picture has a black area there, and the click is refused for that
    device = link.runner.device

    def straight():
        device.observe()
        x, y = device.map.from_input(*at)
        return device.perform({"action": "click", "target": {"x": 0.5, "y": 0.5}}, {"target": (round(x), round(y))})
    got = run(straight)
    print("straight at it:", got, flush=True)
    check("only you can press it", not got.ok and "only for the user" in got.error and not opened and link.bug is not None)
    link.bug.open_btn.click()
    check("your own click opens the form", len(opened) == 1 and "issues/new" in opened[0].toString() and link.bug is None)
    from jester_desktop import window_commands
    got = window_commands.run(("close", "taskmgr"), [], lambda: False)
    print("close:", got, flush=True)
    time.sleep(2)                                       # it disappears at once and ends a moment later
    check("closed", got.ok and not u.IsWindow(task))
    print("wrong:", wrong or "nothing", flush=True)
    c.proc.kill()
    os._exit(1 if wrong else 0)                         # Qt's own end isn't what is looked at here


HAND_OVER = """
import os, sys, time
from jester_desktop import elevate
print("can:", elevate.can(), "raised:", elevate.raised(), "kind:", elevate._kind(), flush=True)
t = time.monotonic()
print("start:", repr(elevate.start()), round(time.monotonic() - t, 1), "s", flush=True)
time.sleep(12)
"""


def handed_over(out: Path) -> bool:
    """One click on “Restart as administrator”. This machine's account already has these rights, so Windows starts it without its question;
    everything else is as on your PC: the other Jester waits for the first to end, finds the same home, and opens its windows."""
    home = tempfile.mkdtemp(prefix="jester-over-")
    from jester_desktop import native

    def windows():
        return [title for _, app, title in native.windows() if title.startswith("Jester")]
    first = subprocess.Popen([sys.executable, "-X", "utf8", "-c", HAND_OVER], env={**os.environ, "JESTER_HOME": home})
    time.sleep(10)
    early, t = windows(), time.monotonic()
    first.wait(30)
    while time.monotonic() - t < 60 and not windows():
        time.sleep(0.5)
    then = windows()
    print(f"while the first one was there: {early}; {round(time.monotonic() - t, 1)} s later: {then}; in its home: {sorted(p.name for p in Path(home).iterdir())}", flush=True)
    time.sleep(3)
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(out / "handed-over.png")
    except OSError as e:
        print("no picture:", e)
    subprocess.run(["powershell", "-NoProfile", "-c", "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'jester_desktop.cli app --after' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   capture_output=True)
    return not early and bool(then)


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
    over = handed_over(out)
    print("as it should be: the other Jester came after the first" if over else "WRONG: the other Jester", flush=True)
    return 0 if code == 0 and over else 1


if __name__ == "__main__":
    raise SystemExit(main())
