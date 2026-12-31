"""An app opens while you are still speaking: when it may, that nothing is done twice, and that nothing is sent sooner."""
from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from jester_core import wake
from jester_core.config import load
from jester_core.datatypes import ActionResult, Element, Observation
from jester_core.providers.fake import FakeProvider
from jester_core.providers.router import Router
from jester_core.stats import Moments, Said
from jester_core.taskstore import TaskStore
from jester_desktop import launcher, runner
from jester_desktop.early import EarlyListener
from jester_desktop.input import InjectionLog
from test_background import Hud, until
from test_listen import _blocks, _FakeMic, _sentence_blocks

APPS = ["Google Chrome", "Firefox", "Spotify"]


class Computer:
    platform = "desktop"
    link = None

    def __init__(self) -> None:
        self.injected, self.input = InjectionLog(), SimpleNamespace(release_all=lambda: None, cancelled=None)
        self.app, self.did, self.takes, self.works = "Desktop", [], 0.0, True

    def front(self):
        return Observation("desktop", 0, 0, app=self.app)

    def open_early(self, name):
        self.did.append(("early", name))
        time.sleep(self.takes)
        if self.works:
            self.app = name
        return ActionResult(self.works, "" if self.works else "no", data={"window": True, "undo": "its window"})

    def observe(self):
        return Observation("desktop", 800, 600, [Element(1, "text_field", (0, 0, 100, 20), name="Search", editable=True)], app=self.app,
                           window_title=self.app)

    def perform(self, action, points):
        self.did.append((action["action"], action.get("name") or action.get("text")))
        if action["action"] == "open_app":
            self.app = action["name"]
        return ActionResult(True)

    def begin_task(self):
        pass

    end_task = begin_task


