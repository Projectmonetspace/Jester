"""Setup → Voice, and what the pill and the tray say about who gets your speech."""
from __future__ import annotations

import threading
import time
import tomllib

import pytest

pytest.importorskip("PySide6")

from jester_core import config as jconfig
from jester_core import onboard, paths, voice, wake
from jester_desktop import app as appmod
from jester_desktop.runner import Session


@pytest.fixture
def cloud(monkeypatch):
    """An OpenRouter key, no speech model on this computer, and the wake word files in place."""
    monkeypatch.setattr(voice, "local_available", lambda: False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    have = {"model": True}
    monkeypatch.setattr(wake, "lib_path", lambda: "lib")
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "model" if have["model"] else None)
    monkeypatch.setattr(wake, "problem", lambda word="jester": "" if have["model"] else "no files yet")
    return have


def saved() -> dict:
    p = paths.config_dir() / "config.toml"
    v = tomllib.loads(p.read_text(encoding="utf-8")).get("voice", {}) if p.exists() else {}
    v.pop("asked", None)           # that you have seen the page: its own test below
    return v


def wait(app, done) -> None:
    for _ in range(300):
        app.processEvents()
        if done():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


@pytest.fixture
def window(cloud):
    from jester_desktop.setup_window import SetupWindow
    appmod.ensure_qapp()
    made = []

    def go():
        made.append(SetupWindow())
        return made[-1]
    yield go
    for w in made:
        w.close()


def test_hands_free_is_a_choice_and_says_who_gets_the_audio(window):
    w = window()
    w.show_page(2)
    p = w.voice
    assert p.hold.isChecked() and not p.hands.isChecked()
    text = p.hands_note.text()
    assert "until it hears that, no sound leaves the computer" in text and "goes to OpenRouter" in text
    p.hands.click()
    assert saved() == {"hands_free": True} and "Hands-free is on" in w.status.text()
    p.hold.click()
    assert saved() == {"hands_free": False}


def test_the_wake_word_files_are_fetched_first(window, cloud, monkeypatch):
    cloud["model"] = False
    w = window()
    w.show_page(2)
    fail = [True]

    def fetch(progress=None, **kw):
        progress(0.5)
        if fail[0]:
            raise wake.WakeUnavailable("The download stopped.")
        cloud["model"] = True
    monkeypatch.setattr(wake, "fetch_model", fetch)
    app = appmod.ensure_qapp()
    assert "41 MB" in w.voice.hands_note.text()
    w.voice.hands.click()
    wait(app, lambda: not w.voice._busy)
    assert "stopped" in w.status.text() and saved().get("hands_free") is not True       # not on without them
    assert w.voice.hold.isChecked() and not w.voice.get.isHidden()
    fail[0] = False
    w.voice.get.click()
    wait(app, lambda: not w.voice._busy)
    assert saved() == {"hands_free": True} and w.voice.hands.isChecked()


def test_a_first_setup_asks_how_you_want_to_talk(window, monkeypatch):
    need = [True]
    monkeypatch.setattr(onboard, "needs_setup", lambda cfg=None: need[0])
    w = window()
    w.show()
    need[0] = False                                # a model was chosen
    w._done()
    assert w.pages.currentIndex() == 2 and w.isVisible()
    w._done()
    assert not w.isVisible()
    w = window()                                   # later: Done just closes
    w.show()
    w._done()
    assert not w.isVisible()


