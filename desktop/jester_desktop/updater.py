"""Updates of the packaged app: download, prove, try, swap, and swap back if the new version doesn't start.

    look()      the newest version on GitHub, and the file for this computer
    get()       downloads it, checks who built it (update_proof), unpacks it beside the data and runs its self-test
    install()   starts the swap from the new copy; Jester then quits, and comes back as the new version
    go_back()   the same with the version you had before, which stays on the disk until the next update

Nothing here runs by itself: a click starts each step. Your settings, keys and memories lie elsewhere and are not touched.
The swap is done by the copy that is *not* being replaced, because Windows doesn't let a running program be moved.

How far a swap is, is written down before each step (swap.json), so that one that was cut off is put right afterwards: by the next
Jester that opens, or, if the computer went down, by the copy outside at the next sign-in (recover)."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from jester_core import fetch, updates
from jester_core import __version__
from jester_core.paths import data_dir

from . import autostart, update_proof

PROOFS = f"https://api.github.com/repos/{updates.REPO}/attestations/sha256:"
FILES = f"https://github.com/{updates.REPO}/releases/download/"
SYSTEM = {"win32": "windows-x64.zip", "darwin": "macos-arm64.zip"}.get(sys.platform, "linux-x64.tar.gz")
MAX_SIZE = 600_000_000
SELFTEST_S, STARTS_S = 240, 90
DEAD_S = 15 * 60            # no swap takes this long: whoever has its process number now is somebody else
WINDOWS_APP = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0E3C52-6B0D-4E4C-9C46-5E0A1D7C7E21}_is1"


class UpdateError(RuntimeError):
    """The message is for the user."""


class Stopped(Exception):
    """You pressed Stop."""


@dataclass
class Offer:
    version: str
    name: str = ""          # "" when the release has no file for this computer (yet)
    url: str = ""
    sha256: str = ""
    size: int = 0

    @property
    def page(self) -> str:
        return updates.page(self.version)


# --------------------------------------------------------------------------- where things are

def folder() -> Path:
    """The new and the previous version. On Windows not in the roaming profile: it is hundreds of megabytes."""
    if sys.platform == "win32" and not os.environ.get("JESTER_HOME") and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "jester" / "updates"
    return data_dir() / "updates"


def root() -> Path | None:
    """The folder (or Mac app) this Jester runs from; None when it isn't the packaged app."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    return exe.parents[2] if sys.platform == "darwin" else exe.parent


def parts(place: Path) -> list[str]:
    """What an update replaces in there. Anything else, such as the uninstaller, stays."""
    if sys.platform == "darwin":
        return ["Contents"]
    end = ".exe" if sys.platform == "win32" else ""
    return [f"Jester{end}", f"jester-cli{end}", "_internal"]


def program(place: Path, name: str) -> Path:
    if sys.platform == "darwin":
        return place / "Contents" / "MacOS" / name
    return place / (name + (".exe" if sys.platform == "win32" else ""))


def cannot(place: Path | None) -> str:
    """Why Jester can't replace itself here, or ""."""
    if place is None:
        return "This Jester was installed with Python, so pip updates it."
    if "AppTranslocation" in str(place):
        return "Move Jester to the Applications folder and open it from there first."
    if not (os.access(place, os.W_OK) and os.access(place.parent if sys.platform == "darwin" else place, os.W_OK)):
        return "Jester may not change its own folder here. Install the new version the way you installed this one."
    return ""


