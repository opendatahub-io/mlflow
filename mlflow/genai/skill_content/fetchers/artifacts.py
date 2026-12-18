from __future__ import annotations

import posixpath
from pathlib import Path

import requests

from mlflow.artifacts import download_artifacts, list_artifacts
from mlflow.exceptions import MlflowException
from mlflow.genai.skill_content.archive import MAX_ARCHIVE_ENTRIES
from mlflow.genai.skill_content.errors import (
    error_code_for_http_status,
    invalid_content,
    source_unavailable,
)
from mlflow.genai.skill_content.paths import (
    canonical_relative_path,
    normalize_subpath,
    resolve_contained,
)
from mlflow.protos.databricks_pb2 import TEMPORARILY_UNAVAILABLE, ErrorCode
from mlflow.utils.uri import validate_path_is_safe


def _artifact_child_uri(uri: str, path: str) -> str:
    # URI parsers strip leading spaces at the start of a URI, but not in a child name.
    child = f"parent/{path}"
    try:
        relative = canonical_relative_path(path)
        validated = validate_path_is_safe(child)
    except (MlflowException, ValueError):
        raise invalid_content("Invalid MLflow artifact path.") from None
    if relative != path or validated != child or "?" in path or "#" in path:
        raise invalid_content("Invalid MLflow artifact path.")
    return f"{uri.rstrip('/')}/{path}"


def _declared_size(uri: str, *, max_bytes: int) -> int:
    """
    Sum the file sizes the artifact repository reports beneath ``uri`` before downloading.

    ``download_artifacts`` schedules every file at once, so an oversized tree would otherwise
    consume the full bandwidth and scratch disk before ``max_bytes`` is applied. The listing is
    walked with the same entry cap as archives, and the walk stops at the first file that
    pushes the total past the limit. Reported sizes are advisory, so the bytes actually written
    are measured again after the download.
    """
    total = 0
    entries = 0
    pending = [uri.rstrip("/")]
    while pending:
        current = pending.pop()
        for info in list_artifacts(artifact_uri=current):
            entries += 1
            if entries > MAX_ARCHIVE_ENTRIES:
                raise invalid_content(
                    f"MLflow artifact source '{uri}' has more than {MAX_ARCHIVE_ENTRIES} entries."
                )
            # Listed paths are relative to the parent of the listed directory; only the final
            # segment is needed to descend.
            if info.is_dir:
                pending.append(_artifact_child_uri(current, posixpath.basename(info.path)))
                continue
            total += info.file_size or 0
            if total > max_bytes:
                return total
    return total


def _unavailable(uri: str, error: Exception) -> MlflowException:
    """
    Error for an artifact repository failure, with credentials redacted from the detail.

    HTTP artifact repositories raise ``requests`` errors directly rather than an
    ``MlflowException``, and their messages carry the full request URL, including any
    ``user:password@`` from the tracking URI. Callers raise the result ``from None`` so the
    unredacted original is not chained onto it and printed with a traceback.
    """
    if isinstance(error, MlflowException):
        return source_unavailable(uri, error.message, error_code=ErrorCode.Value(error.error_code))
    if isinstance(error, requests.RequestException):
        if (response := error.response) is not None:
            code = error_code_for_http_status(response.status_code)
        else:
            code = TEMPORARILY_UNAVAILABLE
        return source_unavailable(uri, str(error), error_code=code)
    return source_unavailable(uri, str(error))


def fetch_mlflow_artifacts(
    uri: str, dest: Path, *, max_bytes: int, subpath: str | None = None
) -> Path:
    """
    Download the artifact directory at ``uri`` into ``dest`` using the caller's MLflow credentials.

    ``uri`` is any artifact URI ``mlflow.artifacts.download_artifacts`` accepts, such as
    ``mlflow-artifacts:/skills/code-review/<token>`` or ``runs:/<run_id>/skill``. When
    ``subpath`` is given only that directory is downloaded. Return its actual location, since
    repositories may preserve the full relative path or only its final component.
    """
    # Query and fragment delimiters can silently change which directory the repository reads.
    if "?" in uri or "#" in uri:
        raise invalid_content("Invalid MLflow artifact path. The source cannot contain '?' or '#'.")
    prefix = normalize_subpath(subpath)
    artifact_uri = _artifact_child_uri(uri, prefix) if prefix else uri
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()
    try:
        listed = _declared_size(artifact_uri, max_bytes=max_bytes)
    except (MlflowException, OSError) as e:
        raise _unavailable(uri, e) from None
    if listed > max_bytes:
        raise invalid_content(
            f"MLflow artifact content is at least {listed} bytes, which exceeds the skill "
            f"content size limit of {max_bytes} bytes."
        )
    try:
        downloaded = Path(download_artifacts(artifact_uri=artifact_uri, dst_path=str(dest)))
    except (MlflowException, OSError) as e:
        # requests.RequestException is an OSError, so HTTP failures land here as well.
        raise _unavailable(uri, e) from None
    try:
        relative = downloaded.relative_to(dest)
    except ValueError:
        raise invalid_content("MLflow artifact download is outside the destination.") from None
    if not downloaded.is_dir():
        raise invalid_content(f"MLflow artifact source '{uri}' must be a directory, not a file.")
    return resolve_contained(dest, relative.as_posix() if relative.parts else None, exact=True)
