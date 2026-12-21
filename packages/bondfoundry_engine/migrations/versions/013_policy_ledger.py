"""Durable session-aggregate materiality ledger shared by every replica.

Revision ID: 013_policy_ledger
Revises: 012_position_tenant_unique
Create Date: 2026-12-21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "013_policy_ledger"
down_revision: str | None = "012_position_tenant_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "policy_ledger_entries",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("portfolio_id", sa.String(128), nullable=False),
        sa.Column("notional_usd", sa.Numeric(28, 6), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_policy_ledger_actor_portfolio_created",
        "policy_ledger_entries",
        ["actor_id", "portfolio_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_policy_ledger_actor_portfolio_created", table_name="policy_ledger_entries")
    op.drop_table("policy_ledger_entries")
