"""First-run setup without a GUI: save a pasted key, save the chosen models into config.toml, and tell whether
Jester can run yet. The desktop setup window and `jester setup --text` are thin layers over this."""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any

from . import config as jconfig
from . import spec
from .paths import config_dir, data_dir
from .secrets import _write_dotenv, get_secret, register

KEY_PREFIXES = (("sk-or-", "OPENROUTER_API_KEY"), ("AIza", "GEMINI_API_KEY"), ("gsk_", "GROQ_API_KEY"),
                ("sk-ant-", "ANTHROPIC_API_KEY"), ("sk-proj-", "OPENAI_API_KEY"), ("csk-", "CEREBRAS_API_KEY"),
                ("xai-", "XAI_API_KEY"), ("nvapi-", "NVIDIA_API_KEY"), ("hf_", "HF_TOKEN"))


def detect_key(value: str) -> str | None:
    """The env-style name a pasted key belongs to, from its prefix (None when unknown)."""
    v = value.strip()
    for prefix, name in KEY_PREFIXES:
        if v.startswith(prefix):
            return name
    return None


def save_key(name: str, value: str, store: str = "auto") -> str:
    """Store a key. auto: the OS keychain; if there is none, only for this session (in memory, gone when Jester
    closes), never silently in a file. file: a private .env file, only when you ask for it.
    Returns "keychain", "session" or the .env path. The key is registered for log redaction."""
    value = value.strip()
    if not value or "\n" in value or "=" in name:
        raise ValueError("empty or malformed key")
    register(value)
    if store != "file":
        if keychain_save(name, value):
            return "keychain"
        os.environ[name] = value  # this process only
        return "session"
    return _save_to_file(name, value)


def keychain_save(name: str, value: str) -> bool:
    try:
        import keyring

        keyring.set_password("jester", name, value)
        return keyring.get_password("jester", name) == value
    except Exception:  # noqa: BLE001  (no keyring package or no working backend)
        return False


def migrate_file_keys() -> list[str]:
    """Move keys from Jester's own .env file into the OS keychain when it works, and take them out of the file.
    (A .env in the folder you run from is yours and is left alone.) Returns the names moved."""
    path = config_dir() / ".env"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    moved, keep = [], []
    for ln in lines:
        k, sep, v = ln.partition("=")
        k = k.strip().removeprefix("export ").strip()
        v = v.strip().strip("'\"")
        if sep and k.endswith(("_API_KEY", "_TOKEN", "_KEY")) and v and keychain_save(k, v):
            moved.append(k)
        else:
            keep.append(ln)
    if moved:
        if any(ln.strip() and not ln.strip().startswith("#") for ln in keep):
            _write_private(path, keep)
        else:
            path.unlink()
    return moved


def _write_private(path: Path, lines: list[str]) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _save_to_file(name: str, value: str) -> str:
    path = config_dir() / ".env"
    _write_dotenv(path, name, value)
    return str(path)


def _toml_list(refs: list[str]) -> str:
    return "[" + ", ".join('"' + r.replace("\\", "\\\\").replace('"', '\\"') + '"' for r in refs) + "]"


def _save_table(table: str, comment: str, values: dict[str, str | None], path: str | Path | None = None,
                text: str | None = None) -> tuple[Path, str, dict[str, Any]]:
    """config.toml with `key = value` set under [table] (None removes the line) and every other line and comment
    kept. Values are TOML text. Returns (path, new text, parsed); the caller checks it, then writes it."""
    p = Path(path) if path else jconfig.default_path()
    if text is None:
        text = p.read_text(encoding="utf-8") if p.exists() else ""
    lines = text.splitlines()
    head = next((i for i, ln in enumerate(lines) if re.match(rf"^\s*\[{re.escape(table)}\]\s*(#.*)?$", ln)), None)
    if head is None and all(v is None for v in values.values()):
        doc = tomllib.loads(text)
        spec.validate("model-config", doc)
        return p, text, doc
    if head is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [comment, f"[{table}]"]
        head = len(lines) - 1
    end = next((i for i in range(head + 1, len(lines)) if re.match(r"^\s*\[", lines[i])), len(lines))
    for key, value in values.items():
        new = [f"{key} = {value}"] if value is not None else []
        start = next((i for i in range(head + 1, end) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i])), None)
        if start is None:
            lines[head + 1:head + 1] = new
            end += len(new)
            continue
        stop = start  # a multi-line array runs to its closing bracket
        depth = lines[start].split("#", 1)[0].count("[") - lines[start].split("#", 1)[0].count("]")
        while depth > 0 and stop + 1 < end:
            stop += 1
            part = lines[stop].split("#", 1)[0]
            depth += part.count("[") - part.count("]")
        lines[start:stop + 1] = new
        end -= stop - start + 1 - len(new)
    out = "\n".join(lines) + "\n"
    doc = tomllib.loads(out)  # never write a file Jester can't read back
    spec.validate("model-config", doc)
    return p, out, doc


