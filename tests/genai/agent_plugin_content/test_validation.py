import re
from copy import deepcopy

import pytest

from mlflow.entities import PluginImportWarning
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugin_content.validation import (
    PLUGIN_SCHEMA,
    get_agent_plugin_schema_version,
    validate_plugin_manifest,
    validate_stdio_paths,
)


@pytest.mark.parametrize("version", ["1", "1.0", "1.0.0"])
def test_manifest_validation_preserves_forward_compatible_content(version):
    manifest = {
        "$schema": "https://agent-plugins.org/schemas/99.0.0/plugin.schema.json",
        "name": "plugin",
        "version": version,
        "extensions": ["future-extension"],
        "unknown": {"nested": ["private-value"]},
    }
    original = deepcopy(manifest)

    validated, warnings = validate_plugin_manifest(manifest)

    assert validated == manifest | {"version": "1.0.0"}
    assert warnings == [
        PluginImportWarning(
            category="unknown_manifest_field",
            path="plugin.json",
            message="Preserving unknown plugin_json field 'unknown' without interpreting it.",
        ),
        PluginImportWarning(
            category="invalid_extensions",
            path="plugin.json",
            message="Preserving non-object plugin_json.extensions without interpreting it.",
        ),
    ]
    validated["unknown"]["nested"].append("changed")
    validated["extensions"].append("changed")
    assert manifest == original
    assert all("private-value" not in warning.message for warning in warnings)


def test_manifest_validation_accepts_missing_import_time_version():
    manifest = {"$schema": PLUGIN_SCHEMA, "name": "plugin"}

    validated, warnings = validate_plugin_manifest(manifest)

    assert validated == manifest
    assert "version" not in validated
    assert warnings == []


def test_synthesized_preview_can_explicitly_omit_name():
    manifest = {"$schema": PLUGIN_SCHEMA, "version": "1"}

    validated, warnings = validate_plugin_manifest(manifest, require_name=False)

    assert validated == {"$schema": PLUGIN_SCHEMA, "version": "1.0.0"}
    assert warnings == []
    with pytest.raises(MlflowException, match="plugin_json.name must be a string"):
        validate_plugin_manifest(manifest)


@pytest.mark.parametrize("name", [None, 1, "", "Invalid", "invalid_name"])
def test_optional_preview_name_still_validates_supplied_values(name):
    with pytest.raises(MlflowException, match="name"):
        validate_plugin_manifest({"$schema": PLUGIN_SCHEMA, "name": name}, require_name=False)


def test_manifest_warning_order_and_relative_location():
    manifest = {"$schema": PLUGIN_SCHEMA, "name": "plugin", "zeta": 1, "alpha": 2}

    _, warnings = validate_plugin_manifest(manifest, path=".claude-plugin/plugin.json")

    assert [warning.message for warning in warnings] == [
        "Preserving unknown plugin_json field 'alpha' without interpreting it.",
        "Preserving unknown plugin_json field 'zeta' without interpreting it.",
    ]
    assert all(warning.path == ".claude-plugin/plugin.json" for warning in warnings)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"$schema": ""}, "plugin_json requires a non-empty '$schema' string."),
        ({"name": None}, "plugin_json.name must be a string."),
        ({"description": []}, "plugin_json.description must be a string."),
        ({"version": None}, "plugin_json.version must be a string."),
        ({"keywords": [1]}, "plugin_json.keywords must be a list of strings."),
        (
            {"author": {"name": 1}},
            "plugin_json.author must be an object with string name/email/url fields.",
        ),
        ({"unknown": {1: "value"}}, "plugin_json object keys must be strings."),
        (
            {"unknown": (1, 2)},
            "plugin_json must contain JSON values, including lists for arrays.",
        ),
        ({"unknown": float("nan")}, "plugin_json must contain JSON-compatible values."),
    ],
)
def test_invalid_manifest_fields_are_fatal(updates, message):
    with pytest.raises(MlflowException, match=f"^{re.escape(message)}$") as exc:
        validate_plugin_manifest({"$schema": PLUGIN_SCHEMA, "name": "plugin", **updates})

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"


