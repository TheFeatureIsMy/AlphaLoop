"""Unit tests for the institutional R-multiple position sizer.

Covers A7 (single liquidation-price formula), A11 (US whole shares),
A12 (max_position_pct cap floor / warning format) and A13 (sub-$1 crypto precision).
"""
from __future__ import annotations

import math

import pytest

from app.services.paper_signal_service import calc_liquidation_price
from app.services.position_sizer import compute_position_size


# ── A7: one liquidation-price formula, shared with the paper ledger ───

def test_a7_liquidation_price_matches_paper_ledger_long():
    res = compute_position_size(
        symbol="BTC/USDT", side="buy",
        entry_price=60000.0, stop_loss=58000.0,
        account_equity=10000.0, risk_pct=1.0, leverage=5.0,
        max_position_pct=40.0,
    )
    expected = calc_liquidation_price("long", 60000.0, 5.0)
    assert res.est_liquidation_price == pytest.approx(expected)
    # Before: entry * (1 - 1/lev + 0.005) = 48300.0, which the paper ledger
    # never used — the ledger liquidates at entry * (1 - 0.9/lev) = 49200.0.
    assert res.est_liquidation_price == pytest.approx(49200.0, abs=1e-6)
    assert res.est_liquidation_price != pytest.approx(48300.0, abs=1e-6)


def test_a7_liquidation_price_matches_paper_ledger_short():
    res = compute_position_size(
        symbol="ETH/USDT", side="sell",
        entry_price=3000.0, stop_loss=3100.0,
        account_equity=10000.0, risk_pct=1.0, leverage=10.0,
        max_position_pct=40.0,
    )
    expected = calc_liquidation_price("short", 3000.0, 10.0)
    assert res.est_liquidation_price == pytest.approx(expected)
    # Before: 3000 * (1 + 1/10 - 0.005) = 3285.0; ledger uses 3000 * 1.09 = 3270.0
    assert res.est_liquidation_price == pytest.approx(3270.0, abs=1e-6)


def test_a7_no_liquidation_price_without_leverage():
    res = compute_position_size(
        symbol="BTC/USDT", side="buy",
        entry_price=60000.0, stop_loss=58000.0,
        account_equity=10000.0, risk_pct=1.0, leverage=1.0,
    )
    assert res.est_liquidation_price is None


def test_a7_warns_when_liquidation_is_above_stop():
    res = compute_position_size(
        symbol="BTC/USDT", side="buy",
        entry_price=60000.0, stop_loss=50000.0,
        account_equity=10000.0, risk_pct=1.0, leverage=20.0,
        max_position_pct=40.0,
    )
    assert res.est_liquidation_price == pytest.approx(57300.0, abs=1e-6)
    assert any("强平价" in w for w in res.warnings)


# ── A11: US equities are whole shares, never fractional ───────────────

def test_a11_us_stock_never_returns_fractional_shares():
    res = compute_position_size(
        symbol="NVDA", side="buy",
        entry_price=130.0, stop_loss=125.0,
        account_equity=100.0, risk_pct=1.0,
    )
    # risk budget 1.0 / stop distance 5.0 = 0.2 shares.
    # Before: round(raw_qty, 4) -> 0.2 fractional shares (invalid on US venues).
    assert res.market == "us_stock"
    assert res.recommended_qty == 0.0
    assert float(res.recommended_qty).is_integer()
    assert any("不足 1 股" in w for w in res.warnings)


def test_a11_us_stock_floors_whole_shares():
    res = compute_position_size(
        symbol="NVDA", side="buy",
        entry_price=140.0, stop_loss=133.0,
        account_equity=50000.0, risk_pct=1.0,
    )
    assert res.recommended_qty == 71.0
    assert res.recommended_qty <= res.risk_budget / res.stop_distance


# ── A12: max_position_pct cap is honoured below 1%, warning shows it ──