@pytest.fixture
def pc(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_pointer", lambda: (0, 0))
    cfg = load(None)
    cfg.roles = {"planner": ["fake:m"]}
    cfg.planner.update(chooser=False, settle_s=0)
    cfg.providers["fake"] = {"kind": "fake"}
    asked = []

    def model(req):
        asked.append(str(req.messages))
        return json.dumps({"thought": "", "plan": "", "actions": [{"action": "done", "summary": "Searched", "success": True}]})
    dev, hud = Computer(), Hud()
    s = runner.Session(cfg, hud, router=Router(cfg, providers={"fake": FakeProvider("fake", responder=model)}), device=dev,
                       resident=True, store=TaskStore(tmp_path / "t.json"))
    s.dev, s.asked, s.notes = dev, asked, lambda: [d["note"]["text"] for d in hud.docs if d.get("note")]
    yield s
    s.stop()


def early(n=1, app="Google Chrome"):
    return Said(app, n, Moments(heard=time.monotonic(), text=time.monotonic()))


def said(text, n=1):
    now = time.monotonic()
    return Said(text, n, Moments(spoken=now, heard=now, text=now))


def ended(s):
    until(lambda: s.result is not None and not s.running)
    return s.result


def test_the_app_opens_once_and_only_the_rest_is_done(pc):
    app = early()
    assert pc.begin_early(app, APPS)
    until(lambda: "window" in app.moments.at)          # not just started: its window is there while you still speak
    pc.submit(said("Open Chrome and search about transformers"))
    r = ended(pc)
    assert r.status == "done" and pc.dev.did == [("early", "Google Chrome")]
    assert "search about transformers" in pc.asked[0] and "Open Chrome and" not in pc.asked[0] and "open_app" in pc.asked[0]
    assert r.history[0].action == {"action": "open_app", "name": "Google Chrome"}
    assert r.moments.ms()["act"] < 0 and r.moments.ms()["window"] < 0          # before you had finished speaking
    assert pc.store.current() is None


def test_nothing_is_left_to_do(pc):
    assert pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and"))
    r = ended(pc)
    assert r.summary == "Opened Google Chrome" and pc.asked == [] and pc.dev.did == [("early", "Google Chrome")]


def test_the_sentence_waits_for_a_slow_app_instead_of_opening_it_again(pc):
    pc.dev.takes = 0.5
    assert pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and scroll down"))
    ended(pc)
    assert pc.dev.did == [("early", "Google Chrome"), ("scroll", None)] and pc.asked == []


def test_you_change_your_mind_and_the_app_stays_open(pc):
    pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and, never mind"))
    r = ended(pc)
    assert "changed your mind" in r.summary and "stays open" in r.summary and pc.asked == []
    assert pc.dev.did == [("early", "Google Chrome")]


def test_you_change_your_mind_and_say_something_else(pc):
    pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and, no wait, open Firefox"))
    ended(pc)
    assert pc.dev.did == [("early", "Google Chrome"), ("open_app", "Firefox")]
    assert any("Google Chrome stays open" in n for n in pc.notes())


def test_it_was_another_sentence_after_all(pc):
    """The speech model heard something else than this computer did: all of that counts, and you are told about the app."""
    pc.begin_early(early(), APPS)
    pc.submit(said("Open Firefox"))
    ended(pc)
    assert pc.dev.did == [("early", "Google Chrome"), ("open_app", "Firefox")]
    assert any("Google Chrome stays open" in n for n in pc.notes())


@pytest.mark.parametrize("sentence,then", [("Open Chrome and, no wait, open Firefox", True), ("Open Firefox", True), ("Open Chrome and, never mind", False)])
def test_what_opened_too_soon_goes_away_again_before_the_next_step(pc, sentence, then):
    pc.dev.undo_early = lambda undo: pc.dev.did.append(("undo", undo)) or "closed"
    pc.begin_early(early(), APPS)
    pc.submit(said(sentence))
    r = ended(pc)
    assert pc.dev.did == [("early", "Google Chrome"), ("undo", "its window"), *([("open_app", "Firefox")] if then else [])]
    assert any("closed it again" in n for n in pc.notes()) and pc.asked == []
    assert then or "Google Chrome is closed again" in r.summary


@pytest.mark.parametrize("how", ["left alone", "broken"])
def test_what_cant_be_undone_is_said(pc, how):
    def undo(what):
        if how == "broken":
            raise OSError("no")
        return ""
    pc.dev.undo_early = undo
    pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and, never mind"))
    assert "stays open" in ended(pc).summary and any("stays open" in n for n in pc.notes())


def test_what_you_did_want_is_never_undone(pc):
    pc.dev.undo_early = lambda undo: 1 / 0
    pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and scroll down"))
    ended(pc)
    assert pc.dev.did == [("early", "Google Chrome"), ("scroll", None)]


W = launcher.Window
MINE, CHROME = W(1, "Letter - Writer", "soffice"), W(9, "New Tab - Google Chrome", "chrome")


@pytest.fixture
def desk(monkeypatch):
    """A desktop whose windows are a list, front first."""
    d = SimpleNamespace(now=[MINE], opens=lambda: d.now.insert(0, CHROME), asked=[], stubborn=False)

    def open_app(name):
        d.opens()
        return True, "started"

    def close(w):
        d.asked.append(w.id)
        if not d.stubborn:
            d.now = [x for x in d.now if x.id != w.id]
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    monkeypatch.setattr(launcher, "_list", lambda: list(d.now))
    monkeypatch.setattr(launcher, "open_app", open_app)
    monkeypatch.setattr(launcher, "_ask_to_close", close)
    monkeypatch.setattr(launcher, "_to_front", lambda w: (d.now.remove(w), d.now.insert(0, w)))
    return d


def test_a_new_window_is_closed_and_an_old_one_only_goes_back(desk):
    undo = launcher.open_for_now("chrome")[2]
    assert launcher.put_back(undo) == "closed" and desk.now == [MINE] and desk.asked == [9]
    desk.now = [MINE, CHROME]                                  # it was open before: your pages are in it
    desk.opens = lambda: launcher._to_front(CHROME)
    undo = launcher.open_for_now("chrome")[2]
    assert desk.now[0] == CHROME and launcher.put_back(undo) == "back" and desk.now == [MINE, CHROME] and desk.asked == [9]


@pytest.mark.parametrize("what", ["you went on elsewhere", "too late", "it asks to save", "two came", "another program has its number"])
def test_when_a_window_is_left_alone(desk, monkeypatch, what):
    if what == "two came":
        desk.opens = lambda: desk.now.__setitem__(slice(0, 0), [CHROME, W(10, "Restore pages?", "chrome")])
    undo = launcher.open_for_now("chrome")[2]
    if what == "two came":
        assert undo is None
        return
    if what == "you went on elsewhere":
        desk.now = [MINE, CHROME]
    elif what == "too late":
        undo = undo._replace(at=time.monotonic() - 60)
    elif what == "it asks to save":
        desk.stubborn = True
    else:
        desk.now = [W(9, "Bank", "wallet"), MINE]
    assert launcher.put_back(undo) == "" and len(desk.now) == 2
    assert desk.asked == ([9] if what == "it asks to save" else [])


def test_an_app_that_did_not_open_is_is_opened_the_usual_way(pc):
    pc.dev.works = False
    pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and search about cats"))
    ended(pc)
    assert "Open Chrome and search about cats" in pc.asked[0]


def test_another_sentence_never_takes_it_for_its_own(pc):
    pc.begin_early(early(1), APPS)
    pc.submit(said("Open Chrome and search about cats", 2))
    ended(pc)
    assert "Open Chrome and search about cats" in pc.asked[0]


def test_never_twice_for_one_sentence_and_never_after_it(pc):
    assert pc.begin_early(early(1), APPS)
    assert not pc.begin_early(early(1), APPS)
    pc.submit(said("Open Chrome and"))
    ended(pc)
    assert not pc.begin_early(early(1), APPS) and pc.dev.did == [("early", "Google Chrome")]


def test_not_while_something_else_goes_on(pc, monkeypatch):
    pc.queue.append(("wash the car", None))
    assert not pc.begin_early(early(1), APPS)
    pc.queue.clear()
    monkeypatch.setattr(pc, "thread", SimpleNamespace(is_alive=lambda: True))
    assert not pc.begin_early(early(2), APPS)
    monkeypatch.setattr(pc, "thread", None)
    pc.ui.asking = True
    assert not pc.begin_early(early(3), APPS)
    pc.ui.asking = False
    pc.cfg.mode = "point"                 # "show me": Jester never acts
    assert not pc.begin_early(early(4), APPS) and pc.dev.did == []


@pytest.mark.parametrize("front", ["Desktop", "MyBank - Firefox"])
def test_blocked_apps_count_for_the_app_and_for_where_you_are(pc, front):
    pc.cfg.safety["blocked_apps"] = ["mybank"]
    pc.dev.app = front
    assert not pc.begin_early(early(1, "MyBank"), ["MyBank"])
    assert pc.begin_early(early(2, "Spotify"), APPS) is (front == "Desktop")
    pc.dev.front = lambda: None           # this system doesn't say what is in front
    pc._drop_early()
    assert not pc.begin_early(early(3, "Spotify"), APPS)


def test_it_is_written_down_before_and_after(pc):
    pc.dev.takes = 0.3
    pc.begin_early(early(), APPS)
    assert pc.store.current()["doing"]["did"] == "Opening Google Chrome"
    until(lambda: pc.store.current()["done"])
    assert [d["did"] for d in pc.store.current()["done"]] == ["Opening Google Chrome"]


def test_a_sentence_that_never_comes_is_forgotten(pc, monkeypatch):
    monkeypatch.setattr(runner, "EARLY_WAIT_S", 0.1)
    pc.cfg.voice["max_sentence_s"] = 0.1
    pc.begin_early(early(), APPS)
    assert not pc.free()                  # a scheduled task waits for the end of your sentence
    until(lambda: pc._early is None)
    assert pc.store.current() is None and pc.free()


def test_stop_drops_it(pc):
    pc.begin_early(early(), APPS)
    pc.stop()
    assert pc._early is None and pc.store.current() is None


# ------------------------------------------------------------------ from the microphone

class Ears:
    """The detector with the files for early commands. Its streams say one word for each 0.24 s of sound."""

    early = True

    def __init__(self, words="open chrome and search about cats", name_ends: float | None = 0.5) -> None:
        self.words, self.ends, self.fed, self.open = words.split(), name_ends, [], 0

    def spot(self, pcm):
        raise AssertionError("name_ends says more")

    def name_ends(self, pcm):
        return self.ends

    def hear(self, pcm):
        return wake.Heard("wake", 0.0, True) if self.ends is not None else wake.Heard("")

    def streams(self, commands):
        assert "open chrome" in commands
        self.open += 2
        return self._stream(True), self._stream(False)

    def _stream(self, first):
        got = bytearray()

        def feed(pcm):
            got.extend(pcm)
            if first:
                self.fed.append(len(pcm))
            return " ".join(self.words[:int(len(got) / 32000 / 0.24)])

        def close():
            self.open -= 1
        return SimpleNamespace(feed=feed, close=close)


class Cloud:
    def __init__(self):
        self.sent = []

    def transcribe(self, pcm, partial=None):
        self.sent.append(time.monotonic())
        return SimpleNamespace(text="Jester, open Chrome and search about cats")

    def warm(self):
        pass


@pytest.fixture
def mic(monkeypatch):
    from jester_desktop.listen import HandsFree
    monkeypatch.setattr("jester_desktop.listen.clouds", lambda cfg: ["OpenRouter"])
    made = []

    def go(ears, *, blocks=None, on=True, busy=False, engaged=False):
        cfg = load(None)
        cfg.voice = {**cfg.voice, "early": on}
        cloud, got, heard = Cloud(), [], []
        hf = HandsFree(cfg, on_command=heard.append, on_early=lambda a: got.append((a, time.monotonic())), apps=lambda: APPS, ears=ears,
                       transcriber=cloud, busy=lambda: busy, engaged=lambda: engaged,
                       mic=_FakeMic(blocks or [*_blocks(0.3, 0), *_blocks(2.6, 3000), *_blocks(1.2, 0)]))
        made.append(hf)
        assert hf.start()
        return hf, cloud, got, heard
    yield go
    for hf in made:
        hf.stop()


def test_the_app_is_named_before_the_sentence_is_over_and_nothing_is_sent_for_it(mic):
    ears = Ears()
    hf, cloud, got, heard = mic(ears, blocks=[*_blocks(0.3, 0), *_blocks(2.6, 3000)])          # you are still speaking
    until(lambda: got)
    assert got[0][0] == "Google Chrome" and got[0][0].id == hf._id and cloud.sent == [] and heard == []
    for b in _blocks(1.2, 0):
        hf.mic.q.put(b)
    until(lambda: heard)
    assert heard == ["open Chrome and search about cats"] and heard[0].id == got[0][0].id and len(got) == 1
    until(lambda: ears.open == 0)


@pytest.mark.parametrize("how", [{"on": False}, {"busy": True}])
def test_turned_off_or_while_a_task_runs_nothing_listens_ahead(mic, how):
    ears = Ears()
    ears.spot = lambda pcm: True
    _, _, got, heard = mic(ears, **how)
    until(lambda: heard)
    assert got == [] and ears.fed == []


def test_without_jester_there_is_no_dictation(mic):
    ears = Ears(name_ends=None)
    hf, cloud, got, heard = mic(ears)
    time.sleep(0.5)
    assert got == [] and ears.fed == [] and cloud.sent == []


def test_in_the_follow_up_time_no_name_is_needed(mic):
    ears = Ears(name_ends=None)
    _, _, got, heard = mic(ears, engaged=True)
    until(lambda: got and heard)
    assert got[0][0] == "Google Chrome" and len(got) == 1


def test_a_name_that_is_heard_late_in_the_follow_up_time_starts_the_command_again(mic):
    ears = Ears()
    looks = iter([None, 0.4])
    ears.name_ends = lambda pcm: next(looks)
    hf, _, got, _ = mic(ears, engaged=True, blocks=[*_blocks(0.3, 0), *_blocks(4, 3000), *_blocks(1.2, 0)])
    until(lambda: got)
    time.sleep(0.2)
    assert {a.id for a, _ in got} == {hf._id} and ears.open == 0


def test_listening_ahead_that_breaks_costs_nothing(mic):
    ears = Ears()
    ears.streams = lambda commands: 1 / 0
    _, _, got, heard = mic(ears)
    until(lambda: heard)
    assert got == [] and heard == ["open Chrome and search about cats"]


def test_open_chrome_and_no_more_opens_before_the_sentence_is_over(mic):
    hf, cloud, got, heard = mic(Ears("open chrome"), blocks=[*_blocks(0.3, 0), *_blocks(1.0, 3000), *_blocks(0.6, 0)])
    until(lambda: got)
    assert got[0][0] == "Google Chrome" and cloud.sent == [] and heard == []


def test_or_when_it_ends_there():
    got = []
    e = EarlyListener(lambda: APPS, got.append)
    e.begin(Ears("open chrome", name_ends=None), 1, b"\1\0" * int(16000 * 0.6))
    time.sleep(0.1)
    assert got == []
    e.end()
    until(lambda: got)
    e.begin(Ears("open chrome", name_ends=None), 2, b"\1\0" * int(16000 * 0.6))
    e.begin(Ears("jester open", name_ends=None), 3, b"\1\0" * 16000)       # the name came after all: that one begins again
    e.end()
    time.sleep(0.2)
    assert [a.id for a in got] == [1]


def test_your_words_are_shown_while_you_speak_and_correct_themselves():
    shown, got = [], []
    guesses = iter(["open", "open the", "open the note", "open the notes", "open the notes", "open the notes and right"])
    first, second = Ears("open the notes")._stream(True), SimpleNamespace(feed=lambda pcm: next(guesses, "open the notes and write"), close=lambda: None)
    ears = SimpleNamespace(streams=lambda commands: (first, second))
    e = EarlyListener(lambda: APPS, got.append, shown.append)
    e.begin(ears, 1, b"\1\0" * int(16000 * 8))              # also when an order to open an app would be long over
    until(lambda: "open the notes and write" in shown)
    assert shown == ["open", "open the", "open the note", "open the notes", "open the notes and right", "open the notes and write"] and got == []
    e.end()
    until(lambda: not e.listening)


def test_words_and_opening_are_two_choices(mic, monkeypatch):
    from jester_desktop.listen import HandsFree
    for early_on, words_on in ((True, False), (False, True), (False, False), (True, True)):
        cfg = load(None)
        cfg.voice = {**cfg.voice, "early": early_on, "live_words": words_on}
        hf = HandsFree(cfg, on_command=print, on_early=print, on_words=print, apps=lambda: APPS, ears=Ears())
        assert (hf.early is not None) == (early_on or words_on)
        assert hf.early is None or ((hf.early.on_app is not None), (hf.early.on_words is not None)) == (early_on, words_on)
    shown = []
    e = EarlyListener(lambda: APPS, None, shown.append)
    e.begin(Ears("open chrome and search"), 1, b"\1\0" * int(16000 * 1.2))
    until(lambda: shown and shown[-1] == "open chrome and search")          # shown, and nothing opened
    e.end()


def test_words_of_a_sentence_that_was_dropped_are_not_shown():
    shown, go = [], threading.Event()
    stream = SimpleNamespace(feed=lambda pcm: go.wait(5) and "secret", close=lambda: None)
    e = EarlyListener(lambda: APPS, lambda a: None, shown.append)
    e.begin(SimpleNamespace(streams=lambda commands: (stream, stream)), 1, b"\1\0" * 16000)
    e.drop()
    go.set()
    time.sleep(0.1)
    assert shown == []


class Talk:
    """The microphone of the talk key: what you said so far."""

    def __init__(self):
        self.level, self.full, self.seconds, self.said, self.rate, self.max_bytes = 0.0, False, 1.0, b"", 16000, 1 << 30

    def start(self):
        pass

    def pcm(self):
        return self.said

    def stop(self):
        return self.said


def test_with_the_talk_key_too(monkeypatch):
    from jester_desktop.ptt import PushToTalk
    opened, final = [], []
    mic, ears = Talk(), Ears()
    cloud = Cloud()
    ptt = PushToTalk(load(None), on_level=lambda x: None, on_partial=lambda t: None, on_final=final.append, on_error=final.append,
                     recorder=mic, transcriber=cloud, early=EarlyListener(lambda: APPS, opened.append), ears=lambda: ears)
    ptt.local = False
    assert ptt.start()
    for b in _blocks(2.6, 3000):
        mic.said += b
        time.sleep(0.002)
    until(lambda: opened)
    assert opened[0] == "Google Chrome" and cloud.sent == [] and final == []
    ptt.stop()
    until(lambda: final)
    assert final == ["Jester, open Chrome and search about cats"] and final[0].id == opened[0].id > 0 and len(opened) == 1
    until(lambda: ears.open == 0)
    mic.said = b"".join(_blocks(0.6, 3000))
    ptt.start()                       # "open chrome", and then given up: nothing opens for it
    time.sleep(0.1)
    ptt.cancel()
    time.sleep(0.2)
    assert len(opened) == 1


def test_a_question_is_never_an_order():
    got = []
    e = EarlyListener(lambda: APPS, got.append)
    e.begin(Ears("what happens if I open chrome and close it"), 1, b"\1\0" * 16000 * 4)
    until(lambda: not e.listening)
    assert got == []


def test_missing_or_broken_files_turn_only_early_commands_off(monkeypatch):
    from jester_desktop import listen
    monkeypatch.setattr(listen, "clouds", lambda cfg: ["OpenRouter"])
    cfg = load(None)
    cfg.voice = {**cfg.voice, "hindi": True}
    said, tried, broken = [], [], {"early"}

    def ears(word, stops=(), **more):
        tried.append(sorted(more))
        if broken & set(more):
            raise wake.WakeUnavailable("damaged")
        return more
    monkeypatch.setattr(listen, "LocalEars", ears)
    hf = listen.HandsFree(cfg, on_command=print, on_early=print, on_error=said.append, mic=_FakeMic([]))
    monkeypatch.setattr(listen, "model_dir", lambda lang="en": None)
    assert hf._open_ears() == {"hindi": True} and said == []             # you never asked for them: nothing to report
    monkeypatch.setattr(listen, "model_dir", lambda lang="en": "there")
    assert hf._open_ears() == {"hindi": True} and said == ["Early commands are off for now: damaged"]
    said.clear()
    broken.clear()
    broken.add("hindi")
    assert hf._open_ears() == {"early": True} and said == ["Hindi stop words are off for now: damaged"]
    broken.add("early")
    assert hf._open_ears() == {} and len(said) == 3


def test_named_browser_search_needs_no_desktop_capture_or_planner(pc):
    pc.dev.direct_browser_search = True
    pc.dev.observe = lambda: pytest.fail("captured the desktop")
    pc.dev.search = lambda app, query, inside: pc.dev.did.append(("search", query)) or ActionResult(True)
    assert pc.begin_early(early(), APPS)
    pc.submit(said("Open Chrome and search about transformer in llm"))
    assert ended(pc).success
    assert pc.dev.did == [("early", "Google Chrome"), ("search", "transformer in llm")]
    assert not pc.asked


def test_talk_key_only_copies_new_audio_blocks():
    from jester_desktop.ptt import Recorder
    rec = Recorder()
    rec._chunks.extend([b"first", b"second"])
    cursor, pcm = rec.since(0)
    assert pcm == b"firstsecond" and rec.since(cursor) == (cursor, b"")
    rec._chunks.append(b"third")
    assert rec.since(cursor) == (cursor + 1, b"third")
    assert rec.pcm() == b"firstsecondthird"


def test_cancel_discards_audio_waiting_to_decode():
    ready, release, finished = threading.Event(), threading.Event(), threading.Event()
    sent = []

    class Stream:
        def feed(self, block):
            ready.set()
            assert release.wait(3)
            return "open chrome and"

        def close(self):
            finished.set()

    listener = EarlyListener(lambda: APPS, sent.append)
    listener.begin(SimpleNamespace(streams=lambda _: (Stream(), Stream())), 1, bytes(32000))
    assert ready.wait(3)
    listener.drop()
    release.set()
    assert finished.wait(3) and sent == []


def test_final_transcript_during_opening_notification(pc, monkeypatch):
    post = pc.hud.post
    seen = []

    def deliver(doc):
        post(doc)
        if doc.get("note", {}).get("text") == "Opening Google Chrome" and not seen:
            seen.append(True)
            pc.submit(said("Open Chrome and scroll down"))
            assert ended(pc).success

    monkeypatch.setattr(pc.hud, "post", deliver)
    assert pc.begin_early(early(), APPS)
    assert seen and pc.dev.did == [("early", "Google Chrome"), ("scroll", None)] and not pc.asked


def test_final_transcript_is_consumed_once_but_a_new_sentence_can_repeat(pc):
    assert pc.begin_early(early(), APPS)
    task = "Open Chrome and scroll down"
    pc.submit(said(task))
    assert ended(pc).success
    assert pc.submit(said(task)) == ""
    assert pc.dev.did == [("early", "Google Chrome"), ("scroll", None)]
    assert pc.begin_early(early(2), APPS)
    pc.submit(said(task, 2))
    assert ended(pc).success
    assert pc.dev.did == [("early", "Google Chrome"), ("scroll", None)] * 2


def test_final_transcript_after_stop_cannot_reopen_a_cancelled_launch(pc):
    assert pc.begin_early(early(), APPS)
    until(lambda: pc.dev.did)
    pc.stop()
    assert pc.submit(said("Open Chrome and scroll down")) == ""
    assert not pc.running and pc.dev.did == [("early", "Google Chrome")] and not pc.asked
