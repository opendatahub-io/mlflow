import json
import shutil
import subprocess
import zipfile
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import pytest
from click.testing import CliRunner

import mlflow
from mlflow.cli import cli
from mlflow.entities import GitSource, IntrospectedSkill, SkillSourceType, ZipSource
from mlflow.exceptions import MlflowException
from mlflow.genai import introspect_agent_plugin
from mlflow.genai.agent_plugin_content.adapters import inspect_plugin
from mlflow.genai.agent_plugin_content.mcp import MCP_SCHEMA
from mlflow.genai.agent_plugin_content.validation import PLUGIN_SCHEMA
from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.store.artifact.local_artifact_repo import LocalArtifactRepository
from mlflow.tracking.client import MlflowClient
from mlflow.utils.workspace_context import WorkspaceContext


@pytest.fixture
def plugin_source(tmp_path):
    source = tmp_path / "source"
    root = source / "packages/plugin"
    skill = root / "skills/review"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: review\n---\nReview changes.\n")
    (root / "plugin.json").write_text(
        json.dumps({"$schema": PLUGIN_SCHEMA, "name": "review-tools", "version": "1"})
    )
    (root / "mcp.json").write_text(
        json.dumps({
            "$schema": MCP_SCHEMA,
            "mcpServers": {
                "review": {"type": "streamable-http", "url": "https://example.com/mcp"},
                "local": {
                    "type": "stdio",
                    "command": "./server",
                    "args": ["${PLUGIN_ROOT}/index", "${TOKEN}"],
                    "env": {"TOKEN": "${TOKEN}"},
                },
                "invalid": {
                    "type": "sse",
                    "url": "https://example.com/sse",
                    "headers": {"Authorization": "private-secret"},
                },
            },
        })
    )
    (root / ".mcp.json").write_text('{"native": {"command": "never-run"}}')
    (root / "scripts").mkdir()
    (root / "scripts/helper.py").write_text("raise RuntimeError('never-run')\n")
    (source / "plugin.json").write_text("Malformed marker outside the selected root")
    return source


@pytest.mark.parametrize("detected_format", ["agent-plugins", "claude-code", "generic"])
def test_sdk_cli_equivalence_and_read_only_preview(plugin_source, monkeypatch, detected_format):
    root = plugin_source / "packages/plugin"
    if detected_format != "agent-plugins":
        (root / "plugin.json").unlink()
    if detected_format == "claude-code":
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin/plugin.json").write_text(
            json.dumps({"name": "review-tools", "version": "1", "hooks": {"command": "never-run"}})
        )
    original_digest = compute_tree_digest(plugin_source)
    monkeypatch.setenv("TOKEN", "private-secret")
    with (
        mock.patch.object(MlflowClient, "__init__", return_value=None) as client,
        mock.patch("subprocess.Popen") as process,
        mock.patch("requests.sessions.Session.request") as request,
        mock.patch("mlflow.genai.agent_plugins.inspect_plugin", wraps=inspect_plugin) as inspect,
    ):
        preview = introspect_agent_plugin(source=str(plugin_source), subpath="packages/plugin")
        result = CliRunner().invoke(
            cli,
            [
                "agent-plugins",
                "introspect",
                "--source",
                str(plugin_source),
                "--subpath",
                "packages/plugin",
            ],
        )

    assert result.exit_code == 0
    assert result.stderr == ""
    assert json.loads(result.stdout) == json.loads(json.dumps(asdict(preview)))
    assert preview.detected_format == detected_format
    assert preview.plugin_name == (None if detected_format == "generic" else "review-tools")
    assert preview.source_type == SkillSourceType.MLFLOW
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]
    assert sorted(preview.mcp_servers) == ["local", "review"]
    assert all(endpoint.id is None for endpoint in preview.mcp_servers.values())
    assert preview.mcp_servers["local"].client_config["env"] == {"TOKEN": "${TOKEN}"}
    assert preview.mcp_servers["local"].client_config["args"] == [
        "${PLUGIN_ROOT}/index",
        "${TOKEN}",
    ]
    assert ".mcp.json" in preview.recognized_unregistered_content
    assert "scripts" in preview.recognized_unregistered_content
    assert ("invalid_mcp_entry", "mcp.json#/mcpServers/invalid") in [
        (warning.category, warning.path) for warning in preview.warnings
    ]
    assert "private-secret" not in result.stdout
    assert "private-secret" not in repr(preview)
    client.assert_not_called()
    process.assert_not_called()
    request.assert_not_called()
    assert inspect.call_count == 2
    for call in inspect.call_args_list:
        content = call.args[0]
        assert not content.root.exists()
        assert not content.archive.exists()
    assert compute_tree_digest(plugin_source) == original_digest


