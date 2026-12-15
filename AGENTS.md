# AGENTS.md

Notes for coding agents (and humans) working on BondFoundry: bond pricing and risk tools, a
policy gate and a hash-chained audit log for AI agents on a fixed-income desk, served over MCP.
It is a Python 3.12 `uv` workspace of eight packages plus a Vue 3 web UI.

## Commands

These match `.github/workflows/ci.yml`. All of them passed on `main` in December 2026.

```sh
uv sync --all-extras --all-packages        # install every workspace package and dev tools
uv run ruff check .                         # lint
uv run ruff format --check .                # format check (uv run ruff format . to fix)
uv run mypy packages/*/src                  # strict type check of all src trees
uv run pytest                               # all tests; Postgres tests skip without DATABASE_URL
uv run pytest packages/bondfoundry_policy    # one package
bash scripts/smoke/integrations.sh          # CLI, exports, MCP clients, notebooks (no API keys)
uv run --group docs mkdocs build --strict   # docs site
uv run bondfoundry-finos catalog-coverage --threshold 1.0   # FINOS mapping coverage gate
(cd web && npm ci && npm run build)         # web UI typecheck and build (Node 22)
```

Postgres-backed tests (migrations, the append-only audit triggers, the hash chain) need a
scratch database:

```sh
docker run -d --name bf-test-pg -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:16-alpine
DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:55432/postgres uv run pytest
```

Generated files have their own targets, and CI fails if the committed copy drifts:

- `make finos-render` regenerates `documentation/for-finos/aigf-mapping.md` and `cross-framework.md` from `packages/bondfoundry_finos/src/bondfoundry_finos/mapping.py`.
- `make eval-render` regenerates `packages/bondfoundry_eval/src/bondfoundry_eval/batteries/*.yaml` from `scripts/ci/build_eval_batteries.py`.

Use the `uv run` commands above rather than the hooks in `.pre-commit-config.yaml`; the hooks pin
older ruff and mypy versions than CI uses.

## Layout

- `packages/bondfoundry_policy/`: the policy gate. `gate.py` is a pure function (no I/O) that returns Allow, RequireHumanApproval, RequireDualHumanApproval or Deny. `tiers.py` maps tools to tiers T0-T3, `envelope.py` signs approval envelopes, `catalog.py` and `framework.py` hold the FINOS AIGF ids.
- `packages/bondfoundry_engine/src/bondfoundry/`:
  - `engines/`: built-in Decimal pricing, cashflow and risk engines. `pricing_quantlib/`: optional QuantLib backend.
  - `desk/`: stateless analytics, governance helpers and the `bondfoundry-desk` CLI.
  - `mcp_server/`: `desk_server.py` (14 stateless tools), `server.py` and `tools.py` (the governed, Postgres-backed tools), `gate.py` (runs the policy gate and writes audit rows), `auth.py` (actor and tenant from headers or env), `main.py` (`bondfoundry-mcp`).
  - `api/routers/`: the FastAPI REST API. `auth/`: request-to-actor dependencies.
  - `audit/chain.py`: the SHA-256 hash chain. `models/`, `repositories/`, `schemas/`: SQLAlchemy and Pydantic layers.
  - `governance/`: secret scrubbing, citations, rate limits, model pinning (see #2: not all of it is wired in yet).
  - `workers/`, `services/`, `integrations/`: fastworker tasks, EOD workflow, market data and OMS adapters.
- `packages/bondfoundry_engine/migrations/`: Alembic migrations (`alembic.ini` is next to it).
- `packages/bondfoundry_agent/`: the Claude-backed agent service. It reaches the engine only over MCP (`mcp_client.py`); it has no Python imports from the engine.
- `packages/bondfoundry_authlib/`: header-trust and OIDC auth for the FastAPI services.
- `packages/bondfoundry_fix/`: FIX 4.4 acceptor, message validation, order router.
- `packages/bondfoundry_eval/`: eval harness and batteries. `packages/bondfoundry_finos/`: FINOS mapping, coverage, evidence pack and chain verification CLI. `packages/bondfoundry_notifications/`: Slack and Teams.
- Tests live in each package's `tests/` directory.
- `config/policy.yaml`: tiers, clauses and thresholds. `mcp/`: MCP client set-up and the registry `server.json`.
- `web/`: Vue 3 workspace. `documentation/`: the mkdocs site (`mkdocs.yml` at the root). `examples/`: notebooks, integrations, demo data. `scripts/ci/` and `scripts/smoke/`: CI helpers.

## Conventions

- Python 3.12, line length 100, ruff rules in `pyproject.toml`. mypy runs with `disallow_untyped_defs`; type every new function.
- Money and rates use `Decimal`, not `float`.
- Identity comes from the transport (headers or env), never from tool arguments. Do not add an `actor_id` parameter to a tool.
- Every state-changing governed tool calls `mcp_server/gate.py:enforce` before doing anything, and every refusal quotes the policy clause.
- New repository queries on tenant data take a `tenant_id` and filter on it (see `repositories/trade.py`).
- A change to a tool's tier, the policy gate or the audit chain needs a test showing the control still holds.
- When you add or change a FINOS mapping row, cite code that actually runs, set its `status` (`wired`, `partial`, `not wired` or `missing`, with a `status_note` unless it is `wired`) and regenerate with `make finos-render`. Wiring a module in means updating its row's status too.
- Tests should not need network access, API keys or a running stack; mark the ones that do with the `e2e` or `integration` markers.

## Do not touch

- The `audit_events` triggers and migration `004_multitenancy_and_audit.py`. Changing them is a control change; say so in the pull request and get a maintainer review.
- Generated files by hand: `documentation/for-finos/aigf-mapping.md`, `cross-framework.md` and the eval battery YAML. Edit the generator and re-render.
- `LICENSE`, the container image names and the `mcp/server.json` registry name, and `.github/workflows/publish-images.yml`, unless the issue is about them.
- Claims in `README.md`, `FINOS.md` and `ROADMAP.md`. Do not add a claim the code doesn't back.
- `uv.lock` and `web/package-lock.json` beyond what your change needs.
- Never commit secrets, real positions or client data.

## Picking work

- All open work is on the roadmap board: https://github.com/orgs/esploro-group/projects/1
- Issues labelled [`agent-ready`](https://github.com/esploro-group/bondfoundry/issues?q=is%3Aissue+is%3Aopen+label%3Aagent-ready) name the files involved and list "Done when" criteria.
- Comment on the issue to claim it, keep the pull request to one issue, and link it with `Fixes #N`.
- See `CONTRIBUTING.md` for the pull request flow.
