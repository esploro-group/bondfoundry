"""Persist discount conventions and avoid rounding away fitted pillars."""

import sqlalchemy as sa
from alembic import op

revision = "011_curve_conventions"
down_revision = "010_curve_source_vendors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing rows retain their old valuation semantics. Re-ingest ECB observations
    # to replace old PAR rows with the new, explicitly continuous SPOT series.
    op.add_column("curves", sa.Column("compounding", sa.String(16), nullable=False, server_default="annual"))
    op.add_column("curves", sa.Column("interpolation", sa.String(24), nullable=False, server_default="linear_zero"))
    op.add_column("curves", sa.Column("day_count", sa.String(12), nullable=True))
    for column in ("term", "rate"):
        op.alter_column("curve_points", column, type_=sa.Numeric(26, 18))


def downgrade() -> None:
    op.alter_column("curve_points", "term", type_=sa.Numeric(10, 4))
    op.alter_column("curve_points", "rate", type_=sa.Numeric(10, 6))
    for column in ("day_count", "interpolation", "compounding"):
        op.drop_column("curves", column)
