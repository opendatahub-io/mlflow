import json
from pathlib import Path
from unittest import mock

import pytest

from mlflow.entities import IntrospectedSkill
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugin_content.adapters import inspect_plugin
from mlflow.genai.agent_plugin_content.inspection import load_plugin_content
from mlflow.genai.agent_plugin_content.mcp import MCP_SCHEMA
from mlflow.genai.agent_plugin_content.other_content import discover_other_content
from mlflow.genai.agent_plugin_content.validation import PLUGIN_SCHEMA
from mlflow.genai.skill_content.digest import compute_tree_digest


def test_retained_components_are_distinct_from_warnings_and_members(tmp_path):
    for directory in [
        "agents",
        "commands",
        "hooks",
        "scripts",
        "com.example.client",
        "unknown",
        "skills",
    ]:
        (tmp_path / directory).mkdir()
    (tmp_path / "README.md").write_text("Documentation")
    (tmp_path / "LICENSE").write_text("License")
    (tmp_path / ".mcp.json").write_bytes(b"not-json \xff")
    (tmp_path / ".lsp.json").write_text("not-json")
    original_digest = compute_tree_digest(tmp_path)

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.skills == []
    assert preview.mcp_servers == {}
    assert preview.recognized_unregistered_content == [
        ".lsp.json",
        ".mcp.json",
        "agents",
        "com.example.client",
        "commands",
        "hooks",
        "scripts",
    ]
    assert [(warning.category, warning.path) for warning in preview.warnings] == [
        ("unsupported_content", ".lsp.json"),
        ("unsupported_mcp_format", ".mcp.json"),
        ("unsupported_content", "agents"),
        ("unsupported_content", "com.example.client"),
        ("unsupported_content", "commands"),
        ("unsupported_content", "hooks"),
        ("unrecognized_content", "unknown"),
    ]
    assert compute_tree_digest(tmp_path) == original_digest


def test_claude_native_declarations_are_not_read_or_interpreted(tmp_path):
    claude = {
        "name": "plugin",
        "skills": ["./valid"],
        "mcpServers": {"native": {"command": "private-secret"}},
        "commands": "../../outside/private-secret",
        "hooks": {"command": "private-secret"},
        "future": "private-secret",
    }
    with mock.patch.object(Path, "read_text") as read:
        recognized, warnings = discover_other_content(
            tmp_path,
            skill_paths=[],
            plugin_json={"$schema": PLUGIN_SCHEMA, "name": "plugin"},
            claude_manifest=claude,
        )

    read.assert_not_called()
    assert recognized == [
        ".claude-plugin/plugin.json#/commands",
        ".claude-plugin/plugin.json#/hooks",
        ".claude-plugin/plugin.json#/mcpServers",
    ]
    assert [(warning.category, warning.path) for warning in warnings] == [
        ("unsupported_content", ".claude-plugin/plugin.json#/commands"),
        ("unrecognized_content", ".claude-plugin/plugin.json#/future"),
        ("unsupported_content", ".claude-plugin/plugin.json#/hooks"),
        ("unsupported_mcp_format", ".claude-plugin/plugin.json#/mcpServers"),
    ]
    assert all("private-secret" not in warning.message for warning in warnings)


@pytest.mark.parametrize("skill_path", ["custom/review", "custom/nested/review"])
def test_nested_skill_supporting_content_is_not_reported_as_components(tmp_path, skill_path):
    directory = tmp_path / skill_path
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text("---\nname: review\n---\nInstructions.")
    (directory / "unknown").mkdir()
    (directory / "unknown/data.txt").write_text("Supporting content")
    (directory / ".mcp.json").write_text("Native or supporting content")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.skills == [IntrospectedSkill("review", skill_path)]
    assert preview.mcp_servers == {}
    assert preview.recognized_unregistered_content == []
    assert preview.warnings == []


@pytest.mark.parametrize("detected_format", ["generic", "claude-code"])
def test_root_skill_still_reports_known_native_components(tmp_path, detected_format):
    (tmp_path / "SKILL.md").write_text("---\nname: review\n---\nInstructions.")
    for name in ["hooks", "unknown", "scripts"]:
        directory = tmp_path / name
        directory.mkdir()
        (directory / "data.txt").write_text("Retained content")
    (tmp_path / ".mcp.json").write_text("Native content is not parsed")
    if detected_format == "claude-code":
        (tmp_path / ".claude-plugin").mkdir()
        (tmp_path / ".claude-plugin/plugin.json").write_text('{"name": "plugin"}')
    original_digest = compute_tree_digest(tmp_path)

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.detected_format == detected_format
    assert preview.skills == [IntrospectedSkill("review", ".")]
    assert preview.mcp_servers == {}
    assert preview.recognized_unregistered_content == [".mcp.json", "hooks"]
    assert [(warning.category, warning.path) for warning in preview.warnings] == [
        ("unsupported_mcp_format", ".mcp.json"),
        ("unsupported_content", "hooks"),
    ]
    assert compute_tree_digest(tmp_path) == original_digest


