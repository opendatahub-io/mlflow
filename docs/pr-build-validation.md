# PR build validation

This workflow validates both the Konflux input contract and the image that the
Konflux PR PipelineRun publishes for `.tekton/mlflow-pull-request.yaml`.
It runs only in `opendatahub-io/mlflow`, including for PRs opened there from a
fork, and validates `quay.io/opendatahub/mlflow`. If the workflow file is synced
to `red-hat-data-services`, its jobs skip. Downstream CI support is a separate
rollout.

It is intentionally not a replacement for the upstream Python and JavaScript
test suites. It checks the contract between the PipelineRun, the hermetic
prefetch inputs, the package-manager locks and the final image.

## Jobs

| Job | Command | What it proves |
| --- | --- | --- |
| `check-skip` | `python3 scripts/konflux_skip_gate.py` | One fail-closed skip decision for the whole workflow; titles, labels and unknown changed paths cannot skip validation |
| `static-contract` | unit tests plus `bash scripts/validate-build.sh static` | Tekton inputs, target-specific product values, Dockerfile stages/CMD, RPM lock coverage, checked-in Yarn inputs and workflow hardening still agree |
| `python-hermetic-preflight` | `bash scripts/validate-build.sh python-hermetic` | Each pinned Python requirements file can be installed after a warm cache is populated and the venv is deleted; source wheels build offline |
| `yarn-hermetic-preflight` | `bash scripts/validate-build.sh yarn-hermetic` | The checked-in Yarn 4 release, lockfile and vendored inputs install with immutable/offline/global-cache settings; `--mode=skip-build` means install scripts are not exercised by this preflight |
| `image-validation` | `bash scripts/validate-build.sh image` | The real `Dockerfile.konflux` image builds for `linux/amd64`, contains the expected distributions/UI/entry points/policy/non-root user and serves `/health`, `/version` and the UI |
| `konflux-image` | `scripts/validate-konflux-image.sh` | For build-relevant PRs to `master`, the published Konflux image is pulled by digest, its `git.commit` label matches the PR head, and the same contract/runtime checks run against that digest |
| `summary` | `python3 scripts/konflux_summary.py` | Fails if a validation job unexpectedly skips, fails or is cancelled, or if a skip uses an unreviewed reason |

## Contract checked by `static-contract`

The PipelineRun is the source of truth:

- `spec.params.git-url: '{{source_url}}'` and `spec.params.revision: '{{revision}}'`
  build the PR head rather than a fixed branch;
- `dockerfile: Dockerfile.konflux`
- `path-context: .`
- `hermetic: 'true'`
- one output image and one PR PipelineRun
- four prefetch inputs: two pip groups, one Yarn group and one RPM group
- the build platforms that the selected target actually declares

The checker selects expected product values through `KONFLUX_TARGET` (or
`--target`) and, for RHDS, `KONFLUX_BASE_BRANCH` (or `--base-branch`):

- `opendatahub` uses the `quay.io/opendatahub/mlflow:odh-pr` image, the ODH
  central pipeline repository and `open-data-hub-tenant`. It builds four
  architectures and publishes the `odh-pr-{{revision}}` tag. The static checker
  warns if the PipelineRun's `on-cel-expression` no longer matches the reviewed
  PR trigger.
- `red-hat-data-services` on `main`, `stable` and `rhoai-3.8+` uses
  `quay.io/rhoai/odh-mlflow-rhel9:on-pr-{{pull_request_number}}`, the RHDS
  central repository, `additional-labels`, the CEL pipeline revision and the
  two-platform `amd64`/`arm64` list.
- `red-hat-data-services` on `rhoai-3.7` uses the same output image, the fixed
  base-branch pipeline revision and the four-platform list.
- `red-hat-data-services` on `rhoai-3.5`, `rhoai-3.6` and their EA branches uses
  `quay.io/rhoai/pull-request-pipelines:mlflow-{{revision}}`, `additional-tags`,
  the `{{ target_branch }}` pipeline revision and the four-platform list.

The workflow always uses `opendatahub`; the RHDS profiles are available for
local testing and fixtures, not supported downstream CI. The published image
repository, PR tag template and Konflux check name are derived from the profile,
rather than duplicated in the workflow.

All profiles use the same shared Dockerfile, prefetch and lockfile assertions;
the image reference, architecture list and product values remain
profile-specific and must not be mixed.

The checker also verifies:

- every prefetch path and requirements file exists;
- every requirements file consumed by `Dockerfile.konflux` is covered by a pip
  prefetch entry;
- the AIPCC pip prefetch keeps `binary.arch: :all:`;
- every direct `microdnf` package is in `requirements/rpms.in.yaml` and in each
  architecture's binary package context in `requirements/rpms.lock.yaml`,
  including the `crypto-policies-scripts` case;
- the `prefetch-dependencies` task keeps the reviewed 6 GiB memory guard used
  to avoid the observed Yarn Berry prefetch hang; losing it is a warning that
  names the `odh-konflux-central` follow-up;
- `pyproject.release.toml`, the tracing/skinny/root source wheels, `pip check`,
  the server help path and both Kubernetes plugin entry points remain in the
  Dockerfile;
