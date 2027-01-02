"""Desktop control: coordinate mapping, accessibility conversion, safety listeners, runner, voice, command bar.

Nothing here moves the real mouse or types. Tests that need pynput (an X server on Linux)
skip without one; run the suite under xvfb-run to include them.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from jester_core.config import DEFAULTS, load
from jester_core.loop import AgentControl
from jester_desktop import a11y, launcher
from jester_desktop.a11y import Node, Snapshot, to_elements
from jester_desktop.capture import Monitor, ScreenMap, mask_rects
from jester_desktop.guard import Guard, GuardCallbacks
from jester_desktop.input import InjectionLog, key_code, key_for
from jester_desktop.link import ScreenLink


def _pynput():
    try:
        from pynput import keyboard
    except Exception as e:  # no X server
        pytest.skip(f"pynput needs a display: {e}")
    return keyboard


# --------------------------------------------------------------------------- capture mapping

def test_screenmap_hidpi_and_offset_monitor():
    # macOS Retina: input in points (1440x900), screenshot in pixels (2880x1800), second monitor at x=1920.
    m = ScreenMap(Monitor(2, 1920, 0, 1440, 900), 2880, 1800)
    assert m.sx == pytest.approx(2.0)
    assert m.to_input(0, 0) == (1920, 0)
    assert m.to_input(2880, 1800)[0] <= 1920 + 1440          # clamped onto the monitor
    x, y = m.to_input(1000, 500)
    assert (x, y) == pytest.approx((1920 + 500, 250))
    assert m.from_input(x, y) == pytest.approx((1000, 500))
    assert m.rect_from_input(1920 + 10, 20, 30, 40) == pytest.approx((20, 40, 60, 80))


def test_screenmap_negative_origin():
    m = ScreenMap(Monitor(1, -1280, -200, 1280, 1024), 1280, 1024)
    assert m.to_input(640, 512) == pytest.approx((-640, 312))
    assert m.to_input(-50, -50) == pytest.approx((-1280, -200))  # clamped


def test_mask_rects_paints_over_with_surrounding_colour():
    img = Image.new("RGB", (100, 60), (30, 120, 200))
    img.paste((255, 0, 255), (40, 20, 60, 40))               # the "HUD"
    out = mask_rects(img, [(40, 20, 20, 20)])
    assert out.getpixel((50, 30)) == (30, 120, 200)
    assert img.getpixel((50, 30)) == (255, 0, 255)            # original untouched


# --------------------------------------------------------------------------- accessibility → elements

def _snap(*nodes: Node) -> Snapshot:
    return Snapshot(list(nodes), app="Mail", title="Inbox", ms=3.0)


def test_to_elements_scales_clips_orders_and_hides_passwords():
    smap = ScreenMap(Monitor(1, 0, 0, 1000, 500), 2000, 1000)   # HiDPI 2x
    snap = _snap(
        Node("button", (800, 400, 80, 30), name="Send"),
        Node("text_field", (100, 100, 300, 30), name="To", value="sam@example.com", editable=True),
        Node("text_field", (100, 150, 300, 30), name="Password", value="hunter2", password=True, editable=True),
        Node("text", (100, 20, 200, 20), name="Inbox"),
        Node("other", (0, 0, 1000, 500)),                          # window-sized container
        Node("button", (1200, 100, 50, 20), name="Elsewhere"),     # on another monitor
        Node("button", (10, 10, 1, 1), name="Tiny"),
    )
    els = to_elements(snap, smap)
    names = [e.name for e in els]
    assert names == ["Inbox", "To", "Password", "Send"]            # reading order
    assert [e.id for e in els] == [1, 2, 3, 4]
    send = els[-1]
    assert send.bounds == pytest.approx((1600, 800, 160, 60))      # screenshot pixels
    pw = els[2]
    assert pw.password and pw.value == ""                          # never shown to the model


def test_a_terminals_text_is_kept_even_when_it_fills_the_screen():
    smap = ScreenMap(Monitor(1, 0, 0, 1000, 500), 1000, 500)
    els = to_elements(_snap(Node("text", (0, 0, 1000, 500), name="Terminal", value="$ rm old", focused=True),
                            Node("text", (0, 0, 1000, 500), name="Window")), smap)
    assert [e.value for e in els] == ["$ rm old"]                  # the approval card shows what waits there


def test_to_elements_limit_keeps_actionable():
    smap = ScreenMap(Monitor(1, 0, 0, 1000, 1000), 1000, 1000)
    nodes = [Node("text", (10, i * 10, 100, 8), name=f"label {i}") for i in range(50)]
    nodes += [Node("button", (500, i * 10, 50, 8), name=f"b{i}") for i in range(10)]
    els = to_elements(_snap(*nodes), smap, limit=20)
    assert len(els) == 20
    assert sum(e.role == "button" for e in els) == 10


def test_backend_choice_is_per_platform():
    assert a11y.backend() is not None
    assert a11y.NoBackend().snapshot() is None


# --------------------------------------------------------------------------- guard (takeover, Esc Esc, hotkeys)

def _guard(**cb):
    log = InjectionLog()
    calls: list[tuple] = []
    callbacks = GuardCallbacks(stop=lambda: calls.append(("stop",)),
                               takeover=lambda r: calls.append(("takeover", r)),
                               hotkey=lambda n: calls.append(("hotkey", n)),
                               talk=lambda d: calls.append(("talk", d)))
    return Guard(log, callbacks), log, calls


def test_guard_ignores_own_moves_and_pauses_on_user_moves():
    g, log, calls = _guard()
    g.arm((100, 100))
    g._on_move(300, 300, injected=True)          # pynput's injected flag
    log.mark((500, 500), hold_s=1.0)
    g._on_move(503, 501)                         # our glide, flag missing (some backends)
    assert calls == []
    g._on_move(503 + 40, 501)                    # within our busy window but far away: still ours? no → user
    log.busy_until = 0
    g._on_move(900, 900)
    assert calls and calls[-1][0] == "takeover" and "mouse" in calls[-1][1]
    assert not g.armed                           # one pause per takeover


def test_guard_deadband_and_disarmed():
    g, _log, calls = _guard()
    g._on_move(10, 10)
    assert calls == []                           # not armed: nothing to pause
    g.arm((100, 100))
    g._on_move(104, 103)                         # hand tremor
    assert calls == []
    g._on_click(104, 103, None, True)
    assert calls[-1] == ("takeover", "You clicked, so I paused")


def test_guard_hotkeys_match_windows_style_keys():
    kb = _pynput()
    g, _log, calls = _guard()
    g.load_hotkeys()
    g.arm((0, 0))
    g._on_press(kb.Key.ctrl_r)
    g._on_press(kb.Key.alt_gr)
    g._on_press(kb.KeyCode(vk=0x56, char="\x16"))  # Ctrl+V as Windows reports it
    assert calls == [("talk", True)]


def test_guard_double_esc_stops_and_hotkeys_fire():
    kb = _pynput()
    g, _log, calls = _guard()
    g.load_hotkeys()
    g.arm((0, 0))
    g._on_press(kb.Key.esc)
    g._on_release(kb.Key.esc)
    assert calls[-1] == ("takeover", "Paused. Press Esc again to stop")
    g._on_press(kb.Key.esc)
    assert calls[-1] == ("stop",)
    calls.clear()
    g.arm((0, 0))
    for k in (kb.Key.ctrl_l, kb.Key.alt_l):
        g._on_press(k)                           # modifiers alone are not a takeover
    assert calls == []
    g._on_press(kb.KeyCode.from_char("v"))
    assert calls == [("talk", True)]
    g._on_release(kb.KeyCode.from_char("v"))
    assert calls[-1] == ("talk", False)
    g._on_press(kb.KeyCode.from_char("j"))
    assert calls[-1] == ("hotkey", "command_bar")


# --------------------------------------------------------------------------- screen link

def test_link_moves_hud_away_from_target_and_lets_clicks_through():
    link = ScreenLink()
    link.publish_map(ScreenMap(Monitor(1, 0, 0, 1000, 600), 1000, 600))
    link.set_hud_rects([(400, 0, 200, 60)], [])
    moves, through = [], []

    def dodge(bottom, ev):                        # the GUI moves the pill, publishes rects, then says done
        moves.append(bottom)
        link.set_hud_rects([(400, 540, 200, 60)] if bottom else [(400, 0, 200, 60)], [])
        ev.set()
    link.on_dodge = dodge
    link.on_pass_through = lambda on, ev: (through.append(on), ev.set())
    link.clear_of(700, 300)                       # not under the pill: nothing moves
    assert moves == []
    link.clear_of(500, 30)                        # a search bar under the pill at the top
    assert moves == [True] and not link.blocks(500, 30)
    link.clear_of(500, 570)                       # a target at the bottom now: back to the top
    assert moves == [True, False] and through == []
    link.on_dodge = lambda bottom, ev: ev.set()  # the pill can't get out of the way (too big)
    link.clear_of(500, 30)
    assert through == [True]
    link.release()
    link.release()
    assert through == [True, False]


def test_link_blocks_and_hides_for_capture():
    link = ScreenLink()
    link.set_hud_rects([(100, 0, 200, 40)], [(86, -14, 228, 68)])
    assert link.blocks(150, 20) and not link.blocks(150, 80)
    with link.hidden_for_capture() as hidden:
        assert hidden is False                    # no GUI hook: caller masks instead
    seen = []

    def hide(on, ev):
        seen.append(on)
        ev.set()
    link.on_capture_hide = hide
    with link.hidden_for_capture() as hidden:
        assert hidden is True
    assert seen == [True, False]
    smap = ScreenMap(Monitor(1, 0, 0, 1000, 500), 2000, 1000)
    assert link.mask_rects_px(smap)[0] == pytest.approx((172, -28, 456, 136))
    maps = []
    link.on_map = maps.append
    link.publish_map(smap)
    link.publish_map(ScreenMap(Monitor(1, 0, 0, 1000, 500), 2000, 1000))
    assert len(maps) == 1                         # only changes are published


# --------------------------------------------------------------------------- launcher

def test_late_echoes_of_jesters_own_input_are_not_yours():
    """On a slow computer the listener hears Jester's click well after it happened: it paused with "You clicked"."""
    from pynput import keyboard as kb
    g, log, calls = _guard()
    g.arm((0, 0))
    log.expect((400.0, 400.0), (400.0, 400.0), 0xFF0D)
    log.busy_until = 0
    g._on_click(400, 400, None, True)
    g._on_click(400, 400, None, False)
    g._on_press(kb.KeyCode.from_vk(0xFF0D))
    assert not calls and log.user_at == 0
    g._on_click(400, 400, None, True)         # each is claimed once: this one is yours
    assert len(calls) == 1


