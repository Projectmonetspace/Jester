"""API key lookup (environment, OS keychain, .env) and redaction so keys never reach logs."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from .paths import config_dir

SERVICE = "jester"
SIGNED_IN = "CHATGPT_SIGN_IN"    # not a key: the token of a sign-in (sign_in.py)
_known: set[str] = set()
# (pattern, keep the first group as a prefix?)
_PATTERNS: list[tuple[re.Pattern[str], bool]] = [
    (re.compile(r"\b(?:sk|pk|rk|gsk|xai|csk|nvapi|hf|ghp|github_pat|sk-or-v1|sk-ant-api\d\d|sk-proj)[-_][A-Za-z0-9_\-]{12,}"), False),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), False),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"), True),
    (re.compile(r"(?i)((?:api[_-]?key|x-api-key|x-goog-api-key|token|key)[\"']?\s*[:=]\s*[\"']?)[A-Za-z0-9._\-]{8,}"), True),
]


def _dotenv_files() -> list[Path]:
    return [Path.cwd() / ".env", config_dir() / ".env"]


def _read_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            out[k] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def _write_dotenv(path: Path, name: str, value: str | None) -> None:
    """Set one line of a private .env file (None removes it), keeping every other line."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [ln for ln in lines if ln.split("=", 1)[0].strip().removeprefix("export ").strip() != name]
    if value is not None:
        lines.append(f"{name}={value}")
    if not any(ln.strip() for ln in lines) and path.exists():
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def get_secret(name: str | None) -> str | None:
    """Look up a key by its env-var name: environment, then OS keychain, then .env files."""
    if not name:
        return None
    if name == SIGNED_IN:
        from . import sign_in
        return sign_in.held()
    value = os.environ.get(name)
    if not value:
        try:
            import keyring  # optional extra

            value = keyring.get_password(SERVICE, name)
        except Exception:
            value = None
    if not value:
        for f in _dotenv_files():
            value = _read_dotenv(f).get(name)
            if value:
                break
    if value:
        register(value)
    return value or None


def secret_source(name: str) -> str | None:
    """Where a key comes from (for `jester doctor`), without revealing it."""
    if name == SIGNED_IN:
        return "your sign-in" if get_secret(name) else None
    if os.environ.get(name):
        return "environment"
    try:
        import keyring

        if keyring.get_password(SERVICE, name):
            return "keychain"
    except Exception:
        pass
    for f in _dotenv_files():
        if _read_dotenv(f).get(name):
            return str(f)
    return None


def set_secret(name: str, value: str) -> None:
    """Store a key in the OS keychain (requires the `keyring` extra)."""
    import keyring

    keyring.set_password(SERVICE, name, value)
    register(value)


def register(value: str) -> None:
    if value and len(value) >= 6:
        _known.add(value)


def known() -> list[str]:
    """Your saved keys, longest first."""
    return sorted(_known, key=len, reverse=True)


def redact(text: str) -> str:
    """Replace any known key, and anything shaped like a key, with ***."""
    if not text:
        return text
    for v in sorted(_known, key=len, reverse=True):
        text = text.replace(v, "***")
    for pattern, keep_prefix in _PATTERNS:
        text = pattern.sub((lambda m: m.group(1) + "***") if keep_prefix else "***", text)
    return text


HIDDEN = "[hidden]"
_NAME = (r"[\w.\-]*(?:passw(?:or)?d|passwd|passphrase|passwort|kennwort|contraseña|senha|pwd|secret|token|api[_\-]?key|access[_\-]?key|"
         r"private[_\-]?key|signing[_\-]?key|encryption[_\-]?key|credentials?)[\w.\-]*")