def _state() -> dict[str, Any]:
    try:
        got = json.loads((folder() / "state.json").read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _keep(**new: Any) -> None:
    p = folder() / "state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({**_state(), **new}), encoding="utf-8")
    os.replace(tmp, p)


def _slot(version: str) -> Path:
    if not updates.parts(version):
        raise UpdateError("That is not a version of Jester.")
    return folder() / version / ("Jester.app" if sys.platform == "darwin" else "Jester")


def previous() -> str:
    """The version you can go back to, or ""."""
    v = str(_state().get("previous") or "")
    return v if updates.parts(v) and v != __version__ and program(_slot(v), "jester-cli").is_file() else ""


def refused() -> str:
    """The version you left again, or that didn't work here: not offered by itself."""
    return str(_state().get("refused") or "")


def ready() -> str:
    """A newer version that is already downloaded, proven and tried, or ""."""
    v = str(_state().get("ready") or "")
    return v if updates.parts(v) > updates.parts(__version__) and program(_slot(v), "jester-cli").is_file() else ""


# --------------------------------------------------------------------------- look and get

def _client() -> httpx.Client:
    return httpx.Client(timeout=30, headers={"User-Agent": "jester", "Accept": "application/vnd.github+json"})


def look(client: httpx.Client | None = None, have: str = __version__) -> Offer | None:
    """The newest version if it is newer than this one. Raises UpdateError."""
    c = client or _client()
    try:
        r = c.get(updates.API)
        r.raise_for_status()
        doc = r.json()
        version = ".".join(map(str, updates.parts(str(doc.get("tag_name")))))
        if not version:
            raise ValueError
        if updates.parts(version) <= updates.parts(have):
            return None
        want = f"jester-{version}-{SYSTEM}"
        for a in doc.get("assets") or []:
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", str(a.get("digest")))
            if a.get("name") == want and digest and 0 < int(a["size"]) <= MAX_SIZE:
                return Offer(version, want, f"{FILES}v{version}/{want}", digest[1], int(a["size"]))
        return Offer(version)
    except httpx.HTTPError as e:
        raise UpdateError(f"Couldn't ask GitHub for the newest version ({type(e).__name__}).") from e
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        raise UpdateError("GitHub gave no clear answer. Try again later.") from e
    finally:
        if client is None:
            c.close()


def _prove(c: httpx.Client, offer: Offer) -> None:
    try:
        r = c.get(PROOFS + offer.sha256)
        r.raise_for_status()
        proofs = [a["bundle"] for a in r.json()["attestations"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise UpdateError("Couldn't get the proof of who built this version, so it was not installed. Try again later.") from e
    why = "there is none"
    for p in proofs[:8]:
        try:
            return update_proof.check(p, name=offer.name, sha256=offer.sha256, version=offer.version)
        except update_proof.NotProven as e:
            why = str(e)
    raise UpdateError(f"Jester {offer.version} has no valid proof that it was built from Jester's source, so it was not installed ({why}).")


def unpack(archive: Path, into: Path) -> None:
    """The app from its archive into the folder `into`."""
    into.mkdir(parents=True)
    if sys.platform == "darwin":            # keeps links, rights and the signature
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(into)], check=True, capture_output=True, timeout=300)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(into / "Jester.app")], check=True, capture_output=True, timeout=300)
    elif archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(into)              # drops drive letters and ".." by itself
    else:
        with tarfile.open(archive) as t:
            t.extractall(into, filter="data")


