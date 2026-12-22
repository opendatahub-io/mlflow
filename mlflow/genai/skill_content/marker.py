"""
``pull`` appends a marker line, an HTML comment holding compact JSON, to the pulled
``SKILL.md``. Shown here wrapped::

    <!-- mlflow-skill: {"schema_version":1,"workspace":"default","organization":"",
    "name":"code-review","version":3,"digest":"<64 lowercase hex>"} -->

The digest is that of the skill as pulled, before the marker was added.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.genai.skill_content.skill_md import SKILL_MANIFEST_FILE
from mlflow.store.workspace.abstract_store import WorkspaceNameValidator
from mlflow.utils.validation import (
    _validate_organization_name,
    _validate_skill_name,
    _validate_skill_version,
)

_logger = logging.getLogger(__name__)

MARKER_SCHEMA_VERSION = 1
_LINE_PREFIX = b"<!-- mlflow-skill: "
_LINE_SUFFIX = b" -->"
_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}")
# Assumption : A marker is one flat JSON object
_FLAT_JSON_OBJECT = re.compile(rb"\{[^\[\]{}]*\}")


@dataclass(frozen=True)
class SkillMarker:
    """Registry coordinates and content digest recorded in a pulled ``SKILL.md``."""

    workspace: str
    organization: str
    name: str
    version: int
    digest: str


def format_marker_suffix(marker: SkillMarker) -> bytes:
    """Gives the ``marker`` info that's appended by pull to ``SKILL.md``."""
    payload = json.dumps(
        {
            "schema_version": MARKER_SCHEMA_VERSION,
            "workspace": marker.workspace,
            "organization": marker.organization,
            "name": marker.name,
            "version": marker.version,
            "digest": marker.digest,
        },
        separators=(",", ":"),
    )
    return b"\n\n" + _LINE_PREFIX + payload.encode("utf-8") + _LINE_SUFFIX + b"\n"


def find_skill_markers(text: str) -> list[SkillMarker]:
    """Find well-formed skill markers on lines within captured text."""
    markers = []
    for line in text.splitlines():
        try:
            marker = _parse_marker_line(line.encode("utf-8"))
        except UnicodeEncodeError:
            continue
        if marker is not None:
            markers.append(marker)
    return markers


def check_skill_content(root: str | os.PathLike[str]) -> SkillMarker | None:
    """
    Gives the marker of the skill pulled into ``root`` path.
    """
    try:
        content, marker = _split_marker((Path(root) / SKILL_MANIFEST_FILE).read_bytes())
        if marker is None:
            return None
        digest = compute_tree_digest(root, content_overrides={SKILL_MANIFEST_FILE: content})
    except (OSError, MlflowException) as e:
        _logger.debug("Cannot check the skill content at '%s': %s", root, e)
        return None
    if digest != marker.digest:
        _logger.warning(
            "The skill at '%s' changed after it was pulled as version %s of '%s', so it is not "
            "linked to that version.",
            root,
            marker.version,
            marker.name,
        )
        return None
    return marker


def _split_marker(data: bytes) -> tuple[bytes, SkillMarker | None]:
    """
    Strips marker information appended by pull in ``SKILL.md``.
    """
    head, _, line = data.removesuffix(b"\n").rpartition(b"\n")
    if not (data.endswith(b"\n") and head.endswith(b"\n")):
        return data, None

    marker = _parse_marker_line(line)
    if marker is None:
        return data, None
    return head[:-1], marker


def _parse_marker_line(line: bytes) -> SkillMarker | None:
    if not (line.startswith(_LINE_PREFIX) and line.endswith(_LINE_SUFFIX)):
        return None

    payload = line[len(_LINE_PREFIX) : -len(_LINE_SUFFIX)]
    if not _FLAT_JSON_OBJECT.fullmatch(payload):
        return None
    try:
        fields = json.loads(payload)
    except ValueError:
        return None
    match fields:
        case {
            "schema_version": int(schema_version),
            "workspace": str(workspace),
            "organization": str(organization),
            "name": str(name),
            "version": int(version),
            "digest": str(digest),
        } if schema_version == MARKER_SCHEMA_VERSION and not isinstance(schema_version, bool):
            marker = SkillMarker(
                workspace=workspace,
                organization=organization,
                name=name,
                version=version,
                digest=digest,
            )
            if _has_valid_fields(marker):
                return marker
    return None


def _has_valid_fields(marker: SkillMarker) -> bool:
    try:
        WorkspaceNameValidator.validate(marker.workspace)
        _validate_organization_name(marker.organization)
        _validate_skill_name(marker.name)
        _validate_skill_version(marker.version)
    except MlflowException:
        return False
    return _DIGEST_PATTERN.fullmatch(marker.digest) is not None
