"""Market data service for curve ingestion and management."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..domain.entities import YieldCurve
from ..integrations import (
    BaseCurveProvider,
    ECBCurveProvider,
    MockCurveProvider,
    OpenBBCurveProvider,
    USTCurveProvider,
)
from ..models.curve import Curve, CurveSource, CurveType
from ..repositories.curve import CurveRepository

logger = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    """Result of a curve ingestion operation."""

    success: bool
    curve_id: int | None
    currency: str
    curve_date: date | None
    source: str
    points_count: int
    message: str
    error: str | None = None


@dataclass
class BatchIngestionResult:
    """Result of a batch ingestion operation."""

    total_attempted: int
    successful: int
    failed: int
    results: list[IngestionResult]

    @property
    def success_rate(self) -> float:
        """Calculate success rate as percentage."""
        if self.total_attempted == 0:
            return 0.0
        return (self.successful / self.total_attempted) * 100


class MarketDataService:
    """Service for managing market data ingestion and updates.

    This service coordinates fetching yield curves from various providers
    and persisting them to the database. It supports:
    - Single curve ingestion
    - Batch ingestion for multiple currencies/dates
    - Scheduled updates via background workers
    - Provider failover and retry logic
    """

    # Default currencies to fetch
    DEFAULT_CURRENCIES = ["EUR", "USD", "GBP"]

    # Provider registry
    PROVIDERS: dict[str, type] = {
        "ecb": ECBCurveProvider,
        "ust": USTCurveProvider,
        "openbb": OpenBBCurveProvider,
        "mock": MockCurveProvider,
    }

    def __init__(
        self,
        session: AsyncSession,
        default_source: str = "ecb",
        openbb_provider: str = "fred",
    ) -> None:
        """Initialize the market data service.

        Args:
            session: Database session for persistence
            default_source: Default curve provider to use
            openbb_provider: Upstream OpenBB provider (fred, federal_reserve, ecb)
        """
        self.session = session
        self.repository = CurveRepository(session)
        self.default_source = default_source
        self.openbb_provider = openbb_provider
        self._providers: dict[str, BaseCurveProvider] = {}

    def get_provider(self, source: str) -> BaseCurveProvider:
        """Get or create a provider instance.

        Args:
            source: Provider source name (ecb, ust, openbb, mock, etc.)

        Returns:
            Provider instance

        Raises:
            ValueError: If source is not supported
        """
        if source not in self._providers:
            provider_class = self.PROVIDERS.get(source)
            if not provider_class:
                raise ValueError(f"Unknown provider source: {source}")
            if source == "openbb":
                self._providers[source] = provider_class(provider=self.openbb_provider)
            else:
                self._providers[source] = provider_class()

        return self._providers[source]

    async def ingest_curve(
        self,
        currency: str,
        curve_date: date | None = None,
        source: str | None = None,
        force_update: bool = False,
    ) -> IngestionResult:
        """Ingest a single yield curve.

        Args:
            currency: Currency code (EUR, USD, etc.)
            curve_date: Specific date to fetch (None for latest)
            source: Provider source (defaults to service default)
            force_update: Whether to replace existing curves

        Returns:
            IngestionResult with status and details
        """
        source = source or self.default_source

        try:
            provider = self.get_provider(source)

            # Fetch curve from provider
            if curve_date:
                curve = await provider.get_curve(curve_date, currency)
            else:
                curve = await provider.get_latest_curve(currency)

            if not curve:
                return IngestionResult(
                    success=False,
                    curve_id=None,
                    currency=currency,
                    curve_date=curve_date,
                    source=source,
                    points_count=0,
                    message=f"No curve data available for {currency}",
                )

            # Check for existing curve
            existing = await self.repository.get_by_date_currency_source(
                curve.date,
                curve.currency,
                CurveSource(source),
            )

            if existing and not force_update:
                return IngestionResult(
                    success=True,
                    curve_id=existing.id,
                    currency=currency,
                    curve_date=curve.date,
                    source=source,
                    points_count=len(existing.points),
                    message="Curve already exists (use force_update to replace)",
                )

            if existing:
                await self.repository.delete_curve_with_points(existing.id)

            # Persist new curve
            db_curve = await self._persist_curve(curve, source)

            return IngestionResult(
                success=True,
                curve_id=db_curve.id,
                currency=currency,
                curve_date=curve.date,
                source=source,
                points_count=len(curve.points),
                message=f"Successfully ingested {currency} curve for {curve.date}",
            )

        except Exception as e:
            logger.exception(f"Error ingesting curve for {currency}: {e}")
            return IngestionResult(
                success=False,
                curve_id=None,
                currency=currency,
                curve_date=curve_date,
                source=source,
                points_count=0,
                message="Ingestion failed",
                error=str(e),
            )

    async def ingest_batch(
        self,
        currencies: Sequence[str] | None = None,
        curve_date: date | None = None,
        source: str | None = None,
        force_update: bool = False,
    ) -> BatchIngestionResult:
        """Ingest curves for multiple currencies.

        Args:
            currencies: List of currencies to fetch (defaults to DEFAULT_CURRENCIES)
            curve_date: Specific date to fetch (None for latest)
            source: Provider source
            force_update: Whether to replace existing curves

        Returns:
            BatchIngestionResult with aggregated status
        """
        currencies = currencies or self.DEFAULT_CURRENCIES
        results: list[IngestionResult] = []

        for currency in currencies:
            result = await self.ingest_curve(
                currency=currency,
                curve_date=curve_date,
                source=source,
                force_update=force_update,
            )
            results.append(result)

        successful = sum(1 for r in results if r.success)
        failed = len(results) - successful

        return BatchIngestionResult(
            total_attempted=len(results),
            successful=successful,
            failed=failed,
            results=results,
        )

    async def ingest_date_range(
        self,
        currency: str,
        start_date: date,
        end_date: date,
        source: str | None = None,
        skip_weekends: bool = True,
        force_update: bool = False,
    ) -> BatchIngestionResult:
        """Ingest curves for a date range.

        Args:
            currency: Currency to fetch
            start_date: Start of date range
            end_date: End of date range
            source: Provider source
            skip_weekends: Whether to skip Saturday/Sunday
            force_update: Whether to replace existing curves

        Returns:
            BatchIngestionResult with aggregated status
        """
        results: list[IngestionResult] = []
        current_date = start_date

        while current_date <= end_date:
            # Skip weekends if requested
            if skip_weekends and current_date.weekday() >= 5:
                current_date += timedelta(days=1)
                continue

            result = await self.ingest_curve(
                currency=currency,
                curve_date=current_date,
                source=source,
                force_update=force_update,
            )
            results.append(result)
            current_date += timedelta(days=1)

        successful = sum(1 for r in results if r.success)
        failed = len(results) - successful

        return BatchIngestionResult(
            total_attempted=len(results),
            successful=successful,
            failed=failed,
            results=results,
        )

    async def get_latest_curves(
        self,
        currencies: Sequence[str] | None = None,
    ) -> dict[str, Curve | None]:
        """Get the latest curves for multiple currencies.

        Args:
            currencies: List of currencies (defaults to DEFAULT_CURRENCIES)

        Returns:
            Dictionary mapping currency to latest curve (or None)
        """
        currencies = currencies or self.DEFAULT_CURRENCIES
        result: dict[str, Curve | None] = {}

        for currency in currencies:
            curve = await self.repository.get_latest_curve(currency)
            result[currency] = curve

        return result

    async def check_stale_curves(
        self,
        max_age_days: int = 1,
        currencies: Sequence[str] | None = None,
    ) -> list[str]:
        """Check for currencies with stale (old) curves.

        Args:
            max_age_days: Maximum age in days before curve is considered stale
            currencies: Currencies to check

        Returns:
            List of currencies with stale or missing curves
        """
        currencies = currencies or self.DEFAULT_CURRENCIES
        stale: list[str] = []
        cutoff_date = date.today() - timedelta(days=max_age_days)

        for currency in currencies:
            curve = await self.repository.get_latest_curve(currency)
            if not curve or curve.date < cutoff_date:
                stale.append(currency)

        return stale

    async def _persist_curve(
        self,
        curve: YieldCurve,
        source: str,
    ) -> Curve:
        """Persist a domain YieldCurve to the database.

        Args:
            curve: Domain curve entity
            source: Provider source name

        Returns:
            Persisted database curve
        """
        return await self.repository.create_with_points(
            date=curve.date,
            currency=curve.currency,
            type=CurveType(curve.type),
            source=CurveSource(source),
            compounding=curve.compounding,
            day_count=curve.day_count,
            interpolation=curve.interpolation,
            points=[
                {
                    "term": p.term,
                    "rate": p.rate,
                    "maturity_date": p.maturity_date,
                }
                for p in curve.points
            ],
        )


async def create_market_data_service(session: AsyncSession) -> MarketDataService:
    """Factory function to create a MarketDataService.

    Args:
        session: Database session

    Returns:
        Configured MarketDataService instance
    """
    settings = get_settings()
    return MarketDataService(
        session,
        default_source=settings.curve_provider,
        openbb_provider=settings.openbb_provider,
    )
