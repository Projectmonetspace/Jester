"""Windows' firewall and the link to your phone: does it let the phone in, and if not, let it in when you press the button.

Windows asks once, when a program first listens. Pressing Cancel there, or never seeing it, leaves a rule that turns the
phone away without a word: the phone only sees that nobody answers. Reading the rules needs no rights (they are in the
registry). Changing them needs an administrator, so Windows asks you, and only after your own click.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from pathlib import Path

RULE = "Jester (your phone)"
NEAR = "localsubnet,100.64.0.0/10"             # devices on the same network, and private networks such as Tailscale
PROFILES = ("Domain", "Private", "Public")
_POLICY = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
_KEYS = {"Domain": "DomainProfile", "Private": "StandardProfile", "Public": "PublicProfile"}


def _fields(rule: str) -> dict[str, list[str]]:
    """"v2.33|Action=Allow|Dir=In|Protocol=6|LPort=47832|" as {"action": ["Allow"], ...}."""
    out: dict[str, list[str]] = {}
    for part in rule.split("|"):
        k, eq, v = part.partition("=")
        if eq:
            out.setdefault(k.lower(), []).append(v)
    return out


def _path(p: str) -> str:
    return os.path.expandvars(p).replace("/", "\\").rstrip("\\").lower()


def _port_in(f: dict[str, list[str]], port: int) -> bool:
    ports, ranges = f.get("lport", []), f.get("lport2_10", [])
    if not ports and not ranges:
        return True
    if str(port) in ports:
        return True
    for r in ranges:
        a, _, b = r.partition("-")
        if a.isdigit() and b.isdigit() and int(a) <= port <= int(b):
            return True
    return False


def closed(rules: Iterable[str], on: Iterable[str], exe: str, port: int, proto: int = 6) -> set[str]:
    """The kinds of network (of those where the firewall is on) where nobody gets through to this program's port. As in Windows,
    a rule that blocks wins over one that allows."""
    allow: set[str] = set()
    block: set[str] = set()
    for rule in rules:
        f = _fields(rule)
        one = {k: v[0].lower() for k, v in f.items()}
        if one.get("active") != "true" or one.get("dir") != "in" or one.get("protocol", str(proto)) != str(proto):
            continue
        if any(k in f for k in ("svc", "apppkgid", "luown", "platform2")) or ("app" in f and _path(f["app"][0]) != _path(exe)):
            continue
        if not _port_in(f, port):
            continue
        where = {p for p in PROFILES if p in f.get("profile", PROFILES)}
        if one.get("action") == "block":
            block |= where
        elif one.get("action") == "allow":
            near = [v.lower() for k, vs in f.items() if k.startswith("ra4") for v in vs]
            if not near or "localsubnet" in near:
                allow |= where
    return {p for p in on if p in block or p not in allow}


def _read() -> tuple[list[str], set[str]]:
    """The inbound rules, and the kinds of network where the firewall is on. OSError if they can't be read."""
    import winreg

    rules: list[str] = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _POLICY + r"\FirewallRules") as k:
        for i in range(winreg.QueryInfoKey(k)[1]):
            rules.append(str(winreg.EnumValue(k, i)[1]))
    on = set()
    for name, key in _KEYS.items():
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{_POLICY}\\{key}") as k:
                if winreg.QueryValueEx(k, "EnableFirewall")[0]:
                    on.add(name)
        except OSError:
            on.add(name)
    return rules, on


def program() -> str:
    return sys.executable


def state(port: int) -> str:
    """"open", "closed", "partly" (let in on some kinds of network only), or "" when it can't be known or isn't Windows."""
    if sys.platform != "win32":
        return ""
    try:
        rules, on = _read()
    except OSError:
        return ""
    shut = closed(rules, on, program(), port, 6) | closed(rules, on, program(), port, 17)
    return "open" if not shut else "closed" if shut >= on else "partly"


def command(exe: str, port: int, far: bool = False, own: bool = True) -> str:
    """What the administrator is asked to run: Windows' own netsh. [own]: the program is Jester's own, so its old rules (a Cancel in
    Windows' question leaves one that blocks) can go. [far]: also from the internet, for "when you are not at home"."""
    if '"' in exe or "%" in exe or not 0 < port < 65536:
        raise ValueError("a path that can't be put in a command")
    netsh = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "netsh.exe").replace("/", "\\")
    fw = f'"{netsh}" advfirewall firewall'
    steps = [f'{fw} delete rule name="{RULE}"'] + ([f'{fw} delete rule name=all dir=in program="{exe}"'] if own else [])
    add = [f'{fw} add rule name="{RULE}" dir=in action=allow enable=yes profile=any program="{exe}" protocol={p} localport={port} '
           f'remoteip={"any" if far else NEAR}' for p in ("TCP", "UDP")]
    return " & ".join(steps) + " & " + " && ".join(add)


def allow(port: int, far: bool = False) -> str:
    """Let your phone in. Windows asks for an administrator first. Waits for it: not on the window's thread. Returns what went wrong, or ""."""
    if sys.platform != "win32":
        return "that is only needed on Windows"
    try:
        line = command(program(), port, far, own=bool(getattr(sys, "frozen", False)))
    except ValueError as e:
        return str(e)
    code = _as_admin(line)
    if code == 1223:
        return "you said no to Windows' question"
    if code:
        return f"Windows didn't allow it (error {code})"
    return "" if state(port) != "closed" else "Windows still turns the phone away. A company's rules or another security program may be in charge"


def _as_admin(line: str) -> int:
    """Run it in a hidden window with administrator rights. 0 = done, 1223 = you declined."""
    import ctypes
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR), ("lpFile", w.LPCWSTR),
                    ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
                    ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(Info)]
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb="runas", lpFile=str(system / "cmd.exe"),
                lpParameters=f'/d /s /c "{line}"', lpDirectory=str(system), nShow=0)
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        return ctypes.get_last_error() or 1
    try:
        if kernel.WaitForSingleObject(info.hProcess, 60_000):
            return 1460                                    # still not done after a minute
        code = w.DWORD()
        kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel.CloseHandle(info.hProcess)