@pytest.mark.parametrize("skill_path", ["tools/sk", "deep/tools/sk", "skills/sk"])
@pytest.mark.parametrize("detected_format", ["generic", "claude-code"])
def test_skill_containers_do_not_hide_sibling_components(tmp_path, skill_path, detected_format):
    directory = tmp_path / skill_path
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text("---\nname: review\n---\nInstructions.")
    (directory / ".mcp.json").write_text("Skill supporting content")
    (directory / "hooks").mkdir()
    (directory / "hooks/retained.txt").write_text("Skill supporting content")
    container = directory.parent
    for name in ["hooks", "scripts", "skipped"]:
        (container / name).mkdir()
        (container / name / "retained.txt").write_text("Content beside the Skill")
    (container / ".mcp.json").write_text("Native content is not parsed")
    if detected_format == "claude-code":
        (tmp_path / ".claude-plugin").mkdir()
        (tmp_path / ".claude-plugin/plugin.json").write_text(
            json.dumps({"name": "plugin", "skills": [f"./{skill_path}"]})
        )
    relative = container.relative_to(tmp_path).as_posix()
    original_digest = compute_tree_digest(tmp_path)

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.skills == [IntrospectedSkill("review", skill_path)]
    assert preview.mcp_servers == {}
    assert preview.recognized_unregistered_content == [
        f"{relative}/.mcp.json",
        f"{relative}/hooks",
        f"{relative}/scripts",
    ]
    assert [(warning.category, warning.path) for warning in preview.warnings] == [
        ("unsupported_mcp_format", f"{relative}/.mcp.json"),
        ("unsupported_content", f"{relative}/hooks"),
        ("unrecognized_content", f"{relative}/skipped"),
    ]
    assert compute_tree_digest(tmp_path) == original_digest


def test_mixed_members_keep_shared_names_and_only_read_root_mcp(tmp_path):
    skill = tmp_path / "skills" / "search"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: search\n---\nInstructions.")
    (skill / "mcp.json").write_text("Not a component file")
    (tmp_path / "plugin.json").write_text(json.dumps({"$schema": PLUGIN_SCHEMA, "name": "plugin"}))
    config = {"type": "streamable-http", "url": "https://example.com/mcp"}
    (tmp_path / "mcp.json").write_text(
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": {"search": config, "invalid": None}})
    )
    (tmp_path / ".mcp.json").write_text(
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": {"native": config}})
    )

    with load_plugin_content(str(tmp_path)) as content:
        inspection = inspect_plugin(content)

    assert inspection.preview.skills == [IntrospectedSkill("search", "skills/search")]
    assert list(inspection.preview.mcp_servers) == ["search"]
    assert inspection.preview.mcp_servers["search"].id is None
    assert inspection.preview.mcp_servers["search"].client_config == config
    assert inspection.preview.recognized_unregistered_content == [".mcp.json"]
    assert [(warning.category, warning.path) for warning in inspection.preview.warnings] == [
        ("invalid_mcp_entry", "mcp.json#/mcpServers/invalid"),
        ("unsupported_mcp_format", ".mcp.json"),
    ]
    assert inspection.skills[0].digest == compute_tree_digest(skill)
    assert not content.root.exists()


def test_claude_inline_mcp_does_not_override_standard_file(tmp_path):
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin/plugin.json").write_text(
        json.dumps({"name": "plugin", "mcpServers": {"search": {"command": "native"}}})
    )
    config = {"type": "stdio", "command": "node", "args": ["${PLUGIN_ROOT}/server.js"]}
    (tmp_path / "mcp.json").write_text(
        json.dumps({"$schema": MCP_SCHEMA, "mcpServers": {"search": config}})
    )

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert list(preview.mcp_servers) == ["search"]
    assert preview.mcp_servers["search"].client_config == config
    assert preview.recognized_unregistered_content == [".claude-plugin/plugin.json#/mcpServers"]
    assert preview.warnings[0].category == "unsupported_mcp_format"


@pytest.mark.parametrize("invalid_part", ["manifest", "skill", "symlink"])
def test_mcp_warnings_do_not_weaken_fatal_validation(tmp_path, invalid_part):
    (tmp_path / "plugin.json").write_text(
        json.dumps({
            "$schema": PLUGIN_SCHEMA,
            "name": "Invalid" if invalid_part == "manifest" else "plugin",
        })
    )
    (tmp_path / "mcp.json").write_text("malformed MCP file")
    if invalid_part == "skill":
        skill = tmp_path / "skills" / "review"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: invalid_name\n---\nInstructions.")
    elif invalid_part == "symlink":
        (tmp_path / "link").symlink_to(tmp_path / "plugin.json")

    with pytest.raises(
        MlflowException, match="Invalid agent plugin name|Invalid skill name|symbolic links"
    ):
        with load_plugin_content(str(tmp_path)) as content:
            inspect_plugin(content)


def test_bad_mcp_file_keeps_valid_skills(tmp_path):
    skill = tmp_path / "review"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: review\n---\nInstructions.")
    (tmp_path / "mcp.json").write_text("malformed MCP file")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.skills == [IntrospectedSkill("review", "review")]
    assert preview.mcp_servers == {}
    assert preview.warnings[0].category == "invalid_mcp_file"
