import json
import re
import unicodedata
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import git
import pytest

from mlflow.entities import IntrospectedSkill
from mlflow.entities.skill_source import GitSource, SkillSourceType
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugin_content.adapters import inspect_plugin
from mlflow.genai.agent_plugin_content.inspection import PluginContent, load_plugin_content
from mlflow.genai.agent_plugin_content.mcp import MCP_SCHEMA
from mlflow.genai.agent_plugin_content.validation import PLUGIN_SCHEMA
from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.genai.skill_content.sources import ResolvedSource


def write_manifest(root, manifest, path="plugin.json"):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest), encoding="utf-8")


def write_skill(root, path, name=None):
    directory = root / path
    directory.mkdir(parents=True, exist_ok=True)
    header = f"---\nname: {name}\ndescription: Description of {name}\n---\n" if name else ""
    (directory / "SKILL.md").write_text(header + "Instructions.\n", encoding="utf-8")


@pytest.mark.parametrize("path", ["skills/demo/skill.md", "Skills/demo/SKILL.md"])
def test_standard_markers_require_exact_case(tmp_path, path):
    write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "plugin"})
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_text("---\nname: demo\n---\nInstructions.")
    write_manifest(
        tmp_path,
        {"$schema": MCP_SCHEMA, "mcpServers": {"tool": {"type": "stdio", "command": "./tool"}}},
        "MCP.json",
    )

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.detected_format == "agent-plugins"
    assert preview.skills == []
    assert preview.mcp_servers == {}


@pytest.mark.parametrize(
    "path", ["Plugin.json", ".Claude-plugin/plugin.json", ".claude-plugin/Plugin.json"]
)
def test_manifest_with_wrong_case_does_not_select_adapter(tmp_path, path):
    write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "plugin"}, path)

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.detected_format == "generic"
    assert preview.plugin_name is None


def test_standard_precedence_fixed_locations_and_detached_metadata(tmp_path):
    manifest = {
        "$schema": PLUGIN_SCHEMA,
        "name": "standard",
        "version": "1.2",
        "extensions": ["preserved"],
        "skills": ["custom"],
        "future": {"nested": [1]},
    }
    write_manifest(tmp_path, manifest)
    write_skill(tmp_path, "skills/folder", "declared")
    write_skill(tmp_path, "skills/folder/nested", "invalid_name")
    write_skill(tmp_path, "skills/group/nested", "invalid_name")
    write_skill(tmp_path, "custom", "invalid_name")
    write_skill(tmp_path, ".", "invalid_name")
    write_manifest(tmp_path, {}, ".claude-plugin/plugin.json")
    (tmp_path / ".claude-plugin/plugin.json").write_text("not JSON")
    original_digest = compute_tree_digest(tmp_path)

    with load_plugin_content(str(tmp_path)) as content:
        inspection = inspect_plugin(content, plugin_name="unused")

    preview = inspection.preview
    assert preview.detected_format == "agent-plugins"
    assert preview.plugin_name == "standard"
    assert preview.source_type == SkillSourceType.MLFLOW
    assert preview.plugin_json == manifest | {"version": "1.2.0"}
    assert preview.skills == [IntrospectedSkill("declared", "skills/folder")]
    assert [(warning.category, warning.path) for warning in preview.warnings] == [
        ("unknown_manifest_field", "plugin.json"),
        ("unknown_manifest_field", "plugin.json"),
        ("invalid_extensions", "plugin.json"),
        ("unsupported_content", ".claude-plugin"),
        ("unsupported_content", "SKILL.md"),
        ("unrecognized_content", "custom"),
        ("unrecognized_content", "skills/group"),
    ]
    [member] = inspection.skills
    assert member.name == "declared"
    assert member.description == "Description of declared"
    assert member.digest == compute_tree_digest(tmp_path / "skills/folder")
    assert not content.root.exists()
    assert json.loads(json.dumps(asdict(preview)))["skills"] == [
        {"name": "declared", "path": "skills/folder"}
    ]
    preview.plugin_json["future"]["nested"].append(2)
    assert json.loads((tmp_path / "plugin.json").read_text()) == manifest
    assert compute_tree_digest(tmp_path) == original_digest


