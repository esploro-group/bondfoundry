"""Size a DV01-neutral hedge and show the key-rate risk left over.

    uv run python examples/desk/hedge_dv01.py

The defaults are the README quickstart curve (2y 3.90 / 5y 4.00 / 10y 4.45 /
30y 4.90) on 2024-12-16, a long 10mm position in a 4.25% 2033-11-15 bond and
a 4.00% 2029-11-30 hedge bond. Selling about 16.41mm of the hedge bond makes
the position flat to a parallel curve move, but the key-rate table shows the
5s10s exposure that is left: short the 5y point, long the 10y point.

Every input can be changed with a flag; run with ``--help`` for the list. No
API key or database is needed.
"""

from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal, InvalidOperation

from bondfoundry.desk.analytics import BondTerms, CurveNode, MarketInput, risk

# DV01 is quoted to the cent, so size the hedge off a large reference notional
# to keep that rounding from moving the hedge notional.
REFERENCE_NOTIONAL = Decimal("10000000")


def _decimal(value: str) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not number.is_finite():
        raise argparse.ArgumentTypeError(f"not a finite number: {value!r}")
    return number


def _curve(value: str) -> list[CurveNode]:
    """Parse ``tenor_years:rate_pct`` pairs, e.g. ``2:3.90,5:4.00,10:4.45``."""
    nodes = []
    for pair in value.split(","):
        tenor, separator, rate = pair.partition(":")
        if not separator:
            raise argparse.ArgumentTypeError(
                f"curve node {pair!r} is not in tenor_years:rate_pct form"
            )
        nodes.append(
            CurveNode(tenor_years=_decimal(tenor.strip()), rate_pct=_decimal(rate.strip()))
        )
    tenors = [node.tenor_years for node in nodes]
    if len(set(tenors)) != len(tenors):
        raise argparse.ArgumentTypeError("curve tenors must be unique")
    return sorted(nodes, key=lambda node: node.tenor_years)


def _money(value: Decimal) -> str:
    if value == 0:
        value = abs(value)  # never print -0.00
    return f"{value:,.2f}"


def _bond(coupon_pct: Decimal, maturity: date, currency: str) -> BondTerms:
    return BondTerms(coupon_pct=coupon_pct, maturity_date=maturity, currency=currency)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Size a DV01-neutral hedge and show the key-rate DV01 left over."
    )
    parser.add_argument("--valuation-date", type=date.fromisoformat, default=date(2024, 12, 16))
    parser.add_argument("--currency", default="USD", help="currency of both bonds (default USD)")
    parser.add_argument(
        "--curve",
        type=_curve,
        default=_curve("2:3.90,5:4.00,10:4.45,30:4.90"),
        metavar="TENOR:RATE,...",
        help="curve nodes as tenor_years:rate_pct pairs (default 2:3.90,5:4.00,10:4.45,30:4.90)",
    )
    parser.add_argument("--position-coupon", type=_decimal, default=Decimal("4.25"))
    parser.add_argument("--position-maturity", type=date.fromisoformat, default=date(2033, 11, 15))
    parser.add_argument(
        "--position-notional",
        type=_decimal,
        default=Decimal("10000000"),
        help="face amount held; negative for a short position (default 10000000)",
    )
    parser.add_argument("--hedge-coupon", type=_decimal, default=Decimal("4.00"))
    parser.add_argument("--hedge-maturity", type=date.fromisoformat, default=date(2029, 11, 30))
    args = parser.parse_args(argv)

    if args.position_notional == 0:
        parser.error("--position-notional must not be zero")

    market = MarketInput(curve=args.curve)
    position = _bond(args.position_coupon, args.position_maturity, args.currency)
    hedge = _bond(args.hedge_coupon, args.hedge_maturity, args.currency)

    position_risk = risk(
        position,
        market,
        args.valuation_date,
        notional=args.position_notional,
        include_key_rate_durations=True,
    )
    reference_risk = risk(hedge, market, args.valuation_date, notional=REFERENCE_NOTIONAL)
    reference_dv01 = Decimal(reference_risk["dv01"])
    if reference_dv01 == 0:
        parser.error("the hedge bond has no DV01 on this curve, so it cannot hedge the position")

    position_dv01 = Decimal(position_risk["dv01"])
    # The amount of the hedge bond whose DV01 matches the position's. The
    # trade is the other way round: sell it against a long position, buy it
    # back against a short one.
    hedge_notional = (position_dv01 * REFERENCE_NOTIONAL / reference_dv01).quantize(Decimal("1"))
    hedge_risk = risk(
        hedge,
        market,
        args.valuation_date,
        notional=hedge_notional,
        include_key_rate_durations=True,
    )
    hedge_dv01 = Decimal(hedge_risk["dv01"])
    net_dv01 = position_dv01 - hedge_dv01

    curve_text = " / ".join(
        f"{node.tenor_years.normalize():f}y {node.rate_pct:.2f}" for node in args.curve
    )
    side = "long" if args.position_notional > 0 else "short"
    trade = "Sell" if hedge_notional > 0 else "Buy"
    print(f"Valuation date: {args.valuation_date.isoformat()}   Curve: {curve_text}")
    print(
        f"Position: {side} {_money(abs(args.position_notional))} {args.currency} of the "
        f"{args.position_coupon:.2f}% {args.position_maturity.isoformat()} bond, "
        f"DV01 {_money(position_dv01)} {args.currency}/bp"
    )
    print(
        f"Hedge bond: {args.hedge_coupon:.2f}% {args.hedge_maturity.isoformat()}, "
        f"DV01 {_money(reference_dv01)} {args.currency}/bp per "
        f"{_money(REFERENCE_NOTIONAL)} face"
    )
    print(
        f"Hedge trade: {trade.lower()} {_money(abs(hedge_notional))} {args.currency} face "
        f"of the hedge bond"
    )
    print()
    print(f"Key-rate DV01 ({args.currency}/bp), net = position - hedge:")
    print(f"{'Tenor':>8} {'Position':>14} {'Hedge':>14} {'Net':>14}")
    for position_node, hedge_node in zip(
        position_risk["key_rate_durations"], hedge_risk["key_rate_durations"], strict=True
    ):
        tenor = Decimal(position_node["tenor_years"]).normalize()
        position_node_dv01 = Decimal(position_node["dv01"])
        hedge_node_dv01 = Decimal(hedge_node["dv01"])
        print(
            f"{tenor:f}y".rjust(8)
            + f" {_money(position_node_dv01):>14} {_money(hedge_node_dv01):>14} "
            f"{_money(position_node_dv01 - hedge_node_dv01):>14}"
        )
    print(
        f"{'Parallel':>8} {_money(position_dv01):>14} {_money(hedge_dv01):>14} "
        f"{_money(net_dv01):>14}"
    )
    print()
    print(f"Net parallel DV01: {_money(net_dv01)} {args.currency}/bp")
    print(
        "Flat to a parallel move, but the net key rates are the curve risk left "
        "over: a twist that moves those tenors against each other still makes "
        "or loses money."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
