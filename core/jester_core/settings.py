"""Every setting Jester has, from spec/settings.json: what it is called, what it may be, and where it is kept.

The settings window, `jester config get/set/reset`, export and import all come through here, so a value one of them
refuses is refused by all. Values live in config.toml, where only what you changed is written. The rules under "locked"
have no key: nothing here can change them.
"""
from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import config as jconfig
from . import onboard, spec

EXPORT_VERSION = 1
# Settings that aren't kept in config.toml (start with the computer): key -> (read, write). The desktop app adds them.
external: dict[str, tuple[Callable[[], Any], Callable[[Any], None]]] = {}


class SettingError(ValueError):
    """The value can't be used; the text says why, in plain words."""


def doc() -> dict[str, Any]:
    return spec.load_json("settings.json")


def all_settings() -> list[dict[str, Any]]:
    return doc()["settings"]


def pages() -> list[dict[str, Any]]:
    return doc()["pages"]


def locked() -> list[dict[str, str]]:
    return doc()["locked"]


def find(key: str) -> dict[str, Any]:
    for s in all_settings():
        if s["key"] == key:
            return s
    raise SettingError(f"There is no setting called “{key}”. `jester config list` shows them all.")


def _dig(cfg: jconfig.Config, key: str) -> Any:
    first, _, rest = key.partition(".")
    v: Any = getattr(cfg, first, None)
    for part in rest.split(".") if rest else []:
        v = v.get(part) if isinstance(v, dict) else None
    return v


def value(cfg: jconfig.Config, key: str) -> Any:
    """What applies now. None for a limit that is switched off."""
    s = find(key)
    if s.get("external"):
        return external[key][0]() if key in external else s["default"]
    if s.get("no_limit"):
        return jconfig.limit(cfg.limits, key.partition(".")[2])
    v = _dig(cfg, key)
    if s["type"] == "map":
        return {**s["default"], **(v or {})}
    return copy.deepcopy(s["default"]) if v is None else v


def changed(cfg: jconfig.Config, key: str) -> bool:
    return value(cfg, key) != find(key)["default"]


def _number(s: dict[str, Any], v: Any) -> int | float:
    if isinstance(v, str):
        v = v.strip().replace(",", ".")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise SettingError(f"{s['label']}: that isn't a number.") from None
    if isinstance(v, bool) or x != x or not s["min"] <= x <= s["max"]:
        k = s.get("scale", 1)
        raise SettingError(f"{s['label']}: between {s['min'] / k:g} and {s['max'] / k:g}{_unit(s)}.")
    if s["type"] == "int":
        if x != int(x):
            raise SettingError(f"{s['label']}: a whole number, please.")
        return int(x)
    return int(x) if x == int(x) else round(x, 6)


def _unit(s: dict[str, Any]) -> str:
    return f" {s['unit']}" if s.get("unit") else ""


def _words(s: dict[str, Any], v: Any) -> list[str]:
    parts = (re.split(r"\n" if s["type"] == "lines" else r"[,\n]", v) if isinstance(v, str) else list(v or []))
    out = list(dict.fromkeys(_clean(str(p)).strip() for p in parts))
    out = [p for p in out if p]
    if len(out) > s["max"]:
        raise SettingError(f"{s['label']}: {s['max']} at most.")
    if any(len(p) > (300 if s["type"] == "lines" else 60) for p in out):
        raise SettingError(f"{s['label']}: one of them is too long.")
    return out


def _clean(text: str) -> str:
    return "".join(c for c in text.replace("\r\n", "\n") if c in "\n\t" or (ord(c) >= 32 and ord(c) != 127))


KEYS = re.compile(r"^(<[a-z0-9_]+>|[^\s<>+])(\+(<[a-z0-9_]+>|[^\s<>+]))*$")
_MODS = ("<ctrl>", "<alt>", "<shift>", "<cmd>", "<ctrl_l>", "<ctrl_r>", "<alt_l>", "<alt_r>", "<alt_gr>")


