from pathlib import Path

from mlflow.entities.mcp_access_endpoint import MCPAccessEndpoint
from mlflow.entities.plugin_introspection import PluginImportWarning
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugin_content.json_utils import json_pointer_path, read_json_object
from mlflow.genai.agent_plugin_content.validation import validate_stdio_paths
from mlflow.genai.skill_content.errors import invalid_content
from mlflow.utils.validation import (
    MAX_MCP_MEMBER_NAME_LENGTH,
    _validate_agent_plugin_mcp_servers,
)

_MCP_SCHEMA_VERSION = "1.0.0"
MCP_SCHEMA = f"https://agent-plugins.org/schemas/{_MCP_SCHEMA_VERSION}/mcp.schema.json"


def discover_mcp_servers(
    root: Path, *, plugin_schema_version: str | None = None
) -> tuple[dict[str, MCPAccessEndpoint], list[PluginImportWarning]]:
    """Inspect only standard root mcp.json using locally supported validation rules.

    Ambiguous or malformed JSON, an unsupported schema, or an invalid file envelope
    invalidates the file. A bad member invalidates only that entry. Configuration
    strings remain literal, and discovery never resolves servers or allocates IDs.
    """
    try:
        document = read_json_object(root, "mcp.json")
        if document is None:
            return {}, []
        if document.keys() != {"$schema", "mcpServers"}:
            raise invalid_content("mcp.json must contain exactly '$schema' and 'mcpServers'.")
        if document["$schema"] != MCP_SCHEMA:
            raise invalid_content(
                f"mcp.json must declare the locally supported schema {MCP_SCHEMA!r}."
            )
        if plugin_schema_version is not None and plugin_schema_version != _MCP_SCHEMA_VERSION:
            raise invalid_content(
                "The mcp.json schema version must match the plugin.json schema version."
            )
        if not isinstance(document["mcpServers"], dict):
            raise invalid_content("mcp.json.mcpServers must be an object.")
    except MlflowException as e:
        return {}, [PluginImportWarning("invalid_mcp_file", "mcp.json", e.message)]

    endpoints = {}
    warnings = []
    for name, config in sorted(document["mcpServers"].items()):
        try:
            if not isinstance(config, dict):
                raise invalid_content("MCP member configuration must be an object.")
            endpoint = MCPAccessEndpoint(client_config=config)
            _validate_agent_plugin_mcp_servers({name: endpoint})
            if config["type"] == "stdio":
                validate_stdio_paths(config)
        except MlflowException as e:
            path = (
                json_pointer_path("mcp.json", "mcpServers", name)
                if len(name) <= MAX_MCP_MEMBER_NAME_LENGTH
                else "mcp.json"
            )
            warnings.append(PluginImportWarning("invalid_mcp_entry", path, e.message))
        else:
            endpoints[name] = endpoint
    return endpoints, warnings
