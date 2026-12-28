"""Loads the shared /spec contract (schemas, action catalogue, prompts, rules, catalogue)."""

from __future__ import annotations

import json
import os
import sys
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Callable

import fastjsonschema


class SpecError(ValueError):
    """An action or document does not match the shared spec."""


@cache
def spec_dir() -> Path:
    """Find the spec directory: $JESTER_SPEC_DIR, the copy bundled in the wheel, or the repo checkout."""
    env = os.environ.get("JESTER_SPEC_DIR")
    if env:
        return Path(env)
    bundled = resources.files("jester_core") / "_spec"
    if bundled.is_dir():
        return Path(str(bundled))
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "spec"
        if (candidate / "actions.json").is_file():
            return candidate
    raise FileNotFoundError("Jester spec directory not found; set JESTER_SPEC_DIR")


@cache
def load_json(rel: str) -> dict[str, Any]:
    with open(spec_dir() / rel, encoding="utf-8") as f:
        return json.load(f)


@cache
def load_text(rel: str) -> str:
    return (spec_dir() / rel).read_text(encoding="utf-8")


def frozen_config_source(schema: dict[str, Any]) -> str:
    """Build-time only. Use the same compiler and schema as an unfrozen install."""
    name = fastjsonschema.compile(schema).__name__
    return (fastjsonschema.compile_to_code(schema)
            + f"\nvalidate = {name}\nSCHEMA_JSON = {json.dumps(schema)!r}\n")


@cache
def _validator(name: str) -> Callable[[Any], Any]:
    schema = load_json(f"schema/{name}.schema.json")
    if name == "model-config" and getattr(sys, "frozen", False) and not os.environ.get("JESTER_SPEC_DIR"):
        try:
            import _jester_frozen_config as bundled
        except ImportError:
            pass  # Older packaging recipes still run the full validator.
        else:
            if bundled.SCHEMA_JSON == json.dumps(schema):
                return bundled.validate
    return fastjsonschema.compile(schema)


def validate(name: str, doc: Any) -> None:
    """Validate doc against schema/<name>.schema.json, raising SpecError with the reason."""
    try:
        _validator(name)(doc)
    except fastjsonschema.JsonSchemaException as e:
        raise SpecError(f"{name}: {e.message}") from None


def actions() -> dict[str, Any]:
    return load_json("actions.json")["actions"]


def platform_actions(platform: str) -> list[str]:
    return [n for n, a in actions().items() if platform in a["platforms"]]


def catalog() -> dict[str, Any]:
    return load_json("models/catalog.json")


def risk_rules() -> dict[str, Any]:
    return load_json("risk-rules.json")
