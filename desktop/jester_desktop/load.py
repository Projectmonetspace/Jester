"""What makes this computer slow right now: the busiest programs, memory, disk and battery. Read when asked, never in the background.

One reading takes about a second, because a share of time needs two looks. Names of programs and numbers only: no titles, no files, no command lines.
Windows: the system's own list of processes, which also counts programs with administrator rights. Linux: /proc. macOS: ps.
"""
from __future__ import annotations

import ctypes as ct
import logging
import os
import shutil
import struct
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import capacity

log = logging.getLogger(__name__)
MB, GB = 1 << 20, 1 << 30
TOP = 8


@dataclass
class Process:
    name: str
    busy_s: float           # processor time since it started
    memory: int             # bytes it holds itself (Linux and macOS: also what it shares)
    moved: int | None = None    # bytes read and written since it started


# ------------------------------------------------------------------ the list of processes

_ENTRY = 256        # SYSTEM_PROCESS_INFORMATION without its threads, 64 bit


def from_windows(raw: bytes, base: int) -> dict[tuple[int, int], Process]:
    """What NtQuerySystemInformation wrote at the address `base`. The key holds the start time, as a number is used again."""
    out, at = {}, 0
    while at + _ENTRY <= len(raw):
        step, own, made, user, kernel, size, name = (*struct.unpack_from("<I4xq", raw, at), *struct.unpack_from("<qqq", raw, at + 32),
                                                     *struct.unpack_from("<H6xQ", raw, at + 56))
        pid, (read, wrote) = struct.unpack_from("<Q", raw, at + 80)[0], struct.unpack_from("<qq", raw, at + 232)
        if pid:                                         # 0 is the time nobody uses
            start = name - base
            text = raw[start:start + size].decode("utf-16-le", "replace") if 0 <= start <= len(raw) - size else ""
            out[pid, made] = Process(text[:-4] if text.casefold().endswith(".exe") else text, (user + kernel) / 1e7, own, read + wrote)
        if not step:
            break
        at += step
    return out


def _windows() -> dict[tuple[int, int], Process]:
    ask = ct.WinDLL("ntdll").NtQuerySystemInformation           # type: ignore[attr-defined]
    ask.argtypes, ask.restype = [ct.c_int, ct.c_void_p, ct.c_ulong, ct.POINTER(ct.c_ulong)], ct.c_ulong
    size = ct.c_ulong(1 << 19)
    for _ in range(6):
        room = ct.create_string_buffer(size.value)
        got = ask(5, room, len(room), ct.byref(size))           # SystemProcessInformation
        if not got:
            return from_windows(room.raw[:size.value], ct.addressof(room))
        if got != 0xC0000004:                                   # STATUS_INFO_LENGTH_MISMATCH: more were started meanwhile
            break
        size.value += 1 << 16
    raise OSError("Windows doesn't list its processes")


def _linux(root: Path = Path("/proc")) -> dict[tuple[int, int], Process]:
    out, tick, page = {}, os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    for d in root.iterdir():
        if not d.name.isdigit():
            continue
        try:
            head, _, rest = (d / "stat").read_text(errors="replace").rpartition(")")
            f = rest.split()
            out[int(d.name), int(f[19])] = Process(head.partition("(")[2], (int(f[11]) + int(f[12])) / tick, int(f[21]) * page)
        except (OSError, ValueError, IndexError):
            continue                                            # it has just ended
    return out


def from_ps(text: str) -> dict[tuple[int, int], Process]:
    """Lines of `ps -Aceo pid=,time=,rss=,comm=`: 312 1:02.50 20480 Google Chrome"""
    out = {}
    for row in text.splitlines():
        try:
            pid, spent, kb, name = row.split(None, 3)
            days, _, clock = spent.rpartition("-")
            s = 0.0
            for part in clock.split(":"):
                s = s * 60 + float(part)
            out[int(pid), 0] = Process(name.strip(), s + int(days or 0) * 86400, int(kb) * 1024)
        except ValueError:
            continue
    return out