def test_env_file_notice_does_not_break_json_output(plugin_source, tmp_path):
    env_file = tmp_path / "settings.env"
    env_file.write_text("# Preview settings\n")
    source = str(plugin_source / "packages/plugin")

    result = CliRunner().invoke(
        cli, ["--env-file", str(env_file), "agent-plugins", "introspect", "--source", source]
    )
    preview = introspect_agent_plugin(source=source)

    assert result.exit_code == 0
    assert json.loads(result.stdout) == json.loads(json.dumps(asdict(preview)))
    assert result.stderr == f"Loaded environment variables from: {env_file}\n"


def _preview_sdk_and_cli(root):
    preview = introspect_agent_plugin(source=str(root))
    result = CliRunner().invoke(cli, ["agent-plugins", "introspect", "--source", str(root)])
    assert result.exit_code == 0
    assert json.loads(result.stdout) == json.loads(json.dumps(asdict(preview)))
    return preview


@pytest.mark.parametrize("schema_version", ["1.0.0", "1.1.0"])
def test_standard_mcp_schema_must_match_manifest_schema(plugin_source, schema_version):
    root = plugin_source / "packages/plugin"
    manifest = {
        "$schema": f"https://agent-plugins.org/schemas/{schema_version}/plugin.schema.json",
        "name": "review-tools",
        "version": "5.0.0",
    }
    (root / "plugin.json").write_text(json.dumps(manifest))

    preview = _preview_sdk_and_cli(root)

    assert preview.plugin_json == manifest
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]
    warnings = [w for w in preview.warnings if w.category.startswith("invalid_mcp")]
    if schema_version == "1.0.0":
        assert sorted(preview.mcp_servers) == ["local", "review"]
        assert [w.category for w in warnings] == ["invalid_mcp_entry"]
    else:
        assert preview.mcp_servers == {}
        assert [(w.category, w.path) for w in warnings] == [("invalid_mcp_file", "mcp.json")]
        assert "plugin.json" in warnings[0].message


@pytest.mark.parametrize("detected_format", ["agent-plugins", "claude-code"])
def test_skills_file_keeps_other_components(plugin_source, detected_format):
    root = plugin_source / "packages/plugin"
    if detected_format == "claude-code":
        (root / "plugin.json").unlink()
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin/plugin.json").write_text(
            json.dumps({"name": "review-tools", "skills": ["./extra"]})
        )
        (root / "skills").rename(root / "extra")
        expected_skills = [IntrospectedSkill("review", "extra/review")]
    else:
        shutil.rmtree(root / "skills")
        expected_skills = []
    (root / "skills").write_text("Not a directory")

    preview = _preview_sdk_and_cli(root)

    assert preview.detected_format == detected_format
    assert preview.skills == expected_skills
    assert sorted(preview.mcp_servers) == ["local", "review"]
    assert [w.category for w in preview.warnings if w.path == "skills"] == [
        "invalid_skills_location"
    ]


@pytest.mark.parametrize("mcp_contents", [None, "malformed", "valid"])
def test_zero_skill_preview_succeeds(tmp_path, mcp_contents):
    if mcp_contents is not None:
        body = (
            json.dumps({
                "$schema": MCP_SCHEMA,
                "mcpServers": {"tool": {"type": "stdio", "command": "./server"}},
            })
            if mcp_contents == "valid"
            else "invalid JSON"
        )
        (tmp_path / "mcp.json").write_text(body)

    preview = _preview_sdk_and_cli(tmp_path)
    assert preview.skills == []
    assert list(preview.mcp_servers) == (["tool"] if mcp_contents == "valid" else [])
    assert [warning.category for warning in preview.warnings] == (
        ["invalid_mcp_file"] if mcp_contents == "malformed" else []
    )


@pytest.mark.parametrize("workspace", [None, "team-a"])
def test_preview_endpoint_workspace_follows_client_context(plugin_source, workspace):
    source = str(plugin_source / "packages/plugin")
    with WorkspaceContext(workspace):
        preview = introspect_agent_plugin(source=source)
        result = CliRunner().invoke(cli, ["agent-plugins", "introspect", "--source", source])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == json.loads(json.dumps(asdict(preview)))
    for endpoint in preview.mcp_servers.values():
        assert endpoint.id is None
        assert endpoint.workspace == (workspace or "default")


