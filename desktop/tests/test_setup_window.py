"""The setup window: keys, the model picker, and that nothing but the two test buttons ever asks a model to answer."""
from __future__ import annotations

import json
import os
import sys
import time
import tomllib
import types

import httpx
import pytest

pytest.importorskip("PySide6")

from jester_core import catalogue, config, keys, slots

KEY = "sk-or-v1-0123456789abcdef0123"
GROQ = "gsk_" + "b" * 40
QWEN, DEEP = "qwen/qwen4-35b-a3b", "deepseek/deepseek-v4.1-flash-1214"


def row(mid, name, pin, pout, iq=None, sees=True, **kw):
    return {"id": mid, "name": name, "created": 1, "context_length": 200_000, "is_open_weight": "/open" in mid,
            "pricing": {"prompt": pin, "completion": pout}, "supported_parameters": ["response_format"],
            "architecture": {"input_modalities": ["text", "image"] if sees else ["text"]},
            "benchmarks": {"artificial_analysis": {"intelligence_index": iq}}, **kw}


CHAT = [row(DEEP, "DeepSeek: DeepSeek V4.1 Flash 1214", "0.00000005", "0.0000002", 38),
        row(QWEN, "Qwen: Qwen4 35B A3B", "0.00000002", "0.00000008", 24),
        row("google/gemini-3.8-flash", "Google: Gemini 3.8 Flash", "0.0000008", "0.000003", 41),
        row("google/gemma-4-31b-it:free", "Google: Gemma 4 31B (free)", "0", "0"),
        row("big/closed", "Big: Closed One", "0.00001", "0.00005", 65),
        row("cognitivecomputations/dolphin-mistral-24b-venice-edition", "Venice: Uncensored", "0.0000001", "0.0000004", sees=False),
        row("openrouter/auto", "Auto Router", "-1", "-1")]
CHAT += [row(f"many/open-{i:03}", f"Many: Model {i:03}", "0.000001", "0.000004", i % 50 or None) for i in range(480)]
DECIDE = [row("liquid/d1.3", "Liquid: d1.3", "0.00000003", "0", sees=False), row("typesafe/jev-1.14", "Typesafe: Jev 1.14", "0.00000005", "0")]
SPEECH = [row("hexgrad/kokoro", "hexgrad: Kokoro", "0.000001", "0", supported_voices=["af_heart", "am_puck"])]


class Net:
    """Every HTTP request of the process ends here. GET lists are free; anything else is written down as paid."""

    def __init__(self):
        self.seen, self.paid, self.auth = [], [], []
        self.up, self.credits, self.refuse = True, True, False

    def __call__(self, req):
        self.seen.append((req.method, req.url.host, req.url.path))
        if "authorization" in req.headers:
            self.auth.append((req.url.host, req.headers["authorization"]))
        if not self.up:
            raise httpx.ConnectError("offline")
        if req.method == "POST":
            b = json.loads(req.content)
            self.paid.append(b["model"])
            return httpx.Response(200, json={"model": b["model"], "provider": "Host", "answers": {}, "choices": [
                {"message": {"content": "OK"}}], "usage": {"prompt_tokens": 15, "completion_tokens": 1, "cost": 0.000001}})
        if req.url.path == "/api/v1/key":
            if self.refuse:
                return httpx.Response(401, json={})
            return httpx.Response(200, json={"data": {"is_free_tier": not self.credits, "limit_remaining": None}})
        if req.url.host == "openrouter.ai":
            kind = dict(req.url.params).get("output_modalities")
            return httpx.Response(200, json={"data": {None: CHAT, "decisions": DECIDE, "speech": SPEECH}.get(kind, [])})
        if req.url.path.endswith("/models"):
            return httpx.Response(403 if self.refuse else 200, json={"data": [{"id": "groq-chat"}], "models": []})
        raise httpx.ConnectError("nothing here")