@pytest.mark.parametrize(
    "schema",
    [
        PLUGIN_SCHEMA,
        "https://agent-plugins.org/schemas/v99.0.0/plugin.schema.json",
        "HTTP://Agent-Plugins.org/schemas/2.0.0/plugin.schema.json#",
    ],
)
def test_standard_schema_versions_and_zero_members(tmp_path, schema):
    write_manifest(tmp_path, {"$schema": schema, "name": "plugin"})

    with load_plugin_content(str(tmp_path)) as content:
        inspection = inspect_plugin(content)

    assert inspection.preview.detected_format == "agent-plugins"
    assert inspection.preview.plugin_json == {"$schema": schema, "name": "plugin"}
    assert inspection.skills == []


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({}, "name must be a string"),
        ({"name": None}, "name must be a string"),
        ({"name": "Invalid"}, "Invalid agent plugin name"),
        ({"name": "plugin", "version": "release"}, "Invalid semantic version"),
        ({"name": "plugin", "version": None}, "version must be a string"),
        ({"name": "plugin", "keywords": [1]}, "keywords must be a list of strings"),
        ({"name": "plugin", "author": "someone"}, "author must be an object"),
    ],
)
def test_invalid_standard_manifest_never_falls_back(tmp_path, fields, message):
    write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, **fields})
    write_manifest(tmp_path, {"name": "claude"}, ".claude-plugin/plugin.json")
    write_skill(tmp_path, "generic", "valid")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match=message) as exc:
            inspect_plugin(content, plugin_name="override")

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"


def test_root_manifest_with_utf8_bom_is_rejected_before_import(tmp_path):
    manifest = {"$schema": PLUGIN_SCHEMA, "name": "plugin", "version": "1.0.0"}
    (tmp_path / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8-sig")
    write_manifest(tmp_path, {"name": "claude"}, ".claude-plugin/plugin.json")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match=r"plugin\.json.*byte order mark"):
            inspect_plugin(content)


@pytest.mark.parametrize("path", ["plugin.json", ".claude-plugin/plugin.json"])
@pytest.mark.parametrize(
    "data",
    [b"{", b"[]", b"null", b"\xff", b'{"name":"first","name":"second"}', b'{"name":NaN}'],
)
def test_malformed_manifest_is_fatal(tmp_path, path, data):
    target = tmp_path / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    write_skill(tmp_path, "generic", "valid")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match=re.escape(path)) as exc:
            inspect_plugin(content)

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"
    assert str(content.root) not in exc.value.message


@pytest.mark.parametrize("schema", [None, "", 1, "https://[invalid/schema", PLUGIN_SCHEMA + "#/x"])
def test_invalid_standard_marker_cannot_select_claude(tmp_path, schema):
    write_manifest(tmp_path, {"$schema": schema, "name": "plugin"})
    write_manifest(tmp_path, {"name": "claude"}, ".claude-plugin/plugin.json")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match="schema"):
            inspect_plugin(content)


@pytest.mark.parametrize("has_claude", [False, True])
def test_unrelated_schema_metadata_is_not_interpreted(tmp_path, has_claude):
    write_manifest(tmp_path, {"$schema": "https://example.com/schema", "name": 1, "version": []})
    if has_claude:
        write_manifest(tmp_path, {"name": "claude"}, ".claude-plugin/plugin.json")
    write_skill(tmp_path, "skills/review", "review")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.detected_format == ("claude-code" if has_claude else "generic")
    assert preview.plugin_json == (
        {"$schema": PLUGIN_SCHEMA, "name": "claude"} if has_claude else {"$schema": PLUGIN_SCHEMA}
    )
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]


