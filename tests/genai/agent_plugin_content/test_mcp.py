import json
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import pytest

from mlflow.genai.agent_plugin_content.mcp import MCP_SCHEMA, discover_mcp_servers


def write_mcp(root, servers):
    (root / "mcp.json").write_text(
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": servers}), encoding="utf-8"
    )


@pytest.mark.parametrize("exists", [False, True])
def test_missing_or_empty_mcp_configuration(tmp_path, exists):
    if exists:
        write_mcp(tmp_path, {})

    endpoints, warnings = discover_mcp_servers(tmp_path)

    assert endpoints == {}
    assert warnings == []


@pytest.mark.parametrize(
    "data",
    [
        b"not-json private-secret",
        b"\xff",
        b"[]",
        b"null",
        b"{}",
        json.dumps({"mcpServers": {}}).encode(),
        json.dumps({"$schema": MCP_SCHEMA}).encode(),
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": []}).encode(),
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": None}).encode(),
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": {}, "extra": "private-secret"}).encode(),
        ('{"$schema":' + json.dumps(MCP_SCHEMA) + ',"mcpServers":{},"mcpServers":{}}').encode(),
        ('{"$schema":' + json.dumps(MCP_SCHEMA) + ',"mcpServers":{"x":NaN}}').encode(),
    ],
)
def test_malformed_file_has_one_warning_and_no_member_validation(tmp_path, data):
    (tmp_path / "mcp.json").write_bytes(data)

    with mock.patch(
        "mlflow.genai.agent_plugin_content.mcp._validate_agent_plugin_mcp_servers"
    ) as validate:
        endpoints, warnings = discover_mcp_servers(tmp_path)

    validate.assert_not_called()
    assert endpoints == {}
    assert len(warnings) == 1
    assert warnings[0].category == "invalid_mcp_file"
    assert warnings[0].path == "mcp.json"
    assert "private-secret" not in warnings[0].message
    assert str(tmp_path) not in warnings[0].message


@pytest.mark.parametrize(
    "schema",
    [
        None,
        1,
        {"private-secret": True},
        "",
        "https://example.com/private-secret.schema.json",
        "https://agent-plugins.org/schemas/2.0.0/mcp.schema.json",
        "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "http://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
        MCP_SCHEMA + "#fragment",
    ],
)
def test_unsupported_schema_does_not_fetch_or_guess_compatibility(tmp_path, schema):
    (tmp_path / "mcp.json").write_text(
        json.dumps({
            "$schema": schema,
            "mcpServers": {"valid": {"type": "stdio", "command": "node"}},
        })
    )

    with mock.patch("requests.get") as get:
        endpoints, warnings = discover_mcp_servers(tmp_path)

    get.assert_not_called()
    assert endpoints == {}
    assert len(warnings) == 1
    assert warnings[0].category == "invalid_mcp_file"
    assert "locally supported schema" in warnings[0].message
    assert "private-secret" not in warnings[0].message


@pytest.mark.parametrize(
    "config",
    [
        None,
        [],
        "private-secret",
        1,
        {},
        {"type": "unknown", "credential": "private-secret"},
        {"type": "streamable-http"},
        {"type": "streamable-http", "url": "http://example.com/private-secret"},
        {"type": "streamable-http", "url": "https://user:private-secret@example.com"},
        {"type": "streamable-http", "url": "https://example.com/#private-secret"},
        {"type": "streamable-http", "url": "https://example.com/%broken"},
        {"type": "streamable-http", "url": "https://example.com", "id": "private-secret"},
        {"type": "streamable-http", "url": "https://example.com", "endpoint_id": "private-secret"},
        {"type": "streamable-http", "url": "https://example.com", "server_name": "private-secret"},
        {
            "type": "streamable-http",
            "url": "https://example.com",
            "headers": {"Authorization": "private-secret"},
        },
        {
            "type": "sse",
            "url": "https://example.com",
            "headers": {"Proxy-Authorization": "private-secret"},
        },
        {
            "type": "sse",
            "url": "https://example.com",
            "headers": {"X-Test": "private-secret\r\nInjected: x"},
        },
        {
            "type": "sse",
            "url": "https://example.com",
            "headers": {"X-Test": "one", "x-test": "two"},
        },
        {"type": "sse", "url": "https://example.com", "headers": {"Bad Header": "private-secret"}},
        {"type": "sse", "url": "https://example.com", "headers": {"X-Test": 1}},
        {"type": "sse", "url": "https://example.com", "args": []},
        {"type": "stdio"},
        {"type": "stdio", "command": "node --private-secret"},
        {"type": "stdio", "command": "/private-secret/server"},
        {"type": "stdio", "command": "./../private-secret"},
        {"type": "stdio", "command": "${PLUGIN_ROOT}/private-secret"},
        {"type": "stdio", "command": "node", "args": [1]},
        {"type": "stdio", "command": "node", "env": {"PLUGIN_ROOT": "private-secret"}},
        {"type": "stdio", "command": "node", "env": {"TOKEN": 1}},
        {"type": "stdio", "command": "node", "cwd": "data"},
        {"type": "stdio", "command": "node", "cwd": "${PLUGIN_DATA}/../../private-secret"},
        {"type": "stdio", "command": "node", "headers": {"X-Test": "private-secret"}},
    ],
)
def test_invalid_member_is_skipped_without_losing_valid_siblings(tmp_path, config):
    valid = {"type": "streamable-http", "url": "https://example.com/mcp"}
    write_mcp(tmp_path, {"valid": valid, "invalid": config})

    endpoints, warnings = discover_mcp_servers(tmp_path)

    assert list(endpoints) == ["valid"]
    assert endpoints["valid"].client_config == valid
    assert endpoints["valid"].id is None
    assert len(warnings) == 1
    assert warnings[0].category == "invalid_mcp_entry"
    assert warnings[0].path == "mcp.json#/mcpServers/invalid"
    assert warnings[0].message
    assert "private-secret" not in warnings[0].message
    assert str(tmp_path) not in warnings[0].message


