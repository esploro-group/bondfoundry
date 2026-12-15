"""Trade API router."""

import csv
import io
import logging
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from ...auth import ActorDep
from ...config import get_settings
from ...schemas import (
    BulkTradeResponse,
    BulkTradeUpload,
    CSVTradeRow,
    ErrorResponse,
    PaginatedResponse,
    PaginationParams,
    TradeCreate,
    TradeFilter,
    TradeResponse,
)
from ..dependencies import (
    InstrumentRepositoryDep,
    PositionRepositoryDep,
    TradeRepositoryDep,
)

logger = logging.getLogger(__name__)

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
    description="Create a new trade and trigger position update",
)
async def create_trade(
    trade_data: TradeCreate,
    trade_repository: TradeRepositoryDep,
    actor: ActorDep,
    instrument_repository: InstrumentRepositoryDep,
    position_repository: PositionRepositoryDep,
) -> TradeResponse:
    """Create a new trade."""

    # Validate instrument exists
    instrument = await instrument_repository.get_by_isin(trade_data.isin, tenant_id=actor.tenant_id)
    if not instrument:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Instrument with ISIN {trade_data.isin} not found",
        )

    try:
        # Create trade
        trade = await trade_repository.create(**trade_data.model_dump())

        # Trigger position update (simplified - would normally be async job)
        await _update_position_for_trade(trade, position_repository, trade_repository)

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
    description="Upload multiple trades at once",
)
async def bulk_upload_trades(
    upload_data: BulkTradeUpload,
    trade_repository: TradeRepositoryDep,
    actor: ActorDep,
    instrument_repository: InstrumentRepositoryDep,
    position_repository: PositionRepositoryDep,
) -> BulkTradeResponse:
    """Bulk upload trades."""

    created_count = 0
    errors: list[str] = []

    for i, trade_data in enumerate(upload_data.trades):
        try:
            # Validate instrument exists
            instrument = await instrument_repository.get_by_isin(
                trade_data.isin, tenant_id=actor.tenant_id
            )
            if not instrument:
                errors.append(f"Row {i + 1}: Instrument {trade_data.isin} not found")
                continue

            # Create trade
            trade = await trade_repository.create(**trade_data.model_dump())
            created_count += 1

            # Update position (simplified)
            await _update_position_for_trade(trade, position_repository, trade_repository)

        except Exception as e:
            errors.append(f"Row {i + 1}: {e!s}")

    return BulkTradeResponse(created=created_count, errors=errors, total=len(upload_data.trades))


@router.post(
    "/upload-csv",
    response_model=BulkTradeResponse,
    summary="Upload trades from CSV",
    description="Upload trades from a CSV file",
)
async def upload_trades_csv(
    file: UploadFile = File(...),
    trade_repository: TradeRepositoryDep = ...,  # type: ignore[assignment]
    actor: ActorDep = ...,  # type: ignore[assignment]
    instrument_repository: InstrumentRepositoryDep = ...,  # type: ignore[assignment]
    position_repository: PositionRepositoryDep = ...,  # type: ignore[assignment]
) -> BulkTradeResponse:
    """Upload trades from CSV file.

    Security validations:
    - File size limit (configurable, default 10MB)
    - Row count limit (configurable, default 10000)
    - UTF-8 encoding required
    - CSV extension required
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

        # Use bulk upload logic
        upload_data = BulkTradeUpload(trades=trades)
        return await bulk_upload_trades(
            upload_data, trade_repository, actor, instrument_repository, position_repository
        )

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


async def _update_position_for_trade(
    trade: Any,
    position_repository: Any,
    trade_repository: Any,
) -> None:
    """Update position after trade creation (simplified version)."""

    # Get all trades for this portfolio/ISIN up to trade date
    trades = await trade_repository.get_for_position_calculation(
        trade.portfolio_id, trade.isin, trade.trade_date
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
        quantity=net_quantity,
        cost_basis=cost_basis,
    )
