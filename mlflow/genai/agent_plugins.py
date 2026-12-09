from mlflow.entities.plugin_introspection import PluginIntrospectionResult
from mlflow.entities.skill_source import GitSource, OCISource, ZipSource
from mlflow.genai.agent_plugin_content.adapters import inspect_plugin
from mlflow.genai.agent_plugin_content.inspection import load_plugin_content
from mlflow.utils.annotations import experimental


@experimental(version="3.18.1")
def introspect_agent_plugin(
    *,
    source: GitSource | OCISource | ZipSource | str,
    ref: str | None = None,
    subpath: str | None = None,
) -> PluginIntrospectionResult:
    """Preview an Agent Plugin package without registering or uploading content.

    Selects a standard Agent Plugins manifest before a Claude Code manifest, then
    falls back to generic Skill discovery. A malformed selected manifest, invalid
    Skill, or unsafe filesystem path raises an error. Invalid standard MCP files
    or entries produce structured warnings; valid sibling entries remain in the
    preview. MCP commands are not executed and configuration strings, including
    credential placeholders, are not expanded.

    Args:
        source: Required local directory, Git, OCI, ZIP, or existing MLflow artifact
            source. Typed sources disambiguate remote URLs. Plain remote strings use
            source inference, such as a ``.git`` or ``.zip`` URL, an ``oci://`` image,
            or an ``mlflow-artifacts:/`` URI. Remote content uses the caller's
            credentials; ZIP URLs must be publicly accessible. There is no implicit
            current-directory default.
        ref: Git branch, tag, or commit for a plain-string Git source. For a
            ``GitSource``, set its ``ref`` field instead.
        subpath: Directory within a plain-string source to inspect as the plugin
            root. For typed sources, set their ``subpath`` field instead. Member
            paths in the result are relative to this selected root.

    Returns:
        A detached preview containing the detected format, canonical manifest,
        discovered Skills, uncreated MCP endpoints, retained content, warnings,
        and prospective source type. An unnamed generic package has
        ``plugin_name=None``. A version is not required for preview. Local sources
        have prospective type ``mlflow`` but are not uploaded. Temporary content
        is removed before returning; the result remains usable afterward.

    Example:
        .. code-block:: python

            import mlflow

            preview = mlflow.genai.introspect_agent_plugin(source="./review-tools")
            for skill in preview.skills:
                print(skill.name, skill.path)
            for warning in preview.warnings:
                print(warning.category, warning.path, warning.message)
    """
    with load_plugin_content(source, ref=ref, subpath=subpath) as content:
        return inspect_plugin(content).preview
