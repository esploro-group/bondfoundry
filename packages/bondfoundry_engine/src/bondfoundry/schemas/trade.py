"""Trade API schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..models.trade import TradeSide, TradeSource


class TradeBase(BaseModel):
    """Base trade fields."""

    portfolio_id: str = Field(min_length=1, max_length=50, description="Portfolio identifier")
    isin: str = Field(min_length=12, max_length=12, description="Instrument ISIN")
    trade_date: date = Field(description="Trade execution date")
    settle_date: date = Field(description="Settlement date")
    side: TradeSide = Field(description="Buy or sell side")
    quantity: Decimal = Field(gt=0, description="Trade quantity (always positive)")
    price: Decimal = Field(ge=0, description="Clean price")
    currency: str = Field(min_length=3, max_length=3, description="Trade currency")
    counterparty: str | None = Field(default=None, max_length=100, description="Counterparty code")


class TradeCreate(TradeBase):
    """Schema for creating a new trade."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "portfolio_id": "FUND001",
                "isin": "US912828XG55",
                "trade_date": "2024-01-15",
                "settle_date": "2024-01-17",
                "side": "BUY",
                "quantity": 1000000,
                "price": 98.5,
                "currency": "USD",
                "counterparty": "DEALER001",
            }
        }
    )

    source: TradeSource = Field(default=TradeSource.API, description="Source of trade data")
    rationale: str | None = Field(
        default=None,
        max_length=2000,
        description=(
            "Why the trade is being booked. The policy gate requires one from a human "
            "above the rationale threshold; it goes on the audit row, not the trade."
        ),
    )


class TradeResponse(TradeBase):
    """Schema for trade response."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "portfolio_id": "FUND001",
                "isin": "US912828XG55",
                "trade_date": "2024-01-15",
                "settle_date": "2024-01-17",
                "side": "BUY",
                "quantity": 1000000,
                "price": 98.5,
                "currency": "USD",
                "counterparty": "DEALER001",
                "source": "API",
                "created_at": "2024-01-15T09:30:00",
                "signed_quantity": 1000000,
            }
        },
    )

    id: int = Field(description="Internal trade ID")
    source: TradeSource = Field(description="Source of trade data")
    created_at: datetime = Field(description="Creation timestamp")
    signed_quantity: Decimal = Field(description="Signed quantity (negative for sells)")


class TradeFilter(BaseModel):
    """Schema for trade filtering."""

    portfolio_id: str | None = Field(default=None, min_length=1, max_length=50)
    isin: str | None = Field(default=None, min_length=12, max_length=12)
    trade_date_from: date | None = Field(default=None, description="Minimum trade date")
    trade_date_to: date | None = Field(default=None, description="Maximum trade date")
    side: TradeSide | None = Field(default=None, description="Filter by trade side")


class BulkTradeUpload(BaseModel):
    """Schema for bulk trade upload."""

    trades: list[TradeCreate] = Field(
        min_length=1, max_length=10000, description="List of trades to create"
    )


class TradeHeldResponse(BaseModel):
    """A trade the policy gate held for human approval instead of booking."""

    status: str = Field(default="pending_approval", description="Always pending_approval")
    approval_id: str = Field(description="Reference recorded on the APPROVAL_REQUESTED audit row")
    reason: str = Field(description="Policy clause reason, e.g. MATERIALITY_OVER_THRESHOLD")
    rule_text: str = Field(description="Verbatim policy clause text")
    rule_source: str = Field(description="Where the clause is defined")
    envelope: dict[str, Any] = Field(description="HMAC-signed approval envelope from the gate")


class BulkTradeHeld(TradeHeldResponse):
    """One bulk or CSV row held for approval."""

    row: int = Field(description="1-based row number in the upload")


class BulkTradeResponse(BaseModel):
    """Response for bulk trade upload."""

    created: int = Field(description="Number of trades created")
    errors: list[str] = Field(description="List of error messages for failed uploads")
    total: int = Field(description="Total number of trades processed")
    held: list[BulkTradeHeld] = Field(
        default_factory=list,
        description="Rows the policy gate held for human approval; none of them were booked",
    )


class CSVTradeRow(BaseModel):
    """Schema for CSV trade upload row."""

    portfolio_id: str
    isin: str
    trade_date: str  # Will be parsed to date
    settle_date: str  # Will be parsed to date
    side: str  # Will be validated against TradeSide
    quantity: str  # Will be parsed to Decimal
    price: str  # Will be parsed to Decimal
    currency: str
    counterparty: str | None = None
    rationale: str | None = None

    def to_trade_create(self) -> TradeCreate:
        """Convert CSV row to TradeCreate."""
        return TradeCreate(
            portfolio_id=self.portfolio_id,
            isin=self.isin,
            trade_date=date.fromisoformat(self.trade_date),
            settle_date=date.fromisoformat(self.settle_date),
            side=TradeSide(self.side.upper()),
            quantity=Decimal(self.quantity),
            price=Decimal(self.price),
            currency=self.currency.upper(),
            counterparty=self.counterparty,
            source=TradeSource.CSV,
            rationale=self.rationale or None,
        )
