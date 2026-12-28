"""Local identity of the program that spawned this stdio session. Never read command lines."""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import NamedTuple


def _image(pid: int) -> str:
    if sys.platform == "linux":
        return os.readlink(f"/proc/{pid}/exe")
    if sys.platform == "darwin":
        buf = ctypes.create_string_buffer(4096)
        if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath(pid, buf, len(buf)) > 0:
            return os.fsdecode(buf.value)
    if sys.platform == "win32":
        from ctypes import wintypes as w
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        kernel.OpenProcess.restype = w.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)  # limited query
        if handle:
            try:
                size = w.DWORD(32768)
                path = ctypes.create_unicode_buffer(size.value)
                if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    return path.value
            finally:
                kernel.CloseHandle(handle)
    raise OSError("Launcher unavailable")


class Launcher(NamedTuple):
    pid: int
    image: Path
    device: int
    inode: int

    @classmethod
    def current(cls, required: str | None = None) -> Launcher | None:
        try:
            pid = os.getppid()
            if pid <= 1:
                return None
            path = Path(_image(pid)).resolve(strict=True)
            identity = path.stat()
            if required is not None and (not os.path.isabs(required) or not path.samefile(required)):
                return None
            return cls(pid, path, identity.st_dev, identity.st_ino)
        except (OSError, ValueError, RuntimeError, AttributeError):
            return None
