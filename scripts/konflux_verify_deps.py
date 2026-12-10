"""Verify pinned requirement names against installed distributions or a wheelhouse."""

from __future__ import annotations

import argparse
import importlib.metadata
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

PINNED_REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)==([^\s;]+)")


def _emit(message: str) -> None:
    sys.stdout.write(message + "\n")


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned_distributions(requirements: Path) -> set[str]:
    expected = set()
    for line in requirements.read_text(encoding="utf-8").splitlines():
        if match := PINNED_REQUIREMENT.match(line):
            expected.add(normalize(match.group(1)))
    return expected


def installed_names_from_metadata(
    distributions: Iterable[importlib.metadata.Distribution] | None = None,
) -> set[str]:
    sources = importlib.metadata.distributions() if distributions is None else distributions
    installed = set()
    for distribution in sources:
        if name := distribution.metadata["Name"]:
            installed.add(normalize(name))
    return installed


def installed_names_from_wheelhouse(wheelhouse: Path) -> set[str]:
    return {normalize(path.name.split("-", 1)[0]) for path in wheelhouse.glob("*.whl")}


def verify(requirements: Path, installed: set[str], source: str) -> int:
    expected = pinned_distributions(requirements)
    if missing := sorted(expected - installed):
        sys.stderr.write(f"{source} is missing pinned distributions: {missing}\n")
        return 1
    _emit(f"verified {len(expected)} pinned distributions from {requirements} against {source}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument(
        "--installed-from",
        choices=("metadata", "filenames"),
        required=True,
    )
    parser.add_argument("--wheelhouse", type=Path)
    args = parser.parse_args(argv)

    if args.installed_from == "metadata":
        installed = installed_names_from_metadata()
        source = "installed metadata"
    else:
        if args.wheelhouse is None:
            parser.error("--wheelhouse is required with --installed-from filenames")
        installed = installed_names_from_wheelhouse(args.wheelhouse)
        source = "the offline wheelhouse"
    return verify(args.requirements, installed, source)


if __name__ == "__main__":
    sys.exit(main())
