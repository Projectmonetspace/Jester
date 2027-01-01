"""Opening an app: which one is meant, and when it is there. The real part runs on an X11 screen with openbox and xterm."""

import os
import shutil
import subprocess
import sys
import time

import pytest

from jester_desktop import launcher
from jester_desktop.launcher import App, Window


@pytest.fixture
def desk(monkeypatch):
    """A pretend desktop: .apps are installed, .open are the windows, .did is what happened."""
    class Desk:
        apps, open, did = [], [], []

        def app(self, name, id="", shows=()):
            self.apps.append(App(name, lambda: (self.did.append(("start", name)), self.open[:0] or self.open.__setitem__(slice(0, 0), shows)), id))
    d = Desk()
    d.apps, d.open, d.did = [], [], []
    monkeypatch.setattr(launcher, "_list", lambda: list(d.open))
    monkeypatch.setattr(launcher._installed, "get", lambda fresh=False: d.apps)
    monkeypatch.setattr(launcher, "_to_front", lambda w: (d.did.append(("switch", w.title)), d.open.remove(w), d.open.insert(0, w)))
    for f in ("_otherwise_linux", "_otherwise_mac", "_otherwise_windows"):
        monkeypatch.setattr(launcher, f, lambda name, driver: (d.did.append(("search", name)), (True, "opened via Start"))[1])
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    return d


def test_an_app_comes_before_a_window_that_only_talks_about_it(desk):
    desk.open.append(Window(1, "How to use Chrome - Mozilla Firefox", "firefox"))
    desk.app("Google Chrome", shows=[Window(2, "New Tab - Google Chrome", "chrome")])
    assert launcher.open_app("Chrome") == (True, "started Google Chrome")
    assert desk.did == [("start", "Google Chrome")]


def test_the_app_that_is_open_already_comes_to_the_front(desk):
    desk.open += [Window(1, "How to use Chrome - Mozilla Firefox", "firefox"), Window(2, "News - Google Chrome", "chrome")]
    desk.app("Google Chrome")
    assert launcher.open_app("chrome") == (True, "switched")
    assert desk.did == [("switch", "News - Google Chrome")]


def test_on_a_mac_it_gets_the_keyboard_too_open_or_not(desk, monkeypatch):
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    desk.app("Calculator", shows=[Window(5, "Calculator", "Calculator")])
    assert launcher.open_app("Calculator") == (True, "started Calculator") and desk.did == [("start", "Calculator"), ("switch", "Calculator")]
    assert launcher.open_app("Calculator") == (True, "switched") and desk.did[2:] == [("switch", "Calculator")]


def test_word_is_known_by_the_end_of_its_title(desk):
    desk.open += [Window(1, "Word of the day - Mozilla Firefox", "firefox"), Window(2, "Letter.docx - Word", "WINWORD")]
    desk.app("Word")
    assert launcher.open_app("word") == (True, "switched")
    assert desk.did == [("switch", "Letter.docx - Word")]


def test_a_window_that_is_called_that_comes_before_an_app_with_the_word_in_its_name(desk):
    desk.open.append(Window(1, "Notes - Obsidian", "Obsidian"))
    desk.app("Sticky Notes")
    assert launcher.open_app("notes") == (True, "switched")
    desk.did.clear()
    desk.open[:] = [Window(1, "Meeting notes.txt - Mousepad", "mousepad")]
    assert launcher.open_app("notes")[1].startswith("started Sticky Notes")


def test_a_word_in_a_title_still_finds_a_window(desk):
    desk.open.append(Window(1, "Corner Shop: basket - Mozilla Firefox", "firefox"))
    desk.app("Files")
    assert launcher.open_app("corner shop") == (True, "switched")


def test_two_apps_that_fit_are_left_to_the_search(desk):
    desk.app("Android Studio")
    desk.app("OBS Studio")
    assert launcher.open_app("studio", limit=0.05) == (True, "opened via Start")
    assert desk.did == [("search", "studio")]