def test_esc_twice_stops_while_jester_types():
    from pynput import keyboard as kb
    g, log, calls = _guard()
    g.arm((0, 0))
    log.mark(hold_s=5)
    g._on_press(kb.Key.esc)
    g._on_press(kb.Key.esc)
    assert "stop" in [c if isinstance(c, str) else c[0] for c in calls]
    calls.clear()
    log.expect(key_code(kb.Key.esc))          # Jester's own Esc (closing a menu) is not half of yours
    g._on_press(kb.Key.esc)
    assert not calls


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="X11")
def test_the_same_key_twice_is_pressed_twice(monkeypatch):
    """LibreOffice took two quick presses of one key for a held one: 599.1 was written into the sheet as 59.1."""
    pytest.importorskip("Xlib")
    from jester_desktop import input as inp
    did = []

    class Keys:
        press = staticmethod(lambda k: did.append("down"))
        release = staticmethod(lambda k: did.append("up"))
    try:
        from pynput.keyboard import KeyCode  # noqa: F401
    except Exception:
        pytest.skip("pynput needs an X11 screen")
    d = inp.InputDriver.__new__(inp.InputDriver)
    d.kb, d.log = Keys(), inp.InjectionLog()
    monkeypatch.setattr(d, "_x11_keys", lambda: {c: (ord(c), False) for c in "59.1ab"}, raising=False)
    monkeypatch.setattr(inp.time, "sleep", lambda s: did.append("wait"))
    d._type("599.1")
    assert did == ["down", "up", "down", "up", "wait", "down", "up", "down", "up", "down", "up"]
    did.clear()
    d._type("ab")
    assert "wait" not in did           # ordinary text isn't slower


