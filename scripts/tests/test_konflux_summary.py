# ruff: noqa: PT009

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from konflux_summary import VALIDATION_JOBS, evaluate


def successful_needs() -> dict[str, dict[str, str]]:
    return {
        "check-skip": {"result": "success"},
        **{job: {"result": "success"} for job in VALIDATION_JOBS},
    }


def skipped_needs() -> dict[str, dict[str, str]]:
    return {
        "check-skip": {"result": "success"},
        **{job: {"result": "skipped"} for job in VALIDATION_JOBS},
    }


class SummaryTest(unittest.TestCase):
    def test_master_pull_request_with_all_jobs_success_passes(self) -> None:
        self.assertEqual(
            evaluate(successful_needs(), "false", "validation required", "pull_request", "master"),
            [],
        )

    def test_reviewed_skip_reason_passes(self) -> None:
        self.assertEqual(
            evaluate(skipped_needs(), "true", "documentation-only", "pull_request", "master"), []
        )

    def test_unreviewed_skip_reason_fails(self) -> None:
        problems = evaluate(
            skipped_needs(), "true", "PR title contains skip marker", "pull_request", "master"
        )
        self.assertTrue(any("refusing to pass a skip" in problem for problem in problems))

    def test_validation_job_running_during_skip_fails(self) -> None:
        needs = skipped_needs()
        needs["image-validation"] = {"result": "success"}
        problems = evaluate(needs, "true", "documentation-only", "pull_request", "master")
        self.assertTrue(any("image-validation" in problem for problem in problems))

    def test_missing_required_job_fails(self) -> None:
        needs = successful_needs()
        del needs["konflux-image"]
        problems = evaluate(needs, "false", "validation required", "pull_request", "master")
        self.assertTrue(any("konflux-image" in problem for problem in problems))

    def test_non_master_pull_request_requires_only_published_image_job_to_skip(self) -> None:
        for base_ref in ("branch-3.9", "Master"):
            with self.subTest(base_ref=base_ref):
                needs = successful_needs()
                args = ("false", "validation required", "pull_request", base_ref)
                for result in ("success", "failure", "cancelled", "missing"):
                    with self.subTest(result=result):
                        if result == "missing":
                            del needs["konflux-image"]
                        else:
                            needs["konflux-image"] = {"result": result}
                        self.assertEqual(
                            evaluate(needs, *args),
                            [f"konflux-image: expected skipped, got {result}"],
                        )
                needs["konflux-image"] = {"result": "skipped"}
                self.assertEqual(evaluate(needs, *args), [])

    def test_master_pull_request_rejects_published_image_skip(self) -> None:
        needs = successful_needs()
        needs["konflux-image"] = {"result": "skipped"}
        self.assertEqual(
            evaluate(needs, "false", "validation required", "pull_request", "master"),
            ["konflux-image: expected success, got skipped"],
        )

    def test_unskipped_run_with_all_validation_jobs_skipped_fails(self) -> None:
        for base_ref in ("master", "branch-3.9"):
            with self.subTest(base_ref=base_ref):
                problems = evaluate(
                    skipped_needs(), "false", "validation required", "pull_request", base_ref
                )
                for job in (
                    "static-contract",
                    "python-hermetic-preflight",
                    "yarn-hermetic-preflight",
                ):
                    self.assertIn(f"{job}: expected success, got skipped", problems)

    def test_non_master_pull_request_rejects_local_image_skip(self) -> None:
        needs = successful_needs()
        needs["konflux-image"] = needs["image-validation"] = {"result": "skipped"}
        self.assertEqual(
            evaluate(needs, "false", "validation required", "pull_request", "branch-3.9"),
            ["image-validation: expected success, got skipped"],
        )

    def test_missing_pull_request_base_ref_fails_closed(self) -> None:
        needs = successful_needs()
        needs["konflux-image"] = {"result": "skipped"}
        self.assertEqual(
            evaluate(needs, "false", "validation required", "pull_request", ""),
            ["pull request base ref is unavailable"],
        )

    def test_manual_dispatch_expects_published_image_job_to_skip(self) -> None:
        needs = successful_needs()
        needs["konflux-image"] = {"result": "skipped"}
        self.assertEqual(evaluate(needs, "false", "manual dispatch", "workflow_dispatch", ""), [])


if __name__ == "__main__":
    unittest.main()