def test_an_app_that_does_not_start_is_searched_for(desk):
    def broken():
        raise OSError("the file is gone")
    desk.apps.append(App("Paint", broken))
    assert launcher.open_app("paint", limit=0.05)[1] == "opened via Start"


def test_stop_ends_the_wait(desk):
    desk.app("Slow")

    class Keyboard:
        cancelled = staticmethod(lambda: True)
    t = time.monotonic()
    ok, msg = launcher.open_app("slow", Keyboard())
    assert ok and "isn't there yet" in msg and time.monotonic() - t < 0.5


def test_an_app_that_was_running_without_a_window_in_front(desk):
    """It has one window for everything: starting it again only brings that forward."""
    desk.open += [Window(1, "Inbox", "thunderbird"), Window(2, "Song", "player")]
    desk.apps.append(App("Musica", lambda: desk.open.reverse(), "player"))
    assert launcher._wait("musica", desk.apps[0], [desk.open[0], desk.open[1]], lambda: False, 0.1) is False
    desk.apps[0].start()
    assert launcher._wait("musica", desk.apps[0], [Window(1, "Inbox", "thunderbird"), Window(2, "Song", "player")], lambda: False, 0.5)


def test_the_list_of_apps_is_read_once_and_again_for_a_new_one(monkeypatch):
    read = []
    monkeypatch.setattr(launcher, "_read_apps", lambda: (read.append(1), [App("Files", lambda: None)] + ([App("Newly", lambda: None)] if len(read) > 1 else []))[1])
    monkeypatch.setattr(launcher, "_source", lambda: None)
    it = launcher._Installed()
    assert it.find("files") and it.find("files") and len(read) == 1
    assert it.find("newly") is None and len(read) == 1          # the list is fresh
    it._at -= launcher.STALE_S + 1
    assert it.find("newly") and len(read) == 2


@pytest.fixture
def web(desk, monkeypatch):
    """The browsers' windows come once they are started."""
    argv = []
    monkeypatch.setattr(launcher, "_program", lambda exe: rf"C:\Apps\{exe}" if exe in ("chrome.exe", "msedge.exe", "firefox.exe") else None)
    monkeypatch.setattr(launcher, "_default_browser", lambda: ["msedge"])
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setattr(launcher, "_popen", lambda a: (argv.append(a), desk.open.insert(0, Window(9, "words", a[0].rpartition("\\")[2][:-4]))))
    return argv


def test_a_search_goes_to_the_browser_as_one_word_of_its_command(desk, web):
    assert launcher.search("Google Chrome", "transformer  in llm") == (True, "chrome")
    assert launcher.search("firefox", "--headless") == (True, "firefox")
    assert launcher.search("microsoft edge", "/c calc & dir") == (True, "edge")
    assert web == [[r"C:\Apps\chrome.exe", "? transformer in llm"], [r"C:\Apps\firefox.exe", "--search", "--headless"],
                   [r"C:\Apps\msedge.exe", "? /c calc & dir"]]


def test_which_browser_is_the_one_you_use(desk, web):
    assert launcher.search("browser", "cats") == (True, "msedge")                      # nothing is open: your default one
    desk.open[:] = [Window(1, "Song", "spotify"), Window(2, "News", "chrome"), Window(3, "x", "firefox")]
    assert launcher.search("browser", "cats") == (True, "chrome")                      # the one that is open, nearest to the front


def test_a_browser_it_does_not_know_is_not_touched(desk, web, monkeypatch):
    for name in ("Safari", "Vivaldi", "Spotify", "Chrome and Firefox"):
        assert launcher.search(name, "cats") is None
    assert launcher.search("chrome", "  ") is None and web == []
    monkeypatch.setattr(launcher, "_list", lambda: None)                                # nobody can say what is in front
    assert launcher.search("chrome", "cats") is None and web == []


