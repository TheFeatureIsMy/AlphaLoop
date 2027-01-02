"""Unit tests for the High-Frequency 3-Engine Self-Evolving Bandit Engine (`hf_3e_bandit_15m`)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pandas as pd

from app.services.dsl_validator import DSLValidator
from app.services.hf_3e_bandit_engine import (
    HF3EngineBanditEngine,
    compute_bandit_weight,
    compute_slot_margin,
    evaluate_hf_3e_15m_signals,
)
from app.services.strategy_presets import CRYPTO_HF_3E_BANDIT_15M_DSL
from app.services.workshop_preset_seed import WORKSHOP_PRESET_KEYS, _deployment_matches


def _make_uptrend_pullback_15m(n: int = 85) -> pd.DataFrame:
    """Create deterministic 15m OHLCV+trades+tqv DataFrame triggering S1_PB21_15M LONG at bar -2."""
    ts = np.arange(n, dtype=np.int64) * 15 * 60_000 + 1_760_000_000_000
    # Smooth steady uptrend (+0.45% per bar over last 20 bars -> strong r4h > 4%, e9 > e21 > e55)
    close = np.full(n, 100.0)
    for i in range(1, n):
        step = 0.002 if i < 55 else 0.0045
        close[i] = close[i - 1] * (1.0 + step)
    open_ = close * 0.996
    high = close * 1.008
    low = open_ * 0.992
    vol = np.full(n, 10_000.0)
    qv = vol * close
    trades = np.full(n, 500.0)
    tqv = qv * 0.54

    # Construct eval bar (-2) that dips to touch EMA21 and reclaims green with strong CVD + volume!
    idx = n - 2
    e21 = float(pd.Series(close).ewm(span=21, adjust=False).mean().iloc[idx - 1])
    open_[idx] = e21 * 1.002
    low[idx] = e21 * 0.999
    close[idx] = close[idx - 1] * 1.005
    high[idx] = close[idx] * 1.006
    vol[idx] = 18_000.0
    qv[idx] = vol[idx] * close[idx]
    trades[idx] = 520.0
    tqv[idx] = qv[idx] * 0.62  # cvd1 = +0.24 >= 0.06

    return pd.DataFrame({
        "timestamp": ts,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": vol,
        "quote_volume": qv,
        "trades": trades,
        "taker_buy_quote_volume": tqv,
    })


def _make_whale_breakout_15m(n: int = 85) -> pd.DataFrame:
    """Create deterministic 15m DataFrame triggering S4_WHALE_BRK LONG at bar -2."""
    df = _make_uptrend_pullback_15m(n)
    idx = n - 2
    prev_hi = float(df["high"].iloc[idx - 12 : idx].max())
    df.loc[idx, "open"] = prev_hi * 0.998
    df.loc[idx, "low"] = prev_hi * 0.997
    df.loc[idx, "close"] = prev_hi * 1.015
    df.loc[idx, "high"] = prev_hi * 1.018
    df.loc[idx, "volume"] = 30_000.0  # vol_ratio = 3.0 >= 2.2
    df.loc[idx, "quote_volume"] = df.loc[idx, "volume"] * df.loc[idx, "close"]
    df.loc[idx, "trades"] = 350.0  # huge avg USD/trade -> whale_ratio >> 1.5
    df.loc[idx, "taker_buy_quote_volume"] = df.loc[idx, "quote_volume"] * 0.68  # cvd1 = +0.36
    return df


def test_preset_dsl_valid_and_registered() -> None:
    res = DSLValidator().validate(CRYPTO_HF_3E_BANDIT_15M_DSL)
    assert res.valid, f"DSL invalid: {res.errors}"
    assert "crypto_hf_3e_bandit_15m" in WORKSHOP_PRESET_KEYS
    dep = MagicMock()
    dep.dsl_snapshot = CRYPTO_HF_3E_BANDIT_15M_DSL
    assert _deployment_matches("crypto_hf_3e_bandit_15m", dep) is True


def test_evaluate_signals_pb21_and_whale_breakout() -> None:
    df_pb = _make_uptrend_pullback_15m()
    hits = evaluate_hf_3e_15m_signals(df_pb, funding_bps=1.0, btc_r1h_pct=0.2, qv_rank=10, eval_idx=-2)
    engs = {h["engine"] for h in hits}
    assert "S1_PB21_15M" in engs
    pb = next(h for h in hits if h["engine"] == "S1_PB21_15M")
    assert pb["side"] == "LONG"
    assert 1.3 <= pb["sl_pct"] <= 6.0
    assert 3.5 <= pb["tp_pct"] <= 20.0

    # Crowded funding or BTC flash crash must block LONG entries!
    assert evaluate_hf_3e_15m_signals(df_pb, funding_bps=5.0, btc_r1h_pct=0.0, qv_rank=10) == []
    assert evaluate_hf_3e_15m_signals(df_pb, funding_bps=0.0, btc_r1h_pct=-2.0, qv_rank=10) == []

    df_wh = _make_whale_breakout_15m()
    hits_w = evaluate_hf_3e_15m_signals(df_wh, funding_bps=0.5, btc_r1h_pct=0.0, qv_rank=8, eval_idx=-2)
    assert any(h["engine"] == "S4_WHALE_BRK" and h["side"] == "LONG" for h in hits_w)


def test_bandit_weight_mute_and_shadow_recovery() -> None:
    # Warm-up (<15 trades) stays 1.0
    assert compute_bandit_weight([1.0, -1.0] * 5, False) == (1.0, False)
    # Cold engine (PF < 0.88) enters shadow mode
    cold_hist = [-2.0] * 12 + [1.0] * 6
    assert compute_bandit_weight(cold_hist, False) == (0.0, True)
    # Still cold in shadow stays muted
    assert compute_bandit_weight(cold_hist, True) == (0.0, True)
    # Recovery (last-12 PF >= 1.15) restores at 0.80
    rec_hist = cold_hist + [2.0] * 8 + [-1.0] * 4
    assert compute_bandit_weight(rec_hist, True) == (0.80, False)
    # Hot engine (PF >= 1.45) boosts to 1.25
    hot_hist = [2.5] * 12 + [-1.0] * 6
    assert compute_bandit_weight(hot_hist, False) == (1.25, False)


def test_risk_parity_slot_margin_sizing() -> None:
    # Tight SL (2.0%) at 3.0x lev, R=1.6%: target = 1000*0.016/(0.02*3) = 266.67, capped at (1000/10)*1.45 = 145
    m_tight = compute_slot_margin(
        realized_eq=1000.0, free_margin=1000.0, max_positions=10,
        leverage=3.0, sl_pct=2.0, eff_mult=1.0, sizing="risk_parity", risk_pct=1.6,
    )
    assert m_tight == 145.0
    # Wide SL (5.5%) scales down proportionally: target = 16 / (0.055 * 3) = 96.97
    m_wide = compute_slot_margin(
        realized_eq=1000.0, free_margin=1000.0, max_positions=10,
        leverage=3.0, sl_pct=5.5, eff_mult=1.0, sizing="risk_parity", risk_pct=1.6,
    )
    assert 96.0 <= m_wide <= 98.0
    assert m_wide < m_tight


def test_engine_dry_evaluate_executes_cleanly() -> None:
    df_pb = _make_uptrend_pullback_15m()
    dep = MagicMock()
    dep.id = 9
    dep.tenant_id = 1
    dep.status = "active"
    dep.execution_mode = "paper"
    dep.capital_budget = 1000.0
    dep.realized_pnl = 0.0
    dep.total_orders = 0
    dep.max_open_positions = 10
    dep.dsl_snapshot = CRYPTO_HF_3E_BANDIT_15M_DSL
    dep.sidecar_metadata = {"leverage": 3.0, "margin_mode": "isolated"}
    dep.last_error = None

    runner = MagicMock()
    runner._load_open_positions.return_value = {}
    runner._resolve_leverage.return_value = (3.0, "isolated")
    runner._is_paper_mode.return_value = True
    runner._execute_order = AsyncMock(return_value={"fill_price": 120.0, "notional_usd": 435.0})

    batch_mock = {
        "all_crypto_tickers": {
            "BTCUSDT": {"last": 50000.0, "qv_24h": 5_000_000_000.0},
            "SOLUSDT": {"last": float(df_pb["close"].iloc[-1]), "qv_24h": 800_000_000.0},
        },
        "funding": {"SOLUSDT": 0.0001},
    }
    db = MagicMock()
    with (
        patch("app.services.hf_3e_bandit_engine._fetch_binance_fapi_batch_sync", return_value=batch_mock),
        patch("app.services.hf_3e_bandit_engine._fetch_binance_15m_df_sync", return_value=df_pb),
    ):
        res = asyncio.run(HF3EngineBanditEngine().evaluate(db, dep, runner=runner, dry_evaluate=True))
    assert res["engine_profile"] == "hf_3e_bandit_15m"
    assert res["scanned_count"] == 1
    assert res["candidates_found"] >= 1
    assert any(a["symbol"] == "SOL/USDT" and a["side"] == "LONG" for a in res["actions"])


def test_hf3e_reconciles_intrabar_closed_paper_position_without_close_price_attr():
    """Regression: PaperSignalPosition exposes exit_price (not close_price); reconciling closed trades must not crash."""
    from types import SimpleNamespace

    dep = MagicMock()
    dep.id = 9
    dep.tenant_id = 1
    dep.status = "active"
    dep.execution_mode = "paper"
    dep.capital_budget = 1000.0
    dep.realized_pnl = 0.0
    dep.total_orders = 1
    dep.max_open_positions = 10
    dep.dsl_snapshot = CRYPTO_HF_3E_BANDIT_15M_DSL
    dep.sidecar_metadata = {
        "leverage": 3.0,
        "margin_mode": "isolated",
        "hf3e_state": {
            "positions": {
                "SOL/USDT": {
                    "symbol": "SOL/USDT",
                    "engine": "S1_PB21_15M",
                    "side": "LONG",
                    "entry_price": 100.0,
                }
            }
        },
    }
    dep.last_error = None

    runner = MagicMock()
    runner._load_open_positions.return_value = {}
    runner._resolve_leverage.return_value = (3.0, "isolated")
    runner._is_paper_mode.return_value = True

    closed_row = SimpleNamespace(pnl_usdt=4.27, exit_price=104.0, current_price=104.0)
    db = MagicMock()
    q = db.query.return_value
    q.filter.return_value = q
    q.order_by.return_value = q
    q.first.return_value = closed_row

    batch_mock = {"all_crypto_tickers": {"BTCUSDT": {"last": 50000.0, "qv_24h": 5e9}}, "funding": {}}
    with (
        patch("app.services.hf_3e_bandit_engine._fetch_binance_fapi_batch_sync", return_value=batch_mock),
        patch("app.services.hf_3e_bandit_engine._fetch_binance_15m_df_sync", return_value=None),
    ):
        res = asyncio.run(HF3EngineBanditEngine().evaluate(db, dep, runner=runner, dry_evaluate=False))

    assert res["engine_profile"] == "hf_3e_bandit_15m"
    assert dep.realized_pnl == 4.27
    assert "SOL/USDT" not in dep.sidecar_metadata["hf3e_state"]["positions"]


def test_paper_signal_service_exempts_hf3e_and_micro_oi_from_global_trailing():
    """Regression: hf_3e_bandit_15m and micro_oi_spot_15m manage their own trailing stops and must not be overridden."""
    from types import SimpleNamespace
    from app.services.paper_signal_service import PaperSignalService

    fake_deps = [
        SimpleNamespace(id=9, dsl_snapshot={"engine_profile": "hf_3e_bandit_15m", "risk": {"trailing_stop": True}}),
        SimpleNamespace(id=12, dsl_snapshot={"engine_profile": "micro_oi_spot_15m", "risk": {"trailing_stop": True}}),
        SimpleNamespace(id=1, dsl_snapshot={"engine_profile": "", "risk": {"trailing_stop": True, "trailing_stop_positive": 0.03}}),
    ]
    db = MagicMock()
    q = db.query.return_value
    q.filter.return_value = q
    q.all.return_value = fake_deps

    rows = [
        SimpleNamespace(id="p9", source_type="deployment:9"),
        SimpleNamespace(id="p12", source_type="deployment:12"),
        SimpleNamespace(id="p1", source_type="deployment:1"),
    ]
    cfgs = PaperSignalService(db)._load_deployment_trailing_configs(rows)
    assert "p9" not in cfgs
    assert "p12" not in cfgs
    assert "p1" in cfgs and cfgs["p1"]["distance"] == 0.03


def test_hf3e_default_drops_s4_and_dynamic_margin_boosts_utilization():
    from app.services.hf_3e_bandit_engine import DEFAULT_ENABLED_ENGINES

    assert DEFAULT_ENABLED_ENGINES == ("S1_PB21_15M", "S2_PB13_15M")
    df_wh = _make_whale_breakout_15m()
    # Explicitly passing DEFAULT_ENABLED_ENGINES filters out S4_WHALE_BRK
    hits_no_s4 = evaluate_hf_3e_15m_signals(
        df_wh, funding_bps=0.5, btc_r1h_pct=0.0, qv_rank=8, eval_idx=-2,
        enabled_engines=DEFAULT_ENABLED_ENGINES,
    )
    assert not any(h["engine"] == "S4_WHALE_BRK" for h in hits_no_s4)

    # Dynamic remaining-slot allocation raises slot margin when idle capital is abundant
    m_idle_boost = compute_slot_margin(
        realized_eq=1000.0,
        free_margin=760.0,
        max_positions=6,
        leverage=3.0,
        sl_pct=5.5,
        eff_mult=1.0,
        sizing="risk_parity",
        risk_pct=1.6,
        open_positions_count=2,
        reserve_frac=0.04,
    )
    # deployable_free = 720, remaining_slots = 4 -> dynamic_slot = 180 (> naive risk_parity 97!)
    assert m_idle_boost >= 175.0
    assert m_idle_boost <= 350.0

