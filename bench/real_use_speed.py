"""How fast Jester is while it uses the computer: one checkout against another, on the same work, without a model.

    git worktree add ../jester-before 8b1297e
    uv run --all-packages python bench/real_use_speed.py --before ../jester-before --quick

"real" is this computer: its screen, its mouse and keyboard, and two windows this script opens (a form of its own and a
folder of made-up files). Windows only. "made up" is a drawn screen or a made-up folder, so only Jester's own work is timed.
The model is a script that answers at once: no key, no network, no cost, and nobody is asked to approve anything. What is
left is Jester's own time and the waits it makes on purpose, and those are shown apart.

Leave the mouse and keyboard alone while it runs. It types into its own form only, and stops if that window isn't in front.
Both checkouts are open at the same time and take turns at every single measurement, so a slow moment of the computer hits both.
Their results must be the same. Everything it makes is removed at the end.
"""

from __future__ import annotations

import argparse
import copy
import ctypes
import difflib
import gc
import hashlib
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

WINDOWS = sys.platform == "win32"
TITLE = "Jester speed test form"
FORM = """
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$f = New-Object Windows.Forms.Form -Property @{ Text = 'TITLE'; Width = 1000; Height = 420; StartPosition = 'Manual'; Location = '10,120' }
for ($i = 0; $i -lt 60; $i++) {
  switch ($i % 5) {
    0 { $c = New-Object Windows.Forms.Button -Property @{ Text = "Open $i" } }
    1 { $c = New-Object Windows.Forms.Label -Property @{ Text = "Label number $i" } }
    2 { $c = New-Object Windows.Forms.TextBox -Property @{ AccessibleName = "Field $i" } }
    3 { $c = New-Object Windows.Forms.CheckBox -Property @{ Text = "Choice $i" } }
    4 { $c = New-Object Windows.Forms.Label -Property @{ Text = "Note $i" } }
  }
  $c.Left = 8 + ($i % 8) * 120; $c.Top = 8 + [math]::Floor($i / 8) * 40; $c.Width = 112; $c.Height = 24
  $f.Controls.Add($c)
}
[Windows.Forms.Application]::Run($f)
"""
now = time.perf_counter


def cpu_clock() -> Callable[[], float]:
    """Milliseconds of processor time of this process so far. Windows' usual clock for it moves in steps of 16 ms and misses short
    bursts of work, so there its count of processor cycles is used, against what the processor counts in a known time."""
    if not WINDOWS:
        return lambda: time.process_time() * 1000
    k = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    k.GetCurrentProcess.restype = k.GetCurrentThread.restype = ctypes.c_void_p
    k.QueryProcessCycleTime.argtypes = k.QueryThreadCycleTime.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    n = ctypes.c_uint64()

    def cycles(ask: Any, handle: Any) -> int:
        ask(handle, ctypes.byref(n))
        return n.value

    rates = []
    for _ in range(9):                                                  # the most: in the others something else ran in between
        t, c = now(), cycles(k.QueryThreadCycleTime, k.GetCurrentThread())
        while now() - t < 0.01:
            pass
        rates.append((cycles(k.QueryThreadCycleTime, k.GetCurrentThread()) - c) / (now() - t) / 1000)
    return lambda: cycles(k.QueryProcessCycleTime, k.GetCurrentProcess()) / max(rates)


cpu_ms: Callable[[], float] = lambda: time.process_time() * 1000        # a child puts the exact one here


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def digest(x: Any) -> str:
    return hashlib.sha256(repr(x).encode("utf-8", "surrogatepass")).hexdigest()[:16]


# ------------------------------------------------------------------ one checkout, in a process of its own