@pytest.mark.parametrize(
    ("manifest", "detail"),
    [
        ({}, "plugin_json.name must be a string"),
        ({"name": "Invalid"}, "Invalid agent plugin name"),
        ({"name": "plugin", "version": "v1"}, "Invalid semantic version for plugin_json.version"),
        ({"name": "plugin", "description": 3}, "plugin_json.description must be a string"),
        ({"name": "plugin", "author": "Author"}, "plugin_json.author must be an object"),
        ({"name": "plugin", "keywords": "tools"}, "plugin_json.keywords must be a list"),
    ],
)
def test_claude_validation_errors_identify_source_manifest(tmp_path, manifest, detail):
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin/plugin.json").write_text(json.dumps(manifest))
    (tmp_path / "SKILL.md").write_text("---\nname: review\n---\nInstructions.")

    with pytest.raises(
        MlflowException, match=r"^Cannot adapt \.claude-plugin/plugin\.json:"
    ) as exc:
        introspect_agent_plugin(source=str(tmp_path))
    result = CliRunner().invoke(cli, ["agent-plugins", "introspect", "--source", str(tmp_path)])

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"
    assert detail in exc.value.message
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == f"Error: {exc.value.message}\n"
    assert str(tmp_path) not in result.stderr


@pytest.mark.parametrize("failure", ["manifest", "skill", "duplicate", "symlink"])
def test_fatal_errors_reach_sdk_and_cli(plugin_source, failure):
    root = plugin_source / "packages/plugin"
    if failure == "manifest":
        (root / "plugin.json").write_text('{"$schema": "https://agent-plugins.org/')
        message = "plugin.json must contain a valid JSON object"
    elif failure == "skill":
        (root / "skills/review/SKILL.md").write_text("---\nname: review\n")
        message = "frontmatter is not closed"
    elif failure == "duplicate":
        shutil.copytree(root / "skills/review", root / "skills/duplicate")
        message = "Duplicate Skill name"
    else:
        (root / "link").symlink_to(plugin_source / "plugin.json")
        message = "symbolic links"

    with pytest.raises(MlflowException, match=message) as error:
        introspect_agent_plugin(source=str(root))
    result = CliRunner().invoke(cli, ["agent-plugins", "introspect", "--source", str(root)])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert error.value.message in result.stderr
    assert "Traceback" not in result.stderr
    assert "mlflow-plugin-content-" not in result.stderr


@pytest.mark.parametrize(
    ("source", "kwargs", "message"),
    [
        (None, {}, "non-empty string"),
        ("", {}, "non-empty string"),
        ("https://example.com/package", {}, "Cannot infer the source type"),
        ("oci://example.com/package:v1", {"ref": "main"}, "applies to Git sources only"),
        (
            "https://example.com/package.git",
            {"subpath": "../outside"},
            r"must not contain '\.' or '\.\.' segments",
        ),
        (GitSource("https://example.com/package.git"), {"ref": "main"}, "typed source"),
        (ZipSource("https://example.com/package.zip"), {"subpath": "inside"}, "typed source"),
    ],
)
def test_invalid_source_options_fail_before_fetch(source, kwargs, message):
    with mock.patch("mlflow.genai.skill_content.fetchers._fetch_remote") as fetch:
        with pytest.raises(MlflowException, match=message):
            introspect_agent_plugin(source=source, **kwargs)
    fetch.assert_not_called()


def test_git_preview_reads_selected_revision(plugin_source):
    for args in [
        ["init", "-q"],
        ["add", "."],
        ["commit", "-qm", "Package"],
        ["tag", "preview"],
    ]:
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=plugin_source,
            check=True,
        )
    (plugin_source / "packages/plugin/plugin.json").write_text("Uncommitted invalid manifest")

    preview = introspect_agent_plugin(
        source=GitSource(plugin_source.as_uri(), ref="preview", subpath="packages/plugin")
    )

    assert preview.source_type == SkillSourceType.GIT
    assert preview.plugin_name == "review-tools"
    assert preview.plugin_json["version"] == "1.0.0"
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]


def test_zip_preview_extracts_selected_package(plugin_source, tmp_path):
    archive = tmp_path / "package.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in plugin_source.rglob("*"):
            if path.is_file():
                zipped.write(path, path.relative_to(plugin_source))

    def download(url, target, **kwargs):
        return Path(shutil.copyfile(archive, target))

    with mock.patch(
        "mlflow.genai.skill_content.fetchers.zip.download_with_budget", side_effect=download
    ) as fetch:
        preview = introspect_agent_plugin(
            source=ZipSource("https://example.com/package.zip", subpath="packages/plugin")
        )

    fetch.assert_called_once_with("https://example.com/package.zip", mock.ANY, max_bytes=mock.ANY)
    assert not fetch.call_args.args[1].parent.exists()
    assert preview.source_type == SkillSourceType.ZIP
    assert preview.plugin_name == "review-tools"
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]


