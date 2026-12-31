"""Unit and integration tests for Adaptive DNA v5 (E9 + E3 funding guard),
Market-Neutral 7d Momentum L/S (`market_neutral_mom_24h`), and Macro 72h Donchian CTA (`macro_donchian_cta_4h`).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
import pytest

from app.domain.paper_signal import PaperSignalPosition
from app.models.v3_execution import StrategyDeployment
from app.services.adaptive_dna_v3_engine import evaluate_adaptive_dna_1h_signals
from app.services.dsl_validator import DSLValidator
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.macro_donchian_cta_engine import evaluate_macro_donchian_4h_signal
from app.services.market_neutral_mom_engine import compute_7d_mom_vol, select_market_neutral_targets
from app.services.strategy_presets import (
    CRYPTO_ADAPTIVE_DNA_V3_1H_DSL,
    CRYPTO_CORE_SATELLITE_PRESETS,
    CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL,
    CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL,
)


def _make_df(closes: list[float], *, hours_step: int = 4, qv_val: float = 15_000_000.0, tqv_ratio: float = 0.58) -> pd.DataFrame:
    start = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    rows = []
    for i, c in enumerate(closes):
        ts = start + timedelta(hours=i * hours_step)
        o = closes[i - 1] if i > 0 else c
        rows.append({
            "open_time": int(ts.timestamp() * 1000),
            "timestamp": ts.isoformat(),
            "open": float(o),
            "high": float(max(o, c) * 1.015),
            "low": float(min(o, c) * 0.985),
            "close": float(c),
            "volume": float(qv_val / max(c, 1e-9)),
            "quote_volume": float(qv_val),
            "taker_buy_quote_volume": float(qv_val * tqv_ratio),
        })
    return pd.DataFrame(rows)


def test_new_presets_validate_and_register():
    keys = [p["key"] for p in CRYPTO_CORE_SATELLITE_PRESETS]
    assert "crypto_market_neutral_mom_24h" in keys
    assert "crypto_macro_donchian_cta_4h" in keys
    assert "E9_CARRY_SQZ_L" in CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["adaptive_dna_config"]["engines"]

    validator = DSLValidator()
    for dsl in (CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL, CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL, CRYPTO_ADAPTIVE_DNA_V3_1H_DSL):
        rep = validator.validate(dsl)
        assert rep.valid is True, f"Failed: {rep.errors}"
        assert dsl["risk"]["trailing_stop"] is False


def test_adaptive_dna_v5_e9_carry_and_e3_funding_bleed_guard():
    # E9 Carry Squeeze Long triggers on deep -35bp funding + positive 4h momentum & CVD
    closes = [1.0] * 76 + [1.01, 1.03, 1.05, 1.08, 1.10, 1.11]
    df_1h = _make_df(closes, hours_step=1, qv_val=2_500_000.0, tqv_ratio=0.58)
    sigs = evaluate_adaptive_dna_1h_signals(df_1h, funding_bps=-35.0, age_h=400.0, eval_idx=-2)
    assert any(s["engine"] == "E9_CARRY_SQZ_L" and s["side"] == "LONG" for s in sigs)

    # E3 Distribution Short MUST BE BLOCKED when current funding is still deeply negative (-14bp),
    # preventing the -0.81%/trade funding bleed discovered in audit!
    closes_s = [1.0] * 40 + [1.0 + 0.03 * i for i in range(36)] + [2.05, 2.02, 1.98, 1.92, 1.85, 1.80, 1.76, 1.75]
    df_s = _make_df(closes_s, hours_step=1, qv_val=2_500_000.0, tqv_ratio=0.45)
    df_s.loc[75, "high"] = 2.12
    sigs_blocked = evaluate_adaptive_dna_1h_signals(df_s, funding_bps=-14.0, funding_min_36h=-30.0, age_h=200.0, eval_idx=-2)
    assert not any(s["engine"] == "E3_DIST_S" for s in sigs_blocked)
    sigs_allowed = evaluate_adaptive_dna_1h_signals(df_s, funding_bps=-4.0, funding_min_36h=-30.0, age_h=200.0, eval_idx=-2)
    assert any(s["engine"] == "E3_DIST_S" for s in sigs_allowed)


def test_market_neutral_ranking_dollar_neutral_and_turnover_buffer():
    # 10 coins ranked by 7d return
    metrics = {
        f"C{i}/USDT": {"ret_7d": -0.20 + i * 0.05, "vol_7d": 0.02 + (i % 3) * 0.01, "price": 10.0}
        for i in range(10)
    }
    # Top-2 Long / Bottom-2 Short with buffer=3; incumbent C7 (3rd best) stays inside top-3 buffer!
    tgts = select_market_neutral_targets(
        metrics,
        top_k=2,
        keep_buffer=3,
        current_longs={"C7/USDT"},
        current_shorts={"C2/USDT"},
        gross_leverage=1.5,
    )
    assert len(tgts) == 4
    longs = {s: t for s, t in tgts.items() if t["side"] == "long"}
    shorts = {s: t for s, t in tgts.items() if t["side"] == "short"}
    assert "C7/USDT" in longs  # retained by turnover buffer!
    assert "C9/USDT" in longs  # top momentum coin
    assert "C2/USDT" in shorts  # retained by turnover buffer!
    assert "C0/USDT" in shorts  # weakest coin
    # Strictly dollar-neutral: sum(long weights) == sum(short weights) == 0.75
    assert sum(t["weight"] for t in longs.values()) == pytest.approx(0.75, abs=1e-3)
    assert sum(t["weight"] for t in shorts.values()) == pytest.approx(0.75, abs=1e-3)


def test_macro_donchian_4h_long_and_short_signals():
    # Uptrend breaking 72h (18-bar) high
    up = [10.0 + 0.05 * i for i in range(70)] + [14.5, 14.6]
    df_up = _make_df(up, hours_step=4, qv_val=20_000_000.0, tqv_ratio=0.58)
    sig_l = evaluate_macro_donchian_4h_signal(df_up, funding_bps=1.0, eval_idx=-2)
    assert sig_l is not None and sig_l["side"] == "LONG"
    # Blocked when funding is overcrowded (+6bp > +3bp)
    assert evaluate_macro_donchian_4h_signal(df_up, funding_bps=6.0, eval_idx=-2) is None

    # Downtrend breaking 72h low
    dn = [20.0 - 0.08 * i for i in range(70)] + [13.5, 13.4]
    df_dn = _make_df(dn, hours_step=4, qv_val=20_000_000.0, tqv_ratio=0.42)
    sig_s = evaluate_macro_donchian_4h_signal(df_dn, funding_bps=0.5, eval_idx=-2)
    assert sig_s is not None and sig_s["side"] == "SHORT"
    # Blocked when funding <= -4bp (active short squeeze)
    assert evaluate_macro_donchian_4h_signal(df_dn, funding_bps=-8.0, eval_idx=-2) is None


@pytest.mark.asyncio
async def test_live_dsl_runner_dispatches_market_neutral_and_macro_cta(session):
    # 1. Market-Neutral integration
    dep_mn = StrategyDeployment(
        name="MN Test",
        symbols=[],
        timeframe="4h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=1000.0,
        max_open_positions=24,
        dsl_snapshot={
            **CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL,
            "mn_config": {"top_k": 2, "keep_buffer": 3, "min_qv_24h": 15e6, "lookback_bars": 42},
        },
    )
    session.add(dep_mn)
    session.commit()
    session.refresh(dep_mn)

    fake_tickers = {
        f"COIN{i}USDT": {"last": 10.0, "qv_24h": 40_000_000.0, "chg_24h_pct": float(i - 3)}
        for i in range(6)
    }

    def _fake_4h(bsym: str, limit: int = 50):
        idx = int(bsym.replace("COIN", "").replace("USDT", ""))
        slope = (idx - 2.5) * 0.04
        closes = [10.0 * (1.0 + slope * (k / 45.0)) + (0.05 if k % 2 == 0 else -0.05) for k in range(50)]
        return _make_df(closes, hours_step=4)

    with (
        patch("app.services.market_neutral_mom_engine._fetch_binance_fapi_batch_sync", return_value={"all_crypto_tickers": fake_tickers}),
        patch("app.services.market_neutral_mom_engine._fetch_binance_4h_df_sync", side_effect=_fake_4h),
    ):
        res_mn = await LiveDSLStrategyRunner().evaluate_deployment(session, dep_mn)
        session.commit()

    assert res_mn["engine_profile"] == "market_neutral_mom_24h"
    assert res_mn["open_positions"] == 4  # 2 longs + 2 shorts!
    mn_rows = session.query(PaperSignalPosition).filter(PaperSignalPosition.source_type == f"deployment:{dep_mn.id}").all()
    assert sum(1 for r in mn_rows if r.side == "long") == 2
    assert sum(1 for r in mn_rows if r.side == "short") == 2

    # 2. Macro Donchian CTA integration
    dep_cta = StrategyDeployment(
        name="CTA Test",
        symbols=[],
        timeframe="4h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        capital_budget=1000.0,
        max_open_positions=8,
        dsl_snapshot=dict(CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL),
    )
    session.add(dep_cta)
    session.commit()
    session.refresh(dep_cta)

    up_closes = [10.0 + 0.05 * i for i in range(70)] + [14.5, 14.6]
    df_up = _make_df(up_closes, hours_step=4, qv_val=25_000_000.0, tqv_ratio=0.60)
    with (
        patch("app.services.macro_donchian_cta_engine._fetch_binance_fapi_batch_sync", return_value={"all_crypto_tickers": {"SOLUSDT": {"last": 14.6, "qv_24h": 500_000_000.0}}, "funding": {"SOLUSDT": 0.0001}}),
        patch("app.services.macro_donchian_cta_engine._fetch_binance_4h_df_sync", return_value=df_up),
    ):
        res_cta = await LiveDSLStrategyRunner().evaluate_deployment(session, dep_cta)
        session.commit()

    assert res_cta["engine_profile"] == "macro_donchian_cta_4h"
    assert res_cta["open_positions"] == 1
    cta_row = session.query(PaperSignalPosition).filter(PaperSignalPosition.source_type == f"deployment:{dep_cta.id}").one()
    assert cta_row.symbol == "SOL/USDT" and cta_row.side == "long"