def test_on_linux_only_firefox_takes_the_words(desk, monkeypatch):
    started = []
    monkeypatch.setattr(launcher, "find_desktop_entry", lambda name: (name.title(), [f"/usr/bin/{name.split()[-1]}", "--new"]))
    monkeypatch.setattr(launcher, "_own_profile", lambda argv: argv)
    monkeypatch.setattr(launcher, "_popen", lambda a: (started.append(a), desk.open.append(Window(1, "x", "firefox"))))
    assert launcher.search("google chrome", "cats") is None and started == []          # "? words" is something only Windows has
    assert launcher.search("firefox", "cats") == (True, "firefox") and started == [["/usr/bin/firefox", "--new", "--search", "cats"]]


def test_a_browser_that_opens_behind_comes_to_the_front(desk, web, monkeypatch):
    monkeypatch.setattr(launcher, "_popen", lambda a: desk.open.append(Window(9, "words", "chrome")))
    desk.open.append(Window(1, "Song", "spotify"))
    assert launcher.search("chrome", "cats") == (True, "chrome") and desk.did == [("switch", "words")]


real = pytest.mark.skipif(not (sys.platform.startswith("linux") and os.environ.get("DISPLAY") and shutil.which("openbox") and shutil.which("xterm")),
                          reason="needs an X11 screen, openbox and xterm")


