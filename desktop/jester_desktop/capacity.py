"""Hardware limits on admission and during work, without an idle polling service."""
from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from pathlib import Path

from jester_core.providers.base import network_slow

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


PROFILES = ("economy", "balanced", "performance", "workstation")


def profile(cpu: str, cpus: int, total: int, policy: str = "auto") -> str:
    """Return a ceiling. Spare memory, load and battery still gate each parallel start."""
    if not cpu.strip() or any(name in cpu.casefold() for name in ("pentium", "celeron")):
        return "economy"
    tier = 0
    for i, (threads, gib) in enumerate(((4, 7.5), (8, 15.5), (12, 31.5)), 1):
        if cpus >= threads and total >= gib * GIB:
            tier = i
    if policy != "auto":
        tier = min(tier, PROFILES.index(policy) if policy in PROFILES else 0)
    return PROFILES[tier]


def swarm_problem(details: list[str] | None = None, *, orchestrator: bool = False,
                  policy: str = "auto", native: bool = False) -> str:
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
    detected = profile(cpu, cpus, total)
    active = profile(cpu, cpus, total, policy)
    if details is not None:
        setting = "Automatic" if policy == "auto" else f"{policy.title()} ceiling"
        details.append(f"{active.title()} profile · {setting} · Detected {detected.title()}\n"
                       f"{cpu} · {cpus} logical processors · {total/GIB:.1f} GiB usable · {available/GIB:.1f} GiB available")
    if "pentium" in cpu.casefold() or "celeron" in cpu.casefold():
        return "Swarm isn't supported on Pentium or Celeron PCs. Use “in the background, …” for one task."
    if active == "economy" and detected != "economy":
        return "Economy allows one background task. Change Hardware profile in Settings → Advanced."
    if native or orchestrator:
        feature = "Parallel desktop work" if native else "Orchestrator"
        if active == "balanced" and detected != "balanced":
            return f"{feature} needs the Performance profile. Change Hardware profile in Settings → Advanced."
    if (orchestrator or native) and (cpus < 8 or total < 15.5 * GIB or available < 6 * GIB):
        return (f"{feature} requires 8 logical processors, 15.5 GiB usable RAM and 6 GiB available. "
                "Try a regular Swarm pair or one background task.")
    # Windows reports usable memory, excluding RAM reserved by hardware.
    if cpus < MIN_CPU or total < (MIN_RAM - 0.5) * GIB:
        return (f"Swarm isn't supported on this PC ({cpus} logical processors, {total/GIB:.1f} GiB usable). "
                f"It needs {MIN_CPU} logical processors and about {MIN_RAM} GiB RAM. Use “in the background, …” for one task.")
    if available < MIN_FREE * GIB:
        return f"Swarm stays off. Close other apps until {MIN_FREE} GiB of RAM is available, or run one task."
    return ""


def early_limit(cfg) -> str:
    if cfg.browser.get("capacity") == "economy":
        return "Early opening is off under Economy. Change Hardware profile in Settings → Advanced."
    return early_problem()


def early_problem() -> str:
    """A second, continuous speech decoder is expensive on entry-level CPUs."""
    if sys.platform not in ("win32", "darwin", "linux"):
        return ""
    try:
        cpu = processor()
        cpus = logical_processors()
        total, free = memory()
    except (OSError, ImportError, ValueError, KeyError, AttributeError):
        cpu, cpus = "", 0
    if not cpu or not cpus:
        return "Early opening is off because Jester couldn't check the processor."
    if profile(cpu, cpus, total) == "economy" or free < GIB:
        return (f"Early opening is off to keep this PC responsive ({cpu}, {cpus} logical processors). "
                f"Early opening needs {MIN_CPU} logical processors, 7.5 GiB usable RAM and 1 GiB available. It stays off on Pentium and Celeron. "
                "You can still give commands normally.")
    return ""


