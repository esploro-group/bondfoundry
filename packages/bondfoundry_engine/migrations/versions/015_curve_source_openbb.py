"""Add openbb to the curvesource enum.

Revision ID: 015_curve_source_openbb
Revises: 014_audit_policy_sha256
Create Date: 2026-12-28

The CurveSource model gained OPENBB with the OpenBB curve adapter, so the
Postgres enum created in 001 has to carry the new label as well.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "015_curve_source_openbb"
down_revision: str | None = "014_audit_policy_sha256"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE curvesource ADD VALUE IF NOT EXISTS 'openbb';")


def downgrade() -> None:
    # Postgres cannot drop enum values; leaving them is harmless.
    pass
