"""Updates end to end with play programs: found, proven, unpacked, tried, swapped in, and back out when the new one doesn't start.
The real packaged programs go through the same swap in packaging/try_update.py, on every system, in the desktop builds."""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import httpx
import pytest
from jester_desktop import update_proof, updater

posix = pytest.mark.skipif(sys.platform in ("win32", "darwin"), reason="the play programs are shell scripts in the Linux layout")
UP = '#!/bin/sh\necho "{v}" >> "$JESTER_HOME/opened"\n[ -f "$JESTER_HOME/updates/waiting" ] && cat "$JESTER_HOME/updates/waiting" > "$JESTER_HOME/updates/started"\nsleep 1\n'
DEAD = "#!/bin/sh\nexit 3\n"
HANGS = "#!/bin/sh\nsleep 60\n"
TEST = '#!/bin/sh\n[ "$1" = selftest ] && printf "head\\nok    x: y\\n%s\\n" "{end}" > "$3"\n'


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(updater, "__version__", "1.0.0")
    monkeypatch.setattr(updater.shutil, "disk_usage", lambda p: type("D", (), {"free": 10**12})())
    monkeypatch.setattr(updater, "SYSTEM", "linux-x64.tar.gz")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    return tmp_path / "home"


def build(place: Path, v: str, app=UP, end="PASS") -> Path:
    (place / "_internal").mkdir(parents=True)
    (place / "_internal" / "version").write_text(v)
    (place / "Jester").write_text(app.replace("{v}", v))
    (place / "jester-cli").write_text(TEST.replace("{end}", end))
    for n in ("Jester", "jester-cli"):
        (place / n).chmod(0o755)
    return place


def packed(tmp_path, v, **kw) -> bytes:
    build(tmp_path / f"build-{v}" / "Jester", v, **kw)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        t.add(tmp_path / f"build-{v}" / "Jester", "Jester")
    return out.getvalue()


def github(data: bytes, v="1.1.0", *, served=None, proofs=200, digest=None, assets=None):
    sha = hashlib.sha256(data).hexdigest()
    file = f"jester-{v}-linux-x64.tar.gz"
    asked = []

    def handle(req):
        asked.append(str(req.url))
        assert not req.content
        if req.url.path.endswith("/releases/latest"):
            return httpx.Response(200, json={"tag_name": f"v{v}", "assets": assets if assets is not None else
                                             [{"name": file, "size": len(data), "digest": digest or f"sha256:{sha}", "browser_download_url": "https://evil.example/x"}]})
        if "/attestations/" in req.url.path:
            return httpx.Response(proofs, json={"attestations": [{"bundle": {"for": req.url.path.rsplit(":", 1)[1]}}]})
        if req.url.host == "github.com":
            return httpx.Response(302, headers={"location": "https://files.example/real"})
        return httpx.Response(200, content=data if served is None else served)
    c = httpx.Client(transport=httpx.MockTransport(handle))
    c.asked = asked
    return c


@pytest.fixture
def proven(monkeypatch):
    seen = []
    monkeypatch.setattr(update_proof, "check", lambda b, **kw: seen.append((b, kw)))
    return seen


def test_look(tmp_path):
    c = github(b"x" * 10)
    offer = updater.look(c, "1.0.0")
    assert (offer.version, offer.size) == ("1.1.0", 10)
    assert offer.url == "https://github.com/Projectmonetspace/Jester/releases/download/v1.1.0/jester-1.1.0-linux-x64.tar.gz"   # never the answer's own link
    assert updater.look(c, "1.1.0") is None and updater.look(c, "2.0.0") is None
    for assets in ([], [{"name": "jester-1.1.0-linux-x64.tar.gz", "size": 5, "digest": "md5:1"}],
                   [{"name": "jester-1.1.0-linux-x64.tar.gz", "size": 10**12, "digest": "sha256:" + "0" * 64}]):
        assert updater.look(github(b"x", assets=assets), "1.0.0").name == ""
    with pytest.raises(updater.UpdateError):
        updater.look(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[]))), "1.0.0")


@posix
def test_get(tmp_path, home, proven):
    c = github(data := packed(tmp_path, "1.1.0"))
    steps = []
    assert updater.get(updater.look(c, "1.0.0"), lambda t, p: steps.append(t), client=c) == "1.1.0"
    assert proven[0][1] == {"name": "jester-1.1.0-linux-x64.tar.gz", "sha256": hashlib.sha256(data).hexdigest(), "version": "1.1.0"}
    assert updater.ready() == "1.1.0" and os.access(home / "updates/1.1.0/Jester/Jester", os.X_OK)
    assert steps[0] == "Checking who built it" and steps[-1] == "Trying the new version" and not list((home / "updates").glob("*.part"))


