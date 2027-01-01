"""`jester measure`: how fast Jester starts on this computer, what it uses while it waits, and how long one look at the screen
takes. Nothing is sent anywhere and no model is called. The builds run it too, so a slower version is noticed."""

from __future__ import annotations

import os
import sys
import time
from typing import Any


def _mac_age() -> float | None:
    """Read our own process birth time from Darwin's PROC_PIDTBSDINFO."""
    import ctypes
    import struct

    # sys/proc_info.h, proc_bsdinfo. The two trailing uint64s are seconds
    # and microseconds since the epoch. Reject short or unfamiliar layouts.
    layout = struct.Struct("=12I16s32s6I2Q")
    data = ctypes.create_string_buffer(layout.size)
    read = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo
    read.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    read.restype = ctypes.c_int
    pid = os.getpid()
    if read(pid, 3, 0, data, layout.size) != layout.size:
        return None
    fields = layout.unpack(data.raw)
    sec, usec = fields[-2:]
    if fields[3] != pid or not sec or usec >= 1_000_000:
        return None
    age = time.time() - (sec + usec / 1_000_000)
    return age if age >= 0 else None


def since_start() -> float | None:
    """Seconds since the system started this program, so unpacking and Python itself count. None where it can't be told."""
    try:
        if sys.platform == "darwin":
            return _mac_age()
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            made, *rest = (wintypes.FILETIME() for _ in range(4))
            if not k.GetProcessTimes(wintypes.HANDLE(k.GetCurrentProcess()), *(ctypes.byref(x) for x in (made, *rest))):
                return None
            t = ((made.dwHighDateTime << 32) | made.dwLowDateTime) / 1e7 - 11644473600
            return max(0.0, time.time() - t)
        if sys.platform.startswith("linux"):
            with open("/proc/self/stat", encoding="ascii", errors="replace") as f:
                ticks = int(f.read().rsplit(")", 1)[1].split()[19])
            with open("/proc/uptime", encoding="ascii") as f:
                return max(0.0, float(f.read().split()[0]) - ticks / os.sysconf("SC_CLK_TCK"))
    except Exception:  # noqa: BLE001 - a number less, not an error
        pass
    return None