def test_a_first_setup_asks_whether_you_speak_hindi(window, cloud, monkeypatch):
    need, files, got = [True], {"en": False, "hi": False, "early": False}, []
    monkeypatch.setattr(onboard, "needs_setup", lambda cfg=None: need[0])
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "model" if files.get(lang) else None)
    monkeypatch.setattr(wake, "problem", lambda word="jester": "" if files["en"] else "no files yet")
    hold = threading.Event()

    def fetch(progress=None, lang="en", **kw):
        hold.wait(5)
        got.append(lang)
        files[lang] = True
    monkeypatch.setattr(wake, "fetch_model", fetch)
    app, w = appmod.ensure_qapp(), window()
    p = w.voice
    w.show()
    need[0] = False
    w._done()
    assert p.hindi.isHidden()                      # with a key to hold there are no stop words to listen for
    p.hands.click()                                # its files are on their way
    p.hindi.setVisible(True)
    assert not p.hindi.isHidden() and not p.hindi_yes.isChecked() and not p.hindi_no.isChecked()
    assert "44 MB" in p.hindi_yes.text() and "9 times in 10" in p.hindi_note.text()
    w._done()
    assert w.isVisible() and "do you also speak Hindi" in w.status.text()         # it can't be missed
    p.hindi_yes.click()
    hold.set()
    wait(app, lambda: saved().get("hindi") is True)
    assert got == ["en", "hi"] and saved() == {"hands_free": True, "hindi": True} and p.hindi_yes.isChecked()
    w._done()
    assert not w.isVisible()


def test_early_commands_are_a_download_you_ask_for(window, monkeypatch):
    monkeypatch.setattr(appmod.capacity, "early_problem", lambda: "")
    files, got = {"en": True, "hi": False, "early": False}, []
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "model" if files.get(lang) else None)

    def fetch(progress=None, lang="en", **kw):
        got.append(lang)
        files[lang] = True
    monkeypatch.setattr(wake, "fetch_model", fetch)
    app, w = appmod.ensure_qapp(), window()
    p = w.voice
    w.show_page(2)
    assert not p.early.isHidden() and "talk hotkey" in p.early_note.text()
    p.hands.click()
    assert not p.early.isHidden() and "41 MB" in p.early_get.text() and "no extra sound is sent" in p.early_note.text() and got == []
    p.early_get.click()
    wait(app, lambda: saved().get("early") is True)
    assert got == ["early"] and p.early_get.text() == "Turn it off" and "while you are still speaking" in w.status.text()
    p.early_get.click()
    assert saved()["early"] is False and p.early_get.text() == "Turn it on"


def test_no_to_hindi_is_an_answer_too(window):
    w = window()
    w.show()
    w.show_page(2)
    w.voice.hands.click()
    w._done()
    assert w.isVisible()
    w.voice.hindi_no.click()
    assert saved() == {"hands_free": True, "hindi": False}
    w._done()
    assert not w.isVisible()


def test_hindi_files_that_do_not_come_leave_the_question_open(window, monkeypatch):
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "model" if lang == "en" else None)

    def fetch(progress=None, **kw):
        raise wake.WakeUnavailable("The download stopped.")
    monkeypatch.setattr(wake, "fetch_model", fetch)
    app, w = appmod.ensure_qapp(), window()
    w.show_page(2)
    w.voice.hands.click()
    w.voice.hindi_yes.click()
    wait(app, lambda: not w.voice._busy)
    assert "stopped" in w.status.text() and "hindi" not in saved() and w.voice.hindi_open()