- the checked-in Yarn release, `yarn.lock`, patch files and vendored
  `@databricks/design-system` assets all exist and resolve inside the checkout,
  including workspace `package.json`, vendor `main` and vendor `types` targets;
- the final stage still runs as UID 1001 with `DEFAULT:PQ` and keeps the
  reviewed server CMD.

## Multi-arch behaviour

CI builds one concrete artifact for `linux/amd64` only. That is deliberate: the
GitHub-hosted runner cannot execute or prove the other architecture legs. The
static check fails if the Tekton platform list loses an architecture that the
selected profile requires: four legs on ODH and the RHDS maintenance branches,
two legs on RHDS `main`. The workflow never presents the amd64 image as a
multi-arch proof. Actual multi-arch assembly remains owned by
`odh-konflux-central/pipeline/multi-arch-container-build.yaml` and
`red-hat-data-services/konflux-central/pipelines/multi-arch-container-build.yaml`.

## Local use

```bash
bash scripts/validate-build.sh static
bash scripts/validate-build.sh python-hermetic
bash scripts/validate-build.sh yarn-hermetic
bash scripts/validate-build.sh image

DIGEST="sha256:REPLACE_WITH_MANIFEST_DIGEST"
IMAGE="quay.io/opendatahub/mlflow@${DIGEST}"
docker pull "$IMAGE"
KONFLUX_IMAGE_REF="$IMAGE" bash scripts/validate-build.sh image-existing
```

For local RHDS profile testing, run the alternative command below from the
matching downstream checkout and branch. `KONFLUX_TARGET` changes the expected
contract; it does not replace the checked-out PipelineRun or other build inputs.

```bash
KONFLUX_TARGET=red-hat-data-services KONFLUX_BASE_BRANCH=main \
  bash scripts/validate-build.sh static
```

Requirements:

- `static`: Python 3.10 or newer; no third-party packages. Run the regression
  suite with `python3 -m unittest discover -s scripts/tests -v`.
- `python-hermetic`: Python 3.12, `uv`, a C compiler, and on `linux/amd64`
  `pg_config` (Ubuntu `libpq-dev`). The pinned `psycopg2` release is sdist-only
  on Linux; the UBI `python-312` builder contains `pg_config`.
- `yarn-hermetic`: Node 24 and network access for the warm-cache phase.
- `image`: a working Docker daemon, network access and enough disk for the UBI
  image build. The script builds the `ui-builder` stage first so BuildKit does
  not run the Node build and the final Python install concurrently; that
  concurrency exceeds a small Docker Desktop VM. Use a Linux `amd64` runner
  (the CI job uses `ubuntu-24.04`) for the authoritative image proof.

On macOS the Python preflight still runs the wheel-only AIPCC offline installs
and source-wheel build, but skips the native PyPI sdist phase. CI sets
`REQUIRE_NATIVE_WHEEL_PROOF=1`, so a non-Linux runner fails instead of silently
skipping.

## Skip gate

The workflow runs on `workflow_dispatch` and on pull request `opened`,
`synchronize` and `reopened` events.

- A pull request may skip only when every changed path is explicitly classified
  as non-build input, or when its diff is empty.
- Unknown paths force validation. This includes `.gitmodules`, every Dockerfile
  ignore file such as `Dockerfile.dockerignore` and
  `Dockerfile.konflux.dockerignore`, `.tekton/`, build scripts and all other
  unclassified files.
- The advisory skip policy still exempts root `README.md`, even though the wheel
  uses it for metadata; a deletion, rename or invalid content may therefore be
  caught by the actual Konflux build on `master`, not by this gate.
- PR titles and labels are not skip inputs.
- `workflow_dispatch` never skips.
- PR-controlled text is passed through `env:`, never interpolated into a
  `run:` script.
- Changed files come from a NUL-delimited, no-renames `git diff` against the PR
  merge base, preserving Unicode paths and classifying both sides of a rename.
- The summary accepts a successful skip only for the reviewed reasons
  `documentation-only` and `no-changed-files`.

Workflow-level `paths:` and branch filters are not used, so the `summary` job
always runs and distinguishes an intentional skip from a job that never ran.

## Published-image validation

Only `konflux-image` is limited to PRs targeting `master`. The other validation
jobs still run for build-relevant PRs to any branch and on manual dispatch.
`check-skip` computes published-image eligibility with a case-sensitive base-ref
comparison because GitHub Actions expressions compare strings case-insensitively.
`summary` independently checks the PR base ref and requires the published-image
job to be skipped on other bases and on manual dispatch.

`image-validation` builds locally for fast feedback, but it is not evidence for
the artifact a consumer receives. The `konflux-image` job waits for the Konflux
check whose name contains `on-pull-request`, derives the PR image reference from
the selected target profile, resolves the manifest-list digest with
`docker buildx imagetools inspect`, pulls the immutable digest reference, and
requires the image's `git.commit` label to equal the PR head SHA. It then runs
the in-image contract and runtime smoke checks against that digest and records
the source SHA, digest and pull reference in the job summary. The in-image
distribution, version, entry-point and UI checks live in
`scripts/konflux_image_checks.py` so they are linted and unit tested.

