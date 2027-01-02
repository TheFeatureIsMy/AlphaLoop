"""Unit tests for the Spot-Backed OI + Whale/Retail 15m Microstructure Engine."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from app.services.micro_oi_spot_15m_engine import (
    ALL_MICRO_ARMS,
    DEFAULT_C3_ARMS,
    MicroOISpot15mEngine,
    evaluate_micro_oi_spot_15m_signals,
    resolve_spot_symbol,
)


def _make_15m_df(closes: list[float], *, qv: float = 150_000.0, tbi_last: float = 0.12) -> pd.DataFrame:
    n = len(closes)
    base_ts = 1_767_000_000_000
    rows = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        h = max(o, c) * 1.002
        l = min(o, c) * 0.998
        tbi = tbi_last if i >= n - 2 else 0.0
        tqv = qv * (0.5 + tbi)
        rows.append((base_ts + i * 900_000, o, h, l, c, qv / max(c, 1e-6), qv, 500.0, tqv))
    return pd.DataFrame(
        rows,
        columns=["timestamp", "open", "high", "low", "close", "volume", "quote_volume", "trades", "taker_buy_quote_volume"],
    )


def test_resolve_spot_symbol_enforces_spot_backed_whitelist():
    spot_set = frozenset({"BTCUSDT", "SOLUSDT", "PEPEUSDT"})
    assert resolve_spot_symbol("SOLUSDT", spot_set) == "SOLUSDT"
    assert resolve_spot_symbol("1000PEPEUSDT", spot_set) == "PEPEUSDT"
    # Perp-only casino coin MUST return None
    assert resolve_spot_symbol("SHITCOINUSDT", spot_set) is None


def test_arm_l1_oi_breakout_fires_with_spot_confirmation():
    # Flat 100 for 98 bars, then breaks out to 105 on eval bar (-2)
    closes = [100.0] * 108 + [105.0, 105.2]
    df = _make_15m_df(closes, qv=200_000.0, tbi_last=0.10)
    micro = {
        "oi_chg_12h": 9.0,
        "oi_chg_24h": 14.5,
        "glob_long_pct": 0.55,
        "whale_diff": 0.02,
        "spot_tbi_6h": 0.03,
        "tbi_div_6h": 0.01,
    }
    hits = evaluate_micro_oi_spot_15m_signals(
        df, micro_1h=micro, btc_bull=True, btc_ret4h_pct=0.5, enabled_arms=DEFAULT_C3_ARMS
    )
    assert len(hits) == 1
    assert hits[0]["engine"] == "L1_OI_BRK"
    assert hits[0]["side"] == "LONG"
    assert hits[0]["sl_pct"] == 4.5
    assert hits[0]["tp_pct"] == 24.0

    # If Spot is heavily selling (spot_tbi_6h <= -0.015), L1 MUST NOT fire
    bad_spot = {**micro, "spot_tbi_6h": -0.05}
    assert evaluate_micro_oi_spot_15m_signals(df, micro_1h=bad_spot, btc_bull=True, enabled_arms=DEFAULT_C3_ARMS) == []


def test_arm_l2_delev_requires_hour_close_and_enabled_arm():
    # Sharp 24h drop from 100 -> 91, stabilizing over last 4h (90.5 -> 91.0)
    closes = [100.0] * 60 + list(np.linspace(100.0, 90.5, 34)) + [90.6] * 14 + [91.0, 91.1]
    df = _make_15m_df(closes, qv=200_000.0, tbi_last=0.05)
    micro = {
        "oi_chg_12h": -8.0,
        "oi_chg_24h": -15.0,
        "glob_long_pct": 0.45,
        "whale_diff": 0.01,
        "spot_tbi_6h": 0.02,
        "tbi_div_6h": 0.01,
    }
    # Blocked on non-hour-close bar
    assert (
        evaluate_micro_oi_spot_15m_signals(
            df, micro_1h=micro, btc_bull=False, is_hour_close=False, enabled_arms=ALL_MICRO_ARMS
        )
        == []
    )
    # Blocked in C3 profile (L2 not enabled)
    assert (
        evaluate_micro_oi_spot_15m_signals(
            df, micro_1h=micro, btc_bull=False, is_hour_close=True, enabled_arms=DEFAULT_C3_ARMS
        )
        == []
    )
    # Fires cleanly on hour close in C5 profile
    hits = evaluate_micro_oi_spot_15m_signals(
        df, micro_1h=micro, btc_bull=False, is_hour_close=True, enabled_arms=ALL_MICRO_ARMS
    )
    assert len(hits) == 1
    assert hits[0]["engine"] == "L2_1H_DELEV"
    assert hits[0]["side"] == "LONG"


def test_arm_s5_retail_crowded_short_and_s2_spot_dist_short():
    # S5: downtrend below EMA20 < EMA60, 1h drop > 0.8%, negative 15m taker flow, BTC weak
    closes_s5 = list(np.linspace(110.0, 96.0, 108)) + [94.5, 94.4]
    df_s5 = _make_15m_df(closes_s5, qv=200_000.0, tbi_last=-0.10)
    micro_s5 = {
        "oi_chg_12h": 2.0,
        "oi_chg_24h": 3.0,
        "glob_long_pct": 0.74,
        "whale_diff": -0.08,
        "spot_tbi_6h": -0.01,
        "tbi_div_6h": 0.0,
    }
    hits_s5 = evaluate_micro_oi_spot_15m_signals(
        df_s5, micro_1h=micro_s5, btc_bull=False, btc_ret4h_pct=-0.5, enabled_arms=DEFAULT_C3_ARMS
    )
    assert any(h["engine"] == "S5_CROWD_S" and h["side"] == "SHORT" for h in hits_s5)
    # Blocked when BTC is bullish
    assert evaluate_micro_oi_spot_15m_signals(df_s5, micro_1h=micro_s5, btc_bull=True, enabled_arms=DEFAULT_C3_ARMS) == []

    # S2: 24h pump +6%, then rolls over below EMA20 with negative 15m return & spot dumping
    closes_s2 = [100.0] * 30 + list(np.linspace(100.0, 110.0, 60)) + list(np.linspace(110.0, 107.2, 18)) + [106.1, 106.0]
    df_s2 = _make_15m_df(closes_s2, qv=200_000.0, tbi_last=-0.12)
    micro_s2 = {
        "oi_chg_12h": 1.0,
        "oi_chg_24h": 2.0,
        "glob_long_pct": 0.55,
        "whale_diff": 0.0,
        "spot_tbi_6h": -0.05,
        "tbi_div_6h": -0.06,
    }
    hits_s2 = evaluate_micro_oi_spot_15m_signals(
        df_s2, micro_1h=micro_s2, btc_bull=True, btc_ret4h_pct=0.2, enabled_arms=DEFAULT_C3_ARMS
    )
    assert any(h["engine"] == "S2_DIST_S" and h["side"] == "SHORT" for h in hits_s2)


@pytest.mark.asyncio
async def test_engine_evaluate_skips_perp_only_and_executes_spot_backed_entry():
    dep = MagicMock()
    dep.id = 12
    dep.tenant_id = None
    dep.execution_mode = "paper"
    dep.status = "active"
    dep.max_open_positions = 6
    dep.capital_budget = 1000.0
    dep.realized_pnl = 0.0
    dep.total_orders = 0
    dep.last_error = None
    dep.dsl_snapshot = {
        "engine_profile": "micro_oi_spot_15m",
        "micro_oi_config": {
            "arms": ["L1_OI_BRK", "S5_CROWD_S", "S2_DIST_S"],
            "min_qv_24h": 10_000_000.0,
            "max_coins": 60,
            "cooldown_min": 180,
        },
        "risk": {"leverage": 5.0, "max_open_trades": 6},
    }
    dep.sidecar_metadata = {}

    runner = MagicMock()
    runner._load_open_positions.return_value = {}
    runner._resolve_leverage.return_value = (5.0, "isolated")
    runner._is_paper_mode.return_value = True
    runner._execute_order = AsyncMock(return_value={"fill_price": 105.2, "notional_usd": 833.35})

    db = MagicMock()
    closes = [100.0] * 108 + [105.0, 105.2]
    df_brk = _make_15m_df(closes, qv=200_000.0, tbi_last=0.10)
    df_btc = _make_15m_df([90000.0] * 110, qv=50_000_000.0, tbi_last=0.01)

    fake_batch = {
        "all_crypto_tickers": {
            "BTCUSDT": {"last": 90000.0, "qv_24h": 10_000_000_000.0},
            "SOLUSDT": {"last": 105.2, "qv_24h": 500_000_000.0},
            "CASINOONLYUSDT": {"last": 1.2, "qv_24h": 900_000_000.0},  # No Spot -> MUST be ignored!
        },
        "funding": {},
    }
    fake_micro = {
        "oi_chg_12h": 9.0,
        "oi_chg_24h": 15.0,
        "top_long_pct": 0.55,
        "glob_long_pct": 0.52,
        "whale_diff": 0.03,
        "spot_tbi_6h": 0.04,
        "perp_tbi_6h": 0.02,
        "tbi_div_6h": 0.02,
    }

    with (
        patch("app.services.micro_oi_spot_15m_engine._fetch_binance_fapi_batch_sync", return_value=fake_batch),
        patch("app.services.micro_oi_spot_15m_engine._fetch_binance_spot_usdt_set_sync", return_value=frozenset({"BTCUSDT", "SOLUSDT"})),
        patch("app.services.micro_oi_spot_15m_engine._fetch_binance_15m_df_sync", side_effect=lambda sym, **kw: df_btc if sym == "BTCUSDT" else df_brk),
        patch("app.services.micro_oi_spot_15m_engine._fetch_symbol_micro_1h_sync", return_value=fake_micro),
    ):
        res = await MicroOISpot15mEngine().evaluate(db, dep, runner)

    assert res["engine_profile"] == "micro_oi_spot_15m"
    assert res["scanned_count"] == 1  # Only SOLUSDT passed the Spot-backed filter!
    assert len(res["actions"]) == 1
    assert res["actions"][0]["symbol"] == "SOL/USDT"
    assert res["actions"][0]["engine"] == "L1_OI_BRK"
    assert res["actions"][0]["executed"] is True
    assert dep.total_orders == 1
    assert dep.sidecar_metadata["micro_oi_state"]["scanned_count"] == 1
    assert dep.sidecar_metadata["micro_oi_state"]["margin_utilization_pct"] > 0.0


def test_micro_oi_short_funding_squeeze_guard():
    closes_down = [100.0 - 0.15 * i for i in range(110)] + [83.0, 81.5, 80.0, 79.0, 78.8]
    df_s5 = _make_15m_df(closes_down, tbi_last=-0.22)
    micro_s5 = {
        "oi_chg_12h": 2.0,
        "oi_chg_24h": 4.0,
        "glob_long_pct": 0.74,
        "whale_diff": -0.09,
        "spot_tbi_6h": -0.04,
        "tbi_div_6h": -0.05,
    }
    # Normal funding allows S5_CROWD_S
    ok_hits = evaluate_micro_oi_spot_15m_signals(
        df_s5, micro_1h=micro_s5, btc_bull=False, btc_ret4h_pct=-0.5, is_hour_close=False,
        funding_bps=-1.0,
    )
    assert any(h["engine"] == "S5_CROWD_S" for h in ok_hits)
    # Violent negative funding (<= -4bp) blocks S5 short squeeze trap
    blk_hits = evaluate_micro_oi_spot_15m_signals(
        df_s5, micro_1h=micro_s5, btc_bull=False, btc_ret4h_pct=-0.5, is_hour_close=False,
        funding_bps=-10.0,
    )
    assert not any(h["engine"] == "S5_CROWD_S" for h in blk_hits)

