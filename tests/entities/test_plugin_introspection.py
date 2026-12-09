import json
from dataclasses import asdict

from mlflow.entities import (
    IntrospectedSkill,
    MCPAccessEndpoint,
    PluginImportWarning,
    PluginIntrospectionResult,
    SkillSourceType,
)


def test_preview_serialization_preserves_uncreated_endpoints_and_relative_paths():
    config = {
        "type": "stdio",
        "command": "node",
        "args": ["${PLUGIN_ROOT}/server.js"],
        "env": {"DATA": "${PLUGIN_DATA}"},
    }
    result = PluginIntrospectionResult(
        detected_format="agent-plugins",
        plugin_name="plugin",
        plugin_json={"name": "plugin"},
        source_type=SkillSourceType.MLFLOW,
        skills=[IntrospectedSkill(name="review", path="skills/review")],
        mcp_servers={"server": MCPAccessEndpoint(client_config=config)},
        recognized_unregistered_content=["hooks"],
        warnings=[
            PluginImportWarning(category="unsupported_content", path="hooks", message="Skipped")
        ],
    )

    payload = json.loads(json.dumps(asdict(result)))

    assert payload["source_type"] == "mlflow"
    assert payload["skills"] == [{"name": "review", "path": "skills/review"}]
    assert payload["mcp_servers"]["server"]["id"] is None
    assert payload["mcp_servers"]["server"]["client_config"] == config
    assert payload["recognized_unregistered_content"] == ["hooks"]
    assert payload["warnings"] == [
        {"category": "unsupported_content", "path": "hooks", "message": "Skipped"}
    ]
