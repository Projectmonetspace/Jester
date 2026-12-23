"""What is taken out before a model sees the screen (spec/fixtures/privacy.json, shared with the phone)."""
from __future__ import annotations

import time
from dataclasses import replace

import pytest
from jester_core import privacy, spec
from jester_core.datatypes import ActionResult, Element, Observation
from jester_core.sim import SimDevice
from jester_core.tools import ToolError
from jester_core.tools.files import Files
from PIL import Image
from test_loop import UI, agent

D = spec.load_json("fixtures/privacy.json")


@pytest.mark.parametrize("text,out", D["hide"])
def test_hidden(text, out):
    assert privacy.clean(text) == out
    assert privacy.clean(out) == out                     # twice is the same


@pytest.mark.parametrize("text", D["keep"])
def test_kept(text):
    assert privacy.clean(text) == text


def test_it_is_quick_on_a_full_screen():
    texts = [f"Row {i} Invoice 2026-{i:04} total 1,2{i % 10}4.50 paid by card ending {i:04}" for i in range(600)]
    t = time.perf_counter()
    for x in texts:
        privacy.clean(x)
    assert time.perf_counter() - t < 0.5


class Wallet(SimDevice):
    def observe(self):
        o = super().observe()
        o.elements = [Element(1, "text", (100, 100, 300, 30), "Card 4111 1111 1111 1111"), Element(2, "button", (100, 200, 80, 30), "Open", clickable=True),
                      Element(3, "text_field", (100, 300, 200, 30), "Password", password=True, editable=True)]
        o.image = Image.new("RGB", (o.width, o.height), "white")
        o.window_title = "OTP 482913"
        return o

    def perform(self, action, points):
        return ActionResult(ok=True)


DONE = {"action": "done", "summary": "ok", "success": True}


def seen(**kw):
    a, fake, _ = agent([DONE], UI(), Wallet(), observation={"send_image": "always", **kw})
    obs = []
    real = a._messages
    a._messages = lambda style, ctx, images: (obs.append(ctx.obs), real(style, ctx, images))[1]
    a.run("what is on this screen")
    return str(fake.requests[0].messages), obs[0]


def test_no_model_gets_the_number_or_the_picture_of_it():
    text, obs = seen()
    assert "4111" not in text and "[hidden card number]" in text and "482913" not in text
    k = obs.image.width / obs.width
    assert obs.image.getpixel((int(150 * k), int(115 * k))) == (0, 0, 0) and obs.image.getpixel((int(150 * k), int(315 * k))) == (0, 0, 0)
    assert obs.image.getpixel((int(140 * k), int(215 * k))) == (255, 255, 255)


def test_you_can_turn_it_off_but_password_fields_stay_black():
    text, obs = seen(hide_sensitive=False)
    k = obs.image.width / obs.width
    assert "4111 1111" in text and obs.image.getpixel((int(150 * k), int(315 * k))) == (0, 0, 0)


def test_what_was_hidden_is_never_written_back(tmp_path):
    f = tmp_path / "config.ini"
    f.write_text("token = sk-or-v1-0123456789abcdef0123\nport = 1\n")
    files = Files([str(tmp_path)], tmp_path / "bin")
    with pytest.raises(ToolError, match="hidden"):
        files.write({"path": str(f), "text": "token = [hidden key]\nport = 2\n"})
    assert "0123456789" in f.read_text()
    a, fake, dev = agent([{"action": "type", "text": "card [hidden card number]", "target": {"element": 3}}, DONE], UI())
    a.run("fill in the form here")
    assert "not typed" in str(fake.requests[1].messages)


def test_a_big_document_is_not_blacked_out():
    o = Observation("desktop", 1000, 1000, [Element(1, "document", (0, 0, 900, 900), value="long text, card 4111 1111 1111 1111")],
                    image=Image.new("RGB", (1000, 1000), "white"))
    out = privacy.clean_screen(replace(o))
    assert "4111" not in out.elements[0].value and out.image.getpixel((5, 5)) == (255, 255, 255)


def test_the_done_check_accepts_what_the_model_saw():
    a, fake, _ = agent([{"action": "click", "target": {"element": 2}}, {**DONE, "evidence": "Card [hidden card number]"}], UI(), Wallet())
    res = a.run("show me the card in the wallet")
    assert res.status == "done" and res.success and len(fake.requests) == 2