def battery_percent() -> int | None:
    """Remaining charge only when discharging. Unknown or plugged in returns None."""
    try:
        if sys.platform == "win32":
            status = (ctypes.c_ubyte * 12)()
            if ctypes.windll.kernel32.GetSystemPowerStatus(status) and status[0] == 0 and status[2] <= 100:
                return int(status[2])
        elif sys.platform == "darwin":
            from .mac_power import remaining
            return remaining()
        elif sys.platform == "linux":
            for supply in Path("/sys/class/power_supply").glob("BAT*"):
                try:
                    if (supply / "status").read_text().strip() == "Discharging":
                        charge = int((supply / "capacity").read_text())
                        if 0 <= charge <= 100:
                            return charge
                except (OSError, ValueError):
                    continue
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _mac_ticks() -> tuple[int, int] | None:
    # Darwin HOST_CPU_LOAD_INFO, CPU_STATE_USER, SYSTEM, IDLE, NICE.
    lib = ctypes.CDLL(None)
    host = lib.mach_host_self()
    stats = (ctypes.c_uint32 * 4)()
    count = ctypes.c_uint32(len(stats))
    try:
        if lib.host_statistics(host, 3, stats, ctypes.byref(count)) or count.value != len(stats):
            return None
        return stats[2], sum(stats)
    finally:
        lib.mach_port_deallocate(ctypes.c_uint32.in_dll(lib, "mach_task_self_"), host)


def cpu_ticks() -> tuple[int, int] | None:
    """System idle and total ticks. Sampling at task boundaries avoids a blocking sleep."""
    try:
        if sys.platform == "win32":
            idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
            if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                return idle.value, kernel.value + user.value
        elif sys.platform == "darwin":
            return _mac_ticks()
        elif sys.platform == "linux":
            with Path("/proc/stat").open() as f:
                fields = list(map(int, f.readline().split()[1:9]))
            return fields[3], sum(fields)
    except (AttributeError, OSError, ValueError, IndexError):
        pass
    return None


def linux_graphics(root: Path) -> tuple[int, int] | None:
    """Read matching busy and dedicated VRAM counters on already active DRM devices."""
    sample = None
    try:
        cards = list(root.iterdir())
    except OSError:
        return None
    for card in cards:
        if not card.name.startswith("card") or not card.name[4:].isdigit():
            continue
        device = card / "device"
        try:
            if (device / "power/runtime_status").read_text().strip() != "active":
                continue
            busy = int((device / "gpu_busy_percent").read_text())
            used = int((device / "mem_info_vram_used").read_text())
            total = int((device / "mem_info_vram_total").read_text())
        except (OSError, ValueError):
            continue
        if 0 <= busy <= 100 and total > 0 and 0 <= used <= total:
            current = busy, used * 100 // total
            # Do not combine a busy first device with a full second device.
            if busy >= 95 and current[1] >= 90:
                return current
            if sample is None or busy > sample[0]:
                sample = current
    return sample


def graphics() -> tuple[int, int | None] | None:
    """(busy, own video memory used) in percent of the busiest card; the memory is None where it is the computer's own."""
    from . import gpu
    return (linux_graphics(Path("/sys/class/drm")) if sys.platform == "linux" else None) or gpu.sample()


