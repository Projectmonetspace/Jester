"""Read the built-in battery via IOKit on demand. No shell, run loop or observer."""
from __future__ import annotations

import ctypes as ct
from contextlib import ExitStack
from functools import lru_cache


@lru_cache(maxsize=1)
def _api():
    io = ct.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ptr, index = ct.c_void_p, ct.c_long
    for lib, name, result, args in (
        (io, "IOPSCopyPowerSourcesInfo", ptr, ()),
        (io, "IOPSCopyPowerSourcesList", ptr, (ptr,)),
        (io, "IOPSGetPowerSourceDescription", ptr, (ptr, ptr)),
        (cf, "CFRelease", None, (ptr,)),
        (cf, "CFArrayGetCount", index, (ptr,)),
        (cf, "CFArrayGetValueAtIndex", ptr, (ptr, index)),
        (cf, "CFStringCreateWithCString", ptr, (ptr, ct.c_char_p, ct.c_uint32)),
        (cf, "CFDictionaryGetValue", ptr, (ptr, ptr)),
        (cf, "CFEqual", ct.c_ubyte, (ptr, ptr)),
        (cf, "CFGetTypeID", ct.c_ulong, (ptr,)),
        (cf, "CFNumberGetTypeID", ct.c_ulong, ()),
        (cf, "CFNumberGetValue", ct.c_ubyte, (ptr, index, ct.POINTER(ct.c_int64))),
    ):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    return io, cf


def remaining() -> int | None:
    io, cf = _api()
    with ExitStack() as cleanup:
        def own(ref):
            if not ref:
                raise OSError("Unavailable power information")
            cleanup.callback(cf.CFRelease, ref)
            return ref

        def string(value):
            return own(cf.CFStringCreateWithCString(None, value, 0x08000100))  # UTF-8

        def number(value):
            if not value or cf.CFGetTypeID(value) != cf.CFNumberGetTypeID():
                return None
            out = ct.c_int64()
            if cf.CFNumberGetValue(value, 4, ct.byref(out)):  # kCFNumberSInt64Type
                return out.value
            return None

        snapshot = own(io.IOPSCopyPowerSourcesInfo())
        sources = own(io.IOPSCopyPowerSourcesList(snapshot))
        for i in range(cf.CFArrayGetCount(sources)):
            source = cf.CFArrayGetValueAtIndex(sources, i)
            data = source and io.IOPSGetPowerSourceDescription(snapshot, source)
            if not data:
                continue
            kind = cf.CFDictionaryGetValue(data, string(b"Type"))
            if not kind or not cf.CFEqual(kind, string(b"InternalBattery")):
                continue
            state = cf.CFDictionaryGetValue(data, string(b"Power Source State"))
            if not state or not cf.CFEqual(state, string(b"Battery Power")):
                continue
            current = number(cf.CFDictionaryGetValue(data, string(b"Current Capacity")))
            maximum = number(cf.CFDictionaryGetValue(data, string(b"Max Capacity")))
            if current is not None and maximum and 0 <= current <= maximum:
                return 100 * current // maximum
    return None