@posix
@pytest.mark.parametrize("case", ["no proof", "bad proof", "other bytes", "shorter", "fails its test", "stopped"])
def test_nothing_is_kept_of_a_download_that_isnt_right(tmp_path, home, monkeypatch, case):
    data = packed(tmp_path, "1.1.0", end="FAIL" if case == "fails its test" else "PASS")
    c = github(data, proofs=404 if case == "no proof" else 200,
               served={"other bytes": data[:-1] + b"!", "shorter": data[:-5]}.get(case))
    if case != "bad proof":                    # there the real check says no to a play proof
        monkeypatch.setattr(update_proof, "check", lambda b, **kw: None)
    with pytest.raises(updater.Stopped if case == "stopped" else updater.UpdateError):
        updater.get(updater.look(c, "1.0.0"), stop=lambda: case == "stopped", client=c)
    assert updater.ready() == "" and [p.name for p in (home / "updates").iterdir()] == []
    if case in ("no proof", "bad proof"):
        assert not any("releases/download" in u for u in c.asked)            # not even downloaded


def plan(home, place, source, v, was, back=False, pid=2**22 + 5):
    (home / "updates").mkdir(parents=True, exist_ok=True)
    p = home / "updates" / "plan.json"
    p.write_text(json.dumps({"source": str(source), "root": str(place), "pid": pid, "from": was, "to": v, "back": back, "nonce": "n1"}))
    return str(p)


def version(place):
    return (place / "_internal" / "version").read_text()


@posix
def test_swap_and_back(tmp_path, home, monkeypatch):
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    (place / "unins000.exe").write_text("stays")
    (home).mkdir()
    (home / "config.toml").write_text("mine")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0")
    assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0")) == 0
    assert version(place) == "1.1.0" and (place / "unins000.exe").read_text() == "stays" and (home / "config.toml").read_text() == "mine"
    assert sorted(p.name for p in place.iterdir()) == ["Jester", "_internal", "jester-cli", "unins000.exe"]
    monkeypatch.setattr(updater, "__version__", "1.1.0")
    assert updater.previous() == "1.0.0" and updater.ready() == ""
    updater.tidy()
    assert not (home / "updates" / "1.1.0").exists()                       # the staged copy goes, the way back stays
    assert updater.swap(plan(home, place, home / "updates/1.0.0/Jester", "1.0.0", "1.1.0", back=True)) == 0
    monkeypatch.setattr(updater, "__version__", "1.0.0")
    assert version(place) == "1.0.0" and updater.previous() == "" and updater.refused() == "1.1.0"
    updater.tidy()
    assert [p.name for p in (home / "updates").iterdir() if p.is_dir()] == []
    assert (home / "opened").read_text().split() == ["1.1.0", "1.0.0"]


@posix
@pytest.mark.parametrize("app", [DEAD, HANGS])
def test_a_version_that_doesnt_start_goes_out_again(tmp_path, home, app):
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0", app=app)
    assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0"), starts_s=2) == 1
    assert version(place) == "1.0.0" and sorted(p.name for p in place.iterdir()) == ["Jester", "_internal", "jester-cli"]
    for _ in range(50):
        if (home / "opened").exists():
            break
        time.sleep(0.05)
    assert (home / "opened").read_text().split() == ["1.0.0"]               # the old one is open again
    told = updater.started()
    assert "was not installed: it didn't start" in told and updater.started() == "" and updater.refused() == "1.1.0"


@posix
def test_files_that_cant_be_replaced(tmp_path, home, monkeypatch):
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0")
    real, n = os.rename, []

    def rename(a, b):
        n.append(b)
        if len(n) == 5:                        # in the middle of the swap
            raise PermissionError
        real(a, b)
    monkeypatch.setattr(updater.os, "rename", rename)
    assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0")) == 1
    assert version(place) == "1.0.0" and "1.0.0" in (place / "Jester").read_text()
    assert sorted(p.name for p in place.iterdir()) == ["Jester", "_internal", "jester-cli"]


WHOLE = ["Jester", "_internal", "jester-cli"]


def sign_in(tmp_path):
    return tmp_path / "xdg" / "autostart" / "jester-update.desktop"


