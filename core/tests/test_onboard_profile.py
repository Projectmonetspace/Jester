"""Mode (profile) choice in config.toml: saving it, and moving v0.1's untouched default to today's."""
from jester_core import config as jconfig
from jester_core import onboard

V01 = '''# Jester configuration. Keys are never stored here.

# fast-cheap (default): DeepSeek V4.1 Flash on OpenRouter plans and picks elements, Qwen4 grounds pixels.
# local-free: Ollama only (qwen4:35b-a3b), $0.  max-quality: Gemini 3.8 Flash plans, ~10x the cost.
profile = "fast-cheap"

[limits]
max_steps = 40

[roles]
planner = ["openrouter:deepseek/deepseek-v4.1-flash-1214"]
'''


def test_old_default_moves_to_instant_once(tmp_path):
    p = tmp_path / "config.toml"
    p.write_bytes(V01.replace("\n", "\r\n").encode())   # a Windows file, byte for byte
    assert onboard.upgrade_old_default(p)
    cfg = jconfig.load(p)
    assert cfg.profile == "instant" == jconfig.DEFAULT_PROFILE
    assert cfg.roles["planner"][0] == "openrouter:deepseek/deepseek-v4.1-flash-1214"  # the model pick stays
    assert not cfg.chain("chooser")                                                   # one model does every step
    assert not onboard.upgrade_old_default(p)


def test_a_chosen_profile_is_left_alone(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('profile = "fast-cheap"\n', encoding="utf-8")   # written by hand
    assert not onboard.upgrade_old_default(p)
    assert jconfig.load(p).profile == "fast-cheap"
    assert not onboard.upgrade_old_default(tmp_path / "missing.toml")


def test_save_profile_keeps_everything_else(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(V01, encoding="utf-8")
    onboard.save_profile("max-quality", p)
    text = p.read_text(encoding="utf-8")
    assert 'profile = "max-quality"' in text and "max_steps = 40" in text and "# local-free" in text
    q = tmp_path / "new.toml"
    onboard.save_profile("instant-free", q)
    assert jconfig.load(q).profile == "instant-free"
    r = tmp_path / "tables.toml"
    r.write_text("[limits]\nmax_steps = 9\n", encoding="utf-8")
    onboard.save_profile("fast-cheap", r)
    cfg = jconfig.load(r)
    assert cfg.profile == "fast-cheap" and cfg.limits["max_steps"] == 9
    try:
        onboard.save_profile("nope", r)
    except ValueError:
        pass
    else:
        raise AssertionError("unknown profile accepted")
