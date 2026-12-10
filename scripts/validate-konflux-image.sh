#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

warn() {
    printf 'WARN: %s\n' "$*" >&2
}

step_summary() {
    printf '%s\n' "$*" >>"${GITHUB_STEP_SUMMARY:-/dev/null}"
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || fail "required command '$1' is not installed"
}

: "${GH_TOKEN:?GH_TOKEN is required}"
: "${REPO:?REPO is required}"
: "${HEAD_SHA:?HEAD_SHA is required}"
: "${KONFLUX_TARGET:?KONFLUX_TARGET is required}"
: "${KONFLUX_CHECK_NAME:?KONFLUX_CHECK_NAME is required}"

require_command gh
require_command jq
require_command docker
require_command python3
require_command timeout

image_profile=$(python3 "$ROOT_DIR/scripts/konflux_contract.py" --print-image-reference)
image_repository=$(printf '%s' "$image_profile" | jq -r '.repository')
image_tag_prefix=$(printf '%s' "$image_profile" | jq -r '.tag_prefix')
[[ -n "$image_repository" && -n "$image_tag_prefix" ]] ||
    fail "the target profile has no PR image reference"

image="${image_repository}:${image_tag_prefix}${HEAD_SHA}"

KONFLUX_POLL_SECONDS=30
KONFLUX_WAIT_ATTEMPTS=20
KONFLUX_WAIT_MINUTES=$((KONFLUX_WAIT_ATTEMPTS * KONFLUX_POLL_SECONDS / 60))

wait_for_konflux() {
    local status=pending conclusion="" response result i
    for i in $(seq 1 "$KONFLUX_WAIT_ATTEMPTS"); do
        if ! response=$(timeout 15 gh api --paginate --slurp \
            "repos/${REPO}/commits/${HEAD_SHA}/check-runs?per_page=100" 2>/dev/null); then
            printf 'Konflux check API failed; retrying (%s/%s)\n' "$i" "$KONFLUX_WAIT_ATTEMPTS"
            sleep "$KONFLUX_POLL_SECONDS"
            continue
        fi
        result=$(printf '%s' "$response" | jq -c --arg name "$KONFLUX_CHECK_NAME" '
            [.[].check_runs[] | select(.app.slug == "red-hat-konflux" and .name == $name)]
            | sort_by(.started_at)
            | last // {}
        ')
        status=$(printf '%s' "$result" | jq -r '.status // "pending"')
        conclusion=$(printf '%s' "$result" | jq -r '.conclusion // ""')
        if [[ "$status" == "completed" && "$conclusion" == "success" ]]; then
            printf 'Konflux build succeeded after %ss\n' "$((i * KONFLUX_POLL_SECONDS))"
            return 0
        fi
        if [[ "$status" == "completed" && "$conclusion" != "success" ]]; then
            details_url=$(printf '%s' "$result" | jq -r '.details_url // ""')
            warn "Konflux build completed with conclusion: $conclusion ${details_url}"
            return 1
        fi
        printf 'Konflux build: status=%s, retrying in %ss (%s/%s)\n' \
            "$status" "$KONFLUX_POLL_SECONDS" "$i" "$KONFLUX_WAIT_ATTEMPTS"
        sleep "$KONFLUX_POLL_SECONDS"
    done
    warn "Konflux build did not complete within ${KONFLUX_WAIT_MINUTES} minutes"
    return 1
}

if ! wait_for_konflux; then
    step_summary "### Konflux PR image"
    step_summary ""
    step_summary "Published-image validation was skipped because the Konflux build did not succeed."
    step_summary "The local \`image-validation\` job still builds and checks this revision."
    printf 'Skipping published-image validation; the Konflux build was not successful.\n'
    exit 0
fi

for attempt in $(seq 1 10); do
    if docker pull --platform linux/amd64 "$image"; then
        break
    fi
    [[ "$attempt" == "10" ]] && fail "failed to pull $image after 10 attempts"
    sleep 30
done

manifest=$(docker buildx imagetools inspect "$image" --format '{{json .Manifest}}')
digest=$(printf '%s' "$manifest" | jq -r '.digest // empty')
[[ "$digest" == sha256:* ]] || fail "cannot resolve a sha256 digest for $image"
digest_ref="${image_repository}@${digest}"

docker pull --platform linux/amd64 "$digest_ref" >/dev/null
revision=$(docker image inspect "$digest_ref" --format '{{ index .Config.Labels "git.commit" }}')
[[ "$revision" == "$HEAD_SHA" ]] || fail "image source revision $revision does not match PR head $HEAD_SHA"

KONFLUX_IMAGE_REF="$digest_ref" bash scripts/validate-build.sh image-existing

step_summary "### Konflux PR image"
step_summary "- Source SHA: \`$HEAD_SHA\`"
step_summary "- Manifest digest: \`$digest\`"
step_summary "- Pull reference: \`$digest_ref\`"

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    {
        echo "image-digest=$digest"
        echo "source-sha=$HEAD_SHA"
        echo "pull-reference=$digest_ref"
    } >>"$GITHUB_OUTPUT"
fi
