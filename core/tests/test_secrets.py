import logging

from jester_core import secrets


def test_env_then_dotenv(monkeypatch, tmp_path, no_keyring):
    (tmp_path / ".env").write_text("GROQ_API_KEY=gsk_fromdotenv123456\n# comment\nOTHER='quoted value'\n")
    assert secrets.get_secret("GROQ_API_KEY") == "gsk_fromdotenv123456"
    assert secrets.secret_source("GROQ_API_KEY").endswith(".env")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fromenv1234567")
    assert secrets.get_secret("GROQ_API_KEY") == "gsk_fromenv1234567"
    assert secrets.secret_source("GROQ_API_KEY") == "environment"
    assert secrets.get_secret("MISSING_KEY") is None


def test_redact_known_and_shaped_keys(no_keyring):
    secrets.register("my-custom-secret-value")
    text = ("token my-custom-secret-value, sk-proj-abcdefghijklmnopqrstuv, gsk_abcdefghijklmnopqrstu, "
            "AIzaSyA1234567890abcdefghijklmnopqrstu, Authorization: Bearer abc.def.ghi, url?key=hello123456")
    out = secrets.redact(text)
    for s in ["my-custom-secret-value", "sk-proj-abcdef", "gsk_abcdef", "AIzaSyA123", "abc.def.ghi", "hello123456"]:
        assert s not in out
    assert "Bearer ***" in out


def test_log_records_are_redacted(caplog, no_keyring):
    secrets.register("supersecretvalue99")
    logger = logging.getLogger("jester.test")
    logger.addFilter(secrets.RedactingFilter())
    with caplog.at_level(logging.INFO, logger="jester.test"):
        logger.info("calling with %s", "supersecretvalue99")
    assert "supersecretvalue99" not in caplog.text and "***" in caplog.text
