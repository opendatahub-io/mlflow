"""Validate the Konflux artifact contract for mlflow pull requests.

The PR PipelineRun, Dockerfile.konflux, Hermeto prefetch inputs and package
manager locks are one contract. This checker reads those files directly so a
missing prefetch input fails here instead of failing later in a hermetic
Konflux build.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import shlex
import sys
from pathlib import Path

EXPECTED_DOCKERFILE = "Dockerfile.konflux"
ODH_PUBLISHED_IMAGE_BASE = "master"
EXPECTED_PLATFORMS = (
    "linux-extra-fast/amd64",
    "linux-m2xlarge/arm64",
    "linux/ppc64le",
    "linux/s390x",
)
RHDS_TWO_PLATFORMS = (
    "linux-extra-fast/amd64",
    "linux-m2xlarge/arm64",
)
REQUIRED_ARCHES = ("x86_64", "aarch64", "ppc64le", "s390x")
REQUIRED_BUILD_ARCHES = ("amd64", "arm64", "ppc64le", "s390x")
PIP_REQUIREMENTS = (
    "requirements/konflux-pypi-requirements.txt",
    "requirements/konflux-aipcc-requirements.txt",
    "requirements/konflux-build-aipcc-requirements.txt",
)
RPM_PROVIDES = {"postgresql-libs": {"libpq"}}
EXPECTED_CMD = [
    "python3.12",
    "-m",
    "mlflow",
    "server",
    "--host",
    "0.0.0.0",
    "--port",
    "5000",
    "--app-name",
    "kubernetes-auth",
    "--enable-workspaces",
    "--workspace-store-uri",
    "kubernetes://",
    "--serve-artifacts",
]

TARGETS = {
    "opendatahub": {
        "image": "quay.io/opendatahub/mlflow:odh-pr",
        "pr_image_tag": "odh-pr-{{revision}}",
        "central_url": "https://github.com/opendatahub-io/odh-konflux-central.git",
        "pipeline_path": "pipeline/multi-arch-container-build.yaml",
        "pipeline_revision": "main",
        "namespace": "open-data-hub-tenant",
        "additional_param": "additional-tags",
        "additional_value": "odh-pr-{{revision}}",
        "central_label": "odh-konflux-central",
        "platforms": EXPECTED_PLATFORMS,
        "required_arches": REQUIRED_BUILD_ARCHES,
        "check_app_prefix": "red-hat-konflux",
        "check_name_contains": "on-pull-request",
    },
    "red-hat-data-services": {
        "image": "quay.io/rhoai/odh-mlflow-rhel9:on-pr-{{pull_request_number}}",
        "pr_image_tag": "on-pr-{{pull_request_number}}",
        "central_url": "https://github.com/red-hat-data-services/konflux-central.git",
        "pipeline_path": "pipelines/multi-arch-container-build.yaml",
        "pipeline_revision": (
            r'{{ cel: pac.target_branch.matches("^rhoai-\\d+\\.\\d+(-ea\\.\\d+)?$") '
            '? pac.target_branch : "main" }}'
        ),
        "namespace": "rhoai-tenant",
        "additional_param": "additional-labels",
        "additional_value": "version=on-pr-{{revision}}",
        "central_label": "red-hat-data-services/konflux-central",
        "platforms": RHDS_TWO_PLATFORMS,
        "required_arches": ("amd64", "arm64"),
        "check_app_prefix": "konflux-internal",
        "check_name_contains": "on-pull-request",
    },
    "red-hat-data-services-rhoai-3.7": {
        "image": "quay.io/rhoai/odh-mlflow-rhel9:on-pr-{{pull_request_number}}",
        "pr_image_tag": "on-pr-{{pull_request_number}}",
        "central_url": "https://github.com/red-hat-data-services/konflux-central.git",
        "pipeline_path": "pipelines/multi-arch-container-build.yaml",
        "pipeline_revision": "{{ base_branch }}",
        "namespace": "rhoai-tenant",
        "additional_param": None,
        "additional_value": None,
        "central_label": "red-hat-data-services/konflux-central",
        "platforms": EXPECTED_PLATFORMS,
        "required_arches": REQUIRED_BUILD_ARCHES,
        "check_app_prefix": "konflux-internal",
        "check_name_contains": "on-pull-request",
    },
    "red-hat-data-services-legacy": {
        "image": "quay.io/rhoai/pull-request-pipelines:mlflow-{{revision}}",
        "pr_image_tag": "mlflow-{{revision}}",
        "central_url": "https://github.com/red-hat-data-services/konflux-central.git",
        "pipeline_path": "pipelines/multi-arch-container-build.yaml",
        "pipeline_revision": "{{ target_branch }}",
        "namespace": "rhoai-tenant",
        "additional_param": "additional-tags",
        "additional_value": "pr-{{pull_request_number}}-into-{{target_branch}}",
        "central_label": "red-hat-data-services/konflux-central",
        "platforms": EXPECTED_PLATFORMS,
        "required_arches": REQUIRED_BUILD_ARCHES,
        "check_app_prefix": "konflux-internal",
        "check_name_contains": "on-pull-request",
    },
}
DEFAULT_TARGET = "opendatahub"


def resolve_target(target: str, base_branch: str = "") -> str:
    """Resolve the generic RHDS target to the profile for the PR base branch."""
    if target not in TARGETS:
        raise ValueError(f"unknown target {target!r}; choose from {sorted(TARGETS)}")
    if target != "red-hat-data-services" or not base_branch.strip():
        return target

    branch = base_branch.strip()
    if branch in {"main", "stable"}:
        return "red-hat-data-services"
    match = re.match(r"^rhoai-(\d+)\.(\d+)", branch)
    if match is None:
        return "red-hat-data-services"
    minor = int(match.group(2))
    if minor <= 6:
        return "red-hat-data-services-legacy"
    if minor == 7:
        return "red-hat-data-services-rhoai-3.7"
    return "red-hat-data-services"


def image_reference_parts(target: str, base_branch: str = "") -> tuple[str, str]:
    """Return the PR image repository and tag template for a target profile."""
    profile = TARGETS[resolve_target(target, base_branch)]
    repository, separator, _ = profile["image"].rpartition(":")
    if not separator or not repository:
        raise ValueError(f"target {target!r} has no tagged image reference")

    tag = profile["pr_image_tag"]
    placeholders = ("{{revision}}", "{{pull_request_number}}")
    if not any(placeholder in tag for placeholder in placeholders):
        raise ValueError(f"target {target!r} has no revision-scoped PR tag")
    remainder = tag
    for placeholder in placeholders:
        remainder = remainder.replace(placeholder, "")
    if "{{" in remainder or "}}" in remainder:
        raise ValueError(f"target {target!r} image tag has an unsupported template: {tag!r}")
    return repository, tag


def _emit(message: str) -> None:
    sys.stdout.write(message + "\n")


class ContractChecker:
    def __init__(self, root: Path, target: str = DEFAULT_TARGET, base_branch: str = "") -> None:
        resolved_target = resolve_target(target, base_branch)
        self.root = root.resolve()
        self.target_name = resolved_target
        self.target = TARGETS[resolved_target]
        self.base_branch = base_branch.strip()
        self.passed = 0
        self.failures: list[str] = []
        self.warnings: list[str] = []

    def require(self, condition: bool, message: str) -> None:
        if condition:
            self.passed += 1
        else:
            self.failures.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def read(self, relative: str) -> str:
        path = self.resolve_inside_root(self.root / relative, relative)
        if path is None:
            return ""
        if not path.is_file():
            self.require(False, f"{relative} is missing")
            return ""
        content = path.read_text(encoding="utf-8")
        if not content.strip():
            self.require(False, f"{relative} is empty")
            return ""
        return content

    def resolve(self, relative: str) -> Path:
        return (self.root / relative).resolve()

    def inside_root(self, path: Path) -> bool:
        try:
            path.relative_to(self.root)
            return True
        except ValueError:
            return False

    def require_inside_root(self, path: Path, label: str) -> bool:
        return self.resolve_inside_root(path, label) is not None

    def resolve_inside_root(self, path: Path, label: str) -> Path | None:
        resolved = path.resolve()
        inside = self.inside_root(resolved)
        self.require(inside, f"{label} resolves outside the repository: {path}")
        return resolved if inside else None

    def run(self) -> int:
        try:
            self.check_pipeline()
            self.check_dockerfile()
            self.check_rpm_lock()
            self.check_yarn_inputs()
            self.check_workflow()
        except Exception as exc:  # a checker crash must be a failure
            self.require(False, f"contract checker crashed: {type(exc).__name__}: {exc}")

        for warning in self.warnings:
            _emit(f"WARN: {warning}")
        for failure in self.failures:
            _emit(f"FAIL: {failure}")

        if self.failures:
            _emit(
                f"FAILED: {len(self.failures)} contract check(s) failed, "
                f"{self.passed} passed, {len(self.warnings)} warning(s)"
            )
            return 1

        _emit(
            f"PASS: {self.passed} Konflux contract checks passed ({len(self.warnings)} warning(s))"
        )
        return 0

    def check_pipeline(self) -> None:
        pr_pipelines = sorted((self.root / ".tekton").glob("*pull-request.yaml"))
        self.require(
            len(pr_pipelines) == 1,
            f"expected exactly one .tekton/*pull-request.yaml artifact, found "
            f"{[p.name for p in pr_pipelines]}",
        )

        text = self.read(".tekton/mlflow-pull-request.yaml")
        if not text:
            return

        if self.target_name == DEFAULT_TARGET:
            self.check_odh_pipeline_trigger(text)

        params = _spec_params(text)
        ref_params = _pipeline_ref_params(text)

        self.require(
            _template_matches(_param_scalar(params, "git-url"), "source_url"),
            "PipelineRun spec.params.git-url must be '{{source_url}}' so Konflux "
            "builds the PR head",
        )
        self.require(
            _template_matches(_param_scalar(params, "revision"), "revision"),
            "PipelineRun spec.params.revision must be '{{revision}}' so Konflux builds the PR head",
        )
        self.require(
            _param_scalar(params, "dockerfile") == EXPECTED_DOCKERFILE,
            f"PipelineRun dockerfile must be {EXPECTED_DOCKERFILE}",
        )
        self.require(
            _param_scalar(params, "path-context") == ".",
            "PipelineRun path-context must be . so the prefetch and image share one context",
        )
        self.require(
            _param_scalar(params, "hermetic") == "true",
            "PipelineRun hermetic must be true",
        )
        self.require(
            _param_scalar(params, "output-image") == self.target["image"],
            f"PipelineRun output-image must be {self.target['image']}",
        )
        self.require(
            _param_scalar(ref_params, "url") == self.target["central_url"],
            f"PipelineRun must resolve {self.target['central_url']}",
        )
        expected_pipeline_revision = self.target["pipeline_revision"]
        if expected_pipeline_revision == "{{ base_branch }}":
            expected_pipeline_revision = self.base_branch
            self.require(
                bool(expected_pipeline_revision),
                "the selected RHDS pipeline profile requires the PR base branch",
            )
        self.require(
            _param_scalar(ref_params, "revision") == expected_pipeline_revision,
            f"PipelineRun central revision must be {expected_pipeline_revision!r}",
        )
        self.require(
            _param_scalar(ref_params, "pathInRepo") == self.target["pipeline_path"],
            f"PipelineRun must resolve {self.target['pipeline_path']}",
        )
        self.require(
            _metadata_namespace(text) == self.target["namespace"],
            f"PipelineRun namespace must be {self.target['namespace']}",
        )
        if additional_param := self.target["additional_param"]:
            additional_values = _param_list(params, additional_param)
            self.require(
                self.target["additional_value"] in additional_values,
                f"PipelineRun {additional_param} must include {self.target['additional_value']!r}",
            )

        self.check_build_platforms(params)
        self.check_prefetch(params)
        self.check_prefetch_resources(text)

    def check_odh_pipeline_trigger(self, text: str) -> None:
        # Recognize the checked-in plain/folded-line annotation, not arbitrary YAML or CEL.
        metadata = _mapping_block(text, "metadata", 0)
        annotations = _mapping_block(metadata, "annotations", 2)
        trigger = re.search(
            r"(?m)^    pipelinesascode\.tekton\.dev/on-cel-expression:[ \t]*"
            r"([^\n]*(?:\n(?:[ \t]*(?=\n)| {5,}[^\n]*))*)",
            annotations,
        )
        if trigger is None or not re.fullmatch(
            rf'event\s*==\s*"pull_request"\s*&&\s*target_branch\s*==\s*"{ODH_PUBLISHED_IMAGE_BASE}"',
            trigger[1].strip(),
        ):
            self.warn(
                "ODH PipelineRun on-cel-expression no longer matches the reviewed PR trigger; "
                "verify it agrees with the konflux-image gate for base branch "
                f"{ODH_PUBLISHED_IMAGE_BASE!r}"
            )

    def check_build_platforms(self, text: str) -> None:
        platforms = _param_list(text, "build-platforms")
        self.require(bool(platforms), "PipelineRun must declare build-platforms")
        if not platforms:
            return

        arches = [platform.rsplit("/", 1)[-1] for platform in platforms]
        required_arches = self.target["required_arches"]
        missing = [arch for arch in required_arches if arch not in arches]
        self.require(
            not missing,
            "PipelineRun build-platforms is missing required architecture leg(s): "
            + ", ".join(missing),
        )
        self.require(
            len(arches) == len(set(arches)),
            f"PipelineRun build-platforms contains duplicate architectures: {platforms}",
        )
        if tuple(platforms) != self.target["platforms"]:
            self.warn(
                "PipelineRun runner labels changed from the reviewed contract "
                f"{list(self.target['platforms'])} to {platforms}; "
                "all required architecture legs are still present"
            )
        if len(required_arches) == len(REQUIRED_BUILD_ARCHES):
            _emit(
                "INFO: GitHub Actions builds linux/amd64 only. The four Tekton "
                "build-platforms above are the multi-arch contract; an amd64 image is not "
                "evidence for arm64, ppc64le or s390x."
            )
        else:
            _emit(
                "INFO: GitHub Actions builds linux/amd64 only. The selected Tekton "
                f"profile builds {', '.join(required_arches)}; the local image is not "
                "evidence for the other architecture legs."
            )

    def check_prefetch(self, text: str) -> None:
        raw_prefetch = _param_scalar(text, "prefetch-input")
        if not raw_prefetch:
            self.require(False, "PipelineRun prefetch-input must be a JSON array")
            return
        try:
            prefetch = json.loads(raw_prefetch)
        except json.JSONDecodeError as exc:
            self.require(False, f"PipelineRun prefetch-input is not valid JSON: {exc}")
            return
        if not isinstance(prefetch, list):
            self.require(False, "PipelineRun prefetch-input must be a JSON array")
            return

        types = sorted(entry.get("type") for entry in prefetch if isinstance(entry, dict))
        self.require(
            types == ["pip", "pip", "rpm", "yarn"],
            f"expected two pip prefetches plus one yarn and one rpm prefetch, found {types}",
        )

        pip_entries = [entry for entry in prefetch if entry.get("type") == "pip"]
        yarn_entries = [entry for entry in prefetch if entry.get("type") == "yarn"]
        rpm_entries = [entry for entry in prefetch if entry.get("type") == "rpm"]
        self.require(
            len(pip_entries) == 2, f"expected two pip prefetches, found {len(pip_entries)}"
        )
        self.require(
            len(yarn_entries) == 1, f"expected one yarn prefetch, found {len(yarn_entries)}"
        )
        self.require(len(rpm_entries) == 1, f"expected one rpm prefetch, found {len(rpm_entries)}")

        covered: set[str] = set()
        for entry in pip_entries:
            entry_path = entry.get("path")
            requirements = entry.get("requirements_files")
            self.require(
                isinstance(entry_path, str) and entry_path != "",
                f"pip prefetch has no path: {entry}",
            )
            self.require(
                isinstance(requirements, list) and bool(requirements),
                f"pip prefetch at {entry_path!r} has no requirements_files",
            )
            if not isinstance(entry_path, str) or not isinstance(requirements, list):
                continue

            prefetch_path = self.resolve(entry_path)
            self.require(
                prefetch_path.is_dir() and self.inside_root(prefetch_path),
                f"pip prefetch path {entry_path!r} does not exist inside the repository",
            )
            for requirement in requirements:
                if not isinstance(requirement, str) or Path(requirement).is_absolute():
                    self.require(False, f"invalid pip requirement path {requirement!r}")
                    continue
                relative = posixpath.normpath(posixpath.join(entry_path, requirement))
                resolved = self.resolve(relative)
                self.require(
                    self.inside_root(resolved) and resolved.is_file(),
                    f"prefetched pip requirements file {relative!r} does not exist",
                )
                covered.add(relative)

        dockerfile = self.read(EXPECTED_DOCKERFILE)
        dockerfile_requirements = _dockerfile_requirements_paths(dockerfile)
        self.require(
            bool(dockerfile_requirements),
            "Dockerfile.konflux must install from at least one requirements file",
        )
        for requirement in sorted(set(PIP_REQUIREMENTS) | dockerfile_requirements):
            self.require(
                requirement in covered,
                f"Dockerfile requirements file {requirement!r} is not covered by any pip prefetch",
            )

        pypi_entries = [
            entry
            for entry in pip_entries
            if "requirements/konflux-pypi-requirements.txt" in entry.get("requirements_files", [])
        ]
        self.require(
            len(pypi_entries) == 1,
            "the PyPI wheel prefetch must be a single dedicated pip input",
        )

        aipcc_entries = [
            entry
            for entry in pip_entries
            if entry.get("path") == "requirements"
            and "konflux-aipcc-requirements.txt" in entry.get("requirements_files", [])
        ]
        self.require(
            len(aipcc_entries) == 1,
            "the runtime/build AIPCC requirements must be prefetched from requirements/",
        )
        for entry in aipcc_entries:
            binary = entry.get("binary")
            self.require(
                isinstance(binary, dict) and binary.get("arch") == ":all:",
                "the AIPCC pip prefetch must set binary.arch to :all: for every build platform",
            )

        for entry in pypi_entries:
            binary = entry.get("binary")
            if not (isinstance(binary, dict) and binary.get("arch") == ":all:"):
                self.warn(
                    "the PyPI prefetch has no binary.arch=:all: while the selected profile "
                    f"builds {len(self.target['required_arches'])} architectures; "
                    "confirm Hermeto fetches k8s/psycopg2 wheels for all legs "
                    f"and pin the follow-up in {self.target['central_label']}"
                )

        for entry in yarn_entries:
            self.check_prefetch_path(entry, "mlflow/server/js", "yarn")
        for entry in rpm_entries:
            self.check_prefetch_path(entry, "requirements", "rpm")

    def check_prefetch_path(self, entry: dict[str, object], expected: str, kind: str) -> None:
        path = entry.get("path")
        self.require(path == expected, f"{kind} prefetch path must be {expected!r}, found {path!r}")
        if isinstance(path, str):
            resolved = self.resolve(path)
            self.require(
                resolved.is_dir() and self.inside_root(resolved),
                f"{kind} prefetch path {path!r} does not exist inside the repository",
            )

    def check_prefetch_resources(self, text: str) -> None:
        marker = "pipelineTaskName: prefetch-dependencies"
        start = text.find(marker)
        if start < 0:
            self.warn(
                "PipelineRun has no taskRunSpecs entry for prefetch-dependencies. "
                "Yarn Berry prefetch has hung or timed out under memory pressure; "
                f"confirm the {self.target['central_label']} prefetch resources"
            )
            return
        block = text[start : start + 400]
        if not re.search(r"memory:\s*['\"]?6Gi['\"]?", block):
            self.warn(
                "PipelineRun prefetch-dependencies does not keep the reviewed 6Gi "
                "memory guard. Yarn Berry prefetch has hung or timed out without it; "
                f"confirm the {self.target['central_label']} task resources"
            )

    def check_dockerfile(self) -> None:
        text = self.read(EXPECTED_DOCKERFILE)
        if not text:
            return
        stage_starts = list(re.finditer(r"(?m)^FROM\s+.+$", text))
        self.require(
            len(stage_starts) == 3,
            f"expected three Dockerfile stages, found {len(stage_starts)}",
        )
        final_stage = text[stage_starts[-1].end() :] if stage_starts else ""

        self.require(
            not re.search(r"(?m)^COPY\s+\.\s+\.", final_stage),
            "final stage must not copy the source tree into /app; it can shadow site-packages",
        )
        self.require(
            not re.search(r"(?m)^COPY\s+--from=python-builder\s+\.\s+\.", final_stage),
            "final stage must not copy the python-builder source tree into /app",
        )

        requirement_refs = set(re.findall(r"requirements/([A-Za-z0-9_.-]+\.txt)", text))
        for requirement in PIP_REQUIREMENTS:
            self.require(
                requirement.rsplit("/", 1)[-1] in requirement_refs,
                f"Dockerfile does not consume {requirement}",
            )

        self.require(
            "pip wheel" in text and "requirements/konflux-pypi-requirements.txt" in text,
            "Dockerfile must build the PyPI wheel set from konflux-pypi-requirements.txt",
        )
        self.require(
            "pip install" in text and "requirements/konflux-build-aipcc-requirements.txt" in text,
            "Dockerfile must install the build AIPCC requirements",
        )
        self.require(
            "requirements/konflux-aipcc-requirements.txt" in text
            and "/tmp/konflux-aipcc-requirements.txt" in text,
            "Dockerfile must install the runtime AIPCC requirements",
        )
        self.require(
            "cp pyproject.release.toml pyproject.toml" in text,
            "Dockerfile must build the release metadata, not the upstream development pyproject",
        )
        for target in ("libs/tracing", "libs/skinny", "."):
            self.require(
                f"python -m build --wheel --outdir /tmp/dist {target}" in text,
                f"Dockerfile must build the source wheel for {target}",
            )

        install_match = re.search(r"(?m)^\s*microdnf\s+install\s+(?P<args>[^&\n]+)", final_stage)
        self.require(install_match is not None, "final stage must install RPMs with microdnf")
        direct_packages: list[str] = []
        if install_match:
            try:
                tokens = shlex.split(install_match.group("args"))
            except ValueError as exc:
                self.require(False, f"cannot parse microdnf install arguments: {exc}")
            else:
                direct_packages = [token for token in tokens if not token.startswith("-")]
                self.require(
                    bool(direct_packages),
                    "microdnf install did not declare any direct runtime packages",
                )

        cmd_match = re.search(r"(?m)^CMD\s+(?P<json>\[.*\])\s*$", final_stage)
        self.require(cmd_match is not None, "final stage must declare the container CMD")
        if cmd_match:
            try:
                command = json.loads(cmd_match.group("json"))
            except json.JSONDecodeError as exc:
                self.require(False, f"container CMD is not valid JSON: {exc}")
            else:
                self.require(
                    command == EXPECTED_CMD,
                    f"container CMD changed from the reviewed contract: {command}",
                )

        self.require(
            re.search(r"(?m)^USER\s+1001\s*$", final_stage) is not None,
            "final stage must run as UID 1001",
        )
        self.require(
            "update-crypto-policies --set DEFAULT:PQ" in final_stage,
            "final stage must set crypto policy DEFAULT:PQ",
        )
        self.require(
            "python3.12 -m pip check" in final_stage,
            "final stage must run pip check",
        )
        self.require(
            "python3.12 -m mlflow server --help" in final_stage,
            "final stage must exercise the MLflow server entry point",
        )
        self.require(
            'entry_points(group="mlflow.workspace_provider")["kubernetes"].load()' in final_stage,
            "final stage must load the kubernetes workspace provider entry point",
        )
        self.require(
            'entry_points(group="mlflow.app")["kubernetes-auth"].load()' in final_stage,
            "final stage must load the kubernetes-auth app entry point",
        )
        self.require(
            "COPY --from=ui-builder /opt/app-root/src/build" in final_stage,
            "final stage must copy the UI build from ui-builder",
        )

        self.require(
            "yarn install --immutable" in text,
            "UI builder must run yarn install --immutable",
        )
        self.require(
            "yarn build:federated" in text,
            "UI builder must produce the federated remoteEntry assets",
        )
        self.require(
            "YARN_ENABLE_GLOBAL_CACHE=true" in text,
            "UI builder must use the Hermeto-provided Yarn global cache",
        )
        self.require(
            "YARN_ENABLE_OFFLINE_MODE=true" in text,
            "UI builder must enable Yarn offline mode when Hermeto is present",
        )
        self.require(
            "YARN_ENABLE_NETWORK=false" in text,
            "UI builder must disable the Yarn network when Hermeto is present",
        )
        self.require(
            "/cachi2/cachi2.env" in text,
            "UI builder must source the Hermeto prefetch environment",
        )
        if "/cachi2/cachi2.env" in text and "/hermeto/hermeto.env" not in text:
            self.warn(
                "Dockerfile sources only /cachi2/cachi2.env. If "
                f"{self.target['central_label']} moves to hermeto.repo without a matching "
                "buildah task, RPM downloads will be blocked. "
                "Track this as a pinned-central follow-up; a local build cannot fix it"
            )

        self.check_rpm_packages(direct_packages)

    def check_rpm_packages(self, direct_packages: list[str]) -> None:
        in_text = self.read("requirements/rpms.in.yaml")
        if not in_text:
            return
        declared = _yaml_list(in_text, "packages")
        self.require(bool(declared), "requirements/rpms.in.yaml must declare packages")
        self.require(
            set(direct_packages) == set(declared),
            "microdnf packages and requirements/rpms.in.yaml packages differ: "
            f"dockerfile={sorted(direct_packages)} lock-input={sorted(declared)}",
        )

    def check_rpm_lock(self) -> None:
        in_text = self.read("requirements/rpms.in.yaml")
        lock_text = self.read("requirements/rpms.lock.yaml")
        if not in_text or not lock_text:
            return

        declared = _yaml_list(in_text, "packages")
        in_arches = _yaml_list(in_text, "arches")
        self.require(
            set(in_arches) == set(REQUIRED_ARCHES),
            f"rpms.in.yaml arches must be {list(REQUIRED_ARCHES)}, found {in_arches}",
        )

        containerfile = _yaml_scalar(in_text, "containerfile")
        self.require(
            containerfile == f"../{EXPECTED_DOCKERFILE}",
            f"rpms.in.yaml context.containerfile must be ../{EXPECTED_DOCKERFILE}",
        )
        if containerfile:
            resolved = (self.root / "requirements" / containerfile).resolve()
            self.require(
                self.inside_root(resolved) and resolved.is_file(),
                f"rpms.in.yaml context.containerfile {containerfile!r} does not exist",
            )

        lock_arches = _parse_rpm_lock(lock_text)
        self.require(
            set(lock_arches) == set(REQUIRED_ARCHES),
            f"rpms.lock.yaml arches must be {list(REQUIRED_ARCHES)}, found {sorted(lock_arches)}",
        )
        for arch in REQUIRED_ARCHES:
            binary_names = {
                package["name"]
                for package in lock_arches.get(arch, [])
                if package.get("name") and not _is_source_rpm(package.get("url", ""))
            }
            self.require(
                bool(binary_names),
                f"rpms.lock.yaml has no binary package context for {arch}",
            )
            for package in declared:
                provided_by = {package} | RPM_PROVIDES.get(package, set())
                self.require(
                    bool(provided_by & binary_names),
                    f"runtime RPM {package!r} is missing from the {arch} lock context; "
                    "a hermetic microdnf install would block",
                )
            self.require(
                "crypto-policies-scripts" in binary_names,
                f"crypto-policies-scripts is missing from the {arch} lock context; "
                "this is the known crypto-policies/DEFAULT:PQ hermetic break",
            )

    def check_yarn_inputs(self) -> None:
        js_dir = self.root / "mlflow/server/js"
        yarnrc = self.resolve_inside_root(js_dir / ".yarnrc.yml", "Yarn config")
        package_json = self.resolve_inside_root(js_dir / "package.json", "Yarn package.json")
        yarn_lock = self.resolve_inside_root(js_dir / "yarn.lock", "Yarn lockfile")
        if yarnrc is None or package_json is None or yarn_lock is None:
            return
        self.require(yarnrc.is_file(), "mlflow/server/js/.yarnrc.yml is missing")
        self.require(package_json.is_file(), "mlflow/server/js/package.json is missing")
        self.require(yarn_lock.is_file(), "mlflow/server/js/yarn.lock is missing")
        if not (yarnrc.is_file() and package_json.is_file() and yarn_lock.is_file()):
            return

        yarnrc_text = yarnrc.read_text(encoding="utf-8")
        self.require(
            _yarnrc_value(yarnrc_text, "nodeLinker") == "node-modules",
            "Yarn must use the node-modules linker expected by the Dockerfile",
        )
        self.require(
            "enableImmutableInstalls: false" not in yarnrc_text,
            ".yarnrc.yml must not disable immutable installs",
        )
        yarn_path = _yarnrc_value(yarnrc_text, "yarnPath")
        self.require(bool(yarn_path), ".yarnrc.yml must pin yarnPath")
        if yarn_path:
            release_path = self.resolve_inside_root(js_dir / yarn_path, "checked-in Yarn release")
            if release_path is not None:
                self.require(
                    release_path.is_file(),
                    f"checked-in Yarn release {yarn_path!r} is missing",
                )

        try:
            package = json.loads(package_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            self.require(False, f"package.json is not valid JSON: {exc}")
            return

        package_manager = package.get("packageManager", "")
        self.require(
            isinstance(package_manager, str) and package_manager.startswith("yarn@"),
            "package.json must pin the Yarn version through packageManager",
        )
        if isinstance(package_manager, str) and yarn_path:
            expected_release = f"yarn-{package_manager.split('@', 1)[-1]}.cjs"
            self.require(
                expected_release in yarn_path,
                f"packageManager {package_manager!r} does not match yarnPath {yarn_path!r}",
            )

        supported = _yarn_supported_cpus(yarnrc_text)
        for cpu in ("x64", "arm64", "ppc64", "s390x"):
            self.require(
                cpu in supported,
                f"Yarn supportedArchitectures.cpu is missing {cpu} for the multi-arch image",
            )

        for workspace in package.get("workspaces", []) or []:
            workspace_path = self.resolve_inside_root(
                js_dir / workspace, f"Yarn workspace {workspace!r}"
            )
            if workspace_path is not None:
                workspace_package = self.resolve_inside_root(
                    workspace_path / "package.json",
                    f"Yarn workspace {workspace!r} package.json",
                )
                self.require(
                    workspace_package is not None and workspace_package.is_file(),
                    f"Yarn workspace {workspace!r} has no package.json",
                )

        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            for dependency, spec in (package.get(section) or {}).items():
                if not isinstance(spec, str) or not spec.startswith("file:"):
                    continue
                relative = spec[len("file:") :]
                target = self.resolve_inside_root(
                    js_dir / relative, f"local Yarn dependency {dependency!r}"
                )
                if target is not None:
                    self.require(
                        target.exists(),
                        f"local Yarn dependency {dependency!r} points at missing {relative!r}",
                    )

        patch_text = (
            package_json.read_text(encoding="utf-8") + "\n" + yarn_lock.read_text(encoding="utf-8")
        )
        patch_refs = set(re.findall(r"#([A-Za-z0-9_./@!-]+\.(?:patch|diff))", patch_text))
        self.require(bool(patch_refs), "no checked-in Yarn patch references were found")
        for patch_ref in sorted(patch_refs):
            if "builtin" in patch_ref:
                continue
            patch_path = self.resolve_inside_root(
                js_dir / patch_ref, f"Yarn patch reference {patch_ref!r}"
            )
            if patch_path is not None:
                self.require(
                    patch_path.is_file(),
                    f"Yarn patch reference {patch_ref!r} does not resolve to a checked-in file",
                )

        vendor = self.resolve_inside_root(js_dir / "vendor/design-system", "vendored design-system")
        if vendor is None:
            return
        vendor_package_path = self.resolve_inside_root(
            vendor / "package.json", "vendored design-system package.json"
        )
        self.require(
            vendor_package_path is not None and vendor_package_path.is_file(),
            "vendored design-system package.json is missing",
        )
        if vendor_package_path is not None and vendor_package_path.is_file():
            try:
                vendor_package = json.loads(vendor_package_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                self.require(False, f"vendored design-system package.json is invalid: {exc}")
            else:
                for field in ("main", "types"):
                    value = vendor_package.get(field)
                    target = (
                        self.resolve_inside_root(vendor / value, f"vendored design-system {field}")
                        if isinstance(value, str)
                        else None
                    )
                    self.require(
                        target is not None and target.is_file(),
                        f"vendored design-system {field} target {value!r} is missing",
                    )
        for asset in ("dist/index.js", "dist/index.css", "dist-types/index.d.ts"):
            asset_path = self.resolve_inside_root(
                vendor / asset, f"vendored design-system asset {asset!r}"
            )
            self.require(
                asset_path is not None and asset_path.is_file(),
                f"vendored design-system asset {asset!r} is missing",
            )

    def check_workflow(self) -> None:
        workflow = self.read(".github/workflows/pr-build-validation.yml")
        script = self.read("scripts/validate-build.sh")
        image_script = self.read("scripts/validate-image.sh")
        image_checks = self.read("scripts/konflux_image_checks.py")
        skip_gate = self.read("scripts/konflux_skip_gate.py")
        summary_script = self.read("scripts/konflux_summary.py")
        konflux_image_script = self.read("scripts/validate-konflux-image.sh")
        if not all((
            workflow,
            script,
            image_script,
            image_checks,
            skip_gate,
            summary_script,
            konflux_image_script,
        )):
            return

        self.require("workflow_dispatch:" in workflow, "workflow must support workflow_dispatch")
        self.require(
            "PR_TITLE" not in workflow and "skip-konflux-sim" not in workflow,
            "workflow must not allow PR title or label skip overrides",
        )
        self.require(
            "scripts/konflux_skip_gate.py" in workflow,
            "workflow must use the fail-closed skip gate",
        )
        self.require(
            "scripts/konflux_summary.py" in workflow,
            "workflow must use the fail-closed summary evaluator",
        )
        self.require(
            "scripts/validate-konflux-image.sh" in workflow,
            "workflow must validate the published Konflux image",
        )
        self.require(
            "konflux-image:" in workflow,
            "workflow must contain a job for the published Konflux image",
        )
        self.require(
            "python3 -m unittest discover -s scripts/tests" in workflow,
            "workflow must run the validation harness regression tests",
        )
        self.require(
            workflow.count("github.event.pull_request.head.sha || github.sha") >= 5,
            "validation jobs must build the PR head SHA that Konflux builds",
        )
        self.require(
            workflow.count("github.event.pull_request.head.repo.full_name || github.repository")
            >= 5,
            "validation jobs must check out the PR head repository",
        )
        self.require(
            not re.search(r"(?m)^\s{4}paths(?:-ignore)?:", workflow),
            "workflow-level path filters would strand the required summary check",
        )
        self.require(
            "scripts/validate-build.sh image" in workflow,
            "workflow must invoke scripts/validate-build.sh image",
        )
        self.require(
            'bash "$ROOT_DIR/scripts/validate-build.sh" image-existing' in konflux_image_script,
            "the Konflux image validator must exercise scripts/validate-build.sh image-existing",
        )
        self.require(
            image_script.startswith("#!/usr/bin/env bash\nset -euo pipefail\n"),
            "scripts/validate-image.sh must use the Bash shebang and set -euo pipefail",
        )
        self.require(
            "KONFLUX_IMAGE_REF" in script,
            "scripts/validate-build.sh must support validating an existing image",
        )
        self.require(
            "--entrypoint /bin/bash" in script and "/tmp/validate-image.sh" in script,
            "image validation must invoke scripts/validate-image.sh under Bash",
        )
        self.require(
            "python3.12 /tmp/konflux_image_checks.py" in image_script,
            "scripts/validate-image.sh must dispatch the extracted image checks",
        )
        self.require(
            "scripts/konflux_image_checks.py:/tmp/konflux_image_checks.py:ro" in script,
            "scripts/validate-build.sh must mount the extracted image checks read-only",
        )
        self.require(
            "KONFLUX_TARGET: opendatahub" in workflow,
            "workflow must use the ODH Konflux target profile",
        )
        self.require(
            "  check-skip:\n    if: github.repository == 'opendatahub-io/mlflow'\n" in workflow,
            "skip evaluation must only run in opendatahub-io/mlflow",
        )
        self.require(
            "PR_NUMBER" in workflow and "github.event.pull_request.number" in workflow,
            "published-image validation must render the PR-number image tag",
        )
        self.require(
            "KONFLUX_IMAGE_REPOSITORY:" not in workflow
            and "KONFLUX_IMAGE_TAG_PREFIX:" not in workflow
            and "KONFLUX_CHECK_NAME:" not in workflow,
            "published-image validation must derive its reference from the target profile",
        )
        self.require(
            "KONFLUX_WAIT_ATTEMPTS" not in konflux_image_script
            and "SECONDS" in konflux_image_script
            and "KONFLUX_WAIT_BUDGET_SECONDS" in konflux_image_script
            and "KONFLUX_PULL_BUDGET_SECONDS" in konflux_image_script,
            "Konflux polling must use an elapsed-time budget that fits the job timeout",
        )
        self.require(
            not re.search(r"(?m)^\s*matrix:", workflow),
            "workflow must build one artifact, not a matrix of architecture variants",
        )
        self.require(
            ".gitmodules" in skip_gate and "documentation-only" in skip_gate,
            "skip gate must default unclassified paths, including .gitmodules, to validation",
        )
        self.require(
            "SAFE_SKIP_REASONS" in summary_script,
            "summary must restrict successful skips to reviewed reasons",
        )
        self.require(
            "git.commit" in konflux_image_script
            and "docker buildx imagetools inspect" in konflux_image_script,
            "Konflux image validation must record the digest and verify the source revision",
        )

        docker_builds = []
        lines = script.splitlines()
        index = 0
        while index < len(lines):
            if not re.match(r"\s*docker build\b", lines[index]):
                index += 1
                continue
            block = [lines[index]]
            while lines[index].rstrip().endswith("\\") and index + 1 < len(lines):
                index += 1
                block.append(lines[index])
            docker_builds.append("\n".join(block))
            index += 1
        target_flag = r"(?:^|\s)--target(?:=|\s+)"
        self.require(
            len(docker_builds) == 2
            and re.search(target_flag + r"ui-builder(?=\s|$)", docker_builds[0]) is not None
            and re.search(target_flag, docker_builds[1]) is None,
            "scripts/validate-build.sh must pre-build --target ui-builder before the final image",
        )
        for build in docker_builds:
            self.require(
                "--platform linux/amd64" in build,
                "the CI image build must explicitly target linux/amd64",
            )

        checkout_count = len(re.findall(r"uses:\s*actions/checkout@", workflow))
        persist_count = len(re.findall(r"persist-credentials:\s*false", workflow))
        self.require(checkout_count > 0, "workflow must check out the repository")
        self.require(
            checkout_count == persist_count,
            f"every checkout needs persist-credentials: false ({checkout_count} checkouts, "
            f"{persist_count} opt-outs)",
        )

        for action in re.findall(r"(?m)^\s*uses:\s*(\S+)", workflow):
            if action.startswith("./"):
                continue
            self.require(
                re.search(r"@[0-9a-f]{40}$", action) is not None,
                f"external action {action!r} is not pinned to a commit SHA",
            )
        self.require(
            not re.search(r"(?m)^\s+[a-z-]+:\s*write\s*$", workflow),
            "workflow must not request write permissions",
        )
        self.require(
            not re.search(r"(?m)^\s*permissions:\s*(?:write-all|write)\s*$", workflow),
            "workflow must not request scalar write permissions",
        )
        self.require(
            "  summary:\n    if: always() && github.repository == 'opendatahub-io/mlflow'\n"
            in workflow,
            "summary must always run in opendatahub-io/mlflow and skip outside it",
        )
        self.require(
            "needs.check-skip.outputs.should-skip" in workflow,
            "validation jobs must consume the single skip gate output",
        )
        self.require(
            "should-skip" in workflow and "outputs:" in workflow,
            "check-skip must declare the should-skip output",
        )
        validation_guard = (
            "needs.check-skip.result == 'success' && "
            "needs.check-skip.outputs.should-skip == 'false'"
        )
        jobs = _mapping_block(workflow, "jobs", 0)
        for job in (
            "static-contract",
            "python-hermetic-preflight",
            "yarn-hermetic-preflight",
            "image-validation",
            "konflux-image",
        ):
            guard = validation_guard
            if job == "konflux-image":
                guard += " && needs.check-skip.outputs.publishes-image == 'true'"
            self.require(
                _mapping_scalar(_mapping_block(jobs, job, 2), "if", 4) == guard,
                f"{job} must require a successful explicit false skip decision"
                + (" and an eligible image base branch" if job == "konflux-image" else ""),
            )
        self.require(
            not re.search(r"(?m)^ {4}branches(?:-ignore)?:", workflow),
            "workflow-level branch filters would suppress non-master validation",
        )
        base_ref_env = "BASE_REF: ${{ github.base_ref }}"
        skip_job = _mapping_block(jobs, "check-skip", 2)
        publish_guard = (
            f'[[ "$EVENT_NAME" == "pull_request" && "$BASE_REF" == "{ODH_PUBLISHED_IMAGE_BASE}" ]]'
        )
        self.require(
            base_ref_env in skip_job
            and "publishes-image: ${{ steps.gate.outputs.publishes-image }}" in skip_job
            and publish_guard in skip_job,
            "check-skip must expose published-image eligibility for the reviewed PR base branch",
        )
        self.require(
            base_ref_env in _mapping_block(jobs, "summary", 2),
            "summary must receive the pull request base ref",
        )


def _dockerfile_requirements_paths(text: str) -> set[str]:
    """Return every requirements/ file installed with ``-r`` in the Dockerfile.

    A file copied to /tmp is resolved back to its COPY source, so adding a new
    ``-r /tmp/...`` install cannot bypass the prefetch coverage check.
    """
    copied: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"^\s*COPY\s+(\S+)\s+(\S+)\s*$", line)
        if match and match.group(1).startswith("requirements/"):
            source, destination = match.groups()
            if destination.endswith("/"):
                destination = posixpath.join(destination, posixpath.basename(source))
            copied[posixpath.normpath(destination)] = source

    paths: set[str] = set()
    for match in re.finditer(r"(?:^|\s)-r\s+(\S+)", text):
        operand = match.group(1)
        source = copied.get(posixpath.normpath(operand), operand)
        if source.startswith("requirements/"):
            paths.add(posixpath.normpath(source))
    return paths


def _line_indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _mapping_block(text: str, key: str, indent: int) -> str:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if _line_indent(line) != indent or line.strip() != f"{key}:":
            continue
        block: list[str] = []
        for child in lines[index + 1 :]:
            if child.strip() and not child.lstrip().startswith("#"):
                child_indent = _line_indent(child)
                if child_indent < indent:
                    break
                if child_indent == indent and not child.lstrip().startswith("-"):
                    break
            block.append(child)
        return "\n".join(block)
    return ""


def _spec_params(text: str) -> str:
    return _mapping_block(_mapping_block(text, "spec", 0), "params", 2)


def _pipeline_ref_params(text: str) -> str:
    spec = _mapping_block(text, "spec", 0)
    return _mapping_block(_mapping_block(spec, "pipelineRef", 2), "params", 4)


def _mapping_scalar(text: str, key: str, indent: int) -> str | None:
    prefix = " " * indent + f"{key}:"
    for line in text.splitlines():
        if not line.startswith(prefix):
            continue
        value = line[len(prefix) :].strip()
        if not value:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        return value
    return None


def _metadata_namespace(text: str) -> str | None:
    metadata = _mapping_block(text, "metadata", 0)
    return _mapping_scalar(metadata, "namespace", 2)


def _template_matches(value: str | None, name: str) -> bool:
    return value is not None and re.fullmatch(r"\{\{\s*" + re.escape(name) + r"\s*\}\}", value)


def _param_scalar(text: str, name: str) -> str | None:
    match = re.search(
        rf"(?m)^\s*-\s+name:\s*{re.escape(name)}\s*\n\s*value:\s*(?P<value>[^\n]*)$",
        text,
    )
    if not match:
        return None
    value = match.group("value").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


def _param_list(text: str, name: str) -> list[str]:
    match = re.search(
        rf"(?m)^\s*-\s+name:\s*{re.escape(name)}\s*\n\s*value:\s*\n"
        rf"(?P<body>(?:[ \t]*-[ \t]+\S[^\n]*\n?)+)",
        text,
    )
    if not match:
        return []
    values: list[str] = []
    for line in match.group("body").splitlines():
        if not line.strip():
            continue
        value = re.sub(r"^\s*-\s*", "", line).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values.append(value)
    return values


def _yaml_list(text: str, key: str) -> list[str]:
    match = re.search(
        rf"(?m)^{re.escape(key)}:\s*\n(?P<body>(?:[ \t]*-[ \t]+\S[^\n]*\n?)+)",
        text,
    )
    if not match:
        return []
    return [
        re.sub(r"^\s*-\s*", "", line).strip()
        for line in match.group("body").splitlines()
        if line.strip()
    ]


def _yaml_scalar(text: str, key: str) -> str | None:
    match = re.search(
        rf"(?m)^\s*{re.escape(key)}:\s*(?P<value>[^#\n]+?)\s*$",
        text,
    )
    return match.group("value").strip().strip("'\"") if match else None


def _parse_rpm_lock(text: str) -> dict[str, list[dict[str, str]]]:
    arches: dict[str, list[dict[str, str]]] = {}
    current_arch: str | None = None
    current_package: dict[str, str] | None = None
    for line in text.splitlines():
        if arch_match := re.match(r"^- arch:\s*(\S+)\s*$", line):
            current_arch = arch_match.group(1)
            arches[current_arch] = []
            current_package = None
            continue
        url_match = re.match(r"^  - url:\s*(\S+)\s*$", line)
        if url_match and current_arch:
            current_package = {"url": url_match.group(1)}
            arches[current_arch].append(current_package)
            continue
        name_match = re.match(r"^    name:\s*(\S+)\s*$", line)
        if name_match and current_package is not None:
            current_package["name"] = name_match.group(1)
    return arches


def _is_source_rpm(url: str) -> bool:
    return url.endswith(".src.rpm") or "/source/" in url


def _yarnrc_value(text: str, key: str) -> str | None:
    match = re.search(rf"(?m)^{re.escape(key)}:\s*(?P<value>[^\n#]+?)\s*$", text)
    return match.group("value").strip() if match else None


def _yarn_supported_cpus(text: str) -> set[str]:
    """Read only supportedArchitectures.cpu, not other architecture lists."""
    cpus: set[str] = set()
    in_supported = False
    in_cpu = False
    for line in text.splitlines():
        if line.startswith("supportedArchitectures:"):
            in_supported = True
            continue
        if not in_supported:
            continue
        if line and not line[0].isspace():
            break
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("cpu:"):
            in_cpu = True
            inline = stripped[len("cpu:") :].strip()
            if inline.startswith("[") and inline.endswith("]"):
                cpus.update(
                    part.strip().strip("'\"") for part in inline[1:-1].split(",") if part.strip()
                )
            continue
        if stripped.endswith(":") and not stripped.startswith("-"):
            in_cpu = False
            continue
        if in_cpu:
            if match := re.match(r"^-\s*(\S+)", stripped):
                cpus.add(match.group(1))
    return cpus


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root",
    )
    parser.add_argument(
        "--target",
        choices=sorted(TARGETS),
        default=os.environ.get("KONFLUX_TARGET", DEFAULT_TARGET),
        help="Product target profile (default: KONFLUX_TARGET or opendatahub)",
    )
    parser.add_argument(
        "--base-branch",
        default=os.environ.get("KONFLUX_BASE_BRANCH", ""),
        help="PR base branch used to select the RHDS profile (default: KONFLUX_BASE_BRANCH)",
    )
    parser.add_argument(
        "--print-image-reference",
        action="store_true",
        help="Print the target profile's PR image repository, tag template and check name as JSON",
    )
    args = parser.parse_args()
    if args.print_image_reference:
        profile = TARGETS[resolve_target(args.target, args.base_branch)]
        repository, tag_template = image_reference_parts(args.target, args.base_branch)
        _emit(
            json.dumps({
                "repository": repository,
                "tag_template": tag_template,
                "check_app_prefix": profile["check_app_prefix"],
                "check_name_contains": profile["check_name_contains"],
            })
        )
        return 0
    return ContractChecker(args.root, args.target, args.base_branch).run()


if __name__ == "__main__":
    sys.exit(main())
