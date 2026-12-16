# Contributing to BondFoundry

Thanks for helping. BondFoundry is maintained by [Esploro](https://www.esploro.group).
Bug reports, documentation fixes and pull requests are all welcome.

## Finding and claiming work

- All open work is on the roadmap board: <https://github.com/orgs/esploro-group/projects/1>.
- New here? Start with a [`good first issue`](https://github.com/esploro-group/bondfoundry/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
  Issues labelled [`agent-ready`](https://github.com/esploro-group/bondfoundry/issues?q=is%3Aissue+is%3Aopen+label%3Aagent-ready)
  list the files involved and "Done when" criteria.
- Fixed-income or governance practitioners: issues labelled
  [`domain-review`](https://github.com/esploro-group/bondfoundry/issues?q=is%3Aissue+is%3Aopen+label%3Adomain-review)
  need your judgement, not code. Researchers: see the
  [`research`](https://github.com/esploro-group/bondfoundry/issues?q=is%3Aissue+is%3Aopen+label%3Aresearch) issues.
- To claim an issue, comment on it saying you're working on it. A maintainer will assign it to you.
  If you stop, say so in a comment so someone else can pick it up.
- Keep each pull request to one issue and link it with `Fixes #N`.
- [AGENTS.md](AGENTS.md) lists the layout, commands and conventions, for people and coding agents alike.

## Setup

You need [uv](https://docs.astral.sh/uv/), Python 3.12, and Node 22 for the web UI.
Docker is optional (Postgres and the full stack).

```sh
git clone https://github.com/esploro-group/bondfoundry
cd bondfoundry
uv sync --all-extras --all-packages
uv run pre-commit install        # optional: ruff on commit
```

## Repository layout

| Path | What it is |
|---|---|
| `packages/bondfoundry_policy` | The policy gate: a pure function, no I/O. |
| `packages/bondfoundry_engine` | Pricing, risk, curves, trades, the MCP servers (`mcp_server/`), the desk toolkit and CLI (`desk/`), Alembic migrations. |
| `packages/bondfoundry_agent` | The Claude-backed agent service the web UI talks to. |
| `packages/bondfoundry_authlib` | Header-trust and OIDC auth for the FastAPI services. |
| `packages/bondfoundry_eval` | The four-dimension eval harness and its batteries. |
| `packages/bondfoundry_finos` | FINOS AIGF v2.0 mapping, coverage, evidence-pack and chain-verify CLI. |
| `packages/bondfoundry_fix` | FIX 4.4 acceptor and message validation. |
| `packages/bondfoundry_notifications` | Slack and Teams dispatch of audit events. |
| `web/` | Vue 3 workspace UI. |
| `documentation/` | The docs site (`mkdocs.yml` at the root). |
| `examples/` | Notebooks, framework integrations, demo data. |

## Checks

CI runs all of these; run them before opening a pull request.

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy packages/*/src
uv run pytest                              # Postgres tests skip without DATABASE_URL
bash scripts/smoke/integrations.sh         # CLI, exports, MCP clients, notebooks
uv run --group docs mkdocs build --strict
(cd web && npm ci && npm run build)
```

To include the Postgres tests (migrations, enum labels, the audit chain against the
append-only trigger), point `DATABASE_URL` at a scratch database:

```sh
docker run -d --name bf-test-pg -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:16-alpine
DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:55432/postgres uv run pytest
```

Generated files have their own targets, and CI fails if they drift:
`make finos-render` (FINOS mapping docs) and `make eval-render` (eval batteries).

## Benchmark book risk

Run `uv run python scripts/bench/batch_risk.py --positions 1000` on both revisions
on the same machine. The script reports wall time and positions/second for `run_batch`,
including CSV input but excluding book generation and curve loading. It prices synthetic
USD fixed-rate positions maturing in 2026–2054 on the 2024-12-16 demo curve, with
parallel DV01, duration and convexity (no ladder or key rates). Use `--seed` to vary
the book, or `--positions 200 --save-book book.csv` to reproduce the regression input
with the default seed (30). A row error or missing yield fails the benchmark.

The batch is serial. Each currency has its own bounded discount caches for the
base curve and both parallel shifts, discarded after the run. Fractional discounts
use Decimal `exp(-t * ln(1+r))`. Coupon amounts are rounded separately at the
quoted and risk reference faces. The Newton solver stays entirely in
Decimal: each trial reuses discount factors for equal gaps between payments
and sums PV and slope together. It still checks the rounded PV against the
dirty target (tolerance 0.00001, at most 100 iterations). Trial PVs are rounded
to 0.0001. The solver returns yield rounded to 0.000001 as a fraction (0.0001%).
Curve PVs and bumps use the curve, not the rounded output yield; accrual uses
coupon dates. This is a printed-output regression check on the fixed book,
not a guarantee of identical intermediate values or rounding for every input.

## Database migrations

```sh
uv run alembic -c packages/bondfoundry_engine/alembic.ini revision -m "describe the change"
uv run alembic -c packages/bondfoundry_engine/alembic.ini upgrade head
```

`audit_events` is append-only: Postgres triggers reject `UPDATE` and `DELETE`. A
migration that changes those triggers is a control change; say so in the pull request.

## Pull requests

- One logical change per pull request, with tests for behaviour changes.
- If you change `packages/`, `web/` or `config/`, add or update a bullet under
  [Unreleased](CHANGELOG.md#unreleased). For docs-only or CI-only changes in
  those directories, ask a maintainer to apply the `skip-changelog` label.
- Conventional commit subjects are appreciated (`fix:`, `feat:`, `docs:`).
- A change to a governed tool's tier, the policy gate or the audit chain needs a test
  that shows the control still holds.
- Never commit secrets, customer data or real positions. Demo data in `examples/` is
  illustrative.

## Getting help

- Bugs and feature requests: [GitHub issues](https://github.com/esploro-group/bondfoundry/issues)
- Security issues: see [SECURITY.md](SECURITY.md), do not open a public issue.
- Questions and ideas: [GitHub Discussions](https://github.com/esploro-group/bondfoundry/discussions)
- Everything else: hello@esploro.group

## License

By contributing, you agree that your contributions are licensed under the
[MIT License](LICENSE).
