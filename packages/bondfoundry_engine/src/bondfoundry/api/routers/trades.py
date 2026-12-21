"""Trade API router."""

import csv
import io
import logging
import uuid
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any

from bondfoundry_policy import PolicyConfig, load_policy_config
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...auth import ActorDep, AuthenticatedActor
from ...config import get_settings
from ...mcp_server.gate import GateOutcome, PolicyViolation, ToolAuditScope, enforce_as
from ...models import Portfolio
from ...schemas import (
    BulkTradeHeld,
    BulkTradeResponse,
    BulkTradeUpload,
    CSVTradeRow,
    ErrorResponse,
    PaginatedResponse,
    PaginationParams,
    TradeCreate,
    TradeFilter,
    TradeHeldResponse,
    TradeResponse,
)
from ..dependencies import (
    InstrumentRepositoryDep,
    PositionRepositoryDep,
    TradeRepositoryDep,
)

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_policy_config() -> PolicyConfig:
    """The policy file the MCP server also loads (``BONDFOUNDRY_POLICY_FILE``)."""
    return load_policy_config(get_settings().policy_file)


PolicyConfigDep = Annotated[PolicyConfig, Depends(get_policy_config)]

router = APIRouter(
    prefix="/trades",
    tags=["trades"],
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


@router.get(
    "/",
    response_model=PaginatedResponse[TradeResponse],
    summary="List trades",
    description="Get a paginated list of trades with optional filtering",
)
async def list_trades(
    repository: TradeRepositoryDep,
    actor: ActorDep,
    pagination: PaginationParams = Depends(),
    filters: TradeFilter = Depends(),
) -> PaginatedResponse[TradeResponse]:
    """List trades with pagination and filtering."""

    # Apply filters
    if filters.portfolio_id:
        trades = await repository.get_by_portfolio(
            filters.portfolio_id,
            limit=pagination.limit,
            offset=pagination.offset,
            tenant_id=actor.tenant_id,
        )
    elif filters.isin:
        trades = await repository.get_by_isin(
            filters.isin,
            limit=pagination.limit,
            offset=pagination.offset,
            tenant_id=actor.tenant_id,
        )
    elif filters.trade_date_from and filters.trade_date_to:
        trades = await repository.get_by_date_range(
            filters.trade_date_from,
            filters.trade_date_to,
            portfolio_id=filters.portfolio_id,
            tenant_id=actor.tenant_id,
            limit=pagination.limit,
        )
    else:
        trades = await repository.list_for_tenant(
            tenant_id=actor.tenant_id, limit=pagination.limit, offset=pagination.offset
        )

    total = len(trades)  # Simplified - in production would use proper count

    return PaginatedResponse(
        items=[TradeResponse.model_validate(trade) for trade in trades],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{trade_id}",
    response_model=TradeResponse,
    summary="Get trade by ID",
    description="Retrieve a specific trade by its ID",
)
async def get_trade(
    trade_id: int,
    repository: TradeRepositoryDep,
    actor: ActorDep,
) -> TradeResponse:
    """Get a single trade by ID."""

    trade = await repository.get_for_tenant(trade_id, tenant_id=actor.tenant_id)
    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Trade with ID {trade_id} not found"
        )

    return TradeResponse.model_validate(trade)


