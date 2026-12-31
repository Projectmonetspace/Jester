"""How busy the graphics card is and how full its memory: read when asked, by a worker, never in the background.

(busy in percent, video memory used in percent) of the busiest card. The second is None where the graphics chip uses the
computer's own memory, which is watched separately. None: this computer doesn't say. A card that is asleep is not woken up.

Windows: the counters behind Task Manager (PDH) and the size of the memory (DXGI). macOS: IOAccelerator's statistics.
Linux: what the open drivers write under /sys/class/drm (capacity.linux_graphics), or NVIDIA's own library.
"""
from __future__ import annotations

import ctypes as ct
import logging
import re
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
Sample = tuple[int, "int | None"]
OWN_MEMORY = 1 << 30        # less than this of its own: the chip works in the computer's memory
OLD_S = 60.0                # a first reading older than this says little about now


def worst(cards: list[Sample]) -> Sample | None:
    """The card with the most to do. Never one card's work with another's memory."""
    full = [c for c in cards if c[0] >= 95 and (c[1] or 0) >= 90]
    return max(full or cards, default=None, key=lambda c: c[0])


# ------------------------------------------------------------------ Windows

_ENGINE = re.compile(r"luid_0x([0-9a-f]+)_0x([0-9a-f]+)_phys_(\d+)_eng_(\d+)", re.I)
_LUID = re.compile(r"luid_0x([0-9a-f]+)_0x([0-9a-f]+)_phys_(\d+)", re.I)


def from_counters(engines: list[tuple[str, float]], memory: list[tuple[str, float]], sizes: dict[tuple[int, int], int]) -> Sample | None:
    """engines: one entry per program and engine, in percent; memory: bytes in use per card; sizes: bytes each card has of its own."""
    load: dict[tuple[int, int], dict[tuple[str, str], float]] = defaultdict(lambda: defaultdict(float))
    for name, value in engines:
        if m := _ENGINE.search(name):
            load[int(m[1], 16), int(m[2], 16)][m[3], m[4]] += max(0.0, value)       # all programs together, engine by engine
    used: dict[tuple[int, int], float] = defaultdict(float)
    for name, value in memory:
        if m := _LUID.search(name):
            used[int(m[1], 16), int(m[2], 16)] += value
    cards: list[Sample] = []
    for card, by_engine in load.items():
        size = sizes.get(card, 0)
        cards.append((min(100, round(max(by_engine.values()))),
                      min(100, round(used[card] * 100 / size)) if size >= OWN_MEMORY and card in used else None))
    return worst(cards)


class _Desc(ct.Structure):
    _fields_ = [("name", ct.c_uint16 * 128), ("vendor", ct.c_uint32), ("device", ct.c_uint32), ("subsystem", ct.c_uint32),
                ("revision", ct.c_uint32), ("video", ct.c_size_t), ("system", ct.c_size_t), ("shared", ct.c_size_t),
                ("low", ct.c_uint32), ("high", ct.c_int32), ("flags", ct.c_uint32)]


def _dxgi_sizes() -> dict[tuple[int, int], int]:
    """Bytes of its own memory for each card, by the number the counters use for it."""
    def method(obj: ct.c_void_p, i: int, *args: Any) -> Any:
        table = ct.cast(ct.cast(obj, ct.POINTER(ct.c_void_p))[0], ct.POINTER(ct.c_void_p))
        return ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *args)(table[i])           # type: ignore[attr-defined]

    iid = (ct.c_ubyte * 16).from_buffer_copy(bytes.fromhex("78ae0a776ff2ba4da829253c83d1b387"))      # IDXGIFactory1
    factory = ct.c_void_p()
    if ct.WinDLL("dxgi").CreateDXGIFactory1(iid, ct.byref(factory)) < 0:         # type: ignore[attr-defined]
        return {}
    found = {}
    try:
        for i in range(16):
            card = ct.c_void_p()
            if method(factory, 12, ct.c_uint32, ct.POINTER(ct.c_void_p))(factory, i, ct.byref(card)) != 0:   # EnumAdapters1
                break
            try:
                d = _Desc()
                if method(card, 10, ct.POINTER(_Desc))(card, ct.byref(d)) == 0 and not d.flags & 2:          # GetDesc1; 2: software
                    found[d.high & 0xFFFFFFFF, d.low] = int(d.video)
            finally:
                method(card, 2)(card)                                            # Release
    finally:
        method(factory, 2)(factory)
    return found


