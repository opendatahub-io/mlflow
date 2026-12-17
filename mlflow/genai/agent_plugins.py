from typing import Any

from mlflow.entities.agent_plugin import AgentPlugin
from mlflow.entities.agent_plugin_version import AgentPluginVersion
from mlflow.entities.mcp_access_endpoint import MCPAccessEndpoint
from mlflow.entities.skill_source import GitSource, OCISource, SkillSourceType, ZipSource
from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.sources import resolve_source_type
from mlflow.store.entities.paged_list import PagedList
from mlflow.tracking.client import MlflowClient
from mlflow.utils.agent_plugin_manifest import normalize_agent_plugin_manifest
from mlflow.utils.annotations import experimental
from mlflow.utils.validation import _validate_agent_plugin_mcp_servers


def _agent_plugin_version_fields(
    *, name, version, plugin_json, skills, mcp_servers, source, status, status_reason
):
    if status is None:
        raise MlflowException.invalid_parameter_value("Plugin status cannot be None.")
    if name is None and isinstance(plugin_json, dict):
        name = plugin_json.get("name")
    manifest = normalize_agent_plugin_manifest(
        name, plugin_json, version, packaged=source is not None
    )
    if skills is not None and not isinstance(skills, list):
        raise MlflowException.invalid_parameter_value("skills must be a list of Skill URIs.")
    _validate_agent_plugin_mcp_servers(mcp_servers)
    fields = {
        "name": name,
        "version": manifest["version"],
        "plugin_json": manifest,
        "skills": skills,
        "mcp_servers": mcp_servers,
        "status": status,
        "status_reason": status_reason,
    }
    if source is not None:
        resolved = resolve_source_type(source)
        if resolved.source_type == SkillSourceType.MLFLOW:
            if resolved.is_local or not resolved.source.startswith("mlflow-artifacts:/"):
                raise MlflowException.invalid_parameter_value(
                    "MLflow package sources require a stored mlflow-artifacts:/ URI."
                )
            # The server derives this type from the internal URI.
            fields["source"] = resolved.source
        else:
            fields.update(
                source_type=resolved.source_type.value,
                source=resolved.source,
                ref=resolved.ref,
                subpath=resolved.subpath,
            )
    return fields


@experimental(version="3.19.0")
def register_agent_plugin(
    *,
    plugin_json: dict[str, Any] | None = None,
    name: str | None = None,
    version: str | None = None,
    organization: str = "",
    skills: list[str] | None = None,
    mcp_servers: dict[str, MCPAccessEndpoint] | None = None,
    source: GitSource | OCISource | ZipSource | str | None = None,
    status: str = "active",
    status_reason: str | None = None,
) -> AgentPluginVersion:
    """
    Register an immutable Agent Plugin version, creating the parent if needed.

    Supply a manifest, or a name and semantic version to assemble a plugin. Skill URIs
    are resolved to concrete versions at registration. Existing MCP endpoints are
    referenced by ID, and new endpoints are created in the same transaction.
    Packaged versions require a manifest and a typed or unambiguous package source.

    Args:
        plugin_json: Plugin manifest. Its name and version must agree with explicit arguments.
        name: Registry name. Required when the manifest does not supply it.
        version: Semantic version. A short version such as ``"1.2"`` becomes ``"1.2.0"``.
        organization: Registry organization in the current workspace.
        skills: Member Skill URIs, such as ``skills:/@acme/review@prod`` or ``skills:/review/1``.
        mcp_servers: Map from member names to new endpoint configurations or existing endpoints.
        source: External Git, OCI, or ZIP package, or a stored ``mlflow-artifacts:/`` URI.
            Omit to assemble a plugin from member references.
        status: Initial lifecycle status, either ``"active"`` or ``"draft"``.
        status_reason: Optional explanation for a draft version.

    Returns:
        The registered version with its pinned Skill URIs and MCP endpoint IDs.

    Example:
        .. code-block:: python

            import mlflow

            plugin = mlflow.genai.register_agent_plugin(
                name="review-tools", version="1.0", skills=["skills:/review@prod"]
            )
    """
    fields = _agent_plugin_version_fields(
        name=name,
        version=version,
        plugin_json=plugin_json,
        skills=skills,
        mcp_servers=mcp_servers,
        source=source,
        status=status,
        status_reason=status_reason,
    )
    return MlflowClient()._tracking_client.store.register_agent_plugin(
        organization=organization, **fields
    )


@experimental(version="3.19.0")
def search_agent_plugins(
    *,
    filter_string: str | None = None,
    max_results: int = 100,
    order_by: list[str] | None = None,
    page_token: str | None = None,
) -> PagedList[AgentPlugin]:
    """
    Search Agent Plugins in the current workspace.

    Use a filter such as ``mcp_member_name = 'search'``. Pass the returned page's
    ``token`` with the same filter and ordering to retrieve subsequent pages.
    """
    return MlflowClient().search_agent_plugins(
        filter_string=filter_string,
        max_results=max_results,
        order_by=order_by,
        page_token=page_token,
    )