def test_claude_metadata_translation_and_precedence(tmp_path):
    metadata = {
        "name": "claude",
        "version": "2.1",
        "description": "Plugin description",
        "author": {"name": "Author", "email": "author@example.com", "url": "https://example.com"},
        "homepage": "https://example.com/docs",
        "repository": "https://example.com/repo.git",
        "license": "MIT",
        "keywords": ["review"],
    }
    write_manifest(tmp_path, {"name": "claude", "version": "2.1"})
    native = {
        **metadata,
        "commands": "./commands/",
        "hooks": {"command": "never-execute"},
        "mcpServers": {"native": {"command": "node", "args": ["${CLAUDE_PLUGIN_ROOT}/server.js"]}},
    }
    write_manifest(tmp_path, native, ".claude-plugin/plugin.json")
    write_skill(tmp_path, "skills/review")
    write_skill(tmp_path, "elsewhere", "invalid_name")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content, plugin_name="override").preview

    assert preview.detected_format == "claude-code"
    assert preview.plugin_name == "claude"
    assert preview.plugin_json == {"$schema": PLUGIN_SCHEMA, **metadata, "version": "2.1.0"}
    assert preview.skills == [IntrospectedSkill("review", "skills/review")]
    assert preview.mcp_servers == {}
    assert json.loads((tmp_path / ".claude-plugin/plugin.json").read_text()) == native


@pytest.mark.parametrize("name", [None, "Invalid", "bad_name"])
def test_invalid_claude_name_is_not_replaced_by_fallback(tmp_path, name):
    write_manifest(tmp_path, {"name": name}, ".claude-plugin/plugin.json")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match="name"):
            inspect_plugin(content, plugin_name="valid")


def test_claude_custom_paths_are_additive_and_deduplicated(tmp_path):
    write_manifest(
        tmp_path,
        {
            "name": "claude",
            "skills": ["./skills/", "./skills/default", "./extra/direct", "./additional/"],
        },
        ".claude-plugin/plugin.json",
    )
    write_skill(tmp_path, "skills/default")
    write_skill(tmp_path, "extra/direct", "declared")
    write_skill(tmp_path, "extra/direct/nested", "invalid_name")
    write_skill(tmp_path, "additional/legacy")
    write_skill(tmp_path, "additional/group/nested", "invalid_name")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.skills == [
        IntrospectedSkill("legacy", "additional/legacy"),
        IntrospectedSkill("declared", "extra/direct"),
        IntrospectedSkill("default", "skills/default"),
    ]


@pytest.mark.parametrize("snapshot", [False, True])
@pytest.mark.parametrize("skill_path", ["skills/café", "équipe/café"])
def test_claude_unicode_paths_match_materialized_tree(tmp_path, snapshot, skill_path):
    declared_paths = [unicodedata.normalize(form, skill_path) for form in ("NFD", "NFC")]
    write_skill(tmp_path, declared_paths[0], "review")
    write_manifest(
        tmp_path,
        {"name": "claude", "skills": [f"./{path}" for path in declared_paths]},
        ".claude-plugin/plugin.json",
    )
    context = (
        load_plugin_content(str(tmp_path))
        if snapshot
        else nullcontext(
            PluginContent(
                root=tmp_path,
                resolved=ResolvedSource(SkillSourceType.GIT, "https://example.com/plugin.git"),
            )
        )
    )

    with context as content:
        actual_path = next(content.root.rglob("SKILL.md")).parent.relative_to(content.root)
        preview = inspect_plugin(content).preview

    assert preview.skills == [IntrospectedSkill("review", actual_path.as_posix())]


def test_claude_skill_path_rejects_wrong_case(tmp_path):
    write_skill(tmp_path, "Extra/demo", "demo")
    write_manifest(
        tmp_path, {"name": "claude", "skills": "./extra/demo"}, ".claude-plugin/plugin.json"
    )

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match="does not exist") as exc:
            inspect_plugin(content)

    assert exc.value.error_code == "RESOURCE_DOES_NOT_EXIST"


@pytest.mark.parametrize("forms", [("NFC", "NFD"), ("NFD", "NFC")])
def test_claude_unicode_path_rejects_ambiguous_matches(tmp_path, forms):
    write_skill(tmp_path, "café", "review")
    write_manifest(tmp_path, {"name": "claude", "skills": "./café"}, ".claude-plugin/plugin.json")
    content = PluginContent(
        root=tmp_path,
        resolved=ResolvedSource(SkillSourceType.MLFLOW, "mlflow-artifacts:/external/plugin"),
    )
    # Simulate distinct entries on filesystems that collapse Unicode-equivalent names.
    entries = [tmp_path / unicodedata.normalize(form, "café") for form in forms]
    with mock.patch.object(Path, "iterdir", autospec=True, return_value=iter(entries)) as listing:
        with pytest.raises(MlflowException, match="skills path .* is ambiguous"):
            inspect_plugin(content)

    listing.assert_called_once_with(tmp_path.resolve())


