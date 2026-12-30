"""Tests for LiveDSLStrategyRunner execution safety, derivatives enrichment, and manipulation gating."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
import pytest

from app.domain.manipulation import ManipulationScore
from app.domain.paper_signal import PaperSignalPosition
from app.models.v3_execution import StrategyDeployment
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.strategy_context_service import enrich_ohlcv_with_derivatives_df
from app.services.universe_backtest_service import UniverseBacktestService


def _make_candles(closes: list[float], *, start_hours_ago: int = 50) -> list[dict]:
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=start_hours_ago)
    rows = []
    for i, c in enumerate(closes):
        ts = (base + timedelta(hours=i)).isoformat()
        rows.append({
            "timestamp": ts,
            "open": float(c) * 0.999,
            "high": float(c) * 1.005,
            "low": float(c) * 0.995,
            "close": float(c),
            "volume": 1_000_000.0,
        })
    return rows


def _make_rsi_deployment(
    session,
    *,
    symbols: list[str] | None = None,
    max_open_positions: int = 3,
    extra_filters: list[dict] | None = None,
) -> StrategyDeployment:
    dep = StrategyDeployment(
        name="Test BTC Strategy",
        symbols=symbols or ["BTC/USDT"],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=10_000.0,
        risk_per_trade_pct=1.0,
        max_open_positions=max_open_positions,
        stop_loss_pct=3.0,
        take_profit_pct=6.0,
        dsl_snapshot={
            "schema_version": "2.5",
            "timeframe": "1h",
            "symbols": symbols or ["BTC/USDT"],
            "entry": {
                "logic": "AND",
                "rules": [
                    {"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 45},
                ],
            },
            "exit": {
                "logic": "AND",
                "rules": [
                    {"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 65},
                ],
            },
            "filters": extra_filters or [],
        },
    )
    session.add(dep)
    session.commit()
    session.refresh(dep)
    return dep


@pytest.mark.asyncio
async def test_closed_bar_only_ignores_unclosed_last_candle(session):
    # Steady uptrend with minor pullbacks (RSI > 65) until the very last unclosed bar drops sharply.
    closes = [100.0 + i * 1.0 + (-1.5 if i % 5 == 4 else 0.0) for i in range(39)] + [80.0]
    candles = _make_candles(closes)
    dep = _make_rsi_deployment(session)

    # Note: closed bar (-2) has high RSI (>65 -> exit signal, skipped since no position),
    # whereas unclosed bar (-1) has low RSI (<45 -> entry). Must NOT buy on unclosed bar!
    with patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)):
        res = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)

    assert dep.total_orders == 0
    assert all(a["action"] != "entry" for a in res["actions"])


@pytest.mark.asyncio
async def test_bar_idempotency_prevents_duplicate_orders_and_closes_exact_qty(session):
    # Downtrend -> closed bar (-2) has RSI < 45 (entry signal).
    down_closes = [120.0 - i * 0.6 for i in range(39)] + [96.0]
    down_candles = _make_candles(down_closes)
    dep = _make_rsi_deployment(session)

    async def _fake_quote(sym: str):
        return {"symbol": sym, "price": 96.5}

    runner = LiveDSLStrategyRunner()
    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=down_candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(side_effect=_fake_quote)),
    ):
        res1 = await runner.evaluate_deployment(session, dep)
        session.commit()
        assert dep.total_orders == 1
        assert res1["actions"][0]["action"] == "entry"
        assert res1["actions"][0]["executed"] is True
        opened_qty = res1["actions"][0]["qty"]
        assert opened_qty != 1.0  # Computed via risk sizing, not hardcoded

        # Calling again on the SAME closed bar must NOT place a second order
        res2 = await runner.evaluate_deployment(session, dep)
        assert dep.total_orders == 1
        assert res2["actions"][0]["action"] == "already_evaluated"

    # Now market rallies on a NEW bar -> closed bar (-2) has RSI > 65 (exit signal)
    up_closes = [90.0 + i * 1.0 + (-1.4 if i % 5 == 4 else 0.0) for i in range(40)]
    up_candles = _make_candles(up_closes, start_hours_ago=40)  # newer timestamps
    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=up_candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": 122.0})),
    ):
        res3 = await runner.evaluate_deployment(session, dep)
        session.commit()

    exit_act = next(a for a in res3["actions"] if a["action"] == "exit")
    assert exit_act["executed"] is True
    assert exit_act["qty"] == pytest.approx(opened_qty, rel=1e-4)
    assert dep.total_orders == 2
    assert session.query(PaperSignalPosition).filter(PaperSignalPosition.status == "open").count() == 0


@pytest.mark.asyncio
async def test_exit_skipped_when_no_open_position(session):
    up_closes = [90.0 + i * 1.0 + (-1.4 if i % 5 == 4 else 0.0) for i in range(40)]
    candles = _make_candles(up_closes)
    dep = _make_rsi_deployment(session)

    with patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)):
        res = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)

    assert dep.total_orders == 0
    assert res["actions"][0]["action"] == "exit_skipped_no_position"


@pytest.mark.asyncio
async def test_max_open_positions_enforced(session):
    down_closes = [120.0 - i * 0.6 for i in range(40)]
    candles = _make_candles(down_closes)
    dep = _make_rsi_deployment(session, symbols=["BTC/USDT", "ETH/USDT"], max_open_positions=1)

    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": 96.0})),
    ):
        res = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)

    assert dep.total_orders == 1
    assert res["actions"][0]["action"] == "entry"
    assert res["actions"][1]["action"] == "entry_skipped_max_positions"


@pytest.mark.asyncio
async def test_manipulation_score_filter_fails_closed_and_gates_entry(session):
    down_closes = [120.0 - i * 0.6 for i in range(40)]
    candles = _make_candles(down_closes)
    manip_filter = [{"type": "manipulation_score_filter", "max_score": 0.5, "missing_data_policy": "reject"}]
    dep = _make_rsi_deployment(session, extra_filters=manip_filter)

    # 1. Missing manipulation score + refresh disabled/unavailable -> must FAIL CLOSED (no entry)
    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)),
        patch("app.services.manipulation.radar_service.build_live_radar_service", side_effect=RuntimeError("offline")),
    ):
        await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
    assert dep.total_orders == 0

    # Reset bar tracking for next scenario
    dep.sidecar_metadata = {}
    session.commit()

    # 2. High persisted manipulation score (0.85 > 0.5) -> must BLOCK entry
    session.add(
        ManipulationScore(
            symbol="BTC/USDT",
            timeframe="1h",
            scores={"stop_hunt_score": 85.0, "pump_dump_score": 10.0, "liquidity_trap_score": 10.0, "funding_squeeze_score": 20.0, "holder_concentration_score": 15.0},
            risk_level="high",
            created_at=datetime.now(timezone.utc),
        )
    )
    session.commit()
    with patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)):
        await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
    assert dep.total_orders == 0

    # 3. Safe persisted manipulation score (0.20 <= 0.5) -> allows entry
    dep.sidecar_metadata = {}
    session.add(
        ManipulationScore(
            symbol="BTC/USDT",
            timeframe="1h",
            scores={"stop_hunt_score": 20.0, "pump_dump_score": 10.0, "liquidity_trap_score": 10.0, "funding_squeeze_score": 15.0, "holder_concentration_score": 10.0},
            risk_level="low",
            created_at=datetime.now(timezone.utc),
        )
    )
    session.commit()
    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": 96.0})),
    ):
        res = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
    assert dep.total_orders == 1
    assert res["actions"][0]["action"] == "entry"


@pytest.mark.asyncio
async def test_derivatives_enrichment_and_funding_filter_parity(session):
    down_closes = [120.0 - i * 0.6 for i in range(40)]
    candles = _make_candles(down_closes)
    base_ts = pd.to_datetime(candles[0]["timestamp"], utc=True)

    # Funding rate was negative (-0.0002) earlier, then turned crowded positive (+0.0012) before the closed bar
    crowded_fr = [
        {"timestamp": int((base_ts + timedelta(hours=10)).timestamp() * 1000), "funding_rate": -0.0002},
        {"timestamp": int((base_ts + timedelta(hours=35)).timestamp() * 1000), "funding_rate": 0.0012},
    ]
    oi_rows = [
        {"timestamp": int((base_ts + timedelta(hours=i)).timestamp() * 1000), "open_interest": 100_000_000.0 + i * 500_000.0}
        for i in range(40)
    ]

    # Verify point-in-time backward alignment (bar 15 gets -0.0002, bar 38 gets 0.0012)
    df = pd.DataFrame(candles)
    enriched = enrich_ohlcv_with_derivatives_df(df, crowded_fr, oi_rows)
    assert enriched["funding_rate"].iloc[15] == pytest.approx(-0.0002)
    assert enriched["funding_rate"].iloc[38] == pytest.approx(0.0012)
    assert enriched["oi_change_pct"].iloc[38] > 0

    # Strategy requires funding_rate <= 0.0003 (reject crowded longs)
    funding_filter = [{
        "type": "funding_filter",
        "indicator": "funding_rate",
        "operator": "<=",
        "value": 0.0003,
        "missing_data_policy": "reject",
    }]
    dep = _make_rsi_deployment(session, extra_filters=funding_filter)

    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)),
        patch(
            "app.services.live_dsl_runner.fetch_binance_derivatives_history",
            new=AsyncMock(return_value=(crowded_fr, oi_rows)),
        ),
    ):
        await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
    assert dep.total_orders == 0  # Blocked because closed bar funding_rate=0.0012 > 0.0003

    # Verify UniverseBacktestService respects the exact same funding_filter on enriched OHLCV
    idx = pd.to_datetime([c["timestamp"] for c in candles], utc=True)
    bt_df = enriched[["open", "high", "low", "close", "volume", "funding_rate", "open_interest", "oi_change_pct"]].copy()
    bt_df.index = idx
    out = UniverseBacktestService().run(
        dsl=dep.dsl_snapshot,
        candles_by_symbol={"BTC/USDT": bt_df},
        data_source_mode="live_exchange",
    )
    assert out.success is True
    assert len(out.trades) >= 1
    # Since funding_rate only turned crowded at hour 35, bars before hour 35 had negative funding and could trade,
    # whereas crowded bars at 35..39 do not open new trades.
    for tr in out.trades:
        entry_t = pd.to_datetime(tr["open_time"], utc=True)
        assert entry_t < base_ts + timedelta(hours=35)


def test_core_and_snowball_presets_validate_and_evaluate_htf_state():
    from app.services.dsl_interpreter import compute_all_indicators, evaluate_group
    from app.services.dsl_validator import DSLValidator
    from app.services.strategy_presets import CRYPTO_CORE_TREND_DSL, CRYPTO_SNOWBALL_1H_DSL

    for dsl in (CRYPTO_CORE_TREND_DSL, CRYPTO_SNOWBALL_1H_DSL):
        report = DSLValidator().validate(dsl)
        assert report.valid is True, f"Preset failed validation: {report.errors}"

    # Verify causal HTF resampling + rhs_indicator evaluation over 1400 hourly bars (>50d warmup for 1d EMA50)
    idx = pd.date_range("2026-09-01", periods=1400, freq="1h", tz="UTC")
    # Uptrend with healthy pullbacks so RSI stays inside [45, 72] while daily EMAs align bullishly
    vals = [100.0]
    for i in range(1, 1400):
        step = -0.40 if i % 3 == 0 else 0.45
        vals.append(vals[-1] + step)
    closes = pd.Series(vals, index=idx)
    df = pd.DataFrame({
        "open": closes * 0.998,
        "high": closes * 1.003,
        "low": closes * 0.997,
        "close": closes,
        "volume": 500_000.0,
    }, index=idx)
    cache = compute_all_indicators(df, CRYPTO_CORE_TREND_DSL, base_timeframe="1h")
    # First entry rule (1d EMA20 > 1d EMA50) fails during warmup at bar 0 and passes after 50d uptrend
    from app.services.dsl_interpreter import evaluate_rule
    htf_rule_mask = evaluate_rule(df, CRYPTO_CORE_TREND_DSL["entry"]["rules"][0], cache)
    assert bool(htf_rule_mask.iloc[0]) is False
    assert bool(htf_rule_mask.iloc[-1]) is True
    # Short entry rule (1d EMA20 < 1d EMA50) stays False on steady uptrend
    short_mask = evaluate_group(df, CRYPTO_CORE_TREND_DSL["short_entry"], cache)
    assert bool(short_mask.iloc[-1]) is False


@pytest.mark.asyncio
async def test_bidirectional_short_entry_and_exit_in_runner_and_backtest(session):
    # Uptrend rally -> closed bar (-2) has RSI > 70 -> triggers short_entry; then drop -> short_exit
    vals = [100.0]
    for i in range(1, 40):
        vals.append(vals[-1] + (-0.3 if i % 4 == 0 else 1.1))
    up_candles = _make_candles(vals, start_hours_ago=60)

    dep = StrategyDeployment(
        name="Test Bidirectional",
        symbols=["BTC/USDT"],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=10_000.0,
        risk_per_trade_pct=1.0,
        max_open_positions=2,
        stop_loss_pct=3.0,
        take_profit_pct=6.0,
        dsl_snapshot={
            "schema_version": "2.5",
            "timeframe": "1h",
            "symbols": ["BTC/USDT"],
            "entry": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 30}]},
            "exit": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 60}]},
            "short_entry": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 68}]},
            "short_exit": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 45}]},
            "filters": [],
        },
    )
    session.add(dep)
    session.commit()
    session.refresh(dep)

    runner = LiveDSLStrategyRunner()
    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=up_candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": vals[-1]})),
    ):
        res1 = await runner.evaluate_deployment(session, dep)
        session.commit()
    assert res1["actions"][0]["action"] == "entry"
    assert res1["actions"][0]["side"] == "short"
    short_qty = res1["actions"][0]["qty"]
    pos_row = session.query(PaperSignalPosition).filter(PaperSignalPosition.status == "open").first()
    assert pos_row is not None and pos_row.side == "short"

    # Price drops sharply -> closed bar RSI < 45 -> short_exit closes with side="buy" & positive realized PnL
    down_vals = [vals[-1] - i * 0.8 + (0.2 if i % 4 == 0 else 0.0) for i in range(40)]
    down_candles = _make_candles(down_vals, start_hours_ago=39)
    with (
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=down_candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(return_value={"symbol": "BTC/USDT", "price": down_vals[-1]})),
    ):
        res2 = await runner.evaluate_deployment(session, dep)
        session.commit()
    assert res2["actions"][0]["action"] == "exit"
    assert res2["actions"][0]["side"] == "short"
    assert res2["actions"][0]["qty"] == pytest.approx(short_qty, rel=1e-4)
    assert session.query(PaperSignalPosition).filter(PaperSignalPosition.status == "open").count() == 0

    # Verify UniverseBacktestService executes short trades with positive PnL on downtrend after rally
    comb = vals + down_vals
    idx = pd.date_range("2026-11-01", periods=len(comb), freq="1h", tz="UTC")
    bt_df = pd.DataFrame({
        "open": [v * 1.001 for v in comb],
        "high": [v * 1.003 for v in comb],
        "low": [v * 0.997 for v in comb],
        "close": comb,
        "volume": 1_000_000.0,
    }, index=idx)
    out = UniverseBacktestService().run(
        dsl=dep.dsl_snapshot,
        candles_by_symbol={"BTC/USDT": bt_df},
        data_source_mode="live_exchange",
    )
    assert out.success is True
    assert any(t["side"] == "short" and t["profit"] > 0 for t in out.trades)


@pytest.mark.asyncio
async def test_3tier_dynamic_universe_filtering_and_leverage_wiring(session):
    from app.services.dsl_validator import DSLValidator
    from app.services.market_snapshot_service import L0FilterConfig, apply_l0_filters
    from app.services.strategy_presets import (
        CRYPTO_CORE_TREND_DSL,
        CRYPTO_MANIP_HIGHVOL_1H_DSL,
        CRYPTO_SNOWBALL_1H_DSL,
        CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL,
    )

    # 1. All tier & champion presets validate cleanly
    for dsl in (CRYPTO_CORE_TREND_DSL, CRYPTO_SNOWBALL_1H_DSL, CRYPTO_MANIP_HIGHVOL_1H_DSL, CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL):
        r = DSLValidator().validate(dsl)
        assert r.valid is True, f"Tier preset invalid: {r.errors}"

    # 2. L0 tier filters cleanly separate Majors vs Mid-Alts vs High-Vol Manip vs spot-only junk
    universe_items = [
        {"market_id": "crypto", "symbol": "BTC/USDT", "quote_volume_24h": 2_000_000_000, "spread_bps": 1.0, "funding_rate": 0.0001, "range_24h_pct": 3.0, "volume_ratio": 1.2},
        {"market_id": "crypto", "symbol": "SOL/USDT", "quote_volume_24h": 180_000_000, "spread_bps": 2.0, "funding_rate": 0.0001, "range_24h_pct": 5.2, "volume_ratio": 1.5},
        {"market_id": "crypto", "symbol": "WIF/USDT", "quote_volume_24h": 35_000_000, "spread_bps": 8.0, "funding_rate": -0.0004, "range_24h_pct": 12.4, "volume_ratio": 2.9},
        {"market_id": "crypto", "symbol": "SOXLB/USDT", "quote_volume_24h": 45_000_000, "spread_bps": 10.0, "funding_rate": None, "range_24h_pct": 9.0, "volume_ratio": 2.2},
    ]

    tier1 = [i["symbol"] for i in apply_l0_filters(universe_items, L0FilterConfig(min_24h_volume=150_000_000, max_spread_bps=8.0, perp_only=True))]
    tier2 = [i["symbol"] for i in apply_l0_filters(universe_items, L0FilterConfig(min_24h_volume=20_000_000, max_24h_volume=400_000_000, max_spread_bps=15.0, perp_only=True, exclude_bases=("BTC", "ETH", "BNB")))]
    tier3 = [i["symbol"] for i in apply_l0_filters(universe_items, L0FilterConfig(min_24h_volume=8_000_000, max_24h_volume=80_000_000, max_spread_bps=25.0, min_24h_range_pct=7.0, min_volume_ratio=1.8, perp_only=True, exclude_bases=("BTC", "ETH", "BNB")))]

    assert tier1 == ["BTC/USDT", "SOL/USDT"]
    assert tier2 == ["SOL/USDT", "WIF/USDT"]  # BTC & spot-only SOXLB excluded
    assert tier3 == ["WIF/USDT"]  # Only high-vol perp WIF passes

    # 3. LiveDSLStrategyRunner honors dynamic_screener symbols & passes isolated leverage to PaperBroker
    down_closes = [120.0 - i * 0.6 for i in range(40)]
    candles = _make_candles(down_closes)
    dep = _make_rsi_deployment(session, symbols=["BTC/USDT"], max_open_positions=3)
    dep.dsl_snapshot = {
        **dep.dsl_snapshot,
        "risk": {"stoploss": -0.04, "max_open_trades": 3, "leverage": 3.0},
        "universe": {"mode": "dynamic_screener", "market_id": "crypto", "top_k": 5},
    }
    session.commit()

    with (
        patch.object(LiveDSLStrategyRunner, "_scan_dynamic_universe_sync", return_value=["WIF/USDT"]),
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=candles)),
        patch("app.services.market_data_bus.market_data_bus.get_quote", new=AsyncMock(return_value={"symbol": "WIF/USDT", "price": 96.0})),
    ):
        res = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
    assert res["actions"][0]["symbol"] == "WIF/USDT"
    assert res["actions"][0]["executed"] is True
    assert res["actions"][0]["order"]["leverage"] == 3.0
    assert res["actions"][0]["order"]["margin_mode"] == "isolated"

    # 4. _scan_dynamic_universe_sync works end-to-end with MarketSnapshotService(cache_ttl_s=...) and top_k > 30
    from app.services.market_snapshot_service import _SNAPSHOT_CACHE

    many_items = [
        {
            "market_id": "crypto",
            "symbol": f"ALT{i}/USDT",
            "price": 10.0,
            "quote_volume_24h": 5_000_000.0 + i * 100_000.0,
            "spread_bps": 4.0,
            "funding_rate": 0.0001,
            "range_24h_pct": 5.0,
            "volume_ratio": 1.3,
        }
        for i in range(55)
    ]
    _SNAPSHOT_CACHE.pop("crypto:binance", None)
    try:
        with patch(
            "app.services.market_snapshot_service.MarketSnapshotService.fetch_live_crypto_tickers",
            return_value=many_items,
        ):
            scanned = LiveDSLStrategyRunner._scan_dynamic_universe_sync(session, CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL)
        assert len(scanned) == 50
    finally:
        _SNAPSHOT_CACHE.pop("crypto:binance", None)


def test_paper_trailing_stop_ratchets_and_closes_in_profit(session):
    """PaperSignalService dynamically ratchets stop_loss and exits with trailing_stop."""
    from app.domain.signal import SignalIdentity
    from app.services.paper_signal_service import PaperSignalService

    dep = _make_rsi_deployment(session, symbols=["SOL/USDT"])
    dep.dsl_snapshot = {
        **dep.dsl_snapshot,
        "risk": {
            "stoploss": -0.054,
            "trailing_stop": True,
            "trailing_stop_positive": 0.028,
            "trailing_stop_positive_offset": 0.056,
            "max_open_trades": 13,
            "leverage": 5.0,
        },
    }
    session.flush()

    sig_l = SignalIdentity()
    sig_s = SignalIdentity()
    session.add_all([sig_l, sig_s])
    session.flush()

    pos_long = PaperSignalPosition(
        tenant_id=1,
        signal_id=sig_l.id,
        symbol="SOL/USDT",
        source_type=f"deployment:{dep.id}",
        side="long",
        entry_price=100.0,
        current_price=100.0,
        stop_loss=94.6,
        take_profit=118.0,
        size_usdt=385.0,
        status="open",
    )
    pos_short = PaperSignalPosition(
        tenant_id=1,
        signal_id=sig_s.id,
        symbol="DASH/USDT",
        source_type=f"deployment:{dep.id}",
        side="short",
        entry_price=100.0,
        current_price=100.0,
        stop_loss=105.4,
        take_profit=82.0,
        size_usdt=385.0,
        status="open",
    )
    session.add_all([pos_long, pos_short])
    session.commit()

    svc = PaperSignalService(session)
    tmap = svc._load_deployment_trailing_configs([pos_long, pos_short])
    assert str(pos_long.id) in tmap
    cfg = tmap[str(pos_long.id)]
    assert cfg["offset"] == pytest.approx(0.056)
    assert cfg["distance"] == pytest.approx(0.028)

    # Below +5.6% offset: SL must NOT move
    svc.mark_to_market(pos_long, 104.0, trailing_cfg=cfg)
    assert pos_long.stop_loss == pytest.approx(94.6)

    # Above +5.6% offset (+10%): SL ratchets up to 110 * (1 - 0.028) = 106.92
    svc.mark_to_market(pos_long, 110.0, trailing_cfg=cfg)
    assert pos_long.stop_loss == pytest.approx(106.92)
    assert pos_long.status == "open"

    # Pullback to 108: SL must NEVER loosen back down
    svc.mark_to_market(pos_long, 108.0, trailing_cfg=cfg)
    assert pos_long.stop_loss == pytest.approx(106.92)
    assert pos_long.status == "open"

    # Breach ratcheted SL at 106.5: closes in profit with exit_reason='trailing_stop'
    svc.mark_to_market(pos_long, 106.5, trailing_cfg=cfg)
    assert pos_long.status == "closed"
    assert pos_long.exit_reason == "trailing_stop"
    assert pos_long.pnl_usdt > 0

    # Short side: price drops -10% to 90 -> SL ratchets down to 90 * 1.028 = 92.52
    svc.mark_to_market(pos_short, 90.0, trailing_cfg=cfg)
    assert pos_short.stop_loss == pytest.approx(92.52)
    svc.mark_to_market(pos_short, 93.0, trailing_cfg=cfg)
    assert pos_short.status == "closed"
    assert pos_short.exit_reason == "trailing_stop"
    assert pos_short.pnl_usdt > 0


def test_okx_deployment_enforces_okx_swap_universe_and_normalization(session):
    """OKX deployments always scan OKX SWAP universe (no Binance-only mismatch)."""
    from app.services.market_snapshot_service import MarketSnapshotService

    dep_okx = _make_rsi_deployment(session, symbols=["BTC/USDT"])
    dep_okx.broker_provider = "okx"
    dsl_binance = {"universe": {"mode": "dynamic_screener", "exchange": "binance"}}
    assert LiveDSLStrategyRunner._resolve_universe_exchange(dep_okx, dsl_binance) == "okx"

    dep_paper = _make_rsi_deployment(session, symbols=["BTC/USDT"])
    dep_paper.broker_provider = "paper"
    assert LiveDSLStrategyRunner._resolve_universe_exchange(dep_paper, dsl_binance) == "binance"
    assert LiveDSLStrategyRunner._resolve_universe_exchange(
        dep_paper, {"universe": {"mode": "dynamic_screener", "exchange": "okx"}}
    ) == "okx"

    fake_okx_payload = {
        "code": "0",
        "data": [
            {
                "instId": "SOL-USDT-SWAP",
                "last": "150.0",
                "open24h": "140.0",
                "high24h": "155.0",
                "low24h": "138.0",
                "bidPx": "149.98",
                "askPx": "150.02",
                "volCcy24h": "2000000",
                "ts": "1798628000000",
            },
            {
                "instId": "BTC-USD-SWAP",  # inverse contract should be ignored
                "last": "50000.0",
                "open24h": "49000.0",
                "volCcy24h": "100",
            },
        ],
    }
    svc = MarketSnapshotService()
    with patch.object(MarketSnapshotService, "_rest_get_json", return_value=fake_okx_payload):
        items = svc._fetch_okx_swap_rest_tickers()
    assert len(items) == 1
    assert items[0]["symbol"] == "SOL/USDT"
    assert items[0]["exchange"] == "okx"
    assert items[0]["funding_rate"] is not None
    assert items[0]["quote_volume_24h"] == pytest.approx(300_000_000.0)