def test_without_a_speech_model_hands_free_cannot_be_chosen(window, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    w = window()
    w.show_page(2)
    assert not w.voice.hands.isEnabled() and "Needs a speech model" in w.voice.hands_note.text()


def test_the_first_command_writes_the_setting_before_anything_leaves_files(monkeypatch, capsys):
    from jester_desktop import cli

    def leaves_files(args):
        (paths.data_dir() / "logs").mkdir(parents=True, exist_ok=True)
        return 0
    monkeypatch.setattr(cli, "cmd_selftest", leaves_files)
    for _ in range(2):
        assert cli.main(["selftest"]) == 0
        assert saved() == {"hands_free": False}          # a new install stays off, also the second time


def test_a_config_file_made_after_an_upgrade_keeps_hands_free_on(capsys):
    from jester_desktop import cli
    assert cli.main(["config", "init"]) == 0
    assert saved()["hands_free"] is False                 # a new install
    (paths.config_dir() / "config.toml").unlink()
    (paths.data_dir() / "spend.json").write_text("{}", encoding="utf-8")       # 0.6.2 ran here, without a config.toml
    assert cli.main(["config", "init"]) == 0
    assert saved()["hands_free"] is True


# --------------------------------------------------------------------------- the running app

class Free:
    """A stand-in for the microphone side of hands-free."""

    def __init__(self, real):
        self.real, self.to = real, []

    def __getattr__(self, n):
        return getattr(self.real, n)

    active = True

    def start(self):
        return True

    def stop(self):
        self.active = False

    def sending_to(self):
        return self.to


@pytest.fixture
def app(cloud, monkeypatch):
    monkeypatch.setattr(Session, "start_listening", lambda self: False)
    cfg = jconfig.load(None)
    cfg.browser["port"] = 0
    monkeypatch.setattr(appmod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    a = appmod.DesktopApp(cfg, resident=True)
    a.add_tray()
    a.handsfree = Free(a.handsfree)
    yield a
    a.quit()


def test_a_new_install_does_not_listen(app):
    assert app.hands_free_wanted() is False


def test_the_pill_and_the_tray_name_the_provider_only_while_it_can_get_audio(app):
    app._sync_tray()
    assert app._audio_action.text() == "Listening for “Jester” on this computer" and app.hud.view.mic_text == ""
    app.handsfree.to = ["OpenRouter"]
    app._show_mic()
    app.qapp.processEvents()
    assert app.hud.view.mic_text == "What you say goes to OpenRouter"
    assert app._audio_action.text() == "What you say goes to OpenRouter"
    assert "OpenRouter" in app.tray.toolTip()
    app.hud.post({"state": "thinking", "text": "Looking"})        # an ordinary update doesn't hide it
    app.qapp.processEvents()
    assert app.hud.view.mic_text
    app.handsfree.to = []
    app._show_mic()
    app.qapp.processEvents()
    assert app.hud.view.mic_text == ""


def test_the_talk_key_names_the_provider_too(app, monkeypatch):
    monkeypatch.setattr(app.ptt, "active", True)
    app._show_mic()
    app.qapp.processEvents()
    assert app.hud.view.mic_text == "What you say goes to OpenRouter"


def test_a_typed_or_scheduled_task_does_not_open_the_microphone(app, monkeypatch):
    app.session.ready_open = True
    assert not app._hf_engaged() and not app.session.ready_free()
    monkeypatch.setattr(app, "run_task", lambda *a: None)
    app._hf_command("open my email")
    assert app.session.ready_free()
    app._typed("open the calculator", "do")
    assert not app.session.ready_free() and not app._hf_engaged()
    app._hf_wake()
    app.session.conversation_over()                 # the pill went away, or a schedule started
    assert not app._hf_engaged()


def test_the_tray_switch_is_kept_and_stop_listening_is_for_now(app):
    app.handsfree.active = False
    app.handsfree.start = lambda: True
    app.toggle_hands_free()
    assert saved()["hands_free"] is True
    app.handsfree.active = True
    app._hf_sleep()                                  # "stop listening"
    assert saved()["hands_free"] is True
    app.handsfree.active = True
    app.toggle_hands_free()
    assert saved()["hands_free"] is False


def test_a_new_install_that_finds_a_key_still_asks_how_you_want_to_talk(cloud, monkeypatch):
    """Setup used to open only without a key. With one saved by another version, hands-free was off and nothing said so:
    "Jester" got no answer."""
    from jester_core import config as jconfig
    from jester_core import onboard
    opened = []
    monkeypatch.setattr(appmod.DesktopApp, "open_setup", lambda self, page="": opened.append(page))
    def process_setup(app):
        try:
            # Let Qt dispatch the earlier setup timer even if an unrelated event
            # consumes the whole wall-clock interval on a busy machine.
            from PySide6.QtCore import QEventLoop
            loop = QEventLoop()
            app.later(300, loop.quit)
            return loop.exec()
        finally:
            app.quit()  # stop delayed startup timers before another test uses the event loop

    monkeypatch.setattr(appmod.DesktopApp, "exec", process_setup)

    def start():
        opened.clear()
        monkeypatch.setattr(appmod.DesktopApp, "add_tray", lambda self: True)
        appmod.run_resident(jconfig.load(), say=lambda t: None)
        return list(opened)

    assert onboard.settle_hands_free() is False
    assert not onboard.needs_setup(jconfig.load()) and start() == ["voice"]
    from jester_desktop.setup_window import SetupWindow
    w = SetupWindow()
    w.show_page(2)                                        # you have seen it; whatever you chose, that was an answer
    w.close()
    assert jconfig.load().voice["asked"] is True and start() == []


def test_an_install_with_hands_free_on_is_not_asked(cloud):
    from jester_core import config as jconfig
    from jester_core import onboard
    onboard.save_values("voice", {"hands_free": True})
    assert not onboard.ask_voice(jconfig.load())


def test_early_commands_stay_visible_but_disabled_on_pentium(window, monkeypatch):
    from test_background import pc
    pc(monkeypatch, cpu="intel pentium")
    w = window()
    w.show_page(2)
    assert not w.voice.early.isHidden() and not w.voice.early_get.isEnabled()
    assert "Pentium" in w.voice.early_note.text()


@pytest.mark.parametrize("cancel", [True, False])
def test_detector_load_does_not_block_the_ui_or_reopen_a_disabled_mic(app, monkeypatch, cancel):
    hf = app.handsfree.real
    app.handsfree = hf
    app.cfg.voice["hands_free"] = True
    release, finished = threading.Event(), []
    class Ears:
        def close(self):
            finished.append("closed")

    def load():
        assert threading.current_thread() is not threading.main_thread()
        assert release.wait(3)
        return Ears()

    def start():
        assert threading.current_thread() is threading.main_thread()
        finished.append("started")
        return True
    monkeypatch.setattr(hf, "_open_ears", load)
    monkeypatch.setattr(hf, "start", start)
    app.prepare_voice()
    assert app._hf_action.isChecked() and not hf.active
    if cancel:
        app.toggle_hands_free()
    release.set()
    wait(app.qapp, lambda: finished)
    assert finished == (["closed"] if cancel else ["started"])


def test_same_mic_event_only_runs_once_but_new_utterances_are_allowed(app, monkeypatch):
    from jester_core.stats import Said
    sent = []
    monkeypatch.setattr(app, "run_task", sent.append)
    first = Said("Minimize Chrome", 1)
    second = Said("Minimize ChatGPT", 2)
    for text in (first, first, second, first, Said("Minimize Chrome", 3)):
        app._hf_command(text)
    assert [x.id for x in sent] == [1, 2, 3]


def test_tray_shows_local_task_logs_without_raw_model_text(app, tmp_path):
    from jester_core import log
    app.cfg.log["dir"] = str(tmp_path)
    logger = log.StepLogger("20260314-103005-abcdef", directory=tmp_path)
    logger.write(0, "task_start", message="Minimize chrome")
    logger.write(1, "model", message="raw reply")
    logger.write(1, "action", action={"action": "open_app", "name": "Chrome"})
    logger.write(1, "action", action={"action": "open_app", "name": "Chrome"}, result={"ok": True})
    logger.write(2, "action", action={"action": "minimize", "name": "chrome"},
                 message="local window command", result={"ok": True, "already": True})
    logger.write(2, "task_end", message="Finished", action={"models": ["Gemini (voice)"]})
    logger.close()
    next(item for item in app._tray_menu.actions() if item.text() == "Task logs…").trigger()
    wait(app.qapp, lambda: "Gemini" in app._logs.details.toPlainText())
    text = app._logs.details.toPlainText()
    assert "Minimize chrome" in text and "already minimized" in text
    assert text.count("open_app Chrome") == 1 and "raw reply" not in text
    app._logs.close()
    assert not app._logs.details.toPlainText()
