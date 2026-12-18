import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from mlflow.genai.agent_plugin_content.inspection import has_package_marker
from mlflow.genai.skill_content.errors import content_unreadable, invalid_content


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_json_constant(value):
    raise ValueError("Non-finite JSON number")


def read_json_object(root: Path, relative: str) -> dict[str, Any] | None:
    """Read a fixed location in an acquired tree without disclosing values in errors."""
    path = root / relative
    if not has_package_marker(root, relative):
        return None
    if not path.is_file():
        raise invalid_content(f"{relative} must be a regular file.")
    # The import server reads the root manifest as plain UTF-8 from the original package.
    encoding = "utf-8" if relative == "plugin.json" else "utf-8-sig"
    try:
        text = path.read_text(encoding=encoding)
    except UnicodeError:
        raise invalid_content(f"{relative} must contain valid UTF-8 JSON.") from None
    except OSError as e:
        raise content_unreadable(relative, e) from None
    if relative == "plugin.json" and text.startswith("\ufeff"):
        raise invalid_content("Save plugin.json as UTF-8 without a byte order mark (BOM).")
    try:
        document = json.loads(
            text, object_pairs_hook=_unique_json_object, parse_constant=_reject_json_constant
        )
    except (ValueError, RecursionError):
        raise invalid_content(
            f"{relative} must contain a valid JSON object with unique keys."
        ) from None
    if not isinstance(document, dict):
        raise invalid_content(f"{relative} must contain a JSON object.")
    return document


def json_pointer_path(relative: str, *tokens: str) -> str:
    """Locate a declaration using an escaped JSON Pointer URI fragment."""
    pointer = "/".join(token.replace("~", "~0").replace("/", "~1") for token in tokens)
    return f"{relative}#/{quote(pointer, safe='/~', errors='backslashreplace')}"