@posix
@pytest.mark.parametrize("how", ["no such format", "not allowed", "no process", "no confirmation file"])
def test_a_program_that_cant_even_be_launched_goes_out_again(tmp_path, home, monkeypatch, how):
    """The launch itself fails after the files were exchanged (H5 of the 0.12.1 audit)."""
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    (home / "updates").mkdir(parents=True)
    (home / "config.toml").write_text("mine")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0")
    real = updater._open
    if how == "no such format":
        (new / "Jester").write_bytes(b"\x7fELF not really")
    elif how == "not allowed":
        (new / "Jester").chmod(0o644)
    elif how == "no process":                                # the computer has no room for another one
        def busy(p):
            if version(p) == "1.1.0":
                raise BlockingIOError("fork")
            return real(p)
        monkeypatch.setattr(updater, "_open", busy)
    else:
        (home / "updates" / "waiting").mkdir()
    assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0"), starts_s=2) == 1
    assert version(place) == "1.0.0" and sorted(p.name for p in place.iterdir()) == WHOLE
    assert (home / "config.toml").read_text() == "mine" and not (home / "updates" / "swap.json").exists() and not sign_in(tmp_path).exists()
    for _ in range(50):
        if (home / "opened").exists():
            break
        time.sleep(0.05)
    assert (home / "opened").read_text().split() == ["1.0.0"]
    assert "couldn't be started" in updater.started() and updater.refused() == "1.1.0"


class PowerCut(BaseException):
    """Nothing after it runs, not even what tidies up."""


def cut(monkeypatch, at):
    """The computer goes down at the nth rename or removal in the program's folder."""
    n = []

    def wrap(real):
        def fn(a, *rest, **kw):
            if "apps" in str(a):
                n.append(a)
                if len(n) == at:
                    raise PowerCut
            return real(a, *rest, **kw)
        return fn
    monkeypatch.setattr(updater.os, "rename", wrap(os.rename))
    monkeypatch.setattr(updater, "_remove", wrap(updater._remove))
    return n


@posix
@pytest.mark.parametrize("app,at", [(UP, n) for n in range(1, 13)] + [(DEAD, n) for n in range(13, 25)])
def test_a_swap_that_was_cut_off_anywhere_is_put_right_at_the_next_sign_in(tmp_path, home, monkeypatch, app, at):
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    (home / "updates").mkdir(parents=True)
    (home / "config.toml").write_text("mine")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0", app=app)
    with monkeypatch.context() as m:
        seen = cut(m, at)
        try:
            updater.swap(plan(home, place, new, "1.1.0", "1.0.0"), starts_s=2)
        except PowerCut:
            pass
        assert len(seen) == at
        assert "update" in sign_in(tmp_path).read_text() and "--recover" in sign_in(tmp_path).read_text()
    monkeypatch.setattr(updater, "_wait_gone", lambda pid, s: True)          # the process is gone with the computer
    assert updater.recover() == 0
    assert sorted(p.name for p in place.iterdir()) == WHOLE and version(place) == "1.0.0" and "1.0.0" in (place / "Jester").read_text()
    assert (home / "config.toml").read_text() == "mine"
    assert not sign_in(tmp_path).exists() and not (home / "updates" / "swap.json").exists() and not (home / "updates" / "waiting").exists()
    (home / "updates" / "started").unlink(missing_ok=True)
    assert "was not installed: it was interrupted" in updater.started()
    updater.tidy()
    assert [p.name for p in (home / "updates").iterdir() if p.is_dir()] == [] and updater.recover() == 0


@posix
@pytest.mark.parametrize("at", [1, 2, 3])
def test_what_was_left_after_a_good_start_is_finished_by_the_new_version(tmp_path, home, monkeypatch, at):
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0")
    real, n = updater.shutil.move, []

    def move(a, b):
        n.append(a)
        if len(n) == at:
            raise PowerCut
        return real(a, b)
    with monkeypatch.context() as m:
        m.setattr(updater.shutil, "move", move)
        with pytest.raises(PowerCut):
            updater.swap(plan(home, place, new, "1.1.0", "1.0.0"))
    monkeypatch.setattr(updater, "__version__", "1.1.0")
    monkeypatch.setattr(updater, "root", lambda: place)
    updater.tidy()                                            # somebody still works on it: hands off
    assert (place / "jester-cli.old").exists() or at == 3
    monkeypatch.setattr(updater, "_wait_gone", lambda pid, s: True)
    updater.tidy()
    assert version(place) == "1.1.0" and sorted(p.name for p in place.iterdir()) == WHOLE
    assert updater.previous() == "1.0.0" and version(home / "updates/1.0.0/Jester") == "1.0.0" and not (home / "updates" / "swap.json").exists()


@posix
def test_a_way_back_that_is_blocked_is_tried_again(tmp_path, home, monkeypatch):
    """A scanner holds a file just when the old version should go back in."""
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0", app=DEAD)
    real = os.rename

    def rename(a, b):
        if str(a).endswith("_internal.old"):
            raise PermissionError
        real(a, b)
    with monkeypatch.context() as m:
        m.setattr(updater.os, "rename", rename)
        assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0"), starts_s=2) == 1
    assert sign_in(tmp_path).exists() and (home / "updates" / "swap.json").exists()
    monkeypatch.setattr(updater, "_wait_gone", lambda pid, s: True)
    assert updater.recover() == 0 and version(place) == "1.0.0" and sorted(p.name for p in place.iterdir()) == WHOLE