_VALUE = r"""(?:"[^"\n]*"?|'[^'\n]*'?|[^\s"'][^\s]*)"""
# What a terminal shows of passwords and keys: (pattern, what to put there). Better a word too many than a password.
_IN_TERMINALS: list[tuple[re.Pattern[str], str]] = [(re.compile(p), to) for p, to in (
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", HIDDEN),
    (r"\A[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----", HIDDEN),                             # its start has scrolled away
    (r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s/:@]*:)[^\s/@]+(?=@)", rf"\1{HIDDEN}"),            # https://me:password@site
    (rf"(?i)((?<![\w.\-])--?{_NAME}(?:[ \t]+|=)){_VALUE}", rf"\1{HIDDEN}"),               # --password x
    (rf"(?i)(?<![\w.\-])((?!(?:OLD)?PWD=){_NAME}[\"']?[ \t]*=>?[ \t]*){_VALUE}", rf"\1{HIDDEN}"),   # DB_PASSWORD=x
    (rf"(?i)([\"']{_NAME}[\"'][ \t]*:[ \t]*){_VALUE}", rf"\1{HIDDEN}"),                  # {"password": "x"}
    (rf"(?i)((?<![\w.\-])(?!passwd: password ){_NAME}(?:[ \t]+(?:for|is|für)\b[^:\n]{{0,40}})?[ \t]*:[ \t]*)(?=[^\s:])[^\n]+", rf"\1{HIDDEN}"),   # password: x
    (r"(?i)(\b(?:mysql|mysqldump|mysqladmin|mariadb|mariadb-dump)\b[^\n|;&]*?[ \t]-p)[^\s]+", rf"\1{HIDDEN}"),
    (r"(?i)(\bsshpass[ \t]+-p[ \t]*)" + _VALUE, rf"\1{HIDDEN}"),
    (r"(?i)(\b(?:docker|podman|helm|az|oc)\b[^\n|;&]*?\blogin\b[^\n|;&]*?[ \t]-p[ \t]*)" + _VALUE, rf"\1{HIDDEN}"),
    (r"(?i)(\bredis-cli\b[^\n|;&]*?[ \t]-a[ \t]+)" + _VALUE, rf"\1{HIDDEN}"),
    (r"(?i)(\b(?:curl|wget|http)\b[^\n|;&]*?[ \t](?:-u|--user|--proxy-user)[ \t=]*[\"']?[^\s:\"']+:)[^\s\"']+", rf"\1{HIDDEN}"),
    (r"(?i)(\bpass:)[^\s\"']+", rf"\1{HIDDEN}"),                                         # openssl -passin pass:x
    (r"(?i)(\b(?:echo|printf)\b[ \t]+)[^\n|]+(?=\|[ \t]*(?:sudo[ \t]+(?:-\w+[ \t]+)*-\w*S|(?:sudo[ \t]+)?(?:chpasswd|passwd)\b))",
     rf"\1{HIDDEN} "),                                                                  # echo x | sudo -S
    (r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", HIDDEN),
    (r"\b(?:gh[oprsu]|glpat|gldt|npm|pypi|dop_v1|shpat|whsec|sk_live|sk_test|rk_live|hvs|xox[abeoprs]|xapp|ya29|SG)[_\-.][\w.\-]{12,}", HIDDEN),
    (r"\beyJ[\w\-]{8,}\.[\w\-]+(?:\.[\w\-]*)?", HIDDEN),                                   # a signed web token
)]
_RANDOM = re.compile(r"(?<![\w/.\-+=])[A-Za-z0-9_\-]{24,}={0,2}(?![\w/.\-+])")


def _random(m: re.Match[str]) -> str:
    """A long run of mixed letters and digits is a key; a file name or a checksum isn't."""
    t = m.group(0)
    mixed = all(len(re.findall(k, t)) >= 3 for k in ("[A-Z]", "[a-z]", "[0-9]"))
    return HIDDEN if mixed and not re.search(r"[a-z]{7}|[A-Z]{7}|\d{8}", t) else t


def hide_secrets(text: str) -> str:
    """Terminal text for a model: without what is likely a password or a key. Checksums and paths stay."""
    if not text:
        return text
    for v in sorted(_known, key=len, reverse=True):
        text = text.replace(v, HIDDEN)
    for pattern, to in _IN_TERMINALS:
        text = pattern.sub(to, text)
    return _RANDOM.sub(_random, redact(text)).replace("***", HIDDEN)


def holds_key(text: str) -> bool:
    """True if the text holds one of your saved keys or something shaped exactly like an API key."""
    return any(v in text for v in _known) or any(p.search(text) for p, _ in _PATTERNS[:3])


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def install_log_redaction() -> None:
    root = logging.getLogger()
    if not any(isinstance(f, RedactingFilter) for f in root.filters):
        root.addFilter(RedactingFilter())
    for h in root.handlers:
        if not any(isinstance(f, RedactingFilter) for f in h.filters):
            h.addFilter(RedactingFilter())
