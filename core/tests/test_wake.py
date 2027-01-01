"""The on-device wake word: what counts as a call or a stop, the model files, and the setting's upgrade."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import wave
import zipfile
from array import array
from pathlib import Path

import pytest
from jester_core import config as jconfig
from jester_core import onboard, wake

DATA = Path(__file__).parents[2] / "desktop" / "tests" / "data"
NEAR = ["tester", "gesture", "esther", "chester", "nestor", "lester"]


def heard(text: str, step: float = 0.5) -> wake.Heard:
    return wake.decide([(w, i * step) for i, w in enumerate(text.split())], "jester", NEAR)


CASES = json.loads((Path(__file__).parents[2] / "spec" / "fixtures" / "wake.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("c", CASES["heard"], ids=lambda c: c["said"] or "nothing")
def test_what_a_sentence_was(c):
    h = heard(c["said"])
    assert (h.kind, h.named, h.start) == (c["kind"], c["named"], pytest.approx(c["start"]))


class Guesses:
    """An engine that heard nothing at the first look, and then guesses."""

    def __init__(self, *said, heard=""):
        self.said, self.rec, self.heard = list(said), 0, [(w, i * 0.5) for i, w in enumerate(heard.split())]

    def knows(self, word):
        return True

    def recognizer(self, phrases, guesses=0):
        self.rec += 1
        return self.rec

    def words(self, rec, pcm):
        return self.heard

    def guesses(self, rec, pcm):
        return [tuple(g) for g in (self.said.pop(0) if self.said else [])]

    def free(self, rec):
        pass

    def close(self, rec):
        pass


@pytest.mark.parametrize("c", CASES["begins"], ids=lambda c: c["said"] or "nothing")
def test_a_sentence_that_is_still_going_on(c):
    ears = wake.LocalEars(engine=Guesses())
    ears.engine.heard = [(w, i * 0.5) for i, w in enumerate(c["said"].split())]
    assert ears.spot(b"") is c["called"]
    ears.close()
    assert ears.spot(b"") is False


@pytest.mark.parametrize("said, at", [("[unk] set for seven jester open", 2.0), ("jester", 0.0), ("your tester is here", None), ("", None)])
def test_its_name_anywhere_under_its_own_voice(said, at):
    ears = wake.LocalEars(engine=Guesses(heard=said))
    assert ears.within(b"") == at
    ears.close()
    assert ears.within(b"") is None


@pytest.mark.parametrize("c", CASES["short_stop"], ids=lambda c: c["name"])
def test_a_short_stop(c):
    ears = wake.LocalEars(engine=Guesses(c["en"]), hindi_engine=Guesses(c["hi"], c["twice"]) if c["hindi"] else None)
    assert (ears.hear(b"\1\0" * int(c["seconds"] * 16000)).kind == "stop") is c["stop"]


@pytest.mark.parametrize("c", CASES["named_stop"], ids=lambda c: c["name"])
def test_jester_stop(c):
    heard = wake.LocalEars(engine=Guesses(c["en"], heard=c["said"])).hear(b"\1\0" * int(c["seconds"] * 16000))
    assert (heard.kind, heard.named) == (c["kind"], True)


def test_louder_leaves_silence_and_loud_speech_alone():
    assert wake.louder(b"\0\0" * 10) == b"\0\0" * 10
    assert max(array("h", wake.louder(array("h", [100, -1000, 0]).tobytes()))) == 1200         # at most 12 times
    assert min(array("h", wake.louder(array("h", [100, -28000, 0]).tobytes()))) == -14000


# --------------------------------------------------------------------------- files

def _fst(words: list[bytes]) -> bytes:
    def s(b: bytes) -> bytes:
        return struct.pack("<i", len(b)) + b
    return (struct.pack("<i", 2125659606) + s(b"ngram") + s(b"standard") + struct.pack("<iiQqqq", 4, 3, 0, 0, 0, 0)
            + struct.pack("<i", 2125658996) + s(b"words") + struct.pack("<qq", len(words), len(words))
            + b"".join(s(w) + struct.pack("<q", i) for i, w in enumerate(words)) + b"the graph itself")


NAME = wake.MODELS["en"]["name"]


def _archive(tmp_path: Path) -> Path:
    z = tmp_path / "m.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(f"{NAME}/am/final.mdl", b"am")
        f.writestr(f"{NAME}/graph/HCLr.fst", b"hcl")
        f.writestr(f"{NAME}/graph/Gr.fst", _fst([b"<eps>", b"jester", b"stop"]))
    return z


def test_the_slim_model_keeps_the_word_list_and_drops_the_graph(tmp_path):
    d = wake.slim(_archive(tmp_path), tmp_path / "wake-model", NAME)
    assert (d / "graph" / "words.txt").read_bytes() == b"<eps> 0\njester 1\nstop 2\n"
    assert (d / "graph" / "Gr.fst").stat().st_size < 100
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.zip", "wake-model"]     # nothing left behind


@pytest.fixture
def small(tmp_path, monkeypatch):
    """A tiny model in place of the real one, and what the web answers when Jester asks for it."""
    import httpx
    monkeypatch.setenv("JESTER_HOME", str(tmp_path / "home"))
    z = _archive(tmp_path)
    ready = wake.slim(z, tmp_path / "ready", NAME)
    files = {p.relative_to(ready).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in ready.rglob("*") if p.is_file()}
    pack = {**wake.MODELS["en"], "sha256": hashlib.sha256(z.read_bytes()).hexdigest(), "bytes": z.stat().st_size, "files": files}
    monkeypatch.setitem(wake.MODELS, "en", pack)
    body = [z.read_bytes()]
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body[0])))
    return pack, body, client


def test_a_good_download_is_kept_and_checked_again_before_it_is_loaded(small):
    pack, body, client = small
    d = wake.fetch_model(client=client)
    assert wake.model_dir() == d == wake.checked_model() and [p.name for p in d.parent.iterdir()] == ["wake-model"]


def test_a_changed_download_is_not_kept(small):
    pack, body, client = small
    body[0] = body[0][:-1] + b"X"
    with pytest.raises(wake.WakeUnavailable, match="not the one Jester expects"):
        wake.fetch_model(client=client)
    assert wake.model_dir() is None and list(wake.data_dir().iterdir()) == []


def test_a_failed_download_keeps_the_good_files_you_had(small):
    pack, body, client = small
    d = wake.fetch_model(client=client)
    body[0] = b"no"
    with pytest.raises(wake.WakeUnavailable):
        wake.fetch_model(client=client)
    assert wake.checked_model() == d


def test_a_file_that_unpacks_differently_is_not_used(small):
    pack, body, client = small
    pack["files"]["am/final.mdl"] = "0" * 64
    with pytest.raises(wake.WakeUnavailable, match="unpack"):
        wake.fetch_model(client=client)
    assert wake.model_dir() is None


def test_a_file_changed_later_is_never_loaded(small, monkeypatch):
    pack, body, client = small
    loaded = []
    monkeypatch.setattr(wake, "lib_path", lambda: Path("libvosk"))
    monkeypatch.setattr(wake, "_Vosk", lambda lib, model: loaded.append(model))
    d = wake.fetch_model(client=client)
    (d / "am" / "final.mdl").write_bytes(b"something else")
    with pytest.raises(wake.WakeUnavailable, match="changed or damaged"):
        wake.LocalEars()
    assert loaded == [] and not d.exists() and "once" in wake.problem()             # so setup offers the download again


class _Engine:
    known = {"jester", "stop", "hey", "maria", "tester"}

    def __init__(self):
        self.closed = False

    def knows(self, w):
        return w in self.known

    said = ()                        # what the stop recogniser guesses, best first

    def recognizer(self, phrases, guesses=0):
        self.phrases = list(phrases)
        return "rec"

    def guesses(self, rec, pcm):
        return list(self.said)

    def free(self, rec):
        pass

    def words(self, rec, pcm):
        return [("maria", 0.1)]

    def close(self, rec):
        self.closed = True


def test_another_wake_word_must_be_in_the_word_list():
    e = _Engine()
    ears = wake.LocalEars("Maria", engine=e)
    assert ears.hear(b"").kind == "wake" and "maria" in e.phrases and not ears.near
    ears.close()
    assert e.closed and ears.hear(b"").kind == ""
    for word in ("Sahayak", "जेस्टर"):
        e = _Engine()
        with pytest.raises(wake.WakeUnavailable, match="word list"):
            wake.LocalEars(word, engine=e)
        assert e.closed


@pytest.mark.skipif(not os.environ.get("JESTER_TEST_WAKE_MODEL") or wake.lib_path() is None,
                    reason="needs vosk and JESTER_TEST_WAKE_MODEL (a folder made by packaging/fetch_wake_model.py)")
def test_the_real_engine_on_recordings():
    # Exercise the real integrity check on a private copy in the isolated test home.
    shutil.copytree(os.environ["JESTER_TEST_WAKE_MODEL"], wake.data_dir() / "wake-model")
    ears = wake.LocalEars()

    def hear(name: str) -> str:
        with wave.open(str(DATA / f"{name}.wav")) as w:
            return ears.hear(w.readframes(w.getnframes())).kind
    assert [hear("wake"), hear("stop"), hear("talk")] == ["wake", "stop", ""]
    with wave.open(str(DATA / "wake.wav")) as w:
        pcm = w.readframes(w.getnframes())
    assert ears.spot(pcm[:int(1.4 * 32000)])                       # while you still speak
    times = [ears.engine.words(ears._rec, pcm)[0][1] for _ in range(3)]
    assert max(times) < 1.5 and max(times) - min(times) < 0.3      # counted from this sentence, not from the first one ever
    with pytest.raises(wake.WakeUnavailable, match="word list"):
        wake.LocalEars("Sahayak")
    ears.close()


# --------------------------------------------------------------------------- the setting

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JESTER_HOME", str(tmp_path))
    monkeypatch.delenv("JESTER_CONFIG", raising=False)
    return tmp_path


def _on() -> bool:
    return jconfig.load().voice["hands_free"]


def test_a_new_install_starts_with_hands_free_off(home):
    assert _on() is False
    assert onboard.settle_hands_free() is False
    assert onboard.settle_hands_free() is None                    # written once
    onboard.save_roles({"planner": ["gemini:@free-flash"]})        # setup writes the file later
    assert onboard.settle_hands_free() is None and _on() is False


@pytest.mark.parametrize("trace", ["config.toml", ".env", "tasks.json", "model-catalogue.json"])
def test_an_install_from_before_keeps_hands_free_on(home, trace):
    (home / trace).write_text('profile = "fast-cheap"  # mine\n' if trace == "config.toml" else "", encoding="utf-8")
    assert onboard.settle_hands_free() is True
    assert _on() is True
    if trace == "config.toml":
        assert (home / trace).read_text(encoding="utf-8").startswith('profile = "fast-cheap"  # mine\n')


def test_a_choice_already_made_is_not_touched(home):
    for value in ("true", "false"):
        text = f"[voice]\nhands_free = {value}\n"
        (home / "config.toml").write_text(text, encoding="utf-8")
        assert onboard.settle_hands_free() is None
        assert (home / "config.toml").read_text(encoding="utf-8") == text


# --------------------------------------------------------------------------- early commands

class _Live(_Engine):
    """Hears "jester" and then `parts`: what each piece of sound adds, and whether a pause ends that part."""

    def __init__(self, *parts):
        super().__init__()
        self.parts, self.freed = list(parts), []

    def timed(self, rec, pcm):
        return [("hey", 0.1, 0.3), ("jester", 0.3, 0.8), ("[unk]", 0.8, 1.2)]

    def words(self, rec, pcm):
        return [(w, a) for w, a, _ in self.timed(rec, pcm)]

    def dictation(self):
        return "dictation"

    def more(self, rec, pcm):
        return self.parts.pop(0)

    def free(self, rec):
        self.freed.append(rec)


def test_the_text_so_far_goes_on_over_a_pause():
    ears = wake.LocalEars(engine=_Live(("open", False), ("open chrome", True), ("", False), ("and", False)), early=True)
    grammar, words = ears.streams(["open chrome"])
    assert [words.feed(b"") for _ in range(4)] == ["open", "open chrome", "open chrome", "open chrome and"]
    assert "open chrome" in ears.engine.phrases and "jester" not in ears.engine.phrases
    words.close()
    words.close()
    assert ears.engine.freed == ["dictation"]
    ears.close()
    assert ears.streams(["open chrome"]) is None and ears.name_ends(b"") is None


def test_where_the_name_ends():
    ears = wake.LocalEars(engine=_Live())
    assert ears.name_ends(b"") == 0.8
    assert ears.streams(["open chrome"]) is None                 # without its files there is no dictation
    ears.engine.timed = lambda rec, pcm: [("what", 0.1, 0.3)]
    assert ears.name_ends(b"") is None


def test_the_files_for_early_commands_are_the_same_model_with_its_graph(small, monkeypatch):
    pack, body, client = small
    monkeypatch.setitem(wake.SPEC["early"], "graph", hashlib.sha256(_fst([b"<eps>", b"jester", b"stop"])).hexdigest())
    d = wake.fetch_model(lang="early", client=client)
    assert d.name == "wake-model-early" and wake.checked_model("early") == d and wake.checked_model("en") == d      # they serve for both
    assert sorted(p.name for p in (d / "graph").iterdir()) == ["Gr.fst", "HCLr.fst"]
    monkeypatch.setattr(wake, "lib_path", lambda: Path("lib"))
    (d / "graph" / "Gr.fst").write_bytes(b"something else")
    with pytest.raises(wake.WakeUnavailable, match="changed or damaged"):
        wake.LocalEars(early=True)


@pytest.mark.parametrize("words,sure,expected", [
    ("jester minimize chrome", True, True),
    ("jester minimize chrome", False, False),
    ("jester do not minimize chrome", True, False),
    ("jester minimize chrome and open firefox", True, False),
    ("minimize chrome", True, False),
])
def test_only_confident_complete_named_shortcuts(words, sure, expected):
    e = _Engine()
    e.confident_words = lambda rec, pcm: ([(w, 0.1) for w in words.split()], sure)
    ears = wake.LocalEars(engine=e, shortcuts=("minimize chrome",))
    assert ears.hear(b"").shortcut == (words if expected else "")


class _Two(_Engine):
    """An engine whose first recogniser and whose one for orders hear different things."""

    def __init__(self, first: str, *orders: tuple[str, float]) -> None:
        super().__init__()
        self.first, self.orders, self.grammars = first, list(orders), []

    def recognizer(self, phrases, guesses=0):
        self.grammars.append(set(phrases))
        return "orders" if any(p.endswith(" new tab") for p in phrases) else "rec"

    def words(self, rec, pcm):
        return [(w, 0.1) for w in self.first.split()]

    def guesses(self, rec, pcm):
        return self.orders if rec == "orders" else list(self.said)


@pytest.mark.parametrize("first,guesses,seconds,expected", [
    ("jester new", [("jester new tab", 20)], 2, "new tab"),
    ("hey jester new", [("hey jester new tab", 20)], 2, "new tab"),
    ("jester new", [("jester new tab", 20), ("jester new job", 17)], 2, "new tab"),
    ("jester new", [("jester new tab", 20), ("jester new job", 18.5)], 2, ""),      # it may as well have been the other
    ("jester new", [("jester new job", 20), ("jester new tab", 10)], 2, ""),
    ("jester new", [], 2, ""),
    ("jester new", [("jester new tab", 20)], 4.5, ""),                              # too long to be only that
    ("jester don't new", [("jester new tab", 20)], 2, ""),                          # the other recogniser heard a "don't"
    ("jester new and find", [("jester new tab", 20)], 2, ""),                       # … or that you went on
    ("jester new", [("jester new tab and find", 20)], 2, ""),
    ("jester new", [("jester next step", 20)], 2, ""),                              # a rival, not an order
    ("jester new", [("new tab", 20)], 2, ""),                                       # not after the wake word
    ("jester new", [("tester new tab", 20)], 2, ""),                                # only something like it
    ("they said new", [("jester new tab", 20)], 2, ""),                             # not for Jester at all
])
def test_an_everyday_order_only_when_it_is_all_you_said(first, guesses, seconds, expected):
    ears = wake.LocalEars(engine=_Two(first, *guesses), orders=wake.ORDERS)
    heard = ears.hear(b"\0\0" * int(seconds * wake.SAMPLE_RATE))
    assert heard.shortcut == (f"jester {expected}" if expected else "")
    assert (heard.kind, heard.named) == (("", False) if first.startswith("they") else ("wake", True))


def test_a_stop_is_never_an_order():
    engine = _Two("jester new", ("jester new tab", 20))
    engine.said = [("jester stop", 20)]
    heard = wake.LocalEars(engine=engine, orders=wake.ORDERS).hear(b"")
    assert heard.kind == "stop" and not heard.shortcut


def test_the_orders_have_a_recogniser_of_their_own():
    """So waking and stopping stay what they were, and with none there is no extra work."""
    plain, more = _Two("jester new"), _Two("jester new")
    wake.LocalEars(engine=plain)
    ears = wake.LocalEars(engine=more, orders=wake.ORDERS)
    own = [g for g in more.grammars if "jester new tab" in g]
    assert len(own) == 1 and [g for g in more.grammars if g is not own[0]] == plain.grammars
    assert {"jester next step", "jester don't new", "jester do not turn", "and", "jester new top", "jester open a new cab",
            "jester turn off the volume"} <= own[0]          # the opposite of an order was once heard for it
    ears.close()
    maria = _Two("maria new", ("maria new tab", 20))
    assert wake.LocalEars("Maria", engine=maria, orders=wake.ORDERS).hear(b"").shortcut == "maria new tab"


def test_every_order_needs_no_model_and_does_no_harm():
    """What the recogniser may hear is what the rules know, word for word; otherwise it would go to the planner after all.
    None of them may be one that can't be taken back, such as a reload or a step back: they wait for the whole text."""
    from jester_core import fastpath
    harmless = {"mod+t", "ctrl+tab", "mod+shift+t", "volumeup", "volumedown", "nexttrack", "previoustrack"}
    for order in wake.ORDERS:
        first = (fastpath.page_keys(order, "desktop") or fastpath.match(order, "desktop"))[0]
        assert first["action"] == "scroll" or "+".join(first["keys"]) in harmless, order
    english = wake.SPEC["english"]
    assert set(english["orders_near"]) == {w for o in wake.ORDERS for w in o.split()} - {"a", "the"}
    assert {"job", "jobs", "jab", "time", "term"} <= set(english["orders_near"]["tab"].split())      # "new job" was taken for "new tab"
    assert not set(english["orders_told_from"]["whole"]) & set(wake.ORDERS)


