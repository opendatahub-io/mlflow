"""Format selection and Skill discovery on already acquired plugin content."""

import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from mlflow.entities.plugin_introspection import (
    IntrospectedSkill,
    PluginImportWarning,
    PluginIntrospectionResult,
)
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugin_content.inspection import (
    InspectedPluginSkill,
    PluginContent,
    SkillCandidate,
    has_package_marker,
)
from mlflow.genai.agent_plugin_content.json_utils import read_json_object
from mlflow.genai.agent_plugin_content.mcp import discover_mcp_servers
from mlflow.genai.agent_plugin_content.other_content import discover_other_content
from mlflow.genai.agent_plugin_content.validation import (
    PLUGIN_SCHEMA,
    get_agent_plugin_schema_version,
    validate_plugin_manifest,
)
from mlflow.genai.skill_content.errors import content_unreadable, invalid_content
from mlflow.genai.skill_content.paths import canonical_relative_path, resolve_contained
from mlflow.genai.skill_content.skill_md import SKILL_MANIFEST_FILE
from mlflow.protos.databricks_pb2 import RESOURCE_DOES_NOT_EXIST, ErrorCode

_CLAUDE_MANIFEST = ".claude-plugin/plugin.json"
_SHARED_METADATA_FIELDS = (
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
)


@dataclass
class PluginInspection:
    """Detached preview and member metadata for subsequent import preparation."""

    preview: PluginIntrospectionResult
    skills: list[InspectedPluginSkill]


def _candidate(
    root: Path, directory: Path, *, legacy: bool, plugin_name: str | None
) -> SkillCandidate | None:
    manifest = directory / SKILL_MANIFEST_FILE
    if not has_package_marker(directory, SKILL_MANIFEST_FILE):
        return None
    relative = directory.relative_to(root).as_posix()
    if not manifest.is_file():
        path = manifest.relative_to(root).as_posix()
        raise invalid_content(f"{path} must be a regular file.")
    fallback = (plugin_name if relative == "." else directory.name) if legacy else None
    return SkillCandidate(relative, fallback_name=fallback)


def _child_skills(
    root: Path, directory: Path, *, legacy: bool, plugin_name: str | None = None
) -> list[SkillCandidate]:
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise invalid_content(f"{directory.relative_to(root).as_posix()} must be a directory.")
    try:
        children = sorted(directory.iterdir())
    except OSError as e:
        raise content_unreadable(directory.relative_to(root).as_posix(), e) from None
    return [
        candidate
        for child in children
        if child.is_dir()
        and (candidate := _candidate(root, child, legacy=legacy, plugin_name=plugin_name))
        is not None
    ]


def _claude_skill_paths(manifest: dict[str, Any]) -> list[str]:
    value = manifest.get("skills", [])
    paths = [value] if isinstance(value, str) else value
    if not isinstance(paths, list) or any(not isinstance(path, str) for path in paths):
        raise invalid_content(f"{_CLAUDE_MANIFEST}.skills must be a path or a list of paths.")
    result = []
    for path in paths:
        if path in {".", "./"}:
            result.append(".")
            continue
        if not path.startswith("./"):
            raise invalid_content(f"{_CLAUDE_MANIFEST}.skills paths must start with './'.")
        relative = path.removeprefix("./").rstrip("/")
        canonical = canonical_relative_path(relative)
        if canonical is None or canonical != relative or relative != relative.strip():
            raise invalid_content(f"{_CLAUDE_MANIFEST}.skills contains a noncanonical path.")
        result.append(relative)
    return result


def _resolve_claude_skill_path(root: Path, relative: str) -> Path:
    directory = resolve_contained(root, None)
    for segment in Path(relative).parts:
        # Snapshots use NFC names; acquired trees can retain their original spelling.
        normalized = unicodedata.normalize("NFC", segment)
        try:
            matches = [
                child.name
                for child in directory.iterdir()
                if unicodedata.normalize("NFC", child.name) == normalized
            ]
        except OSError as e:
            raise content_unreadable(directory.relative_to(root).as_posix(), e) from None
        match matches:
            case []:
                raise MlflowException(
                    f"Subpath '{relative}' does not exist in the fetched content.",
                    error_code=RESOURCE_DOES_NOT_EXIST,
                )
            case [name]:
                candidate = directory / name
            case _:
                raise invalid_content(
                    f"{_CLAUDE_MANIFEST}.skills path {relative!r} is ambiguous: "
                    "multiple entries have the same Unicode-normalized name."
                )
        directory = resolve_contained(root, candidate.relative_to(root).as_posix())
    return directory


