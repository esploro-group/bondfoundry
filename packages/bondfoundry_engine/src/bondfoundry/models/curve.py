"""Curve models."""

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, value_enum

if TYPE_CHECKING:
    from ..domain.entities import YieldCurve


class CurveType(str, Enum):
    """Type of yield curve."""

    PAR = "PAR"
    ZERO = "ZERO"
    SPOT = "SPOT"
    FORWARD = "FORWARD"


class CurveSource(str, Enum):
    """Source of curve data."""

    ECB = "ecb"
    UST = "ust"
    BLOOMBERG = "bloomberg"
    REFINITIV = "refinitiv"
    OPENBB = "openbb"
    STATIC_CSV = "static_csv"
    MOCK = "mock"


class Curve(Base):
    """Curve header model."""

    __tablename__ = "curves"
    __table_args__ = (
        UniqueConstraint(
            "date", "currency", "type", "source", name="uq_curves_date_currency_type_source"
        ),
    )

    # Curve identification
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, index=True)
    type: Mapped[CurveType] = mapped_column(SQLEnum(CurveType), nullable=False)
    source: Mapped[CurveSource] = mapped_column(value_enum(CurveSource), nullable=False)

    compounding: Mapped[str] = mapped_column(String(16), server_default="annual")
    interpolation: Mapped[str] = mapped_column(String(24), server_default="linear_zero")
    day_count: Mapped[str | None] = mapped_column(String(12))

    def to_domain(self) -> "YieldCurve":
        """Reconstruct the stored conventions along with the eagerly loaded points."""
        from ..domain.entities import YieldCurve

        return YieldCurve.model_validate(self, from_attributes=True)

    # Relationships
    points = relationship("CurvePoint", back_populates="curve", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Curve(date={self.date}, currency={self.currency}, type={self.type})>"


class CurvePoint(Base):
    """Individual curve point."""

    __tablename__ = "curve_points"
    __table_args__ = (UniqueConstraint("curve_id", "term", name="uq_curve_points_curve_term"),)

    # Foreign key reference
    curve_id: Mapped[int] = mapped_column(ForeignKey("curves.id"), nullable=False, index=True)

    # Point details
    term: Mapped[Decimal] = mapped_column(Numeric(26, 18), nullable=False)  # Years
    maturity_date: Mapped[date] = mapped_column(Date, nullable=False)
    rate: Mapped[Decimal] = mapped_column(
        Numeric(26, 18), nullable=False
    )  # As decimal (e.g., 0.05 for 5%)

    # Relationships
    curve = relationship("Curve", back_populates="points")

    def __repr__(self) -> str:
        return f"<CurvePoint(term={self.term}, rate={self.rate})>"

    @property
    def rate_percent(self) -> Decimal:
        """Get rate as percentage."""
        return self.rate * 100
