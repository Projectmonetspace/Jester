"""How fast Jester is while it uses the computer: one checkout against another, on the same work, without a model.

    git worktree add ../jester-before 8b1297e
    uv run --all-packages python bench/real_use_speed.py --before ../jester-before --quick

"real" is this computer: its screen, its mouse and keyboard, and two windows this script opens (a form of its own and a
folder of made-up files). Windows only. "made up" is a drawn screen or a made-up folder, so only Jester's own work is timed.
The model is a script that answers at once: no key, no network, no cost, and nobody is asked to approve anything. What is
left is Jester's own time and the waits it makes on purpose, and those are shown apart.

Leave the mouse and keyboard alone while it runs. It types into its own form only, and stops if that window isn't in front.
Both checkouts take turns; the results of both must be the same. Everything it makes is removed at the end.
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


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def digest(x: Any) -> str:
    return hashlib.sha256(repr(x).encode("utf-8", "surrogatepass")).hexdigest()[:16]


# ------------------------------------------------------------------ one checkout, in a process of its own

class Child:
    def __init__(self, quick: bool) -> None:
        self.quick, self.rows = quick, {}

    def add(self, name: str, ms: list[float], cpu: float, kb: float | None, same: Any, note: str = "") -> None:
        self.rows[name] = {"ms": ms, "cpu": cpu, "kb": kb, "same": digest(same), "note": note,
                           "got": [str(x) for x in same] if isinstance(same, list) and len(same) < 1000 else [str(same)[:300]]}

    def time(self, name: str, fn: Callable[[], Any], n: int, same: Callable[[Any], Any], each: int = 1) -> Any:
        """fn() n times after one run that doesn't count, and up to three times more to see how much memory Python takes for it."""
        say(f"    {name}")
        out = fn()
        gc.collect()
        ms, c = [], time.process_time()
        for _ in range(n):
            t = now()
            out = fn()
            ms.append((now() - t) * 1000 / each)
        cpu = (time.process_time() - c) * 1000 / n / each
        kbs = []
        for _ in range(1 if name.startswith("real|") else 3):           # the least: now and then Python enlarges a table of its own
            gc.collect()
            tracemalloc.start()
            fn()
            kbs.append(tracemalloc.get_traced_memory()[1] / 1024)
            tracemalloc.stop()
        self.add(name, ms, cpu, min(kbs), same(out))
        return out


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

    n = 5 if c.quick else 12
    for what, send in (("no picture", "never"), ("with picture", "always")):
        got = c.time(f"made up|Work per action, {what}", lambda p=send: task(p), n, lambda x: x, each=8)
        assert got[:2] == ("done", 9), got[:2]
    c.time("made up|Has the screen changed?", lambda: (frames.dhash(img), frames.small_change(img, img)), n, lambda x: x)
    c.time("made up|Pack a picture for the model", lambda: frames.encode(img).b64, n, lambda x: x)
    files = Files([str(folder)])
    for what, args in (("by name", {"query": "report"}), ("everything", {"query": "*"}), ("by their text", {"query": "blue whale", "inside": True})):
        c.time(f"made up|Find files, {what}", lambda a=args: files.find(a), n, lambda x: x.replace(str(folder), ""))


