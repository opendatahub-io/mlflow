"""Evaluate PR build validation outcomes and fail closed."""

from __future__ import annotations

import json
import os
import sys
from typing import Any

from konflux_contract import ODH_PUBLISHED_IMAGE_BASE
from konflux_skip_gate import SAFE_SKIP_REASONS

VALIDATION_JOBS = (
    "static-contract",
    "python-hermetic-preflight",
    "yarn-hermetic-preflight",
    "image-validation",
    "konflux-image",
)
DEPENDENCIES = {
    "static-contract": ("check-skip",),
    "python-hermetic-preflight": ("check-skip",),
    "yarn-hermetic-preflight": ("check-skip",),
    "image-validation": (
        "check-skip",
        "static-contract",
        "python-hermetic-preflight",
        "yarn-hermetic-preflight",
    ),
    "konflux-image": ("check-skip", "static-contract"),
}


def evaluate(
    needs: dict[str, Any], should_skip: str, reason: str, event_name: str, base_ref: str
) -> list[str]:
    problems: list[str] = []
    if event_name not in {"pull_request", "workflow_dispatch"}:
        problems.append(f"unexpected workflow event {event_name!r}")
    elif event_name == "pull_request" and not base_ref.strip():
        problems.append("pull request base ref is unavailable")
    published_image_expected = event_name == "pull_request" and base_ref == ODH_PUBLISHED_IMAGE_BASE

    gate_result = needs.get("check-skip", {}).get("result", "missing")
    if gate_result != "success":
        problems.append(f"check-skip did not succeed (result={gate_result})")

    if should_skip not in {"true", "false"}:
        problems.append(f"should-skip must be true or false, got {should_skip!r}")
        return problems

    if should_skip == "true" and reason not in SAFE_SKIP_REASONS:
        problems.append(f"refusing to pass a skip with reason {reason!r}")

    for job in VALIDATION_JOBS:
        result = needs.get(job, {}).get("result", "missing")
        if should_skip == "true" or (job == "konflux-image" and not published_image_expected):
            expected = "skipped"
        elif all(
            needs.get(dependency, {}).get("result") == "success" for dependency in DEPENDENCIES[job]
        ):
            expected = "success"
        else:
            expected = "skipped"
        if result != expected:
            problems.append(f"{job}: expected {expected}, got {result}")
    return problems


def main() -> int:
    needs = json.loads(os.environ["NEEDS_JSON"])
    should_skip = os.environ.get("SHOULD_SKIP", "")
    reason = os.environ.get("SKIP_REASON", "")
    event_name = os.environ.get("EVENT_NAME", "")
    base_ref = os.environ.get("BASE_REF", "")

    problems = evaluate(needs, should_skip, reason, event_name, base_ref)

    lines = [
        "### Konflux build validation summary",
        "",
        "| Job | Result |",
        "| --- | --- |",
        f"| check-skip | {needs.get('check-skip', {}).get('result', 'missing')} |",
    ]
    lines.extend(
        f"| {job} | {needs.get(job, {}).get('result', 'missing')} |" for job in VALIDATION_JOBS
    )
    lines.append("")
    if should_skip == "true":
        lines.append(f"Validation skipped: {reason or 'unknown reason'}.")
    else:
        lines.append("Validation was required for this run.")
    lines.append("")

    if problems:
        lines.extend(f"::error::{problem}" for problem in problems)
        sys.stdout.write("\n".join(lines) + "\n")
        return 1
    lines.append("All required Konflux build validation jobs completed as expected.")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
