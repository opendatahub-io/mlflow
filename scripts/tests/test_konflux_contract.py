# ruff: noqa: PT009

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _test_support import make_temp_dir
from konflux_contract import (
    DEFAULT_TARGET,
    TARGETS,
    ContractChecker,
    image_reference_parts,
    resolve_target,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_PATH = Path(".tekton/mlflow-pull-request.yaml")
PIPELINE_FIXTURES = Path(__file__).resolve().parent / "fixtures"


class PipelineContractTest(unittest.TestCase):
    def make_pipeline_fixture(self, pipeline_text: str) -> Path:
        root = make_temp_dir(self)
        (root / ".tekton").mkdir()
        (root / "mlflow/server/js").mkdir(parents=True)
        shutil.copytree(REPOSITORY_ROOT / "requirements", root / "requirements")
        shutil.copy2(REPOSITORY_ROOT / "Dockerfile.konflux", root / "Dockerfile.konflux")
        (root / PIPELINE_PATH).write_text(pipeline_text, encoding="utf-8")
        return root

    def read_pipeline_fixture(self, target: str) -> str:
        return (PIPELINE_FIXTURES / f"{target}-pull-request.yaml").read_text(encoding="utf-8")

    def test_live_pipeline_contract_matches_selected_target(self) -> None:
        target = os.environ.get("KONFLUX_TARGET", DEFAULT_TARGET)
        base_branch = os.environ.get("KONFLUX_BASE_BRANCH", "")
        text = (REPOSITORY_ROOT / PIPELINE_PATH).read_text(encoding="utf-8")

        checker = ContractChecker(self.make_pipeline_fixture(text), target, base_branch)
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_opendatahub_pipeline_contract_passes(self) -> None:
        text = self.read_pipeline_fixture("opendatahub")
        checker = ContractChecker(self.make_pipeline_fixture(text), "opendatahub")
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])
        self.assertFalse(any("on-cel-expression" in warning for warning in checker.warnings))

    def test_odh_pipeline_trigger_drift_warns(self) -> None:
        text = self.read_pipeline_fixture("opendatahub")
        for replacement in ('== "stable"', '== "master"\n\n      && false'):
            with self.subTest(replacement=replacement):
                changed = text.replace('== "master"', replacement)
                checker = ContractChecker(self.make_pipeline_fixture(changed), "opendatahub")
                checker.check_pipeline()
                self.assertEqual(checker.failures, [])
                self.assertTrue(any("on-cel-expression" in warning for warning in checker.warnings))

    def test_requirements_copied_to_directory_must_be_prefetched(self) -> None:
        text = self.read_pipeline_fixture("opendatahub")
        root = self.make_pipeline_fixture(text)
        (root / "requirements/extra.txt").touch()
        with (root / "Dockerfile.konflux").open("a", encoding="utf-8") as dockerfile:
            dockerfile.write(
                "\nCOPY requirements/extra.txt /tmp/\nRUN pip install -r /tmp/extra.txt\n"
            )

        checker = ContractChecker(root)
        checker.check_pipeline()
        self.assertEqual(
            checker.failures,
            [
                "Dockerfile requirements file 'requirements/extra.txt' is not covered "
                "by any pip prefetch"
            ],
        )

    def test_fixed_build_revision_fails(self) -> None:
        text = self.read_pipeline_fixture("opendatahub")
        text, replacements = re.subn(
            r"(?m)^\s*-\s+name: revision\n\s+value:\s*[\"']?\{\{revision\}\}[\"']?$",
            '    - name: revision\n      value: "master"',
            text,
        )
        self.assertEqual(replacements, 1)

        checker = ContractChecker(self.make_pipeline_fixture(text), "opendatahub")
        checker.check_pipeline()
        self.assertTrue(
            any("spec.params.revision must be '{{revision}}'" in item for item in checker.failures)
        )

    def test_wrong_build_source_url_fails(self) -> None:
        text = self.read_pipeline_fixture("opendatahub")
        text, replacements = re.subn(
            r"(?m)^\s*-\s+name: git-url\n\s+value:\s*[\"']?\{\{source_url\}\}[\"']?$",
            '    - name: git-url\n      value: "https://github.com/example/fork.git"',
            text,
        )
        self.assertEqual(replacements, 1)

        checker = ContractChecker(self.make_pipeline_fixture(text), "opendatahub")
        checker.check_pipeline()
        self.assertTrue(
            any("spec.params.git-url must be '{{source_url}}'" in item for item in checker.failures)
        )

    def test_namespace_annotation_cannot_mask_metadata_namespace(self) -> None:
        text = self.read_pipeline_fixture("opendatahub")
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

    def test_red_hat_data_services_main_profile_accepts_its_pipeline_values(self) -> None:
        text = self.read_pipeline_fixture("red-hat-data-services")
        checker = ContractChecker(self.make_pipeline_fixture(text), "red-hat-data-services", "main")
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_red_hat_data_services_legacy_profile_accepts_its_pipeline_values(self) -> None:
        text = self.read_pipeline_fixture("red-hat-data-services-rhoai-3-5")
        checker = ContractChecker(
            self.make_pipeline_fixture(text), "red-hat-data-services", "rhoai-3.5"
        )
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_red_hat_data_services_rhoai_3_7_profile_accepts_its_pipeline_values(self) -> None:
        text = self.read_pipeline_fixture("red-hat-data-services-rhoai-3-7")
        checker = ContractChecker(
            self.make_pipeline_fixture(text), "red-hat-data-services", "rhoai-3.7"
        )
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_red_hat_data_services_rhoai_3_7_ea_profile_uses_the_base_branch_revision(self) -> None:
        text = self.read_pipeline_fixture("red-hat-data-services-rhoai-3-7")
        text, replacements = re.subn(
            r"value: [\"']rhoai-3\.7[\"']", 'value: "rhoai-3.7-ea.1"', text
        )
        self.assertEqual(replacements, 1)

        checker = ContractChecker(
            self.make_pipeline_fixture(text), "red-hat-data-services", "rhoai-3.7-ea.1"
        )
        checker.check_pipeline()
        self.assertEqual(checker.failures, [])

    def test_red_hat_data_services_profile_is_selected_by_base_branch(self) -> None:
        expected = {
            "main": "red-hat-data-services",
            "stable": "red-hat-data-services",
            "rhoai-3.8EA1": "red-hat-data-services",
            "rhoai-3.7": "red-hat-data-services-rhoai-3.7",
            "rhoai-3.7-ea.1": "red-hat-data-services-rhoai-3.7",
            "rhoai-3.6": "red-hat-data-services-legacy",
            "rhoai-3.5-ea.2": "red-hat-data-services-legacy",
        }
        for branch, target in expected.items():
            with self.subTest(branch=branch):
                self.assertEqual(resolve_target("red-hat-data-services", branch), target)

    def test_target_profiles_expose_pr_image_references(self) -> None:
        self.assertEqual(
            image_reference_parts("opendatahub"),
            ("quay.io/opendatahub/mlflow", "odh-pr-{{revision}}"),
        )
        self.assertEqual(
            image_reference_parts("red-hat-data-services"),
            ("quay.io/rhoai/odh-mlflow-rhel9", "on-pr-{{pull_request_number}}"),
        )
        self.assertEqual(
            image_reference_parts("red-hat-data-services", "rhoai-3.5"),
            ("quay.io/rhoai/pull-request-pipelines", "mlflow-{{revision}}"),
        )
        self.assertEqual(
            image_reference_parts("red-hat-data-services", "rhoai-3.7"),
            ("quay.io/rhoai/odh-mlflow-rhel9", "on-pr-{{pull_request_number}}"),
        )

    def test_target_profiles_expose_the_konflux_check_app(self) -> None:
        self.assertEqual(TARGETS["opendatahub"]["check_app_prefix"], "red-hat-konflux")
        self.assertEqual(TARGETS["red-hat-data-services"]["check_app_prefix"], "konflux-internal")