def test_cyclic_manifest_has_controlled_error():
    manifest = {"$schema": PLUGIN_SCHEMA, "name": "plugin"}
    manifest["unknown"] = manifest

    with pytest.raises(MlflowException, match="JSON-compatible values"):
        validate_plugin_manifest(manifest)


@pytest.mark.parametrize("version", ["1.0.0", "v1.1.0", "99.0.0"])
@pytest.mark.parametrize(
    ("base", "suffix"),
    [
        ("https://agent-plugins.org", ""),
        ("http://agent-plugins.org", ""),
        ("HTTPS://Agent-Plugins.org", "#"),
        ("https://agent-plugins.org:443", ""),
        ("https://agent-plugins.org", "?v=1"),
    ],
)
def test_schema_family_recognition(version, base, suffix):
    schema = f"{base}/schemas/{version}/plugin.schema.json{suffix}"

    assert get_agent_plugin_schema_version(schema) == version
    manifest, _ = validate_plugin_manifest({"$schema": schema, "name": "plugin"})
    assert manifest["$schema"] == schema


@pytest.mark.parametrize(
    "schema",
    [
        None,
        "https://example.com/plugin.schema.json",
        "https://agent-plugins.org.example.com/schemas/1.0.0/plugin.schema.json",
        "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
    ],
)
def test_unrelated_schemas_do_not_select_standard_adapter(schema):
    assert get_agent_plugin_schema_version(schema) is None


@pytest.mark.parametrize(
    ("schema", "message"),
    [
        ("https://[invalid/schema", "Package plugin.json contains an invalid schema URL."),
        ("", "Package plugin.json requires a non-empty '$schema' string."),
        ({}, "Package plugin.json requires a non-empty '$schema' string."),
        (
            f"{PLUGIN_SCHEMA}#/$defs/plugin",
            "Package plugin.json must identify the root Agent Plugins schema "
            "without a nonempty fragment.",
        ),
    ],
)
def test_invalid_schemas_cannot_select_fallback(schema, message):
    with pytest.raises(MlflowException, match=f"^{re.escape(message)}$") as exc:
        get_agent_plugin_schema_version(schema)

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"


@pytest.mark.parametrize(
    "config",
    [
        {"command": "node"},
        {"command": "./bin/../server", "cwd": "./data/.."},
        {"command": "./server", "cwd": "${PLUGIN_ROOT}"},
        {"command": "node", "cwd": "${PLUGIN_DATA}/cache/../data"},
        {
            "command": "node",
            "cwd": "${PLUGIN_ROOT}/data",
            "args": ["${PLUGIN_ROOT}/../../opaque-argument", "${UNRECOGNIZED}"],
            "env": {"CONFIG": "${PLUGIN_DATA}/../../opaque-value"},
        },
    ],
)
def test_stdio_paths_preserve_contained_paths_and_opaque_values(config):
    original = deepcopy(config)

    validate_stdio_paths(config)

    assert config == original


@pytest.mark.parametrize(
    "config",
    [
        {"command": "./../server"},
        {"command": "./bin/../../server"},
        {"command": "node", "cwd": "./../data"},
        {"command": "node", "cwd": "${PLUGIN_ROOT}/../data"},
        {"command": "node", "cwd": "${PLUGIN_DATA}/../data"},
        {"command": "node", "cwd": "./C:/data"},
        {"command": "./bin\\server"},
    ],
)
def test_stdio_paths_reject_escapes(config):
    with pytest.raises(MlflowException, match="must stay within its declared root") as exc:
        validate_stdio_paths(config)

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"


@pytest.mark.parametrize("command", ["${PLUGIN_ROOT}", "${PLUGIN_DATA}"])
def test_stdio_command_does_not_expand_placeholders(command):
    with pytest.raises(MlflowException, match="bare executable or ./ plugin-relative path"):
        validate_stdio_paths({"command": command})