@pytest.mark.parametrize(
    ("suffix", "subpath"),
    [
        ("", "c#-tools/wanted"),
        ("/c#-tools", "wanted"),
        ("/c#-tools/wanted", None),
        ("/c?-tools", "wanted"),
        ("/c?-tools/wanted", None),
    ],
)
def test_run_uri_cannot_select_a_different_plugin(tmp_path, suffix, subpath):
    for directory, name in [("c", "wrong-plugin"), ("c#-tools/wanted", "selected-plugin")]:
        root = tmp_path / directory
        root.mkdir(parents=True)
        (root / "plugin.json").write_text(json.dumps({"$schema": PLUGIN_SCHEMA, "name": name}))
    with mlflow.start_run() as run:
        mlflow.log_artifacts(str(tmp_path), artifact_path="external")
    source = f"runs:/{run.info.run_id}/external{suffix}"

    with pytest.raises(MlflowException, match="artifact path") as error:
        introspect_agent_plugin(source=source, subpath=subpath)
    assert error.value.error_code == "INVALID_PARAMETER_VALUE"
    args = ["agent-plugins", "introspect", "--source", source]
    if subpath:
        args.extend(["--subpath", subpath])
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "artifact path" in result.stderr


def test_run_download_preserves_leading_space_in_directory_name(plugin_source):
    plugin = plugin_source / "packages/plugin"
    (plugin / " docs").mkdir()
    (plugin / " docs/README.md").write_text("Plugin documentation")
    with mlflow.start_run() as run:
        mlflow.log_artifacts(str(plugin), artifact_path="packages/ plugin")

    preview = introspect_agent_plugin(source=f"runs:/{run.info.run_id}", subpath="packages/ plugin")
    assert preview.plugin_name == "review-tools"


def test_model_subpath_matches_full_artifact_uri(plugin_source):
    client = MlflowClient()
    client.create_registered_model("example")
    version = client.create_model_version("example", plugin_source.as_uri())
    source = f"models:/example/{version.version}"
    subpath = "packages/plugin"

    preview = introspect_agent_plugin(source=source, subpath=subpath)
    assert preview.plugin_name == "review-tools"
    assert preview == introspect_agent_plugin(source=f"{source}/{subpath}")
    result = CliRunner().invoke(
        cli, ["agent-plugins", "introspect", "--source", source, "--subpath", subpath]
    )
    assert result.exit_code == 0
    assert json.loads(result.stdout) == json.loads(json.dumps(asdict(preview)))


def test_existing_artifact_preview_downloads_without_mutations(plugin_source):
    source = "mlflow-artifacts:/external/package"
    original_digest = compute_tree_digest(plugin_source)

    def repository(artifact_uri, **kwargs):
        assert artifact_uri.startswith(source)
        relative = artifact_uri.removeprefix(source).lstrip("/")
        return LocalArtifactRepository(str(plugin_source / relative))

    with (
        mock.patch("mlflow.artifacts.get_artifact_repository", side_effect=repository) as listing,
        mock.patch(
            "mlflow.tracking.artifact_utils.get_artifact_repository", side_effect=repository
        ) as download,
        mock.patch.object(LocalArtifactRepository, "log_artifact") as upload_file,
        mock.patch.object(LocalArtifactRepository, "log_artifacts") as upload_tree,
        mock.patch.object(LocalArtifactRepository, "delete_artifacts") as delete,
        mock.patch("mlflow.genai.agent_plugins.inspect_plugin", wraps=inspect_plugin) as inspect,
    ):
        preview = introspect_agent_plugin(source=source, subpath="packages/plugin")

    listing.assert_any_call(artifact_uri=f"{source}/packages", tracking_uri=None)
    download.assert_called_once_with(
        artifact_uri=f"{source}/packages", tracking_uri=None, registry_uri=None
    )
    upload_file.assert_not_called()
    upload_tree.assert_not_called()
    delete.assert_not_called()
    inspect.assert_called_once()
    content = inspect.call_args.args[0]
    assert not content.root.exists()
    assert content.archive is None
    assert preview.source_type == SkillSourceType.MLFLOW
    assert preview.plugin_name == "review-tools"
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]
    assert compute_tree_digest(plugin_source) == original_digest
