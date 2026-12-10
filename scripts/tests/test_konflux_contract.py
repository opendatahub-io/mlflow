# ruff: noqa: PT009

from __future__ import annotations

import json
import re
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _test_support import make_temp_dir
from konflux_contract import ContractChecker, image_reference_parts

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_PATH = Path(".tekton/mlflow-pull-request.yaml")


class PipelineContractTest(unittest.TestCase):
    def make_pipeline_fixture(self, pipeline_text: str | None = None) -> Path:
        root = make_temp_dir(self)
        (root / ".tekton").mkdir()
        (root / "mlflow/server/js").mkdir(parents=True)
        shutil.copytree(REPOSITORY_ROOT / "requirements", root / "requirements")
        shutil.copy2(REPOSITORY_ROOT / "Dockerfile.konflux", root / "Dockerfile.konflux")
        text = pipeline_text or (REPOSITORY_ROOT / PIPELINE_PATH).read_text(encoding="utf-8")
        (root / PIPELINE_PATH).write_text(text, encoding="utf-8")
        return root

    def test_opendatahub_pipeline_contract_passes(self) -> None:
        checker = ContractChecker(self.make_pipeline_fixture(), "opendatahub")
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_fixed_build_revision_fails(self) -> None:
        text = (REPOSITORY_ROOT / PIPELINE_PATH).read_text(encoding="utf-8")
        text, replacements = re.subn(
            r"(?m)^  - name: revision\n    value: '\{\{revision\}\}'$",
            "  - name: revision\n    value: master",
            text,
        )
        self.assertEqual(replacements, 1)

        checker = ContractChecker(self.make_pipeline_fixture(text), "opendatahub")
        checker.check_pipeline()
        self.assertTrue(
            any("spec.params.revision must be '{{revision}}'" in item for item in checker.failures)
        )

    def test_wrong_build_source_url_fails(self) -> None:
        text = (REPOSITORY_ROOT / PIPELINE_PATH).read_text(encoding="utf-8")
        text, replacements = re.subn(
            r"(?m)^  - name: git-url\n    value: '\{\{source_url\}\}'$",
            "  - name: git-url\n    value: 'https://github.com/example/fork.git'",
            text,
        )
        self.assertEqual(replacements, 1)

        checker = ContractChecker(self.make_pipeline_fixture(text), "opendatahub")
        checker.check_pipeline()
        self.assertTrue(
            any("spec.params.git-url must be '{{source_url}}'" in item for item in checker.failures)
        )

    def test_namespace_annotation_cannot_mask_metadata_namespace(self) -> None:
        text = (REPOSITORY_ROOT / PIPELINE_PATH).read_text(encoding="utf-8")
        text = text.replace(
            "  annotations:\n", "  annotations:\n    namespace: open-data-hub-tenant\n", 1
        )
        text, replacements = re.subn(
            r"(?m)^  namespace: open-data-hub-tenant$",
            "  namespace: another-tenant",
            text,
        )
        self.assertEqual(replacements, 1)

        checker = ContractChecker(self.make_pipeline_fixture(text), "opendatahub")
        checker.check_pipeline()
        self.assertTrue(
            any(
                "PipelineRun namespace must be open-data-hub-tenant" in item
                for item in checker.failures
            )
        )

    def test_red_hat_data_services_profile_accepts_its_pipeline_values(self) -> None:
        text = (REPOSITORY_ROOT / PIPELINE_PATH).read_text(encoding="utf-8")
        replacements = {
            "quay.io/opendatahub/mlflow:odh-pr": (
                "quay.io/rhoai/pull-request-pipelines:mlflow-{{revision}}"
            ),
            "namespace: open-data-hub-tenant": "namespace: rhoai-tenant",
            "https://github.com/opendatahub-io/odh-konflux-central.git": (
                "https://github.com/red-hat-data-services/konflux-central.git"
            ),
            "pipeline/multi-arch-container-build.yaml": (
                "pipelines/multi-arch-container-build.yaml"
            ),
            "    - name: revision\n      value: main": (
                "    - name: revision\n      value: '{{ target_branch }}'"
            ),
            "    - 'odh-pr-{{revision}}'": (
                "    - 'pr-{{pull_request_number}}-into-{{target_branch}}'"
            ),
        }
        for old, new in replacements.items():
            self.assertIn(old, text)
            text = text.replace(old, new)

        checker = ContractChecker(self.make_pipeline_fixture(text), "red-hat-data-services")
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_target_profiles_expose_pr_image_references(self) -> None:
        self.assertEqual(
            image_reference_parts("opendatahub"),
            ("quay.io/opendatahub/mlflow", "odh-pr-"),
        )
        self.assertEqual(
            image_reference_parts("red-hat-data-services"),
            ("quay.io/rhoai/pull-request-pipelines", "mlflow-"),
        )


class YarnContractTest(unittest.TestCase):
    def test_absolute_vendor_entry_fails_containment(self) -> None:
        root = make_temp_dir(self)
        js = root / "mlflow/server/js"
        vendor = js / "vendor/design-system"
        (js / ".yarn/releases").mkdir(parents=True)
        (js / "patches").mkdir()
        (vendor / "dist").mkdir(parents=True)
        (vendor / "dist-types").mkdir()

        (js / ".yarnrc.yml").write_text(
            "nodeLinker: node-modules\n"
            "yarnPath: .yarn/releases/yarn-4.9.2.cjs\n"
            "supportedArchitectures:\n"
            "  cpu:\n"
            "    - x64\n"
            "    - arm64\n"
            "    - ppc64\n"
            "    - s390x\n",
            encoding="utf-8",
        )
        (js / ".yarn/releases/yarn-4.9.2.cjs").write_text("", encoding="utf-8")
        (js / "package.json").write_text(
            json.dumps({"packageManager": "yarn@4.9.2"}), encoding="utf-8"
        )
        (js / "yarn.lock").write_text(
            'foo@npm:1.0.0:\n  resolution: "foo@npm:1.0.0#./patches/foo.patch"\n',
            encoding="utf-8",
        )
        (js / "patches/foo.patch").write_text("", encoding="utf-8")
        (vendor / "package.json").write_text(
            json.dumps({"main": "/etc/passwd", "types": "dist-types/index.d.ts"}),
            encoding="utf-8",
        )
        for asset in ("dist/index.js", "dist/index.css", "dist-types/index.d.ts"):
            (vendor / asset).write_text("", encoding="utf-8")

        checker = ContractChecker(root)
        checker.check_yarn_inputs()
        self.assertTrue(
            any(
                "vendored design-system main resolves outside the repository" in item
                for item in checker.failures
            )
        )


if __name__ == "__main__":
    unittest.main()
