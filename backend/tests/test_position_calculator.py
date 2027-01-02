import pytest
from app.services.position_calculator import calculate_position_size

def test_basic_risk_sizing():
    r = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        max_position_pct=1.0,
    )
    assert r.method == "risk_based"
    assert r.risk_amount == pytest.approx(1000, rel=0.1)
    assert r.stop_distance == pytest.approx(600, rel=0.01)
    assert r.position_size > 0

def test_clamped_to_max_pct():
    r = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59990,
        max_position_pct=0.1,
    )
    assert r.position_pct <= 0.1

def test_ai_multiplier_halves():
    r1 = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        ai_size_multiplier=1.0, max_position_pct=1.0,
    )
    r2 = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        ai_size_multiplier=0.5, max_position_pct=1.0,
    )
    assert r2.position_size == pytest.approx(r1.position_size * 0.5, rel=0.01)

def test_zero_distance_fallback():
    r = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=60000,
    )
    assert r.method == "fixed_pct_fallback"
    assert r.position_size > 0

def test_leverage_does_not_multiply_risk_budget():
    """A8: the risk-derived quantity already encodes the DOLLAR risk budget.

    Before the fix raw_size was multiplied by leverage, so a 2x leverage account
    took twice the intended dollar risk (risk_amount 2000 instead of 1000).
    """
    r1 = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        leverage=1.0, max_position_pct=5.0,
    )
    r2 = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        leverage=2.0, max_position_pct=5.0,
    )
    # Neither run is capped (notional 100k < 500k / 1M cap), so size must be identical.
    assert r2.position_size == pytest.approx(r1.position_size, rel=1e-9)
    assert r2.risk_amount == pytest.approx(1000.0, abs=0.01)
    assert r1.risk_amount == pytest.approx(1000.0, abs=0.01)


def test_leverage_only_widens_the_notional_cap():
    """A8: leverage may only relax the max_position_pct notional cap, never the risk."""
    capped = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        leverage=1.0, max_position_pct=0.5,
    )
    uncapped = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        leverage=2.0, max_position_pct=0.5,
    )
    # 1x: cap = 100k * 0.5 * 1 = 50k notional -> 0.8333 BTC, realized risk 500
    assert capped.position_size == pytest.approx(50000 / 60000, rel=1e-6)
    assert capped.risk_amount == pytest.approx(500.0, abs=0.01)
    # 2x: cap = 100k * 0.5 * 2 = 100k notional -> full risk budget 1000 is reachable
    assert uncapped.position_size == pytest.approx(1000 / 600, rel=1e-6)
    assert uncapped.risk_amount == pytest.approx(1000.0, abs=0.01)
    assert uncapped.risk_amount <= capped.risk_amount * 2 + 1e-9


def test_position_pct_reports_actual_notional_share_of_equity():
    """A9: position_pct must be notional/equity including leverage, not the raw pct."""
    fb1 = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=60000,
        leverage=1.0, max_position_pct=0.5,
    )
    fb3 = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=60000,
        leverage=3.0, max_position_pct=0.5,
    )
    assert fb1.method == "fixed_pct_fallback"
    assert fb1.position_pct == pytest.approx(0.01, rel=1e-6)
    # Before: position_pct was the bare `pct` (0.01) even at 3x leverage.
    assert fb3.position_pct == pytest.approx(0.03, rel=1e-6)
    assert fb3.position_pct == pytest.approx(
        (fb3.position_size * 60000) / 100000, rel=1e-6
    )

    rb = calculate_position_size(
        account_equity=100000, risk_per_trade=0.01,
        entry_price=60000, stop_price=59400,
        leverage=3.0, max_position_pct=0.5,
    )
    assert rb.position_pct == pytest.approx(
        (rb.position_size * 60000) / 100000, rel=1e-6
    )


def test_stop_distance_keeps_sub_cent_precision():
    """A10: round(stop_distance, 2) erased the whole stop on sub-$1 assets."""
    r = calculate_position_size(
        account_equity=1000, risk_per_trade=0.01,
        entry_price=0.5, stop_price=0.496,
        max_position_pct=1.0,
    )
    # Before: stop_distance rounded to 2 decimals -> 0.00 and stop_distance_pct 0.8%
    assert r.stop_distance == pytest.approx(0.004, rel=1e-6)
    assert r.stop_distance > 0
    assert r.stop_distance_pct == pytest.approx(0.008, rel=1e-6)