@pytest.fixture
def net(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("JESTER_HOME", str(home))
    monkeypatch.setenv("JESTER_CONFIG", str(home / "config.toml"))
    for k in list(os.environ):
        if k.endswith("_API_KEY"):
            monkeypatch.delenv(k)
    store: dict = {}
    m = types.ModuleType("keyring")
    m.set_password = lambda s, n, v: store.__setitem__((s, n), v)
    m.get_password = lambda s, n: store.get((s, n))
    m.delete_password = lambda s, n: store.pop((s, n))
    monkeypatch.setitem(sys.modules, "keyring", m)
    monkeypatch.setattr(keys, "_session", set())
    monkeypatch.setitem(sys.modules, "faster_whisper", None)      # as in the installed app, whatever is on this computer
    n = Net()
    n.store = store
    real = httpx.Client.__init__
    monkeypatch.setattr(httpx.Client, "__init__",
                        lambda self, *a, **kw: real(self, *a, **{**kw, "transport": httpx.MockTransport(n)}))
    return n


def pump(until=lambda: False, timeout=8.0):
    from PySide6.QtWidgets import QApplication
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return False


def window(key=KEY, shown=True):
    from jester_desktop.app import ensure_qapp
    from jester_desktop.setup_window import SetupWindow
    ensure_qapp()
    if key:
        keys.save(config.load(), "openrouter", key)
    told = []
    w = SetupWindow(on_saved=lambda: told.append(1))
    w.told = told
    if shown:
        w.show()
        assert pump(lambda: not w.models.refreshing and (w.models.cat.models or not key))
    return w


def button(where, words):
    from PySide6.QtWidgets import QPushButton
    return next((b for b in where.findChildren(QPushButton) if b.text() == words), None)


def names(w):
    return [m.id for m in w.models.rows.items if m is not None]


def doc():
    return tomllib.loads(config.default_path().read_text(encoding="utf-8"))


# ------------------------------------------------------------------ nothing is spent by looking

def test_looking_around_sends_no_completion(net):
    """Open, refresh, scroll, search, filter, sort, open rows, choose models and presets: list calls only."""
    w = window()
    m = w.models
    m.refresh()
    assert pump(lambda: not m.refreshing)
    for tab in catalogue.TABS:
        m._pick_tab(tab)
        for chip in m.chip_btns.values():
            chip.toggle()
        m.sort.setCurrentIndex((m.sort.currentIndex() + 1) % m.sort.count())
        m.order_btn.toggle()
    m.clear_filters()
    m._pick_tab("all")
    m.view.verticalScrollBar().setValue(m.view.verticalScrollBar().maximum())
    m.toggle(f"openrouter:{QWEN}")
    m.use("planner", f"openrouter:{QWEN}")
    m.use("", f"openrouter:{DEEP}")
    for slot in slots.TITLES:
        if slot != "translation":
            m.choose_for(slot)
    m.choose_for("")
    m.preset.setCurrentIndex(m.preset.findData("fast-cheap"))
    m._use_preset()
    w.close()
    again = window()                                   # the second opening shows the saved list
    assert again.models.cat.models
    pump(timeout=0.2)
    assert net.paid == [] and {x[0] for x in net.seen} == {"GET"}


def test_measure_speed_covers_the_top_picks_only(net):
    w = window()
    m = w.models
    assert "models, " in m.measure_btn.text() and "$" in m.measure_btn.text()       # the cost, before you press it
    m.measure_btn.click()
    m.measure_btn.click()                                                            # an impatient second press
    assert pump(lambda: not m.testing)
    top = [x.id for _, x in m.picks]
    assert 0 < len(net.paid) <= 5 and set(net.paid) <= set(top)
    assert len(net.paid) == len(set(net.paid)) and "Fastest on your connection" in w.status.text()
    assert "measured on your connection" in catalogue.speed_text(m.cat.get("openrouter:" + net.paid[0]), m.measured)


def test_test_this_model_sends_one_request(net):
    from PySide6.QtWidgets import QPushButton
    w = window()
    m = w.models
    m.toggle(f"openrouter:{QWEN}")
    b = m.detail.findChild(QPushButton, "test")
    assert "$" in b.text()
    b.click()
    assert pump(lambda: not m.testing)
    assert net.paid == [QWEN] and "answered in" in w.status.text()


def test_a_model_that_sees_can_learn_to_be_the_pixel_finder(net, monkeypatch):
    """Greyed out until its own small test has shown how it writes a position."""
    from jester_core import pointing
    from PySide6.QtWidgets import QPushButton
    spots, real = pointing.rules()["pictures"], Net.__call__

    def answer(self, req):
        if req.method != "POST":
            return real(self, req)
        p = spots[len(self.paid) % 3]
        self.paid.append(json.loads(req.content)["model"])
        return httpx.Response(200, json={"model": DEEP, "choices": [{"message": {"content": json.dumps(
            {"x": round(p["x"] * 1000), "y": round(p["y"] * 1000)})}}], "usage": {"prompt_tokens": 900, "completion_tokens": 20, "cost": 0.0001}})

    monkeypatch.setattr(Net, "__call__", answer)
    w = window()
    m = w.models
    m.choose_for("grounder")
    m.toggle(f"openrouter:{DEEP}")

    def press(text):
        return next(b for b in m.detail.findChildren(QPushButton) if b.text().startswith(text))

    assert not press("Use as pixel finder").isEnabled() and "up to $" in press("Test where it points").text()
    press("Test where it points").click()
    assert pump(lambda: not m.testing)
    assert net.paid == [DEEP] * 3 and "3 of 3" in w.status.text(), w.status.text()
    press("Use as pixel finder").click()
    assert slots.now(config.load(), "grounder").model == DEEP
    assert config.load().model_info("openrouter", DEEP).coords == "norm1000"


# ------------------------------------------------------------------ the model shown is the model used

def test_the_window_says_what_the_config_says(net):
    w = window()
    m = w.models
    m.use("planner", f"openrouter:{QWEN}")
    assert doc()["roles"]["planner"][0] == f"openrouter:{QWEN}" and w.told
    now = slots.now(config.load(), "planner")
    assert now.model == QWEN and f"Planner: {now.name}" in slots.line(w.cfg) and "Planner" in m.jobs(now.ref)
    assert slots.current_preset(w.cfg) == "Custom" and m.preset.currentData() == "Custom"
    m.save_mix("Mine")
    assert m.preset.currentData() == "Mine"
    m.preset.setCurrentIndex(m.preset.findData("max-quality"))
    m._use_preset()
    assert slots.current_preset(w.cfg) == "max-quality" and slots.now(w.cfg, "planner").model == "google/gemini-3.8-flash"
    m.preset.setCurrentIndex(m.preset.findData("jester-0.5"))
    assert m.preset.currentText().startswith("Jester 0.5.0 (fast)")
    m._use_preset()
    assert slots.current_preset(w.cfg) == "jester-0.5" and slots.now(w.cfg, "planner").model.startswith("deepseek/deepseek-v4.1-flash")


def test_a_decision_model_can_only_click(net):
    from PySide6.QtWidgets import QPushButton
    w = window()
    m = w.models
    m._pick_tab("decision")
    m.clear_filters()
    m.toggle("openrouter:typesafe/jev-1.14")
    able = {b.text(): b.isEnabled() for b in m.detail.findChildren(QPushButton)}
    assert able["Use as clicker"] and not able["Use as planner"] and not able["Use for everything"]
    m.use("clicker", "openrouter:typesafe/jev-1.14")
    assert slots.now(w.cfg, "clicker").model == "typesafe/jev-1.14"


def test_a_jobs_order_and_settings(net):
    w = window()
    m = w.models
    m.choose_for("planner")
    before = slots.chain(w.cfg, "planner")
    m.order.setCurrentRow(0)
    m._reorder(1)
    assert slots.chain(w.cfg, "planner")[:2] == [before[1], before[0]]
    m._add_fallback("openrouter:big/closed")
    assert slots.chain(w.cfg, "planner")[-1] == "openrouter:big/closed"
    m._save_setting("slots.planner", "thinking", "low")
    assert w.cfg.slots["planner"]["thinking"] == "low"
    m.choose_for("clicker")
    m._save_setting("planner", "chooser_confidence", 0.75)
    assert w.cfg.planner["chooser_confidence"] == 0.75
    m._set_order([])
    assert slots.now(w.cfg, "clicker").name.startswith("the planner (")


def test_choosing_a_voice(net):
    w = window()
    m = w.models
    m.choose_for("tts")
    assert names(w)[0] == "default" and "hexgrad/kokoro" in names(w)
    m.use("tts", "openrouter:hexgrad/kokoro")
    assert slots.chain(w.cfg, "tts") == ["openrouter:hexgrad/kokoro", slots.SYSTEM_VOICE]
    m._save_setting("slots.tts", "voice", "am_puck")
    assert w.cfg.slots["tts"]["voice"] == "am_puck"


# ------------------------------------------------------------------ list, filters, memory, keyboard

def test_blind_models_are_hidden_until_asked_except_in_uncensored(net):
    w = window()
    m = w.models
    blind = "cognitivecomputations/dolphin-mistral-24b-venice-edition"
    assert blind not in names(w) and "2 hidden: can't see the screen" in m.hidden.text()
    m._pick_tab("uncensored")
    assert names(w) == [blind] and not m.chip_btns["sees"].isChecked()
    assert any("no screenshots sent" in b for b in m.badges(m.rows.items[0]))
    m._pick_tab("all")
    assert m.chip_btns["sees"].isChecked()
    m.hidden.linkActivated.emit("show")
    assert blind in names(w)


def test_an_empty_result_names_the_filter_to_remove(net):
    w = window()
    m = w.models
    m.chip_btns["free"].setChecked(True)
    m.chip_btns["smartest"].setChecked(True)
    assert names(w) == [] and m.empty.isVisible() and "Remove" in m.empty_btn.text()
    m.empty_btn.click()
    assert names(w)


def test_the_view_and_favourites_are_remembered(net):
    w = window()
    m = w.models
    m._pick_tab("open")
    m.chip_btns["cheapest"].setChecked(True)
    m.sort.setCurrentIndex(m.sort.findData("name"))
    m.order_btn.setChecked(True)
    m.star(f"openrouter:{QWEN}")
    w.close()
    m2 = window().models
    assert m2.look == catalogue.View("open", frozenset({"sees", "cheapest"}), "", "name", True)
    assert m2.favourites == {f"openrouter:{QWEN}"} and m2.sort.currentData() == "name"


def test_keyboard(net):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = window()
    m = w.models
    m.search.setFocus()
    QTest.keyClicks(m.search, "qwen4")
    QTest.keyClick(m.search, Qt.Key.Key_Down)
    assert names(w) == [QWEN] and m.view.current().id == QWEN
    QTest.keyClick(m.view, Qt.Key.Key_Return)
    assert m.rows.open_ref == f"openrouter:{QWEN}"
    QTest.keyClick(m.view, Qt.Key.Key_F)
    assert m.favourites == {f"openrouter:{QWEN}"}
    QTest.keyClick(m.view, Qt.Key.Key_Escape)
    assert not m.rows.open_ref and w.isVisible()        # Escape closes the details, not the window


def test_500_models_only_draw_what_is_visible(net):
    w = window()
    m = w.models
    m.clear_filters()
    pump(timeout=0.1)
    drawn = []
    real = m.painter.paint
    m.painter.paint = lambda p, o, i: (drawn.append(i.row()), real(p, o, i))
    t = time.perf_counter()
    for _ in range(20):
        m.view.verticalScrollBar().setValue(m.view.verticalScrollBar().value() + 400)
        m.view.viewport().repaint()
    assert len(names(w)) > 480 and len(drawn) < 20 * 30 and time.perf_counter() - t < 3


def test_offline_shows_the_saved_list(net):
    window().close()
    net.up = False
    m = window().models
    assert names(m.window())
    m.refresh()
    assert pump(lambda: not m.refreshing)
    assert names(m.window()) and "not reachable" in m.foot.text()


def test_it_fits_a_small_window(net):
    w = window()
    w.resize(520, 480)
    pump(timeout=0.1)
    assert w.width() == 520 and w.height() == 480 and w.models.view.height() >= 200


def test_adding_a_local_uncensored_model(net):
    w = window()
    m = w.models
    m._pick_tab("uncensored")
    m.add_field.setText("https://huggingface.co/maker/Model-GGUF")
    m._add_uncensored()
    assert "hf.co/maker/Model-GGUF" in names(w) and "ollama pull hf.co/maker/Model-GGUF" in w.status.text()


# ------------------------------------------------------------------ providers

def test_a_first_key_is_checked_saved_and_ready(net):
    w = window(key="")
    p = w.providers
    assert w.pages.currentIndex() == 1 and p.editing == "openrouter"
    p.field.setText(KEY)
    p.save_key()
    assert pump(lambda: not p.busy and not w.models.refreshing and w.models.cat.models)
    assert net.store[("jester", "OPENROUTER_API_KEY")] == KEY and w.told
    assert w.pages.currentIndex() == 0 and slots.now(w.cfg, "planner").model == DEEP
    assert {h for h, _ in net.auth} == {"openrouter.ai"} and net.paid == []


def test_a_second_key_leaves_the_first(net):
    w = window()
    p = w.providers
    p.edit("groq")
    p.field.setText(GROQ)
    p.save_key()
    assert pump(lambda: not p.busy)
    assert net.store == {("jester", "OPENROUTER_API_KEY"): KEY, ("jester", "GROQ_API_KEY"): GROQ}
    assert all((h == "api.groq.com") == (GROQ in a) for h, a in net.auth)


def test_a_key_for_someone_else_is_asked_about_before_it_goes_anywhere(net):
    w = window()
    p, before = w.providers, len(net.seen)
    p.edit("openai")
    p.field.setText(GROQ)
    p.save_key()
    pump(timeout=0.1)
    assert p._ask == ("openai", "groq") and len(net.seen) == before and ("jester", "GROQ_API_KEY") not in net.store
    p._confirmed("groq")
    assert pump(lambda: not p.busy)
    assert net.store[("jester", "GROQ_API_KEY")] == GROQ and "api.openai.com" not in {h for _, h, _ in net.seen}


def test_a_refused_key_is_not_saved_over_a_good_one(net):
    w = window()
    net.refuse = True
    w.providers.edit("openrouter")
    w.providers.field.setText("sk-or-v1-" + "9" * 30)
    w.providers.save_key()
    assert pump(lambda: not w.providers.busy)
    assert net.store[("jester", "OPENROUTER_API_KEY")] == KEY and "wasn't saved" in w.status.text()


def test_signing_in_with_openrouter_saves_the_key_it_gives(net, monkeypatch):
    from jester_core import sign_in
    monkeypatch.setattr(sign_in, "openrouter", lambda browse, cancel: browse("https://openrouter.ai/auth?x") or KEY)
    w = window(key="")
    p, opened = w.providers, []
    p.open_url = lambda url: opened.append(url) or True
    button(p.provider_rows["openrouter"], "Sign in").click()
    assert pump(lambda: not p.busy and p.waiting is None and ("jester", "OPENROUTER_API_KEY") in net.store)
    assert opened == ["https://openrouter.ai/auth?x"] and net.store[("jester", "OPENROUTER_API_KEY")] == KEY
    assert pump(lambda: slots.now(w.cfg, "planner").ref.startswith("openrouter:")) and not net.paid
    assert button(p.provider_rows["openrouter"], "Sign in") is None and button(p.provider_rows["openrouter"], "Replace")


def test_the_chatgpt_plan_from_sign_in_to_sign_out(net, monkeypatch):
    from jester_core import sign_in
    me = sign_in.Account("me@example.com", True)
    state = {"me": None, "out": 0}
    monkeypatch.setattr(sign_in, "account", lambda: state["me"])
    monkeypatch.setattr(sign_in, "held", lambda: "tok-123456" if state["me"] else None)
    monkeypatch.setattr(sign_in, "token", lambda client=None: "tok-123456")
    monkeypatch.setattr(sign_in, "chatgpt", lambda browse, cancel, another=False: state.update(me=me) or me)
    monkeypatch.setattr(sign_in, "sign_out", lambda: state.update(me=None, out=state["out"] + 1) or False)
    monkeypatch.setattr("jester_core.providers.responses.models", lambda c, url, token: [{"id": "gpt-x", "name": "GPT X"}])
    w = window(key="")
    p = w.providers
    w._open_guide()
    p.guide.choice.setCurrentIndex(p.guide.choice.findData("subscription"))
    p.guide.next.click()
    assert "OpenAI then gets what you ask" in w.status.text()
    from PySide6.QtWidgets import QDialog
    assert pump(lambda: any(d.isVisible() for d in p.findChildren(QDialog)))       # everything with ChatGPT? Not now: only what it can do best
    next(d for d in p.findChildren(QDialog) if d.isVisible()).reject()
    assert pump(lambda: "using your ChatGPT plan" in w.status.text())
    assert slots.now(w.cfg, "planner").ref == "chatgpt:gpt-x" and "chatgpt.com/settings/usage" in w.status.text()
    row = p.provider_rows["chatgpt"]
    assert button(row, "Manage usage") and button(row, "Test") and button(row, "Sign out") and button(row, "Add key") is None
    p.do_remove("chatgpt", {})
    assert pump(lambda: not p.busy)
    assert state["out"] == 1 and "didn't confirm" in w.status.text() and button(p.provider_rows["chatgpt"], "Continue with ChatGPT")
    assert not net.paid


@pytest.fixture
def plan(net, monkeypatch):
    """Signed in with ChatGPT; what OpenAI then says about its models is up to the test."""
    from jester_core import sign_in
    from jester_core.providers.responses import NoList
    state = {"me": None, "why": "OpenAI refused it for this account (403).", "asked": 0}
    me = sign_in.Account("me@example.com", True)
    monkeypatch.setattr(sign_in, "account", lambda: state["me"])
    monkeypatch.setattr(sign_in, "held", lambda: "tok-123456" if state["me"] else None)
    monkeypatch.setattr(sign_in, "token", lambda client=None: "tok-123456")
    monkeypatch.setattr(sign_in, "chatgpt", lambda browse, cancel, another=False: state.update(me=me) or me)

    def models(c, url, token):
        state["asked"] += 1
        if state["why"]:
            raise NoList(state["why"])
        return [{"id": "gpt-x", "name": "GPT X"}]
    monkeypatch.setattr("jester_core.providers.responses.models", models)
    return state


def test_no_chatgpt_models_says_why_and_one_click_tries_again(net, plan):
    from PySide6.QtWidgets import QDialog
    w = window()
    w.show_page(1)
    w.providers.sign_in("chatgpt")
    assert pump(lambda: "no ChatGPT models to choose from" in w.status.text())
    assert "refused it for this account (403)" in w.status.text() and "jester:chatgpt-models" in w.status.text()
    assert slots.now(w.cfg, "planner").ref.startswith("openrouter:") and w.pages.currentIndex() == 1
    plan["why"] = ""
    w._link("jester:chatgpt-models")
    assert pump(lambda: any(d.isVisible() for d in w.providers.findChildren(QDialog)))
    d = next(d for d in w.providers.findChildren(QDialog) if d.isVisible())
    assert d.picked()[0] == "chatgpt:gpt-x" and d.go.isEnabled() and d.again.isHidden()
    d.reject()
    plan["why"] = "Your ChatGPT plan's limit is reached (429)."         # the models from before stay, and it is said
    w._link("jester:chatgpt-models")
    assert pump(lambda: "from last time" in w.status.text() and "limit is reached (429)" in w.status.text())
    assert "chatgpt:gpt-x" in {m.ref for m in w.models.cat.models}
    assert not net.paid


def test_testing_chatgpt_puts_its_models_in_the_list(net, plan):
    w = window()
    w.providers.sign_in("chatgpt")
    assert pump(lambda: "no ChatGPT models" in w.status.text() and not w.providers.busy)
    plan["why"] = ""
    button(w.providers.provider_rows["chatgpt"], "Test").click()
    assert pump(lambda: "1 model." in w.status.text()) and "Use for everything" in w.status.text()
    assert "chatgpt:gpt-x" in {m.ref for m in w.models.cat.models} and not net.paid


def test_use_for_everything_asks_for_the_models_itself(net, plan):
    w = window()
    w.providers.sign_in("chatgpt")
    assert pump(lambda: "no ChatGPT models" in w.status.text() and not w.providers.busy)
    d = w.providers.for_everything("chatgpt")
    assert d.asking and not d.go.isEnabled() and "Asking ChatGPT" in d.rows["plan"][1].text()
    assert pump(lambda: not d.asking)
    assert "refused it for this account (403)" in d.rows["plan"][1].text() and not d.go.isEnabled()
    assert "403" not in d.rows["see"][1].text() and not d.again.isHidden()          # the reason stands there once
    plan["why"] = ""
    d.again.click()
    assert pump(lambda: d.go.isEnabled())
    assert d.picked()[0] == "chatgpt:gpt-x" and d.again.isHidden() and "GPT X" in d.rows["see"][1].text()
    assert "chatgpt:gpt-x" in {m.ref for m in w.models.cat.models}
    d.accept()
    assert pump(lambda: slots.now(w.cfg, "planner").ref == "chatgpt:gpt-x") and not net.paid


def test_signed_in_without_models_asks_when_settings_open(net, plan):
    w = window()
    w.providers.sign_in("chatgpt")
    assert pump(lambda: "no ChatGPT models" in w.status.text())
    plan["why"], before = "", plan["asked"]
    again = window()
    assert pump(lambda: plan["asked"] > before and "chatgpt:gpt-x" in {m.ref for m in again.models.cat.models})


def test_a_sign_in_can_be_stopped(net, monkeypatch):
    from jester_core import sign_in

    def wait(browse, cancel, another=False):
        browse("https://auth.openai.com/x")
        assert cancel.wait(5)
        raise sign_in.Stopped("Stopped. Nothing was changed.")
    monkeypatch.setattr(sign_in, "chatgpt", wait)
    w = window(key="")
    p = w.providers
    p.open_url = lambda url: False
    p.sign_in("chatgpt")
    assert pump(lambda: "couldn't be opened" in w.status.text())
    button(p.provider_rows["chatgpt"], "Copy the page's address").click()
    from PySide6.QtWidgets import QApplication
    assert QApplication.clipboard().text() == "https://auth.openai.com/x"
    button(p.provider_rows["chatgpt"], "Stop").click()
    assert pump(lambda: not p.busy) and "Nothing was changed" in w.status.text() and p.waiting is None


def test_no_credits_means_free_models(net):
    net.credits = False
    w = window(key="")
    window_picks = catalogue.refresh(config.load())      # the list is on screen before the key is pasted
    w.models._refreshed(window_picks)
    w.providers.field.setText(KEY)
    w.providers.save_key()
    assert pump(lambda: not w.providers.busy and not w.models.refreshing)
    assert slots.now(w.cfg, "planner").model.endswith(":free") and slots.now(w.cfg, "clicker").model.endswith(":free")
    assert "no credits" in w.status.text()


def test_removing_a_key_asks_what_takes_over(net):
    from jester_desktop.providers_page import RemoveDialog
    slots.choose(config.load(), "clicker", "openrouter:liquid/d1.3")
    w = window()
    keys.save(w.cfg, "groq", GROQ)
    w.models._refreshed(catalogue.refresh(w.cfg))
    d = RemoveDialog(w.providers, keys.row(w.cfg, "openrouter"), catalogue.cached())
    assert {"clicker", "planner", "stt"} <= set(d.combos)
    planner = d.combos["planner"]
    planner.setCurrentIndex(planner.findData("groq:groq-chat"))
    w.providers.do_remove("openrouter", d.choice())
    assert ("jester", "OPENROUTER_API_KEY") not in net.store and net.store[("jester", "GROQ_API_KEY")] == GROQ
    assert slots.now(w.cfg, "planner").ref == "groq:groq-chat"


def test_your_own_provider_comes_and_goes(net):
    w = window()
    p = w.providers
    p.edit("+")
    p.c_name.setText("Lab")
    p.c_url.setText("http://example.com/v1")
    p.add_custom()
    assert "https" in w.status.text() and "custom-lab" not in w.cfg.providers
    p.c_url.setText("https://example.com/v1")
    p.add_custom()
    assert "custom-lab" in w.cfg.providers
    w.models.use("planner", "custom-lab:m1")
    p.do_remove("custom-lab", {})
    assert "custom-lab" not in w.cfg.providers and slots.now(w.cfg, "planner").model == DEEP


def test_without_a_keychain_you_choose_to_keep_it_in_a_file(net, monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)
    w = window(key="")
    w.providers.field.setText(KEY)
    w.providers.save_key()
    assert pump(lambda: not w.providers.busy)
    env = config.default_path().parent / ".env"
    assert not env.exists() and "jester:save-file" in w.status.text()
    w._link("jester:save-file")
    assert KEY in env.read_text() and "readable only by your account" in w.status.text()


@pytest.mark.parametrize("which", ["settings", "tools"])
def test_nothing_flashes_up_as_a_window_of_its_own_while_it_is_built(which, net):
    """A part that is shown before it has a parent is a window for a moment. On Windows Settings opened 94 of them."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    from jester_desktop.app import ensure_qapp

    qapp, seen = ensure_qapp(), []

    class Watch(QObject):
        def eventFilter(self, o, e):  # noqa: N802
            if e.type() == QEvent.Type.Show and isinstance(o, QWidget) and o.isWindow():
                seen.append(f"{type(o).__name__} {o.objectName()}")
            return False

    watch, kit = Watch(), None
    qapp.installEventFilter(watch)
    try:
        if which == "settings":
            from jester_desktop.setup_window import SetupWindow
            w = SetupWindow()
        else:
            from jester_core.tools.kit import Kit
            from jester_desktop.tools_window import ToolsWindow
            kit = Kit(config.load())
            w = ToolsWindow(config.load, lambda: kit, lambda: None)
            w.refresh()
        w.show()
        for _ in range(5):
            qapp.processEvents()
        if which == "settings":
            for i in range(w.pages.count() - 1):
                w.show_page(i)
                qapp.processEvents()
    finally:
        qapp.removeEventFilter(watch)
        w.close()
        if kit is not None:
            kit.close()
    assert seen == [f"{type(w).__name__} {w.objectName()}"]


def test_first_run_setup_choices_and_measurement_boundaries(net, monkeypatch):
    from jester_desktop import capacity
    w = window(key="")
    g = w.providers.guide
    assert g.body.isVisible()
    monkeypatch.setattr(capacity, "processor", lambda: "Intel Pentium")
    monkeypatch.setattr(capacity, "logical_processors", lambda: 4)
    monkeypatch.setattr(capacity, "memory", lambda: (8 * capacity.GIB, 3 * capacity.GIB))
    g.suggest.click()
    assert "Economy" in g.reason.text() and g.choice.currentData() == "free"
    g.next.click()
    assert w.pages.currentIndex() == 0 and w.models.slot == "planner"
    assert "free" in w.models.look.chips
    w._open_guide()
    g.choice.setCurrentIndex(g.choice.findData("subscription"))
    assert g.next.text() == "Continue with ChatGPT" and "Claude Pro and Max can't" in g.detail.text() and "cookie" in g.detail.text()
    g.choice.setCurrentIndex(g.choice.findData("server"))
    g.next.click()
    assert w.providers.editing == "+" and w.providers.c_key.text() == ""
    g.choice.setCurrentIndex(g.choice.findData("key"))
    g.next.click()
    assert not w.told and not net.paid
    w.close()


def test_guide_local_recommendation_and_remote_endpoint(net, monkeypatch):
    from jester_desktop import capacity
    w = window()
    w._open_guide()
    g = w.providers.guide
    monkeypatch.setattr(capacity, "processor", lambda: "Modern")
    monkeypatch.setattr(capacity, "logical_processors", lambda: 12)
    monkeypatch.setattr(capacity, "memory", lambda: (32 * capacity.GIB, 24 * capacity.GIB))
    g.suggest.click()
    assert g.choice.currentData() == "local" and g.check.isVisible()
    g.next.click()
    assert w.models.look.tab == "local" and w.models.slot == "planner"
    w._open_guide()
    w.cfg.providers["ollama"]["base_url"] = "https://remote.example/v1"
    g.update_choice()
    assert not g.next.isEnabled() and not g.check.isVisible()
    assert not w.told and not net.paid
    w.close()


def test_opt_in_local_install_and_separate_use(net, monkeypatch):
    from jester_desktop import capacity, local_install
    monkeypatch.setattr(capacity, "processor", lambda: "Modern")
    monkeypatch.setattr(capacity, "logical_processors", lambda: 4)
    monkeypatch.setattr(capacity, "memory", lambda: (8 * capacity.GIB, 5 * capacity.GIB))
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    seen = []

    def verify(cfg, model, cancel, report):
        seen.append(model)
        report("Checking…")
        return .72

    monkeypatch.setattr(local_install, "install", verify)
    w = window(key="")
    g = w.providers.guide
    g.choice.setCurrentIndex(g.choice.findData("local"))
    assert g.download.isVisible() and not seen and not g.use_model.isVisible()
    g.download.click()
    assert pump(lambda: g.use_model.isVisible())
    assert seen == [local_install.SMALL] and not w.told and not net.paid
    assert "0.72 s" in g.progress.text()
    g.use_model.click()
    assert w.cfg.roles["planner"] == ["ollama:qwen3:1.7b"] and w.told
    assert not slots.chain(w.cfg, "grounder") and not slots.chain(w.cfg, "clicker")
    w.close()


def test_a_larger_model_that_sees_is_yours_to_pick(net, monkeypatch):
    from jester_desktop import capacity, local_install
    monkeypatch.setattr(capacity, "processor", lambda: "Modern")
    monkeypatch.setattr(capacity, "logical_processors", lambda: 16)
    monkeypatch.setattr(capacity, "memory", lambda: (32 * capacity.GIB, 20 * capacity.GIB))
    monkeypatch.setattr(capacity, "battery_percent", lambda: None)
    seen = []
    monkeypatch.setattr(local_install, "install", lambda cfg, model, cancel, report: seen.append(model) or 1.5)
    w = window(key="")
    g = w.providers.guide
    g.choice.setCurrentIndex(g.choice.findData("local"))
    assert [g.size.itemData(i) for i in range(g.size.count())] == [local_install.LARGE, local_install.SMALL, local_install.SEES_4B, local_install.SEES_8B]
    g.size.setCurrentIndex(3)
    assert "picture of the screen" in g.progress.text() and "6.20 GB" in g.progress.text()
    g.download.click()
    assert pump(lambda: g.use_model.isVisible()) and seen == [local_install.SEES_8B]
    g.use_model.click()
    assert w.cfg.roles["planner"] == w.cfg.roles["grounder"] == ["ollama:qwen3-vl:8b-instruct"]
    assert w.cfg.model_info("ollama", "qwen3-vl:8b-instruct").vision and w.cfg.model_info("ollama", "qwen3-vl:8b-instruct").coords == "norm1000"
    w.close()


def test_cancel_local_setup_has_no_late_apply(net, monkeypatch):
    from jester_desktop import local_install
    monkeypatch.setattr(local_install, "choices", lambda cfg: [local_install.SMALL])

    def verify(cfg, model, cancel, report):
        cancel.wait(5)
        return 1.0

    monkeypatch.setattr(local_install, "install", verify)
    w = window(key="")
    g = w.providers.guide
    g.choice.setCurrentIndex(g.choice.findData("local"))
    g.download.click()
    assert g.download.text() == "Stop setup"
    g.download.click()
    assert pump(lambda: g.cancel is None)
    assert not g.use_model.isVisible() and not w.told and not net.paid
    w.close()