def _mac() -> dict[tuple[int, int], Process]:
    return from_ps(subprocess.run(["ps", "-Aceo", "pid=,time=,rss=,comm="], capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"}).stdout)


def processes() -> dict[tuple[int, int], Process]:
    return _windows() if sys.platform == "win32" else _mac() if sys.platform == "darwin" else _linux()


# ------------------------------------------------------------------ the rest

class _Disk:
    """How much of the time the disks have something to do, as the Task Manager says it. Windows only."""

    def __init__(self) -> None:
        self._pdh = ct.WinDLL("pdh")                            # type: ignore[attr-defined]
        self._query, self._idle = ct.c_void_p(), ct.c_void_p()
        self._ok = not self._pdh.PdhOpenQueryW(None, None, ct.byref(self._query)) and not self._pdh.PdhAddEnglishCounterW(
            self._query, ct.c_wchar_p(r"\PhysicalDisk(_Total)\% Idle Time"), None, ct.byref(self._idle)) and not self._pdh.PdhCollectQueryData(self._query)

    def percent(self) -> int | None:
        from .gpu import _Value
        v = _Value()
        try:
            if not self._ok or self._pdh.PdhCollectQueryData(self._query) or self._pdh.PdhGetFormattedCounterValue(self._idle, 0x200, None, ct.byref(v)) or v.status not in (0, 1):
                return None
            return round(min(100.0, max(0.0, 100 - v.number)))
        finally:
            self._pdh.PdhCloseQuery(self._query)


def _power() -> dict[str, Any]:
    """Windows: on battery, and whether its battery saver slows everything down."""
    if sys.platform != "win32":
        return {}
    got = (ct.c_ubyte * 12)()
    if not ct.windll.kernel32.GetSystemPowerStatus(got) or got[0] not in (0, 1):        # type: ignore[attr-defined]
        return {}
    return {"power": ("battery" if got[0] == 0 else "plugged in") + (", battery saver on" if got[3] & 1 else "")}


def _up_days() -> float | None:
    try:
        if sys.platform == "win32":
            ct.windll.kernel32.GetTickCount64.restype = ct.c_uint64                     # type: ignore[attr-defined]
            return ct.windll.kernel32.GetTickCount64() / 86_400_000                     # type: ignore[attr-defined]
        if sys.platform == "linux":
            return float(Path("/proc/uptime").read_text().split()[0]) / 86400
    except (OSError, ValueError, IndexError):
        pass
    return None


def programs(before: dict[tuple[int, int], Process], after: dict[tuple[int, int], Process], seconds: float, cpus: int) -> list[dict[str, Any]]:
    """Every program with all its processes together. Percent of the whole computer, as the Task Manager counts."""
    found: dict[str, list[float]] = {}
    for key, p in after.items():
        old = before.get(key)
        sums = found.setdefault(p.name or "System", [0.0, 0.0, 0.0, 0.0])
        sums[0] += max(0.0, p.busy_s - (old.busy_s if old else p.busy_s))
        sums[1] += p.memory
        sums[2] += max(0, p.moved - old.moved) if old and p.moved is not None and old.moved is not None else 0
        sums[3] += 1
    return [{"app": n[:60], "processor_percent": round(min(100.0, 100 * busy / max(0.05, seconds) / max(1, cpus)), 1), "memory_mb": round(mem / MB),
             **({"moved_mb_s": round(moved / MB / max(0.05, seconds), 1)} if moved >= MB / 10 else {}), **({"processes": int(k)} if k > 1 else {})}
            for n, (busy, mem, moved, k) in found.items()]


def most(rows: list[dict[str, Any]], top: int = TOP) -> list[dict[str, Any]]:
    """Those that use the most of anything, the busiest first."""
    keep: list[dict[str, Any]] = []
    for key, least in (("processor_percent", 1), ("memory_mb", 50), ("moved_mb_s", 1)):
        keep += [r for r in sorted(rows, key=lambda r: -r.get(key, 0))[:top] if r.get(key, 0) >= least and r not in keep]
    return sorted(keep, key=lambda r: (-r["processor_percent"], -r["memory_mb"]))


def read(hidden: Callable[[str], bool] = lambda name: False, cancelled: Callable[[], bool] = lambda: False, seconds: float = 1.0) -> dict[str, Any] | None:
    """What to tell. Programs that are `hidden` are only counted. None: cancelled."""
    disk = None
    if sys.platform == "win32":
        try:
            disk = _Disk()
        except (OSError, AttributeError):
            log.debug("no counters for the disks", exc_info=True)
    ticks, before, began = capacity.cpu_ticks(), processes(), time.perf_counter()
    while (left := began + seconds - time.perf_counter()) > 0 and not cancelled():
        time.sleep(min(0.05, left))
    later, after, took = capacity.cpu_ticks(), processes(), time.perf_counter() - began
    busy = disk.percent() if disk is not None else None
    if cancelled():
        return None
    out: dict[str, Any] = {"measured_s": round(took, 1)}
    if ticks and later and later[1] > ticks[1]:
        out["processor_percent"] = round(100 * (1 - (later[0] - ticks[0]) / (later[1] - ticks[1])))
    try:
        total, free = capacity.memory()
        out["memory"] = {"percent": round(100 * (total - free) / total), "used_gb": round((total - free) / GB, 1), "total_gb": round(total / GB, 1)}
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        pass
    place = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/")
    out["disk"] = {**({"busy_percent": busy} if busy is not None else {}), "free_gb": round(place.free / GB, 1), "total_gb": round(place.total / GB, 1)}
    out |= _power()
    if (days := _up_days()) is not None:
        out["running_for_days"] = round(days, 1)
    rows = programs(before, after, took, os.cpu_count() or 1)
    named = [r for r in rows if not hidden(r["app"])]
    out["programs"] = most(named)
    if out["programs"] and (rest := most([r for r in rows if hidden(r["app"])])):
        out["not_named"] = f"{len(rest)} more, which the user doesn't share"
    return out