def _write(p: Path, out: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(out, encoding="utf-8")
    return p


def save_roles(roles: dict[str, list[str] | None], path: str | Path | None = None) -> Path:
    """Set roles.<name> = [...] in config.toml (None removes the line, so the profile's chain applies)."""
    p, out, doc = _save_table("roles", "# Models chosen in Jester setup. Tried in order; the next one is used on errors.",
                              {r: None if v is None else _toml_list(v) for r, v in roles.items()}, path)
    if any(doc.get("roles", {}).get(r) != v for r, v in roles.items()):  # None == absent
        raise ValueError("config.toml did not take the new roles")
    return _write(p, out)


def save_values(table: str, values: dict[str, Any], path: str | Path | None = None, comment: str = "") -> Path:
    """Set plain settings (text, numbers, true/false, lists of text; None removes the line) under [table]."""
    p, out, _ = _save_table(table, comment or f"# Set in Jester's settings: {table}.",
                            {k: _toml(v) for k, v in values.items()}, path)
    return _write(p, out)


def _toml(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(json.dumps(str(x), ensure_ascii=False) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)         # the escapes of JSON are all TOML's too


def save_tables(tables: dict[str, dict[str, Any]], path: str | Path | None = None) -> Path:
    """Several tables, and top-level values under "", in one write: all of it or nothing."""
    p = Path(path) if path else jconfig.default_path()
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    for table, values in tables.items():
        if not table:
            for k, v in values.items():
                text = _set_top(text, k, _toml(v))
            continue
        parent, _, name = table.rpartition(".")
        inline: Any = tomllib.loads(text)
        for part in table.split("."):
            inline = inline.get(part) if isinstance(inline, dict) else None
        if parent and isinstance(inline, dict) and not re.search(rf"^\s*\[{re.escape(table)}\]", text, re.M):
            values = {**inline, **values}                 # written as { … } on one line: give it a table of its own
            _, text, _ = _save_table(parent, "", {name: None}, p, text)
        _, text, _ = _save_table(table, f"# Set in Jester's settings: {table}.", {k: _toml(v) for k, v in values.items()}, p, text)
    spec.validate("model-config", tomllib.loads(text))
    return _write(p, text)


def _set_top(text: str, key: str, value: str | None) -> str:
    """`key = value` above the first table."""
    lines = text.splitlines()
    first = next((i for i, ln in enumerate(lines) if re.match(r"^\s*\[", ln)), len(lines))
    at = next((i for i in range(first) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i])), None)
    new = [f"{key} = {value}"] if value is not None else []
    if at is not None:
        lines[at:at + 1] = new
    elif new:
        lines[first:first] = [*new, ""] if first < len(lines) else new
    return "\n".join(lines) + "\n"


def drop_table(table: str, path: str | Path | None = None) -> Path:
    """Remove [table] and its lines from config.toml, keeping the rest."""
    p = Path(path) if path else jconfig.default_path()
    lines = p.read_text(encoding="utf-8").splitlines()
    head = next((i for i, ln in enumerate(lines) if re.match(rf"^\s*\[{re.escape(table)}\]\s*(#.*)?$", ln)), None)
    if head is not None:
        end = next((i for i in range(head + 1, len(lines)) if re.match(r"^\s*\[", lines[i])), len(lines))
        while end > head + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1                         # blank lines and comments above the next table belong to it
        if head and lines[head - 1].startswith("# A provider you added."):
            head -= 1
        del lines[head:end]
    out = "\n".join(lines) + "\n"
    spec.validate("model-config", tomllib.loads(out))
    return _write(p, out)


def save_folders(folders: list[str], path: str | Path | None = None) -> Path:
    """Set the folders the file tools may use."""
    p, out, doc = _save_table("files", "# Folders Jester may read and tidy files in, and nowhere else.",
                              {"folders": _toml_list(folders)}, path)
    if doc.get("files", {}).get("folders") != folders:
        raise ValueError("config.toml did not take the folders")
    return _write(p, out)


def save_devices(path: str | Path | None = None, **values: bool) -> Path:
    """Set what the paired phone may do."""
    p, out, _ = _save_table("devices", "# Your phone, once you have paired it.",
                            {k: "true" if v else "false" for k, v in values.items()}, path)
    return _write(p, out)


# What v0.1's first run wrote into config.toml. A file that still has these exact lines never chose fast-cheap:
# it got it as the default of the day, so it moves to today's default (instant). A hand-written profile stays.
_OLD_DEFAULT = ('# fast-cheap (default): DeepSeek V4.1 Flash on OpenRouter plans and picks elements, Qwen4 grounds pixels.\n'
                '# local-free: Ollama only (qwen4:35b-a3b), $0.  max-quality: Gemini 3.8 Flash plans, ~10x the cost.\n'
                'profile = "fast-cheap"\n')