@posix
def test_it_waits_until_jester_has_quit(tmp_path, home):
    place = build(tmp_path / "apps" / "Jester", "1.0.0")
    new = build(home / "updates" / "1.1.0" / "Jester", "1.1.0")
    running = subprocess.Popen(["sleep", "30"])
    try:
        assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0", pid=running.pid), wait_s=0.5) == 1
        assert version(place) == "1.0.0"
    finally:
        running.kill()
        running.wait()
    assert updater.swap(plan(home, place, new, "1.1.0", "1.0.0", pid=running.pid), wait_s=5) == 0


def test_where_jester_cant_replace_itself(tmp_path, monkeypatch):
    assert updater.root() is None and "pip" in updater.cannot(None)
    assert "Applications" in updater.cannot(Path("/private/var/folders/x/AppTranslocation/1/d/Jester.app"))
    monkeypatch.setattr(updater.os, "access", lambda p, how: False)
    assert "may not change" in updater.cannot(tmp_path)


def test_odd_state_is_no_version(home):
    (home / "updates").mkdir(parents=True)
    for bad in ("not json", "[]", '{"ready": "../../etc", "previous": "../x"}', '{"ready": "9.9.9"}'):
        (home / "updates" / "state.json").write_text(bad)
        assert updater.ready() == "" and updater.previous() == "" and updater.started() == ""
        with pytest.raises(updater.UpdateError):
            updater.install()
        with pytest.raises(updater.UpdateError):
            updater.go_back()


# --- the page

def wait(qapp, ok):
    for _ in range(400):
        qapp.processEvents()
        if ok():
            return
        time.sleep(0.01)
    raise AssertionError("nothing happened")


def test_the_way_back_shows_though_the_window_was_built_first(monkeypatch):
    """Without a saved key, setup opens by itself after an update, a moment before the old version is put aside."""
    from PySide6.QtWidgets import QApplication
    qapp = QApplication.instance() or QApplication([])
    from jester_desktop.about_page import UpdateBox
    state = {"previous": ""}
    monkeypatch.setattr(updater, "ready", lambda: "")
    monkeypatch.setattr(updater, "previous", lambda: state["previous"])
    box = UpdateBox()
    state["previous"] = "1.0.0"
    box.show()
    qapp.processEvents()
    assert box.back.text() == "Go back to 1.0.0" and not box.back.isHidden()
    box._busy = True                        # a download that runs while you look at another page keeps its line
    box.show_state("Downloading… 50%")
    box.hide()
    box.show()
    assert box.note.text() == "Downloading… 50%"
    box.close()


def test_the_buttons(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    qapp = QApplication.instance() or QApplication([])
    from jester_desktop.about_page import UpdateBox
    offer = updater.Offer("1.1.0", "f", "u", "s", 50_000_000)
    monkeypatch.setattr(updater, "look", lambda: offer)
    monkeypatch.setattr(updater, "root", lambda: tmp_path)
    state = {"ready": "", "previous": "", "installed": 0}
    monkeypatch.setattr(updater, "ready", lambda: state["ready"])
    monkeypatch.setattr(updater, "previous", lambda: state["previous"])
    monkeypatch.setattr(updater, "install", lambda: state.update(installed=state["installed"] + 1))
    monkeypatch.setattr(updater, "go_back", lambda: state.update(installed=-1))

    def get(o, step, stop):
        step("Downloading", 0.5)
        for _ in range(300):
            if stop():
                raise updater.Stopped
            time.sleep(0.01)
            if state.get("finish"):
                state["ready"] = "1.1.0"
                return
    monkeypatch.setattr(updater, "get", get)
    box = UpdateBox()
    quits = []
    box.on_restart = lambda: quits.append(1)
    assert box.main.text() == "Check for updates" and box.back.isHidden()
    box.main.click()
    wait(qapp, lambda: not box._busy)
    assert box.main.text() == "Get 1.1.0 (50 MB)" and "1.1.0 is out" in box.note.text()
    box.main.click()
    wait(qapp, lambda: "50%" in box.note.text())
    box.stop.click()
    wait(qapp, lambda: not box._busy)
    assert "Stopped" in box.note.text()
    state["finish"] = True
    box.main.click()
    wait(qapp, lambda: not box._busy)
    assert box.main.text() == "Restart as 1.1.0" and state["installed"] == 0        # nothing restarts by itself
    box.not_now = lambda: "A task is running."
    box.main.click()
    assert box.note.text() == "A task is running." and not quits
    box.not_now = lambda: ""
    box.main.click()
    assert state["installed"] == 1 and quits == [1]
    state.update(ready="", previous="1.0.0")
    box.show_state()
    box.back.click()
    assert state["installed"] == 1 and box.back.text() == "Restart now"             # it asks first
    box.back.click()
    assert state["installed"] == -1 and quits == [1, 1]