class Admission:
    """One per session. Active work may slow new admissions, never revoke an approval."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.previous: tuple[int, int] | None = None
        self.sampled = -1.0
        self.until = 0.0
        self.reason = ""
        self.slow_at: float | None = None
        self.free: int | None = None
        self.memory_at = self.graphics_at = float("-inf")
        self._graphics_lock = threading.Lock()
        self.graphics_note = ""

    def report_ui_delay(self, seconds: float) -> None:
        """Reuse task-count events. Never block the GUI on a worker's hardware sample."""
        if seconds < 0.5 or not self._lock.acquire(blocking=False):
            return
        try:
            now = time.monotonic()
            if now >= self.until:
                self.reason = "Jester's window was slow to respond. Reducing parallel work temporarily."
            self.until = max(self.until, now + 10)
        finally:
            self._lock.release()

    def report_response(self, ms: float) -> None:
        """Use observed model calls only. One slow response does not limit a different job."""
        if ms <= 0:
            return
        with self._lock:
            now = time.monotonic()
            if ms < 10000:
                self.slow_at = None
            else:
                if self.slow_at is not None and now - self.slow_at <= 60:
                    self.until = now + 10
                    self.reason = "Two slow model responses. Reducing parallel work temporarily."
                self.slow_at = now

    def _research_graphics(self) -> bool:
        """Called on worker threads only. No GUI lock held during driver reads."""
        # Simultaneous readers should share a fast probe, not lose half a
        # second to the resource wait loop because another reader got here first.
        if not self._graphics_lock.acquire(timeout=0.02):
            return False
        try:
            now = time.monotonic()
            if now - self.graphics_at < 5:
                return True
            sample = graphics()
            self.graphics_at = now
            self.graphics_note = ""
            if sample is not None:
                busy, used = sample
                self.graphics_note = f"Last research sample · GPU {busy}% busy · " + (
                    "uses the computer's memory" if used is None else f"VRAM {used}% used")
                if busy >= 95 and used is not None and used >= 90:
                    with self._lock:
                        self.reason = "GPU and video memory busy. Reducing parallel work temporarily."
                        self.until = max(self.until, now + 10)
            return True
        finally:
            self._graphics_lock.release()

    def research_slots(self, policy: str) -> int:
        """Prioritize one reader when pressure rises. Sample only at active task boundaries."""
        if policy == "economy" or not self._research_graphics():
            return 1
        with self._lock:
            if self._sample(policy, True):
                return 1
            if self.free is None:
                return 3  # the initial hardware check just passed
            if self.free < 6 * GIB:
                return 1
            return 3 if self.free >= 8 * GIB else 2

    def light_slots(self, policy: str) -> int:
        """How many small jobs without a screen or a model (a file to write) may run at once. Read only when one is waiting."""
        try:
            with self._lock:
                if self._sample(policy, True):
                    return 1
            tier = PROFILES.index(profile(processor(), logical_processors(), memory()[0], policy))
        except (OSError, ValueError, ImportError, KeyError, AttributeError):
            return 1
        return tier + 1

    def site_slots(self, policy: str) -> int:
        """How many websites may be read at once for a list of businesses: 2, 4, 6 or 8 (bench/site_workers.py), and 2 while the
        computer is busy, its battery is low or the connection slow. Read only while such a list is made."""
        try:
            tier = PROFILES.index(profile(processor(), logical_processors(), memory()[0], policy))
            with self._lock:
                if tier and self._sample(policy, True):
                    return 2
        except (OSError, ValueError, ImportError, KeyError, AttributeError):
            return 2
        return 2 * tier + 2

    def check(self, policy: str, *, active: bool = False) -> str:
        with self._lock:
            return self._sample(policy, active)

    def _sample(self, policy: str, active: bool) -> str:
        if policy == "economy":
            return "Economy mode allows one background task. Choose Automatic in Advanced settings for parallel work."
        now = time.monotonic()
        if active and now - self.memory_at < 2:
            return self.reason if now < self.until else ""
        if active:
            self.memory_at = now
            try:
                _, self.free = memory()
            except (OSError, ValueError, ImportError, KeyError, AttributeError):
                self.free = 0
            if self.free < MIN_FREE * GIB:
                self.reason = "Low available memory. Waiting before adding background work."
                self.until = now + 10
            if network_slow():
                self.reason = "Slow connection to your model provider. Reducing parallel work temporarily."
                self.until = now + 10
        charge = battery_percent()
        if charge is not None and charge <= 20:
            self.reason = "Battery at 20% or less. Connect power before starting parallel work."
            self.until = now + 10
        if self.sampled < 0 or now - self.sampled >= 1:
            ticks = cpu_ticks()
            if self.previous and ticks and now - self.sampled <= 30:
                total = ticks[1] - self.previous[1]
                idle = ticks[0] - self.previous[0]
                if total > 0 and 0 <= idle <= total * 0.05:
                    self.reason = "Processor busy. Wait a few seconds or use one background task."
                    self.until = now + 10
            self.previous, self.sampled = ticks, now
        return self.reason if now < self.until else ""