def test_claude_unicode_path_does_not_follow_links(tmp_path):
    package = tmp_path / "plugin"
    outside = tmp_path / "outside"
    write_skill(outside, "review", "review")
    write_manifest(
        package,
        {"name": "claude", "skills": f"./{unicodedata.normalize('NFD', 'équipe')}/review"},
        ".claude-plugin/plugin.json",
    )

    with load_plugin_content(str(package)) as content:
        # Add the link after acquisition to exercise the adapter's containment check.
        (content.root / "équipe").symlink_to(outside, target_is_directory=True)
        with pytest.raises(MlflowException, match="symbolic link"):
            inspect_plugin(content)


@pytest.mark.parametrize("paths", ["./extra", ["./extra/"], []])
def test_claude_single_or_list_custom_paths_keep_defaults(tmp_path, paths):
    write_manifest(tmp_path, {"name": "claude", "skills": paths}, ".claude-plugin/plugin.json")
    write_skill(tmp_path, "skills/default")
    write_skill(tmp_path, "extra/direct")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    expected = [IntrospectedSkill("default", "skills/default")]
    if paths:
        expected.insert(0, IntrospectedSkill("direct", "extra/direct"))
    assert preview.skills == expected


@pytest.mark.parametrize("paths", [None, 1, {}, [None], ["./extra", 1]])
def test_invalid_claude_skill_path_shapes(tmp_path, paths):
    write_manifest(tmp_path, {"name": "claude", "skills": paths}, ".claude-plugin/plugin.json")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match="skills must be a path or a list of paths"):
            inspect_plugin(content)


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("", "must start with"),
        ("extra", "must start with"),
        ("/absolute", "must start with"),
        ("../outside", "must start with"),
        ("${CLAUDE_PLUGIN_ROOT}/extra", "must start with"),
        ("./../outside", "must not contain '.' or '..'"),
        ("./a/../b", "must not contain '.' or '..'"),
        ("./a\\b", "must use forward slashes"),
        ("./a\x00", "must not contain control characters"),
        ("./a//b", "noncanonical path"),
        ("./ extra", "noncanonical path"),
    ],
)
def test_unsafe_claude_skill_paths_are_fatal(tmp_path, path, message):
    write_manifest(tmp_path, {"name": "claude", "skills": path}, ".claude-plugin/plugin.json")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match=re.escape(message)) as exc:
            inspect_plugin(content)

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"


@pytest.mark.parametrize("is_file", [False, True])
def test_claude_custom_path_must_exist_and_be_a_directory(tmp_path, is_file):
    write_manifest(tmp_path, {"name": "claude", "skills": "./extra"}, ".claude-plugin/plugin.json")
    if is_file:
        (tmp_path / "extra").write_text("file")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(
            MlflowException, match="must point to a directory" if is_file else "does not exist"
        ) as exc:
            inspect_plugin(content)

    assert exc.value.error_code == (
        "INVALID_PARAMETER_VALUE" if is_file else "RESOURCE_DOES_NOT_EXIST"
    )


@pytest.mark.parametrize("selection", ["implicit", ".", "./", "disabled"])
def test_claude_root_skill_discovery(tmp_path, selection):
    manifest = {"name": "claude"}
    if selection != "implicit":
        manifest["skills"] = [] if selection == "disabled" else selection
    write_manifest(tmp_path, manifest, ".claude-plugin/plugin.json")
    write_skill(tmp_path, ".")

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content).preview

    assert preview.skills == ([] if selection == "disabled" else [IntrospectedSkill("claude", ".")])


def test_empty_default_skills_directory_disables_claude_root_fallback(tmp_path):
    write_manifest(tmp_path, {"name": "claude"}, ".claude-plugin/plugin.json")
    write_skill(tmp_path, ".", "root-skill")
    (tmp_path / "skills").mkdir()

    with load_plugin_content(str(tmp_path)) as content:
        assert (content.root / "skills").is_dir()
        preview = inspect_plugin(content).preview

    assert preview.skills == []


