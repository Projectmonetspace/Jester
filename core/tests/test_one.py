"""One provider for everything: nothing is sent to any other, whatever the lists say (core/jester_core/one.py)."""
import json

import pytest

from jester_core import catalogue, config, one, slots, spec, voice, wake
from jester_core.providers.base import AuthError, Message
from jester_core.providers.router import AllProvidersFailed, Router, build_provider

CAT = catalogue.Catalogue([
    catalogue.Model("chatgpt", "gpt-big", "GPT Big", vision=True, json=True), catalogue.Model("chatgpt", "gpt-small", "GPT Small", vision=True, json=True),
    catalogue.Model("openai", "gpt-new", "GPT New", vision=True, created=5), catalogue.Model("openai", "gpt-realtime", "R", vision=True, created=9),
    catalogue.Model("openai", "whisper-1", "Whisper", kind="stt"), catalogue.Model("deepseek", "deepseek-chat", "Chat"),
    catalogue.Model("gemini", "gemini-3.8-flash", "Flash", vision=True, free=True)], 1.0)
KEYS = ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("JESTER_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(one, "config_dir", lambda: tmp_path)
    for k in KEYS:
        monkeypatch.setenv(k, "k" * 20)
    from jester_core import sign_in
    monkeypatch.setattr(slots, "get_secret", lambda env: "x")
    monkeypatch.setattr(voice, "local_available", lambda: False)
    monkeypatch.setattr(catalogue, "cached", lambda: CAT)
    monkeypatch.setattr(catalogue, "cache_path", lambda: tmp_path / "cache.json")
    assert sign_in
    f = tmp_path / "config.toml"
    f.write_text('# mine\n[roles]\nplanner = ["openrouter:a/b", "gemini:@free-flash"]\nstt = ["groq:whisper-large-v3-turbo"]\n\n'
                 '[browser]\nresearch_model = "openrouter:a/b"\n\n[safety]\nother_company = "always"\n')
    return lambda: config.load(f)


def test_a_chatgpt_plan_does_the_words_and_pictures_and_says_what_it_cant(cfg):
    got = {p.job: p for p in one.parts(cfg(), "chatgpt", CAT)}
    assert all(got[j].ref == "chatgpt:gpt-big" and not got[j].why for j in ("plan", "see", "research", "coordinate", "helpers"))
    assert got["point"].ref == "" and "Test where it points" in got["point"].why
    assert "doesn't include speech" in got["hear"].why and not any(r.startswith(("gemini", "groq", "openrouter", "openai")) for r, _ in got["hear"].others)
    assert got["speak"].ref == slots.SYSTEM_VOICE and got["realtime"].ref == ""
    assert "credits" in one.charges(cfg(), "chatgpt")


def test_then_nothing_goes_to_anyone_else(cfg):
    c = cfg()
    assert one.use(c, "chatgpt", CAT, hear="")
    c = cfg()
    assert one.active(c) == "chatgpt" and c.chain("planner") == [("chatgpt", "gpt-big"), ("chatgpt", "gpt-small")]
    assert c.roles["stt"] == [] and not c.browser["research_model"] and c.chain("chooser") == []
    with pytest.raises(voice.VoiceSetupError):
        voice.make_transcriber(c)
    # Not even when a list, a profile or a request names another one.
    c.roles["planner"] = ["openrouter:a/b", "gemini:x"]
    c.safety["other_company"] = "always"
    r = Router(c)
    r.may_leave = lambda a, b: True
    with pytest.raises(AllProvidersFailed):
        r.complete("planner", [Message("user", "hi")])
    for pid in ("openrouter", "gemini", "deepseek", "groq", "openai"):
        with pytest.raises(AuthError, match="one provider for everything"):
            build_provider(c, pid)
    c.roles["stt"] = ["groq:whisper-large-v3-turbo"]
    assert voice.clouds(c) == []
    with pytest.raises(ValueError):
        slots.choose(c, "planner", "gemini:gemini-3.8-flash")
    assert {m.provider for m in slots.offers(c, "planner", CAT)} == {"chatgpt"}


def test_a_profile_or_the_default_voice_cant_bring_another_one_back(cfg, tmp_path):
    (tmp_path / "config.toml").write_text('profile = "jester-0.5"\n[safety]\nonly_company = "gemini"\n[voice]\nengine = "groq"\n')
    c = cfg()
    assert {p for r in c.roles.values() for p, _ in map(config.split_ref, r)} <= {"gemini", "ollama"}
    assert voice.engine_for(c) == "gemini"                       # groq was set by hand
    (tmp_path / "config.toml").write_text('[safety]\nonly_company = "chatgpt"\n[voice]\nengine = "gemini"\ncloud_model = "gemini:x"\n')
    assert voice.engine_for(cfg()) == "" and voice.clouds(cfg()) == []


def test_ollama_on_another_computer_is_not_this_computer(cfg, tmp_path):
    c = cfg()
    c.safety["only_company"] = "chatgpt"
    assert c.allows("ollama")
    c.providers["ollama"]["base_url"] = "http://192.168.1.9:11434/v1"
    assert not c.allows("ollama")


def test_going_back_puts_your_lists_back(cfg, tmp_path):
    before = (tmp_path / "config.toml").read_text()
    one.use(cfg(), "openai", CAT)
    c = cfg()
    assert c.chain("planner") == [("openai", "gpt-new")] and c.roles["stt"] == ["openai:whisper-1"]
    one.use(c, "gemini", CAT)                                   # another one: what you first had stays kept
    assert {p for p, _ in cfg().chain("planner")} == {"gemini"}
    one.back(cfg())
    c = cfg()
    assert c.roles["planner"] == ["openrouter:a/b", "gemini:@free-flash"] and c.roles["stt"] == ["groq:whisper-large-v3-turbo"]
    assert c.browser["research_model"] == "openrouter:a/b" and one.active(c) == "" and "# mine" in before and "# mine" in (tmp_path / "config.toml").read_text()
    one.use(c, "openai", CAT)
    one.back(cfg(), keep=True)
    assert cfg().chain("planner") == [("openai", "gpt-new")] and one.active(cfg()) == ""


def test_a_provider_without_pictures_says_so(cfg):
    got = {p.job: p for p in one.parts(cfg(), "deepseek", CAT)}
    assert got["plan"].ref == "deepseek:deepseek-chat" and "not a picture" in got["see"].why


def test_your_speech_doesnt_go_to_the_next_company_by_itself(cfg):
    c = cfg()
    c.roles["stt"] = ["groq:whisper-large-v3-turbo", "openai:whisper-1", "local:base"]
    c.safety["other_company"] = "ask"
    assert voice.clouds(c) == ["Groq"]
    c.safety["other_company"] = "always"
    assert voice.clouds(c) == ["Groq", "OpenAI"]


CASES = spec.load_json("fixtures/only_company.json")["cases"]


@pytest.mark.parametrize("c", CASES, ids=[c["name"] for c in CASES])
def test_the_same_as_on_the_phone(c, tmp_path):
    where = {"one": "https://one.example/v1", "two": "https://two.example/v1", "near": "http://127.0.0.1:9/v1", "lan": "http://192.168.1.9:9/v1"}
    f = tmp_path / "c.toml"
    f.write_text(f'[roles]\nplanner = {json.dumps(c["planner"])}\nstt = {json.dumps(c["stt"])}\n[safety]\nonly_company = "{c["only"]}"\n' + "".join(
        f'[providers.{p}]\nbase_url = "{u}"\n[[providers.{p}.models]]\nid = "a"\nvision = false\n[[providers.{p}.models]]\nid = "b"\nvision = true\n' for p, u in where.items()))
    cfg = config.load(f)
    assert (cfg.roles["planner"], cfg.roles.get("stt") or [], [p for p in where if cfg.allows(p)]) == (c["left"], c["left_stt"], c["allowed"] if c["only"] != "lan" else ["near", "lan"])


class Engine:
    def __init__(self):
        self.said = ["open", "open the door", "open the door please"]

    def dictation(self):
        return self

    def more(self, rec, pcm):
        return (self.said.pop(0), False) if len(self.said) > 1 else (self.said[0], False)

    def rest(self, rec):
        return "open the door please"

    def free(self, rec):
        self.freed = True


def test_english_on_this_computer(cfg, monkeypatch):
    e, live = Engine(), []
    got = voice.LocalDictation(e).transcribe(b"\0" * 8000 * 3, partial=live.append)
    assert got.text == "open the door please" and live[0] == "open" and e.freed
    c = cfg()
    c.roles["stt"] = [voice.DICTATION]
    monkeypatch.setattr(wake, "lib_path", lambda: None)
    assert not slots.reachable(c, voice.DICTATION)
    monkeypatch.setattr(wake, "lib_path", lambda: "x")
    monkeypatch.setattr(wake, "model_dir", lambda lang="en": "y")
    assert slots.reachable(c, voice.DICTATION) and voice.clouds(c) == [] and json.dumps(slots.display(voice.DICTATION))
