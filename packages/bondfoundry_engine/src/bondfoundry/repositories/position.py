"""Position repository."""

from datetime import date
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models import Position
from .base import BaseRepository


class PositionRepository(BaseRepository[Position]):
    """Repository for position operations."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, Position)

    async def has_positions(self, portfolio_id: str, *, tenant_id: str) -> bool:
        """Check for positions on any date without loading the portfolio."""
        stmt = select(self.model.id).where(
            self.model.portfolio_id == portfolio_id, self.model.tenant_id == tenant_id
        )
        return bool(await self.session.scalar(select(stmt.exists())))

    async def get_by_portfolio_and_date(
        self, portfolio_id: str, as_of: date, limit: int = 1000, *, tenant_id: str | None = None
    ) -> list[Position]:
        """Get all positions for a portfolio on a specific date."""
        stmt = select(self.model).where(
            self.model.portfolio_id == portfolio_id, self.model.as_of == as_of
        )
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(
            stmt.options(selectinload(self.model.instrument)).limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_portfolio_isin_date(
        self, portfolio_id: str, isin: str, as_of: date, *, tenant_id: str | None = None
    ) -> Position | None:
        """Get specific position by portfolio, ISIN, and date."""
        stmt = select(self.model).where(
            self.model.portfolio_id == portfolio_id,
            self.model.isin == isin,
            self.model.as_of == as_of,
        )
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(stmt.options(selectinload(self.model.instrument)))
        return result.scalar_one_or_none()

    async def get_active_positions(
        self,
        portfolio_id: str,
        as_of: date,
        min_quantity: float = 0.01,
        *,
        tenant_id: str | None = None,
    ) -> list[Position]:
        """Get positions with non-zero quantities above minimum threshold."""
        stmt = select(self.model).where(
            self.model.portfolio_id == portfolio_id,
            self.model.as_of == as_of,
            func.abs(self.model.quantity) >= min_quantity,
        )
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(stmt.options(selectinload(self.model.instrument)))
        return list(result.scalars().all())

    async def get_latest_positions(
        self, portfolio_id: str, up_to_date: date | None = None, *, tenant_id: str | None = None
    ) -> list[Position]:
        """Get latest positions for each ISIN in a portfolio."""
        # This is a simplified version - in production would use window functions
        if up_to_date is None:
            up_to_date = date.today()

        # Get latest as_of date first
        stmt = select(self.model.as_of).where(
            self.model.portfolio_id == portfolio_id, self.model.as_of <= up_to_date
        )
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(stmt.order_by(desc(self.model.as_of)).limit(1))
        latest_date = result.scalar_one_or_none()

        if not latest_date:
            return []

        return await self.get_by_portfolio_and_date(portfolio_id, latest_date, tenant_id=tenant_id)

    async def upsert_position(
        self, portfolio_id: str, isin: str, as_of: date, **kwargs: Any
    ) -> Position:
        """Create or update position."""
        existing = await self.get_by_portfolio_isin_date(portfolio_id, isin, as_of)

        if existing:
            for key, value in kwargs.items():
                if hasattr(existing, key):
                    setattr(existing, key, value)
            await self.session.flush()
            await self.session.refresh(existing)
            return existing
        else:
            return await self.create(portfolio_id=portfolio_id, isin=isin, as_of=as_of, **kwargs)

    async def get_position_history(
        self,
        portfolio_id: str,
        isin: str,
        start_date: date,
        end_date: date,
        *,
        tenant_id: str | None = None,
    ) -> list[Position]:
        """Get position history for a specific instrument."""
        stmt = select(self.model).where(
            self.model.portfolio_id == portfolio_id,
            self.model.isin == isin,
            self.model.as_of >= start_date,
            self.model.as_of <= end_date,
        )
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(
            stmt.options(selectinload(self.model.instrument)).order_by(self.model.as_of)
        )
        return list(result.scalars().all())