@pytest.mark.parametrize("path", ["plugin.json", ".claude-plugin/plugin.json", "skills/a/SKILL.md"])
@pytest.mark.parametrize("empty", [False, True])
def test_directory_shaped_manifests_are_fatal(tmp_path, path, empty):
    directory = tmp_path / path
    directory.mkdir(parents=True)
    if not empty:
        (directory / "child.txt").write_text("Supporting content")
    if path.startswith("skills/"):
        write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "plugin"})

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match=re.escape(f"{path} must be a regular file")):
            inspect_plugin(content)


def test_empty_declared_claude_skill_directory_is_valid(tmp_path):
    write_manifest(tmp_path, {"name": "claude", "skills": "./extra"}, ".claude-plugin/plugin.json")
    (tmp_path / "extra").mkdir()

    with load_plugin_content(str(tmp_path)) as content:
        assert inspect_plugin(content).skills == []


def test_generic_recursion_prunes_skill_roots_and_uses_directory_fallback(tmp_path):
    write_skill(tmp_path, "a/nested/legacy")
    write_skill(tmp_path, "a/nested/legacy/supporting", "invalid_name")
    write_skill(tmp_path, "b/UpperCase", "declared")

    with load_plugin_content(str(tmp_path)) as content:
        inspection = inspect_plugin(content)

    assert inspection.preview.detected_format == "generic"
    assert inspection.preview.plugin_name is None
    assert inspection.preview.plugin_json == {"$schema": PLUGIN_SCHEMA}
    assert inspection.preview.skills == [
        IntrospectedSkill("legacy", "a/nested/legacy"),
        IntrospectedSkill("declared", "b/UpperCase"),
    ]
    assert inspection.skills[0].description is None


def test_generic_schema_less_metadata_is_preserved(tmp_path):
    manifest = {"name": "legacy", "version": "1", "description": "Description", "future": [1]}
    write_manifest(tmp_path, manifest)

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content, plugin_name="unused").preview

    assert preview.detected_format == "generic"
    assert preview.plugin_json == {"$schema": PLUGIN_SCHEMA, **manifest, "version": "1.0.0"}
    assert preview.warnings[0].category == "unknown_manifest_field"


@pytest.mark.parametrize("manifest", [{}, {"version": "1.2"}])
@pytest.mark.parametrize("plugin_name", [None, "explicit"])
def test_generic_preview_can_wait_for_import_time_name(tmp_path, manifest, plugin_name):
    write_manifest(tmp_path, manifest)

    with load_plugin_content(str(tmp_path)) as content:
        preview = inspect_plugin(content, plugin_name=plugin_name).preview

    assert preview.plugin_name == plugin_name
    expected = {"$schema": PLUGIN_SCHEMA}
    if plugin_name:
        expected["name"] = plugin_name
    if "version" in manifest:
        expected["version"] = "1.2.0"
    assert preview.plugin_json == expected
    assert preview.skills == []


@pytest.mark.parametrize("plugin_name", [None, "explicit"])
def test_generic_root_skill_never_uses_temporary_directory_name(tmp_path, plugin_name):
    write_skill(tmp_path, ".")

    with load_plugin_content(str(tmp_path)) as content:
        if plugin_name is None:
            with pytest.raises(MlflowException, match="must declare a 'name'"):
                inspect_plugin(content)
        else:
            preview = inspect_plugin(content, plugin_name=plugin_name).preview
            assert preview.skills == [IntrospectedSkill("explicit", ".")]


@pytest.mark.parametrize("format", ["agent-plugins", "claude-code", "generic"])
@pytest.mark.parametrize("problem", ["duplicate", "invalid_name", "malformed"])
def test_discovered_skill_errors_are_fatal_for_every_adapter(tmp_path, format, problem):
    if format == "agent-plugins":
        write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "plugin"})
    elif format == "claude-code":
        write_manifest(tmp_path, {"name": "plugin"}, ".claude-plugin/plugin.json")
    write_skill(tmp_path, "skills/first", "same")
    write_skill(tmp_path, "skills/second", "invalid_name" if problem == "invalid_name" else "same")
    if problem == "malformed":
        (tmp_path / "skills/second/SKILL.md").write_text("---\nname: unclosed")
    message = {
        "duplicate": "Duplicate Skill name",
        "invalid_name": "Invalid skill name",
        "malformed": "frontmatter is not closed",
    }[problem]

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match=message):
            inspect_plugin(content)


