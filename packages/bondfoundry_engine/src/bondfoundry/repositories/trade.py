"""Trade repository."""

from datetime import date

from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..models import Trade
from .base import BaseRepository


class TradeRepository(BaseRepository[Trade]):
    """Repository for trade operations."""

    def __init__(self, session: AsyncSession):
        super().__init__(session, Trade)

    async def get_by_portfolio(
        self, portfolio_id: str, limit: int = 1000, offset: int = 0, *, tenant_id: str | None = None
    ) -> list[Trade]:
        """Get trades by portfolio."""
        stmt = select(self.model).where(self.model.portfolio_id == portfolio_id)
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(
            stmt.options(selectinload(self.model.instrument))
            .order_by(desc(self.model.trade_date))
            .offset(offset)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_isin(
        self,
        isin: str,
        limit: int = 1000,
        offset: int = 0,
        *,
        tenant_id: str | None = None,
    ) -> list[Trade]:
        """Get trades by ISIN (optionally restricted to one tenant)."""
        stmt = select(self.model).where(self.model.isin == isin)
        if tenant_id is not None:
            stmt = stmt.where(self.model.tenant_id == tenant_id)
        result = await self.session.execute(
            stmt.options(selectinload(self.model.instrument))
            .order_by(desc(self.model.trade_date))
            .offset(offset)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_for_tenant(self, trade_id: int, *, tenant_id: str) -> Trade | None:
        """Trade by id, ``None`` when it belongs to another tenant."""
        result = await self.session.execute(
            select(self.model).where(self.model.id == trade_id, self.model.tenant_id == tenant_id)
        )
        return result.scalar_one_or_none()

    async def list_for_tenant(
        self, *, tenant_id: str, limit: int = 1000, offset: int = 0
    ) -> list[Trade]:
        """All trades in ``tenant_id``, newest first."""
        result = await self.session.execute(
            select(self.model)
            .options(selectinload(self.model.instrument))
            .where(self.model.tenant_id == tenant_id)
            .order_by(desc(self.model.trade_date))
            .offset(offset)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_portfolio_and_isin(
        self, portfolio_id: str, isin: str, as_of_date: date | None = None, limit: int = 1000
    ) -> list[Trade]:
        """Get trades for a specific portfolio and instrument."""
        query = select(self.model).options(selectinload(self.model.instrument))

        conditions = [self.model.portfolio_id == portfolio_id, self.model.isin == isin]

        if as_of_date:
            conditions.append(self.model.trade_date <= as_of_date)

        result = await self.session.execute(
            query.where(and_(*conditions)).order_by(desc(self.model.trade_date)).limit(limit)
        )
        return list(result.scalars().all())

    async def get_by_date_range(
        self,
        start_date: date,
        end_date: date,
        portfolio_id: str | None = None,
        limit: int = 1000,
        *,
        tenant_id: str | None = None,
    ) -> list[Trade]:
        """Get trades within a date range."""
        conditions = [self.model.trade_date >= start_date, self.model.trade_date <= end_date]

        if tenant_id is not None:
            conditions.append(self.model.tenant_id == tenant_id)
        if portfolio_id:
            conditions.append(self.model.portfolio_id == portfolio_id)

        result = await self.session.execute(
            select(self.model)
            .options(selectinload(self.model.instrument))
            .where(and_(*conditions))
            .order_by(desc(self.model.trade_date))
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_for_position_calculation(
        self, portfolio_id: str, isin: str, as_of_date: date
    ) -> list[Trade]:
        """Get all trades needed for position calculation."""
        result = await self.session.execute(
            select(self.model)
            .where(
                and_(
                    self.model.portfolio_id == portfolio_id,
                    self.model.isin == isin,
                    self.model.trade_date <= as_of_date,
                )
            )
            .order_by(self.model.trade_date)
        )
        return list(result.scalars().all())
