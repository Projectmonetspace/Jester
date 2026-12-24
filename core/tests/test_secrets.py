import logging

import pytest
from jester_core import chooser, secrets
from jester_core.datatypes import Element, Observation
from jester_core.grounding import som
from jester_core.safety.gate import RiskGate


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


PEM = "-----BEGIN OPENSSH PRIVATE KEY-----\nQyNTUxOQAAACB\nZZtopSecretLine\n-----END OPENSSH PRIVATE KEY-----"


@pytest.mark.parametrize("line,secret", [
    ("$ export DB_PASSWORD=hunter2", "hunter2"),
    ("$ API_TOKEN='two words' ./run", "two words"),
    ("aws_secret_access_key = wJalrXUtnFEMI/K7MDENG+bPxRfiCY", "wJalr"),
    ('  "client_secret": "abc123",', "abc123"),
    ("db:\n  password: correct horse battery", "horse"),
    ("Password for alex: swordfish", "swordfish"),
    ("$ mysql -u root -phunter2 shop", "hunter2"),
    ("$ sshpass -p hunter2 ssh me@example.com", "hunter2"),
    ("$ tool login --password hunter2 --user me", "hunter2"),
    ("$ tool --api-key=abcd12", "abcd12"),
    ("$ docker login -u me -p hunter2 example.com", "hunter2"),
    ("$ curl -u me:hunter2 https://example.com", "hunter2"),
    ("$ git clone https://me:hunter2@example.com/x.git", "hunter2"),
    ("$ echo hunter2 | sudo -S apt update", "hunter2"),
    ("$ echo 'me:hunter2' | sudo chpasswd", "hunter2"),
    ("$ openssl rsa -passin pass:hunter2 -in key.pem", "hunter2"),
    ("AKIAIOSFODNN7EXAMPLE", "AKIAIOSF"),
    ("ghp_abcdefghijklmnopqrstuvwxyz012345", "abcdefgh"),
    ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.dozjgNryP4J3jVmN", "eyJzdWI"),
    ("sent header Authorization: Bearer abc.def.ghi", "abc.def"),
    ("Your new key is xK9dLm2QpZ7vRt4WsY1bNc8H now", "xK9d"),
    ("$ cat id_ed25519\n" + PEM, "Secret"),
    (PEM[45:], "Secret"),                                      # its first line has scrolled away
    (PEM[:-40], "Secret")])
def test_passwords_and_keys_in_a_terminal_are_hidden(line, secret, no_keyring):
    assert secret not in secrets.hide_secrets(line) and secrets.HIDDEN in secrets.hide_secrets(line)


@pytest.mark.parametrize("text", [
    "PWD=/home/alex\nOLDPWD=/tmp", "alex@pc:~/token-service$ ls -la secrets/", "[sudo] password for alex: ",
    "commit 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b", "id 7d444840-9dc0-11d1-b245-5ffdce74fad2",
    "Screenshot_2023-11-04_MyApplication_v2.png", "$ mkdir -p build/Release && cp -pr a b", "$ ssh -p 2222 me@example.com",
    "passwd: password updated successfully", "$ grep -rn password src/", "Enter a new password", "12:30:05 build done in 3.2 s",
    "$ echo hello | tee out.txt", "https://example.com:8080/a@b"])
def test_ordinary_terminal_text_stays(text, no_keyring):
    assert secrets.hide_secrets(text) == text


def test_a_model_sees_the_terminal_without_its_secrets(no_keyring):
    line = "$ mysql -phunter2"
    el = Element(1, "text_field", (0, 0, 900, 500), value=line, shown=secrets.hide_secrets(line), editable=True, focused=True)
    obs = Observation("desktop", 1000, 600, [el], app="xfce4-terminal")
    assert "hunter2" not in som.render(obs) + chooser.describe(el, obs) and "mysql -p[hidden]" in som.render(obs)
    assert RiskGate().terminal_line(obs) == ("mysql -phunter2", True)          # you still see what you approve


def test_log_records_are_redacted(caplog, no_keyring):
    secrets.register("supersecretvalue99")
    logger = logging.getLogger("jester.test")
    logger.addFilter(secrets.RedactingFilter())
    with caplog.at_level(logging.INFO, logger="jester.test"):
        logger.info("calling with %s", "supersecretvalue99")
    assert "supersecretvalue99" not in caplog.text and "***" in caplog.text
