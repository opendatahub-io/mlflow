#!/usr/bin/env bash
set -euo pipefail

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

uid=$(id -u)
[ "$uid" = "1001" ] || fail "container runs as UID $uid, expected 1001"

policy=$(update-crypto-policies --show 2>&1) || fail "update-crypto-policies --show failed: $policy"
[ "$policy" = "DEFAULT:PQ" ] || fail "crypto policy is '$policy', expected DEFAULT:PQ"

for leaked_path in /app/mlflow /app/libs /app/pyproject.toml /app/pyproject.release.toml; do
    [ ! -e "$leaked_path" ] || fail "source tree path $leaked_path is present in the runtime image"
done

[ -f /tmp/konflux_image_checks.py ] || fail "the extracted image checks are missing"
python3.12 /tmp/konflux_image_checks.py

python3.12 -m pip check || fail "pip check reported dependency conflicts"

python3.12 -m mlflow server --help >/dev/null || fail "python3.12 -m mlflow server --help failed"

printf 'PASS: in-image contract assertions\n'
