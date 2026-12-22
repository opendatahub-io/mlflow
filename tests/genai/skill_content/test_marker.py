import json

import pytest

from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.genai.skill_content.marker import (
    SkillMarker,
    check_skill_content,
    find_skill_markers,
    format_marker_suffix,
)

_SKILL_MD = b"---\nname: code-review\ndescription: Review code.\n---\nReview the diff.\n"


def _write_pulled_skill(root, **fields):
    root.mkdir()
    (root / "SKILL.md").write_bytes(_SKILL_MD)
    marker = {
        "schema_version": 1,
        "workspace": "default",
        "organization": "acme",
        "name": "code-review",
        "version": 3,
        "digest": compute_tree_digest(root),
        **fields,
    }
    line = json.dumps(marker, separators=(",", ":")).encode()
    (root / "SKILL.md").write_bytes(_SKILL_MD + b"\n\n<!-- mlflow-skill: " + line + b" -->\n")
    return marker["digest"]


def test_marker_with_valid_fields_is_returned(tmp_path):
    digest = _write_pulled_skill(tmp_path / "skill")

    assert check_skill_content(tmp_path / "skill") == SkillMarker(
        workspace="default", organization="acme", name="code-review", version=3, digest=digest
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", True),
        ("schema_version", 2),
        ("workspace", ""),
        ("workspace", "Team_A"),
        ("organization", "bad/name"),
        ("name", ""),
        ("name", "Code-Review"),
        ("version", 0),
        ("version", -1),
        ("version", 2147483648),
        ("version", True),
        ("version", "3"),
        ("version", 3.0),
    ],
)
def test_marker_with_an_invalid_field_is_treated_as_unmarked(tmp_path, field, value):
    _write_pulled_skill(tmp_path / "skill", **{field: value})

    assert check_skill_content(tmp_path / "skill") is None


# Assume marker is one flat JSON object of strings and integers
@pytest.mark.parametrize("value", [{"key": "value"}, ["value"]])
def test_marker_with_a_nested_value_is_treated_as_unmarked(tmp_path, value):
    _write_pulled_skill(tmp_path / "skill", extra=value)

    assert check_skill_content(tmp_path / "skill") is None


def test_find_skill_markers_in_embedded_text():
    markers = [
        SkillMarker("shared", "acme", "code-review", 3, "a" * 64),
        SkillMarker("default", "", "lint", 1, "b" * 64),
    ]
    text = "System prompt\n"
    for marker in markers:
        text += format_marker_suffix(marker).decode("utf-8") + "Additional request text\n"

    assert find_skill_markers(text) == markers


def test_find_skill_markers_ignores_malformed_and_unsupported_lines():
    unsupported = json.dumps(
        {
            "schema_version": 2,
            "workspace": "default",
            "organization": "",
            "name": "future-skill",
            "version": 1,
            "digest": "c" * 64,
        },
        separators=(",", ":"),
    )
    valid = SkillMarker("default", "", "code-review", 3, "a" * 64)
    text = (
        "<!-- mlflow-skill: {invalid json} -->\n"
        f"<!-- mlflow-skill: {unsupported} -->\n" + format_marker_suffix(valid).decode("utf-8")
    )

    assert find_skill_markers(text) == [valid]