def test_shortcut_grammar_competes_with_full_negative_phrases_and_similar_verbs():
    engine = _Engine()
    grammars = []
    engine.recognizer = lambda phrases, guesses=0: grammars.append(set(phrases)) or "rec"
    ears = wake.LocalEars("Maria", engine=engine, shortcuts=iter(["minimize chrome"]))
    assert {"maria minimize chrome", "maria do not minimize", "maria don't minimize",
            "maria summarize", "maria maximize"} <= grammars[0]
    assert all("maria minimize chrome" not in grammar for grammar in grammars[1:])
    ears.close()


def test_stop_decoder_can_also_hear_an_exact_shortcut():
    engine = _Engine()
    grammars = []
    engine.recognizer = lambda phrases, guesses=0: grammars.append((set(phrases), guesses)) or "rec"
    wake.LocalEars(engine=engine, shortcuts=("minimize chrome",))
    stop = next(words for words, guesses in grammars if guesses)
    assert {"stop", "jester minimize chrome"} <= stop
    assert "jester minimize chrome" not in grammars[-1][0]  # streaming spotter


def test_competing_stop_still_overrides_a_confident_shortcut():
    engine = _Engine()
    engine.confident_words = lambda rec, pcm: ([("jester", 0), ("minimize", 0.2), ("chrome", 0.6)], True)
    engine.said = [("jester minimize chrome", 20), ("jester stop", 19)]
    ears = wake.LocalEars(engine=engine, shortcuts=("minimize chrome",))
    heard = ears.hear(b"")
    assert heard.kind == "stop" and heard.named and not heard.shortcut


def test_keep_custom_stop_grammar_separate():
    engine = _Engine()
    stop = set()
    def capture(phrases, guesses=0):
        if guesses:
            stop.update(phrases)
        return "rec"
    engine.recognizer = capture
    ears = wake.LocalEars(engine=engine, stops=("hey",), shortcuts=("minimize chrome",))
    assert "hey" in stop and "jester minimize chrome" not in stop
    ears.close()