@pytest.mark.parametrize(
    "url",
    ["https://example.com/mcp", "http://localhost/mcp", "http://127.0.0.1/mcp", "http://[::1]/mcp"],
)
@pytest.mark.parametrize("transport", ["streamable-http", "sse"])
def test_http_transports_use_shared_validation_and_preserve_values(tmp_path, url, transport):
    config = {"type": transport, "url": url, "headers": {"X-Context": "${CONTEXT}"}}
    write_mcp(tmp_path, {"remote": config})

    endpoints, warnings = discover_mcp_servers(tmp_path)

    assert warnings == []
    assert endpoints["remote"].client_config == config
    assert endpoints["remote"].id is None
    assert endpoints["remote"].server_name is None
    assert endpoints["remote"].resolved_version is None


def test_stdio_configuration_is_literal_and_never_executed(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKEN", "private-secret")
    config = {
        "type": "stdio",
        "command": "./bin/../server",
        "args": ["${PLUGIN_ROOT}/server.js", "${UNRECOGNIZED}", "${PLUGIN_ROOT}/../../opaque"],
        "cwd": "${PLUGIN_DATA}/cache/../data",
        "env": {"TOKEN": "${TOKEN}", "OPAQUE": "${PLUGIN_DATA}/../../opaque"},
    }
    write_mcp(tmp_path, {"local": config})
    original = (tmp_path / "mcp.json").read_bytes()

    with (
        mock.patch("subprocess.Popen") as popen,
        mock.patch("subprocess.run") as run,
        mock.patch("mlflow.tracking.MlflowClient") as client,
        mock.patch("requests.get") as get,
    ):
        endpoints, warnings = discover_mcp_servers(tmp_path)

    popen.assert_not_called()
    run.assert_not_called()
    client.assert_not_called()
    get.assert_not_called()
    assert warnings == []
    assert endpoints["local"].client_config == config
    assert endpoints["local"].id is None
    assert endpoints["local"].server_alias is None
    assert endpoints["local"].server_version is None
    assert "private-secret" not in json.dumps(asdict(endpoints["local"]))
    endpoints["local"].client_config["args"].append("changed")
    assert (tmp_path / "mcp.json").read_bytes() == original


@pytest.mark.parametrize(
    ("name", "fragment"),
    [
        ("slash/~name", "slash~1~0name"),
        ("line\nbreak", "line%0Abreak"),
        ("space name", "space%20name"),
        ("é", "%C3%A9"),
    ],
)
def test_warning_locations_escape_member_names(tmp_path, name, fragment):
    write_mcp(tmp_path, {name: None})

    endpoints, warnings = discover_mcp_servers(tmp_path)

    assert endpoints == {}
    assert warnings[0].path == f"mcp.json#/mcpServers/{fragment}"


def test_member_name_limit_does_not_dump_overlong_names(tmp_path):
    name = "x" * 129
    write_mcp(tmp_path, {name: {"type": "stdio", "command": "node"}})

    endpoints, warnings = discover_mcp_servers(tmp_path)

    assert endpoints == {}
    assert warnings[0].category == "invalid_mcp_entry"
    assert warnings[0].path == "mcp.json"
    assert "at most 128 characters" in warnings[0].message
    assert name not in warnings[0].message


def test_member_and_warning_order_is_deterministic(tmp_path):
    servers = {
        "z": None,
        "b": {"type": "stdio", "command": "node"},
        "a": {},
        "c": {"type": "stdio", "command": "node"},
    }
    write_mcp(tmp_path, servers)
    first_endpoints, first_warnings = discover_mcp_servers(tmp_path)
    write_mcp(tmp_path, dict(reversed(list(servers.items()))))
    second_endpoints, second_warnings = discover_mcp_servers(tmp_path)

    assert list(first_endpoints) == list(second_endpoints) == ["b", "c"]
    assert first_warnings == second_warnings
    assert [warning.path for warning in first_warnings] == [
        "mcp.json#/mcpServers/a",
        "mcp.json#/mcpServers/z",
    ]


def test_mcp_read_error_is_a_file_warning_without_temp_path(tmp_path):
    write_mcp(tmp_path, {})

    with mock.patch.object(
        Path, "read_text", side_effect=PermissionError(13, "Access denied")
    ) as read:
        endpoints, warnings = discover_mcp_servers(tmp_path)

    read.assert_called_once_with(encoding="utf-8-sig")
    assert endpoints == {}
    assert warnings[0].category == "invalid_mcp_file"
    assert warnings[0].path == "mcp.json"
    assert "Access denied" in warnings[0].message
    assert str(tmp_path) not in warnings[0].message


def test_directory_shaped_mcp_file_is_reported(tmp_path):
    (tmp_path / "mcp.json").mkdir()

    endpoints, warnings = discover_mcp_servers(tmp_path)

    assert endpoints == {}
    assert warnings[0].category == "invalid_mcp_file"
    assert warnings[0].path == "mcp.json"
    assert "must be a regular file" in warnings[0].message