def check(key: str, v: Any) -> Any:
    """`v` in the form it is kept in, or SettingError. None is allowed only for a limit: it means no limit."""
    s = find(key)
    t = s["type"]
    if v is None and s.get("no_limit"):
        return None
    if t in ("int", "number"):
        return _number(s, v)
    if t == "bool":
        if isinstance(v, bool):
            return v
        w = str(v).strip().lower()
        if w not in ("on", "off", "true", "false", "yes", "no", "1", "0"):
            raise SettingError(f"{s['label']}: on or off.")
        return w in ("on", "true", "yes", "1")
    if t == "choice":
        for o, _ in s["options"]:
            if v == o or str(v) == str(o):
                return o
        if s.get("dynamic") and s["dynamic"] != "monitors" and isinstance(v, str) and len(v) <= 200:
            return _clean(v)                      # a microphone or voice of this computer
        if s.get("dynamic") == "monitors" and str(v).isdigit() and int(v) >= 1:
            return int(v)
        raise SettingError(f"{s['label']}: one of {', '.join(str(o) or 'empty' for o, _ in s['options'])}.")
    if t in ("list", "lines"):
        out = _words(s, v)
        if key == "instructions.apps" and any(not a.strip() or not r.strip() for a, _, r in (x.partition(":") for x in out)):
            raise SettingError("Rules for one app: write the app, a colon and the rule on each line.")
        return out
    if t == "multi":
        names = [o for o, _ in s["options"]]
        got = _words({**s, "max": len(names)}, v)
        if bad := [x for x in got if x not in names]:
            raise SettingError(f"{s['label']}: “{bad[0]}” isn't one of {', '.join(names)}.")
        return [o for o in names if o in got]
    if t == "map":
        if not isinstance(v, dict):
            raise SettingError(f"{s['label']}: a value for each kind, please.")
        names, values = [o for o, _ in s["options"]], [o for o, _ in s["values"]]
        if any(k not in names or x not in values for k, x in v.items()):
            raise SettingError(f"{s['label']}: each of {', '.join(names)} may be {' or '.join(values)}.")
        return {**s["default"], **v}
    if t == "time":
        m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(v))
        if not m or int(m[1]) > 23 or int(m[2]) > 59:
            raise SettingError(f"{s['label']}: a time such as 09:00.")
        return f"{int(m[1]):02d}:{m[2]}"
    if t == "hotkey":
        w = str(v or "").strip().lower().replace(" ", "")
        if not w:
            if s.get("required"):
                raise SettingError(f"{s['label']}: this shortcut can't be empty.")
            return ""
        parts = w.split("+")
        if not KEYS.match(w) or all(p in _MODS for p in parts):
            raise SettingError(f"{s['label']}: a combination such as Ctrl+Alt+J.")
        alone = parts[-1]
        if not any(p in _MODS and p != "<shift>" for p in parts) and not re.fullmatch(r"<(f\d{1,2}|pause|scroll_lock|insert)>", alone):
            raise SettingError(f"{s['label']}: use Ctrl, Alt or the system key with it, or a function key alone.")
        if "<esc>" in parts:
            raise SettingError("Esc is kept for the emergency stop.")
        return w
    text = _clean(str(v or "")).strip()
    if len(text) > s.get("max", 1000):
        raise SettingError(f"{s['label']}: {s['max']} letters at most (this is {len(text)}).")
    if t == "text" and ("\n" in text or not (text or s.get("empty"))):
        raise SettingError(f"{s['label']}: one line, not empty.")
    return text


def conflicts(cfg: jconfig.Config, values: dict[str, Any]) -> None:
    """Two shortcuts can't be the same keys."""
    seen: dict[frozenset[str], str] = {}
    for s in all_settings():
        if s["type"] != "hotkey":
            continue
        v = values.get(s["key"], value(cfg, s["key"]))
        if not v:
            continue
        combo = frozenset(str(v).lower().split("+"))
        if combo in seen:
            raise SettingError(f"“{s['label']}” and “{seen[combo]}” have the same keys.")
        seen[combo] = s["label"]


