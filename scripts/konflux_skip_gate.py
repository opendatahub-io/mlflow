#!/usr/bin/env python3
"""Decide whether the PR build validation workflow must run.

The gate fails closed: validation runs unless every changed path is explicitly
known not to affect the Konflux image. PR titles and labels are not inputs.

``.gitmodules``, ``Dockerfile.dockerignore`` and every other unclassified path
deliberately fall through to validation.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Iterable

NON_BUILD_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"^docs/",
        r"^tests/",
        r"^examples/",
        r"^README(?:\.md)?$",
        r"^CONTRIBUTING(?:\.md)?$",
        r"^SECURITY\.md$",
        r"^CODE_OF_CONDUCT\.md$",
        r"^AGENTS\.md$",
        r"^\.gitignore$",
        r"^\.editorconfig$",
        r"^\.coderabbit\.ya?ml$",
        r"^\.github/ISSUE_TEMPLATE/",
        r"^\.github/PULL_REQUEST_TEMPLATE\.md$",
        r"^\.github/CODEOWNERS$",
        r"^\.github/dependabot\.ya?ml$",
    )
)
SAFE_SKIP_REASONS = frozenset({"documentation-only", "no-changed-files"})


def classify(event_name: str, changed_files: Iterable[str]) -> tuple[bool, str]:
    if event_name != "pull_request":
        return False, "manual dispatch"

    files = [path for path in changed_files if path]
    if not files:
        return True, "no-changed-files"

    unclassified = [
        path for path in files if not any(pattern.search(path) for pattern in NON_BUILD_PATTERNS)
    ]
    if unclassified:
        return False, "build-relevant or unclassified files changed"
    return True, "documentation-only"


def read_changed_files(path: Path) -> list[str]:
    return [item.decode("utf-8") for item in path.read_bytes().split(b"\0") if item]


def write_outputs(output: Path, should_skip: bool, reason: str) -> None:
    with output.open("a", encoding="utf-8") as handle:
        handle.write(f"should-skip={'true' if should_skip else 'false'}\n")
        handle.write(f"reason={reason}\n")


def _emit(message: str) -> None:
    sys.stdout.write(message + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-name", required=True)
    parser.add_argument("--changed-files", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    files = read_changed_files(args.changed_files) if args.changed_files else []
    should_skip, reason = classify(args.event_name, files)
    write_outputs(args.output, should_skip, reason)
    _emit(f"should-skip={'true' if should_skip else 'false'}")
    _emit(f"reason={reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
