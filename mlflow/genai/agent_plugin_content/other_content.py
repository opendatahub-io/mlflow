import re
from pathlib import Path, PurePosixPath
from typing import Any

from mlflow.entities.plugin_introspection import PluginImportWarning
from mlflow.genai.agent_plugin_content.json_utils import json_pointer_path
from mlflow.genai.skill_content.errors import content_unreadable

_NATIVE_PATHS = frozenset({
    ".claude-plugin",
    ".lsp.json",
    ".mcp.json",
    "AGENTS.md",
    "CLAUDE.md",
    "SKILL.md",
    "agents",
    "commands",
    "hooks",
    "monitors",
    "output-styles",
    "themes",
    "workflows",
})
_CLAUDE_COMPONENT_FIELDS = frozenset({
    "agents",
    "commands",
    "experimental",
    "hooks",
    "lspServers",
    "mcpServers",
    "monitors",
    "outputStyles",
    "themes",
    "workflows",
})
_SUPPORT_DIRECTORIES = frozenset({
    "assets",
    "bin",
    "docs",
    "examples",
    "images",
    "lib",
    "references",
    "scripts",
    "tests",
})
_RESERVED_PATHS = frozenset({"plugin.json", "mcp.json", "skills", ".git", ".hg", ".svn"})
_EXTENSION_DIRECTORY = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")


def discover_other_content(
    root: Path,
    *,
    skill_paths: list[str],
    plugin_json: dict[str, Any],
    claude_manifest: dict[str, Any] | None = None,
) -> tuple[list[str], list[PluginImportWarning]]:
    """Report retained components outside discovered Skill trees.

    Descend through Skill containers, pruning each actual Skill directory. At a
    root Skill, still report known native components and extension directories,
    while treating other directories as supporting content. Elsewhere, known
    support directories are listed without warnings. Native components and
    client extension directories are listed with an explanation of their lack of
    registry membership. Unknown component directories produce warnings only;
    ordinary root files, such as documentation, remain package content silently.
    Claude declarations are reported without reading their referenced paths or
    interpreting inline settings. JSON Pointer fragments identify these fields.
    """
    recognized = []
    warnings = []
    skill_roots = set(skill_paths)
    skill_containers = {
        parent.as_posix() for path in skill_paths for parent in PurePosixPath(path).parents
    }
    root_is_skill = "." in skill_roots
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            children = sorted(directory.iterdir())
        except OSError as e:
            raise content_unreadable(directory.relative_to(root).as_posix(), e) from None
        for child in children:
            path = child.relative_to(root).as_posix()
            if path in skill_roots:
                continue
            if path in skill_containers:
                pending.append(child)
                continue
            if path in _RESERVED_PATHS or (root_is_skill and path == "SKILL.md"):
                continue
            if path == ".claude-plugin" and claude_manifest is not None:
                continue
            if child.name in _SUPPORT_DIRECTORIES and child.is_dir():
                if not root_is_skill:
                    recognized.append(path)
            elif child.name in _NATIVE_PATHS or (
                child.is_dir() and _EXTENSION_DIRECTORY.fullmatch(child.name)
            ):
                recognized.append(path)
                if child.name == ".mcp.json":
                    category = "unsupported_mcp_format"
                    message = (
                        "Harness-native MCP configuration is retained as package content, "
                        "not interpreted as standard MCP membership."
                    )
                else:
                    category = "unsupported_content"
                    message = "This component is retained as package content but is not registered."
                warnings.append(PluginImportWarning(category, path, message))
            elif child.is_dir() and not root_is_skill:
                warnings.append(
                    PluginImportWarning(
                        "unrecognized_content",
                        path,
                        "Unrecognized component directory is retained as package content "
                        "but is not registered.",
                    )
                )

    warnings.sort(key=lambda warning: warning.path)
    if claude_manifest is not None:
        fields = claude_manifest.keys() - plugin_json.keys() - {"skills", "$schema"}
        for field in sorted(fields):
            path = json_pointer_path(".claude-plugin/plugin.json", field)
            if field in _CLAUDE_COMPONENT_FIELDS:
                recognized.append(path)
                category = (
                    "unsupported_mcp_format" if field == "mcpServers" else "unsupported_content"
                )
            else:
                category = "unrecognized_content"
            warnings.append(
                PluginImportWarning(
                    category,
                    path,
                    "This Claude Code declaration is retained in the source manifest "
                    "but is not interpreted or registered by MLflow.",
                )
            )
    return sorted(recognized), warnings
