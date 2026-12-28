import json

import jsonschema
import pytest

from jester_core import spec

SCHEMAS = ["action", "observation", "model-config", "step-log", "hud-state"]


@pytest.mark.parametrize("name", SCHEMAS)
def test_schemas_are_valid_draft7(name):
    jsonschema.Draft7Validator.check_schema(spec.load_json(f"schema/{name}.schema.json"))


def test_every_action_is_in_the_schema():
    schema = spec.load_json("schema/action.schema.json")
    enum = set(schema["properties"]["action"]["enum"])
    assert set(spec.actions()) == enum


def test_aliases_point_at_real_actions():
    doc = spec.load_json("actions.json")
    for alias, target in doc["aliases"].items():
        name = target if isinstance(target, str) else target["action"]
        assert name in doc["actions"], alias


def test_catalog_providers_have_required_fields():
    kinds = {"openai", "anthropic", "gemini", "fake"}
    for pid, p in spec.catalog()["providers"].items():
        assert p["kind"] in kinds, pid
        if pid != "fake":
            assert p["base_url"].startswith("http"), pid
        for m in p.get("models", []):
            assert m["id"]


def test_catalog_validates_as_user_config():
    """The catalogue's provider entries use the same shape users write in config.toml."""
    providers = {pid: {k: v for k, v in p.items() if k in ("kind", "base_url", "key_env", "models", "headers")}
                 for pid, p in spec.catalog()["providers"].items()}
    spec.validate("model-config", {"providers": providers, "roles": {"actor": ["groq:x"]}})


def test_prompts_have_no_unknown_placeholders():
    import re
    known = {"platform_name", "mode_rules", "task", "plan_block", "history_block", "steering_block", "memory_block", "screen_width",
             "screen_height", "today_line", "app", "elements", "image_note", "actions", "uitars_actions", "max_batch",
             "description", "format"}
    for f in ["system.md", "actor.md", "uitars.md", "grounder.md"]:
        found = set(re.findall(r"\{\{(\w+)\}\}", spec.load_text(f"prompts/{f}")))
        assert found <= known, (f, found - known)


def test_risk_rules_regexes_compile():
    import re
    rules = spec.risk_rules()
    for pat in rules["credential"]["text_patterns"].values():
        re.compile(pat)
    assert set(rules["labels"]) <= set(rules["approval_categories"])


def test_frozen_settings_match_dynamic_validation(monkeypatch):
    import sys
    import types
    from copy import deepcopy
    import fastjsonschema

    schema = spec.load_json("schema/model-config.schema.json")
    module = types.ModuleType("_jester_frozen_config")
    exec(spec.frozen_config_source(schema), module.__dict__)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("JESTER_SPEC_DIR", raising=False)
    dynamic = fastjsonschema.compile(schema)
    try:
        spec._validator.cache_clear()
        assert spec._validator("model-config") is module.validate
        for doc in ({}, {"memory": {"context_reminders": True}}, {"memory": {"enabled": "no"}},
                    {"limits": {"max_cost_usd": -1}}, {"unrecognized": 1}, {"mode": "point"}):
            try:
                expected = dynamic(deepcopy(doc))
            except fastjsonschema.JsonSchemaException as exc:
                with pytest.raises(spec.SpecError) as result:
                    spec.validate("model-config", deepcopy(doc))
                assert str(result.value) == f"model-config: {exc.message}"
            else:
                assert module.validate(deepcopy(doc)) == expected
        # A bundle carrying a different schema must use the normal compiler.
        original = module.SCHEMA_JSON
        module.SCHEMA_JSON = ""
        spec._validator.cache_clear()
        assert spec._validator("model-config") is not module.validate
        module.SCHEMA_JSON = original
        monkeypatch.setenv("JESTER_SPEC_DIR", "override")
        spec._validator.cache_clear()
        assert spec._validator("model-config") is not module.validate
    finally:
        spec._validator.cache_clear()
