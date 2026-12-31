"""Unit and integration tests for APEX 512-Perp 4h Cold-Coin Monster Rider engine."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pandas as pd
import pytest

from app.domain.paper_signal import PaperSignalPosition
from app.models.v3_execution import StrategyDeployment
from app.services.apex_monster_engine import (
    DEFAULT_APEX_LADDER as DEFAULT_LADDER,
    evaluate_apex_4h_entry,
    evaluate_apex_position_step,
    score_apex_candidate,
)
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.strategy_presets import (
    CRYPTO_APEX_512_MONSTER_4H_DSL,
    CRYPTO_CORE_SATELLITE_PRESETS,
)


def _make_apex_4h_df(
    *,
    n_bars: int = 135,
    base_px: float = 0.10,
    cold_qv_per_bar: float = 200_000.0,
    ignition_qv: float = 12_000_000.0,
    ignition_close_mult: float = 1.18,
    ignition_tqv_ratio: float = 0.62,
    prior_tqv_ratio: float = 0.55,
) -> pd.DataFrame:
    """Build synthetic 4h OHLCV+tqv DataFrame with a clean cold-coin awakening at eval_idx=-2."""
    start = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i in range(n_bars):
        ts = (start + timedelta(hours=4 * i)).isoformat()
        o = base_px
        h = base_px * 1.02
        l = base_px * 0.98
        c = base_px * 1.002
        qv = cold_qv_per_bar
        tqv = qv * prior_tqv_ratio
        if i == n_bars - 2:
            # Closed ignition breakout bar
            o = base_px
            l = base_px * 0.99
            c = base_px * ignition_close_mult
            h = c * 1.01
            qv = ignition_qv
            tqv = qv * ignition_tqv_ratio
        elif i == n_bars - 1:
            # Current unclosed bar
            o = base_px * ignition_close_mult
            h = o * 1.03
            l = o * 0.99
            c = o * 1.01
            qv = ignition_qv * 0.4
            tqv = qv * 0.55
        vol = qv / max(c, 1e-9)
        rows.append({
            "timestamp": ts,
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": vol,
            "quote_volume": qv,
            "taker_buy_quote_volume": tqv,
        })
    return pd.DataFrame(rows)


def test_apex_preset_registered():
    keys = [p["key"] for p in CRYPTO_CORE_SATELLITE_PRESETS]
    assert "crypto_apex_512_monster_4h" in keys
    assert CRYPTO_APEX_512_MONSTER_4H_DSL["symbols"] == []
    assert CRYPTO_APEX_512_MONSTER_4H_DSL["engine_profile"] == "apex_512_monster_4h"
    assert CRYPTO_APEX_512_MONSTER_4H_DSL["risk"]["trailing_stop"] is False
    assert CRYPTO_APEX_512_MONSTER_4H_DSL["risk"]["stoploss"] == -0.105
    assert CRYPTO_APEX_512_MONSTER_4H_DSL["risk"]["leverage"] == 2.0
    assert CRYPTO_APEX_512_MONSTER_4H_DSL["apex_config"]["pre_qv_max_m"] == 15.0


def test_evaluate_apex_4h_entry_passes_clean_cold_breakout():
    df = _make_apex_4h_df()
    res = evaluate_apex_4h_entry(df, funding_rate=-0.0004)
    assert res["signal"] is True
    assert res["reason"] == "apex_cold_breakout"
    assert res["surge"] >= 10.0
    assert res["cvd_24h"] >= 0.0
    assert res["pre_qv_d_m"] <= 8.0


def test_evaluate_apex_4h_entry_rejects_negative_cvd_distribution():
    # Negative taker buy delta over 24h => fake pump / sell-into-strength distribution
    df = _make_apex_4h_df(ignition_tqv_ratio=0.35, prior_tqv_ratio=0.40)
    res = evaluate_apex_4h_entry(df, funding_rate=0.0)
    assert res["signal"] is False
    assert res["reason"] == "negative_cvd_24h"


def test_evaluate_apex_4h_entry_rejects_high_funding_and_hot_coin():
    df_cold = _make_apex_4h_df()
    res_fr = evaluate_apex_4h_entry(df_cold, funding_rate=0.0012)
    assert res_fr["signal"] is False
    assert res_fr["reason"] == "crowded_funding"

    # Hot coin with $12M/day prior turnover ($2M per 4h bar) must be rejected
    df_hot = _make_apex_4h_df(cold_qv_per_bar=2_000_000.0, ignition_qv=150_000_000.0)
    res_hot = evaluate_apex_4h_entry(df_hot, funding_rate=0.0)
    assert res_hot["signal"] is False
    assert res_hot["reason"] == "not_cold_coin"


def test_score_apex_candidate_vetoes_retail_crowding_and_prioritizes_perp_only_scissors():
    ok_trap, reason_trap, _ = score_apex_candidate(
        is_perp_only=True,
        surge=50.0,
        oi_24h_pct=80.0,
        top_ls=1.6,
        ret_ls=2.35,
    )
    assert ok_trap is False
    assert reason_trap is not None and reason_trap.startswith("retail_fomo_trap")

    ok_perp, _, score_perp = score_apex_candidate(
        is_perp_only=True,
        surge=30.0,
        oi_24h_pct=65.0,
        top_ls=1.8,
        ret_ls=0.9,  # scissors = 2.0
    )
    ok_spot, _, score_spot = score_apex_candidate(
        is_perp_only=False,
        surge=30.0,
        oi_24h_pct=5.0,
        top_ls=1.0,
        ret_ls=1.2,
    )
    assert ok_perp is True and ok_spot is True
    assert score_perp > score_spot


def test_apex_position_step_ladder_breakeven_prog_climax_and_dud_eviction():
    # 1. 3x + 6x spike triggers ladder rungs 0 & 1 and enables breakeven lock
    st = {
        "entry_price": 1.0,
        "peak_h": 1.0,
        "peak_c": 1.0,
        "min_fr": 0.0,
        "lad_done": [False] * len(DEFAULT_LADDER),
        "be_lock": False,
        "bars_held": 0,
        "last_bar_ts": "2026-10-01T00:00:00+00:00",
    }
    step1 = evaluate_apex_position_step(
        st,
        live_price=6.2,
        closed_bar_high=6.2,
        closed_bar_close=5.8,
        closed_bar_ema9=3.0,
        closed_bar_ts="2026-10-01T04:00:00+00:00",
        funding_rate=-0.008,
    )
    assert len(step1["ladder_fills"]) == 2
    assert step1["ladder_fills"][0]["gain_thr"] == 2.0
    assert step1["ladder_fills"][1]["gain_thr"] == 5.0
    assert step1["updated_state"]["be_lock"] is True
    assert step1["full_exit"] is False

    # 2. On next 4h close: peak_c=5.8 -> gain 480% (in 4x..8x bucket => -24% climax trail => 5.8*0.76=4.408).
    #    Close drops to 4.10 -> triggers ProgClimax(-24%) full exit!
    step2 = evaluate_apex_position_step(
        step1["updated_state"],
        live_price=4.10,
        closed_bar_high=5.0,
        closed_bar_close=4.10,
        closed_bar_ema9=4.50,
        closed_bar_ts="2026-10-01T08:00:00+00:00",
        funding_rate=-0.002,
    )
    assert step2["full_exit"] is True
    assert step2["exit_reason"] == "apex_mid_trail_24pct"

    # 3. Funding rate exhaustion after deep negative squeeze (-0.8% -> +0.04% & close < EMA9)
    st_fr = dict(step1["updated_state"])
    st_fr["peak_c"] = 5.8
    step_fr = evaluate_apex_position_step(
        st_fr,
        live_price=5.0,
        closed_bar_high=5.5,
        closed_bar_close=5.0,  # only -13.8% off peak_c so ProgClimax does NOT trigger
        closed_bar_ema9=5.2,   # close < EMA9
        closed_bar_ts="2026-10-01T08:00:00+00:00",
        funding_rate=0.0004,   # snapped from -0.8% to >= -0.02%
    )
    assert step_fr["full_exit"] is True
    assert step_fr["exit_reason"] == "apex_fr_exhaustion"

    # 4. 40h (10 bars) dud eviction when peak_h < 1.10x
    st_dud = {
        "entry_price": 1.0,
        "peak_h": 1.08,
        "peak_c": 1.04,
        "min_fr": 0.0,
        "lad_done": [False] * len(DEFAULT_LADDER),
        "be_lock": False,
        "bars_held": 9,
        "last_bar_ts": "2026-10-02T12:00:00+00:00",
    }
    step_dud = evaluate_apex_position_step(
        st_dud,
        live_price=1.01,
        closed_bar_high=1.05,
        closed_bar_close=1.01,
        closed_bar_ema9=1.02,
        closed_bar_ts="2026-10-02T16:00:00+00:00",
        funding_rate=0.0,
    )
    assert step_dud["full_exit"] is True
    assert step_dud["exit_reason"] == "apex_dud_40h"


@pytest.mark.asyncio
async def test_paper_broker_partial_reduce_only_and_deployment_isolation(session):
    broker = PaperBrokerService()

    # Mock live quote to None so paper broker deterministically uses explicit limit_price in tests
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value=None),
    ):
        # Deployment 1 opens SHORT 1000 USDT on MAGMA/USDT
        await broker.place_paper_order(
            session,
            tenant_id=None,
            symbol="MAGMA/USDT",
            side="sell",
            qty=10_000.0,
            limit_price=0.10,
            source_type="deployment:1",
            leverage=5.0,
            margin_mode="isolated",
        )
        # Deployment 2 opens LONG 200 USDT on MAGMA/USDT — MUST NOT close deployment 1's short!
        await broker.place_paper_order(
            session,
            tenant_id=None,
            symbol="MAGMA/USDT",
            side="buy",
            qty=2_000.0,
            limit_price=0.10,
            source_type="deployment:2",
            leverage=1.5,
            margin_mode="isolated",
        )

        open_rows = (
            session.query(PaperSignalPosition)
            .filter(PaperSignalPosition.symbol == "MAGMA/USDT", PaperSignalPosition.status == "open")
            .all()
        )
        assert len(open_rows) == 2
        assert {r.source_type for r in open_rows} == {"deployment:1", "deployment:2"}

        # Deployment 2 takes 15% partial ladder profit at 3x (price 0.30, qty 300 of 2000)
        res_part = await broker.place_paper_order(
            session,
            tenant_id=None,
            symbol="MAGMA/USDT",
            side="sell",
            qty=300.0,
            limit_price=0.30,
            source_type="deployment:2",
            reduce_only=True,
            leverage=1.5,
            margin_mode="isolated",
        )
    assert res_part["partial_close"] is True
    # Entry had 5bps market slippage (0.10 -> 0.10005 => $200.10 notional; 85% remaining ~= $170.08)
    assert res_part["remaining_size_usdt"] == pytest.approx(170.08, abs=0.1)
    # 15% of ~200 entry notional = ~30 USD entry * +200% gain minus entry taker + exit maker fees ~= +59.93 USD
    assert res_part["realized_pnl"] == pytest.approx(59.93, abs=0.25)

    # Deployment 1's short must still be untouched and open; deployment 2 has 1 open + 1 closed partial row
    dep1_open = (
        session.query(PaperSignalPosition)
        .filter(PaperSignalPosition.source_type == "deployment:1", PaperSignalPosition.status == "open")
        .one()
    )
    assert dep1_open.size_usdt == pytest.approx(999.5, abs=0.6)

    dep2_open = (
        session.query(PaperSignalPosition)
        .filter(PaperSignalPosition.source_type == "deployment:2", PaperSignalPosition.status == "open")
        .one()
    )
    assert dep2_open.size_usdt == pytest.approx(170.08, abs=0.1)

    dep2_partial = (
        session.query(PaperSignalPosition)
        .filter(PaperSignalPosition.source_type == "deployment:2:partial", PaperSignalPosition.status == "closed")
        .one()
    )
    assert dep2_partial.exit_reason == "ladder_partial_tp"
    assert dep2_partial.pnl_usdt == pytest.approx(59.93, abs=0.25)


def test_binance_fapi_crypto_filter_excludes_tradfi_stock_contracts():
    from app.services.apex_monster_engine import is_pure_crypto_fapi_symbol_info

    # Pure Crypto USDT-M perpetuals -> ALLOWED
    assert is_pure_crypto_fapi_symbol_info({
        "symbol": "MAGMAUSDT", "status": "TRADING", "quoteAsset": "USDT",
        "contractType": "PERPETUAL", "underlyingType": "COIN", "underlyingSubType": ["Crypto"],
    }) is True
    assert is_pure_crypto_fapi_symbol_info({
        "symbol": "PEPEUSDT", "status": "TRADING", "quoteAsset": "USDT",
        "contractType": "PERPETUAL", "underlyingType": "COIN", "underlyingSubType": ["Meme", "Crypto"],
    }) is True

    # Binance TradFi Stock / Commodity / FX / Pre-IPO / Index contracts -> EXCLUDED!
    for bad in (
        {"symbol": "CYPHUSDT", "status": "TRADING", "quoteAsset": "USDT", "contractType": "TRADIFI_PERPETUAL", "underlyingType": "EQUITY", "underlyingSubType": ["TradFi"]},
        {"symbol": "TSLAUSDT", "status": "TRADING", "quoteAsset": "USDT", "contractType": "TRADIFI_PERPETUAL", "underlyingType": "EQUITY", "underlyingSubType": ["TradFi"]},
        {"symbol": "XIAOMIUSDT", "status": "TRADING", "quoteAsset": "USDT", "contractType": "TRADIFI_PERPETUAL", "underlyingType": "HK_EQUITY", "underlyingSubType": ["TradFi"]},
        {"symbol": "XAUUSDT", "status": "TRADING", "quoteAsset": "USDT", "contractType": "TRADIFI_PERPETUAL", "underlyingType": "COMMODITY", "underlyingSubType": ["TradFi"]},
        {"symbol": "OPENAIUSDT", "status": "TRADING", "quoteAsset": "USDT", "contractType": "TRADIFI_PERPETUAL", "underlyingType": "PREMARKET", "underlyingSubType": ["Pre-IPO", "TradFi"]},
        {"symbol": "BTCDOMUSDT", "status": "TRADING", "quoteAsset": "USDT", "contractType": "PERPETUAL", "underlyingType": "INDEX", "underlyingSubType": ["Index", "Crypto"]},
    ):
        assert is_pure_crypto_fapi_symbol_info(bad) is False, f"Must exclude {bad['symbol']}"


@pytest.mark.asyncio
async def test_live_dsl_runner_dispatches_apex_and_executes_entry_and_ladder(session):
    dep = StrategyDeployment(
        name="APEX Paper Test",
        symbols=["MAGMA/USDT"],
        timeframe="4h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=1000.0,
        risk_per_trade_pct=1.0,
        max_open_positions=10,
        stop_loss_pct=10.5,
        take_profit_pct=5000.0,
        dsl_snapshot=dict(CRYPTO_APEX_512_MONSTER_4H_DSL),
    )
    session.add(dep)
    session.commit()
    session.refresh(dep)

    btc_df = _make_apex_4h_df(base_px=90_000.0, cold_qv_per_bar=50_000_000.0, ignition_qv=50_000_000.0, ignition_close_mult=1.01)
    magma_df = _make_apex_4h_df(base_px=0.10, cold_qv_per_bar=200_000.0, ignition_qv=12_000_000.0, ignition_close_mult=1.18)

    fake_tickers = {
        "BTCUSDT": {"last": 91_000.0, "qv_24h": 5e9, "chg_24h_pct": 1.2},
        "MAGMAUSDT": {"last": 0.119, "qv_24h": 15_000_000.0, "chg_24h_pct": 18.0},
    }
    fake_fr = {"BTCUSDT": 0.0001, "MAGMAUSDT": -0.0005}
    fake_micro = {"oi_24h_pct": 65.0, "top_ls": 1.7, "ret_ls": 0.9, "scissors": 1.89}

    def _fake_df(bsym: str, limit: int = 140):
        return btc_df if bsym == "BTCUSDT" else magma_df

    with (
        patch("app.services.providers.categories.cex.paper.market_data_bus.get_quote", new=AsyncMock(return_value=None)),
        patch("app.services.apex_monster_engine._fetch_binance_spot_symbols_sync", return_value={"BTCUSDT"}),
        patch("app.services.apex_monster_engine._fetch_binance_fapi_batch_sync", return_value={"tickers": fake_tickers, "funding": fake_fr}),
        patch("app.services.apex_monster_engine._fetch_binance_4h_df_sync", side_effect=_fake_df),
        patch("app.services.apex_monster_engine._compute_alt_breadth_4h", return_value=0.18),
        patch("app.services.apex_monster_engine._fetch_binance_microstructure_sync", return_value=fake_micro),
    ):
        # Cycle 1: discovers Perp-Only cold awakening MAGMA/USDT and opens 1.35x weighted slot at 1.5x lev
        res1 = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
        session.commit()

    assert res1["engine_profile"] == "apex_512_monster_4h"
    assert res1["market_gate_ok"] is True
    assert res1["open_positions"] == 1
    assert any(a["action"] == "entry" and a["symbol"] == "MAGMA/USDT" and a["executed"] for a in res1["actions"])
    assert dep.sidecar_metadata["apex_state"]["universe_size"] == 2
    assert "MAGMA/USDT" in dep.sidecar_metadata["apex_state"]["positions"]

    # Cycle 2: MAGMA/USDT spikes 3.2x -> triggers 3x resting limit ladder partial sell + breakeven SL lock
    fake_tickers_spike = {
        "BTCUSDT": {"last": 91_000.0, "qv_24h": 5e9, "chg_24h_pct": 1.2},
        "MAGMAUSDT": {"last": 0.38, "qv_24h": 80_000_000.0, "chg_24h_pct": 220.0},
    }
    with (
        patch("app.services.providers.categories.cex.paper.market_data_bus.get_quote", new=AsyncMock(return_value=None)),
        patch("app.services.apex_monster_engine._fetch_binance_spot_symbols_sync", return_value={"BTCUSDT"}),
        patch("app.services.apex_monster_engine._fetch_binance_fapi_batch_sync", return_value={"tickers": fake_tickers_spike, "funding": fake_fr}),
        patch("app.services.apex_monster_engine._fetch_binance_4h_df_sync", side_effect=_fake_df),
        patch("app.services.apex_monster_engine._compute_alt_breadth_4h", return_value=0.20),
    ):
        res2 = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
        session.commit()

    assert any(a["action"] == "ladder_tp" and a["symbol"] == "MAGMA/USDT" and a["executed"] for a in res2["actions"])
    assert dep.sidecar_metadata["apex_state"]["positions"]["MAGMA/USDT"]["be_lock"] is True

    # Verify DB position had stop_loss raised to breakeven and a closed partial tranche row exists
    open_pos = (
        session.query(PaperSignalPosition)
        .filter(PaperSignalPosition.symbol == "MAGMA/USDT", PaperSignalPosition.status == "open")
        .one()
    )
    assert float(open_pos.stop_loss) == pytest.approx(float(open_pos.entry_price), abs=1e-5)
    closed_tranches = (
        session.query(PaperSignalPosition)
        .filter(PaperSignalPosition.symbol == "MAGMA/USDT", PaperSignalPosition.status == "closed")
        .all()
    )
    assert len(closed_tranches) == 1
    assert closed_tranches[0].exit_reason == "ladder_partial_tp"
    assert float(closed_tranches[0].pnl_usdt) > 0
