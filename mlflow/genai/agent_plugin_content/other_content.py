import re
from pathlib import Path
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
    """Report retained top-level components outside the discovered Skill trees.

    Known support directories are listed without warnings. Native components and
    client extension directories are listed with an explanation of their lack of
    registry membership. Unknown component directories produce warnings only;
    ordinary root files, such as documentation, remain package content silently.
    Claude declarations are reported without reading their referenced paths or
    interpreting inline settings. JSON Pointer fragments identify these fields.
    """
    recognized = []
    warnings = []
    skill_containers = {path.split("/", 1)[0] for path in skill_paths}
    if "." not in skill_containers:
        try:
            children = sorted(root.iterdir())
        except OSError as e:
            raise content_unreadable(".", e) from None
        for child in children:
            path = child.name
            if path in _RESERVED_PATHS or path in skill_containers:
                continue
            if path == ".claude-plugin" and claude_manifest is not None:
                continue
            if path in _SUPPORT_DIRECTORIES and child.is_dir():
                recognized.append(path)
            elif path in _NATIVE_PATHS or (child.is_dir() and _EXTENSION_DIRECTORY.fullmatch(path)):
                recognized.append(path)
                if path == ".mcp.json":
                    category = "unsupported_mcp_format"
                    message = (
                        "Harness-native MCP configuration is retained as package content, "
                        "not interpreted as standard MCP membership."
                    )
                else:
                    category = "unsupported_content"
                    message = "This component is retained as package content but is not registered."
                warnings.append(PluginImportWarning(category, path, message))
            elif child.is_dir():
                warnings.append(
                    PluginImportWarning(
                        "unrecognized_content",
                        path,
                        "Unrecognized component directory is retained as package content "
                        "but is not registered.",
                    )
                )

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
