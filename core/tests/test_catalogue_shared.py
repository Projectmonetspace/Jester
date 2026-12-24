"""spec/fixtures/catalogue.json: the picker's rules, the same on the computer and the phone."""
from __future__ import annotations

import json

from jester_core import catalogue, slots, spec
from jester_core.catalogue import View
from jester_core.providers.router import decision_prompt, read_decision

FIX = json.loads((spec.spec_dir() / "fixtures" / "catalogue.json").read_text(encoding="utf-8"))


def models():
    out = {}
    for kind, rows in FIX["lists"].items():
        for m in rows:
            if (made := catalogue.from_openrouter(m, kind)) is not None:
                out.setdefault(made.id, made)
    for name, order in FIX["orders"].items():
        for mid, n in catalogue.ranks(order).items():
            if mid in out and (name != "intelligence" or out[mid].intelligence is not None):
                out[mid].ranks[name] = n
    return list(out.values())


def test_rows():
    got = [{"ref": m.ref, "name": m.name, "maker": m.maker, "kind": m.kind, "free": m.free, "varies": m.varies,
            "thinks": m.thinks, "quiet": m.can_be_quiet, "expires": m.expires, "ranks": m.ranks,
            "cost": catalogue.cost_text(m), "intelligence": catalogue.intelligence_text(m), "speed": catalogue.speed_text(m),
            "badges": catalogue.badges(m, catalogue.uncensored(m))} for m in models()]
    assert got == FIX["models"]


def test_views():
    all_models = models()
    for c in FIX["views"]:
        v = c["view"]
        s = catalogue.show(all_models, View(v["tab"], frozenset(v["chips"]), v["query"], v["sort"], v["reverse"]),
                           kinds=tuple(c["kinds"]), favourites=FIX["favourites"], recommended=FIX["recommended"], now=FIX["now"])
        assert {"ids": [m.id for m in s.models], "counts": s.counts, "hidden": s.hidden_blind, "drop": s.drop,
                "drop_gives": s.drop_gives, "note": bool(s.note)} == {k: c[k] for k in c if k not in ("view", "kinds")}, v


def test_a_choice_goes_first_and_keeps_your_fallbacks():
    for c in FIX["chains"]:
        assert slots._with(c["pick"], c["old"], c["preset"]) == c["want"]


def test_a_chat_model_as_the_clicker():
    d = FIX["decision"]
    m = decision_prompt(["words", {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}, "more"], d["questions"])
    assert (m[0].text, m[1].text, m[1].images[0].data_b64) == (d["system"], d["user"], "QUJD")
    for r in d["replies"]:
        assert read_decision(r["text"], d["questions"]) == r["want"], r["text"]
