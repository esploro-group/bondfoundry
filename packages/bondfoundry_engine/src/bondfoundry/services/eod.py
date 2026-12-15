"""End-of-Day workflow service."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.entities import ScenarioShift, YieldCurve
from ..engines import BondPricingEngine, BondRiskEngine, CashflowEngine
from ..models import Position, Report, ReportItem
from ..models.report import ReportStatus, ReportType
from ..repositories import (
    CurveRepository,
    InstrumentRepository,
    PositionRepository,
    ReportRepository,
)


@dataclass
class EODResult:
    """Result of EOD valuation."""

    report_id: int
    portfolio_id: str
    as_of: date
    status: str
    total_market_value: Decimal
    total_dv01: Decimal
    position_count: int
    successful: int
    failed: int
    errors: list[str]


@dataclass
class ScenarioResult:
    """Result of scenario analysis."""

    report_id: int
    portfolio_id: str
    as_of: date
    scenario_name: str
    shift_type: str
    magnitude_bp: int
    base_value: Decimal
    scenario_value: Decimal
    total_pnl: Decimal
    pnl_percent: Decimal
    position_count: int


class EODWorkflowService:
    """Service for running end-of-day valuations and scenarios.

    Orchestrates the workflow of:
    1. Loading positions for a portfolio
    2. Pricing each position
    3. Calculating risk metrics
    4. Persisting results as a report
    """

    def __init__(self, session: AsyncSession) -> None:
        """Initialize EOD workflow service.

        Args:
            session: Database session
        """
        self.session = session
        self.position_repo = PositionRepository(session)
        self.instrument_repo = InstrumentRepository(session)
        self.curve_repo = CurveRepository(session)
        self.report_repo = ReportRepository(session)

        # Initialize engines
        self.cashflow_engine = CashflowEngine()
        self.pricing_engine = BondPricingEngine(self.cashflow_engine)
        self.risk_engine = BondRiskEngine(self.pricing_engine, self.cashflow_engine)

    async def run_eod_valuation(
        self,
        portfolio_id: str,
        as_of: date,
        position_date: date | None = None,
        force_recalculate: bool = False,
    ) -> EODResult:
        """Run end-of-day valuation for a portfolio.

        Args:
            portfolio_id: Portfolio identifier
            as_of: Valuation date
            position_date: Position snapshot date (defaults to as_of)
            force_recalculate: Whether to recalculate if report exists

        Returns:
            EODResult with valuation summary
        """
        position_date = position_date or as_of

        # Check for existing report
        if not force_recalculate:
            existing = await self.report_repo.get_latest_report(
                portfolio_id, ReportType.EOD.value, as_of
            )
            if existing and existing.as_of == as_of:
                return self._build_eod_result_from_report(existing)

        # Create pending report
        report = await self.report_repo.create(
            portfolio_id=portfolio_id,
            as_of=as_of,
            type=ReportType.EOD,
            status=ReportStatus.RUNNING,
        )

        # Get positions
        positions = await self.position_repo.get_active_positions(portfolio_id, position_date)

        if not positions:
            report.status = ReportStatus.COMPLETED
            report.payload = {"message": "No active positions found"}
            await self.session.commit()
            return EODResult(
                report_id=report.id,
                portfolio_id=portfolio_id,
                as_of=as_of,
                status="completed",
                total_market_value=Decimal("0"),
                total_dv01=Decimal("0"),
                position_count=0,
                successful=0,
                failed=0,
                errors=["No active positions found"],
            )

        # Value each position
        items_data: list[dict] = []
        errors: list[str] = []
        total_market_value = Decimal("0")
        total_dv01 = Decimal("0")
        successful = 0

        for position in positions:
            try:
                item_data = await self._value_position(position, as_of)
                items_data.append(item_data)
                total_market_value += item_data.get("market_value") or Decimal("0")
                total_dv01 += item_data.get("dv01") or Decimal("0")
                successful += 1
            except Exception as e:
                errors.append(f"{position.isin}: {e!s}")

        # Create report items
        for item_data in items_data:
            item = ReportItem(report_id=report.id, **item_data)
            self.session.add(item)

        # Update report status
        report.status = ReportStatus.COMPLETED
        report.payload = {
            "total_market_value": str(total_market_value),
            "total_dv01": str(total_dv01),
            "position_count": len(positions),
            "successful": successful,
            "failed": len(errors),
            "errors": errors,
        }

        await self.session.commit()

        return EODResult(
            report_id=report.id,
            portfolio_id=portfolio_id,
            as_of=as_of,
            status="completed",
            total_market_value=total_market_value.quantize(Decimal("0.01")),
            total_dv01=total_dv01.quantize(Decimal("0.0001")),
            position_count=len(positions),
            successful=successful,
            failed=len(errors),
            errors=errors,
        )

    async def run_scenario_analysis(
        self,
        portfolio_id: str,
        as_of: date,
        shift_type: Literal["parallel", "twist", "butterfly", "custom"] = "parallel",
        magnitude_bp: int = 100,
        position_date: date | None = None,
        custom_shifts: dict | None = None,
    ) -> ScenarioResult:
        """Run scenario analysis on a portfolio.

        Args:
            portfolio_id: Portfolio identifier
            as_of: Valuation date
            shift_type: Type of shift (parallel, twist, butterfly, custom)
            magnitude_bp: Shift magnitude in basis points
            position_date: Position snapshot date
            custom_shifts: Custom term-specific shifts

        Returns:
            ScenarioResult with P&L summary
        """
        position_date = position_date or as_of
        scenario_name = f"{shift_type} {magnitude_bp:+d}bp"

        # Create scenario shift
        term_structure = None
        if custom_shifts:
            term_structure = {Decimal(k): v for k, v in custom_shifts.items()}

        shift = ScenarioShift(
            name=scenario_name,
            shift_type=shift_type,
            magnitude=Decimal(magnitude_bp),
            term_structure=term_structure,
        )

        # Create report
        report = await self.report_repo.create(
            portfolio_id=portfolio_id,
            as_of=as_of,
            type=ReportType.SCENARIO,
            status=ReportStatus.RUNNING,
            payload={
                "scenario": scenario_name,
                "shift_type": shift_type,
                "magnitude_bp": magnitude_bp,
            },
        )

        # Get positions
        positions = await self.position_repo.get_active_positions(portfolio_id, position_date)

        if not positions:
            report.status = ReportStatus.COMPLETED
            await self.session.commit()
            return ScenarioResult(
                report_id=report.id,
                portfolio_id=portfolio_id,
                as_of=as_of,
                scenario_name=scenario_name,
                shift_type=shift_type,
                magnitude_bp=magnitude_bp,
                base_value=Decimal("0"),
                scenario_value=Decimal("0"),
                total_pnl=Decimal("0"),
                pnl_percent=Decimal("0"),
                position_count=0,
            )

        # Calculate scenario P&L
        total_base_value = Decimal("0")
        total_pnl = Decimal("0")

        for position in positions:
            try:
                base_value, pnl = await self._calculate_position_scenario(position, as_of, shift)
                total_base_value += base_value
                total_pnl += pnl
            except Exception:
                continue

        scenario_value = total_base_value + total_pnl
        pnl_percent = (
            (total_pnl / total_base_value * Decimal("100")) if total_base_value else Decimal("0")
        )

        # Update report
        report.status = ReportStatus.COMPLETED
        report.payload = {
            "scenario": scenario_name,
            "shift_type": shift_type,
            "magnitude_bp": magnitude_bp,
            "base_value": str(total_base_value.quantize(Decimal("0.01"))),
            "scenario_value": str(scenario_value.quantize(Decimal("0.01"))),
            "total_pnl": str(total_pnl.quantize(Decimal("0.01"))),
            "pnl_percent": str(pnl_percent.quantize(Decimal("0.01"))),
            "position_count": len(positions),
        }

        await self.session.commit()

        return ScenarioResult(
            report_id=report.id,
            portfolio_id=portfolio_id,
            as_of=as_of,
            scenario_name=scenario_name,
            shift_type=shift_type,
            magnitude_bp=magnitude_bp,
            base_value=total_base_value.quantize(Decimal("0.01")),
            scenario_value=scenario_value.quantize(Decimal("0.01")),
            total_pnl=total_pnl.quantize(Decimal("0.01")),
            pnl_percent=pnl_percent.quantize(Decimal("0.01")),
            position_count=len(positions),
        )

    async def run_shift_ladder(
        self,
        portfolio_id: str,
        as_of: date,
        shifts_bp: list[int] | None = None,
        position_date: date | None = None,
    ) -> dict:
        """Run shift ladder analysis on a portfolio.

        Args:
            portfolio_id: Portfolio identifier
            as_of: Valuation date
            shifts_bp: List of shifts in basis points
            position_date: Position snapshot date

        Returns:
            Dictionary with shift ladder results
        """
        shifts_bp = shifts_bp or [-100, -50, -25, -10, 10, 25, 50, 100]
        position_date = position_date or as_of

        results = {}
        for shift_bp in shifts_bp:
            scenario = await self.run_scenario_analysis(
                portfolio_id=portfolio_id,
                as_of=as_of,
                shift_type="parallel",
                magnitude_bp=shift_bp,
                position_date=position_date,
            )
            results[shift_bp] = {
                "pnl": str(scenario.total_pnl),
                "pnl_percent": str(scenario.pnl_percent),
            }

        return {
            "portfolio_id": portfolio_id,
            "as_of": as_of.isoformat(),
            "ladder": results,
        }

    async def _value_position(self, position: Position, as_of: date) -> dict:
        """Value a single position.

        Args:
            position: Position to value
            as_of: Valuation date

        Returns:
            Dictionary with position valuation data
        """
        instrument = position.instrument
        if not instrument:
            instrument = await self.instrument_repo.get_by_isin(
                position.isin, tenant_id=position.tenant_id
            )
            if not instrument:
                raise ValueError(f"Instrument {position.isin} not found")

        # Get curve
        curve = await self._get_curve_for_instrument(instrument.currency)

        # Price
        pricing_result = self.pricing_engine.price_bond(instrument, curve, as_of)

        # Calculate market value
        market_value = (
            pricing_result.dirty_price * position.quantity * instrument.face_value / Decimal("100")
        )

        # Calculate risk measures (DV01, duration, convexity, spread_dv01)
        risk_measures = self.risk_engine.calculate_risk_measures(
            instrument, curve, as_of, position.quantity
        )

        return {
            "isin": position.isin,
            "quantity": position.quantity,
            "clean_price": pricing_result.clean_price,
            "dirty_price": pricing_result.dirty_price,
            "accrued_interest": pricing_result.accrued_interest,
            "market_value": market_value.quantize(Decimal("0.01")),
            "dv01": risk_measures.dv01,
            "duration": risk_measures.duration,
            "convexity": risk_measures.convexity,
            "spread_dv01": risk_measures.spread_dv01,
        }

    async def _calculate_position_scenario(
        self,
        position: Position,
        as_of: date,
        shift: ScenarioShift,
    ) -> tuple[Decimal, Decimal]:
        """Calculate scenario P&L for a position.

        Args:
            position: Position to analyze
            as_of: Valuation date
            shift: Scenario shift

        Returns:
            Tuple of (base_value, pnl)
        """
        instrument = position.instrument
        if not instrument:
            instrument = await self.instrument_repo.get_by_isin(
                position.isin, tenant_id=position.tenant_id
            )
            if not instrument:
                raise ValueError(f"Instrument {position.isin} not found")

        curve = await self._get_curve_for_instrument(instrument.currency)

        # Base value
        base_result = self.pricing_engine.price_bond(instrument, curve, as_of)
        base_value = (
            base_result.dirty_price * position.quantity * instrument.face_value / Decimal("100")
        )

        # Scenario P&L
        pnl = self.risk_engine.run_scenario(instrument, curve, shift, as_of, position.quantity)

        return base_value, pnl

    async def _get_curve_for_instrument(self, currency: str) -> YieldCurve:
        """Get yield curve for an instrument's currency.

        Args:
            currency: Currency code

        Returns:
            YieldCurve for pricing

        Raises:
            ValueError: If no curve found
        """
        db_curve = await self.curve_repo.get_latest_curve(currency)
        if not db_curve:
            raise ValueError(f"No curve found for currency {currency}")

        return db_curve.to_domain()

    def _build_eod_result_from_report(self, report: Report) -> EODResult:
        """Build EODResult from existing report.

        Args:
            report: Existing report

        Returns:
            EODResult
        """
        payload = report.payload or {}
        return EODResult(
            report_id=report.id,
            portfolio_id=report.portfolio_id,
            as_of=report.as_of,
            status=report.status.value,
            total_market_value=Decimal(payload.get("total_market_value", "0")),
            total_dv01=Decimal(payload.get("total_dv01", "0")),
            position_count=payload.get("position_count", 0),
            successful=payload.get("successful", 0),
            failed=payload.get("failed", 0),
            errors=payload.get("errors", []),
        )