def child_env() -> dict[str, str]:
    """For starting another copy of Jester: without what PyInstaller set up for this one."""
    env = dict(os.environ)
    for k in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        before = env.pop(k + "_ORIG", None)
        if before is not None:
            env[k] = before
        elif getattr(sys, "frozen", False):
            env.pop(k, None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def try_out(place: Path) -> None:
    """The new version's own self-test, with an empty data folder and no window. Raises UpdateError."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        out = Path(d) / "selftest.txt"
        env = {**child_env(), "JESTER_HOME": str(Path(d) / "home"), "QT_QPA_PLATFORM": "offscreen"}
        try:
            subprocess.run([str(program(place, "jester-cli")), "selftest", "--out", str(out)], env=env, timeout=SELFTEST_S,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_quiet())
            said = out.read_text(encoding="utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError) as e:
            raise UpdateError(f"The new version didn't pass its self-test on this computer ({type(e).__name__}), so nothing was changed.") from e
    if not said.rstrip().endswith("\nPASS"):
        bad = next((x.strip() for x in said.splitlines() if x.lstrip().upper().startswith("FAIL")), "")
        raise UpdateError("The new version didn't pass its self-test on this computer, so nothing was changed." + (f" {bad[:160]}" if bad else ""))


def _quiet() -> dict[str, Any]:
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}       # no console window


def get(offer: Offer, step: Callable[[str, float], None] = lambda text, part: None, stop: Callable[[], bool] = lambda: False,
        client: httpx.Client | None = None, trial: Callable[[Path], None] = try_out) -> str:
    """Download, prove, unpack and try. Returns the version, which is then `ready()`. Raises UpdateError or Stopped."""
    if not offer.name:
        raise UpdateError(f"Jester {offer.version} has no download for this computer yet.")
    base = folder()
    base.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(base).free < offer.size * 9:         # the archive, two copies of the new version and the old one
        raise UpdateError(f"The update needs {offer.size * 9 / 1e9:.1f} GB of free space for a while.")
    place = _slot(offer.version)
    archive = base / f"{offer.version}.part"

    def loaded(part: float) -> None:
        if stop():
            raise Stopped
        step("Downloading", part)

    c = client or _client()
    good = False
    try:
        step("Checking who built it", 0.0)
        _prove(c, offer)                                  # first: a file nobody vouches for needn't be downloaded
        fetch.fetch(offer.url, archive, sha256=offer.sha256, size=offer.size, on_progress=loaded, client=c)
        step("Unpacking", 1.0)
        shutil.rmtree(place.parent, ignore_errors=True)
        try:
            unpack(archive, place.parent)
        except (OSError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile) as e:
            raise UpdateError(f"The update couldn't be unpacked ({type(e).__name__}).") from e
        if stop():
            raise Stopped
        step("Trying the new version", 1.0)
        trial(place)
        if stop():
            raise Stopped
        _keep(ready=offer.version)
        good = True
        return offer.version
    except fetch.BadDownload as e:
        raise UpdateError(str(e)) from e
    finally:
        archive.unlink(missing_ok=True)
        if not good:
            shutil.rmtree(place.parent, ignore_errors=True)
        if client is None:
            c.close()


# --------------------------------------------------------------------------- swap

def install() -> None:
    """Start the swap to the version that is ready. Quit Jester right after. Raises UpdateError."""
    v = ready()
    if not v:
        raise UpdateError("There is no update ready.")
    _hand_over(v, back=False)


def go_back() -> str:
    """Start the swap to the version you had before. Quit Jester right after. Raises UpdateError."""
    v = previous()
    if not v:
        raise UpdateError("There is no earlier version on this computer to go back to.")
    _hand_over(v, back=True)
    return v


def _hand_over(version: str, back: bool) -> None:
    place = root()
    why = cannot(place)
    if why:
        raise UpdateError(why)
    plan = {"source": str(_slot(version)), "root": str(place), "pid": os.getpid(), "from": __version__, "to": version,
            "back": back, "nonce": secrets.token_hex(8)}
    p = folder() / "plan.json"
    p.write_text(json.dumps(plan), encoding="utf-8")
    how: dict[str, Any] = {"creationflags": 0x08000000 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    try:
        subprocess.Popen([str(program(_slot(version), "jester-cli")), "update", "--swap", str(p)], env=child_env(), cwd=str(folder()),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **how)
    except OSError as e:
        raise UpdateError(f"The update couldn't start ({type(e).__name__}).") from e


def _wait_gone(pid: int, seconds: float) -> bool:
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x00100000, False, pid)            # SYNCHRONIZE
        if not h:
            return True
        try:
            return bool(k.WaitForSingleObject(ctypes.c_void_p(h), int(seconds * 1000)) == 0)
        finally:
            k.CloseHandle(ctypes.c_void_p(h))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
            if sys.platform.startswith("linux") and Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return True
        except (ProcessLookupError, FileNotFoundError):
            return True
        except (PermissionError, IndexError):
            pass
        time.sleep(0.1)
    return False


def _again(fn: Callable[[], Any], seconds: float = 20) -> None:
    """Windows holds a program's files for a moment after it ended, and so does a virus scanner."""
    end = time.monotonic() + seconds
    while True:
        try:
            fn()
            return
        except OSError:
            if sys.platform != "win32" or time.monotonic() > end:
                raise
            time.sleep(0.5)


def _remove(p: Path) -> None:
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p, ignore_errors=True)
    else:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _at(step: str, **more: Any) -> None:
    """Write down how far the swap is, before that step. It must survive a power cut. Raises OSError."""
    p = folder() / "swap.json"
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({**_swap(), **more, "step": step}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def _swap() -> dict[str, Any]:
    try:
        got = json.loads((folder() / "swap.json").read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _over() -> None:
    """Nothing is open any more."""
    for n in ("waiting", "swap.json"):
        _remove(folder() / n)
    try:
        autostart.once(None)
    except OSError:
        pass


def _bring(source: Path, place: Path) -> None:
    """Copies of the new parts beside the old ones: the slow step, while the version you have is still whole."""
    for n in parts(place):
        for end in (".new", ".old"):
            _remove(place / (n + end))
        if (source / n).is_dir():
            shutil.copytree(source / n, place / (n + ".new"), symlinks=True)
        else:
            shutil.copy2(source / n, place / (n + ".new"))
    if hasattr(os, "sync"):
        os.sync()


def _exchange(place: Path) -> None:
    """The new parts into their place; what was there gets ".old" behind its name."""
    for n in parts(place):
        _again(lambda n=n: os.rename(place / n, place / (n + ".old")))        # type: ignore[misc]
        _again(lambda n=n: os.rename(place / (n + ".new"), place / n))        # type: ignore[misc]


def _undo(place: Path) -> None:
    """Every part that was moved away goes back, however far the exchange came. Can be done again if it was cut off itself."""
    names = parts(place)
    for n in reversed(names):
        old = place / (n + ".old")
        if old.exists():
            if (place / n).exists():
                _remove(place / (n + ".new"))
                _again(lambda n=n: os.rename(place / n, place / (n + ".new")))    # type: ignore[misc]
            _again(lambda n=n, old=old: os.rename(old, place / n))                # type: ignore[misc]
    for n in names:
        _remove(place / (n + ".new"))


def _open(place: Path) -> subprocess.Popen[bytes]:
    how: dict[str, Any] = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    cmd = ["/usr/bin/open", "-n", str(place)] if sys.platform == "darwin" else [str(program(place, "Jester"))]
    return subprocess.Popen(cmd, env=child_env(), cwd=str(Path.home()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True, **how)


def _close(place: Path, proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "darwin":            # `open` has ended long ago; the app is known by its path
        subprocess.run(["/usr/bin/pkill", "-f", str(program(place, "Jester"))], capture_output=True)
        time.sleep(2)
        return
    try:
        proc.kill()
        proc.wait(10)
    except (OSError, subprocess.SubprocessError):
        pass


def _came_up(proc: subprocess.Popen[bytes], nonce: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if (folder() / "started").read_text(encoding="utf-8").strip() == nonce:
                return True
        except OSError:
            pass
        if sys.platform != "darwin" and proc.poll() is not None:
            return False
        time.sleep(0.2)
    return False


def swap(plan_file: str, wait_s: float = 60, starts_s: float = STARTS_S) -> int:
    """Runs in the copy that comes in (`jester-cli update --swap FILE`), after the Jester that asked for it has quit."""
    plan = json.loads(Path(plan_file).read_text(encoding="utf-8"))
    source, place, to = Path(plan["source"]), Path(plan["root"]), str(plan["to"])
    here = folder()
    (here / "started").unlink(missing_ok=True)
    if not _wait_gone(int(plan["pid"]), wait_s):
        _keep(told={"ok": False, "to": to, "why": "Jester didn't quit in time"})
        return 1
    failed, proc = "", None
    try:
        _at("copy", **{k: plan[k] for k in ("root", "from", "to", "back", "nonce")}, pid=os.getpid())
        try:
            autostart.once([str(program(source, "jester-cli")), "update", "--recover"])
        except OSError:
            pass                                      # then only the next Jester that opens can put it right
        _bring(source, place)
        if sys.platform == "win32":                   # no folder there can be moved while a program runs from it, and the connected ones
            from . import agent_home                  # (Codex, …) run Jester's connector: it ends, and comes back when they start it again
            agent_home.clear_out()
        _at("exchange")
        _exchange(place)
    except OSError as e:
        failed = f"its files couldn't be replaced ({type(e).__name__})"
    if not failed:
        try:
            _at("start")
            (here / "waiting").write_text(plan["nonce"], encoding="utf-8")
            proc = _open(place)
            if not _came_up(proc, plan["nonce"], starts_s):
                failed = "it didn't start"
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            failed = f"it couldn't be started ({type(e).__name__})"
    if failed:
        if proc is not None:
            _close(place, proc)
        _restore(place, to, failed)
        try:
            _open(place)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass                                      # you are told when you open it
        return 1
    _finish(place, str(plan["from"]), to, bool(plan["back"]))
    return 0


def _restore(place: Path, to: str, why: str) -> bool:
    """The version you had goes back in. False: not now; it is tried again later (recover)."""
    try:
        # Before anything was moved there is nothing to move back, and an ".old" there is from another time.
        if _swap().get("step") != "copy":
            try:
                _at("restore")
            except OSError:
                pass                                  # a full disk is no reason not to go back
            _undo(place)
        else:
            for n in parts(place):
                _remove(place / (n + ".new"))
    except OSError:
        return False
    try:
        _keep(ready="", told={"ok": False, "to": to, "why": why}, refused=to)
    except OSError:
        pass
    _over()
    return True


def _finish(place: Path, was: str, to: str, back: bool) -> None:
    """The new version runs: the one before goes into its slot, or away."""
    try:
        _at("keep")
        if back:                                      # the version you left isn't kept, and isn't offered again by itself
            for n in parts(place):
                _remove(place / (n + ".old"))
            _keep(previous="", ready="", refused=was)
        else:
            kept = _slot(was)
            try:
                kept.mkdir(parents=True, exist_ok=True)
                for n in parts(place):
                    if (place / (n + ".old")).exists():        # some may already be there, if this was cut off
                        _remove(kept / n)
                        shutil.move(str(place / (n + ".old")), str(kept / n))
                _keep(previous=was, ready="", refused="")
            except OSError:
                shutil.rmtree(kept.parent, ignore_errors=True)
                for n in parts(place):
                    _remove(place / (n + ".old"))
                _keep(previous="", ready="", refused="")          # the update is fine; there is just no way back
        _windows_list(place, to)
    except OSError:
        return                                        # the disk is full: the rest is done when Jester has been open for a while
    _over()


def _cut_off() -> dict[str, Any]:
    """The swap that somebody began and nobody is working on any more, or {}."""
    s = _swap()
    try:
        old = time.time() - (folder() / "swap.json").stat().st_mtime > DEAD_S
    except OSError:
        return {}
    return s if s and (old or _wait_gone(int(s.get("pid") or 0) or 2**22 + 5, 0.01)) else {}


def recover(inside: bool = False) -> int:
    """Put right a swap that was cut off. `inside`: by the Jester that is open now, which can't move its own program; otherwise by the
    copy outside (`jester-cli update --recover`, at the next sign-in)."""
    s = _cut_off()
    if not s:
        return 0
    try:
        place, was, to, step, back = Path(s["root"]), str(s["from"]), str(s["to"]), str(s["step"]), bool(s["back"])
    except KeyError:
        _over()
        return 1
    if inside and place != root():
        return 0
    try:
        up = (folder() / "started").read_text(encoding="utf-8").strip() == s.get("nonce")
    except OSError:
        up = False
    if step == "keep" or (step == "start" and up):
        _finish(place, was, to, back)
        return 0
    if step != "copy" and any((place / (n + ".old")).exists() for n in parts(place)) and inside:
        return 1                                      # a running program stays where it is: at the next sign-in
    return 0 if _restore(place, to, "it was interrupted") else 1


def _windows_list(place: Path, version: str) -> None:
    """Windows' list of apps shows the version the installer wrote: keep it right."""
    if sys.platform != "win32":
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_APP, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            if Path(str(winreg.QueryValueEx(k, "InstallLocation")[0])) == place:
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
                winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, f"Jester version {version}")
    except OSError:
        pass


# --------------------------------------------------------------------------- the new version's first start

def started() -> str:
    """Called by the app once its windows run. Tells a waiting swap that all is well; returns what to tell you, or ""."""
    here = folder()
    if not here.is_dir():
        return ""
    try:
        nonce = (here / "waiting").read_text(encoding="utf-8")
        (here / "started").write_text(nonce, encoding="utf-8")
        back = json.loads((here / "plan.json").read_text(encoding="utf-8")).get("back")
        return f"Jester is {'back to' if back else 'now'} version {__version__}." + ("" if back else " Settings → About can go back to the one before.")
    except OSError:
        pass
    except ValueError:
        return f"Jester is now version {__version__}."
    told = _state().get("told")
    if isinstance(told, dict) and not told.get("ok"):
        _keep(told=None)
        return f"Jester {told.get('to')} was not installed: {told.get('why')}. You still have {__version__}, and nothing of yours was changed."
    return ""


def tidy() -> None:
    """Remove copies that are no longer needed. Some time after the start: the swap ran from one of them."""
    here = folder()
    if not here.is_dir():
        return
    recover(inside=True)
    if (here / "waiting").exists() or (here / "swap.json").exists():
        return                                   # not over yet: the copies are needed
    keep = {previous(), ready()}
    for p in here.iterdir():
        if p.is_dir() and updates.parts(p.name) and p.name not in keep:
            shutil.rmtree(p, ignore_errors=True)


def forget_previous() -> None:
    """Give back the space of the version before this one."""
    _keep(previous="")
    tidy()