@pytest.mark.skipif(not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"), reason="X11")
def test_jesters_own_keys_and_clicks_never_pause_it():
    """The whole way round: sent to the X server, heard by the listeners, with the time window long over."""
    from jester_desktop.input import InputDriver
    g, log, calls = _guard()
    log.busy = lambda: False                   # as on a slow computer
    assert g.start()
    try:
        time.sleep(0.4)
        d = InputDriver(log)
        d.move(200, 200)
        time.sleep(0.2)
        g.arm(d.position())
        for keys in (["esc"], ["ctrl", "s"], ["enter"], ["shift", "tab"]):
            d.hotkey(keys)
        d.type_text("Ab 1!\nz")
        d.click(200, 200, count=2)
        d.drag(205, 205, 260, 240)
        time.sleep(0.5)
        assert calls == []
        d.mouse.position = (320, 300)          # a move it did not make is yours
        time.sleep(0.3)
        assert calls == [("takeover", "You moved the mouse, so I paused")]
        calls.clear()
        g.arm(d.position())
        d.kb.press(key_for("f9"))              # a key it did not announce is somebody else's
        d.kb.release(key_for("f9"))
    finally:
        g.stop_listening()


def test_a_minimised_window_comes_back_by_title_or_kind():
    """Asked for "browser" with one open but minimised, it knew only the installed apps."""
    from jester_desktop import launcher
    if not os.environ.get("DISPLAY") or not shutil.which("openbox") or shutil.which("xterm") is None:
        pytest.skip("needs an X11 screen, openbox and xterm")
    from Xlib import X
    from Xlib.display import Display

    def start(*cmd):
        started.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    started = []
    try:
        start("openbox")
        from Xlib.error import BadWindow
        # A previous WM can leave root properties behind on a shared Xvfb.
        # Require the live selection owner and the reciprocal EWMH check before launching clients.
        d, end = Display(), time.monotonic() + 15
        root = d.screen().root
        atom = d.intern_atom("_NET_SUPPORTING_WM_CHECK")
        try:
            while time.monotonic() < end:
                assert started[0].poll() is None, "Openbox exited during startup"
                check = root.get_full_property(atom, X.AnyPropertyType)
                if check and check.value and d.get_selection_owner(d.intern_atom("WM_S0")):
                    try:
                        child = d.create_resource_object("window", int(check.value[0]))
                        peer = child.get_full_property(atom, X.AnyPropertyType)
                        if (peer and peer.value == check.value and
                                root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)):
                            break
                    except BadWindow:
                        pass
                time.sleep(0.05)
            else:
                pytest.fail("No live EWMH window manager")
        finally:
            d.close()
        start("xterm", "-T", "Corner Shop", "-class", "Chromium-browser", "-e", "sleep", "60")
        start("xterm", "-T", "Notes", "-e", "sleep", "60")
        while len(launcher.windows()) < 2 and time.monotonic() < end:
            time.sleep(0.1)
        assert set(launcher.windows()) == {"Corner Shop", "Notes"}
        for name in ("corner shop", "browser"):
            subprocess.run(["xdotool", "search", "--name", "Corner Shop", "windowminimize"], check=False)
            assert launcher.windows(go_to="Notes") == ["Notes"]
            time.sleep(0.3)
            assert launcher.windows()[0] == "Notes"
            assert launcher.open_app(name) == (True, "switched")
            time.sleep(0.3)
            assert launcher.windows()[0] == "Corner Shop"
        ok, why = launcher.open_app("Spreadsheet Wizard")
        assert not ok and "Open windows: “Corner Shop”, “Notes”" in why
    finally:
        for p in started:
            p.terminate()
        for p in started:
            p.wait(timeout=5)


def test_an_app_that_is_not_there_names_those_that_are(tmp_path, monkeypatch):
    from jester_desktop import launcher
    apps = tmp_path / "applications"
    apps.mkdir()
    for stem, extra in (("galculator", "Name=Galculator"), ("xterm", "Name=XTerm\nCategories=System;TerminalEmulator;"),
                        ("top", "Name=Top\nTerminal=true")):
        (apps / f"{stem}.desktop").write_text(f"[Desktop Entry]\nType=Application\nExec={stem}\n{extra}\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "_desktop_dirs", lambda: [apps])
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    monkeypatch.setattr(launcher, "_list", lambda: [])          # whatever is open on this computer
    assert launcher._otherwise_linux("calculator", None) == (False, "no app called “calculator” found. Installed: Galculator")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="X11")
def test_text_is_typed_with_real_key_presses():
    """Terminals ignore synthetic events: what Jester typed there was lost."""
    from jester_desktop.input import InputDriver
    from Xlib import X
    from Xlib.display import Display
    try:
        d = Display()
    except Exception:
        pytest.skip("no X server")
    win = d.screen().root.create_window(0, 0, 80, 60, 0, X.CopyFromParent, event_mask=X.KeyPressMask, override_redirect=True)
    win.map()
    d.sync()
    win.set_input_focus(X.RevertToParent, X.CurrentTime)
    d.sync()
    InputDriver().type_text("Ab 1!é/")
    time.sleep(0.3)
    d.sync()
    got = []
    while d.pending_events():
        e = d.next_event()
        if e.type == X.KeyPress and not 0xFFE1 <= (sym := d.keycode_to_keysym(e.detail, 0)) <= 0xFFEE:
            got.append((d.keycode_to_keysym(e.detail, 1 if e.state & X.ShiftMask else 0), bool(e.send_event)))
    win.destroy()
    d.close()
    real = "".join(chr(s) for s, sent in got if not sent)
    assert real == "Ab 1!/" and sum(1 for _, sent in got if sent) == 1       # é is on no key of this keyboard


def test_find_desktop_entry(tmp_path, monkeypatch):
    apps = tmp_path / "applications"
    apps.mkdir()
    (apps / "org.mozilla.firefox.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Firefox Web Browser\nGenericName=Web Browser\n"
        "Exec=firefox %u\n")
    (apps / "hidden.desktop").write_text("[Desktop Entry]\nType=Application\nName=Firefox Helper\n"
                                         "NoDisplay=true\nExec=helper\n")
    (apps / "gedit.desktop").write_text("[Desktop Entry]\nType=Application\nName=Text Editor\nExec=gedit %F\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "none"))
    from jester_desktop import launcher
    monkeypatch.setattr(launcher.Path, "home", lambda: tmp_path / "nohome")
    assert launcher.find_desktop_entry("firefox") == ("org.mozilla.firefox", ["firefox"])
    assert launcher.find_desktop_entry("text editor") == ("gedit", ["gedit"])
    assert launcher.find_desktop_entry("photoshop") is None


def test_a_folder_that_isnt_yours_doesnt_stop_every_app(tmp_path, monkeypatch):
    """A list of folders taken over from another account: opening anything failed with “Permission denied”."""
    from jester_desktop import launcher
    (tmp_path / "applications").mkdir()
    real = launcher.Path.is_dir

    def is_dir(self, *a, **k):
        if "theirs" in str(self):
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(launcher.Path, "is_dir", is_dir)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "theirs"))
    assert launcher._desktop_dirs()[0] == tmp_path / "applications"


# --------------------------------------------------------------------------- device: typing verification

class _FakeA11y:
    name = "fake"

    def __init__(self, value: str, password: bool = False):
        self.value, self.password = value, password

    def snapshot(self):
        return Snapshot([Node("text_field", (0, 0, 100, 20), value=self.value, focused=True,
                              password=self.password, editable=True)])


def _bare_device(backend, cfg=None):
    from jester_desktop.device import DesktopDevice
    d = DesktopDevice.__new__(DesktopDevice)
    d.cfg, d.a11y = cfg or {}, backend
    return d