def test_a12_cap_below_one_percent_is_not_floored_to_one_percent():
    res = compute_position_size(
        symbol="BTC/USDT", side="buy",
        entry_price=100.0, stop_loss=99.0,
        account_equity=100000.0, risk_pct=10.0,
        leverage=1.0, max_position_pct=0.5,
    )
    # risk budget 10000 / stop distance 1.0 = 10000 units -> 1,000,000 notional.
    # Cap = 100000 * 1.0 * 0.5% = 500 notional -> 5 units.
    # Before: max(1.0, 0.5) floored the cap to 1% -> 1000 notional -> 10 units.
    assert res.recommended_qty == pytest.approx(5.0, abs=1e-9)
    assert res.notional_value == pytest.approx(500.0, abs=1e-6)
    cap_warnings = [w for w in res.warnings if "单仓上限" in w]
    assert len(cap_warnings) == 1
    # Before: "{:.0f}".format(0.5) rendered "0%" — the user could not see the cap.
    assert "0.50%" in cap_warnings[0]


def test_a12_zero_cap_yields_zero_position():
    res = compute_position_size(
        symbol="BTC/USDT", side="buy",
        entry_price=100.0, stop_loss=99.0,
        account_equity=100000.0, risk_pct=10.0,
        leverage=1.0, max_position_pct=0.0,
    )
    # Before: max(1.0, 0.0) silently allowed a 1% position.
    assert res.recommended_qty == 0.0
    assert any("单仓上限" in w for w in res.warnings)


# ── A13: sub-$1 crypto keeps price-scaled precision and never rounds up ──

def test_a13_sub_dollar_crypto_never_rounds_up():
    res = compute_position_size(
        symbol="PEPE/USDT", side="buy",
        entry_price=0.9, stop_loss=0.8,
        account_equity=6.0, risk_pct=0.1,
    )
    # risk budget 0.006 / stop distance 0.1 = 0.06 units.
    # Before: round(0.06, 1) = 0.1 -> 67% more risk than budgeted.
    assert res.market == "crypto"
    assert res.recommended_qty == pytest.approx(0.06, abs=1e-9)
    assert res.recommended_qty * res.stop_distance <= res.risk_budget + 1e-12


def test_a13_sub_dollar_crypto_does_not_silently_return_zero():
    res = compute_position_size(
        symbol="PEPE/USDT", side="buy",
        entry_price=0.9, stop_loss=0.8,
        account_equity=4.0, risk_pct=0.1,
    )
    # risk budget 0.004 / 0.1 = 0.04 units.
    # Before: round(0.04, 1) = 0.0 with no warning at all.
    assert res.recommended_qty == pytest.approx(0.04, abs=1e-9)
    assert res.recommended_qty > 0


def test_a13_below_precision_warns_instead_of_silent_zero():
    res = compute_position_size(
        symbol="PEPE/USDT", side="buy",
        entry_price=0.9, stop_loss=0.8,
        account_equity=0.005, risk_pct=0.1,
    )
    # risk budget 5e-6 / 0.1 = 5e-5 units, below the 4-decimal lot grid.
    assert res.recommended_qty == 0.0
    assert any("最小精度" in w for w in res.warnings)


def test_a13_price_scaled_decimals():
    for entry, expected_decimals in ((0.9, 4), (0.05, 5), (0.0005, 7), (1500.0, 4), (12.0, 3)):
        res = compute_position_size(
            symbol="PEPE/USDT", side="buy",
            entry_price=entry, stop_loss=entry * 0.9,
            account_equity=1000.0, risk_pct=1.0,
        )
        if res.recommended_qty > 0:
            scale = 10.0 ** expected_decimals
            assert math.isclose(res.recommended_qty * scale, round(res.recommended_qty * scale), abs_tol=1e-6)


# ── Regression: existing behaviour is unchanged ──────────────────────

def test_a_share_lot_rounding_unchanged():
    res = compute_position_size(
        symbol="600519.SH", side="buy",
        entry_price=100.0, stop_loss=95.0, take_profit=115.0,
        account_equity=200000.0, risk_pct=1.0, max_position_pct=50.0,
    )
    assert res.recommended_qty == 400.0
    assert res.recommended_qty % 100 == 0


def test_reward_risk_ratio_unchanged():
    res = compute_position_size(
        symbol="BTC/USDT", side="buy",
        entry_price=60000.0, stop_loss=58000.0, take_profit=66000.0,
        account_equity=10000.0, risk_pct=1.0, leverage=5.0, max_position_pct=40.0,
    )
    assert res.reward_risk_ratio == pytest.approx(3.0)
    assert res.risk_budget == pytest.approx(100.0)