class Child:
    """Does what the other process asks, one measurement at a time."""

    def __init__(self, work: Path) -> None:
        self.work = work
        self.ops: dict[str, tuple[Callable[[], Any], Callable[[Any], Any], int]] = {}
        self.dev: Any = None
        self.window: Any = None
        self.frames = 0

    def op(self, name: str, fn: Callable[[], Any], same: Callable[[Any], Any], each: int = 1) -> None:
        self.ops[name] = (fn, same, each)

    # what can be asked for

    def once(self, name: str) -> dict[str, Any]:
        fn, same, each = self.ops[name]
        gc.collect()
        c, t = cpu_ms(), now()
        out = fn()
        ms, cpu = (now() - t) * 1000 / each, (cpu_ms() - c) / each
        got = same(out)
        return {"ms": ms, "cpu": cpu, "same": digest(got), "found": len(getattr(out, "nodes", None) or getattr(out, "elements", None) or ()),
                "got": [str(x)[:300] for x in got] if isinstance(got, list) and len(got) < 1000 else [str(got)[:300]]}

    def memory(self, name: str) -> dict[str, Any]:
        fn, kbs = self.ops[name][0], []
        for _ in range(1 if name.startswith("real|") else 3):           # the least: now and then Python enlarges a table of its own
            gc.collect()
            tracemalloc.start()
            fn()
            kbs.append(tracemalloc.get_traced_memory()[1] / 1024)
            tracemalloc.stop()
        return {"kb": min(kbs)}

    def start(self, real: bool) -> dict[str, Any]:
        import jester_core.loop as loop
        if not real:
            made_up(self, self.work / "files")
            return {}
        import jester_desktop.device as device
        import jester_desktop.runner  # noqa: F401 - the program has it loaded too when you give a task
        from jester_core import config
        self.dev = device.DesktopDevice({})
        made_up(self, self.work / "files")
        for what in ("Form", "Folder window"):
            self.op(f"real|{what}: read the controls", self.dev.a11y.snapshot, nodes)
            self.op(f"real|{what}: one whole look", self.dev.observe, shown)
        self.op("real|Picture of the screen", self.dev.capturer.grab, lambda f: (f.image.size, f.image.mode))
        ready = getattr(loop, "warm", None)
        if ready is None:
            return {}
        t, p = now(), cpu_ms()                               # as the program does, 2.5 s after it starts

        def early() -> None:
            from jester_desktop.a11y import uia
            ready(config.load(None, {}))
            uia.warm()
        th = threading.Thread(target=early)
        th.start()
        th.join()
        return {"ms": (now() - t) * 1000, "cpu": cpu_ms() - p}

    def front(self, title: str) -> dict[str, Any]:
        return {"hwnd": bring(title)}

    def begin(self) -> dict[str, Any]:
        self.dev.begin_task()
        return {}

    def end(self) -> dict[str, Any]:
        self.dev.end_task()
        return {}

    def task(self, hwnd: int, actions: int) -> dict[str, Any]:
        return real_task(hwnd, actions)

    def pill(self, state: str, seconds: float) -> dict[str, Any]:
        return pill(self, state, seconds)

    def peak(self) -> dict[str, Any]:
        return {"mb": peak_mb()}

    def serve(self) -> None:
        import jester_core
        out, sys.stdout = sys.stdout, sys.stderr                         # nothing else may write between the answers
        for line in sys.stdin:
            ask = json.loads(line)
            print(json.dumps(getattr(self, ask.pop("do"))(**ask) | {"from": str(Path(jester_core.__file__).parents[2])}), file=out, flush=True)
        if self.window is not None:
            self.window.close()