def save(cfg: jconfig.Config, values: dict[str, Any], path: str | Path | None = None) -> Path:
    """Check everything first, then write it in one go; nothing is written when one value is wrong. A value equal to the
    default takes its line out of config.toml."""
    good = {k: check(k, v) for k, v in values.items()}
    conflicts(cfg, good)
    p = Path(path or cfg.source or jconfig.default_path())
    tables: dict[str, dict[str, Any]] = {}
    outside: dict[str, Any] = {}
    for key, v in good.items():
        s = find(key)
        if s.get("external"):
            if key not in external:
                raise SettingError(f"{s['label']}: this can only be set in the app.")
            outside[key] = v
            continue
        if s["type"] == "map":
            for k, x in v.items():
                tables.setdefault(key, {})[k] = None if x == s["default"][k] else x
            continue
        table, _, name = key.rpartition(".")
        if s.get("no_limit"):
            # 0 used to mean "no limit": written with the switch beside it, it means "free models only".
            tables.setdefault(table, {})[s["no_limit"].rpartition(".")[2]] = \
                True if v is None else False if v == 0 else None
            if v is None:
                continue
        tables.setdefault(table, {})[name] = None if v == s["default"] else v
    if tables:
        onboard.save_tables(tables, p)
    for key, v in outside.items():
        external[key][1](v)
    return p


def reset(cfg: jconfig.Config, keys: list[str], path: str | Path | None = None) -> Path:
    return save(cfg, {k: copy.deepcopy(find(k)["default"]) for k in keys}, path)


def search(text: str) -> list[dict[str, Any]]:
    """Settings with all these words in their name, explanation, group or page, best first."""
    words = text.lower().split()
    titles = {p["id"]: p["title"] for p in pages()}
    found = []
    for i, s in enumerate(all_settings()):
        name = s["label"].lower()
        hay = f"{name} {s['help']} {s['group']} {titles[s['page']]} {s['key']} " \
              f"{' '.join(str(o[1]) for o in s.get('options', []))}".lower()
        if words and all(w in hay for w in words):
            found.append((sum(w not in name for w in words), i, s))
    return [s for *_, s in sorted(found, key=lambda f: f[:2])]


def show(s: dict[str, Any], v: Any) -> str:
    """A value in words, for the terminal and the list of what an import changes."""
    if v is None:
        return "no limit"
    if s["type"] == "bool":
        return "on" if v else "off"
    if s["type"] in ("list", "lines", "multi"):
        return ", ".join(map(str, v)) or "none"
    if s["type"] == "map":
        return ", ".join(f"{k}: {x}" for k, x in v.items())
    if s["type"] in ("int", "number"):
        x = f"{v / s.get('scale', 1):g}"
        return f"${x}" if s.get("unit") == "$" else x + (s["unit"] if s.get("unit") == "%" else _unit(s))
    if s["type"] == "choice":
        return next((str(n) for o, n in s["options"] if o == v), str(v))
    return str(v) if str(v) else "empty"


# ---------------------------------------------------------------- export and import

def export(cfg: jconfig.Config) -> dict[str, Any]:
    """What you changed, for another computer. Never a key, a provider's address, a folder or a device of this one."""
    here = ("folder",)
    out = {s["key"]: value(cfg, s["key"]) for s in all_settings()
           if changed(cfg, s["key"]) and not s.get("external") and s["type"] not in here
           and s.get("dynamic") not in ("microphones", "speakers", "voices", "monitors", "provider")}
    return {"jester_settings": EXPORT_VERSION, "settings": out}


def read_export(text: str) -> tuple[dict[str, Any], list[str]]:
    """(the settings that can be used, what was left out and why). Raises SettingError if it is no such file."""
    try:
        d = json.loads(text)
        items = dict(d["settings"]) if isinstance(d, dict) and d.get("jester_settings") == EXPORT_VERSION else None
    except (ValueError, KeyError, TypeError):
        items = None
    if items is None:
        raise SettingError("This isn't a file with Jester's settings.")
    good, left = {}, []
    for k, v in items.items():
        try:
            if find(str(k)).get("external"):
                raise SettingError("this is set on each computer.")
            good[str(k)] = check(str(k), v)
        except SettingError as e:
            left.append(f"{k}: {e}")
    return good, left
