import subprocess
import uuid
from pathlib import Path

import pytest
from click.testing import CliRunner

import mlflow
from mlflow.cli import cli
from mlflow.entities.skill import SkillStatus
from mlflow.entities.skill_source import GitSource, SkillSourceType
from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.genai.skill_content.marker import SkillMarker, check_skill_content
from mlflow.server import ARTIFACTS_DESTINATION_ENV_VAR, SERVE_ARTIFACTS_ENV_VAR
from mlflow.tracking import MlflowClient

from tests.genai.skill_content.conftest import serve_git_repositories
from tests.tracking.integration_test_utils import _init_server

SKILL_MD = "---\nname: review\ndescription: Reviews code\n---\n# Review\n"


def _git(*args, cwd):
    subprocess.check_call(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd
    )


@pytest.fixture(scope="module")
def tracking_server(tmp_path_factory):
    root = tmp_path_factory.mktemp("server")
    with _init_server(
        backend_uri=f"sqlite:///{root / 'mlflow.db'}",
        root_artifact_uri="mlflow-artifacts:/",
        extra_env={
            SERVE_ARTIFACTS_ENV_VAR: "true",
            ARTIFACTS_DESTINATION_ENV_VAR: str(root / "artifacts"),
        },
    ) as url:
        yield url


@pytest.fixture
def git_server(tmp_path):
    with serve_git_repositories(tmp_path) as url:
        yield url


@pytest.fixture
def client(tracking_server):
    mlflow.set_tracking_uri(tracking_server)
    try:
        yield MlflowClient()
    finally:
        mlflow.set_tracking_uri(None)


def _write_skill(root: Path, body: str) -> Path:
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(SKILL_MD + body)
    (root / "scripts").mkdir()
    (root / "scripts" / "run.py").write_text(f"print({body!r})\n")
    return root


def _marker(name: str, version: int, content: Path, organization: str = "") -> SkillMarker:
    return SkillMarker(
        workspace="default",
        organization=organization,
        name=name,
        version=version,
        digest=compute_tree_digest(content),
    )


def _unique(name: str) -> str:
    # The module-scoped server keeps every registration, so each test uses its own skill name.
    return f"{name}-{uuid.uuid4().hex[:8]}"


def test_pull_uploaded_skill_by_version_alias_and_latest(client, tmp_path, request):
    name = _unique("review")
    first = _write_skill(tmp_path / "v1", "first\n")
    second = _write_skill(tmp_path / "v2", "second\n")
    v1 = mlflow.genai.register_skill(source=str(first), name=name, organization="acme")
    v2 = mlflow.genai.register_skill(source=str(second), name=name, organization="acme")
    assert v1.source_type == SkillSourceType.MLFLOW
    client.set_skill_alias(name=name, alias="production", version=1, organization="acme")

    cases = [
        (f"skills:/@acme/{name}/1", first, 1),
        (f"skills:/@acme/{name}@production", first, 1),
        (f"skills:/@acme/{name}", second, 2),
    ]
    for index, (uri, expected, version) in enumerate(cases):
        destination = tmp_path / f"out-{index}"
        assert mlflow.genai.pull(uri, destination=destination) == str(destination)
        # An alias or "latest" is recorded as the concrete version it resolved to.
        marker = _marker(name, version, expected, organization="acme")
        assert check_skill_content(destination) == marker

    # Latest is resolved on every call, so a newer active version changes what it pulls.
    client.update_skill_version(name=name, version=v2.version, organization="acme", status="draft")
    destination = tmp_path / "latest-after-draft"
    mlflow.genai.pull(f"skills:/@acme/{name}", destination=destination)
    assert check_skill_content(destination) == _marker(name, 1, first, organization="acme")


def test_pull_registered_git_skill_and_detect_changed_source(client, tmp_path, git_server):
    name = _unique("review")
    repo = tmp_path / "repo"
    _write_skill(repo / "skills" / name, "v1\n")
    (repo / "README.md").write_text("not part of the skill\n")
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("add", ".", cwd=repo)
    _git("commit", "-q", "-m", "v1", cwd=repo)
    source = GitSource(url=f"{git_server}/{repo.name}", ref="main", subpath=f"skills/{name}")
    version = mlflow.genai.register_skill(source=source, name=name)
    assert version.digest == compute_tree_digest(repo / "skills" / name)

    destination = tmp_path / "pulled"
    mlflow.genai.pull(f"skills:/{name}/{version.version}", destination=destination)
    assert not (destination / "README.md").exists()
    skill = repo / "skills" / name
    assert check_skill_content(destination) == _marker(name, version.version, skill)

    # The branch moves after registration: the recorded digest no longer matches.
    (repo / "skills" / name / "SKILL.md").write_text(SKILL_MD + "tampered\n")
    _git("commit", "-q", "-am", "v2", cwd=repo)
    moved = tmp_path / "moved"
    with pytest.raises(MlflowException, match="does not match its recorded digest"):
        mlflow.genai.pull(f"skills:/{name}/{version.version}", destination=moved)
    assert not moved.exists()


def test_deprecated_version_still_pulls(client, tmp_path, request):
    name = _unique("review")
    skill = _write_skill(tmp_path / "skill", "deprecated\n")
    version = mlflow.genai.register_skill(source=str(skill), name=name)
    client.update_skill_version(name=name, version=version.version, status="deprecated")
    assert client.get_skill_version(name=name, version=1).status == SkillStatus.DEPRECATED
    destination = tmp_path / "out"
    mlflow.genai.pull(f"skills:/{name}/1", destination=destination)
    assert check_skill_content(destination) == _marker(name, 1, skill)


def test_pull_unknown_skill_writes_nothing(client, tmp_path):
    destination = tmp_path / "out"
    with pytest.raises(MlflowException, match="not found|does not exist|No ") as exc:
        mlflow.genai.pull("skills:/does-not-exist/1", destination=destination)
    assert exc.value.error_code == "RESOURCE_DOES_NOT_EXIST"
    assert not destination.exists()


def test_cli_pull(client, tmp_path, request, monkeypatch):
    name = _unique("review")
    skill = _write_skill(tmp_path / "skill", "cli\n")
    mlflow.genai.register_skill(source=str(skill), name=name)
    runner = CliRunner()

    destination = tmp_path / "positional"
    result = runner.invoke(cli, ["skills", "pull", f"skills:/{name}/1", "-d", str(destination)])
    assert result.exit_code == 0, result.output
    assert f"Pulled skills:/{name}/1 to {destination}" in result.output
    assert check_skill_content(destination) == _marker(name, 1, skill)

    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli, ["skills", "pull", "--skill-uri", f"skills:/{name}"])
    assert result.exit_code == 0, result.output
    assert check_skill_content(tmp_path / name) == _marker(name, 1, skill)

    # The default destination now exists and is not empty, so a second pull is refused.
    result = runner.invoke(cli, ["skills", "pull", f"skills:/{name}"])
    assert result.exit_code == 1
    assert "is a directory that is not empty" in result.output


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "Missing the skill URI"),
        (["skills:/a/1", "--skill-uri", "skills:/b/1"], "either as an argument or with"),
        (["models:/a/1"], "expected it to start with 'skills:/'"),
    ],
)
def test_cli_pull_usage_errors(args, message, tmp_path):
    result = CliRunner().invoke(cli, ["skills", "pull", *args, "-d", str(tmp_path / "out")])
    assert result.exit_code != 0
    assert message in result.output
    assert not (tmp_path / "out").exists()
