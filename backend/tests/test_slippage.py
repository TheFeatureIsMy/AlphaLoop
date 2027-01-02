import pytest
from app.services.slippage import calculate_slippage


def test_execution_within_tolerance():
    result = calculate_slippage(
        signal_price=50000.0,
        filled_price=50005.0,
    )
    assert result["diagnosis"] == "execution_within_tolerance"
    assert abs(result["slippage_pct"]) < 0.05


def test_positive_slippage_above_tolerance():
    result = calculate_slippage(
        signal_price=100.0,
        filled_price=100.1,
    )
    assert result["diagnosis"] == "negative_buy_slippage_or_positive_sell_improvement"
    assert result["slippage_pct"] == 0.1


def test_negative_slippage_improvement():
    result = calculate_slippage(
        signal_price=100.0,
        filled_price=99.8,
    )
    assert result["diagnosis"] == "positive_buy_improvement_or_negative_sell_slippage"
    assert result["slippage_pct"] == -0.2


def test_execution_costs_dominated():
    result = calculate_slippage(
        signal_price=100.0,
        filled_price=100.5,
        spread_cost=50.0,
        market_impact=30.0,
        latency_cost=20.0,
    )
    assert result["diagnosis"] == "execution_costs_dominated"


def test_execution_costs_not_dominated():
    result = calculate_slippage(
        signal_price=100.0,
        filled_price=100.5,
        spread_cost=0.05,
        market_impact=0.03,
        latency_cost=0.02,
    )
    assert result["diagnosis"] == "negative_buy_slippage_or_positive_sell_improvement"


@pytest.mark.parametrize("signal_price", [0.0, -1.0, float("nan")])
def test_non_positive_signal_price_is_rejected(signal_price):
    """A percentage of a non-positive price is undefined.  Returning 0 would
    publish "no slippage" for a trade whose slippage cannot be computed."""
    with pytest.raises(ValueError):
        calculate_slippage(signal_price=signal_price, filled_price=100.0)


def test_derivation_is_exact_decimal_not_float():
    result = calculate_slippage(
        signal_price=1.23456789,
        filled_price=1.23457789,
    )
    assert result["execution_slippage"] == 1e-05
    # 1e-05 / 1.23456789 * 100 — previously rounded to 6 decimals (0.00081).
    assert result["slippage_pct"] == pytest.approx(1e-05 / 1.23456789 * 100, rel=1e-12)


def test_one_cent_slippage_is_not_float_noise():
    result = calculate_slippage(
        signal_price=50000.50,
        filled_price=50000.51,
    )
    # Float subtraction gives 0.009999999999990905 here.
    assert result["execution_slippage"] == 0.01


def test_fine_tick_slippage_is_never_rounded_to_zero():
    result = calculate_slippage(
        signal_price=0.000001234,
        filled_price=0.000001235,
    )
    # round(x, 8) and round(pct, 6) both turned this into 0.0, claiming the fill
    # matched the signal exactly.
    assert result["execution_slippage"] == 1e-09
    assert result["slippage_pct"] > 0


def test_negative_spread_and_impact_handled():
    result = calculate_slippage(
        signal_price=200.0,
        filled_price=200.5,
        spread_cost=0,
        market_impact=0,
        latency_cost=0,
    )
    assert result["diagnosis"] == "negative_buy_slippage_or_positive_sell_improvement"
    assert result["slippage_pct"] == 0.25
