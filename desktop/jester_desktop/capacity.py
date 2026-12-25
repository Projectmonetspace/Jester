"""One Windows memory snapshot on explicit swarm requests. No polling or hardware inventory."""
from __future__ import annotations

import ctypes
import os
import sys

GIB = 1024**3
MIN_CPU = 4
MIN_RAM = 8
MIN_FREE = 3


def memory() -> tuple[int, int]:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                    ("other", ctypes.c_uint64 * 5)]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return status.total, status.available


def processor() -> str:
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip().casefold()


def swarm_problem() -> str:
    if sys.platform != "win32":
        return "Swarm is available on Windows only. Use “in the background, …” for one task."
    try:
        cpus = getattr(os, "process_cpu_count", os.cpu_count)() or 0
        cpu = processor()
        total, available = memory()
    except (OSError, ImportError):
        cpu, cpus, total, available = "", 0, 0, 0
    if not cpu or not cpus or not total:
        return "Swarm stays off because Jester couldn't check this PC. Use “in the background, …” for one task."
    if "pentium" in cpu or "celeron" in cpu:
        return "Swarm isn't supported on Pentium or Celeron PCs. Use “in the background, …” for one task."
    # Windows reports usable memory, excluding RAM reserved by hardware.
    if cpus < MIN_CPU or total < (MIN_RAM - 0.5) * GIB:
        return (f"Swarm isn't supported on this PC ({cpus} logical processors, {total/GIB:.1f} GiB usable). "
                f"It needs {MIN_CPU} logical processors and about {MIN_RAM} GiB RAM. Use “in the background, …” for one task.")
    if available < MIN_FREE * GIB:
        return f"Swarm stays off. Close other apps until {MIN_FREE} GiB of RAM is available, or run one task."
    return ""
