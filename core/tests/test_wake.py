"""The on-device wake word: what counts as a call or a stop, the model files, and the setting's upgrade."""
from __future__ import annotations

import hashlib
import os
import struct
import wave
import zipfile
from pathlib import Path

import pytest
from jester_core import config as jconfig
from jester_core import onboard, wake

DATA = Path(__file__).parents[2] / "desktop" / "tests" / "data"
NEAR = ["tester", "gesture", "esther", "chester", "nestor", "lester"]


def heard(text: str, step: float = 0.5) -> wake.Heard:
    return wake.decide([(w, i * step) for i, w in enumerate(text.split())], "jester", NEAR)


@pytest.mark.parametrize("text", ["jester", "jester open my email", "hey jester play music", "he jester open you to",
                                  "tester open my email", "gesture", "open the settings jester", "the jester open mail"])
def test_a_call(text):
    h = heard(text)
    assert h.kind == "wake" and h.named and h.start == 0.0


@pytest.mark.parametrize("text", ["", "[unk]", "he said yes to jester offer now", "she made a rude gesture at the river",
                                  "my friend chester lives here", "just a second i will call", "what a gesture"])
def test_not_a_call(text):
    assert heard(text) == wake.Heard("")


@pytest.mark.parametrize("text", ["stop", "stop it", "no no wait", "saw stop", "rue co rue co", "rico", "bunt caro", "nah he nay he",
                                  "cancel that", "wait wait"])
def test_stop_without_the_wake_word(text):
    h = heard(text)
    assert h.kind == "stop" and not h.named


def test_stop_with_the_wake_word_is_also_a_call():
    assert heard("jester stop") == wake.Heard("stop", 0.0, True)
    assert heard("tester wait") == wake.Heard("stop", 0.0, True)


@pytest.mark.parametrize("text", ["he stopped at the bus and waited", "stop the video and open my email please now", "he abort [unk]",
                                  "no i can't", "right"])
def test_talk_with_a_stop_word_in_it_is_not_a_stop(text):
    assert heard(text).kind == ""


def test_talk_before_the_wake_word_is_cut_off():
    h = heard("we watch the game tonight hey jester open mail")
    assert h.kind == "wake" and h.start == pytest.approx(5 * 0.5 - 0.25)      # from just before "hey"


# --------------------------------------------------------------------------- files

def _fst(words: list[bytes]) -> bytes:
    def s(b: bytes) -> bytes:
        return struct.pack("<i", len(b)) + b
    return (struct.pack("<i", 2125659606) + s(b"ngram") + s(b"standard") + struct.pack("<iiQqqq", 4, 3, 0, 0, 0, 0)
            + struct.pack("<i", 2125658996) + s(b"words") + struct.pack("<qq", len(words), len(words))
            + b"".join(s(w) + struct.pack("<q", i) for i, w in enumerate(words)) + b"the graph itself")


def _archive(tmp_path: Path) -> Path:
    z = tmp_path / "m.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(f"{wake.MODEL_NAME}/am/final.mdl", b"am")
        f.writestr(f"{wake.MODEL_NAME}/graph/HCLr.fst", b"hcl")
        f.writestr(f"{wake.MODEL_NAME}/graph/Gr.fst", _fst([b"<eps>", b"jester", b"stop"]))
    return z


def test_the_slim_model_keeps_the_word_list_and_drops_the_graph(tmp_path):
    d = wake.slim(_archive(tmp_path), tmp_path / "wake-model")
    assert (d / "graph" / "words.txt").read_bytes() == b"<eps> 0\njester 1\nstop 2\n"
    assert (d / "graph" / "Gr.fst").stat().st_size < 100 and wake._complete(d)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.zip", "wake-model"]     # nothing left behind


def test_a_download_that_was_changed_is_thrown_away(tmp_path, monkeypatch):
    import httpx
    body = _archive(tmp_path).read_bytes()

    def stream(method, url, **kw):
        kw.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body))).stream(method, url)
    monkeypatch.setattr(httpx, "stream", stream)
    with pytest.raises(wake.WakeUnavailable, match="intact"):
        wake.fetch_model(dest=tmp_path / "a", sha256="0" * 64)
    assert not (tmp_path / "a").exists()
    seen: list[float] = []
    wake.fetch_model(seen.append, dest=tmp_path / "a", sha256=hashlib.sha256(body).hexdigest())
    assert wake._complete(tmp_path / "a") and seen[-1] == 1.0


class _Engine:
    known = {"jester", "stop", "hey", "maria", "tester"}

    def __init__(self):
        self.closed = False

    def knows(self, w):
        return w in self.known

    def recognizer(self, phrases):
        self.phrases = list(phrases)
        return "rec"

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
def test_the_real_engine_on_recordings(monkeypatch):
    monkeypatch.setattr(wake, "model_dir", lambda: Path(os.environ["JESTER_TEST_WAKE_MODEL"]))
    ears = wake.LocalEars()

    def hear(name: str) -> str:
        with wave.open(str(DATA / f"{name}.wav")) as w:
            return ears.hear(w.readframes(w.getnframes())).kind
    assert [hear("wake"), hear("stop"), hear("talk")] == ["wake", "stop", ""]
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
