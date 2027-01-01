# Release checklist

BondFoundry packages ship as one workspace release. Do not create a release tag from a
pull-request branch; a maintainer performs the post-merge tagging steps below.

## Prepare the release pull request

- [ ] Choose the next SemVer version and set it identically in every
  `packages/*/pyproject.toml`.
- [ ] Run `uv run python scripts/ci/check_package_versions.py` and confirm it reports one
  shared version.
- [ ] Move the release changes from `[Unreleased]` into a dated version section in
  [`CHANGELOG.md`](CHANGELOG.md). Include notable features, behavior changes, security
  changes, and an **Upgrading** section for database migrations and configuration changes.
- [ ] Update the supported-version statement in [`SECURITY.md`](SECURITY.md) to match the
  release policy.
- [ ] Review the migration and rollback notes against the Alembic revisions, Docker Compose
  migration service, and Kubernetes migration job.
- [ ] Ensure the full CI workflow passes, including tests, lint, type checking, and integration
  checks. The local equivalents include `uv sync --all-extras --all-packages`,
  `uv run pytest --cov=packages --cov-report=xml`, `uv run ruff check .`,
  `uv run ruff format --check .`, and `uv run mypy packages/*/src`.
- [ ] Confirm the release notes do not include credentials or environment-specific secrets.

## Publish after merge (maintainer)

- [ ] Confirm the release commit is on `main` and its CI checks pass.
- [ ] Create and push an annotated version tag from that commit:
  `git tag -a vX.Y.Z -m "BondFoundry vX.Y.Z"` followed by `git push origin vX.Y.Z`.
- [ ] Watch the `Publish images` workflow triggered by the tag. Confirm the engine, agent,
  web, and MCP images were published to GHCR with the version, major.minor, and `latest`
  tags.
- [ ] Verify every intended Python distribution is available at the same version.
- [ ] Publish the GitHub release using the matching changelog entry, then record the tag on
  the tracking issue.

## Upgrade notes to include

Always document whether the release adds database migrations and the safe order for applying
them. Back up PostgreSQL before upgrading; apply the engine's Alembic migrations before
rolling out services. Docker Compose uses its one-shot `migrate` service. Kubernetes
deployments must run `deploy/kubernetes/base/migration-job.yaml` and wait for the Job to complete
before rollout. Call out renamed or newly required environment variables and any curve or
data re-ingestion needed by the release.
