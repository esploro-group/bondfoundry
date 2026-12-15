"""Instrument API router."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ...auth import ActorDep
from ...schemas import (
    BulkInstrumentResponse,
    BulkInstrumentUpload,
    ErrorResponse,
    InstrumentCreate,
    InstrumentResponse,
    InstrumentSearch,
    InstrumentUpdate,
    PaginatedResponse,
    PaginationParams,
)
from ..dependencies import InstrumentRepositoryDep

router = APIRouter(
    prefix="/instruments",
    tags=["instruments"],
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


@router.get(
    "/",
    response_model=PaginatedResponse[InstrumentResponse],
    summary="List instruments",
    description="Get a paginated list of all instruments with optional filtering",
)
async def list_instruments(
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
    pagination: PaginationParams = Depends(),
    search: InstrumentSearch = Depends(),
) -> PaginatedResponse[InstrumentResponse]:
    """List instruments with pagination and filtering."""

    # Apply filters if provided
    if search.query:
        instruments = await repository.search(
            search.query, tenant_id=actor.tenant_id, limit=pagination.limit
        )
        total = len(instruments)  # Simplified - in production would use count query
    elif search.currency:
        instruments = await repository.get_by_currency(
            search.currency, tenant_id=actor.tenant_id, limit=pagination.limit
        )
        total = len(instruments)
    elif search.issuer:
        instruments = await repository.get_by_issuer(
            search.issuer, tenant_id=actor.tenant_id, limit=pagination.limit
        )
        total = len(instruments)
    else:
        instruments = await repository.list_all(
            tenant_id=actor.tenant_id, limit=pagination.limit, offset=pagination.offset
        )
        total = await repository.count_scoped(tenant_id=actor.tenant_id)

    return PaginatedResponse(
        items=[InstrumentResponse.model_validate(instrument) for instrument in instruments],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{isin}",
    response_model=InstrumentResponse,
    summary="Get instrument by ISIN",
    description="Retrieve a specific instrument by its ISIN identifier",
)
async def get_instrument(
    isin: str,
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
) -> InstrumentResponse:
    """Get a single instrument by ISIN."""

    instrument = await repository.get_by_isin(isin, tenant_id=actor.tenant_id)
    if not instrument:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Instrument with ISIN {isin} not found"
        )

    return InstrumentResponse.model_validate(instrument)


@router.post(
    "/",
    response_model=InstrumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create instrument",
    description="Create a new instrument",
)
async def create_instrument(
    instrument_data: InstrumentCreate,
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
) -> InstrumentResponse:
    """Create a new instrument."""

    # Check if instrument already exists
    existing = await repository.get_by_isin(instrument_data.isin, tenant_id=actor.tenant_id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Instrument with ISIN {instrument_data.isin} already exists",
        )

    try:
        instrument = await repository.create(**instrument_data.model_dump())
        return InstrumentResponse.model_validate(instrument)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to create instrument: {e!s}",
        ) from e


@router.put(
    "/{isin}",
    response_model=InstrumentResponse,
    summary="Update instrument",
    description="Update an existing instrument",
)
async def update_instrument(
    isin: str,
    instrument_data: InstrumentUpdate,
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
) -> InstrumentResponse:
    """Update an existing instrument."""

    # Check if instrument exists
    existing = await repository.get_by_isin(isin, tenant_id=actor.tenant_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Instrument with ISIN {isin} not found"
        )

    # Update only non-null fields
    update_data = instrument_data.model_dump(exclude_unset=True, exclude_none=True)

    try:
        updated_instrument = await repository.update_scoped(
            existing.id, tenant_id=actor.tenant_id, **update_data
        )
        return InstrumentResponse.model_validate(updated_instrument)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to update instrument: {e!s}",
        ) from e


@router.delete(
    "/{isin}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete instrument",
    description="Delete an instrument by ISIN",
)
async def delete_instrument(
    isin: str,
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
) -> None:
    """Delete an instrument."""

    # Check if instrument exists
    existing = await repository.get_by_isin(isin, tenant_id=actor.tenant_id)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Instrument with ISIN {isin} not found"
        )

    try:
        await repository.delete_scoped(existing.id, tenant_id=actor.tenant_id)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to delete instrument: {e!s}",
        ) from e


@router.post(
    "/bulk",
    response_model=BulkInstrumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Bulk upload instruments",
    description="Upload multiple instruments at once",
)
async def bulk_upload_instruments(
    upload_data: BulkInstrumentUpload,
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
) -> BulkInstrumentResponse:
    """Bulk upload instruments."""

    created_count = 0
    updated_count = 0
    errors: list[str] = []

    for i, instrument_data in enumerate(upload_data.instruments):
        try:
            existing = await repository.get_by_isin(instrument_data.isin, tenant_id=actor.tenant_id)
            if existing:
                if upload_data.overwrite_existing:
                    # Update existing
                    await repository.update_scoped(
                        existing.id, tenant_id=actor.tenant_id, **instrument_data.model_dump()
                    )
                    updated_count += 1
                else:
                    errors.append(f"Row {i + 1}: Instrument {instrument_data.isin} already exists")
            else:
                # Create new
                await repository.create(**instrument_data.model_dump())
                created_count += 1

        except Exception as e:
            errors.append(f"Row {i + 1}: {e!s}")

    return BulkInstrumentResponse(
        created=created_count,
        updated=updated_count,
        errors=errors,
        total=len(upload_data.instruments),
    )


@router.get(
    "/search/{query}",
    response_model=list[InstrumentResponse],
    summary="Search instruments",
    description="Search instruments by ISIN or issuer name",
)
async def search_instruments(
    query: str,
    repository: InstrumentRepositoryDep,
    actor: ActorDep,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[InstrumentResponse]:
    """Search instruments by query string."""

    instruments = await repository.search(query, tenant_id=actor.tenant_id, limit=limit)
    return [InstrumentResponse.model_validate(instrument) for instrument in instruments]
