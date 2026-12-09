import re
import shutil
from pathlib import Path
from unittest import mock

import pytest

from mlflow.entities import IntrospectedSkill, PluginIntrospectionResult
from mlflow.entities.skill_source import GitSource, OCISource, SkillSourceType, ZipSource
from mlflow.exceptions import MlflowException
from mlflow.genai.agent_plugin_content.inspection import (
    InspectedPluginSkill,
    SkillCandidate,
    load_plugin_content,
)
from mlflow.genai.skill_content.archive import extract_skill_archive, package_skill_tree
from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.genai.skill_content.sources import ResolvedSource
from mlflow.protos.databricks_pb2 import PERMISSION_DENIED


@pytest.fixture
def plugin_source(tmp_path):
    source = tmp_path / "source"
    root = source / "packages" / "plugin"
    for path, name in [("a", "test"), ("z", "review")]:
        skill = root / "skills" / path
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Description of {name}\n---\nInstructions.\n"
        )
        (skill / "helper.txt").write_text(f"Supporting content for {name}.\n")
    (source / "outside.txt").write_text("Not part of the plugin.\n")
    return source


def test_local_inspection_retains_detached_metadata(plugin_source, tmp_path):
    original = plugin_source / "packages" / "plugin"
    original_digest = compute_tree_digest(plugin_source)
    expected = [
        InspectedPluginSkill(
            name=name,
            path=f"skills/{path}",
            description=f"Description of {name}",
            digest=compute_tree_digest(original / "skills" / path),
        )
        for path, name in [("a", "test"), ("z", "review")]
    ]

    with load_plugin_content(str(plugin_source), subpath="packages/plugin") as content:
        assert content.root != original
        assert content.resolved == ResolvedSource(
            source_type=SkillSourceType.MLFLOW,
            source=str(plugin_source),
            subpath="packages/plugin",
            is_local=True,
        )
        assert not (content.root / "outside.txt").exists()
        skills = content.inspect_skills([SkillCandidate("skills/z"), SkillCandidate("skills/a")])
        assert skills == expected
        assert content.archive.is_file()
        extracted = extract_skill_archive(content.archive, tmp_path / "unpacked")
        assert compute_tree_digest(extracted) == compute_tree_digest(original)
        preview = PluginIntrospectionResult(
            detected_format="generic",
            plugin_name=None,
            plugin_json={},
            source_type=content.resolved.source_type,
            skills=[IntrospectedSkill(name=skill.name, path=skill.path) for skill in skills],
        )

    assert not content.root.exists()
    assert not content.archive.exists()
    assert compute_tree_digest(plugin_source) == original_digest
    assert skills == expected
    assert preview.skills == [
        IntrospectedSkill(name="test", path="skills/a"),
        IntrospectedSkill(name="review", path="skills/z"),
    ]


def test_local_snapshot_and_archive_match_despite_source_changes(plugin_source, tmp_path):
    original = plugin_source / "packages" / "plugin" / "skills" / "a"
    expected_digest = compute_tree_digest(original)

    with load_plugin_content(str(plugin_source), subpath="packages/plugin") as content:
        (original / "SKILL.md").write_text("---\nname: changed\n---\nChanged instructions.\n")
        (original / "helper.txt").unlink()
        [skill] = content.inspect_skills([SkillCandidate("skills/a")])
        assert skill.name == "test"
        assert skill.digest == expected_digest
        extracted = extract_skill_archive(content.archive, tmp_path / "unpacked")
        assert compute_tree_digest(extracted / skill.path) == skill.digest

    assert "changed" in (original / "SKILL.md").read_text()


@pytest.mark.parametrize("has_other_content", [False, True])
def test_zero_skill_package(tmp_path, has_other_content):
    if has_other_content:
        (tmp_path / "mcp.json").write_text('{"mcpServers": {}}')

    with load_plugin_content(str(tmp_path)) as content:
        assert content.inspect_skills([]) == []

    assert tmp_path.is_dir()


def test_skill_at_selected_root(plugin_source):
    with load_plugin_content(str(plugin_source), subpath="packages/plugin/skills/a") as content:
        [skill] = content.inspect_skills([SkillCandidate(".")])

    assert skill.name == "test"
    assert skill.path == "."
    assert skill.digest == compute_tree_digest(plugin_source / "packages/plugin/skills/a")


@pytest.mark.parametrize(
    ("body", "fallback", "expected_name"),
    [
        ("Instructions without frontmatter.", "legacy", "legacy"),
        ("---\nname: declared\n---\nInstructions.", "legacy", "declared"),
    ],
)
def test_explicit_legacy_fallback(tmp_path, body, fallback, expected_name):
    (tmp_path / "SKILL.md").write_text(body)

    with load_plugin_content(str(tmp_path)) as content:
        [skill] = content.inspect_skills([SkillCandidate(".", fallback_name=fallback)])

    assert skill.name == expected_name
    assert skill.description is None