@router.post(
    "/",
    response_model=TradeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create trade",
    description=(
        "Run the trade through the policy gate, then book it and update the position. "
        "A trade the gate holds for human approval returns 202 and is not booked; a "
        "trade the gate denies returns 403 with the policy clause."
    ),
    responses={
        202: {"model": TradeHeldResponse, "description": "Held for human approval"},
        403: {"description": "Denied by the policy gate"},
    },
)
async def create_trade(
    trade_data: TradeCreate,
    trade_repository: TradeRepositoryDep,
    actor: ActorDep,
    instrument_repository: InstrumentRepositoryDep,
    position_repository: PositionRepositoryDep,
    config: PolicyConfigDep,
) -> TradeResponse | JSONResponse:
    """Create a new trade."""

    # Validate instrument exists
    instrument = await instrument_repository.get_by_isin(trade_data.isin, tenant_id=actor.tenant_id)
    if not instrument:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Instrument with ISIN {trade_data.isin} not found",
        )

    owning_tenant_id = await _get_portfolio_tenant_for_actor(
        trade_repository.session, trade_data.portfolio_id, actor_tenant_id=actor.tenant_id
    )
    if owning_tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Portfolio {trade_data.portfolio_id} not found",
        )

    session = trade_repository.session
    try:
        outcome = await gate_trade(
            session, actor=actor, tool="create_trade", trade=trade_data, config=config
        )
    except PolicyViolation as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.envelope) from exc

    if outcome.envelope is not None:
        held = _held(outcome)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED, content=held.model_dump(mode="json")
        )

    notional = trade_notional(trade_data)
    try:
        async with ToolAuditScope(
            session,
            outcome=outcome,
            tool="create_trade",
            portfolio_id=trade_data.portfolio_id,
            notional_usd=notional,
        ) as scope:
            trade = await _book(
                trade_data,
                trade_repository,
                position_repository,
                tenant_id=owning_tenant_id,
            )
            scope.set_result(_booked_result(trade, notional))
        await session.commit()
        return TradeResponse.model_validate(trade)

    except Exception as e:
        settings = get_settings()
        logger.error(f"Trade creation failed: {e}")
        error_detail = (
            "Failed to create trade" if settings.is_production else f"Failed to create trade: {e!s}"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=error_detail
        ) from e


@router.post(
    "/bulk",
    response_model=BulkTradeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Bulk upload trades",
    description=(
        "Upload multiple trades at once. Every row goes through the policy gate on its "
        "own and counts toward the session-aggregate materiality ledger, so splitting an "
        "order into small rows does not avoid approval. Held rows are listed in ``held`` "
        "and the response is 202 when any row was held."
    ),
    responses={202: {"model": BulkTradeResponse, "description": "Some rows held for approval"}},
)
async def bulk_upload_trades(
    upload_data: BulkTradeUpload,
    response: Response,
    trade_repository: TradeRepositoryDep,
    actor: ActorDep,
    instrument_repository: InstrumentRepositoryDep,
    position_repository: PositionRepositoryDep,
    config: PolicyConfigDep,
) -> BulkTradeResponse:
    """Bulk upload trades."""
    result = await _book_rows(
        upload_data.trades,
        trade_repository=trade_repository,
        actor=actor,
        instrument_repository=instrument_repository,
        position_repository=position_repository,
        config=config,
    )
    if result.held:
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post(
    "/upload-csv",
    response_model=BulkTradeResponse,
    summary="Upload trades from CSV",
    description=(
        "Upload trades from a CSV file. Rows are gated one by one, as for /trades/bulk; "
        "an optional ``rationale`` column is recorded on each row's audit entry."
    ),
    responses={202: {"model": BulkTradeResponse, "description": "Some rows held for approval"}},
)
async def upload_trades_csv(
    response: Response,
    file: UploadFile = File(...),
    trade_repository: TradeRepositoryDep = ...,  # type: ignore[assignment]
    actor: ActorDep = ...,  # type: ignore[assignment]
    instrument_repository: InstrumentRepositoryDep = ...,  # type: ignore[assignment]
    position_repository: PositionRepositoryDep = ...,  # type: ignore[assignment]
    config: PolicyConfigDep = ...,  # type: ignore[assignment]
) -> BulkTradeResponse:
    """Upload trades from CSV file.

    Security validations:
    - File size limit (configurable, default 10MB)
    - Row count limit (configurable, default 10000)
    - UTF-8 encoding required
    - CSV extension required
    - Every row through the policy gate (see ``bulk_upload_trades``)
    """
    settings = get_settings()

    # Validate file extension
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="File must be a CSV file"
        )

    # Validate content type if provided
    if file.content_type and file.content_type not in ["text/csv", "application/csv", "text/plain"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid content type. Expected CSV file.",
        )

    try:
        # Read with size limit
        max_size = settings.max_upload_size_mb * 1024 * 1024
        content = await file.read()

        if len(content) > max_size:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File too large. Maximum size is {settings.max_upload_size_mb}MB",
            )

        csv_content = content.decode("utf-8")

        # Parse CSV with row limit
        reader = csv.DictReader(io.StringIO(csv_content))
        trades = []
        max_rows = settings.max_csv_rows

        for row_num, row in enumerate(reader, 1):
            if row_num > max_rows:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Too many rows. Maximum is {max_rows} rows per upload.",
                )

            try:
                csv_row = CSVTradeRow(**row)
                trade_data = csv_row.to_trade_create()
                trades.append(trade_data)
            except Exception as e:
                # Log full error server-side
                logger.warning(f"CSV parse error at row {row_num}: {e}")
                error_detail = (
                    f"Error parsing row {row_num}"
                    if settings.is_production
                    else f"Error parsing row {row_num}: {e!s}"
                )
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=error_detail
                ) from e

        upload_data = BulkTradeUpload(trades=trades)
        result = await _book_rows(
            upload_data.trades,
            trade_repository=trade_repository,
            actor=actor,
            instrument_repository=instrument_repository,
            position_repository=position_repository,
            config=config,
        )
        if result.held:
            response.status_code = status.HTTP_202_ACCEPTED
        return result

    except UnicodeDecodeError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="File must be UTF-8 encoded"
        ) from e
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"CSV processing error: {e}")
        error_detail = (
            "Failed to process CSV file"
            if settings.is_production
            else f"Failed to process CSV file: {e!s}"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=error_detail
        ) from e