_NEW_DEFAULT = ('# instant (default): one chat model, thinking off, does every step.  jester-0.5: a small decision model\n'
                '#   picks clicks beside it.  instant-free: free models, for testing.\n'
                '# local-free: Ollama only, $0.  max-quality: a stronger planner, ~10x the cost.\n'
                f'profile = "{jconfig.DEFAULT_PROFILE}"\n')


def upgrade_old_default(path: str | Path | None = None) -> bool:
    """Move a config.toml still on v0.1's untouched default profile to the current default. True if changed."""
    p = Path(path) if path else jconfig.default_path()
    try:
        text = p.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if _OLD_DEFAULT not in norm:
        return False
    out = norm.replace(_OLD_DEFAULT, _NEW_DEFAULT, 1)
    spec.validate("model-config", tomllib.loads(out))
    p.write_text(out, encoding="utf-8")
    return True


# Files that show Jester ran here before.
_USED = (".env", "logs", "spend.json", "tasks.json", "background.json", "swarm-2.json", "schedules.json", "memory.json", "last-models.json",
         "picker.json", "model-catalogue.json", "openrouter-models.json", "models-cache.json", "browser-extension")


def used_before() -> bool:
    """Did Jester run here before, going by what it left behind? (config.toml aside)"""
    return any((d / n).exists() for f in _USED for n in (f, f + ".enc") for d in (config_dir(), data_dir()))


def ask_voice(cfg: jconfig.Config) -> bool:
    """Hands-free is off, and nobody was ever asked: a new install that found a key on this computer. Without the
    question Jester would sit there and not say why it doesn't answer to its name."""
    v = cfg.voice or {}
    return not needs_setup(cfg) and not v.get("hands_free") and not v.get("asked")


def settle_hands_free(path: str | Path | None = None) -> bool | None:
    """Write down whether hands-free is on, once. It was on by default up to 0.6.2 and is off for new installs, so an
    install from before keeps it on and a fresh one gets "off". Returns what was written, None when it was there."""
    p = Path(path) if path else jconfig.default_path()
    try:
        doc = tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        return None                                       # a broken file is reported when it is loaded
    if doc is not None and "hands_free" in (doc.get("voice") or {}):
        return None
    used = doc is not None or used_before()
    save_values("voice", {"hands_free": used}, p, "# Speech. Hands-free: the microphone stays open while Jester runs.")
    return used


def save_profile(name: str, path: str | Path | None = None) -> Path:
    """Set the top-level `profile = "..."` in config.toml, keeping every other line."""
    if name not in jconfig.profiles():
        raise ValueError(f"unknown profile {name!r}")
    p = Path(path) if path else jconfig.default_path()
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    lines = text.splitlines()
    first_table = next((i for i, ln in enumerate(lines) if re.match(r"^\s*\[", ln)), len(lines))
    at = next((i for i in range(first_table) if re.match(r"^\s*profile\s*=", lines[i])), None)
    if at is not None:
        lines[at] = f'profile = "{name}"'
    else:
        lines[first_table:first_table] = [f'profile = "{name}"', ""] if first_table < len(lines) else [f'profile = "{name}"']
    out = "\n".join(lines) + "\n"
    doc = tomllib.loads(out)
    spec.validate("model-config", doc)
    if doc.get("profile") != name:
        raise ValueError("config.toml did not take the new profile")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(out, encoding="utf-8")
    return p


def roles_to_save(choice: str, has_credits: bool = True) -> dict[str, list[str] | None]:
    """What setup writes for a chosen OpenRouter model. Choosing the profile's own default writes nothing
    (the lines are removed), so `--profile` and later catalogue updates keep working."""
    from . import picks

    roles: dict[str, list[str] | None] = dict(picks.roles_for(choice, has_credits=has_credits))
    prof = jconfig.profiles()[picks.rules()["profile"]]["roles"]
    if roles["planner"] == prof["planner"]:
        roles["planner"] = None
    roles.setdefault("grounder", None)
    return roles


def usable_planner(cfg: jconfig.Config) -> str | None:
    """The first planner ref Jester could call now (key present, or a local server), else None."""
    for pid, model in cfg.chain("planner"):
        p = cfg.providers.get(pid, {})
        if pid == "fake" or p.get("local") or (p.get("base_url") and not p.get("key_env")) or (p.get("key_env") and get_secret(p["key_env"])):
            return f"{pid}:{model}"
    return None


def needs_setup(cfg: jconfig.Config) -> bool:
    return usable_planner(cfg) is None


def gemini_only_roles() -> dict[str, list[str]]:
    """With only a Gemini key: the free-tier Flash plans and grounds."""
    return {"planner": ["gemini:@free-flash"], "grounder": ["gemini:@free-flash"]}


def current_choice(cfg: jconfig.Config) -> str | None:
    """The OpenRouter model at the front of the planner chain, if any (to preselect it in setup)."""
    refs: list[Any] = cfg.roles.get("planner") or []
    return refs[0].split(":", 1)[1] if refs and str(refs[0]).startswith("openrouter:") else None