@pytest.mark.parametrize(
    ("body", "fallback", "message"),
    [
        (None, None, "does not contain a SKILL.md file"),
        (b"Instructions.", None, "must declare a 'name'"),
        (b"---\nname: invalid_name\n---\n", "valid", "Invalid skill name"),
        (b"Instructions.", "invalid_name", "Invalid skill name"),
        (b"---\nname: 3\n---\n", "valid", "name must be a string"),
        (b"---\nname: test\ndescription: []\n---\n", None, "description must be a string"),
        (b"---\nname: test\n", None, "frontmatter is not closed"),
        (b"---\nname: [\n---\n", None, "frontmatter is not valid YAML"),
        (b"---\n- test\n---\n", None, "frontmatter must be a YAML mapping"),
        (b"\xff", None, "is not valid UTF-8"),
    ],
)
def test_invalid_skill_is_fatal_and_cleanup_is_guaranteed(tmp_path, body, fallback, message):
    skill_dir = tmp_path / "member"
    skill_dir.mkdir()
    if body is not None:
        (skill_dir / "SKILL.md").write_bytes(body)
    else:
        (skill_dir / "README.md").write_text("Not a Skill.")

    with pytest.raises(MlflowException, match=message) as exc:
        with load_plugin_content(str(tmp_path)) as content:
            content.inspect_skills([SkillCandidate("member", fallback_name=fallback)])

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"
    assert "Cannot inspect Skill at 'member'" in exc.value.message
    assert str(content.root) not in exc.value.message
    assert not content.root.exists()
    assert not content.archive.parent.exists()
    assert skill_dir.exists()


@pytest.mark.parametrize(
    "path",
    [
        "../outside",
        "/absolute",
        "skills/../a",
        "skills\\a",
        "skills/./a",
        "",
        "skills//a",
        " skills/a",
        "skills/a/",
        "skills/a\n",
        "skills/\udcff",
        "skills/\x00",
    ],
)
def test_unsafe_or_noncanonical_member_paths(plugin_source, path):
    with load_plugin_content(str(plugin_source), subpath="packages/plugin") as content:
        with pytest.raises(MlflowException, match="[Pp]ath|segment") as exc:
            content.inspect_skills([SkillCandidate(path)])

    assert exc.value.error_code == "INVALID_PARAMETER_VALUE"


def test_missing_member_preserves_error_code(plugin_source):
    with load_plugin_content(str(plugin_source), subpath="packages/plugin") as content:
        with pytest.raises(MlflowException, match="does not exist") as exc:
            content.inspect_skills([SkillCandidate("skills/missing")])

    assert exc.value.error_code == "RESOURCE_DOES_NOT_EXIST"


@pytest.mark.parametrize("duplicate_kind", ["path", "name", "fallback"])
def test_duplicate_member_names_and_paths(plugin_source, duplicate_kind):
    root = plugin_source / "packages" / "plugin"
    if duplicate_kind == "path":
        candidates = [SkillCandidate("skills/a"), SkillCandidate("skills/a")]
        message = "Duplicate Skill directory 'skills/a'"
    else:
        body = "---\nname: test\n---\n" if duplicate_kind == "name" else ""
        (root / "skills" / "z" / "SKILL.md").write_text(body + "Instructions.")
        candidates = [SkillCandidate("skills/z", fallback_name="test"), SkillCandidate("skills/a")]
        message = "Duplicate Skill name 'test' in 'skills/a' and 'skills/z'"

    with load_plugin_content(str(plugin_source), subpath="packages/plugin") as content:
        with pytest.raises(MlflowException, match=f"^{re.escape(message)}\\.$"):
            content.inspect_skills(candidates)


def test_symlink_rejected_before_snapshot(plugin_source):
    root = plugin_source / "packages" / "plugin"
    (root / "escape").symlink_to(plugin_source / "outside.txt")

    with mock.patch("mlflow.genai.agent_plugin_content.inspection.package_skill_tree") as package:
        with pytest.raises(MlflowException, match="symbolic links"):
            with load_plugin_content(str(plugin_source), subpath="packages/plugin"):
                pytest.fail("A linked tree must not be inspected")

    package.assert_not_called()


@pytest.mark.parametrize("explicit_limit", [False, True])
def test_shared_size_limit(plugin_source, monkeypatch, explicit_limit):
    kwargs = {"max_bytes": 1} if explicit_limit else {}
    if not explicit_limit:
        monkeypatch.setenv("MLFLOW_SKILL_CONTENT_MAX_DECOMPRESSED_SIZE", "1")

    with pytest.raises(MlflowException, match="exceeds the size limit of 1 bytes"):
        with load_plugin_content(str(plugin_source), **kwargs):
            pytest.fail("An oversized tree must not be inspected")