class _Value(ct.Structure):
    _fields_ = [("status", ct.c_uint32), ("number", ct.c_double)]


class _Item(ct.Structure):
    _fields_ = [("name", ct.c_wchar_p), ("value", _Value)]


class WindowsCards:
    """A share of time needs two readings. The first is kept until the next time somebody asks; nothing runs in between."""

    MORE = 0x800007D2       # PDH_MORE_DATA

    def __init__(self) -> None:
        self._pdh = ct.WinDLL("pdh")                                            # type: ignore[attr-defined]
        for name in ("PdhOpenQueryW", "PdhAddEnglishCounterW", "PdhCollectQueryData", "PdhGetFormattedCounterArrayW", "PdhCloseQuery"):
            getattr(self._pdh, name).restype = ct.c_uint32
        self._query, self._busy, self._used = ct.c_void_p(), ct.c_void_p(), ct.c_void_p()
        if self._pdh.PdhOpenQueryW(None, None, ct.byref(self._query)):
            raise OSError("no performance counters")
        for path, to in ((r"\GPU Engine(*)\Utilization Percentage", self._busy), (r"\GPU Adapter Memory(*)\Dedicated Usage", self._used)):
            if self._pdh.PdhAddEnglishCounterW(self._query, ct.c_wchar_p(path), None, ct.byref(to)):
                self._pdh.PdhCloseQuery(self._query)
                raise OSError("no graphics counters")
        self._sizes = _dxgi_sizes()
        self._at = float("-inf")

    def _array(self, counter: ct.c_void_p) -> list[tuple[str, float]]:
        size, count = ct.c_uint32(), ct.c_uint32()
        kind = 0x200 | 0x8000                                                   # PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        got = self._pdh.PdhGetFormattedCounterArrayW(counter, kind, ct.byref(size), ct.byref(count), None)
        if got != self.MORE or not size.value:
            return []
        room = ct.create_string_buffer(size.value)
        if self._pdh.PdhGetFormattedCounterArrayW(counter, kind, ct.byref(size), ct.byref(count), room):
            return []
        items = ct.cast(room, ct.POINTER(_Item))
        return [(items[i].name, items[i].value.number) for i in range(count.value) if items[i].value.status in (0, 1)]

    def sample(self) -> Sample | None:
        now = time.monotonic()
        if now - self._at > OLD_S:
            if self._pdh.PdhCollectQueryData(self._query):
                return None
            time.sleep(0.2)
        self._at = time.monotonic()
        if self._pdh.PdhCollectQueryData(self._query):
            return None
        return from_counters(self._array(self._busy), self._array(self._used), self._sizes)


# ------------------------------------------------------------------ macOS

def from_statistics(stats: dict[str, int]) -> Sample | None:
    """IOAccelerator's "PerformanceStatistics" of one card."""
    busy = next((stats[k] for k in ("Device Utilization %", "GPU Activity(%)", "Renderer Utilization %") if k in stats), None)
    if busy is None or not 0 <= busy <= 100:
        return None
    used, free = stats.get("vramUsedBytes"), stats.get("vramFreeBytes")
    total = (used or 0) + (free or 0)
    return busy, used * 100 // total if used is not None and free is not None and total >= OWN_MEMORY else None