@router.get(
    "/portfolio/{portfolio_id}",
    response_model=list[TradeResponse],
    summary="Get trades by portfolio",
    description="Get all trades for a specific portfolio",
)
async def get_portfolio_trades(
    portfolio_id: str,
    repository: TradeRepositoryDep,
    actor: ActorDep,
    limit: int = Query(default=1000, ge=1, le=10000),
) -> list[TradeResponse]:
    """Get trades for a portfolio."""

    trades = await repository.get_by_portfolio(portfolio_id, limit=limit, tenant_id=actor.tenant_id)
    return [TradeResponse.model_validate(trade) for trade in trades]


async def _get_portfolio_tenant_for_actor(
    session: AsyncSession,
    portfolio_id: str,
    *,
    actor_tenant_id: str,
) -> str | None:
    """Return the portfolio's owning ``tenant_id`` when visible to ``actor_tenant_id``."""
    result = await session.execute(
        select(Portfolio.tenant_id).where(
            Portfolio.id == portfolio_id,
            Portfolio.tenant_id == actor_tenant_id,
        )
    )
    return result.scalar_one_or_none()


async def _update_position_for_trade(
    trade: Any,
    position_repository: Any,
    trade_repository: Any,
    *,
    tenant_id: str,
) -> None:
    """Update position after trade creation (simplified version)."""

    # Get all trades for this portfolio/ISIN up to trade date
    trades = await trade_repository.get_for_position_calculation(
        trade.portfolio_id, trade.isin, trade.trade_date, tenant_id=tenant_id
    )

    # Calculate net position
    net_quantity = sum(t.signed_quantity for t in trades)

    # Calculate weighted average cost (simplified)
    if net_quantity != 0:
        total_cost = sum(abs(t.signed_quantity) * t.price for t in trades if t.side.value == "BUY")
        buy_quantity = sum(t.quantity for t in trades if t.side.value == "BUY")
        cost_basis = total_cost / buy_quantity if buy_quantity > 0 else None
    else:
        cost_basis = None

    # Upsert position
    await position_repository.upsert_position(
        portfolio_id=trade.portfolio_id,
        isin=trade.isin,
        as_of=trade.trade_date,
        tenant_id=tenant_id,
        quantity=net_quantity,
        cost_basis=cost_basis,
    )


def trade_notional(trade: TradeCreate) -> Decimal:
    """Notional the gate sees: quantity x clean price / 100, as the MCP tools compute it."""
    return trade.quantity * trade.price / Decimal("100")