def drawn(n: int = 120) -> Any:
    """A made-up mail program: n controls and a picture of them."""
    from jester_core.datatypes import Element
    from PIL import Image, ImageDraw
    r = random.Random(1)
    words = "Invoice Lunch Friday Report Budget Meeting notes Project plan Quarterly review Order 10432 shipped Holiday photos".split()
    els = []
    for i in range(1, n + 1):
        role = ["button", "list_item", "text", "link", "text_field", "tab"][i % 6]
        els.append(Element(i, role, ((i % 8) * 165 + 5, (i // 8) * 44 + 10, 150, 36), name=" ".join(r.choices(words, k=3 + i % 5)) + f" {i}",
                           value="some typed text" if role == "text_field" else "", clickable=role != "text",
                           editable=role == "text_field", native_id=f"id{i}"))
    img = Image.new("RGB", (1366, 768), (246, 247, 250))
    d = ImageDraw.Draw(img)
    for e in els:
        x, y, w, h = e.bounds
        d.rectangle((x, y, x + w, y + h), fill=(220, 228, 255) if e.clickable else (255, 255, 255), outline=(120, 120, 140))
        d.text((x + 4, y + 10), e.name[:24], fill=(20, 20, 30))
    return els, img


def made_up(c: Child, folder: Path) -> None:
    from jester_core import config
    from jester_core.datatypes import ActionResult, Observation
    from jester_core.loop import Agent, NullInteraction
    from jester_core.observe import frames
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_core.tools.files import Files

    els, img = drawn()
    pictures = []
    for i in range(9):                                                  # something else happens on each
        pictures.append(img.copy())
        pictures[-1].paste((200, 28 * i, 30), (0, 700, 40 + 80 * i, 760))

    class Device:
        platform = "desktop"
        step = 0

        def observe(self) -> Any:
            now_there = [copy.copy(e) for e in els]
            now_there[2].name = f"Page {self.step}"
            return Observation("desktop", 1366, 768, now_there, app="mail", window_title="Inbox", image=pictures[self.step].copy())

        def perform(self, action: Any, points: Any) -> Any:
            self.step += 1
            return ActionResult(True)

    script = [{"thought": "x", "plan": "y", "actions": [{"action": "click", "target": {"element": 1 + 3 * i}, "reason": "Open"},
                                                        {"action": "click", "target": {"element": 8 + 3 * i}, "reason": "Next"}]}
              for i in range(4)] + [{"actions": [{"action": "done", "summary": "ok", "success": True}]}]

    def task(send: str) -> Any:
        cfg = config.load(None, {"roles": {"planner": ["fake:demo"], "chooser": []}, "observation": {"send_image": send}})
        fake = FakeProvider(script=[json.dumps(s) for s in script])
        res = Agent(cfg, Device(), NullInteraction(), Router(cfg, providers={"fake": fake}), settle_s=0).run("open the mails one after another")
        return res.status, res.steps, [[(m.role, m.text, [i.data_b64 for i in m.images]) for m in q.messages]
                                       for q in fake.requests]

    def done(got: Any) -> Any:
        assert got[:2] == ("done", 9), got[:2]
        return got

    for what, send in (("no picture", "never"), ("with picture", "always")):
        c.op(f"made up|Work per action, {what}", lambda p=send: task(p), done, each=8)
    c.op("made up|Has the screen changed?", lambda: (frames.dhash(img), frames.small_change(img, img)), lambda x: x)
    c.op("made up|Pack a picture for the model", lambda: frames.encode(img).b64, lambda x: x)
    files = Files([str(folder)])
    for what, args in (("by name", {"query": "report"}), ("everything", {"query": "*"}), ("by their text", {"query": "blue whale", "inside": True})):
        c.op(f"made up|Find files, {what}", lambda a=args: files.find(a), lambda x: x.replace(str(folder), ""))


PILL = {"thinks": {"state": "thinking", "text": "Thinking…", "task": "x"},
        "acts": {"state": "acting", "text": "Click Open", "task": "x", "cursor": {"x": 300, "y": 500, "click": True}}}


def pill(c: Child, state: str, seconds: float) -> dict[str, Any]:
    """How much of one processor core the pill takes while Jester thinks or acts."""
    from jester_desktop.hud.window import HudWindow
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    if c.window is None:
        c.app = QApplication.instance() or QApplication(["speed", "-platform", "windows:dpiawareness=2"])  # type: ignore[attr-defined]
        frame = HudWindow._frame

        def counted(self: Any, *a: Any) -> Any:
            c.frames += 1
            return frame(self, *a)
        HudWindow._frame = counted  # type: ignore[method-assign]
        c.window = HudWindow(reduce_motion=False)

    def spin(s: float) -> None:
        loop = QEventLoop()
        QTimer.singleShot(int(s * 1000), loop.quit)
        loop.exec()

    c.window.show_state(PILL[state])
    spin(1.5)
    c.frames = 0
    t0, c0 = now(), cpu_ms()
    spin(seconds)
    part, frames = (cpu_ms() - c0) / (now() - t0), c.frames / (now() - t0)   # ms of processor time for each second
    size = (c.window.view.model.state, c.window.width(), c.window.height())
    c.window.show_state({"state": "hidden"})
    spin(0.8)
    return {"ms": part, "cpu": part, "same": digest(size), "got": [str(size)], "frames": frames}


# ------------------------------------------------------------------ Windows itself

def bring(title: str) -> int:
    """Put our window in front with a click on its title bar. Anything else in front: stop, nothing is typed."""
    from jester_desktop import native
    from pynput.mouse import Button, Controller
    end = time.monotonic() + 90
    while not (got := [h for h, _, t in native.windows() if title in t]):
        if time.monotonic() > end:
            raise SystemExit(f"The window “{title}” didn't open")
        time.sleep(0.3)
    time.sleep(1)
    u, _ = native._win()
    u.SetWindowPos(got[0], -1, 0, 0, 0, 0, 3)
    x0, y0, x1, _ = native._rect(got[0])
    mouse = Controller()
    mouse.position = ((x0 + x1) // 2, y0 + 12)
    mouse.click(Button.left)
    time.sleep(0.8)
    in_front(got[0])
    return got[0]


def in_front(hwnd: int) -> None:
    if ctypes.WinDLL("user32").GetForegroundWindow() != ctypes.c_int(hwnd).value:  # type: ignore[attr-defined]
        raise SystemExit("Another window came to the front, so nothing more is done. Close other windows and leave the mouse and "
                         "keyboard alone, then run it again")


def nodes(snap: Any) -> list[Any]:
    """Everything but native_id, Windows' internal name for a control: the newer client gives it for more of them, so it is counted."""
    return [(n.role, n.bounds, n.name, n.value, n.description, n.enabled, n.focused, n.editable, n.checked, n.password, n.selected)
            for n in snap.nodes]


def shown(obs: Any) -> list[Any]:
    return [{k: v for k, v in e.to_dict().items() if k != "native_id"} for e in obs.elements] + [obs.app, obs.image.size, obs.image.mode]


def real_task(hwnd: int, actions: int) -> dict[str, Any]:
    """Fill in up to four things of the form through the whole of Jester, from the words to the last check."""
    from jester_core import config
    from jester_core.loop import Agent, AgentControl, NullInteraction
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop.device import DesktopDevice

    cfg = config.load(None, {"roles": {"planner": ["fake:m"], "chooser": []}, "observation": {"send_image": "never"}})
    did: list[tuple[str, float, float, float, float]] = []               # what, start, end, waited until then, waited after
    waited, why = [0.0], [""]
    sleep, control_sleep = time.sleep, AgentControl.sleep

    def slept(s: float) -> None:
        waited[0] += s if threading.current_thread().name == "jester-speed" else 0
        sleep(s)

    def paused(self: Any, s: float) -> bool:
        waited[0] += s
        return control_sleep(self, s)

    dev = DesktopDevice(cfg.desktop)
    perform = dev.perform

    def acted(a: Any, points: Any) -> Any:
        in_front(hwnd)
        t, w = now(), waited[0]
        r = perform(a, points)
        did.append((a["action"], t, now(), w, waited[0]))
        assert r.ok, r
        return r

    dev.perform = acted  # type: ignore[method-assign]

    def answer(req: Any) -> str:
        def el(name: str) -> int:
            m = re.search(r"\[?(\d+)\]?[^\n]*" + name + r"\b", req.messages[-1].text)
            if m is None:
                why[0] = f"{name} isn't in what the model is shown"
                raise RuntimeError(why[0])
            return int(m[1])
        steps = (lambda: {"action": "type", "target": {"element": el("Field 2")}, "text": "blue whale", "clear": True},
                 lambda: {"action": "click", "target": {"element": el("Open 5")}},
                 lambda: {"action": "type", "target": {"element": el("Field 7")}, "text": "green tea", "clear": True},
                 lambda: {"action": "click", "target": {"element": el("Open 10")}})[:actions]
        a = steps[len(did)]() if len(did) < len(steps) else {"action": "done", "summary": "ok", "success": True}
        return json.dumps({"thought": "x", "plan": "y", "actions": [a]})

    res: list[Any] = []

    def work() -> None:
        router = Router(cfg, providers={"fake": FakeProvider("fake", responder=answer)})
        res.append(Agent(cfg, dev, NullInteraction(), router, settle_s=0.35).run("fill in the form"))

    time.sleep, AgentControl.sleep = slept, paused  # type: ignore[assignment, method-assign]
    try:
        t0, c0 = now(), cpu_ms()
        th = threading.Thread(target=work, name="jester-speed")
        th.start()
        th.join()
        cpu = cpu_ms() - c0
    finally:
        time.sleep, AgentControl.sleep = sleep, control_sleep  # type: ignore[method-assign]
    if not res or res[0].status != "done":
        return {"failed": why[0] or (f"it ended with {res[0].status}" if res else "it stopped")}
    after = list(zip(did, did[1:]))
    return {"start": (did[0][1] - t0) * 1000, "cpu": cpu / len(did), "between": [(b[1] - a[2]) * 1000 for a, b in after],
            "waits": [(b[3] - a[4]) * 1000 for a, b in after], "end": digest((res[0].status, res[0].steps, [d[0] for d in did])),
            **{kind: [(d[2] - d[1]) * 1000 for d in did if d[0] == kind] for kind in ("type", "click")}}


def peak_mb() -> float:
    if not WINDOWS:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [(f"n{i}", ctypes.c_size_t) for i in range(8)]
    k = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    m = Counters(cb=ctypes.sizeof(Counters))
    k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(m), m.cb)
    return m.n0 / 1048576                                               # PeakWorkingSetSize


# ------------------------------------------------------------------ both checkouts

def make(work: Path, quick: bool) -> None:
    r = random.Random(3)
    shown = work / work.name                                            # the folder window shows this one
    shown.mkdir()
    for i in range(40):
        (shown / f"Report {i:03}.txt").write_text("x", encoding="utf-8")
    base = work / "files"
    base.mkdir()
    for d in range(20):
        (base / f"Folder {d:02}").mkdir()
    for i in range(1000 if quick else 4000):
        p = base / f"Folder {i % 20:02}" / f"{('Report', 'photo', 'Notes')[i % 3]} {i:05}{('.txt', '.jpg', '.md')[i % 3]}"
        p.write_text("a blue whale" if i % 50 == 0 else "nothing much", encoding="utf-8")
        t = 1_700_000_000 + r.randrange(200) * 3600
        os.utime(p, (t, t))


def code(repo: Path) -> str:
    """Which code this is, to notice when both folders hold the same."""
    h = hashlib.sha256()
    for p in sorted(p for part in ("core/jester_core", "desktop/jester_desktop") for p in (repo / part).rglob("*.py")):
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


SIDES = ("before", "after")


class Jester:
    """One checkout, open in a process of its own."""

    def __init__(self, repo: Path, work: Path, real: bool) -> None:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(repo / "core"), str(repo / "desktop"))), "PYTHONUTF8": "1",
               "JESTER_CONFIG_DIR": str(work / "config"), "JESTER_DATA_DIR": str(work / "data"), "JESTER_SPEC_DIR": str(repo / "spec")}
        self.p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child", str(work)], env=env, cwd=work,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.ready = self("start", real=real)
        if Path(self.ready["from"]) != repo:
            raise SystemExit(f"It used {self.ready['from']} in place of {repo}")

    def __call__(self, do: str, **args: Any) -> dict[str, Any]:
        assert self.p.stdin and self.p.stdout
        try:
            self.p.stdin.write(json.dumps({"do": do, **args}) + "\n")
            self.p.stdin.flush()
        except OSError:
            pass
        line = self.p.stdout.readline()
        if not line:
            self.p.wait(30)
            raise SystemExit("It stopped early: the reason is above")
        return json.loads(line)

    def quit(self) -> None:
        assert self.p.stdin
        try:
            self.p.stdin.close()
            self.p.wait(15)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()


