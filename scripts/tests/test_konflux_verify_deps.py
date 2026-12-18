# ruff: noqa: PT009

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _test_support import make_temp_dir
from konflux_verify_deps import (
    installed_names_from_metadata,
    installed_names_from_wheelhouse,
    main,
    pinned_distributions,
)


class FakeDistribution:
    def __init__(self, name: str) -> None:
        self.metadata = {"Name": name}


class DependencyVerificationTest(unittest.TestCase):
    def test_pinned_names_are_normalized(self) -> None:
        root = make_temp_dir(self)
        requirements = root / "requirements.txt"
        requirements.write_text(
            "Foo_Bar==1.0 --hash=sha256:abc\n"
            "Baz.Quux==2.0; python_version >= '3.10'\n"
            "unpinned>=3\n",
            encoding="utf-8",
        )

        self.assertEqual(pinned_distributions(requirements), {"foo-bar", "baz-quux"})

    def test_installed_metadata_names_are_normalized(self) -> None:
        names = installed_names_from_metadata([
            FakeDistribution("Foo_Bar"),
            FakeDistribution("baz.quux"),
        ])

        self.assertEqual(names, {"foo-bar", "baz-quux"})

    def test_metadata_path_passes_when_all_pins_are_installed(self) -> None:
        root = make_temp_dir(self)
        requirements = root / "requirements.txt"
        requirements.write_text("Foo_Bar==1.0\n", encoding="utf-8")

        with (
            mock.patch(
                "konflux_verify_deps.importlib.metadata.distributions",
                return_value=[FakeDistribution("foo-bar")],
            ),
            redirect_stdout(io.StringIO()) as stdout,
        ):
            result = main(["--requirements", str(requirements), "--installed-from", "metadata"])

        self.assertEqual(result, 0)
        self.assertIn("against installed metadata", stdout.getvalue())

    def test_filename_path_reports_missing_wheel(self) -> None:
        root = make_temp_dir(self)
        requirements = root / "requirements.txt"
        requirements.write_text("Foo_Bar==1.0\n", encoding="utf-8")
        wheelhouse = root / "wheelhouse"
        wheelhouse.mkdir()

        self.assertEqual(installed_names_from_wheelhouse(wheelhouse), set())
        with redirect_stderr(io.StringIO()) as stderr:
            result = main([
                "--requirements",
                str(requirements),
                "--installed-from",
                "filenames",
                "--wheelhouse",
                str(wheelhouse),
            ])

        self.assertEqual(result, 1)
        self.assertIn("['foo-bar']", stderr.getvalue())

    def test_filename_path_accepts_matching_wheel(self) -> None:
        root = make_temp_dir(self)
        requirements = root / "requirements.txt"
        requirements.write_text("Foo-Bar==1.0\n", encoding="utf-8")
        wheelhouse = root / "wheelhouse"
        wheelhouse.mkdir()
        (wheelhouse / "foo_bar-1.0-py3-none-any.whl").write_bytes(b"")

        with redirect_stdout(io.StringIO()):
            result = main([
                "--requirements",
                str(requirements),
                "--installed-from",
                "filenames",
                "--wheelhouse",
                str(wheelhouse),
            ])

        self.assertEqual(result, 0)


if __name__ == "__main__":
    unittest.main()