def pill(c: Child) -> None:
    """How much of one processor core the pill takes while Jester thinks and acts."""
    from jester_desktop.hud.window import HudWindow
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])

    def spin(ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    w = HudWindow(reduce_motion=False)
    seconds = 2 if c.quick else 4
    for name, doc in (("thinks", {"state": "thinking", "text": "Thinking…", "task": "x"}),
                      ("acts", {"state": "acting", "text": "Click Open", "task": "x", "cursor": {"x": 300, "y": 500, "click": True}})):
        say(f"    real|The pill while Jester {name}")
        w.show_state(doc)
        spin(1500)
        t0, c0 = now(), time.process_time()
        spin(seconds * 1000)
        part = (time.process_time() - c0) / (now() - t0) * 1000         # ms of processor time for each second
        c.add(f"real|Pill while it {name}, each second", [part], part, None, (w.view.model.state, w.width(), w.height()))
    w.show_state({"state": "hidden"})
    spin(600)
    w.close()
    del app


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


def looks(c: Child, dev: Any, what: str) -> None:
    n = 6 if c.quick else 12
    dev.begin_task()
    try:
        first = dev.observe()
        c.rows[f"real|{what}: controls found on the very first look"] = {"count": len(first.elements)}
        c.rows[f"real|{what}: controls with an internal name"] = {"count": sum(bool(e.native_id) for e in first.elements)}
        c.time(f"real|{what}: read the controls", dev.a11y.snapshot, n, nodes)
        c.time(f"real|{what}: one whole look", dev.observe, n, shown)
        if what == "Form":
            c.time("real|Picture of the screen", dev.capturer.grab, n, lambda f: (f.image.size, f.image.mode))
    finally:
        dev.end_task()


def real_task(c: Child, hwnd: int, first: bool, again: int) -> None:
    """Fill in four things of the form through the whole of Jester, from the words to the last check."""
    from jester_core import config
    from jester_core.loop import Agent, AgentControl, NullInteraction
    from jester_core.providers.fake import FakeProvider
    from jester_core.providers.router import Router
    from jester_desktop.device import DesktopDevice

    cfg = config.load(None, {"roles": {"planner": ["fake:m"], "chooser": []}, "observation": {"send_image": "never"}})
    got: dict[str, list[float]] = {"start": [], "between": [], "type": [], "click": [], "cpu": [], "waits": []}
    ends = []
    waited = [0.0]
    sleep, control_sleep = time.sleep, AgentControl.sleep

    def slept(s: float) -> None:
        waited[0] += s if threading.current_thread().name == "jester-speed" else 0
        sleep(s)

    def paused(self: Any, s: float) -> bool:
        waited[0] += s
        return control_sleep(self, s)

    time.sleep, AgentControl.sleep = slept, paused  # type: ignore[assignment, method-assign]
    try:
        for _ in range(again):
            dev = DesktopDevice(cfg.desktop)
            did: list[tuple[str, float, float, float, float]] = []       # what, start, end, waited until then, waited after
            idle = [0.0]
            perform, ready = dev.perform, dev.make_ready

            def acted(a: Any, points: Any, perform: Any = perform, did: Any = did) -> Any:
                in_front(hwnd)
                t, w = now(), waited[0]
                r = perform(a, points)
                did.append((a["action"], t, now(), w, waited[0]))
                assert r.ok, r
                return r

            def yours(a: Any, ready: Any = ready, idle: Any = idle) -> bool:
                t = now()
                try:
                    return ready(a)
                finally:
                    idle[0] += now() - t

            dev.perform, dev.make_ready = acted, yours  # type: ignore[method-assign]

            def answer(req: Any, did: Any = did) -> str:
                def el(name: str) -> int:
                    m = re.search(r"\[?(\d+)\]?[^\n]*" + name + r"\b", req.messages[-1].text)
                    if m is None:
                        raise RuntimeError(f"{name} isn't in what the model is shown")
                    return int(m[1])
                steps = (lambda: {"action": "type", "target": {"element": el("Field 2")}, "text": "blue whale", "clear": True},
                         lambda: {"action": "click", "target": {"element": el("Open 5")}},
                         lambda: {"action": "type", "target": {"element": el("Field 7")}, "text": "green tea", "clear": True},
                         lambda: {"action": "click", "target": {"element": el("Open 10")}})
                a = steps[len(did)]() if len(did) < len(steps) else {"action": "done", "summary": "ok", "success": True}
                return json.dumps({"thought": "x", "plan": "y", "actions": [a]})

            res: list[Any] = []
            t0, c0 = now(), time.process_time()

            def work(dev: Any = dev, res: Any = res, answer: Any = answer) -> None:
                router = Router(cfg, providers={"fake": FakeProvider("fake", responder=answer)})
                res.append(Agent(cfg, dev, NullInteraction(), router, settle_s=0.35).run("fill in the form"))

            th = threading.Thread(target=work, name="jester-speed")
            th.start()
            th.join()
            if not res or res[0].status != "done":
                ends.append(("not done", res[0].status if res else "it stopped", len(did)))
                say(f"    the task ended early: {ends[-1]}")
                continue
            got["cpu"].append((time.process_time() - c0) * 1000 / len(did))
            got["start"].append((did[0][1] - t0) * 1000)
            for i, (what, start, end, before, after) in enumerate(did):
                got[what].append((end - start) * 1000)
                if i:
                    got["between"].append((start - did[i - 1][2]) * 1000)
                    got["waits"].append((before - did[i - 1][4]) * 1000)
            ends.append((res[0].status, res[0].steps, [d[0] for d in did], idle[0] > 0.5 * len(did) and "you used the mouse or keyboard"))
    finally:
        time.sleep, AgentControl.sleep = sleep, control_sleep  # type: ignore[method-assign]
    if first:
        c.add(FIRST, got["start"], got["cpu"][0] if got["cpu"] else 0, None, ends)
        return
    cpu = statistics.median(got["cpu"]) if got["cpu"] else 0
    c.add("real|Later tasks: the first action", got["start"], cpu, None, ends)
    note = f"of these, {statistics.median(got['waits']):.0f} ms are waits on purpose" if got["waits"] else ""
    c.add("real|Between two actions", got["between"], cpu, None, ends, note)
    c.add("real|Type into a field and check it", got["type"], cpu, None, ends)
    c.add("real|Click", got["click"], cpu, None, ends)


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


def child(out: Path, work: Path, quick: bool, real: bool, start: bool) -> None:
    c = Child(quick)
    import jester_core
    import jester_core.loop as loop
    say(f"    using {Path(jester_core.__file__).parents[2]}")
    if real:
        import jester_desktop.device as device
        import jester_desktop.runner  # noqa: F401 - the program has it loaded too when you give a task
        from jester_core import config
        hwnd = bring(TITLE)
        ready = getattr(loop, "warm", None)
        if ready is not None:                                           # as the program does, 2.5 s after it starts
            say("    getting ready, as the program does after its start")
            t, p = now(), time.process_time()

            def early() -> None:
                from jester_desktop.a11y import uia
                ready(config.load(None, {}))
                uia.warm()
            th = threading.Thread(target=early)
            th.start()
            th.join()
            c.rows["extra|getting ready"] = {"once": (now() - t) * 1000, "cpu": (time.process_time() - p) * 1000}
        say("    real|A task: fill in the form")
        real_task(c, hwnd, True, 1)
        if start:
            out.write_text(json.dumps(c.rows), encoding="utf-8")
            return
        real_task(c, hwnd, False, 2 if quick else 4)
        bring(TITLE)
        dev = device.DesktopDevice({})
        looks(c, dev, "Form")
        bring(work.name)
        looks(c, dev, "Folder window")
        pill(c)
    made_up(c, work / "files")
    c.rows["extra|peak"] = {"mb": peak_mb()}
    out.write_text(json.dumps(c.rows), encoding="utf-8")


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


def run(repo: Path, work: Path, quick: bool, real: bool, start: bool = False) -> dict[str, Any]:
    out = work / "out.json"
    out.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(repo / "core"), str(repo / "desktop"))), "PYTHONUTF8": "1",
           "JESTER_CONFIG_DIR": str(work / "config"), "JESTER_DATA_DIR": str(work / "data"), "JESTER_SPEC_DIR": str(repo / "spec")}
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", str(out), "--work", str(work)]
    subprocess.run(cmd + ["--quick"] * quick + ["--real"] * real + ["--start"] * start, env=env, check=True, cwd=work)
    return json.loads(out.read_text(encoding="utf-8"))


