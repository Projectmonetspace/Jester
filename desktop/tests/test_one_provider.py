"""“Use ChatGPT for all supported features” on the Providers page."""
import pytest

from jester_core import catalogue, config, keys, one, slots, voice
from jester_desktop import one_provider
from jester_desktop.app import ensure_qapp

CAT = catalogue.Catalogue([catalogue.Model("chatgpt", "gpt-big", "GPT Big", vision=True, json=True), catalogue.Model("chatgpt", "gpt-small", "GPT Small", vision=True),
                           catalogue.Model("openrouter", "a/b", "AB", vision=True)], 9e9)


@pytest.fixture
def w(tmp_path, monkeypatch):
    app = ensure_qapp()
    from jester_desktop.setup_window import SetupWindow
    f = tmp_path / "config.toml"
    f.write_text('[roles]\nplanner = ["openrouter:a/b"]\nstt = ["openrouter:openai/whisper-large-v3-turbo"]\n')
    monkeypatch.setenv("JESTER_CONFIG", str(f))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k" * 20)
    monkeypatch.setattr(one, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(catalogue, "cached", lambda: CAT)
    monkeypatch.setattr(catalogue, "cache_path", lambda: tmp_path / "cache.json")
    monkeypatch.setattr(catalogue, "refresh", lambda cfg, client=None: CAT)
    monkeypatch.setattr(slots, "reachable", lambda cfg, ref: cfg.allows(ref.split(":", 1)[0]) and ref.split(":", 1)[0] in ("chatgpt", "openrouter", "system"))
    w = SetupWindow(config.load(f))
    yield w
    w.close()
    app.processEvents()


def words(d):
    return {j: b.text() for j, (a, b) in d.rows.items()}


def test_it_says_everything_before_it_changes_anything(w):
    before = w.cfg.roles["planner"]
    d = w.providers.for_everything("chatgpt")
    said = words(d)
    assert "doesn't include speech" in said["hear"] and "GPT Big" in said["see"] and "GPT Big" in said["research"]
    assert "stays on this computer" in d.cost.text() and "plan's limits" in d.cost.text()
    assert not any("OpenRouter" in d.hear.itemText(i) or "Gemini" in d.hear.itemText(i) for i in range(d.hear.count()))
    d.model.setCurrentIndex(d.model.findData("chatgpt:gpt-small"))
    assert "GPT Small" in words(d)["see"]
    d.reject()
    assert w.cfg.roles["planner"] == before and not one.active(w.cfg)


def test_then_only_that_company_gets_anything_and_you_can_go_back(w):
    from jester_desktop.settings_page import where_it_goes
    d = w.providers.for_everything("chatgpt")
    d.hear.setCurrentIndex(d.hear.findData(""))
    d.accept()
    assert one.active(w.cfg) == "chatgpt" and w.cfg.chain("planner")[0] == ("chatgpt", "gpt-big")
    assert not w.providers.everything.isHidden() and "uses no other AI provider" in w.providers.everything.text.text()
    who = dict(where_it_goes(w.cfg))
    assert who["Your task, and the words on your screen"] == "ChatGPT plan" and who["What you say"] == "stays on this computer"
    assert who["If that company can't answer"].startswith("nobody else") and "plan's limits" in who["What it may cost"] and "OpenRouter" not in str(who)
    w.providers.everything.go_back()
    assert w.cfg.roles["planner"] == ["openrouter:a/b"] and w.providers.everything.isHidden()


def test_signing_in_offers_it_and_no_changes_nothing(w, monkeypatch):
    asked = []
    monkeypatch.setattr(one_provider, "offer", lambda page, pid, done=None: asked.append(pid) or one_provider.OneDialog(page.cfg(), pid, CAT, page))
    monkeypatch.setattr(w.models, "refresh", lambda then=None: then and then())
    w._key_added("chatgpt", keys.Check(True, ""))
    assert asked == ["chatgpt"] and w.cfg.roles["planner"] == ["openrouter:a/b"]


def test_speech_for_this_computer_is_fetched_first(w, monkeypatch):
    from jester_core import wake
    monkeypatch.setattr(wake, "lib_path", lambda: "x")
    here = []
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "d" if here else None)
    monkeypatch.setattr(wake, "fetch_model", lambda lang="en", **k: here.append(lang))
    monkeypatch.setattr(w.providers, "in_background", lambda fn, done: done(fn()))
    d = w.providers.for_everything("chatgpt")
    assert d.hear.currentData() == voice.DICTATION and "40 MB" in d.hear.currentText()
    d.accept()
    assert here == ["early"] and w.cfg.roles["stt"] == [voice.DICTATION]


def test_if_it_cant_be_fetched_voice_is_off_and_nothing_goes_elsewhere(w, monkeypatch):
    from jester_core import wake
    monkeypatch.setattr(wake, "lib_path", lambda: "x")
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": None)

    def no(lang="en", **k):
        raise wake.WakeUnavailable("no network")
    monkeypatch.setattr(wake, "fetch_model", no)
    monkeypatch.setattr(w.providers, "in_background", lambda fn, done: done(fn()))
    w.providers.for_everything("chatgpt").accept()
    assert w.cfg.roles["stt"] == [] and one.active(w.cfg) == "chatgpt" and "voice is off" in w.status.text()