class Rows:
    """What was measured, in pairs: number i of one side was taken right beside number i of the other."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, dict[str, Any]]] = {}

    def add(self, name: str, side: str, ms: float | list[float], cpu: float, same: str, got: list[str] | None = None, found: int = 0) -> None:
        r = self.rows.setdefault(name, {s: {"ms": [], "cpu": [], "same": [], "found": [], "got": {}, "kb": None} for s in SIDES})[side]
        r["got"].setdefault(same, got or [])
        r["found"].append(found)
        r["ms"] += ms if isinstance(ms, list) else [ms]
        r["cpu"].append(cpu)
        r["same"].append(same)


def part_of(some: list[str], every: list[str]) -> bool:
    """Is this list of controls the other one, stopped before the end? The numbers don't count, they are given out afterwards. Nor do
    labels: when a window has more than 150 controls they are left out first, so a list that stopped early can have more of them."""
    def usable(lines: list[str]) -> list[str]:
        return [re.sub(r"^\{'id': \d+, ", "{", x)[:250] for x in lines if "'clickable': False" not in x]
    a, b = usable(some), iter(usable(every))
    return len(some) <= len(every) and all(x in b for x in a)                 # in the same order


def fewer(r: dict[str, dict[str, Any]]) -> bool:
    """After gave one and the same answer every time, and before gave that too or only a part of it."""
    b, a = r["before"], r["after"]
    if len(set(a["same"])) != 1 or not a["found"][0]:
        return False
    every = a["got"][a["same"][0]]
    return all(x == a["same"][0] or n == 0 or part_of(b["got"][x], every) for x, n in zip(b["same"], b["found"]))


def turns(n: int) -> list[tuple[str, ...]]:
    return [SIDES if i % 2 == 0 else SIDES[::-1] for i in range(n)]


def measure(repos: dict[str, Path], work: Path, quick: bool, real: bool, controls: bool, rows: Rows, failed: list[str], began: float) -> dict[str, Any]:
    def part(text: str) -> None:
        say(f"{now() - began:4.0f} s  {text}")

    def task(j: Jester, side: str, hwnd: int, first: bool, count: bool = True) -> None:
        r = j("task", hwnd=hwnd, actions=1 if first else 4)
        if "failed" in r:
            failed.append(f"{side}, {'first task' if first else 'later task'}: {r['failed']}")
            say(f"        {failed[-1]}")
            return
        if not count:
            return
        rows.add("real|First task: its first action" if first else "real|Later tasks: the first action", side, r["start"], r["cpu"], r["end"])
        if not first:
            for name, what in (("Between two actions", "between"), ("Type into a field and check it", "type"), ("Click", "click")):
                rows.add(f"real|{name}", side, r[what], r["cpu"], r["end"])
            waits[side] += r["waits"]

    def ops(names: list[str], n: int) -> None:
        for name in names:
            part(name.replace("|", ": "))
            for side in SIDES:
                both[side]("once", name=name)                            # doesn't count
            for pair in turns(n):
                for side in pair:
                    r = both[side]("once", name=name)
                    rows.add(name, side, r["ms"], r["cpu"], r["same"], r["got"], r["found"])
            for side in SIDES:
                rows.rows[name][side]["kb"] = both[side]("memory", name=name)["kb"]

    waits: dict[str, list[float]] = {s: [] for s in SIDES}
    extra: dict[str, Any] = {"waits": waits, "ready": [], "first look": {}, "peak": {}, "frames": {s: [] for s in SIDES}}
    both: dict[str, Jester] = {}
    hwnd = 0
    try:
        if real and not controls:
            for i, pair in enumerate([SIDES, *turns(3 if quick else 6)]):
                part("Start Jester and do one thing (this time doesn't count)" if i == 0 else f"Start Jester and do one thing, {i} of {3 if quick else 6}")
                for side in pair:
                    j = Jester(repos[side], work, True)
                    try:
                        if side == "after" and "ms" in j.ready:
                            extra["ready"].append((j.ready["ms"], j.ready["cpu"]))
                        task(j, side, j("front", title=TITLE)["hwnd"], True, count=i > 0)
                    finally:
                        j.quit()
        part("Open both")
        both = {side: Jester(repos[side], work, real) for side in SIDES}
        if real:
            hwnd = both["before"]("front", title=TITLE)["hwnd"]
            n = 3 if quick else 8
            for i, pair in enumerate([] if controls else [SIDES, *turns(n)]):
                part("A task: fill in the form " + ("(this time doesn't count)" if i == 0 else f"({i} of {n})"))
                for side in pair:
                    task(both[side], side, hwnd, False, count=i > 0)
            for what, title in (("Form", TITLE), ("Folder window", work.name)):
                both["before"]("front", title=title)
                for side in SIDES:
                    both[side]("begin")
                extra["first look"][what] = {side: both[side]("once", name=f"real|{what}: one whole look")["found"] for side in SIDES}
                ops([f"real|{what}: read the controls", f"real|{what}: one whole look"] + ["real|Picture of the screen"] * (what == "Form"), 10 if quick else 30)
                for side in SIDES:
                    both[side]("end")
            for state in () if controls else PILL:
                part(f"real: the pill while Jester {state}")
                for pair in turns(2 if quick else 5):
                    for side in pair:
                        r = both[side]("pill", state=state, seconds=2)
                        rows.add(f"real|Pill while it {state}, each second", side, r["ms"], r["cpu"], r["same"], r["got"])
                        extra["frames"][side].append(r["frames"])
        for side in SIDES:
            extra["peak"][side] = both[side]("peak")["mb"]
        ops([] if controls else [f"made up|{x}" for x in ("Work per action, no picture", "Work per action, with picture", "Has the screen changed?",
                                      "Pack a picture for the model", "Find files, by name", "Find files, everything", "Find files, by their text")],
            8 if quick else 25)
    finally:
        for j in both.values():
            j.quit()
    return extra


def table(rows: Rows) -> tuple[dict[str, Any], list[str]]:
    def both(xs: list[Any], form: str) -> str:
        return "-" if None in xs else " -> ".join(form.format(x) for x in xs)

    def p95(ms: list[float]) -> str:
        return f" ({statistics.quantiles(ms, n=20)[-1]:.1f})" if len(ms) >= 20 else ""

    print(f"{'':<69}{'Middle half':>13}{'CPU ms':>17}{'Memory KB':>16}\n"
          f"{'Operation':<38}{'Before ms':>16}{'After ms':>15} Speedup{'of the pairs':>13}{'before -> after':>17}{'before -> after':>17} Same")
    out: dict[str, Any] = {}
    wrong: list[str] = []
    for key, r in rows.rows.items():
        b, a = (r[s]["ms"] for s in SIDES)
        title = key.replace("|", ": ")
        if not a or not b:
            print(f"{title:<38}  no numbers: the task wasn't finished")
            continue
        same = len({x for s in SIDES for x in r[s]["same"]}) == 1
        if not same:
            wrong.append(key)
        mb, ma = statistics.median(b), statistics.median(a)
        pairs = sorted(x / max(y, 0.001) for x, y in zip(b, a))
        q = statistics.quantiles(pairs, n=4, method="inclusive") if len(pairs) > 1 else pairs * 3
        cpu, kb = [statistics.fmean(r[s]["cpu"]) for s in SIDES], [r[s]["kb"] for s in SIDES]
        print(f"{title:<38}{f'{mb:.1f}' + p95(b):>16}{f'{ma:.1f}' + p95(a):>15}{mb / max(ma, 0.001):>7.2f}x{f'{q[0]:.2f}-{q[2]:.2f}':>13}"
              f"{both(cpu, '{:.1f}'):>17}{both(kb, '{:.0f}'):>17} {'yes' if same else 'more *' if fewer(r) else 'NO'}")
        out[key] = {"before_ms": mb, "after_ms": ma, "pairs": [q[0], q[2]], "cpu_ms": cpu, "python_kb": kb, "same": same, "found": {s: r[s]["found"] for s in SIDES}, "all_ms": {s: r[s]["ms"] for s in SIDES}}
    return out, wrong


def main() -> None:
    a = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    a.add_argument("--before", type=Path, help="folder of the older checkout")
    a.add_argument("--after", type=Path, default=Path(__file__).resolve().parents[1], help="folder of the newer one (this one)")
    a.add_argument("--quick", action="store_true", help="fewer repeats: for a slow computer")
    a.add_argument("--no-screen", action="store_true", help="only the made-up parts: opens no window, uses no mouse")
    a.add_argument("--controls", action="store_true", help="only how it reads the two windows: about a minute")
    a.add_argument("--json", type=Path, help="also save the numbers here")
    a.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = a.parse_args()
    if args.child:
        global cpu_ms
        cpu_ms = cpu_clock()
        return Child(args.child).serve()
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]    # sent to a file, Windows can't write every letter
    if not args.before:
        a.error("--before is needed")
    repos = {side: getattr(args, side).resolve() for side in SIDES}
    if not (repos["before"] / "core" / "jester_core").is_dir():
        a.error(f"there is no Jester in {repos['before']}")
    if code(repos["before"]) == code(repos["after"]):
        a.error("both folders hold the same code, so there is nothing to compare")
    real = WINDOWS and not args.no_screen
    if args.controls and not real:
        a.error("--controls needs a Windows screen")
    if not real:
        say("Only the made-up parts" + ("" if WINDOWS else ": the real ones need Windows"))
    work = Path(tempfile.mkdtemp(prefix="jester-speed-")).resolve()
    rows, failed = Rows(), []
    form = None
    began = now()
    try:
        say("Making small files")
        make(work, args.quick)
        if real:
            say("Opening a form and a folder window. Please leave the mouse and keyboard alone until it says it is finished")
            script = work / "form.ps1"
            script.write_text(FORM.replace("TITLE", TITLE), encoding="utf-8")
            form = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)])
            os.startfile(str(work / work.name))  # type: ignore[attr-defined]
        extra = measure(repos, work, args.quick, real, args.controls, rows, failed, began)
    finally:
        if form is not None:
            form.kill()
        if real:
            close(work.name)
        say("Finished. Removing the files\n")
        shutil.rmtree(work, ignore_errors=True)
    print(f"{platform.system()} {platform.release()}, {os.cpu_count()} processors, Python {platform.python_version()}, "
          f"{'quick' if args.quick else 'full'} run, {now() - began:.0f} s\n")
    result, wrong = table(rows)
    print("\nMedians; the 95th percentile in brackets where there are 20 numbers or more. Both take turns; 'middle half of the pairs' is how\n"
          "much the speedup varies from turn to turn: if 1.00 lies inside it, there may be no difference. 'real' is this computer's\n"
          "screen, 'made up' a drawn one. The model is a script that answers at once, so no model, network or approval time is in any\n"
          "number. The CPU of the task rows is for one action, all of Jester together. Memory is the most Python took for it; pictures are\n"
          "kept outside Python and are only in the last line.")
    for what, n in extra["first look"].items():
        print(f"{what}: controls found on the first look: {n['before']} before, {n['after']} after")
    for side, w in extra["waits"].items():
        if w:
            print(f"Between two actions, {side}: {statistics.median(w):.0f} ms of it are waits on purpose")
    if extra["frames"]["after"]:
        print("The pill moved " + ", ".join(f"{statistics.median(f):.0f} times a second {s}" for s, f in extra["frames"].items()))
    if extra["ready"]:
        print("New work in the background, once after each start: {:.0f} ms ({:.0f} ms CPU)".format(*map(statistics.median, zip(*extra["ready"]))))
    print("Most memory of the whole program: " + ", ".join(f"{mb:.0f} MB {s}" for s, mb in extra["peak"].items()))
    for text in failed:
        print(f"A task that failed, not counted: {text}")
    if args.json:
        args.json.write_text(json.dumps({"rows": result, "extra": extra, "failed": failed}, indent=1), encoding="utf-8")
    for key in wrong:
        r = rows.rows[key]
        name = key.split("|")[1]
        print(f"\n{'* ' if fewer(r) else 'Not the same: '}{name}")
        for side in SIDES:
            if any(r["before"]["found"] + r["after"]["found"]):
                print(f"  {side}: " + ", ".join(f"{n} controls {c}x" for n, c in Counter(r[side]["found"]).most_common()))
        if fewer(r):
            print("  Before stopped 0.8 s after it began, also if the window had only just answered, and then Jester saw only some of its\n"
                  "  controls, or none. After gave the same full list every time, and every control that before found is in it, in the same\n"
                  "  order.")
            continue
        usual = Counter(r["after"]["same"]).most_common(1)[0][0]
        for side in SIDES:
            for other, lines in r[side]["got"].items():
                if other != usual:
                    print(f"  {side}, {r[side]['same'].count(other)}x, against what after found most often:")
                    print("\n".join([*difflib.unified_diff(r["after"]["got"][usual], lines, "usual", side, "", "", 0)][2:12]))
    wrong = [key for key in wrong if not fewer(rows.rows[key])]
    if wrong:
        sys.stdout.flush()
        raise SystemExit(f"\n{len(wrong)} results differ")


def close(title: str) -> None:
    """The folder window this script opened, and no other: its name is made up."""
    u = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    u.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    PROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)  # type: ignore[attr-defined]
    buf = ctypes.create_unicode_buffer(512)

    def one(h: int, _: Any) -> int:
        u.GetWindowTextW(ctypes.c_void_p(h), buf, 512)
        if title in buf.value:
            u.PostMessageW(h, 0x10, 0, 0)                               # WM_CLOSE
        return 1
    u.EnumWindows(PROC(one), None)
    time.sleep(1)


if __name__ == "__main__":
    main()