FIRST = "real|First task: its first action"


def table(got: dict[str, list[dict[str, Any]]], first: dict[str, list[dict[str, Any]]]) -> tuple[dict[str, Any], list[str]]:
    def both(xs: tuple[Any, Any], form: str) -> str:
        return "-" if None in xs else " -> ".join(form.format(x) for x in xs)

    def p95(ms: list[float]) -> str:
        return f" ({statistics.quantiles(ms, n=20)[-1]:.1f})" if len(ms) >= 20 else ""

    print(f"{'':<55}{'':>24}{'CPU ms':>17}{'Memory KB':>17}\n"
          f"{'Operation':<39}{'Before ms':>16}{'After ms':>16}{'Speedup':>8}{'before -> after':>17}{'before -> after':>17} Same")
    out: dict[str, Any] = {}
    wrong: list[str] = []
    for key in got["after"][0]:
        if key.startswith("extra|") or "count" in got["after"][0][key]:
            continue
        ms = {s: [x for r in got[s] for x in r[key]["ms"]] for s in got}
        more = {s: first[s] for s in got} if key == FIRST else {}
        ms = {s: ms[s] + [x for r in more.get(s, []) for x in r[key]["ms"]] for s in got}
        cpu, kb = ({s: (statistics.median(v) if None not in (v := [r[key][w] for r in got[s] + more.get(s, [])]) else None) for s in got} for w in ("cpu", "kb"))
        same = len({r[key]["same"] for side in got.values() for r in side}) == 1
        if not same:
            wrong.append(key)
        if not ms["before"] or not ms["after"]:
            print(f"{key.replace('|', ': '):<39}  no numbers: the task wasn't finished")
            out[key] = {"same": same}
            continue
        b, a = (statistics.median(ms[s]) for s in ("before", "after"))
        was, is_now = f"{b:.1f}{p95(ms['before'])}", f"{a:.1f}{p95(ms['after'])}"
        print(f"{key.replace('|', ': '):<39}{was:>16}{is_now:>16}{b / max(a, 0.001):>7.2f}x"
              f"{both((cpu['before'], cpu['after']), '{:.1f}'):>17}{both((kb['before'], kb['after']), '{:.0f}'):>17} {'yes' if same else 'NO'}")
        out[key] = {"before_ms": b, "after_ms": a, "all_ms": ms, "cpu_ms": cpu, "python_kb": kb, "same": same,
                    "note": {s: got[s][0][key]["note"] for s in got}}
    return out, wrong


