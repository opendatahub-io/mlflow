import json
import logging

from mlflow.exceptions import MlflowException
from mlflow.utils.semver_utils import normalize_semver
from mlflow.utils.validation import _validate_agent_plugin_name

_logger = logging.getLogger(__name__)
_PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"


def normalize_agent_plugin_manifest(
    name, plugin_json, version, *, packaged, path_name=None, path_version=None
):
    """Return a detached, canonical manifest shared by SDK and store validation."""
    if not isinstance(name, str):
        raise MlflowException.invalid_parameter_value("Plugin name must be a string.")
    _validate_agent_plugin_name(name)
    if path_name is not None and path_name != name:
        raise MlflowException.invalid_parameter_value("Path and request plugin names must match.")
    if plugin_json is None:
        if packaged or version is None:
            raise MlflowException.invalid_parameter_value(
                "A manifest is required unless assembling with an explicit version."
            )
        plugin_json = {"$schema": _PLUGIN_SCHEMA, "name": name}
    if not isinstance(plugin_json, dict):
        raise MlflowException.invalid_parameter_value("plugin_json must be an object.")
    try:
        manifest = json.loads(json.dumps(plugin_json, allow_nan=False))
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise MlflowException.invalid_parameter_value(
            "plugin_json must contain JSON-compatible values."
        ) from None
    # JSON encoding silently stringifies object keys and converts tuples to lists.
    # Reject these inputs so canonical metadata does not change when it is persisted.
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
    if not isinstance(manifest.get("name"), str):
        raise MlflowException.invalid_parameter_value("plugin_json.name must be a string.")
    _validate_agent_plugin_name(manifest["name"])
    if manifest["name"] != name:
        raise MlflowException.invalid_parameter_value(
            "Request and manifest plugin names must match."
        )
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
    if "extensions" in manifest and not isinstance(manifest["extensions"], dict):
        _logger.warning("Preserving non-object plugin_json.extensions without interpreting it.")
    versions = [
        normalize_semver(value, param_name=label)
        for label, value in (
            ("version", version),
            ("path version", path_version),
            ("plugin_json.version", manifest.get("version")),
        )
        if value is not None
    ]
    if "version" in manifest and manifest["version"] is None:
        raise MlflowException.invalid_parameter_value("plugin_json.version must be a string.")
    if version is None and "version" not in manifest:
        raise MlflowException.invalid_parameter_value(
            "A version must be supplied in the request or manifest."
        )
    if len(set(versions)) != 1:
        raise MlflowException.invalid_parameter_value(
            "Path, request, and manifest plugin versions must match."
        )
    manifest["version"] = versions[0]
    return manifest
