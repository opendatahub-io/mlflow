"""Pure content validation; no fetching, registry resolution, or configuration expansion."""

import json
import re
from typing import Any
from urllib.parse import urlsplit

from mlflow.entities.plugin_introspection import PluginImportWarning
from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.paths import canonical_relative_path
from mlflow.utils.semver_utils import normalize_semver
from mlflow.utils.validation import _validate_agent_plugin_name

PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
_MANIFEST_FIELDS = frozenset({
    "$schema",
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "extensions",
})


def get_agent_plugin_schema_version(schema: str | None) -> str | None:
    """Recognize the manifest schema family without fetching or rewriting its identifier.

    A missing or unrelated schema selects no standard adapter. Malformed URLs and
    Agent Plugins subschema fragments are fatal, so they cannot select a fallback.
    Recognition includes future schema versions; it does not imply MCP support.
    """
    if schema is None:
        return None
    if not isinstance(schema, str) or not schema.strip():
        raise MlflowException.invalid_parameter_value(
            "Package plugin.json requires a non-empty '$schema' string."
        )
    try:
        schema_url = urlsplit(schema)
    except ValueError:
        raise MlflowException.invalid_parameter_value(
            "Package plugin.json contains an invalid schema URL."
        ) from None
    if schema_url.scheme not in {"http", "https"} or schema_url.hostname != "agent-plugins.org":
        return None
    match = re.fullmatch(r"/schemas/([^/]+)/plugin\.schema\.json", schema_url.path)
    if match is None:
        return None
    if schema_url.fragment:
        raise MlflowException.invalid_parameter_value(
            "Package plugin.json must identify the root Agent Plugins schema "
            "without a nonempty fragment."
        )
    return match[1]


def validate_plugin_manifest(
    plugin_json: dict[str, Any], *, path: str = "plugin.json", require_name: bool = True
) -> tuple[dict[str, Any], list[PluginImportWarning]]:
    """Validate known fields and return detached metadata and structured warnings.

    Schema-family detection belongs to adapter selection, not registration of a
    submitted manifest. Unknown fields and schema identifiers are preserved. A
    supplied version is normalized, but its presence is an import-time requirement.
    Request/path identity matching and version completeness remain with registration.
    Only synthesized generic previews may omit the name with ``require_name=False``;
    a supplied name is always validated.
    """
    if not isinstance(plugin_json, dict):
        raise MlflowException.invalid_parameter_value("plugin_json must be an object.")
    try:
        manifest = json.loads(json.dumps(plugin_json, allow_nan=False))
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise MlflowException.invalid_parameter_value(
            "plugin_json must contain JSON-compatible values."
        ) from None
    # JSON silently stringifies keys and converts tuples to lists; retain the exact values.
    pending = [plugin_json]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if any(not isinstance(key, str) for key in value):
                raise MlflowException.invalid_parameter_value(
                    "plugin_json object keys must be strings."
                )
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            raise MlflowException.invalid_parameter_value(
                "plugin_json must contain JSON values, including lists for arrays."
            )
    if not isinstance(manifest.get("$schema"), str) or not manifest["$schema"].strip():
        raise MlflowException.invalid_parameter_value(
            "plugin_json requires a non-empty '$schema' string."
        )
    if require_name or "name" in manifest:
        if not isinstance(manifest.get("name"), str):
            raise MlflowException.invalid_parameter_value("plugin_json.name must be a string.")
        _validate_agent_plugin_name(manifest["name"])
    for key in ("description", "homepage", "repository", "license"):
        if key in manifest and not isinstance(manifest[key], str):
            raise MlflowException.invalid_parameter_value(f"plugin_json.{key} must be a string.")
    if "author" in manifest:
        author = manifest["author"]
        if not isinstance(author, dict) or any(
            key in author and not isinstance(author[key], str) for key in ("name", "email", "url")
        ):
            raise MlflowException.invalid_parameter_value(
                "plugin_json.author must be an object with string name/email/url fields."
            )
    if "keywords" in manifest and (
        not isinstance(manifest["keywords"], list)
        or any(not isinstance(keyword, str) for keyword in manifest["keywords"])
    ):
        raise MlflowException.invalid_parameter_value(
            "plugin_json.keywords must be a list of strings."
        )
    if "version" in manifest:
        if manifest["version"] is None:
            raise MlflowException.invalid_parameter_value("plugin_json.version must be a string.")
        manifest["version"] = normalize_semver(
            manifest["version"], param_name="plugin_json.version"
        )

    warnings = [
        PluginImportWarning(
            category="unknown_manifest_field",
            path=path,
            message=f"Preserving unknown plugin_json field {key!r} without interpreting it.",
        )
        for key in sorted(manifest.keys() - _MANIFEST_FIELDS)
    ]
    if "extensions" in manifest and not isinstance(manifest["extensions"], dict):
        warnings.append(
            PluginImportWarning(
                category="invalid_extensions",
                path=path,
                message="Preserving non-object plugin_json.extensions without interpreting it.",
            )
        )
    return manifest, warnings


def validate_stdio_paths(config: dict[str, Any]) -> None:
    """Check lexical containment after the shared MCP validator has checked field shapes.

    This does not expand placeholders, inspect files, or execute a command. Arguments
    and environment values are opaque. Installation context and filesystem containment
    are checked by callers that have a package or resolved server metadata.
    """
    command = config["command"]
    if any(placeholder in command for placeholder in ("${PLUGIN_ROOT}", "${PLUGIN_DATA}")):
        raise MlflowException.invalid_parameter_value(
            "Stdio command must be a bare executable or ./ plugin-relative path."
        )
    for value in (command, config.get("cwd", "")):
        for prefix in ("./", "${PLUGIN_ROOT}/", "${PLUGIN_DATA}/"):
            if value.startswith(prefix):
                try:
                    parts = value.removeprefix(prefix).split("/")
                    # Keep portable path spelling checks, but permit contained dot segments.
                    canonical_relative_path("/".join(p for p in parts if p not in {".", ".."}))
                    depth = 0
                    for part in parts:
                        if part == "..":
                            depth -= 1
                        elif part not in {"", "."}:
                            depth += 1
                        if depth < 0:
                            raise MlflowException.invalid_parameter_value("Path escapes its root.")
                except MlflowException:
                    raise MlflowException.invalid_parameter_value(
                        "Stdio command/cwd must stay within its declared root."
                    ) from None
                break
