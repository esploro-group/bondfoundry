"""Rows of the session-aggregate materiality ledger (see ``bondfoundry.policy_ledger``)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Index, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import BaseNoTimestamps


class PolicyLedgerEntry(BaseNoTimestamps):
    """One gated T2 contribution: who, which portfolio, how much, when.

    The gate sums an actor's entries for a portfolio over a rolling window.
    ``created_at`` is the database clock, so every replica agrees on the window.
    """

    __tablename__ = "policy_ledger_entries"
    __table_args__ = (
        Index("ix_policy_ledger_actor_portfolio_created", "actor_id", "portfolio_id", "created_at"),
    )

    # INTEGER on SQLite so the primary key autoincrements there too.
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    portfolio_id: Mapped[str] = mapped_column(String(128), nullable=False)
    notional_usd: Mapped[Decimal] = mapped_column(Numeric(28, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
