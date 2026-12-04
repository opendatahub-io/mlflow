# ruff: noqa: PT009

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _test_support import make_temp_dir
from konflux_skip_gate import classify, read_changed_files, write_outputs


class SkipGateTest(unittest.TestCase):
    def test_docs_only_change_may_skip(self) -> None:
        self.assertEqual(
            classify("pull_request", ["docs/pr-build-validation.md", "README.md"]),
            (True, "documentation-only"),
        )

    def test_dockerfile_change_cannot_be_skipped(self) -> None:
        self.assertEqual(
            classify("pull_request", ["Dockerfile.konflux", "docs/readme.md"]),
            (False, "build-relevant or unclassified files changed"),
        )

    def test_skip_marker_has_no_effect(self) -> None:
        self.assertEqual(
            classify("pull_request", ["Dockerfile.konflux", "[skip konflux-sim]"]),
            (False, "build-relevant or unclassified files changed"),
        )

    def test_gitmodules_forces_validation(self) -> None:
        self.assertEqual(
            classify("pull_request", [".gitmodules"]),
            (False, "build-relevant or unclassified files changed"),
        )

    def test_dockerignore_forces_validation(self) -> None:
        self.assertEqual(
            classify("pull_request", ["Dockerfile.dockerignore"]),
            (False, "build-relevant or unclassified files changed"),
        )

    def test_unknown_path_forces_validation(self) -> None:
        self.assertEqual(
            classify("pull_request", ["new-build-input.txt"]),
            (False, "build-relevant or unclassified files changed"),
        )

    def test_manual_dispatch_never_skips(self) -> None:
        self.assertEqual(classify("workflow_dispatch", []), (False, "manual dispatch"))

    def test_nul_delimited_paths_round_trip(self) -> None:
        root = make_temp_dir(self)
        changed = root / "changed.txt"
        output = root / "output.txt"
        unicode_path = "mlflow/\u65e5\u672c\u8a9e.py"
        changed.write_bytes(b"docs/a b.md\0" + unicode_path.encode("utf-8") + b"\0")
        self.assertEqual(read_changed_files(changed), ["docs/a b.md", unicode_path])
        write_outputs(output, False, "build-relevant or unclassified files changed")
        self.assertEqual(
            output.read_text(encoding="utf-8"),
            "should-skip=false\nreason=build-relevant or unclassified files changed\n",
        )


if __name__ == "__main__":
    unittest.main()
