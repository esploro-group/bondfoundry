"""Instrument API schemas."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..models.instrument import (
    CouponFrequency,
    DayCountConvention,
    InflationIndex,
    InstrumentType,
    ReferenceRate,
)


class InstrumentBase(BaseModel):
    """Base instrument fields."""

    issuer: str = Field(min_length=1, max_length=255, description="Bond issuer name")
    currency: str = Field(min_length=3, max_length=3, description="ISO currency code")
    instrument_type: InstrumentType = Field(
        default=InstrumentType.FIXED,
        description="Instrument type (fixed, floating, zero_coupon, inflation_linked)",
    )
    coupon: Decimal = Field(ge=0, le=100, description="Annual coupon rate as percentage")
    frequency: CouponFrequency = Field(description="Coupon payment frequency")
    day_count: DayCountConvention = Field(description="Day count convention")
    issue_date: date = Field(description="Bond issue date")
    maturity_date: date = Field(description="Bond maturity date")
    face_value: Decimal = Field(default=Decimal("100"), ge=0, description="Face value per bond")
    calendar: str | None = Field(default=None, max_length=50, description="Holiday calendar")
    # Floating rate note fields
    reference_rate: ReferenceRate | None = Field(
        default=None, description="Reference rate for FRNs (SOFR, EURIBOR, etc.)"
    )
    spread_bps: Decimal | None = Field(
        default=None, ge=-1000, le=5000, description="Spread over reference rate in basis points"
    )
    # Inflation-linked bond fields
    inflation_index: InflationIndex | None = Field(
        default=None, description="Inflation index for inflation-linked bonds (CPI-U, HICP, etc.)"
    )
    base_cpi: Decimal | None = Field(
        default=None, ge=0, description="Base CPI at issuance for index ratio calculation"
    )
    index_lag_months: int | None = Field(
        default=None, ge=0, le=12, description="Lag in months for inflation index"
    )
    deflation_floor: bool = Field(
        default=True, description="If true, principal cannot fall below face value"
    )


class InstrumentCreate(InstrumentBase):
    """Schema for creating a new instrument."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "isin": "US912828XG55",
                "issuer": "US Treasury",
                "currency": "USD",
                "coupon": 2.5,
                "frequency": "semiannual",
                "day_count": "ACT/ACT",
                "issue_date": "2022-01-15",
                "maturity_date": "2025-01-15",
                "face_value": 100,
                "calendar": "US",
            }
        }
    )

    isin: str = Field(min_length=12, max_length=12, description="ISIN identifier")


class InstrumentUpdate(BaseModel):
    """Schema for updating an instrument (all fields optional)."""

    issuer: str | None = Field(default=None, min_length=1, max_length=255)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    instrument_type: InstrumentType | None = None
    coupon: Decimal | None = Field(default=None, ge=0, le=100)
    frequency: CouponFrequency | None = None
    day_count: DayCountConvention | None = None
    issue_date: date | None = None
    maturity_date: date | None = None
    face_value: Decimal | None = Field(default=None, ge=0)
    calendar: str | None = Field(default=None, max_length=50)
    reference_rate: ReferenceRate | None = None
    spread_bps: Decimal | None = Field(default=None, ge=-1000, le=5000)
    inflation_index: InflationIndex | None = None
    base_cpi: Decimal | None = Field(default=None, ge=0)
    index_lag_months: int | None = Field(default=None, ge=0, le=12)
    deflation_floor: bool | None = None


class InstrumentResponse(InstrumentBase):
    """Schema for instrument response."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "isin": "US912828XG55",
                "issuer": "US Treasury",
                "currency": "USD",
                "coupon": 2.5,
                "frequency": "semiannual",
                "day_count": "ACT/ACT",
                "issue_date": "2022-01-15",
                "maturity_date": "2025-01-15",
                "face_value": 100,
                "calendar": "US",
                "created_at": "2024-01-15",
                "updated_at": "2024-01-15",
            }
        },
    )

    id: int = Field(description="Internal ID")
    isin: str = Field(description="ISIN identifier")
    created_at: date = Field(description="Creation timestamp")
    updated_at: date = Field(description="Last update timestamp")

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def timestamp_to_date(cls, value: object) -> object:
        """Keep the date-only API representation of ORM timestamps."""
        return value.date() if isinstance(value, datetime) else value


class InstrumentSearch(BaseModel):
    """Schema for instrument search parameters."""

    query: str | None = Field(
        default=None, min_length=1, max_length=100, description="Search term for ISIN or issuer"
    )
    currency: str | None = Field(
        default=None, min_length=3, max_length=3, description="Filter by currency"
    )
    issuer: str | None = Field(
        default=None, min_length=1, max_length=255, description="Filter by issuer"
    )
    maturity_from: date | None = Field(default=None, description="Minimum maturity date")
    maturity_to: date | None = Field(default=None, description="Maximum maturity date")


class BulkInstrumentUpload(BaseModel):
    """Schema for bulk instrument upload."""

    instruments: list[InstrumentCreate] = Field(
        min_length=1, max_length=1000, description="List of instruments to create"
    )
    overwrite_existing: bool = Field(
        default=False, description="Whether to update existing instruments"
    )


class BulkInstrumentResponse(BaseModel):
    """Response for bulk instrument upload."""

    created: int = Field(description="Number of instruments created")
    updated: int = Field(description="Number of instruments updated")
    errors: list[str] = Field(description="List of error messages for failed uploads")
    total: int = Field(description="Total number of instruments processed")
