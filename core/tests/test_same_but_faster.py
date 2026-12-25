"""Work that is done once instead of over and over must still give what doing it every time gave."""
from __future__ import annotations

import os
import random
import re
import threading
import unicodedata

import pytest
from PIL import Image

from jester_core import privacy, secrets
from jester_core.datatypes import Element, Observation
from jester_core.loop import _fold
from jester_core.safety import gate
from jester_core.tools import files
from jester_core.tools.files import Files


# ------------------------------------------------------------------ sensitive words

def screen(*texts: str) -> Observation:
    els = [Element(i, "text_field", (10, 40 * i, 200, 30), name=t) for i, t in enumerate(texts, 1)]
    return Observation("desktop", 1000, 800, els, window_title=texts[0], image=Image.new("RGB", (1000, 800), "white"))


def seen(obs: Observation) -> tuple:
    return [e.to_dict() for e in obs.elements], obs.window_title, obs.image.tobytes()


def test_only_harmless_words_are_remembered_and_only_from_the_last_look():
    last, card = privacy.Harmless(), "Card 4111 1111 1111 1111"
    for _ in range(3):
        obs = privacy.clean_screen(screen("Inbox", card), last=last)
        assert "4111" not in obs.elements[1].name and last.words == {"Inbox", ""}
        assert seen(obs) == seen(privacy.clean_screen(screen("Inbox", card)))
        assert obs.image.getpixel((15, 85)) == (0, 0, 0)             # and its place on the picture is black every time
    privacy.clean_screen(screen("Another page"), last=last)
    assert last.words == {"Another page", ""}                         # it never grows beyond one screen


def test_a_key_saved_meanwhile_is_hidden_on_the_next_look(monkeypatch):
    last, keys = privacy.Harmless(), []
    monkeypatch.setattr(secrets, "known", lambda: list(keys))
    text = "my-own-secret-token-42"
    assert privacy.clean_screen(screen(text), last=last).elements[0].name == text and text in last.words
    keys.append(text)
    assert text not in privacy.clean_screen(screen(text), last=last).elements[0].name
    assert text not in last.words


def test_a_password_field_is_black_on_every_look():
    last = privacy.Harmless()
    for _ in range(2):
        obs = screen("Sign in", "Password")
        obs.elements[1].password = True
        assert privacy.clean_screen(obs, last=last).image.getpixel((15, 85)) == (0, 0, 0)


# ------------------------------------------------------------------ words

def test_text_is_folded_as_before():
    def before(text: str) -> str:
        out = "".join("'" if c in "’‘" else c if c.isalnum() or c in "_'" or unicodedata.category(c)[0] == "M" else " " for c in text.lower())
        return " ".join(out.split())
    r = random.Random(4)
    for _ in range(400):
        text = "".join(chr(r.choice((r.randrange(32, 127), r.randrange(0x900, 0x97F), r.randrange(0x2000, 0x2070), r.randrange(0x1F300, 0x1F600))))
                       for _ in range(30))
        assert _fold(text) == before(text)


def test_one_search_for_a_list_finds_what_each_word_finds():
    phrases = ["send", "pay … now", "=ok", "don't ask", "भेजें", "立即支付", "delete account", "=yes please", "c++"]
    pieces = ["send", "sender", "pay", "it", "all", "now", "ok", "yes", "please", "don't", "ask", "भेजें", "भेजेंगे", "请立即支付吧", "delete", "account",
              "accounts", "c++", "'", "x"]
    r = random.Random(5)
    found = 0
    for _ in range(4000):
        t = gate._norm(" ".join(r.choices(pieces, k=r.randrange(1, 6))))
        each = next((p for p in phrases if gate._phrase_re(p).search(t)), None)
        assert gate._has_phrase(t, phrases) == each
        found += each is not None
    assert 500 < found < 3900


# ------------------------------------------------------------------ finding files

@pytest.fixture
def folder(tmp_path):
    base = (tmp_path / "all").resolve()
    for i in range(90):
        p = base / f"Folder {i % 7}" / f"{'Report' if i % 3 else 'photo'} {i:03}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("a blue whale" if i % 9 == 0 else "x" * i)
        day = 1_700_000_000 + (i % 11) * 86400                       # many are equally new, also at the 40th place
        os.utime(p, (day, day))
    for name in (".hidden report", "report.pem", "id_rsa report", "Passwords report.txt", "credentials report"):
        (base / name).write_text("blue whale")
    return base


def test_the_same_files_in_the_same_order(folder):
    every = sorted(((p.stat().st_mtime, files._row(p, str(p))) for p in folder.rglob("*") if "eport" in p.name and p.parent != folder), reverse=True)
    assert len(every) == 60
    assert Files([str(folder)]).find({"query": "REPORT"}) == "\n".join(r for _, r in every[:40]) + "\n… and 20 more"
    assert Files([str(folder)]).find({"query": "report 00?.txt"}).count("\n") == 5       # 1, 2, 4, 5, 7, 8
    inside = Files([str(folder)]).find({"query": "blue whale", "inside": True})
    assert inside.count("\n") == 9 and not re.search("hidden|pem|rsa|Passwords|credentials", inside)


def test_every_name_that_looks_like_a_key_is_left_out(folder):
    import fnmatch
    r = random.Random(6)
    for _ in range(5000):
        n = "".join(r.choices(["secret", "s", ".", "env", "key", "pem", "id_rsa", "x", " ", "password", "wallet.dat", "credentials"], k=r.randrange(1, 5)))
        assert bool(files._SECRET(os.path.normcase(n))) == any(fnmatch.fnmatch(n, s) for s in files.SECRET_NAMES)


def test_a_search_stops_at_the_limit_and_when_you_stop_it(folder, monkeypatch):
    looked = []
    walk = os.walk

    def counted(base):
        for x in walk(base):
            looked.append(x[0])
            yield x
    monkeypatch.setattr(files.os, "walk", counted)
    f, stop = Files([str(folder)]), threading.Event()
    stop.set()
    assert f.find({"query": "report"}, stop).startswith("Nothing matches") and len(looked) == 1
    looked.clear()
    monkeypatch.setattr(files, "MAX_WALK", 20)
    assert f.find({"query": "*"}).count("\n") < 20
    assert len(looked) < 8                                            # not through the other folders too
