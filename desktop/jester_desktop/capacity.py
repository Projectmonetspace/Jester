"""One desktop memory snapshot on explicit swarm requests. No polling or hardware inventory."""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

GIB = 1024**3
MIN_CPU = 4
MIN_RAM = 8
MIN_FREE = 3


def _mac_value(key: bytes, value: ctypes.Array | ctypes.c_uint64) -> None:
    size = ctypes.c_size_t(ctypes.sizeof(value))
    if ctypes.CDLL(None).sysctlbyname(key, ctypes.byref(value), ctypes.byref(size), None, 0):
        raise OSError("Cannot read hardware information")


def _mac_memory() -> tuple[int, int]:
    import mmap
    total = ctypes.c_uint64()
    _mac_value(b"hw.memsize", total)
    # HOST_VM_INFO starts with the free, active and inactive page counts.
    # Count reclaimable inactive pages, but never compressed or wired pages.
    lib = ctypes.CDLL(None)
    host = lib.mach_host_self()
    stats = (ctypes.c_uint32 * 32)()
    count = ctypes.c_uint32(len(stats))
    try:
        if lib.host_statistics(host, 2, stats, ctypes.byref(count)) or count.value < 3:
            raise OSError("Cannot read available memory")
    finally:
        lib.mach_port_deallocate(ctypes.c_uint32.in_dll(lib, "mach_task_self_"), host)
    return total.value, (stats[0] + stats[2]) * mmap.PAGESIZE


def memory() -> tuple[int, int]:
    if sys.platform == "darwin":
        return _mac_memory()
    if sys.platform == "linux":
        info = {line.split(":")[0]: int(line.split()[1]) * 1024
                for line in Path("/proc/meminfo").read_text().splitlines()
                if line.startswith(("MemTotal:", "MemAvailable:"))}
        total, free = info["MemTotal"], info["MemAvailable"]
        limit = Path("/sys/fs/cgroup/memory.max")
        if limit.exists() and (value := limit.read_text().strip()).isdigit():
            used = int(limit.with_name("memory.current").read_text())
            total, free = min(total, int(value)), min(free, max(0, int(value) - used))
        return total, free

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
    if sys.platform == "darwin":
        name = ctypes.create_string_buffer(256)
        _mac_value(b"machdep.cpu.brand_string", name)
        return name.value.decode(errors="replace").strip().casefold()
    if sys.platform == "linux":
        with Path("/proc/cpuinfo").open() as f:
            for line in f:
                key, _, value = line.partition(":")
                if key.strip() in ("model name", "Hardware"):
                    return value.strip().casefold()
        return os.uname().machine.casefold()
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip().casefold()


def logical_processors() -> int:
    count = getattr(os, "process_cpu_count", os.cpu_count)() or 0
    if sys.platform == "linux":
        count = min(count, len(os.sched_getaffinity(0)))
        limit = Path("/sys/fs/cgroup/cpu.max")
        if limit.exists():
            quota, period = limit.read_text().split()
            if quota.isdigit() and int(period) > 0:
                count = min(count, max(1, int(quota) // int(period)))
    return count


def swarm_problem(details: list[str] | None = None, *, orchestrator: bool = False) -> str:
    if sys.platform not in ("win32", "darwin", "linux"):
        return "Swarm is available on Windows, macOS and Linux. Use “in the background, …” for one task."
    try:
        cpus = logical_processors()
        cpu = processor()
        total, available = memory()
    except (OSError, ImportError, ValueError, KeyError, AttributeError):
        cpu, cpus, total, available = "", 0, 0, 0
    if not cpu or not cpus or not total or not 0 <= available <= total:
        return "Swarm stays off because Jester couldn't check this PC. Use “in the background, …” for one task."
    if details is not None:
        details.append(f"{cpu} · {cpus} logical processors · {total/GIB:.1f} GiB usable · {available/GIB:.1f} GiB available")
    if "pentium" in cpu or "celeron" in cpu:
        return "Swarm isn't supported on Pentium or Celeron PCs. Use “in the background, …” for one task."
    if orchestrator and (cpus < 8 or total < 15.5 * GIB or available < 6 * GIB):
        return ("Orchestrator requires 8 logical processors, 15.5 GiB usable RAM and 6 GiB available. "
                "Try a regular Swarm pair or one background task.")
    # Windows reports usable memory, excluding RAM reserved by hardware.
    if cpus < MIN_CPU or total < (MIN_RAM - 0.5) * GIB:
        return (f"Swarm isn't supported on this PC ({cpus} logical processors, {total/GIB:.1f} GiB usable). "
                f"It needs {MIN_CPU} logical processors and about {MIN_RAM} GiB RAM. Use “in the background, …” for one task.")
    if available < MIN_FREE * GIB:
        return f"Swarm stays off. Close other apps until {MIN_FREE} GiB of RAM is available, or run one task."
    return ""


def early_problem() -> str:
    """A second, continuous speech decoder is expensive on entry-level CPUs."""
    if sys.platform not in ("win32", "darwin", "linux"):
        return ""
    try:
        cpu = processor()
        cpus = logical_processors()
    except (OSError, ImportError, ValueError, KeyError, AttributeError):
        cpu, cpus = "", 0
    if not cpu or not cpus:
        return "Early opening is off because Jester couldn't check the processor."
    if "pentium" in cpu or "celeron" in cpu or cpus < MIN_CPU:
        return (f"Early opening is off to keep this PC responsive ({cpu}, {cpus} logical processors). "
                f"The second speech decoder needs at least {MIN_CPU} logical processors and is disabled on Pentium and Celeron. "
                "You can still give commands normally.")
    return ""
