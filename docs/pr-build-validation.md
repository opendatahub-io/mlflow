# PR build validation

This workflow validates both the Konflux input contract and the image that the
Konflux PR PipelineRun publishes for `.tekton/mlflow-pull-request.yaml`. The
target profile is selected from `github.repository_owner`, so the ODH repository
validates `quay.io/opendatahub/mlflow` while the RHDS fork validates its
`quay.io/rhoai/pull-request-pipelines` release-branch image.

It is intentionally not a replacement for the upstream Python and JavaScript
test suites. It checks the contract between the PipelineRun, the hermetic
prefetch inputs, the package-manager locks and the final image.

## Jobs

| Job | Command | What it proves |
| --- | --- | --- |
| `check-skip` | `python3 scripts/konflux_skip_gate.py` | One fail-closed skip decision for the whole workflow; titles, labels and unknown changed paths cannot skip validation |
| `static-contract` | unit tests plus `bash scripts/validate-build.sh static` | Tekton inputs, target-specific product values, Dockerfile stages/CMD, RPM lock coverage, checked-in Yarn inputs and workflow hardening still agree |
| `python-hermetic-preflight` | `bash scripts/validate-build.sh python-hermetic` | Each pinned Python requirements file can be installed after a warm cache is populated and the venv is deleted; source wheels build offline |
| `yarn-hermetic-preflight` | `bash scripts/validate-build.sh yarn-hermetic` | The checked-in Yarn 4 release, lockfile and vendored inputs install with immutable/offline/global-cache settings |
| `image-validation` | `bash scripts/validate-build.sh image` | The real `Dockerfile.konflux` image builds for `linux/amd64`, contains the expected distributions/UI/entry points/policy/non-root user and serves `/health`, `/version` and the UI |
| `konflux-image` | `scripts/validate-konflux-image.sh` | Advisory: when the Konflux PipelineRun has succeeded, the published image is pulled by digest, its `git.commit` label matches the PR head, and the same contract/runtime checks run against that digest; failures or slow builds record a warning instead of failing the PR |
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
- four build platforms: `amd64`, `arm64`, `ppc64le`, `s390x`

The checker selects expected product values by target repository through
`KONFLUX_TARGET` (or `--target`):

- `opendatahub` uses the `quay.io/opendatahub/mlflow:odh-pr` image, the ODH
  central pipeline repository and `open-data-hub-tenant`.
- `red-hat-data-services` uses the `quay.io/rhoai/pull-request-pipelines` image,
  the RHDS central repository, pipeline path, namespace and additional tags.

The workflow chooses the profile with `github.repository_owner`. The published
image repository and PR tag prefix are then derived from that profile, rather
than duplicated in the workflow.

Both profiles use the same shared Dockerfile, prefetch, architecture and lockfile
assertions. The settings must not be mixed between profiles.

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
GitHub-hosted runner cannot execute or prove the `arm64`, `ppc64le` or `s390x`
legs. The static check fails if the Tekton platform list loses any of those
architecture legs, and the workflow never presents the amd64 image as a
multi-arch proof. Actual multi-arch assembly remains owned by
`odh-konflux-central/pipeline/multi-arch-container-build.yaml`.

## Local use

```bash
bash scripts/validate-build.sh static
KONFLUX_TARGET=red-hat-data-services bash scripts/validate-build.sh static
bash scripts/validate-build.sh python-hermetic
bash scripts/validate-build.sh yarn-hermetic
bash scripts/validate-build.sh image

DIGEST="sha256:REPLACE_WITH_MANIFEST_DIGEST"
IMAGE="quay.io/opendatahub/mlflow@${DIGEST}"
docker pull "$IMAGE"
KONFLUX_IMAGE_REF="$IMAGE" bash scripts/validate-build.sh image-existing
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
- PR titles and labels are not skip inputs.
- `workflow_dispatch` never skips.
- PR-controlled text is passed through `env:`, never interpolated into a
  `run:` script.
- Changed files come from a NUL-delimited, no-renames `git diff` against the PR
  merge base, so quoted Unicode paths and renames cannot hide a build input.
- The summary accepts a successful skip only for the reviewed reasons
  `documentation-only` and `no-changed-files`.

Workflow-level `paths:` filters are not used, so the `summary` job
always runs and distinguishes an intentional skip from a job that never ran.

## Published-image validation

`image-validation` builds locally for fast feedback, but it is not evidence for
the artifact a consumer receives. The `konflux-image` job waits for the
`Red Hat Konflux / mlflow-on-pull-request` check, derives the PR image reference
from the selected target profile, resolves the manifest-list digest with
`docker buildx imagetools inspect`, pulls the immutable digest reference, and
requires the image's `git.commit` label to equal the PR head SHA. It then runs
the in-image contract and runtime smoke checks against that digest and records
the source SHA, digest and pull reference in the job summary. The in-image
distribution, version, entry-point and UI checks live in
`scripts/konflux_image_checks.py` so they are linted and unit tested.

The digest is resolved dynamically; it is never hardcoded in the repository.

The job is advisory. It polls the Konflux check for up to ten minutes
(`KONFLUX_WAIT_ATTEMPTS` x `KONFLUX_POLL_SECONDS` in
`scripts/validate-konflux-image.sh`). When the PipelineRun has succeeded, the
digest checks above run in full. When it failed, or it has not finished inside
that window, the job records a warning in the step summary and exits
successfully so that a flaky or slow multi-arch PipelineRun cannot block the
PR. The local `image-validation` job remains the blocking gate for this
revision, and the digest-backed checks still run on every run where Konflux is
already green (for example on re-opened pull requests and manual dispatches).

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

## Required-check rollout

`summary` is advisory until all of the following have been completed:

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
  advisory published-image job waits up to 10 minutes before recording a skip,
  and the PipelineRun's 6 GiB prefetch guard is checked as a warning. This preflight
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