def test_local_snapshot_failure_cleans_up(plugin_source):
    def package_growing_tree(root, output, **kwargs):
        (root / "large.txt").write_bytes(b"x" * 1024)
        return package_skill_tree(root, output, **kwargs)

    with mock.patch(
        "mlflow.genai.agent_plugin_content.inspection.package_skill_tree",
        side_effect=package_growing_tree,
    ) as package:
        with pytest.raises(MlflowException, match="exceeds the skill content size limit"):
            with load_plugin_content(str(plugin_source), max_bytes=512):
                pytest.fail("A snapshot that grew past the limit must not be inspected")

    package.assert_called_once_with(plugin_source, mock.ANY, include_empty_dirs=True)
    assert not package.call_args.args[1].parent.exists()


@pytest.mark.parametrize(
    ("source", "kwargs", "source_type", "pointer", "ref", "fetcher"),
    [
        (
            GitSource("https://example.com/repo.git", ref="v1", subpath="packages/plugin"),
            {},
            SkillSourceType.GIT,
            "https://example.com/repo.git",
            "v1",
            "fetch_git",
        ),
        (
            "https://example.com/repo.git",
            {"ref": "main", "subpath": "packages/plugin"},
            SkillSourceType.GIT,
            "https://example.com/repo.git",
            "main",
            "fetch_git",
        ),
        (
            OCISource("oci://example.com/plugin:v1", subpath="packages/plugin"),
            {},
            SkillSourceType.OCI,
            "example.com/plugin:v1",
            None,
            "fetch_oci",
        ),
        (
            ZipSource("https://example.com/plugin.zip", subpath="packages/plugin"),
            {},
            SkillSourceType.ZIP,
            "https://example.com/plugin.zip",
            None,
            "fetch_zip",
        ),
        (
            "mlflow-artifacts:/external/package",
            {"subpath": "packages/plugin"},
            SkillSourceType.MLFLOW,
            "mlflow-artifacts:/external/package",
            None,
            "fetch_mlflow_artifacts",
        ),
        (
            "runs:/run-id/package",
            {"subpath": "packages/plugin"},
            SkillSourceType.MLFLOW,
            "runs:/run-id/package",
            None,
            "fetch_mlflow_artifacts",
        ),
        (
            "models:/model/1",
            {"subpath": "packages/plugin"},
            SkillSourceType.MLFLOW,
            "models:/model/1",
            None,
            "fetch_mlflow_artifacts",
        ),
    ],
)
@pytest.mark.parametrize("inspection_fails", [False, True])
def test_remote_sources_preserve_pointers_and_cleanup(
    plugin_source, source, kwargs, source_type, pointer, ref, fetcher, inspection_fails
):
    def fetch(*args, **kwargs):
        return Path(shutil.copytree(plugin_source, args[-1]))

    with mock.patch(f"mlflow.genai.skill_content.fetchers.{fetcher}", side_effect=fetch) as remote:
        if inspection_fails:
            with pytest.raises(MlflowException, match="does not exist"):
                with load_plugin_content(source, max_bytes=1024, **kwargs) as content:
                    content.inspect_skills([SkillCandidate("missing")])
        else:
            with load_plugin_content(source, max_bytes=1024, **kwargs) as content:
                [skill] = content.inspect_skills([SkillCandidate("skills/a")])
                assert skill.path == "skills/a"
                assert skill.digest == compute_tree_digest(
                    plugin_source / "packages/plugin/skills/a"
                )
                assert content.root.is_dir()

    args = [pointer, ref, mock.ANY] if source_type == SkillSourceType.GIT else [pointer, mock.ANY]
    fetch_kwargs = {"max_bytes": 1024, "subpath": "packages/plugin"}
    if source_type != SkillSourceType.MLFLOW:
        fetch_kwargs["scratch"] = mock.ANY
    remote.assert_called_once_with(*args, **fetch_kwargs)
    assert content.resolved == ResolvedSource(
        source_type=source_type, source=pointer, ref=ref, subpath="packages/plugin"
    )
    assert content.archive is None
    assert not content.root.exists()
    assert not remote.call_args.args[-1].parent.exists()
    assert plugin_source.is_dir()


def test_failed_fetch_preserves_error_and_cleans_up(plugin_source):
    def fail_fetch(source, ref, dest, **kwargs):
        shutil.copytree(plugin_source, dest)
        raise MlflowException("Access denied", error_code=PERMISSION_DENIED)

    with mock.patch(
        "mlflow.genai.skill_content.fetchers.fetch_git", side_effect=fail_fetch
    ) as fetch:
        with pytest.raises(MlflowException, match="^Access denied$") as exc:
            with load_plugin_content(GitSource("https://example.com/plugin.git"), max_bytes=1024):
                pytest.fail("An unsuccessful fetch must not yield content")

    fetch.assert_called_once_with(
        "https://example.com/plugin.git",
        None,
        mock.ANY,
        scratch=mock.ANY,
        max_bytes=1024,
        subpath=None,
    )
    assert exc.value.error_code == "PERMISSION_DENIED"
    assert not fetch.call_args.args[2].parent.exists()