async def gate_trade(
    session: AsyncSession,
    *,
    actor: AuthenticatedActor,
    tool: str,
    trade: TradeCreate,
    config: PolicyConfig,
    row: int | None = None,
) -> GateOutcome:
    """Run one trade through the policy gate the MCP tools use.

    Writes the gate's audit row (``TOOL_INVOKE``, ``APPROVAL_REQUESTED`` or
    ``POLICY_VIOLATION``), contributes the notional to the session-aggregate
    ledger and raises :class:`PolicyViolation` on Deny.
    """
    payload: dict[str, Any] = {
        "channel": "rest",
        "isin": trade.isin,
        "side": trade.side.value,
        "qty": str(trade.quantity),
        "price": str(trade.price),
    }
    if row is not None:
        payload["row"] = row
    try:
        return await enforce_as(
            session,
            actor_id=actor.id,
            tenant_id=actor.tenant_id,
            tool=tool,
            config=config,
            portfolio_id=trade.portfolio_id,
            notional_usd=trade_notional(trade),
            rationale=trade.rationale,
            request_payload=payload,
            approval_id=uuid.uuid4().hex,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


def _held(outcome: GateOutcome) -> TradeHeldResponse:
    envelope = outcome.envelope or {}
    violation = envelope.get("policy_violation", {})
    return TradeHeldResponse(
        approval_id=str(envelope.get("approval_id", "")),
        reason=str(violation.get("reason", "")),
        rule_text=str(violation.get("rule_text", "")),
        rule_source=str(violation.get("rule_source", "")),
        envelope=envelope,
    )


def _denied_message(row: int, exc: PolicyViolation) -> str:
    violation = exc.envelope.get("policy_violation", {})
    reason = violation.get("reason", "DENY")
    return f"Row {row}: denied by policy ({reason}): {violation.get('rule_text', '')}".rstrip()


def _booked_result(trade: Any, notional: Decimal) -> dict[str, Any]:
    return {
        "id": trade.id,
        "isin": trade.isin,
        "portfolio_id": trade.portfolio_id,
        "notional_usd": str(notional),
        "channel": "rest",
    }


async def _book(
    trade_data: TradeCreate,
    trade_repository: Any,
    position_repository: Any,
    *,
    tenant_id: str,
) -> Any:
    """Insert the trade and update its position. Call only after the gate allowed it."""
    trade = await trade_repository.create(
        tenant_id=tenant_id, **trade_data.model_dump(exclude={"rationale"})
    )
    await _update_position_for_trade(
        trade, position_repository, trade_repository, tenant_id=tenant_id
    )
    return trade


async def _book_rows(
    trades: list[TradeCreate],
    *,
    trade_repository: Any,
    actor: AuthenticatedActor,
    instrument_repository: Any,
    position_repository: Any,
    config: PolicyConfig,
) -> BulkTradeResponse:
    """Gate and book bulk or CSV rows one at a time.

    Each row is a separate ``upload_trades_csv`` gate call, so each row gets its
    own audit row and adds to the actor's running total in the aggregate
    ledger: once the window total crosses materiality, later rows are held
    (agents) or need a rationale (humans) even when every row is small.
    """
    session = trade_repository.session
    created_count = 0
    errors: list[str] = []
    held: list[BulkTradeHeld] = []

    for i, trade_data in enumerate(trades):
        row = i + 1
        try:
            instrument = await instrument_repository.get_by_isin(
                trade_data.isin, tenant_id=actor.tenant_id
            )
            if not instrument:
                errors.append(f"Row {row}: Instrument {trade_data.isin} not found")
                continue

            owning_tenant_id = await _get_portfolio_tenant_for_actor(
                session, trade_data.portfolio_id, actor_tenant_id=actor.tenant_id
            )
            if owning_tenant_id is None:
                errors.append(f"Row {row}: Portfolio {trade_data.portfolio_id} not found")
                continue

            try:
                outcome = await gate_trade(
                    session,
                    actor=actor,
                    tool="upload_trades_csv",
                    trade=trade_data,
                    config=config,
                    row=row,
                )
            except PolicyViolation as exc:
                errors.append(_denied_message(row, exc))
                continue

            if outcome.envelope is not None:
                held.append(BulkTradeHeld(row=row, **_held(outcome).model_dump()))
                continue

            notional = trade_notional(trade_data)
            async with ToolAuditScope(
                session,
                outcome=outcome,
                tool="upload_trades_csv",
                portfolio_id=trade_data.portfolio_id,
                notional_usd=notional,
            ) as scope:
                trade = await _book(
                    trade_data,
                    trade_repository,
                    position_repository,
                    tenant_id=owning_tenant_id,
                )
                scope.set_result(_booked_result(trade, notional))
            await session.commit()
            created_count += 1

        except HTTPException as e:
            errors.append(f"Row {row}: {e.detail}")
        except Exception as e:
            errors.append(f"Row {row}: {e!s}")

    return BulkTradeResponse(created=created_count, errors=errors, total=len(trades), held=held)
