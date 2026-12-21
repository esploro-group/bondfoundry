"""Add policy_sha256 column to audit_events.

Revision ID: 009
Revises: 008
Create Date: 2026-12-21
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column("policy_sha256", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("audit_events", "policy_sha256")