def memory_mb() -> float | None:
    """What only this program uses: "Memory" in the Windows task manager, the private part elsewhere."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                            *((n, ctypes.c_size_t) for n in ("peak", "working", "a", "b", "c", "d", "pagefile", "peakpagefile", "private"))]
            c = Counters()
            c.cb = ctypes.sizeof(c)
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            ok = k.K32GetProcessMemoryInfo(wintypes.HANDLE(k.GetCurrentProcess()), ctypes.byref(c), c.cb)
            return c.private / 1048576 if ok else None
        if sys.platform.startswith("linux"):
            with open("/proc/self/smaps_rollup", encoding="ascii") as f:
                return sum(int(ln.split()[1]) for ln in f if ln.startswith("Private_")) / 1024
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576
    except Exception:  # noqa: BLE001
        return None


def give_back() -> None:
    """After many pictures the C library holds on to far more memory than is in use. Linux and Mac can be asked to return it; Windows does so by itself."""
    try:
        import ctypes
        lib = ctypes.CDLL(None) if sys.platform != "win32" else None
        if sys.platform == "linux":
            lib.malloc_trim(0)                  # type: ignore[union-attr]
        elif sys.platform == "darwin":
            lib.malloc_zone_pressure_relief(None, ctypes.c_size_t(0))       # type: ignore[union-attr]
    except (OSError, AttributeError):
        pass                                    # another C library: nothing to ask


def _median(xs: list[float]) -> float:
    return sorted(xs)[len(xs) // 2]


SLOW_START_S = 10.0       # a start that takes longer says where it is stuck


def _where_if_slow() -> Any:
    """Print what every thread is doing if the start takes far too long: file, line and function names, nothing you wrote.
    A C thread does it, so it also works while something holds Python up. Returns what calls it off."""
    import faulthandler
    try:
        faulthandler.dump_traceback_later(SLOW_START_S, file=sys.stderr)
    except (AttributeError, OSError, RuntimeError, ValueError):        # a program without a console has no stderr
        return lambda: None
    return faulthandler.cancel_dump_traceback_later


def run(cfg: Any, idle_s: float = 15.0, say: Any = print) -> dict[str, float]:
    """The app as you would start it, without the microphone, hotkeys and connections (they would act on your computer)."""
    out: dict[str, float] = {}
    parts: list[tuple[str, float]] = []
    began = since_start()                # Python itself, unpacking and the settings
    if began is not None:
        parts.append(("load", began))
    last = time.perf_counter()

    def part(name: str) -> None:
        nonlocal last
        now = time.perf_counter()
        parts.append((name, now - last))
        last = now
    call_off = _where_if_slow()
    try:
        from .app import DesktopApp
        part("import")
        app = DesktopApp(cfg, resident=True)
        part("app")
    except BaseException:
        call_off()
        raise

    def show(name: str, value: float | None, text: str) -> None:
        if value is not None:
            out[name] = round(value, 3)
            say(text)
    try:
        try:
            app.add_tray()
            part("tray")
            app.session.show_ready()
            for _ in range(5):
                app.qapp.processEvents()
            part("pill")
            ready = since_start()
        finally:
            call_off()
        show("ready_s", ready, f"start        {ready or 0:.2f} s from the click to the pill")
        say("  of that    " + ", ".join(f"{name} {s:.2f} s" for name, s in parts))
        out.update((f"start_{name}_s", round(s, 3)) for name, s in parts)
        t = time.perf_counter()
        app.bar.open()
        app.qapp.processEvents()
        bar = (time.perf_counter() - t) * 1000
        app.bar.close()
        show("bar_ms", bar, f"command bar  {bar:.0f} ms to open")
        looks = []
        try:
            for _ in range(5):
                t = time.perf_counter()
                obs = app.session.device.observe()
                looks.append((time.perf_counter() - t) * 1000)
            show("look_ms", _median(looks), f"one look     {_median(looks):.0f} ms for the picture and {len(obs.elements)} parts of the screen")
        except Exception as e:  # noqa: BLE001 - no screen here
            say(f"one look     not possible here ({type(e).__name__})")
        cpu: dict[str, float] = {}

        def idle_ends() -> None:
            cpu["used"] = (time.process_time() - cpu["t"]) / max(time.monotonic() - cpu["at"], 1e-6) * 100
            app.qapp.quit()

        def idle_begins() -> None:                       # one after the other: two timers this close can change places
            cpu.update(t=time.process_time(), at=time.monotonic())
            app.later(int(idle_s * 1000), idle_ends)
        app.later(3000, idle_begins)
        app.later(int((idle_s + 20) * 1000), app.qapp.quit)      # whatever happens, not for ever
        end = time.monotonic() + idle_s + 20
        while "used" not in cpu and time.monotonic() < end:
            app.qapp.exec()                      # again, if something else ended it early
        show("idle_cpu", cpu.get("used"), f"waiting      {cpu.get('used', 0):.2f}% of one processor core")
        mb = memory_mb()
        show("idle_mb", mb, f"memory       {mb or 0:.0f} MB")
    finally:
        app.quit()
    return out


def opening(name: str, say: Any = print) -> dict[str, float]:
    """How long the list of apps takes to read, and an app to open. It really opens it."""
    from . import launcher

    t = time.perf_counter()
    n = len(launcher.installed_apps())
    read = (time.perf_counter() - t) * 1000
    say(f"apps         {read:.0f} ms to list {n} (once, in the background)")
    t = time.perf_counter()
    ok, msg = launcher.open_app(name)
    took = (time.perf_counter() - t) * 1000
    say(f"opening      {name}: {msg}, {took:.0f} ms")
    return {"apps_ms": round(read, 1), **({"open_ms": round(took, 1)} if ok else {})}


def hear(paths: list[str]) -> float | None:
    """How much of one core the listening for "Jester" takes, from recordings. None without the detector's files."""
    import wave

    from jester_core import wake
    try:
        ears = wake.LocalEars()
    except Exception:  # noqa: BLE001 - not downloaded
        return None
    used = length = 0.0
    for p in paths:
        with wave.open(p) as w:
            pcm = w.readframes(w.getnframes())
            length += w.getnframes() / w.getframerate()
        t = time.process_time()
        ears.hear(pcm)
        used += time.process_time() - t
    ears.close()
    return used / length * 100 if length else None
