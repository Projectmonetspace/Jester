"""Per-OS locations for config, cache and logs."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def config_dir() -> Path:
    env = os.environ.get("JESTER_HOME")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "jester"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "jester"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "jester"


def data_dir() -> Path:
    env = os.environ.get("JESTER_HOME")
    if env:
        return Path(env)
    if sys.platform in ("win32", "darwin"):
        return config_dir()
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "jester"


def log_dir() -> Path:
    return data_dir() / "logs"
