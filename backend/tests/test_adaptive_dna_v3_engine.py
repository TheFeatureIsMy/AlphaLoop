"""Unit and integration tests for Adaptive DNA v3 (`adaptive_dna_v3_1h`) self-growing engine."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pandas as pd
import pytest

from app.domain.paper_signal import PaperSignalPosition
from app.models.v3_execution import StrategyDeployment
from app.services.adaptive_dna_v3_engine import (
    _funding_window_mins,
    classify_macro_regime,
    compute_bandit_weight,
    compute_dd_multiplier,
    compute_macro_multiplier,
    evaluate_adaptive_dna_1h_signals,
    evaluate_position_step,
)
from app.services.dsl_validator import DSLValidator
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.paper_signal_service import (
    PaperSignalService,
    apply_execution_slippage,
    calc_liquidation_price,
    round_price,
)
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.strategy_presets import (
    CRYPTO_ADAPTIVE_DNA_V3_1H_DSL,
    CRYPTO_CORE_SATELLITE_PRESETS,
)


def _make_1h_df(
    closes: list[float],
    *,
    qvs: list[float] | None = None,
    tqv_ratio: float = 0.56,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> pd.DataFrame:
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    n = len(closes)
    for i, c in enumerate(closes):
        ts = start + timedelta(hours=i)
        o = closes[i - 1] if i > 0 else c
        h = highs[i] if highs is not None else max(o, c) * 1.01
        l = lows[i] if lows is not None else min(o, c) * 0.99
        qv = qvs[i] if qvs is not None else 2_000_000.0
        tqv = qv * tqv_ratio
        rows.append({
            "open_time": int(ts.timestamp() * 1000),
            "timestamp": ts.isoformat(),
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "volume": float(qv / max(c, 1e-9)),
            "quote_volume": float(qv),
            "taker_buy_quote_volume": float(tqv),
        })
    return pd.DataFrame(rows)


def test_preset_and_dsl_validation():
    keys = [p["key"] for p in CRYPTO_CORE_SATELLITE_PRESETS]
    assert "crypto_adaptive_dna_v3_1h" in keys
    assert CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["engine_profile"] == "adaptive_dna_v3_1h"
    assert CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["risk"]["leverage"] == 2.0
    assert CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["risk"]["max_open_trades"] == 6
    assert CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["risk"]["trailing_stop"] is False
    report = DSLValidator().validate(CRYPTO_ADAPTIVE_DNA_V3_1H_DSL)
    assert report.valid is True
    assert report.error_count == 0


def test_funding_window_mins_exact_timestamps_across_intervals():
    now_ms = 1_700_000_000_000
    h = 3_600_000
    # Mix of 1h, 4h, 8h funding settlements plus a stale 50h-old -95bp outlier
    fr_hist = [
        (now_ms - 50 * h, -95.0),  # stale (>36h) — MUST be ignored!
        (now_ms - 30 * h, -28.0),  # inside 36h, outside 24h
        (now_ms - 18 * h, -14.0),  # inside 24h
        (now_ms - 4 * h, -6.0),    # inside 24h
        (now_ms - 1 * h, -3.0),    # 1h settlement coin
    ]
    min_24h, min_36h = _funding_window_mins(fr_hist, cur_fb_bps=-2.0, now_ts_ms=now_ms)
    assert min_24h == pytest.approx(-14.0)
    assert min_36h == pytest.approx(-28.0)


def test_micro_cap_price_precision_and_no_global_trailing_override(session):
    # Micro-cap meme prices (<$0.001) must never truncate SL/slippage/liquidation to 0 or entry
    px = 0.0000045
    entry_px = apply_execution_slippage(px, "long", is_entry=True)
    assert entry_px > px
    sl_px = round_price(entry_px * 0.93)
    assert 0.0 < sl_px < entry_px
    liq_px = calc_liquidation_price("long", entry_px, 2.0)
    assert liq_px is not None and 0.0 < liq_px < sl_px

    tiny_px = 0.00000042
    assert apply_execution_slippage(tiny_px, "short", is_entry=True) > 0.0

    # Even if a legacy live DB snapshot has trailing_stop=True, Paper MTM must not override
    # per-engine trailing stops on adaptive_dna_v3_1h or apex_512_monster_4h.
    legacy_dsl = dict(CRYPTO_ADAPTIVE_DNA_V3_1H_DSL)
    legacy_dsl["risk"] = {**legacy_dsl["risk"], "trailing_stop": True}
    dep = StrategyDeployment(
        name="Legacy Trailing Guard",
        symbols=[],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=1000.0,
        dsl_snapshot=legacy_dsl,
    )
    session.add(dep)
    session.commit()
    session.refresh(dep)

    dummy_pos = PaperSignalPosition(
        symbol="ETH/USDT",
        side="long",
        source_type=f"deployment:{dep.id}",
        entry_price=3000.0,
        current_price=3000.0,
        size_usdt=500.0,
        status="open",
    )
    cfg_map = PaperSignalService(session)._load_deployment_trailing_configs([dummy_pos])
    assert cfg_map == {}


@pytest.mark.asyncio
async def test_authoritative_futures_price_ignores_spot_basis_quote(session):
    broker = PaperBrokerService()
    # Spot quote is 5% higher than Futures price on a squeezed negative-funding coin
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"symbol": "SQZ/USDT", "price": 1.05}),
    ):
        res = await broker.place_paper_order(
            session,
            tenant_id=None,
            symbol="SQZ/USDT",
            side="buy",
            qty=100.0,
            limit_price=1.00,
            stop_loss=0.93,
            take_profit=1.28,
            source_type="deployment:99",
            leverage=2.0,
            margin_mode="isolated",
            authoritative_price=True,
        )
    # Must fill near Futures 1.00 (+5bp slippage = 1.0005), NOT Spot 1.05!
    assert float(res["fill_price"]) == pytest.approx(1.0005, abs=1e-4)


def test_macro_regime_classifier_and_multipliers():
    assert classify_macro_regime(btc_1d_pct=5.2, btc_7d_pct=1.0, alt_up10_pct=4.0, alt_dn10_pct=2.0) == "TRANSITION"
    assert classify_macro_regime(btc_1d_pct=0.5, btc_7d_pct=-1.0, alt_up10_pct=9.5, alt_dn10_pct=9.0) == "TRANSITION"
    assert classify_macro_regime(btc_1d_pct=-1.2, btc_7d_pct=-8.5, alt_up10_pct=2.0, alt_dn10_pct=12.0) == "BEAR_FLUSH"
    assert classify_macro_regime(btc_1d_pct=1.5, btc_7d_pct=6.0, alt_up10_pct=14.0, alt_dn10_pct=2.0) == "ALT_MANIA"
    assert classify_macro_regime(btc_1d_pct=0.4, btc_7d_pct=1.2, alt_up10_pct=4.0, alt_dn10_pct=3.0) == "CALM_ROTATION"

    assert compute_macro_multiplier("TRANSITION", "E1_SQZ_L", "LONG") == 0.50
    assert compute_macro_multiplier("TRANSITION", "E3_DIST_S", "SHORT") == 0.75
    assert compute_macro_multiplier("ALT_MANIA", "E4_FLOW_S", "SHORT") == 0.45
    assert compute_macro_multiplier("BEAR_FLUSH", "E4_FLOW_S", "SHORT") == 1.25
    assert compute_dd_multiplier(4.0) == 1.0
    assert compute_dd_multiplier(10.0) == 0.65
    assert compute_dd_multiplier(18.0) == 0.45


def test_online_bandit_auto_freeze_and_shadow_auto_thaw():
    # Cold start (<8 samples) stays active at 1.0
    w0, sh0, _, _ = compute_bandit_weight([-5.0, -5.0, 12.0], is_shadow=False, loss_streak=0)
    assert w0 == 1.0 and sh0 is False

    # Poor rolling PF (<0.85) triggers automatic freeze into Shadow Mode (0.0 weight)
    bad_hist = [-6.0, -6.0, -6.0, 5.0, -6.0, -6.0, 4.0, -6.0, -6.0, 3.0]
    w_frz, sh_frz, _, pf_bad = compute_bandit_weight(bad_hist, is_shadow=False, loss_streak=2)
    assert w_frz == 0.0 and sh_frz is True and pf_bad < 0.85

    # Remains frozen while shadow virtual trades stay weak
    w_still, sh_still, _, _ = compute_bandit_weight(bad_hist + [-4.0], is_shadow=True, loss_streak=3)
    assert w_still == 0.0 and sh_still is True

    # Auto-thaws back to 0.75x once trailing 10 virtual shadow trades recover PF >= 1.15
    recovered = bad_hist + [15.0, -5.0, 18.0, -5.0, 14.0, -4.0, 12.0, -5.0, 10.0, 8.0]
    w_thaw, sh_thaw, streak_thaw, pf_rec = compute_bandit_weight(recovered, is_shadow=True, loss_streak=3)
    assert w_thaw == 0.75 and sh_thaw is False and streak_thaw == 0 and pf_rec >= 1.15


def test_e1_squeeze_long_and_e3_distribution_short_with_anti_harvest_guards():
    # Build E1 Squeeze Ignition Long: calm base for 75 bars, then +45% 24h rally with 10x 4h vol surge & positive CVD
    closes = [1.0] * 70 + [1.0 + 0.02 * i for i in range(25)] + [1.48, 1.50]
    qvs = [400_000.0] * 70 + [1_500_000.0] * 20 + [5_000_000.0] * 7
    df_long = _make_1h_df(closes, qvs=qvs, tqv_ratio=0.62)
    sigs_l = evaluate_adaptive_dna_1h_signals(df_long, funding_bps=-12.0, age_h=500.0, eval_idx=-2)
    assert any(s["engine"] == "E1_SQZ_L" and s["side"] == "LONG" for s in sigs_l)

    # Build E3 Syndicate Distribution Short: 84 bars (>=80 min), 72h +110% pump peaking at 2.12,
    # then dropped -17% to 1.76 below EMA20, CVD < -2%
    closes_s = [1.0] * 40 + [1.0 + 0.03 * i for i in range(36)] + [2.05, 2.02, 1.98, 1.92, 1.85, 1.80, 1.76, 1.75]
    highs_s = [c * 1.03 for c in closes_s]
    highs_s[75] = 2.12
    qvs_s = [2_000_000.0] * len(closes_s)
    df_short = _make_1h_df(closes_s, qvs=qvs_s, tqv_ratio=0.45, highs=highs_s)

    # Anti-harvest guard: new listing (age 24h <= 48h) MUST NOT trigger E3 short!
    sigs_new = evaluate_adaptive_dna_1h_signals(
        df_short, funding_bps=-6.0, funding_min_36h=-22.0, age_h=24.0, eval_idx=-2,
    )
    assert not any(s["engine"] == "E3_DIST_S" for s in sigs_new)

    # Mature listing (age 200h) with funding snapping back from -22bp to -6bp triggers E3_DIST_S!
    sigs_mat = evaluate_adaptive_dna_1h_signals(
        df_short, funding_bps=-6.0, funding_min_36h=-22.0, age_h=200.0, eval_idx=-2,
    )
    assert any(s["engine"] == "E3_DIST_S" and s["side"] == "SHORT" for s in sigs_mat)

    # E6 High-Liquidity Dragon-1 Breakout Long (>= $200M) + E8 Deep Neg-Funding Continuation Long
    closes_e6 = [1.0] * 60 + [1.0 + 0.004 * i for i in range(25)] + [1.14, 1.16, 1.22, 1.25]
    qvs_e6 = [2_000_000.0] * 60 + [10_000_000.0] * 25 + [45_000_000.0] * 4
    df_e6 = _make_1h_df(closes_e6, qvs=qvs_e6, tqv_ratio=0.58)
    sigs_e6 = evaluate_adaptive_dna_1h_signals(df_e6, funding_bps=-10.0, age_h=400.0, eval_idx=-2)
    assert any(s["engine"] == "E6_LEADER_L" and s["side"] == "LONG" for s in sigs_e6)
    assert any(s["engine"] == "E8_MOM_CONT_L" and s["side"] == "LONG" for s in sigs_e6)

    # E7 Fast Parabolic Climax Fade Short (age > 72h & funding > -5bp anti-squeeze guard)
    closes_e7 = [1.0] * 80 + [1.05, 1.12, 1.32, 1.28, 1.27]
    df_e7 = _make_1h_df(closes_e7, qvs=[2_500_000.0] * len(closes_e7), tqv_ratio=0.45)
    sigs_e7_ok = evaluate_adaptive_dna_1h_signals(df_e7, funding_bps=1.0, age_h=300.0, eval_idx=-2)
    assert any(s["engine"] == "E7_CLIMAX4H_S" and s["side"] == "SHORT" for s in sigs_e7_ok)
    # Blocked when funding <= -5bp (active short squeeze!)
    sigs_e7_blk = evaluate_adaptive_dna_1h_signals(df_e7, funding_bps=-12.0, age_h=300.0, eval_idx=-2)
    assert not any(s["engine"] == "E7_CLIMAX4H_S" for s in sigs_e7_blk)


def test_position_step_trailing_ratchet_and_time_exit():
    t0 = 1_700_000_000_000
    st = {
        "side": "LONG",
        "entry_price": 1.0,
        "entry_ts_ms": t0,
        "sl_pct": 7.0,
        "tp_pct": 28.0,
        "trail_act_pct": 12.0,
        "trail_dist_pct": 6.0,
        "max_h": 24,
        "best_fav_pct": 0.0,
        "cur_sl_ret": -7.0,
    }
    # Rally +15% -> activates trailing stop at +9% (1.09)
    step1 = evaluate_position_step(st, live_price=1.15, now_ts_ms=t0 + 2 * 3_600_000)
    assert step1["exit"] is False
    assert step1["new_stop_loss"] == pytest.approx(1.09, abs=1e-4)

    # Pullback to 1.08 -> triggers TRAIL exit in profit!
    step2 = evaluate_position_step(step1["updated_state"], live_price=1.08, now_ts_ms=t0 + 3 * 3_600_000)
    assert step2["exit"] is True
    assert step2["reason"] == "TRAIL"
    assert step2["ret_pct"] > 7.5

    # Timeout exit after 24h
    step_t = evaluate_position_step(st, live_price=1.02, now_ts_ms=t0 + 25 * 3_600_000)
    assert step_t["exit"] is True
    assert step_t["reason"] == "TIME"


@pytest.mark.asyncio
async def test_live_dsl_runner_dispatches_adaptive_dna_v3_and_executes(session):
    dep = StrategyDeployment(
        name="Adaptive DNA v3 Test",
        symbols=[],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=1000.0,
        risk_per_trade_pct=1.0,
        max_open_positions=6,
        stop_loss_pct=8.0,
        take_profit_pct=28.0,
        dsl_snapshot=dict(CRYPTO_ADAPTIVE_DNA_V3_1H_DSL),
    )
    session.add(dep)
    session.commit()
    session.refresh(dep)

    closes = [1.0] * 70 + [1.0 + 0.02 * i for i in range(25)] + [1.48, 1.50]
    qvs = [400_000.0] * 70 + [1_500_000.0] * 20 + [5_000_000.0] * 7
    df_sqz = _make_1h_df(closes, qvs=qvs, tqv_ratio=0.62)

    fake_tickers = {
        "BTCUSDT": {"last": 95_000.0, "qv_24h": 5e9, "chg_24h_pct": 1.0},
        "ETHUSDT": {"last": 3_400.0, "qv_24h": 2e9, "chg_24h_pct": 11.5},
        "MONSTERUSDT": {"last": 1.50, "qv_24h": 80_000_000.0, "chg_24h_pct": 48.0},
    }
    fake_fr = {"BTCUSDT": 0.0001, "ETHUSDT": 0.0001, "MONSTERUSDT": -0.0012}  # -12bp
    fake_onboard = {
        "BTCUSDT": 1_570_000_000_000,
        "ETHUSDT": 1_570_000_000_000,
        "MONSTERUSDT": 1_700_000_000_000,
    }
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    with (
        patch("app.services.providers.categories.cex.paper.market_data_bus.get_quote", new=AsyncMock(return_value={"price": 9.99})),
        patch("app.services.adaptive_dna_v3_engine._fetch_binance_fapi_batch_sync", return_value={"tickers": {"MONSTERUSDT": fake_tickers["MONSTERUSDT"]}, "all_crypto_tickers": fake_tickers, "funding": fake_fr}),
        patch("app.services.adaptive_dna_v3_engine._fetch_binance_onboard_map_sync", return_value=fake_onboard),
        patch("app.services.adaptive_dna_v3_engine._fetch_btc_1d_stats_sync", return_value={"btc_1d_pct": 1.2, "btc_7d_pct": 4.5}),
        patch("app.services.adaptive_dna_v3_engine._fetch_binance_1h_df_sync", return_value=df_sqz),
        patch("app.services.adaptive_dna_v3_engine._fetch_recent_funding_history_sync", return_value=[(now_ms - 8 * 3_600_000, -15.0), (now_ms - 4 * 3_600_000, -14.0)]),
    ):
        res = await LiveDSLStrategyRunner().evaluate_deployment(session, dep)
        session.commit()

    assert res["engine_profile"] == "adaptive_dna_v3_1h"
    assert res["universe_size"] == 3  # Includes BTC/ETH/MONSTER from all_crypto_tickers
    assert res["open_positions"] >= 1
    assert any(
        a["action"] == "entry"
        and a["symbol"] == "MONSTER/USDT"
        and a["engine"] in ("E1_SQZ_L", "E8_MOM_CONT_L")
        and a["executed"]
        for a in res["actions"]
    )
    assert dep.sidecar_metadata["adaptive_dna_state"]["macro_regime"] in ("ALT_MANIA", "CALM_ROTATION")

    open_row = (
        session.query(PaperSignalPosition)
        .filter(PaperSignalPosition.symbol == "MONSTER/USDT", PaperSignalPosition.status == "open")
        .one()
    )
    assert open_row.side == "long"
    # Filled near Futures 1.50 (+5bp slippage = 1.50075, not poisoned by mocked Spot 9.99!)
    assert float(open_row.entry_price) == pytest.approx(1.50075, abs=1e-4)
    assert float(open_row.stop_loss) < float(open_row.entry_price)
    assert float(open_row.take_profit) > float(open_row.entry_price)


def test_dna_dynamic_slot_margin_reclaims_idle_capital_with_cap():
    from app.services.adaptive_dna_v3_engine import (
        DEFAULT_MAX_SLOTS_PER_ENGINE,
        compute_dna_slot_margin,
    )

    assert DEFAULT_MAX_SLOTS_PER_ENGINE["E4_FLOW_S"] == 2
    # Suppose 2 weak E4 slots only used $240 total ($120 each), leaving $720 deployable across 4 remaining slots
    m_reclaimed = compute_dna_slot_margin(
        realized_eq=1000.0,
        used_margin=240.0,
        open_positions_count=2,
        max_positions=6,
        eff_mult=1.10,
    )
    # dynamic_slot = (960 - 240) / 4 = 180 -> 180 * 1.10 = 198 (higher than naive 166.67, capped <= 264)
    assert m_reclaimed == pytest.approx(198.0, abs=0.5)
    # Hard single-slot cap (<= 35% equity and <= 1.65 * equal_slot_base) protects against over-concentration
    m_last_slot = compute_dna_slot_margin(
        realized_eq=1000.0,
        used_margin=200.0,
        open_positions_count=5,
        max_positions=6,
        eff_mult=1.50,
    )
    assert m_last_slot <= 264.0

