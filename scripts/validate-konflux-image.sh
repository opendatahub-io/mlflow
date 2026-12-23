#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || fail "required command '$1' is not installed"
}

: "${GH_TOKEN:?GH_TOKEN is required}"
: "${REPO:?REPO is required}"
: "${HEAD_SHA:?HEAD_SHA is required}"
: "${PR_NUMBER:?PR_NUMBER is required}"
: "${KONFLUX_TARGET:?KONFLUX_TARGET is required}"

KONFLUX_BASE_BRANCH=${KONFLUX_BASE_BRANCH:-}
[[ "$PR_NUMBER" =~ ^[0-9]+$ ]] || fail "PR_NUMBER must be numeric"

require_command gh
require_command jq
require_command docker
require_command python3
require_command timeout

image_profile=$(python3 "$ROOT_DIR/scripts/konflux_contract.py" \
    --print-image-reference --base-branch "$KONFLUX_BASE_BRANCH")
image_repository=$(printf '%s' "$image_profile" | jq -r '.repository')
image_tag_template=$(printf '%s' "$image_profile" | jq -r '.tag_template')
check_app_prefix=$(printf '%s' "$image_profile" | jq -r '.check_app_prefix')
check_name_contains=$(printf '%s' "$image_profile" | jq -r '.check_name_contains')
[[ -n "$image_repository" && -n "$image_tag_template" && -n "$check_app_prefix" &&
    -n "$check_name_contains" ]] ||
    fail "the target profile has no PR image reference"

image_tag=${image_tag_template//\{\{revision\}\}/$HEAD_SHA}
image_tag=${image_tag//\{\{pull_request_number\}\}/$PR_NUMBER}
[[ "$image_tag" != *"{{"* ]] || fail "cannot render the PR image tag: $image_tag_template"
image="${image_repository}:${image_tag}"

KONFLUX_POLL_SECONDS=30
KONFLUX_WAIT_BUDGET_SECONDS=$((100 * 60))
KONFLUX_WAIT_MINUTES=$((KONFLUX_WAIT_BUDGET_SECONDS / 60))
KONFLUX_WAIT_DEADLINE=$((SECONDS + KONFLUX_WAIT_BUDGET_SECONDS))
KONFLUX_PULL_BUDGET_SECONDS=$((5 * 60))

wait_for_konflux() {
    local status=pending conclusion="" response result remaining sleep_seconds
    while ((SECONDS < KONFLUX_WAIT_DEADLINE)); do
        if ! response=$(timeout 15 gh api --paginate --slurp \
            "repos/${REPO}/commits/${HEAD_SHA}/check-runs?per_page=100" 2>/dev/null); then
            printf 'Konflux check API failed; retrying\n'
        else
            result=$(printf '%s' "$response" | jq -c \
                --arg app "$check_app_prefix" --arg needle "$check_name_contains" '
                [.[].check_runs[]
                 | select((.app.slug? | strings | startswith($app))
                      and (.name? | strings | contains($needle)))]
                | sort_by(.started_at)
                | last // {}
            ')
            status=$(printf '%s' "$result" | jq -r '.status // "pending"')
            conclusion=$(printf '%s' "$result" | jq -r '.conclusion // ""')
            if [[ "$status" == "completed" && "$conclusion" == "success" ]]; then
                printf 'Konflux build succeeded after %ss\n' "$SECONDS"
                return 0
            fi
            if [[ "$status" == "completed" && "$conclusion" != "success" ]]; then
                fail "Konflux build completed with conclusion: $conclusion"
            fi
            printf 'Konflux build: status=%s, retrying\n' "$status"
        fi
        remaining=$((KONFLUX_WAIT_DEADLINE - SECONDS))
        ((remaining > 0)) || break
        sleep_seconds=$((remaining < KONFLUX_POLL_SECONDS ? remaining : KONFLUX_POLL_SECONDS))
        sleep "$sleep_seconds"
    done
    fail "Konflux build did not complete within ${KONFLUX_WAIT_MINUTES} minutes"
}

wait_for_konflux
KONFLUX_PULL_DEADLINE=$((SECONDS + KONFLUX_PULL_BUDGET_SECONDS))

for attempt in $(seq 1 10); do
    remaining=$((KONFLUX_PULL_DEADLINE - SECONDS))
    ((remaining > 0)) || fail "the Konflux image pull budget is exhausted"
    pull_timeout=$((remaining < 300 ? remaining : 300))
    if timeout "$pull_timeout" docker pull --platform linux/amd64 "$image"; then
        break
    fi
    [[ "$attempt" == "10" ]] && fail "failed to pull $image after 10 attempts"
    remaining=$((KONFLUX_PULL_DEADLINE - SECONDS))
    ((remaining > 0)) || fail "the Konflux image pull budget is exhausted"
    sleep_seconds=$((remaining < 30 ? remaining : 30))
    sleep "$sleep_seconds"
done

remaining=$((KONFLUX_PULL_DEADLINE - SECONDS))
((remaining > 0)) || fail "the Konflux image pull budget is exhausted"
inspect_timeout=$((remaining < 300 ? remaining : 300))
manifest=$(timeout "$inspect_timeout" \
    docker buildx imagetools inspect "$image" --format '{{json .Manifest}}') ||
    fail "cannot inspect $image before the pull budget expires"
digest=$(printf '%s' "$manifest" | jq -r '.digest // empty')
[[ "$digest" == sha256:* ]] || fail "cannot resolve a sha256 digest for $image"
digest_ref="${image_repository}@${digest}"

remaining=$((KONFLUX_PULL_DEADLINE - SECONDS))
((remaining > 0)) || fail "the Konflux image pull budget is exhausted"
pull_timeout=$((remaining < 300 ? remaining : 300))
timeout "$pull_timeout" docker pull --platform linux/amd64 "$digest_ref" >/dev/null ||
    fail "cannot pull $digest_ref before the pull budget expires"
revision=$(docker image inspect "$digest_ref" --format '{{ index .Config.Labels "git.commit" }}')
[[ "$revision" == "$HEAD_SHA" ]] || fail "image source revision $revision does not match PR head $HEAD_SHA"

KONFLUX_IMAGE_REF="$digest_ref" bash "$ROOT_DIR/scripts/validate-build.sh" image-existing

{
    echo "### Konflux PR image"
    echo "- Source SHA: \`$HEAD_SHA\`"
    echo "- Manifest digest: \`$digest\`"
    echo "- Pull reference: \`$digest_ref\`"
} >>"${GITHUB_STEP_SUMMARY:-/dev/null}"

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    {
        echo "image-digest=$digest"
        echo "source-sha=$HEAD_SHA"
        echo "pull-reference=$digest_ref"
    } >>"$GITHUB_OUTPUT"
fi