def test_typed_landed_detects_lost_focus():
    assert _bare_device(_FakeA11y("hello")).typed_landed()
    assert not _bare_device(_FakeA11y("")).typed_landed()
    assert _bare_device(_FakeA11y("", password=True)).typed_landed()   # can't tell: don't guess
    assert _bare_device(a11y.NoBackend()).typed_landed()
    assert _bare_device(_FakeA11y(""), {"verify_typing": False}).typed_landed()


def test_text_that_went_into_another_field_is_noticed():
    """A click on "Email" was lost, so the address went behind the name that had just been typed."""
    def field(name, y, value="", focused=False):
        return Node("text_field", (0, y, 100, 20), name=name, value=value, focused=focused, editable=True)

    d, email = _bare_device(a11y.NoBackend()), "test@example.com"
    said = d._landed_wrong(email, (50, 50), [field("Your name", 0, "Test Customer" + email, True), field("Email", 40)])
    assert "'Your name'" in said and "'Email'" in said
    for fine in ([field("Your name", 0, "Test Customer"), field("Email", 40, email, True)],
                 [field("Your name", 0, "Test Customer" + email, True), field("Email", 40, email)],
                 [field("Search everywhere", 0, email, True)],        # a search button that opened a box of its own
                 [field("Your name", 0, "Test Customer", True), field("Email", 40)],   # a field that hides its value
                 []):
        assert d._landed_wrong(email, (50, 50), fine) == ""


@pytest.mark.parametrize("name,value,clear,dropped", [
    ("Address and search bar", "127.0.0.1:8765/", True, True),         # Chrome doesn't say that it added something
    ("Search with Google or enter address", "example.com/", False, True),
    ("Name", "127.0.0.1:8765/shop", True, True),                       # the field shows more than was typed
    ("Name", "127.0.0.1:8765/", True, False),
    ("Name", "127.0.0.1:8765/ and what was there", False, False),      # it wasn't cleared: that's your text
])
def test_enter_opens_the_address_that_was_typed(name, value, clear, dropped):
    """A browser completes 127.0.0.1:8765/ to the page you were on last, and Enter opened that one."""
    field = _FakeA11y(value)
    snap = field.snapshot()
    snap.nodes[0].name = name
    field.snapshot = lambda: snap
    d, did = _bare_device(field), []
    d._refs, d.page, d.link, d.map, d.on_wait, d.pointer, d.injected = {}, None, None, None, None, "strict", InjectionLog()
    d.input = SimpleNamespace(type_text=lambda text, clear=False, shift_enter=False: did.append(text), hotkey=lambda keys: did.append(keys[0]))
    assert d.perform({"action": "type", "text": "127.0.0.1:8765/", "clear": clear, "submit": True}, {}).ok
    assert did == ["127.0.0.1:8765/"] + ["delete"] * dropped + ["enter"]


def _typing_device(page=None, refs=None):
    d, did = _bare_device(_FakeA11y("hello")), []
    d._refs, d.page, d.link, d.map, d.on_wait, d.pointer, d.injected = refs or {}, page, None, None, None, "strict", InjectionLog()
    d.input = SimpleNamespace(type_text=lambda text, clear=False, shift_enter=False: did.append((text, shift_enter)),
                              hotkey=lambda keys: did.append("+".join(keys)))
    return d, did


def test_line_breaks_are_shift_enter_where_enter_sends():
    d, did = _typing_device()
    assert d.line_breaks({"action": "type", "text": "a\nb"}) == "shift"
    assert d.perform({"action": "type", "text": "a\nb", "breaks": "shift"}, {}).ok and did == [("a\nb", True)]


def test_enter_on_its_own_types_nothing():
    d, did = _typing_device()
    assert d.perform({"action": "type", "text": "", "submit": True}, {}).ok
    assert [x for x in did if x != ("", False)] == ["enter"]


def test_a_page_that_refuses_the_text_gets_no_keys():
    """The gate let the line breaks through because the extension puts text in without keys: never fall back to typing."""
    page = SimpleNamespace(active=True, names={}, do=lambda *a, **k: {"native": True}, link=SimpleNamespace(connected=False))
    d, did = _typing_device(page, {1: "r1"})
    act = {"action": "type", "target": {"element": 1}, "text": "a\nb"}
    assert d.line_breaks(act) == "text"
    r = d.perform({**act, "breaks": "text"}, {})
    assert not r.ok and "paragraph" in r.error and did == []


def test_the_keyboard_presses_shift_enter_between_lines():
    from jester_desktop.input import InputDriver
    d, did = InputDriver.__new__(InputDriver), []
    d.log = InjectionLog()
    d._type, d.hotkey = did.append, lambda keys: did.append("+".join(keys))
    d.type_text("a\r\nb\u2028c", shift_enter=True)
    assert did == ["a", "shift+enter", "b", "shift+enter", "c"]


# --------------------------------------------------------------------------- runner

class _FakeHud:
    def __init__(self):
        self.docs: list[dict] = []
        self.view = SimpleNamespace(on_button=None)
        self.on_steer = None
        self.docReceived = SimpleNamespace(emit=self.docs.append)

    def post(self, doc):
        self.docs.append(dict(doc))

    def attach_link(self, link):
        self.link = link


class _FakeInput:
    def __init__(self):
        self.released = 0

    def release_all(self):
        self.released += 1


class _FakeDevice:
    platform = "desktop"

    def __init__(self):
        self.injected = InjectionLog()
        self.input = _FakeInput()
        self.link = None


def test_interaction_approval_needs_a_click_and_times_out():
    from jester_desktop.runner import QtInteraction
    posted = []
    ui = QtInteraction(posted.append, None)
    ctl = AgentControl()
    threading.Timer(0.15, lambda: ui.answers.put(("approve", ""))).start()
    assert ui.approve("Send?", "send", 2.0, ctl) is True
    t = time.monotonic()
    assert ui.approve("Send?", "send", 0.2, ctl) is False          # silence means no
    assert time.monotonic() - t < 2
    ui.answers.put(("approve", ""))                                 # a stale click from before…
    threading.Timer(0.1, lambda: ui.answers.put(("cancel", ""))).start()
    assert ui.approve("Delete?", "delete", 2.0, ctl) is False       # …is not reused
    threading.Timer(0.1, lambda: ui.answers.put(("answer", "the blue one"))).start()
    assert ui.ask("Which one?", ctl) == "the blue one"
    assert posted[-2]["ask"] is True and posted[-2]["reply"] == "Which one?"
    assert posted[-1] == {"_keep": True, "reply": ""}               # the question card goes once answered


