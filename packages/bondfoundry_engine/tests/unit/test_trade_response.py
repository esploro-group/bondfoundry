"""Trade response validation."""

from datetime import date, datetime
from decimal import Decimal

from bondfoundry.models.trade import Trade, TradeSide, TradeSource
from bondfoundry.schemas.trade import TradeResponse


def test_trade_response_preserves_creation_time() -> None:
    trade = Trade(
        id=1,
        portfolio_id="FUND001",
        isin="US912828XG55",
        trade_date=date(2024, 1, 15),
        settle_date=date(2024, 1, 17),
        side=TradeSide.BUY,
        quantity=Decimal("1000000"),
        price=Decimal("98.5"),
        currency="USD",
        source=TradeSource.API,
        created_at=datetime(2024, 1, 15, 9, 30),
    )

    data = TradeResponse.model_validate(trade).model_dump(mode="json")

    assert data["trade_date"] == "2024-01-15"
    assert data["settle_date"] == "2024-01-17"
    assert data["created_at"] == "2024-01-15T09:30:00"