def main() -> None:
    a = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    a.add_argument("--before", type=Path, help="folder of the older checkout")
    a.add_argument("--after", type=Path, default=Path(__file__).resolve().parents[1], help="folder of the newer one (this one)")
    a.add_argument("--quick", action="store_true", help="fewer repeats: for a slow computer")
    a.add_argument("--no-screen", action="store_true", help="only the made-up parts: opens no window, uses no mouse")
    a.add_argument("--json", type=Path, help="also save the numbers here")
    a.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    a.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    a.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    a.add_argument("--start", action="store_true", help=argparse.SUPPRESS)
    args = a.parse_args()
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]    # sent to a file, Windows can't write every letter
    if args.child:
        return child(args.child, args.work, args.quick, args.real, args.start)
    if not args.before:
        a.error("--before is needed")
    if not (args.before / "core" / "jester_core").is_dir():
        a.error(f"there is no Jester in {args.before.resolve()}")
    if code(args.before) == code(args.after):
        a.error("both folders hold the same code, so there is nothing to compare")
    real = WINDOWS and not args.no_screen
    if not real:
        say("Only the made-up parts" + ("" if WINDOWS else ": the real ones need Windows"))
    work = Path(tempfile.mkdtemp(prefix="jester-speed-")).resolve()
    got: dict[str, list[dict[str, Any]]] = {"before": [], "after": []}
    first: dict[str, list[dict[str, Any]]] = {"before": [], "after": []}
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
            say("Warming up: the first start after a while is slow for both, so these two don't count")
            for side in ("before", "after"):
                run(getattr(args, side).resolve(), work, args.quick, real, start=True)
            say("Starting each once or twice more")
            for side in ("after", "before") * (1 if args.quick else 2):
                first[side].append(run(getattr(args, side).resolve(), work, args.quick, real, start=True))
        turns = ("before", "after") if args.quick else ("before", "after", "after", "before")
        for i, side in enumerate(turns):
            say(f"Part {i + 1} of {len(turns)}: Jester {side} the changes ({now() - began:.0f} s so far)")
            got[side].append(run(getattr(args, side).resolve(), work, args.quick, real))
    finally:
        if form is not None:
            form.kill()
        if real:
            close(work.name)
        say("Finished. Removing the files\n")
        shutil.rmtree(work, ignore_errors=True)
    print(f"{platform.system()} {platform.release()}, {os.cpu_count()} processors, Python {platform.python_version()}, "
          f"{'quick' if args.quick else 'full'} run, {now() - began:.0f} s\n")
    result, wrong = table(got, first)
    print("\nMedians; the 95th percentile in brackets where there are 20 numbers or more. 'real' is this computer's screen, 'made up'\n"
          "a drawn one. The model is a script that answers at once, so no model, network or approval time is in any number. The CPU\n"
          "of the task rows is for one action, all of Jester together. Memory is the most Python took for it; pictures are kept\n"
          "outside Python and are only in the last line.")
    for key, row in got["after"][0].items():
        if "count" in row:
            print(f"{key.split('|')[1]}: {' / '.join(str(r[key]['count']) for r in got['before'])} before, "
                  f"{' / '.join(str(r[key]['count']) for r in got['after'])} after")
    for side in ("before", "after"):
        note = result.get("real|Between two actions", {}).get("note", {}).get(side)
        if note:
            print(f"Between two actions, {side}: {note}")
    if once := got["after"][0].get("extra|getting ready"):
        print(f"New work in the background, once after each start: {once['once']:.0f} ms ({once['cpu']:.0f} ms CPU)")
    print("Most memory of the whole program: " + ", ".join(
        f"{statistics.median(r['extra|peak']['mb'] for r in got[s]):.0f} MB {s}" for s in ("before", "after")))
    if args.json:
        args.json.write_text(json.dumps({"rows": result, "raw": got, "starts": first}, indent=1), encoding="utf-8")
    for key in wrong:
        b, n = (got[s][0][key]["got"] for s in ("before", "after"))
        print(f"\nNot the same: {key.split('|')[1]}\n" + "\n".join([ln[:300] for ln in difflib.unified_diff(b, n, "before", "after", "", "", 0)][:14]))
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