def test_interaction_arms_guard_only_while_working():
    from jester_desktop.runner import QtInteraction
    g, _log, _calls = _guard()
    ui = QtInteraction(lambda d: None, g)
    ui.hud({"state": "acting", "text": "Clicking"})
    assert g.armed
    ui.hud({"state": "approval", "text": "Send?"})
    assert not g.armed                                              # your click on Approve is not a takeover


def test_a_click_holds_the_button_for_a_moment(monkeypatch):
    """Pressed and let go at once, a busy program missed up to one click in four."""
    pytest.importorskip("pynput.mouse")
    from jester_desktop import input as inp
    from jester_desktop.input import InjectionLog, InputDriver
    done = []

    class Mouse:
        position = (0, 0)
        def __enter__(self): done.append("one gesture")
        def __exit__(self, *a): done.append("over")
        def press(self, b): done.append("press")
        def release(self, b): done.append("release")
    d = InputDriver(InjectionLog())
    d.mouse = Mouse()
    monkeypatch.setattr(inp.time, "sleep", lambda s: done and done.append(s))
    d.click(5, 5, count=2)
    assert done == ["one gesture", "press", d.HOLD_S, "release", d.HOLD_S, "press", d.HOLD_S, "release", "over"] and not d._held_buttons


def test_share_mode_lets_you_use_the_mouse_while_jester_thinks():
    from jester_desktop.runner import SHARE_WATCH_STATES, QtInteraction
    g, log, calls = _guard()
    ui = QtInteraction(lambda d: None, g, SHARE_WATCH_STATES)
    ui.hud({"state": "thinking", "text": "Thinking…"})
    assert not g.armed
    g._on_move(400, 400)
    g._on_click(400, 400, None, True)
    assert calls == [] and log.user_idle_s() < 1        # noted, so Jester waits for you before it acts
    ui.hud({"state": "acting", "text": "Clicking"})
    assert g.armed                                      # but touching it mid-action still pauses
    g._on_click(400, 400, None, True)
    assert calls[-1][0] == "takeover"


def test_guard_does_not_count_jesters_own_input_as_yours():
    g, log, _calls = _guard()
    g._on_move(10, 10, injected=True)
    g._on_press("a", injected=True)
    assert log.user_at == 0.0


def test_session_buttons_steering_and_takeover(monkeypatch):
    from jester_desktop import runner
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    cfg = load(None)
    hud, dev = _FakeHud(), _FakeDevice()
    s = runner.Session(cfg, hud, device=dev)
    assert hud.view.on_button == s.on_button and hud.on_steer == s.on_steer
    # Not running: steering text starts a task; stub the worker so nothing real runs.
    started = []
    monkeypatch.setattr(s, "start", lambda text, mode=None: started.append(text) or True)
    s.on_steer("open the downloads folder")
    assert started == ["open the downloads folder"]
    # Running: takeover pauses and lets go of held keys; Resume re-arms.
    s.control = AgentControl()
    s.thread = threading.Thread(target=lambda: time.sleep(0.3))
    s.thread.start()
    s.on_takeover("You moved the mouse, so I paused")
    assert s.control.paused and dev.input.released == 1
    s.on_button("resume", False)
    assert not s.control.paused and s.guard.armed
    s.on_steer("use the cheaper one")              # the conductor decides off the GUI thread
    for _ in range(200):
        notes = s.control.take_steering()
        if notes:
            break
        time.sleep(0.01)
    assert notes == ["use the cheaper one"]
    assert s.ui.answers.get_nowait() == ("resume", "")             # wakes a hand-off wait
    s.on_button("approve", False)
    assert s.ui.answers.get_nowait() == ("approve", "")
    s.on_hotkey("panel")
    assert hud.docs[-1] == {"_toggle_panel": True}
    s.stop()
    assert s.control.stopped and dev.input.released == 2
    s.thread.join()


def test_desktop_config_defaults():
    cfg = load(None)
    d = cfg.desktop
    assert d["monitor"] == "active" and d["accessibility"] is True and d["verify_typing"] is True
    assert set(d["hotkeys"]) == {"command_bar", "talk", "stop", "panel"}
    assert DEFAULTS["desktop"]["hotkeys"]["talk"] == "<ctrl>+<alt>+v"


# --------------------------------------------------------------------------- push-to-talk

