---
description: Semver, deprecation policy, and how breaking changes are communicated.
---

# Versioning and deprecation

- **SemVer at the workspace level.** All packages in `packages/` use the same release
  version and are bumped together; CI enforces this with the
  version check in `scripts/ci/check_package_versions.py`.
- **Alpha policy (current).** Breaking changes can land in any minor; we call them out in the changelog. Operators should pin exact versions.
- **Post-v1.0 policy.** Breaking changes only in major versions, with at least one minor of warning + deprecation shim where feasible. The policy clause names + audit row schema are stability-critical and will get a longer deprecation window (two majors).
- **Security fixes.** Only the latest minor receives security fixes during alpha. From v1.0, we support the latest two minors.

## What counts as a breaking change

After v1.0, an incompatible change to a documented public surface below requires a major
version. During alpha, it may ship in a minor release, but must be called out in the
changelog and upgrade notes.

## Public surface

| Surface | Stability level | Where documented |
|---|---|---|
| Python names exported in a package's top-level `__all__` | Public, alpha | Each package's `src/<package>/__init__.py` |
| CLI commands and documented flags | Public, alpha | [CLI reference](../reference/cli.md) and `[project.scripts]` in each package's `pyproject.toml` |
| MCP tool names, argument schemas and results | Public, alpha | [Governed tools](../reference/mcp-tools.md) and [desk tools](../integrations/mcp-clients.md) |
| Engine REST methods, paths, request schemas and response schemas under `/api/v1` | Public, alpha | [REST API](../reference/rest-api.md) |
| `config/policy.yaml` keys and clauses | Public, alpha. We prefer adding keys. Renames support both spellings for one minor. Clause names get two majors of notice after v1.0. | [Policy schema](../reference/policy-yaml-schema.md) |
| `audit_events` row shape, including `framework_ref`, `prev_hash` and `row_hash` | Public, alpha. Two majors of notice after v1.0. | [Audit schema](../reference/audit-events-schema.md) and the engine's `models/audit.py` |
| Environment-variable names, accepted values, defaults and precedence | Public, alpha | `.env.example`, deployment manifests and the configuration reference |
| Database schema and Alembic migration/upgrade behavior | Public, alpha | Engine Alembic revisions and deployment runbooks |

The Python packages with top-level exports are `bondfoundry_authlib`, `bondfoundry_eval`,
`bondfoundry_finos`, `bondfoundry_fix`, `bondfoundry_notifications` and `bondfoundry_policy`.
Neither `bondfoundry` nor `bondfoundry_agent` defines a top-level `__all__`.
Everything outside the table is internal, including implementation modules and the
web UI's private routes. These can change without notice.

## Compatibility matrix

| Component | Version exercised in CI | Evidence in `.github/workflows/ci.yml` |
|---|---|---|
| Python | 3.12 | The `test` job installs 3.12 and runs pytest. |
| PostgreSQL | 16 | The `test` job supplies `postgres:16` via `DATABASE_URL`. |
| QuantLib (engine `quantlib` extra) | 1.42.1 | The `test` job syncs all packages and extras using `uv.lock` and runs the engine's QuantLib pricing tests. |
| Node.js | 22 | The `web` job uses Node 22 for `npm ci` and `npm run build`. |
| Kubernetes | Not CI-tested | CI does not deploy the manifests. They specify no minimum cluster version. |

## Upgrading

Review the changelog and back up the database before upgrading. Every schema
change ships as an Alembic migration in the engine package. Apply migrations
from the target release before starting the new services.

- **Docker Compose.** The one-shot `migrate` service in `docker-compose.yml` runs
  `alembic -c packages/bondfoundry_engine/alembic.ini upgrade head` and then
  `bondfoundry-seed` to populate demo data. The REST and MCP services wait for it to succeed.
- **Kubernetes.** Run `deploy/kubernetes/base/migration-job.yaml` separately from the
  base Kustomize deployment. The Job runs `alembic upgrade head`. If using the
  engine image, set the container's working directory to `/app/packages/bondfoundry_engine`
  so Alembic finds `alembic.ini`. Wait for `bondfoundry-migration` to complete before rollout.

Downgrade paths are provided only for the previous minor. For an older release,
restore a backup from that release.
