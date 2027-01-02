"""Jester with administrator rights, if you want that: then it can also work in Task Manager and other windows Windows keeps from ordinary programs.

Only your click begins it, and then Windows itself asks you. It lasts until that Jester is closed; nothing is kept for the next start, and what you
allowed a connected program ends with the Jester that is closed.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

SAID_NO = 1223                  # ERROR_CANCELLED


def raised() -> bool:
    """Does this Jester have administrator rights?"""
    try:
        return bool(ctypes.WinDLL("shell32").IsUserAnAdmin())  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return False


def _kind() -> int:
    """How Windows gives this account its rights. 1: all there are. 2: with the administrator's. 3: an administrator, now without them."""
    from ctypes import wintypes as w
    k, a = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")  # type: ignore[attr-defined]
    k.GetCurrentProcess.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    a.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    a.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    token, kind, size = w.HANDLE(), w.DWORD(), w.DWORD()
    if not a.OpenProcessToken(k.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        return 1
    try:
        return int(kind.value) if a.GetTokenInformation(token, 18, ctypes.byref(kind), 4, ctypes.byref(size)) else 1
    finally:
        k.CloseHandle(token)


def can() -> bool:
    """Would it still be your Jester? From an account that is no administrator Windows would start it as somebody else, without your settings."""
    try:
        return sys.platform == "win32" and not raised() and _kind() == 3
    except (AttributeError, OSError):
        return False


def command() -> list[str]:
    from . import autostart
    home = os.environ.get("JESTER_HOME")        # Windows gives the new one a fresh environment
    return [*autostart.command(), "--after", str(os.getpid()), "--open-tools", "external-agents", *(["--home", home] if home else [])]


def start(window: int = 0) -> str:
    """Start the other Jester, which waits for this one to quit. Waits for your answer to Windows: not on the window's thread. "": it is on its way."""
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR), ("lpFile", w.LPCWSTR),
                    ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
                    ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]
    shell = ctypes.WinDLL("shell32", use_last_error=True)  # type: ignore[attr-defined]
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(Info)]
    exe, *args = command()
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x100 | 0x400, hwnd=window or None, lpVerb="runas", lpFile=exe, lpParameters=subprocess.list2cmdline(args),
                lpDirectory=str(Path.home()), nShow=1)
    if shell.ShellExecuteExW(ctypes.byref(info)):
        return ""
    code = ctypes.get_last_error()  # type: ignore[attr-defined]
    return "You said no to Windows' question. Nothing was changed." if code == SAID_NO else f"Windows didn't start it (error {code}). Nothing was changed."
