"""Assert the installed MLflow runtime and bundled UI match the Konflux image contract."""

from __future__ import annotations

import importlib.metadata
import pathlib
import subprocess
import sys
import sysconfig
from collections.abc import Callable, Iterable, Mapping

EXPECTED_DISTRIBUTIONS = (
    "mlflow",
    "mlflow-skinny",
    "mlflow-tracing",
    "mlflow-kubernetes-plugins",
    "kubernetes",
    "prometheus-flask-exporter",
    "psycopg2",
    "starlette",
)
MLFLOW_DISTRIBUTIONS = ("mlflow", "mlflow-skinny", "mlflow-tracing")
EXPECTED_ENTRY_POINTS = (
    ("mlflow.workspace_provider", "kubernetes"),
    ("mlflow.app", "kubernetes-auth"),
)
IMPORT_ORIGIN_PROBE = """
import importlib.util
import pathlib

spec = importlib.util.find_spec("mlflow")
if spec is None or spec.origin is None:
    raise SystemExit("mlflow is not importable")
print(pathlib.Path(spec.origin).resolve())
"""


def _emit(message: str) -> None:
    sys.stdout.write(message + "\n")


def _fail(message: str) -> int:
    sys.stderr.write(f"FAIL: {message}\n")
    return 1


def collect_versions(
    expected: Iterable[str] = EXPECTED_DISTRIBUTIONS,
    version_lookup: Callable[[str], str] = importlib.metadata.version,
) -> tuple[dict[str, str], list[str]]:
    versions = {}
    missing = []
    for distribution in expected:
        try:
            versions[distribution] = version_lookup(distribution)
        except importlib.metadata.PackageNotFoundError:
            missing.append(distribution)
    return versions, missing


def version_conflicts(versions: Mapping[str, str]) -> list[str]:
    mlflow_versions = {versions[name] for name in MLFLOW_DISTRIBUTIONS if name in versions}
    if len(mlflow_versions) <= 1:
        return []
    return [f"mlflow distribution versions disagree: {dict(sorted(versions.items()))}"]


def verify_entry_points() -> int:
    for group, name in EXPECTED_ENTRY_POINTS:
        matches = [
            entry for entry in importlib.metadata.entry_points(group=group) if entry.name == name
        ]
        if not matches:
            return _fail(f"entry point {group}:{name} is not installed")
        matches[0].load()
    return 0


def verify_import_path() -> int:
    site_packages = pathlib.Path(sysconfig.get_paths()["purelib"]).resolve()
    runtime_dir = pathlib.Path.cwd()
    completed = subprocess.run(
        [sys.executable, "-c", IMPORT_ORIGIN_PROBE],
        cwd=runtime_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or "no diagnostics"
        return _fail(f"could not resolve the runtime mlflow import from {runtime_dir}: {detail}")
    mlflow_file = pathlib.Path(completed.stdout.strip()).resolve()
    if site_packages not in mlflow_file.parents:
        return _fail(f"runtime mlflow import resolves to {mlflow_file}, outside {site_packages}")
    if pathlib.Path("/app/mlflow").exists():
        return _fail(
            "the working directory contains an mlflow package that can shadow site-packages"
        )
    return 0


def verify_ui_assets() -> int:
    site_packages = pathlib.Path(sysconfig.get_paths()["purelib"]).resolve()
    build = site_packages / "mlflow/server/js/build"
    index = build / "index.html"
    remote_entry = build / "federated/remoteEntry.js"
    for asset in (index, remote_entry):
        if not asset.is_file() or asset.stat().st_size == 0:
            return _fail(f"UI asset {asset} is missing or empty")
    if not any(path.is_file() and path.stat().st_size > 0 for path in build.glob("static/js/*.js")):
        return _fail(f"UI build {build} contains no non-empty static/js bundle")
    _emit(f"verified entry points and UI assets under {build}")
    return 0


def main() -> int:
    versions, missing = collect_versions()
    if missing:
        return _fail(f"missing installed distributions: {missing}")

    if conflicts := version_conflicts(versions):
        return _fail(conflicts[0])

    for verify in (verify_import_path, verify_entry_points, verify_ui_assets):
        if result := verify():
            return result

    verified = ", ".join(f"{name}=={version}" for name, version in sorted(versions.items()))
    _emit(f"verified distributions: {verified}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
