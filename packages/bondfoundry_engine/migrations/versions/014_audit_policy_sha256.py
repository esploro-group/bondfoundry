"""Add policy_sha256 column to audit_events.

Revision ID: 014_audit_policy_sha256
Revises: 013_policy_ledger
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "014_audit_policy_sha256"
down_revision: str | None = "013_policy_ledger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column("policy_sha256", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("audit_events", "policy_sha256")