def test_standard_skill_names_are_not_synthesized(tmp_path):
    write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "plugin"})
    write_skill(tmp_path, "skills/legacy")

    with load_plugin_content(str(tmp_path)) as content:
        with pytest.raises(MlflowException, match="must declare a 'name'"):
            inspect_plugin(content)


@pytest.mark.parametrize("format", ["agent-plugins", "claude-code", "generic"])
def test_mcp_only_packages_do_not_execute_other_components(tmp_path, format):
    metadata = {"name": "plugin"}
    if format == "agent-plugins":
        write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, **metadata})
    elif format == "claude-code":
        write_manifest(tmp_path, metadata, ".claude-plugin/plugin.json")
    config = {"type": "stdio", "command": "node", "args": ["${PLUGIN_ROOT}/server.js"]}
    write_manifest(tmp_path, {"$schema": MCP_SCHEMA, "mcpServers": {"tool": config}}, "mcp.json")
    (tmp_path / ".mcp.json").write_text('{"command":"do-not-execute"}')
    original_digest = compute_tree_digest(tmp_path)

    with (
        mock.patch("mlflow.tracking.MlflowClient") as client,
        mock.patch("subprocess.run") as run,
        mock.patch("mlflow.artifacts.download_artifacts") as download,
        load_plugin_content(str(tmp_path)) as content,
    ):
        inspection = inspect_plugin(content)

    client.assert_not_called()
    run.assert_not_called()
    download.assert_not_called()
    assert inspection.preview.detected_format == format
    assert inspection.preview.skills == []
    assert list(inspection.preview.mcp_servers) == ["tool"]
    assert inspection.preview.mcp_servers["tool"].client_config == config
    assert inspection.preview.mcp_servers["tool"].id is None
    assert inspection.skills == []
    assert compute_tree_digest(tmp_path) == original_digest


@pytest.mark.parametrize("source_kind", ["local", "git"])
def test_source_subpath_is_applied_before_detection(tmp_path, source_kind):
    package = tmp_path / "packages" / "selected"
    write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "outside"})
    write_manifest(package, {"name": "selected"}, ".claude-plugin/plugin.json")
    write_skill(package, "skills/legacy")
    if source_kind == "git":
        repo = git.Repo.init(tmp_path)
        with repo.config_writer() as config:
            config.set_value("core", "autocrlf", False)
        repo.index.add(["plugin.json", "packages"])
        actor = git.Actor("Test", "test@example.com")
        commit = repo.index.commit("Fixture", author=actor, committer=actor)
        source = GitSource(tmp_path.as_uri(), ref=commit.hexsha, subpath="packages/selected")
        kwargs = {}
        repo.close()
    else:
        source = str(tmp_path)
        kwargs = {"subpath": "packages/selected"}

    with load_plugin_content(source, **kwargs) as content:
        inspection = inspect_plugin(content)

    assert inspection.preview.detected_format == "claude-code"
    assert inspection.preview.plugin_name == "selected"
    assert inspection.preview.skills == [IntrospectedSkill("legacy", "skills/legacy")]
    assert inspection.skills[0].digest == compute_tree_digest(package / "skills/legacy")
    assert not content.root.exists()


def test_manifest_read_error_has_relative_path_and_preserves_error_code(tmp_path):
    write_manifest(tmp_path, {"$schema": PLUGIN_SCHEMA, "name": "plugin"})

    with load_plugin_content(str(tmp_path)) as content:
        with mock.patch.object(
            Path, "read_text", side_effect=PermissionError(13, "Access denied")
        ) as read:
            with pytest.raises(MlflowException, match="plugin.json") as exc:
                inspect_plugin(content)

    read.assert_called_once_with(encoding="utf-8")
    assert exc.value.error_code == "PERMISSION_DENIED"
    assert str(content.root) not in exc.value.message
