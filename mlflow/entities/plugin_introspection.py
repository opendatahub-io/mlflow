from dataclasses import dataclass, field
from typing import Any, Literal

from mlflow.entities.mcp_access_endpoint import MCPAccessEndpoint
from mlflow.entities.skill_source import SkillSourceType
from mlflow.utils.annotations import experimental


@experimental(version="3.18.1")
@dataclass(frozen=True)
class PluginImportWarning:
    """A recoverable problem located relative to the selected plugin root.

    A path may include a JSON Pointer URI fragment to identify a declaration.
    """

    category: str
    path: str
    message: str


@experimental(version="3.18.1")
@dataclass(frozen=True)
class IntrospectedSkill:
    """A discovered Skill whose path is relative to the selected plugin root."""

    name: str
    path: str


@experimental(version="3.18.1")
@dataclass
class PluginIntrospectionResult:
    """Read-only package preview, independent of the lifetime of downloaded content.

    ``plugin_json`` may lack a version until import supplies one. ``plugin_name`` is
    ``None`` when an adapter cannot infer it. MCP endpoints have no allocated ``id``;
    their configuration strings, including placeholders, remain unexpanded.
    An endpoint's ``workspace`` reflects the active client context or its default;
    it is not a server-assigned value or confirmation of workspace access.
    ``source_type`` is prospective: local directories would become ``mlflow`` uploads.
    ``recognized_unregistered_content`` lists retained component paths; inline
    declarations use JSON Pointer URI fragments. These are not registry members.
    """

    detected_format: Literal["agent-plugins", "claude-code", "generic"]
    plugin_name: str | None
    plugin_json: dict[str, Any]
    source_type: SkillSourceType
    skills: list[IntrospectedSkill] = field(default_factory=list)
    mcp_servers: dict[str, MCPAccessEndpoint] = field(default_factory=dict)
    recognized_unregistered_content: list[str] = field(default_factory=list)
    warnings: list[PluginImportWarning] = field(default_factory=list)
