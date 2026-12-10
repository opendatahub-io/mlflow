# ruff: noqa: PT009

from __future__ import annotations

import importlib.metadata
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from konflux_image_checks import collect_versions, version_conflicts


class ImageContractTest(unittest.TestCase):
    def test_missing_distribution_is_reported(self) -> None:
        def lookup(name: str) -> str:
            if name == "mlflow":
                return "3.17.0"
            raise importlib.metadata.PackageNotFoundError(name)

        versions, missing = collect_versions(("mlflow", "starlette"), lookup)

        self.assertEqual(versions, {"mlflow": "3.17.0"})
        self.assertEqual(missing, ["starlette"])

    def test_matching_mlflow_versions_pass(self) -> None:
        versions = {
            "mlflow": "3.17.0",
            "mlflow-skinny": "3.17.0",
            "mlflow-tracing": "3.17.0",
            "starlette": "0.48.0",
        }

        self.assertEqual(version_conflicts(versions), [])

    def test_disagreeing_mlflow_versions_fail(self) -> None:
        versions = {
            "mlflow": "3.17.0",
            "mlflow-skinny": "3.16.0",
            "mlflow-tracing": "3.17.0",
        }

        problems = version_conflicts(versions)

        self.assertEqual(len(problems), 1)
        self.assertIn("mlflow distribution versions disagree", problems[0])


if __name__ == "__main__":
    unittest.main()