def _plugin_skills(
    root: Path, warnings: list[PluginImportWarning], *, claude: dict[str, Any] | None = None
) -> list[SkillCandidate]:
    name = claude["name"] if claude is not None else None
    candidates = []
    if has_package_marker(root, "skills"):
        if (root / "skills").is_dir():
            candidates = _child_skills(root, root / "skills", legacy=claude is not None)
        else:
            warnings.append(
                PluginImportWarning(
                    "invalid_skills_location",
                    "skills",
                    "Expected 'skills' to be a directory. Skipping the default Skill directory.",
                )
            )
    elif claude is not None and "skills" not in claude:
        if candidate := _candidate(root, root, legacy=True, plugin_name=name):
            candidates.append(candidate)
    if claude is None:
        return candidates
    for relative in _claude_skill_paths(claude):
        directory = _resolve_claude_skill_path(root, relative)
        if candidate := _candidate(root, directory, legacy=True, plugin_name=name):
            candidates.append(candidate)
        else:
            candidates.extend(_child_skills(root, directory, legacy=True, plugin_name=name))
    # Explicit paths augment default discovery and can overlap one another.
    return list({candidate.path: candidate for candidate in candidates}.values())


def _generic_skills(root: Path, plugin_name: str | None) -> list[SkillCandidate]:
    def onerror(error):
        path = Path(error.filename).relative_to(root).as_posix() if error.filename else "."
        raise content_unreadable(path, error)

    candidates = []
    for dirpath, dirnames, _ in os.walk(root, topdown=True, onerror=onerror, followlinks=False):
        dirnames.sort()
        if candidate := _candidate(root, Path(dirpath), legacy=True, plugin_name=plugin_name):
            candidates.append(candidate)
            # Nested manifests are supporting content, not additional member Skills.
            dirnames.clear()
    return candidates


def inspect_plugin(content: PluginContent, *, plugin_name: str | None = None) -> PluginInspection:
    """Inspect format, Skills, MCP configurations, and retained package content.

    Standard root manifests take precedence and validate without falling back.
    Claude manifests translate shared metadata; harness-specific settings remain
    in the source package. Generic discovery recursively finds Skill roots and
    uses metadata from a schema-less root plugin.json when available. Root
    manifests declaring another tool's schema are not interpreted as metadata.

    The fallback ``plugin_name`` is used only for unnamed generic packages. A
    preview can leave it unset; temporary directory names never supply identity.
    MCP and other-content problems produce structured warnings after fatal
    manifest and Skill validation. No commands or configuration values are expanded.
    """
    root = content.root
    detected_format: Literal["agent-plugins", "claude-code", "generic"]
    standard = read_json_object(root, "plugin.json")
    claude = None
    schema_version = None
    if standard is not None and "$schema" in standard:
        if standard["$schema"] is None:
            raise invalid_content("Package plugin.json requires a non-empty '$schema' string.")
        schema_version = get_agent_plugin_schema_version(standard["$schema"])
    if schema_version is not None:
        detected_format = "agent-plugins"
        manifest, warnings = validate_plugin_manifest(standard)
        candidates = _plugin_skills(root, warnings)
    elif (claude := read_json_object(root, _CLAUDE_MANIFEST)) is not None:
        detected_format = "claude-code"
        metadata = {key: claude[key] for key in _SHARED_METADATA_FIELDS if key in claude}
        try:
            manifest, warnings = validate_plugin_manifest(
                {"$schema": PLUGIN_SCHEMA, **metadata}, path=_CLAUDE_MANIFEST
            )
        except MlflowException as e:
            raise MlflowException(
                f"Cannot adapt {_CLAUDE_MANIFEST}: {e.message}",
                error_code=ErrorCode.Value(e.error_code),
            ) from None
        candidates = _plugin_skills(root, warnings, claude=claude)
    else:
        detected_format = "generic"
        metadata = standard if standard is not None and "$schema" not in standard else {}
        manifest = {"$schema": PLUGIN_SCHEMA, **metadata}
        if "name" not in manifest and plugin_name is not None:
            manifest["name"] = plugin_name
        manifest, warnings = validate_plugin_manifest(manifest, require_name=False)
        candidates = _generic_skills(root, manifest.get("name"))

    skills = content.inspect_skills(candidates)
    mcp_servers, mcp_warnings = discover_mcp_servers(root, plugin_schema_version=schema_version)
    other_content, content_warnings = discover_other_content(
        root,
        skill_paths=[skill.path for skill in skills],
        plugin_json=manifest,
        claude_manifest=claude,
    )
    return PluginInspection(
        preview=PluginIntrospectionResult(
            detected_format=detected_format,
            plugin_name=manifest.get("name"),
            plugin_json=manifest,
            source_type=content.resolved.source_type,
            skills=[IntrospectedSkill(name=skill.name, path=skill.path) for skill in skills],
            mcp_servers=mcp_servers,
            recognized_unregistered_content=other_content,
            warnings=[*warnings, *mcp_warnings, *content_warnings],
        ),
        skills=skills,
    )
