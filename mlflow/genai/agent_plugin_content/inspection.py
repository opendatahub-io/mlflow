import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.archive import (
    extract_skill_archive,
    get_max_decompressed_size,
    package_skill_tree,
)
from mlflow.genai.skill_content.digest import compute_tree_digest
from mlflow.genai.skill_content.errors import content_unreadable, invalid_content
from mlflow.genai.skill_content.fetchers import fetch_source
from mlflow.genai.skill_content.paths import canonical_relative_path, resolve_contained
from mlflow.genai.skill_content.skill_md import inspect_skill_dir
from mlflow.genai.skill_content.sources import ResolvedSource, SourceInput
from mlflow.protos.databricks_pb2 import ErrorCode


def has_package_marker(root: Path, relative: str) -> bool:
    """Check fixed names against directory entries even on case-insensitive filesystems."""
    if not (root / relative).exists():
        return False
    directory = root
    for name in Path(relative).parts:
        try:
            with os.scandir(directory) as entries:
                if not any(entry.name == name for entry in entries):
                    return False
        except OSError as e:
            raise content_unreadable(relative, e) from None
        directory = directory / name
    return True


@dataclass(frozen=True)
class SkillCandidate:
    """An adapter-selected directory, relative to the plugin root (``.`` for the root).

    Only adapters for legacy formats should supply a fallback name. The shared
    SKILL.md parser decides whether it is needed and validates the resulting name.
    """

    path: str
    fallback_name: str | None = None


@dataclass(frozen=True)
class InspectedPluginSkill:
    """Detached member metadata shared by preview and subsequent import preparation."""

    name: str
    path: str
    description: str | None
    digest: str


@dataclass(frozen=True)
class PluginContent:
    """Materialized package content, valid only inside ``load_plugin_content``.

    ``root`` is already scoped to ``resolved.subpath``. Send member paths relative
    to this root. For pointer imports, send the package subpath separately so the
    store can prepend it once. For local uploads, ``archive`` already contains
    the selected root, so omit the package subpath.
    The original local source is provenance only and must never be persisted.
    The ``.`` root marker is an inspection path, not a REST member subpath.
    """

    root: Path
    resolved: ResolvedSource
    archive: Path | None = None

    def inspect_skills(self, candidates: Iterable[SkillCandidate]) -> list[InspectedPluginSkill]:
        """Inspect adapter-selected members in path order without registry access.

        No discovery policy is applied here. Adapters must deduplicate directories
        discovered through multiple patterns before calling this method. Returned
        metadata remains usable after the content context has closed.
        """
        skills = []
        paths = set()
        names = {}
        for candidate in sorted(candidates, key=lambda candidate: candidate.path):
            path = candidate.path
            if path != ".":
                relative = canonical_relative_path(path)
                if relative is None or relative != path or path != path.strip():
                    raise invalid_content(
                        f"Skill path {path!r} must be canonical and relative to the plugin root."
                    )
            if path in paths:
                raise invalid_content(f"Duplicate Skill directory {path!r}.")
            paths.add(path)

            try:
                directory = resolve_contained(self.root, None if path == "." else path)
                manifest = inspect_skill_dir(directory, fallback_name=candidate.fallback_name)
                digest = compute_tree_digest(directory)
            except MlflowException as e:
                # Keep parser details and error codes, but locate errors in the package
                # instead of an arbitrary temporary download/snapshot directory.
                detail = e.message.replace(str(self.root), ".")
                raise MlflowException(
                    f"Cannot inspect Skill at {path!r}: {detail}",
                    error_code=ErrorCode.Value(e.error_code),
                ) from None

            if manifest.name in names:
                raise invalid_content(
                    f"Duplicate Skill name {manifest.name!r} in {names[manifest.name]!r} "
                    f"and {path!r}."
                )
            names[manifest.name] = path
            skills.append(
                InspectedPluginSkill(
                    name=manifest.name,
                    path=path,
                    description=manifest.description,
                    digest=digest,
                )
            )
        return skills


@contextmanager
def load_plugin_content(
    source: SourceInput,
    *,
    ref: str | None = None,
    subpath: str | None = None,
    max_bytes: int | None = None,
) -> Iterator[PluginContent]:
    """Acquire a package for inspection without uploading or modifying its source.

    Reuses Skill content fetching, containment checks, and the shared decompressed
    size limit for local, Git, OCI, ZIP, and MLflow artifact sources. Remote source
    pointers are preserved, and downloaded trees are removed on context exit.

    Local input is snapshotted through the shared archive helpers so a later import
    can upload the same bytes that were inspected and hashed. Both the snapshot and
    archive live only within this context; a preview must retain detached metadata.
    """
    limit = get_max_decompressed_size(max_bytes)
    with fetch_source(source, ref=ref, subpath=subpath, max_bytes=limit) as fetched:
        if not fetched.resolved.is_local:
            yield PluginContent(root=fetched.root, resolved=fetched.resolved)
            return

        with TemporaryDirectory(prefix="mlflow-plugin-content-") as tmp:
            archive = package_skill_tree(
                fetched.root, Path(tmp) / "package.tar.gz", include_empty_dirs=True
            )
            root = extract_skill_archive(archive, Path(tmp) / "tree", max_bytes=limit)
            yield PluginContent(root=root, resolved=fetched.resolved, archive=archive)
