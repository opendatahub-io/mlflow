import json
from dataclasses import asdict
from unittest import mock

import pytest
from click.testing import CliRunner

from mlflow.cli import cli
from mlflow.entities import (
    GitSource,
    OCISource,
    PluginIntrospectionResult,
    SkillSourceType,
    ZipSource,
)


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (
            ["--source", "./plugin"],
            {"source": "./plugin", "ref": None, "subpath": None},
        ),
        (
            ["--source", "mlflow-artifacts:/external/plugin", "--subpath", "inner"],
            {"source": "mlflow-artifacts:/external/plugin", "ref": None, "subpath": "inner"},
        ),
        (
            ["--source", "https://example.com/repo.git", "--ref", "v1"],
            {"source": "https://example.com/repo.git", "ref": "v1", "subpath": None},
        ),
        (
            [
                "--source",
                "https://example.com/repo",
                "--source-type",
                "git",
                "--ref",
                "v1",
                "--subpath",
                "plugin",
            ],
            {"source": GitSource("https://example.com/repo", ref="v1", subpath="plugin")},
        ),
        (
            ["--source", "example.com/plugin:v1", "--source-type", "oci", "--subpath", "inner"],
            {"source": OCISource("example.com/plugin:v1", subpath="inner")},
        ),
        (
            [
                "--source",
                "https://example.com/archive",
                "--source-type",
                "zip",
                "--subpath",
                "inner",
            ],
            {"source": ZipSource("https://example.com/archive", subpath="inner")},
        ),
    ],
)
def test_introspect_source_options(options, expected):
    preview = PluginIntrospectionResult(
        detected_format="generic",
        plugin_name=None,
        plugin_json={},
        source_type=SkillSourceType.MLFLOW,
    )
    with mock.patch(
        "mlflow.cli.agent_plugins.introspect_agent_plugin", return_value=preview
    ) as inspect:
        result = CliRunner().invoke(cli, ["agent-plugins", "introspect", *options])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == json.loads(json.dumps(asdict(preview)))
    inspect.assert_called_once_with(**expected)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ([], "Missing option '--source'"),
        (["--source", "any", "--source-type", "mlflow"], "Invalid value for '--source-type'"),
        (["--source", "any", "--source-type", "zip", "--ref", "main"], "--ref applies to Git"),
        (["--source", "any", "--source-type", "oci", "--ref", "main"], "--ref applies to Git"),
    ],
)
def test_invalid_options_fail_without_inspection(options, message):
    with mock.patch("mlflow.cli.agent_plugins.introspect_agent_plugin") as inspect:
        result = CliRunner().invoke(cli, ["agent-plugins", "introspect", *options])

    assert result.exit_code == 2
    assert message in result.stderr
    assert result.stdout == ""
    inspect.assert_not_called()


def test_introspection_is_available_from_root_cli():
    result = CliRunner().invoke(cli, ["agent-plugins", "introspect", "--help"])

    assert result.exit_code == 0
    assert "--source" in result.stdout
    assert "--ref" in result.stdout
    assert "--subpath" in result.stdout
    assert "JSON preview" in result.stdout