def mac_cards() -> list[Sample]:
    io = ct.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ptr = ct.c_void_p
    for lib, name, result, args in (
        (io, "IOServiceMatching", ptr, (ct.c_char_p,)),
        (io, "IOServiceGetMatchingServices", ct.c_int, (ct.c_uint32, ptr, ct.POINTER(ct.c_uint32))),
        (io, "IOIteratorNext", ct.c_uint32, (ct.c_uint32,)),
        (io, "IOObjectRelease", ct.c_int, (ct.c_uint32,)),
        (io, "IORegistryEntryCreateCFProperty", ptr, (ct.c_uint32, ptr, ptr, ct.c_uint32)),
        (cf, "CFStringCreateWithCString", ptr, (ptr, ct.c_char_p, ct.c_uint32)),
        (cf, "CFDictionaryGetValue", ptr, (ptr, ptr)),
        (cf, "CFGetTypeID", ct.c_ulong, (ptr,)),
        (cf, "CFNumberGetTypeID", ct.c_ulong, ()),
        (cf, "CFDictionaryGetTypeID", ct.c_ulong, ()),
        (cf, "CFNumberGetValue", ct.c_ubyte, (ptr, ct.c_long, ct.POINTER(ct.c_int64))),
        (cf, "CFRelease", None, (ptr,)),
    ):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args

    def read(table: Any, key: str) -> int | None:
        word = cf.CFStringCreateWithCString(None, key.encode(), 0x08000100)
        try:
            value = cf.CFDictionaryGetValue(table, word)
            out = ct.c_int64()
            if value and cf.CFGetTypeID(value) == cf.CFNumberGetTypeID() and cf.CFNumberGetValue(value, 4, ct.byref(out)):
                return out.value
            return None
        finally:
            cf.CFRelease(word)

    cards: list[Sample] = []
    services = ct.c_uint32()
    if io.IOServiceGetMatchingServices(0, io.IOServiceMatching(b"IOAccelerator"), ct.byref(services)):      # it releases the dictionary
        return cards
    name = cf.CFStringCreateWithCString(None, b"PerformanceStatistics", 0x08000100)
    try:
        while service := io.IOIteratorNext(services):
            table = io.IORegistryEntryCreateCFProperty(service, name, None, 0)
            io.IOObjectRelease(service)
            if not table:
                continue
            try:
                if cf.CFGetTypeID(table) == cf.CFDictionaryGetTypeID():
                    keys = ("Device Utilization %", "GPU Activity(%)", "Renderer Utilization %", "vramUsedBytes", "vramFreeBytes")
                    if card := from_statistics({k: v for k in keys if (v := read(table, k)) is not None}):
                        cards.append(card)
            finally:
                cf.CFRelease(table)
    finally:
        cf.CFRelease(name)
        io.IOObjectRelease(services)
    return cards


# ------------------------------------------------------------------ NVIDIA on Linux

def nvidia_awake(devices: Path = Path("/sys/bus/pci/drivers/nvidia")) -> bool:
    """Asking a sleeping card would wake it up."""
    try:
        return any((d / "power/runtime_status").read_text().strip() == "active" for d in devices.iterdir() if ":" in d.name)
    except OSError:
        return False


def nvidia_cards() -> list[Sample]:
    if not nvidia_awake():
        return []
    lib = ct.CDLL("libnvidia-ml.so.1")
    if lib.nvmlInit_v2():
        return []
    cards: list[Sample] = []
    try:
        count = ct.c_uint32()
        if lib.nvmlDeviceGetCount_v2(ct.byref(count)):
            return []
        for i in range(min(count.value, 16)):
            card, load, memory = ct.c_void_p(), (ct.c_uint32 * 2)(), (ct.c_uint64 * 3)()      # {gpu, memory}, {total, free, used}
            if (lib.nvmlDeviceGetHandleByIndex_v2(i, ct.byref(card)) or lib.nvmlDeviceGetUtilizationRates(card, load)
                    or lib.nvmlDeviceGetMemoryInfo(card, memory) or not memory[0]):
                continue
            cards.append((min(100, load[0]), min(100, memory[2] * 100 // memory[0])))
    finally:
        lib.nvmlShutdown()
    return cards


# ------------------------------------------------------------------ all of them

_lock = threading.Lock()
_windows: WindowsCards | None = None
_broken = False


def sample() -> Sample | None:
    """For a worker's thread: the first reading on Windows takes a fifth of a second."""
    global _windows, _broken
    with _lock:
        if _broken:
            return None
        try:
            if sys.platform == "win32":
                _windows = _windows or WindowsCards()
                return _windows.sample()
            if sys.platform == "darwin":
                return worst(mac_cards())
            return worst(nvidia_cards()) if sys.platform == "linux" else None
        except (OSError, AttributeError, ValueError, ct.ArgumentError):
            log.info("the graphics card can't be read here", exc_info=True)
            _broken = True               # not again and again
            return None
