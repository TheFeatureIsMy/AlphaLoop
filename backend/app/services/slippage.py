from __future__ import annotations

from decimal import Decimal, localcontext


def _dec(value: float) -> Decimal:
    """The decimal a float stands for, not its binary expansion.

    ``50000.51 - 50000.50`` in float is ``0.009999999999990905``; the venue sent a
    one-cent slippage and the stored row would claim a different one.
    """
    return Decimal(repr(value))


def calculate_slippage(
    signal_price: float,
    filled_price: float,
    spread_cost: float = 0,
    market_impact: float = 0,
    latency_cost: float = 0,
) -> dict:
    if not signal_price > 0:
        # A percentage of a zero or negative price is undefined.  Returning 0 would
        # publish "no slippage" for a trade whose slippage cannot be computed.
        raise ValueError("signal_price must be positive")

    signal = _dec(signal_price)
    delta = _dec(filled_price) - signal
    with localcontext() as ctx:
        ctx.prec = 28
        pct = delta / signal * 100
        total_cost = (
            abs(delta) + _dec(spread_cost) + _dec(market_impact) + _dec(latency_cost)
        )
        dominated = total_cost > abs(delta) * Decimal("1.5")
        within_tolerance = abs(pct) < Decimal("0.05")

    if within_tolerance:
        diagnosis = "execution_within_tolerance"
    elif dominated:
        diagnosis = "execution_costs_dominated"
    elif delta > 0:
        diagnosis = "negative_buy_slippage_or_positive_sell_improvement"
    else:
        diagnosis = "positive_buy_improvement_or_negative_sell_slippage"
    return {
        # Never rounded: a fixed decimal cap turns a sub-cap slippage into 0.0,
        # which claims the fill matched the signal exactly.
        "execution_slippage": float(delta),
        "slippage_pct": float(pct),
        "diagnosis": diagnosis,
    }