class WorkflowContractTest(unittest.TestCase):
    def test_ui_stage_prebuild_is_required(self) -> None:
        files = (
            ".github/workflows/pr-build-validation.yml",
            "scripts/validate-build.sh",
            "scripts/validate-image.sh",
            "scripts/konflux_image_checks.py",
            "scripts/konflux_skip_gate.py",
            "scripts/konflux_summary.py",
            "scripts/validate-konflux-image.sh",
        )
        root = make_temp_dir(self)
        for relative in files:
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPOSITORY_ROOT / relative, destination)

        script = root / "scripts/validate-build.sh"
        original = script.read_text(encoding="utf-8")
        for label, changed in (
            ("wrong stage", original.replace("--target ui-builder", "--target python-builder")),
            (
                "no prebuild",
                re.sub(
                    r'^    log "::group::docker build UI stage linux/amd64"\n'
                    r'.*?^    log "::endgroup::"\n',
                    "",
                    original,
                    count=1,
                    flags=re.MULTILINE | re.DOTALL,
                ),
            ),
        ):
            with self.subTest(label=label):
                self.assertNotEqual(original, changed)
                script.write_text(changed, encoding="utf-8")
                checker = ContractChecker(root)
                checker.check_workflow()
                self.assertEqual(
                    checker.failures,
                    [
                        "scripts/validate-build.sh must pre-build --target ui-builder "
                        "before the final image"
                    ],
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