The digest is resolved dynamically; it is never hardcoded in the repository.

The job polls the Konflux check against a 100-minute elapsed-time budget
(`KONFLUX_WAIT_BUDGET_SECONDS` in `scripts/validate-konflux-image.sh`) under the
120-minute job cap. The budget covers slow API calls as well as sleep time, so
the script's own timeout error stays reachable. The digest pulls then share a
5-minute budget (`KONFLUX_PULL_BUDGET_SECONDS`), leaving roughly 15 minutes for
the in-image validation. The four-platform hermetic PipelineRun has taken
between roughly 50 and 90 minutes on this repository, so a shorter window fails
otherwise successful builds. Once the check has completed, a re-run of the job
reuses the published image and resolves the digest immediately.

## What this cannot catch

- `arm64`, `ppc64le` and `s390x` execution. The workflow checks the Tekton
  contract and builds `amd64` only.
- A version mismatch between the `odh-konflux-central` prefetch task and its
  buildah task. A `hermeto.repo`/`cachi2.repo` skew cannot be fixed from this
  repository; the static checker warns when the Dockerfile still assumes the
  cachi2 environment and names the pinned-central follow-up.
- MLflow operator readiness, `DataScienceCluster` convergence and Kubernetes
  deployment behaviour. Those are owned by `mlflow-operator` / the operator
  stack, not this image repository. The paired operator-side work is tracked in
  https://github.com/opendatahub-io/mlflow-operator/pull/290.
- The full upstream Python and JavaScript suites. Those stay in their existing
  workflows; this gate is focused on the shipped Konflux artifact.
- The real Hermeto transport. The Python/Yarn jobs prove the dependency closure
  from isolated caches, while `image-validation` proves the Dockerfile build and
  `konflux-image` proves the published PR artifact.
- The skip gate and summary run from the PR head checkout. Their fail-closed
  outcome policy assumes the evaluator code is trusted; it is not an independent
  control over changes to those scripts. Review changes to the validation
  harness itself before relying on the check.

## Required-check rollout

The intended end state is to require `summary`, not the branch-conditional
`konflux-image` job. For this rollout, `summary` remains advisory until all of
the following have been completed:

1. The digest-backed `konflux-image` job passes against the candidate PR image.
2. The paired operator change is validated with the intended MLflow image digest,
   not a locally rebuilt image.
3. The candidate operator and source-commit manifests run on OpenShift with
   service-CA provisioning, TLS secrets, ServiceMonitors, module readiness and
   MLflow readiness recorded together with the source SHA, operator digest,
   MLflow digest and OpenShift version.

The Kind and GitHub-hosted jobs cannot prove the OpenShift service-CA/TLS path,
so they do not justify making `summary` a required check by themselves.

## Historical evidence and guardrails

- A `crypto-policies-scripts` RPM that is absent from the lock context fails
  the static check for every architecture; the Dockerfile's `DEFAULT:PQ` policy
  depends on that package.
- A `hermeto.repo`/`cachi2.repo` mismatch between the central prefetch and
  buildah tasks is a warning, not a local-build claim. The fix belongs in
  `odh-konflux-central` and the warning names that follow-up.
- The Yarn Berry prefetch has hung or timed out under memory pressure. The
  Yarn job has a 30-minute timeout, the local image job has 60 minutes, the
  published-image job waits up to 100 minutes with a 120-minute cap, and the
  PipelineRun's 6 GiB prefetch guard is checked as a warning. This preflight
  proves the lock/input path, not the central prefetch runtime.
- MLflow operator readiness and `DataScienceCluster` convergence are outside
  this image repository and are not claimed as covered here.

## Skill follow-ups from this onboarding

These are the concrete gaps found while applying the simulator:

1. A Python project's `[tool.uv] constraint-dependencies` and a repo setup-uv
   action's `UV_EXCLUDE_NEWER`/index policy variables can leak into
   `uv pip install -r`; use `uv --no-config` and clear those environment
   variables so the preflight matches the Dockerfile's pip invocation.
2. PyPI requirements may need source builds. `psycopg2` is sdist-only on Linux,
   so a wheel-only preflight is wrong; the builder image must be checked for
   the matching native toolchain before deciding whether a missing wheel is a
   real failure.
3. A multi-arch PipelineRun's prefetch contract includes per-group binary
   architecture hints. An image-level `build-platforms` list alone does not
   prove that every pip group fetched wheels for every leg.
4. The `microdnf` package names and RPM lock names are not always identical
   (`postgresql-libs` resolves to `libpq`); a checker needs an explicit,
   reviewed provides map rather than a string equality check.
5. A Kubernetes-auth server smoke needs a fake API that answers the namespace
   list and the optional CRD lookup; the default CMD cannot start against an
   entirely empty environment.
6. Add a sync check for workflow job dependencies and summary expectations to
   the simulator template, so adding a validation job without updating summary
   cannot leave the new job outside the required check.
7. Design trusted-base execution for the skip gate and summary before treating
   their outcome as independent of PR changes to the validation harness.