class _FakeRecorder:
    def __init__(self, seconds: float):
        # quiet, then "speech" (a loud square wave), then quiet: like a real press of the talk key
        n = int(16000 * seconds)
        q = n // 4
        loud = (b"\x00\x20" + b"\x00\xe0") * ((n - 2 * q) // 2)
        self.pcm_bytes = b"\x10\x00" * q + loud + b"\x10\x00" * (n - q - len(loud) // 2)
        self.level, self.full = 0.4, False
        self.started = self.stopped = 0

    def start(self):
        self.started += 1

    def pcm(self):
        return self.pcm_bytes

    @property
    def seconds(self):
        return len(self.pcm_bytes) / 32000

    def stop(self):
        self.stopped += 1
        self.level = 0.0
        return self.pcm_bytes


class _FakeTranscriber:
    def __init__(self, text: str):
        self.text, self.calls = text, 0

    def transcribe(self, pcm16, partial=None):
        self.calls += 1
        self.last_pcm = pcm16
        return SimpleNamespace(text=self.text)


def _ptt(seconds: float, text: str, engine: str = "local", **kw):
    from jester_desktop.ptt import PushToTalk
    out: queue.Queue = queue.Queue()
    cfg = load(None)
    cfg.voice = {**cfg.voice, "engine": engine}
    p = PushToTalk(cfg, on_level=lambda lv: out.put(("level", lv)), on_partial=lambda t: out.put(("partial", t)),
                   on_final=lambda t: out.put(("final", t)), on_error=lambda m: out.put(("error", m)),
                   recorder=_FakeRecorder(seconds), transcriber=_FakeTranscriber(text), **kw)
    return p, out


def _first(out: queue.Queue, kind: str, timeout: float = 3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            k, v = out.get(timeout=0.1)
        except queue.Empty:
            continue
        if k == kind:
            return v
    raise AssertionError(f"no {kind}")


def test_ptt_partials_then_final():
    p, out = _ptt(2.0, "open the downloads folder", partial_every_s=0.05)
    assert p.start() and not p.start()
    assert _first(out, "partial") == "open the downloads folder"
    p.stop()
    assert _first(out, "final") == "open the downloads folder"
    assert p.recorder.stopped == 1


def test_ptt_cloud_engine_sends_one_request_on_release():
    p, out = _ptt(2.0, "open the downloads folder", engine="openrouter", partial_every_s=0.05)
    assert p.start()
    time.sleep(0.3)
    p.stop()
    assert _first(out, "final") == "open the downloads folder"
    assert p._transcriber.calls == 1                     # no paid partial transcripts while you speak
    sent = p._transcriber.last_pcm
    assert 0 < len(sent) < len(p.recorder.pcm_bytes)    # the quiet before and after was cut


def test_ptt_cloud_silence_costs_nothing():
    p, out = _ptt(2.0, "x", engine="openrouter")
    p.recorder.pcm_bytes = b"\x10\x00" * 32000
    p.start()
    p.stop()
    assert "didn't catch" in _first(out, "error") and p._transcriber.calls == 0


def test_ptt_tap_and_silence_are_errors():
    p, out = _ptt(0.1, "x")
    p.start()
    p.stop()
    assert "Hold" in _first(out, "error")
    p, out = _ptt(1.5, "")
    p.start()
    p.stop()
    assert _first(out, "error") == "I didn't catch that"


def test_ptt_cancel_drops_the_result():
    p, out = _ptt(1.5, "delete everything")
    p.start()
    p.cancel()
    p.stop()                                    # no-op after cancel
    time.sleep(0.2)
    kinds = [k for k, _ in list(out.queue)]
    assert "final" not in kinds


def test_rms_level():
    from jester_desktop.ptt import rms_level
    assert rms_level(b"") == 0.0
    assert rms_level(b"\x00\x00" * 800) == 0.0
    loud = (20000).to_bytes(2, "little", signed=True) * 800
    assert 0.9 <= rms_level(loud) <= 1.0


def test_ptt_reports_missing_voice_extra(monkeypatch):
    from jester_desktop import ptt
    monkeypatch.setitem(__import__("sys").modules, "sounddevice", None)
    errors = []
    p = ptt.PushToTalk(load(None), on_level=lambda lv: None, on_partial=lambda t: None, on_final=lambda t: None,
                       on_error=errors.append)
    assert p.start() is False
    assert "#install-with-python" in errors[0]


def test_nothing_sends_people_to_the_other_jester_on_pypi():
    """`jester` on PyPI is somebody else's package, so no message or guide may say `pip install jester`."""
    root = Path(__file__).resolve().parents[2]
    files = [f for d in ("core/jester_core", "desktop/jester_desktop", "docs", "packaging", "bench", ".github")
             for f in (root / d).rglob("*") if f.suffix in (".py", ".md", ".yml", ".txt")]
    files += [*root.glob("*.md"), *root.glob("llms.txt")]
    wrong = re.compile(r"""pip install\s+(?:-\S+\s+)*['"]?jester(?:\[\w+\])?['"]?(?=[\s`.,;:)]|$)""")
    allowed = "Never"  # the notes that explain why
    hits = [f"{f.relative_to(root)}: {line.strip()[:80]}" for f in files
            for line in f.read_text(encoding="utf-8").splitlines() if wrong.search(line) and allowed not in line]
    assert len(files) > 40 and hits == []


# --------------------------------------------------------------------------- command bar (offscreen Qt)

@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets", reason="PySide6 / Qt system libraries not available")
    from jester_desktop.app import ensure_qapp
    return ensure_qapp()                  # Jester's own: one made here would lack its rules for the tests that come later


def test_command_bar_submit_mode_and_history(qapp, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    from jester_desktop import commandbar
    monkeypatch.setattr(commandbar, "_load_history", lambda: ["first task", "second task"])
    monkeypatch.setattr(commandbar, "_save_history", lambda items: None)
    bar = commandbar.CommandBar(dark=True, reduce_motion=True, talk_hint="Ctrl+Alt+V")
    got = []
    bar.submitted.connect(lambda t, m: got.append((t, m)))
    bar.open()

    def key(k):
        bar.eventFilter(bar.editor, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))

    key(Qt.Key.Key_Up)
    assert bar.editor.text() == "second task"
    key(Qt.Key.Key_Up)
    assert bar.editor.text() == "first task"
    key(Qt.Key.Key_Down)
    key(Qt.Key.Key_Down)
    assert bar.editor.text() == ""                    # back to the draft
    bar.editor.setText("where is the export button")
    key(Qt.Key.Key_Tab)
    assert bar.mode == "point"
    bar._submit()
    assert got == [("where is the export button", "point")]
    assert not bar.isVisible() and bar.history[-1] == "where is the export button"
    bar.open()
    bar.set_text("partial words")
    qapp.processEvents()
    assert bar.editor.text() == "partial words"
    key(Qt.Key.Key_Escape)
    assert not bar.isVisible()
    img = bar.grab().toImage()
    assert img.width() >= commandbar.W


def test_the_gate_knows_every_name_the_keys_have():
    """A name that only the key driver knew would be pressed without the question that belongs to the key."""
    from jester_core.safety.gate import _key
    from jester_desktop.input import _NAMED
    from pynput.keyboard import Key
    there = [name for name, key in _NAMED.items() if hasattr(Key, key)]          # a Mac has no Insert
    for name in [*there, "mod", "primary", "cmdorctrl"]:
        for by in (name, name.upper(), f" {name} "):
            for rule in ("ctrl", "cmd", "alt", "shift", "enter", "delete", "backspace"):
                assert (key_for(by) == key_for(rule)) == (_key(by) == rule), (by, rule)


def test_a_key_this_computer_does_not_have(monkeypatch):
    from jester_desktop import input as driver
    monkeypatch.setitem(driver._NAMED, "insert", "not_on_this_one")
    with pytest.raises(ValueError, match="no insert key"):
        key_for("Insert")


@pytest.mark.parametrize("name, times", [("volumeup", 3), ("volumedown", 3), ("nexttrack", 1), ("previoustrack", 1)])
def test_music_keys(name, times):
    from jester_desktop.input import InputDriver
    driver = InputDriver()
    pressed = []
    driver.kb = SimpleNamespace(press=lambda k: pressed.append(k), release=lambda k: None)
    driver.hotkey([name])
    assert pressed == [key_for(name)] * times


def test_hotkey_label():
    from jester_desktop.commandbar import hotkey_label
    assert hotkey_label("<ctrl>+<alt>+v") == "Ctrl+Alt+V"
    assert hotkey_label("<cmd>+<shift>+space") == "⌘+Shift+Space"


def _idle_session(monkeypatch, resident=True):
    from jester_desktop import runner
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    hud, dev = _FakeHud(), _FakeDevice()
    s = runner.Session(load(None), hud, device=dev, resident=resident)
    launched = []

    def fake_launch(task, mode, **_):
        launched.append(task)
        s.current = task
        return True

    monkeypatch.setattr(s, "_launch", fake_launch)
    return s, hud, launched


def _busy(s):
    s.control = AgentControl()
    s.thread = threading.Thread(target=lambda: time.sleep(0.5))
    s.thread.start()


def test_session_queues_new_tasks_while_one_runs(monkeypatch):
    from jester_core.conductor import Route
    s, hud, launched = _idle_session(monkeypatch)
    assert s.submit("open the downloads folder") == "start" and launched == ["open the downloads folder"]
    _busy(s)
    s.apply(Route("queue", "then email it to Sam"))
    s.apply(Route("queue", "play some music"))
    assert s.queued_texts() == ["then email it to Sam", "play some music"]
    assert hud.docs[-1]["queue"] == s.queued_texts() and hud.docs[-1]["_keep"]
    s.apply(Route("cancel", index=0))
    assert s.queued_texts() == ["play some music"]
    s.apply(Route("steer", "the newest file"))
    assert s.control.take_steering() == ["the newest file"]
    s.apply(Route("stop"))                               # stops this task, keeps the queue
    assert s.control.stopped and s._soft_stop and s.queued_texts() == ["play some music"]
    s.thread.join()
    s._after(None, s._gen)                               # the task ended: the next one starts
    assert launched[-1] == "play some music" and s.queued_texts() == []


def test_a_task_said_during_another_is_on_the_list_at_once_without_a_model(monkeypatch):
    from jester_core import conductor
    s, hud, launched = _idle_session(monkeypatch)
    monkeypatch.setattr(conductor, "classify", lambda *a, **k: pytest.fail("no model is needed for this"))
    assert s.submit("open the downloads folder") == "start"
    _busy(s)

    def say(text):
        assert s.submit(text) == "routing"
        for t in threading.enumerate():
            if t.name == "jester-conductor":
                t.join(5)

    say("open YouTube")
    assert s.queued_texts() == ["open YouTube"]
    say("open YouTube")                             # said again: it is on the list once
    assert s.queued_texts() == ["open YouTube"] and "Already on the list" in str(hud.docs[-1])
    say("open the downloads folder")                # what it is doing now
    assert s.queued_texts() == ["open YouTube"] and "on it" in str(hud.docs[-1])
    s.thread.join()
    s._after(None, s._gen)
    assert launched[-1] == "open YouTube" and s.queued_texts() == []


def test_session_keeps_its_queue_on_disk_and_offers_a_cut_off_task_back(monkeypatch):
    from jester_core.conductor import Route
    from jester_core.taskstore import TaskStore
    s, _hud, launched = _idle_session(monkeypatch)
    _busy(s)
    s.apply(Route("queue", "then email it to Sam"))
    assert TaskStore().state["queue"] == [{"text": "then email it to Sam", "mode": None}]
    s.store.begin("tidy the desktop", None, s.queue)   # a task runs, finishes two steps, then the app dies
    s.store.checkpoint(1, "Click Downloads")
    s.store.checkpoint(2, "Click Send", approved="send")
    s.thread.join()

    s2, hud2, launched2 = _idle_session(monkeypatch)    # next start
    note = s2.recovery_note()
    assert "tidy the desktop" in note and "2 steps" in note and "resume" in note
    assert s2.submit("resume") == "start"
    assert launched2[0].startswith("tidy the desktop") and "[you approved this: send]" in launched2[0]
    assert s2.queued_texts() == ["then email it to Sam"]
    assert s2.store.interrupted() is None              # resumed once, not offered again


def test_forget_drops_the_cut_off_task(monkeypatch):
    from jester_core.taskstore import TaskStore
    TaskStore().begin("rename the photos", None, [])
    s, _hud, launched = _idle_session(monkeypatch)
    assert "rename the photos" in s.recovery_note()
    assert s.submit("forget it") == "answer" and launched == []
    assert s.store.interrupted() is None


def test_session_replace_and_clear(monkeypatch):
    from jester_core.conductor import Route
    s, _hud, launched = _idle_session(monkeypatch)
    _busy(s)
    s.apply(Route("queue", "b"))
    s.apply(Route("replace", "open Spotify"))
    assert s.queued_texts() == ["open Spotify", "b"] and s.control.stopped
    s.thread.join()
    _busy(s)
    s.apply(Route("clear"))
    assert s.queued_texts() == [] and s.control.stopped
    s.thread.join()


def test_session_waits_in_ready_state_after_a_task(monkeypatch):
    from jester_core.loop import TaskResult
    from jester_core.usage import UsageTracker
    from jester_desktop import runner
    s, hud, _launched = _idle_session(monkeypatch)
    s.cfg.appearance = {**s.cfg.appearance, "done_s": 0.01}
    res = TaskResult("t", "done", "Hi! What can I do for you?", True, 1, UsageTracker(), "", [], [])
    s._after(res, s._gen)
    for _ in range(100):
        if hud.docs and hud.docs[-1].get("state") == "ready":
            break
        time.sleep(0.01)
    assert hud.docs[-1]["state"] == "ready" and hud.docs[-1]["buttons"] == ["hide"]
    s.on_button("hide", False)
    assert hud.docs[-1] == {"state": "hidden", "clear_notes": True}
    # Esc Esc after a task: no ready pill comes back
    hud.docs.clear()
    stopped = TaskResult("t", "stopped", "Stopped by you", False, 1, UsageTracker(), "", [], [])
    s._after(stopped, s._gen)
    time.sleep(0.05)
    assert not any(d.get("state") == "ready" for d in hud.docs)


def test_one_shot_runs_do_not_wait(monkeypatch):
    from jester_core.loop import TaskResult
    from jester_core.usage import UsageTracker
    s, hud, _launched = _idle_session(monkeypatch, resident=False)
    done = []
    s.on_finished = done.append
    res = TaskResult("t", "done", "Done", True, 1, UsageTracker(), "", [], [])
    s._after(res, s._gen)
    time.sleep(0.05)
    assert done == [res] and not any(d.get("state") == "ready" for d in hud.docs)


def test_answer_goes_to_a_pending_question(monkeypatch):
    s, _hud, _launched = _idle_session(monkeypatch)
    _busy(s)
    s.ui.last_state, s.ui.asking = "paused", True
    assert s.submit("the blue one") == "answer"
    assert s.ui.answers.get_nowait() == ("answer", "the blue one")
    assert s.submit("stop") == "answer"
    assert s.control.stopped and s.ui.answers.get_nowait() == ("stop", "")
    s.thread.join()


def test_session_answers_memory_commands_without_running_a_task(monkeypatch):
    from jester_core.memory import Memory
    s, hud, launched = _idle_session(monkeypatch)
    assert s.submit("remember that my sister is Priya") == "answer" and launched == []
    assert hud.docs[-1]["reply"] == "I'll remember: my sister is Priya"
    assert s.submit("remember my PIN is 1234") == "answer" and "PINs" in hud.docs[-1]["reply"]
    assert s.submit("what do you remember?") == "answer" and "my sister is Priya" in hud.docs[-1]["reply"]
    assert [f["text"] for f in Memory().facts] == ["my sister is Priya"]
    assert s.submit("forget that") == "start" and launched == ["forget that"]  # not a memory command


def test_session_reads_out_answers_questions_and_memory_replies(monkeypatch):
    from jester_core.loop import TaskResult, UsageTracker
    s, hud, launched = _idle_session(monkeypatch)
    said, hushed = [], []
    s.ui.say = said.append
    s.hush = lambda: hushed.append(1)
    s.submit("remember that my sister is Priya")
    assert said == ["I'll remember: my sister is Priya"]
    s._after(TaskResult("t", "done", "Sent Sam the email.", True, 3, UsageTracker()), s._gen)
    assert said[-1] == "Sent Sam the email."
    s._after(TaskResult("t", "stopped", "Stopped by you", False, 1, UsageTracker()), s._gen)
    assert said[-1] == "Sent Sam the email."           # Esc Esc: nothing is read out
    threading.Timer(0.2, lambda: s.ui.answers.put(("answer", "the blue one"))).start()  # ask() clears old answers first
    assert s.ui.ask("Which file?", AgentControl()) == "the blue one" and said[-1] == "Which file?"
    s.submit("open the downloads folder")
    assert launched[-1] == "open the downloads folder"


def test_a_finished_task_becomes_a_skill(monkeypatch):
    from jester_core.prompts import Step
    s, hud, launched = _idle_session(monkeypatch)
    assert s.submit("save this as a skill called morning music") == "answer" and "Do the task" in hud.docs[-1]["reply"]
    s._last_good = ("play lofi on YouTube", [Step({"action": "open_app", "name": "Chrome"}, "ok")])
    assert s.submit("save this as a skill called morning music") == "answer" and "Saved" in hud.docs[-1]["reply"]
    assert s.submit("what skills do you have") == "answer" and "morning music" in hud.docs[-1]["reply"]
    assert s.submit("run the morning music skill") == "start" and launched == ["run the morning music skill"]


def test_the_session_hands_its_tools_to_the_agent(monkeypatch):
    from jester_core import loop
    from jester_core.tools.kit import Kit
    from jester_desktop import runner
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    seen = {}

    def run(self, task, mode=None):
        seen["tools"] = self.tools
        self.said = "play lofi"
        return loop.TaskResult("t", "done", "ok", True, 2, self.usage, "", ["h"])
    monkeypatch.setattr(runner.Agent, "run", run)
    cfg = load(None)
    kit = Kit(cfg)
    dev = _FakeDevice()
    dev.begin_task = dev.end_task = lambda: None
    s = runner.Session(cfg, _FakeHud(), device=dev, kit=kit)
    s.start("play lofi")
    s.wait(5)
    assert seen["tools"] is kit.box and s._last_good == ("play lofi", ["h"], "")


def test_stop_discards_a_route_that_returns_late(monkeypatch):
    from jester_core import conductor
    s, _, launched = _idle_session(monkeypatch)
    entered, release = threading.Event(), threading.Event()

    def route(*args, **kwargs):
        entered.set()
        release.wait(3)
        return conductor.Route("queue", "minimize Chrome")

    monkeypatch.setattr(conductor, "route", route)
    monkeypatch.setattr(s, "_conductor_router", lambda: None)
    t = threading.Thread(target=s._route, args=("next task", None, s._cancel_epoch, s._gen))
    t.start()
    assert entered.wait(2)
    s.submit("stop everything")
    release.set()
    t.join(3)
    assert not t.is_alive() and not launched and not s.queue


def test_submission_inside_finished_callback_is_not_stranded(monkeypatch):
    from jester_core.conductor import Route
    from jester_core.loop import TaskResult
    from jester_core.usage import UsageTracker
    s, _, launched = _idle_session(monkeypatch, resident=False)
    s.on_finished = lambda res: s.apply(Route("queue", "minimize Chrome"))
    res = TaskResult("t", "done", "Finished", True, 1, UsageTracker())
    t = s.thread = threading.Thread(target=s._after, args=(res, s._gen))
    t.start()
    t.join(3)
    assert launched == ["minimize Chrome"] and not s.queue


def test_reminder_input_bypasses_command_history(qapp, monkeypatch):
    from jester_desktop import commandbar
    monkeypatch.setattr(commandbar, "_load_history", lambda: ["ordinary"])
    monkeypatch.setattr(commandbar, "_save_history", lambda items: pytest.fail("saved a local command"))
    bar = commandbar.CommandBar(reduce_motion=True)
    received = []
    bar.submitted.connect(lambda text, _: received.append(text))
    bar.editor.setText("Remind me when  I mention tea to bring biscuits")
    bar._submit()
    bar.submit_now("Forget the reminder about tea")
    assert len(received) == 2
    assert bar.history == ["ordinary"]
    bar.close()


def test_external_task_isolated_from_personal_history(monkeypatch):
    from jester_core import loop
    from jester_desktop import runner
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    seen = []

    def run(self, task, mode=None):
        seen.append((self.memory, self.skills, self.cfg.log["enabled"], self.on_intent))
        self.said = task
        return loop.TaskResult("t", "done", "ok", True, 2, self.usage, "", ["h"])
    monkeypatch.setattr(runner.Agent, "run", run)
    cfg = load(None)
    cfg.log["enabled"] = True
    dev = _FakeDevice()
    dev.begin_task = dev.end_task = lambda: None
    s = runner.Session(cfg, _FakeHud(), device=dev)
    from jester_desktop.hud.model import HudModel
    s.hud.view.model = HudModel()
    s._last_good = ("previous", [], "")
    assert s.start_external("Check the screen", s._cancel_epoch, lambda *_: None)
    s.wait(5)
    assert seen == [(None, None, False, None)]
    assert s._last_good == ("previous", [], "") and s._last is None
    assert cfg.memory["enabled"] and cfg.skills["enabled"] and cfg.log["enabled"]


def test_what_a_thread_used_to_grab_the_screen_is_closed_when_it_ends(monkeypatch):
    import threading

    from jester_desktop import capture
    made = []

    class Mss:
        monitors = [{}, {"left": 0, "top": 0, "width": 10, "height": 10}]

        def __init__(self):
            made.append(self)
            self.closed = 0

        def close(self):
            self.closed += 1
    monkeypatch.setattr(capture, "new_mss", Mss)
    one = capture.Capturer()
    for _ in range(3):
        t = threading.Thread(target=one.monitors)
        t.start()
        t.join()
    one.monitors()
    assert [m.closed for m in made] == [1, 1, 1, 0]
    del one
    assert made[3].closed == 1