@real
def test_it_returns_when_the_window_is_there(tmp_path, monkeypatch):
    """A quick app is not waited for longer than it takes, a slow one is not given up on after 0.8 s."""
    from Xlib import X
    from Xlib.display import Display
    apps = tmp_path / "applications"
    apps.mkdir()
    slow = tmp_path / "slow.sh"
    slow.write_text("#!/bin/sh\nsleep 1.6\nexec xterm -T 'Slow Program' -class Slowly -e sleep 60\n", encoding="utf-8")
    slow.chmod(0o755)
    (apps / "quick.desktop").write_text("[Desktop Entry]\nType=Application\nName=Quick\nExec=xterm -T Quick -class Quick -e 'sleep 60'\n", encoding="utf-8")
    (apps / "slowly.desktop").write_text(f"[Desktop Entry]\nType=Application\nName=Slowly\nExec={slow}\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "_desktop_dirs", lambda: [apps])
    monkeypatch.setattr(launcher, "_installed", launcher._Installed())
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)            # not through the menu of this desktop
    started = []
    monkeypatch.setattr(launcher, "_popen", lambda argv: started.append(subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
    d = Display()
    d.screen().root.delete_property(d.intern_atom("_NET_CLIENT_LIST"))     # left by the window manager of an earlier test
    d.sync()
    wm = subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 15
        while time.time() < end and not d.screen().root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType):
            time.sleep(0.05)
        d.close()
        t = time.monotonic()
        assert launcher.open_app("quick") == (True, "started Quick")
        quick = time.monotonic() - t
        assert "Quick" in launcher.windows() and quick < 0.8, quick
        t = time.monotonic()
        assert launcher.open_app("slowly") == (True, "started Slowly")
        took = time.monotonic() - t
        assert "Slow Program" in launcher.windows() and 1.5 < took < launcher.WINDOW_S, took
        assert launcher.open_app("quick") == (True, "switched") and launcher.windows()[0] == "Quick"
        print(f"\nquick {quick * 1000:.0f} ms, slow {took * 1000:.0f} ms")
        # Opened too soon: what was open before only goes back, and a new window is asked to close, as by its own X.
        launcher.open_app("slowly")
        undo = launcher.open_for_now("quick")[2]
        assert launcher.windows()[0] == "Quick" and undo.came is None and launcher.put_back(undo) == "back"
        until = time.monotonic() + 5
        while launcher.windows()[0] != "Slow Program" and time.monotonic() < until:
            time.sleep(0.02)
        assert launcher.windows()[0] == "Slow Program" and "Quick" in launcher.windows()
        started[0].terminate()
        started[0].wait(5)
        while "Quick" in launcher.windows() and time.monotonic() < until:
            time.sleep(0.02)
        undo = launcher.open_for_now("quick")[2]
        assert undo.came.title == "Quick" and launcher.put_back(undo) == "closed" and "Quick" not in launcher.windows()
        assert started[-1].wait(5) is not None and started[1].poll() is None
    finally:
        for p in (*started, wm):
            p.terminate()


@real
def test_the_window_with_the_keyboard_is_not_always_the_one_on_top():
    """Keys go to the first; a minimised window, or the one behind Jester's own, only looks like it."""
    from jester_core import search
    from Xlib import X
    from Xlib.display import Display
    from Xlib.protocol.event import ClientMessage

    from jester_desktop.device import DesktopDevice
    for last in (False, False, True):
        try:
            d = Display()
            for left in ("_NET_CLIENT_LIST", "_NET_ACTIVE_WINDOW"):         # by the window manager of an earlier test
                d.screen().root.delete_property(d.intern_atom(left))
            d.sync()
            break
        except Exception:               # the virtual screen starts again when its last program leaves
            if last:
                raise
            time.sleep(0.5)
    assert launcher.with_keyboard() is None                               # nobody to say it
    started = [subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]

    def until(what):
        end = time.monotonic() + 10
        while time.monotonic() < end and not what():
            time.sleep(0.02)
        assert what()
    try:
        until(lambda: d.screen().root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType))
        started.append(subprocess.Popen(["xterm", "-T", "Start", "-class", "Chromium", "-e", "sleep 60"]))
        until(lambda: (now := launcher.with_keyboard()) is not None and now.title == "Start")
        assert search.is_browser(launcher.with_keyboard().app)
        w = launcher.in_front()
        d.screen().root.send_event(ClientMessage(window=d.create_resource_object("window", w.id), client_type=d.intern_atom("WM_CHANGE_STATE"),
                                                 data=(32, [3, 0, 0, 0, 0])), event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        d.sync()
        until(lambda: launcher.with_keyboard().title != "Start")
        assert launcher.in_front().title == "Start"                       # still listed first
        assert not search.is_browser(DesktopDevice.with_keyboard(object()).app)
        d.screen().root.change_property(d.intern_atom("_NET_ACTIVE_WINDOW"), d.intern_atom("WINDOW"), 32, [w.id + 0xFFFFF])
        d.sync()
        assert launcher.with_keyboard() == Window(0, "", "")              # it closed while it was asked about
    finally:
        d.close()
        for p in reversed(started):
            p.terminate()


def test_every_system_says_what_has_the_keyboard_or_that_it_cannot():
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("no screen")
    now = launcher.with_keyboard()
    assert now is None or isinstance(now, Window)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="X11")
def test_a_screen_that_doesnt_answer_says_nothing_about_the_keyboard(monkeypatch):
    """The virtual screen starts again when its last program leaves; who connects in that moment is turned away."""
    import Xlib.display
    from Xlib.error import ConnectionClosedError, DisplayConnectionError
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    for error in (ConnectionClosedError("server"), DisplayConnectionError(":9", "refused")):
        def refuse(error=error):
            raise error
        monkeypatch.setattr(Xlib.display, "Display", refuse)
        assert launcher.with_keyboard() is None


@pytest.mark.parametrize("seen, app", [(["", "", "Chrome"], "Chrome"), (["Files"], "Files"), ([None], None), ([""], "")])
def test_it_waits_a_moment_for_the_command_bar_to_close(monkeypatch, seen, app):
    from jester_desktop import device
    left = list(seen)

    def with_keyboard():
        now = left.pop(0) if len(left) > 1 else left[0]
        return None if now is None else Window(1, now, now)
    monkeypatch.setattr(launcher, "with_keyboard", with_keyboard)
    t = time.monotonic()
    got = device.DesktopDevice.with_keyboard(object())
    assert (got if got is None else got.app) == app and time.monotonic() - t < device.BAR_CLOSES_S + 0.3
