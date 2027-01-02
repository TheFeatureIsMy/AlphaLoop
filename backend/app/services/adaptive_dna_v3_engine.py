"""Adaptive DNA v3 Self-Growing Multi-Engine Crypto Perpetual Strategy (`adaptive_dna_v3_1h`).

Fuses empirical personal trading DNA (5,511 real futures trades) + monster-coin 4-stage lifecycle
microstructure across 550+ Binance pure-crypto USDT-M perpetuals:
  - 4 independent alpha sub-engines (E1 Squeeze Ignition Long, E2 Extreme Neg-Funding Long,
    E3 Syndicate Distribution Right-Shoulder Short, E4 Breakdown Active-Selling Short)
  - Hard anti-harvest firewall (bans new-listing shorts <48h/<72h, bans shorting active negative
    funding squeezes, bans falling-knife longs, zero averaging down, 48h per-symbol cooldown)
  - Live causal macro regime state machine (TRANSITION / BEAR_FLUSH / ALT_MANIA / CALM_ROTATION)
  - Online self-growth Bandit (20-trade rolling PF weight scaling + Shadow Mode auto-freeze &
    virtual-trade auto-thaw)
  - Anti-peak-to-zero protection (HWM drawdown auto-deleveraging + 3-SL-in-12h cooling lock +
    ATR-adaptive SL/TP/trailing stops).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.v3_execution import StrategyDeployment
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.apex_monster_engine import (
    _fetch_binance_fapi_batch_sync,
    _http_get_json,
    _to_binance_symbol,
    _to_slash_symbol,
    is_pure_crypto_fapi_symbol_info,
)
from app.services.ortho_micro_scorer import score_live_candidate_sync
from app.services.paper_signal_service import round_price
from app.services.risk_rules_service import RiskRulesService

logger = logging.getLogger(__name__)

ADAPTIVE_DNA_ENGINES = (
    "E1_SQZ_L",
    "E2_EXT_L",
    "E3_DIST_S",
    "E4_FLOW_S",
    "E6_LEADER_L",
    "E7_CLIMAX4H_S",
    "E8_MOM_CONT_L",
    "E9_CARRY_SQZ_L",
)

# Half-Kelly static quality multipliers derived strictly from 2024-2025 IS funding-aware edge
ADAPTIVE_DNA_KELLY_WEIGHTS: dict[str, float] = {
    "E1_SQZ_L": 1.25,
    "E2_EXT_L": 1.20,
    "E3_DIST_S": 1.10,
    "E4_FLOW_S": 0.70,
    "E6_LEADER_L": 1.10,
    "E7_CLIMAX4H_S": 0.90,
    "E8_MOM_CONT_L": 1.35,
    "E9_CARRY_SQZ_L": 1.25,
}

# Reserve majority of portfolio slots for high-payoff engines (E1/E3/E7/E9) so weak E4 never hogs all slots
DEFAULT_MAX_SLOTS_PER_ENGINE: dict[str, int] = {
    "E4_FLOW_S": 2,
}


def compute_dna_slot_margin(
    *,
    realized_eq: float,
    used_margin: float,
    open_positions_count: int,
    max_positions: int,
    eff_mult: float,
    reserve_frac: float = 0.04,
) -> float:
    """Allocate margin using remaining deployable capital across remaining empty slots.

    Prevents compounded discount multipliers (e.g. E4 Kelly 0.70 * dd_mult) from leaving
    50%+ equity permanently idle while enforcing a strict single-position risk ceiling.
    """
    if realized_eq <= 0 or max_positions <= 0:
        return 0.0
    deployable_total = realized_eq * max(0.5, 1.0 - float(reserve_frac))
    deployable_free = max(0.0, deployable_total - max(0.0, used_margin))
    if deployable_free < 15.0:
        return 0.0
    remaining_slots = max(1, int(max_positions) - max(0, int(open_positions_count)))
    equal_slot_base = deployable_total / float(max_positions)
    dynamic_slot_base = deployable_free / float(remaining_slots)
    per_slot_cap = min(deployable_free, equal_slot_base * 1.65, realized_eq * 0.35)
    target = max(equal_slot_base, dynamic_slot_base) * float(eff_mult)
    alloc = min(per_slot_cap, target)
    return round(alloc, 2) if alloc >= 15.0 else 0.0

EXCLUDED_STABLES = frozenset({
    "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "USDPUSDT", "BUSDUSDT", "USDEUSDT",
})

# Lightweight process-level caches (bounded REST weight)
_ONBOARD_CACHE_TS: float = 0.0
_ONBOARD_MAP_MS: dict[str, int] = {}
_BTC_1D_CACHE_TS: float = 0.0
_BTC_1D_STATS: dict[str, float] = {}


# ---------------------------------------------------------------------------
# Pure Deterministic Core Functions (Unit-Tested & Zero-Lookahead)
# ---------------------------------------------------------------------------

def classify_macro_regime(
    *,
    btc_1d_pct: float,
    btc_7d_pct: float,
    alt_up10_pct: float,
    alt_dn10_pct: float,
    alt_qv_jump: float = 1.0,
) -> str:
    """Classify macro crypto regime from closed/causal market breadth and BTC returns."""
    is_transition = (
        abs(btc_1d_pct) >= 4.5
        or alt_qv_jump >= 1.85
        or (alt_up10_pct >= 8.0 and alt_dn10_pct >= 8.0)
    )
    if is_transition:
        return "TRANSITION"
    if btc_7d_pct <= -6.0 or (alt_dn10_pct >= 10.0 and alt_dn10_pct > alt_up10_pct * 1.5):
        return "BEAR_FLUSH"
    if alt_up10_pct >= 10.0:
        return "ALT_MANIA"
    return "CALM_ROTATION"


def compute_macro_multiplier(regime_state: str, engine_id: str, side: str) -> float:
    """Compute regime-adaptive sizing multiplier for (regime, engine, side)."""
    if regime_state == "TRANSITION":
        return 0.75 if engine_id == "E3_DIST_S" else 0.50
    if regime_state == "ALT_MANIA":
        if side == "LONG":
            return 1.25
        return 1.10 if engine_id == "E3_DIST_S" else 0.45
    if regime_state == "BEAR_FLUSH":
        if side == "SHORT":
            return 1.25
        return 0.65
    # CALM_ROTATION
    return 1.05


def compute_bandit_weight(
    history: list[float],
    *,
    is_shadow: bool,
    loss_streak: int,
    min_samples: int = 8,
    freeze_pf: float = 0.85,
    thaw_pf: float = 1.15,
    freeze_streak: int = 5,
) -> tuple[float, bool, int, float]:
    """Evaluate online Bandit weight & Shadow Mode auto-freeze / auto-thaw state.

    Returns: (weight, next_is_shadow, next_loss_streak, rolling_pf).
    """
    vals = [float(x) for x in history[-20:]]
    if len(vals) < min_samples:
        gp = sum(x for x in vals if x > 0)
        gl = -sum(x for x in vals if x < 0)
        pf_cur = round(gp / max(1e-6, gl), 2) if vals else 1.0
        return 1.0, False, int(loss_streak), min(pf_cur, 9.99)

    gp = sum(x for x in vals if x > 0)
    gl = -sum(x for x in vals if x < 0)
    pf = gp / max(1e-6, gl)
    pf_display = round(min(pf, 9.99), 2)

    if is_shadow:
        recent10 = vals[-10:]
        gp10 = sum(x for x in recent10 if x > 0)
        gl10 = -sum(x for x in recent10 if x < 0)
        pf10 = gp10 / max(1e-6, gl10)
        if pf10 >= thaw_pf:
            return 0.75, False, 0, round(min(pf10, 9.99), 2)
        return 0.0, True, int(loss_streak), pf_display

    if pf < freeze_pf or int(loss_streak) >= freeze_streak:
        return 0.0, True, int(loss_streak), pf_display

    weight = float(np.clip(0.50 + 0.55 * pf, 0.60, 1.45))
    return round(weight, 3), False, int(loss_streak), pf_display


def compute_dd_multiplier(current_dd_pct: float) -> float:
    """Anti-Peak-to-Zero high-watermark drawdown deleveraging multiplier."""
    if current_dd_pct >= 15.0:
        return 0.45
    if current_dd_pct >= 8.0:
        return 0.65
    return 1.0


def evaluate_adaptive_dna_1h_signals(
    df: pd.DataFrame,
    *,
    funding_bps: float | None,
    funding_min_24h: float | None = None,
    funding_min_36h: float | None = None,
    age_h: float = 999.0,
    engines_allowed: set[str] | None = None,
    eval_idx: int = -2,
) -> list[dict[str, Any]]:
    """Evaluate all 4 Adaptive DNA v3 engines on a closed 1h OHLCV+tqv DataFrame.

    Returns list of triggered signal dicts sorted by priority descending.
    """
    if df is None or len(df) < 80:
        return []

    k = eval_idx if eval_idx >= 0 else len(df) + eval_idx
    if k < 72 or k >= len(df):
        return []

    c_s = df["close"].astype(float)
    h_s = df["high"].astype(float)
    l_s = df["low"].astype(float)
    qv_s = df["quote_volume"].astype(float) if "quote_volume" in df.columns else (c_s * df["volume"].astype(float))
    tqv_s = (
        df["taker_buy_quote_volume"].astype(float)
        if "taker_buy_quote_volume" in df.columns
        else (qv_s * 0.5)
    )

    ema20 = c_s.ewm(span=20, adjust=False).mean().iloc[k]
    ema60 = c_s.ewm(span=60, adjust=False).mean().iloc[k]
    delta = c_s.diff()
    gain = delta.clip(lower=0).ewm(alpha=1.0 / 14.0, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1.0 / 14.0, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi14 = float((100.0 - 100.0 / (1.0 + rs)).iloc[k])

    tr = pd.concat([(h_s - l_s), (h_s - c_s.shift(1)).abs(), (l_s - c_s.shift(1)).abs()], axis=1).max(axis=1)
    atr_pct = float((tr.rolling(14).mean() / c_s * 100.0).iloc[k])
    if np.isnan(atr_pct) or atr_pct <= 0:
        atr_pct = 2.5

    qv_24h = float(qv_s.iloc[max(0, k - 23) : k + 1].sum())
    qv_4h_s = qv_s.rolling(4).sum()
    qv_4h = float(qv_4h_s.iloc[k])
    qv_4h_med7d = float(qv_4h_s.shift(1).rolling(min(168, k), min_periods=24).median().iloc[k])
    vol_surge_4h = (qv_4h / qv_4h_med7d) if (qv_4h_med7d > 0 and not np.isnan(qv_4h_med7d)) else 0.0

    net_delta_4h = float((2.0 * tqv_s - qv_s).iloc[max(0, k - 3) : k + 1].sum())
    cvd_4h = net_delta_4h / max(qv_4h, 1.0)
    net_delta_24h = float((2.0 * tqv_s - qv_s).iloc[max(0, k - 23) : k + 1].sum())
    cvd_24h = net_delta_24h / max(qv_24h, 1.0)

    c_now = float(c_s.iloc[k])
    o_now = float(df["open"].astype(float).iloc[k])
    c_1h = float(c_s.iloc[k - 1])
    c_4h = float(c_s.iloc[k - 4])
    c_24h = float(c_s.iloc[k - 24])
    ret_1h = ((c_now / c_1h) - 1.0) * 100.0 if c_1h > 0 else 0.0
    ret_4h = ((c_now / c_4h) - 1.0) * 100.0 if c_4h > 0 else 0.0
    ret_24h = ((c_now / c_24h) - 1.0) * 100.0 if c_24h > 0 else 0.0
    dist_ema20_pct = ((c_now / float(ema20)) - 1.0) * 100.0 if float(ema20) > 0 else 0.0

    hi_24h_prev = float(h_s.iloc[max(0, k - 24) : k].max())
    hi_72h = float(h_s.iloc[k - 71 : k + 1].max())
    lo_72h = float(l_s.iloc[k - 71 : k + 1].min())
    pump_72h_pct = ((hi_72h / lo_72h) - 1.0) * 100.0 if lo_72h > 0 else 0.0
    dd_72h_pct = ((c_now / hi_72h) - 1.0) * 100.0 if hi_72h > 0 else 0.0

    bar_ts = str(df["timestamp"].iloc[k]) if "timestamp" in df.columns else str(k)
    allowed = engines_allowed if engines_allowed is not None else set(ADAPTIVE_DNA_ENGINES)
    fb = funding_bps
    fb24 = funding_min_24h if funding_min_24h is not None else fb
    fb36 = funding_min_36h if funding_min_36h is not None else fb24

    base_metrics = {
        "bar_ts": bar_ts,
        "close": round(c_now, 8),
        "qv_24h_m": round(qv_24h / 1e6, 2),
        "ret_4h": round(ret_4h, 2),
        "ret_24h": round(ret_24h, 2),
        "vol_surge_4h": round(vol_surge_4h, 2),
        "cvd_4h": round(cvd_4h, 4),
        "rsi14": round(rsi14, 1) if not np.isnan(rsi14) else None,
        "atr_pct": round(atr_pct, 2),
        "funding_bps": round(fb, 2) if fb is not None else None,
        "funding_min_36h": round(fb36, 2) if fb36 is not None else None,
        "pump_72h_pct": round(pump_72h_pct, 1),
        "dd_72h_pct": round(dd_72h_pct, 1),
        "age_h": round(age_h, 1),
    }

    out: list[dict[str, Any]] = []

    # E1: Squeeze Ignition Long
    if (
        "E1_SQZ_L" in allowed
        and qv_24h >= 30e6
        and (25.0 <= ret_24h <= 80.0)
        and vol_surge_4h >= 8.0
        and fb is not None and fb <= -5.0
        and c_now > float(ema20)
        and cvd_4h >= 0.0
    ):
        sl_pct = round(float(np.clip(2.4 * atr_pct, 6.0, 9.0)), 2)
        tp_pct = round(float(np.clip(9.0 * atr_pct, 26.0, 42.0)), 2)
        out.append({
            "engine": "E1_SQZ_L",
            "side": "LONG",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 14.0,
            "trail_dist_pct": 6.5,
            "max_h": 32,
            "priority": round(vol_surge_4h + abs(fb), 2),
            **base_metrics,
        })

    # E2: Extreme Negative Funding Squeeze Long
    if (
        "E2_EXT_L" in allowed
        and qv_24h >= 30e6
        and ret_24h >= 20.0
        and fb is not None and fb <= -20.0
        and (not np.isnan(rsi14) and rsi14 >= 60.0)
        and c_now > float(ema20)
        and cvd_4h >= 0.0
    ):
        sl_pct = round(float(np.clip(2.4 * atr_pct, 6.0, 9.0)), 2)
        tp_pct = round(float(np.clip(9.0 * atr_pct, 24.0, 38.0)), 2)
        out.append({
            "engine": "E2_EXT_L",
            "side": "LONG",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 12.0,
            "trail_dist_pct": 5.5,
            "max_h": 28,
            "priority": round(abs(fb) * 2.0 + ret_24h, 2),
            **base_metrics,
        })

    # E3: Syndicate Distribution Right-Shoulder Short
    # Anti-harvest: age > 48h AND funding normalized (>= -6bp) to eliminate -0.81%/trade funding bleed!
    if (
        "E3_DIST_S" in allowed
        and age_h > 48.0
        and qv_24h >= 30e6
        and pump_72h_pct >= 75.0
        and fb36 is not None and fb36 <= -10.0
        and fb is not None and fb >= fb36 + 5.0 and fb >= -6.0
        and c_now < float(ema20)
        and (-25.0 <= dd_72h_pct <= -10.0)
        and cvd_4h <= -0.015
    ):
        sl_pct = round(float(np.clip(3.2 * atr_pct, 9.5, 12.5)), 2)
        tp_pct = round(float(np.clip(11.0 * atr_pct, 32.0, 42.0)), 2)
        out.append({
            "engine": "E3_DIST_S",
            "side": "SHORT",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 16.0,
            "trail_dist_pct": 7.0,
            "max_h": 84,
            "priority": round(pump_72h_pct + abs(fb36), 2),
            **base_metrics,
        })

    # E4: Breakdown Active-Selling Short (Anti-harvest: age > 72h & no negative funding squeeze!)
    if (
        "E4_FLOW_S" in allowed
        and age_h > 72.0
        and qv_24h >= 20e6
        and (fb is None or fb > -5.0)
        and (fb24 is None or fb24 > -12.0)
        and ret_24h <= 12.0
        and ret_4h <= -4.0
        and c_now < float(ema20)
        and c_now < float(ema60)
        and cvd_4h <= -0.05
        and vol_surge_4h >= 2.5
    ):
        sl_pct = round(float(np.clip(2.0 * atr_pct, 5.0, 7.5)), 2)
        tp_pct = round(float(np.clip(6.0 * atr_pct, 15.0, 22.0)), 2)
        out.append({
            "engine": "E4_FLOW_S",
            "side": "SHORT",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 9.0,
            "trail_dist_pct": 4.5,
            "max_h": 18,
            "priority": round(vol_surge_4h * 5.0 + abs(cvd_4h) * 100.0, 2),
            **base_metrics,
        })

    # E6: High-Liquidity Dragon-1 Breakout Long (>= $200M, skips $50M-$200M bleed zone)
    if (
        "E6_LEADER_L" in allowed
        and qv_24h >= 200e6
        and (10.0 <= ret_24h <= 65.0)
        and vol_surge_4h >= 4.0
        and c_now > hi_24h_prev
        and c_now > float(ema20)
        and float(ema20) > float(ema60)
        and cvd_4h >= 0.025
        and (fb is None or fb <= 3.0)
    ):
        sl_pct = round(float(np.clip(2.2 * atr_pct, 5.5, 8.5)), 2)
        tp_pct = round(float(np.clip(8.0 * atr_pct, 20.0, 32.0)), 2)
        out.append({
            "engine": "E6_LEADER_L",
            "side": "LONG",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 11.0,
            "trail_dist_pct": 5.0,
            "max_h": 28,
            "priority": round(qv_24h / 50e6 + vol_surge_4h * 2.0, 2),
            **base_metrics,
        })

    # E7: Fast <=6h Parabolic Climax Fade Short (Anti-squeeze & anti-new-listing guarded)
    if (
        "E7_CLIMAX4H_S" in allowed
        and age_h > 72.0
        and qv_24h >= 30e6
        and (fb is None or fb > -5.0)
        and (ret_1h >= 12.0 or ret_4h >= 25.0)
        and dist_ema20_pct >= 14.0
        and c_now < o_now
        and cvd_4h <= 0.0
    ):
        sl_pct = round(float(np.clip(2.0 * atr_pct, 5.0, 7.5)), 2)
        tp_pct = round(float(np.clip(4.5 * atr_pct, 12.0, 18.0)), 2)
        out.append({
            "engine": "E7_CLIMAX4H_S",
            "side": "SHORT",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 7.0,
            "trail_dist_pct": 3.5,
            "max_h": 6,
            "priority": round(dist_ema20_pct + ret_4h, 2),
            **base_metrics,
        })

    # E8: Deep Negative-Funding + Strong 24h CVD Momentum Continuation Long
    if (
        "E8_MOM_CONT_L" in allowed
        and qv_24h >= 50e6
        and (12.0 <= ret_24h <= 50.0)
        and ret_4h >= 3.0
        and fb is not None and fb <= -8.0
        and cvd_24h >= 0.04
        and c_now > float(ema20)
        and float(ema20) > float(ema60)
    ):
        sl_pct = round(float(np.clip(2.4 * atr_pct, 6.0, 9.0)), 2)
        tp_pct = round(float(np.clip(9.0 * atr_pct, 26.0, 40.0)), 2)
        out.append({
            "engine": "E8_MOM_CONT_L",
            "side": "LONG",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 13.0,
            "trail_dist_pct": 6.0,
            "max_h": 32,
            "priority": round(abs(fb) * 2.0 + cvd_24h * 100.0, 2),
            **base_metrics,
        })

    # E9: Ultra-Deep Negative-Funding Carry Squeeze Long (highest OOS 2026 PF=1.61, +1.36% avg funding carry!)
    if (
        "E9_CARRY_SQZ_L" in allowed
        and qv_24h >= 35e6
        and fb is not None and fb <= -30.0
        and (1.5 <= ret_4h <= 25.0)
        and cvd_4h > 0.01
        and c_now > float(ema20)
    ):
        sl_pct = round(float(np.clip(2.6 * atr_pct, 7.0, 10.0)), 2)
        tp_pct = round(float(np.clip(7.5 * atr_pct, 24.0, 40.0)), 2)
        out.append({
            "engine": "E9_CARRY_SQZ_L",
            "side": "LONG",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": 12.0,
            "trail_dist_pct": 6.0,
            "max_h": 36,
            "priority": round(abs(fb) * 2.5 + ret_4h, 2),
            **base_metrics,
        })

    out.sort(key=lambda x: x["priority"], reverse=True)
    return out


def evaluate_position_step(
    pos_state: dict[str, Any],
    *,
    live_price: float,
    now_ts_ms: int,
    fee_taker_rt: float = 0.14,
    fee_maker_tp: float = 0.09,
) -> dict[str, Any]:
    """Evaluate trailing stop ratchet, hard SL/TP, and max_h timeout for a live or virtual shadow position."""
    st = dict(pos_state)
    ep = float(st.get("entry_price") or 0.0)
    if ep <= 0 or live_price <= 0:
        return {"exit": False, "reason": None, "ret_pct": 0.0, "new_stop_loss": None, "updated_state": st}

    is_long = str(st.get("side") or "LONG").upper() == "LONG"
    sl_pct = float(st.get("sl_pct") or 7.0)
    tp_pct = float(st.get("tp_pct") or 25.0)
    trail_act = float(st.get("trail_act_pct") or 12.0)
    trail_dist = float(st.get("trail_dist_pct") or 6.0)
    max_h = int(st.get("max_h") or 24)
    entry_ts_ms = int(st.get("entry_ts_ms") or now_ts_ms)

    raw_ret = ((live_price / ep - 1.0) if is_long else (1.0 - live_price / ep)) * 100.0
    best_fav = max(float(st.get("best_fav_pct") or 0.0), raw_ret)
    cur_sl_ret = float(st.get("cur_sl_ret") if st.get("cur_sl_ret") is not None else -sl_pct)

    # Ratchet trailing stop if activation threshold hit
    new_stop_loss: float | None = None
    if trail_act > 0 and best_fav >= trail_act:
        candidate_sl_ret = round(best_fav - trail_dist, 3)
        if candidate_sl_ret > cur_sl_ret + 0.05:
            cur_sl_ret = candidate_sl_ret
            if is_long:
                new_stop_loss = round_price(ep * (1.0 + cur_sl_ret / 100.0))
            else:
                new_stop_loss = round_price(ep * (1.0 - cur_sl_ret / 100.0))

    st["best_fav_pct"] = round(best_fav, 3)
    st["cur_sl_ret"] = round(cur_sl_ret, 3)

    if raw_ret <= cur_sl_ret:
        reason = "SL" if cur_sl_ret < 0 else "TRAIL"
        return {
            "exit": True,
            "reason": reason,
            "ret_pct": round(raw_ret - fee_taker_rt, 3),
            "new_stop_loss": new_stop_loss,
            "updated_state": st,
        }
    if raw_ret >= tp_pct:
        return {
            "exit": True,
            "reason": "TP",
            "ret_pct": round(raw_ret - fee_maker_tp, 3),
            "new_stop_loss": new_stop_loss,
            "updated_state": st,
        }
    held_h = (now_ts_ms - entry_ts_ms) / 3_600_000.0
    if held_h >= max_h:
        return {
            "exit": True,
            "reason": "TIME",
            "ret_pct": round(raw_ret - fee_taker_rt, 3),
            "new_stop_loss": new_stop_loss,
            "updated_state": st,
        }

    return {
        "exit": False,
        "reason": None,
        "ret_pct": round(raw_ret, 3),
        "new_stop_loss": new_stop_loss,
        "updated_state": st,
    }


# ---------------------------------------------------------------------------
# Live Binance Futures Public Data Helpers (Zero API Key, Bounded Cost)
# ---------------------------------------------------------------------------

def _fetch_binance_onboard_map_sync() -> dict[str, int]:
    """Fetch pure-crypto Binance Futures perpetual onboardDate (ms) map, cached 6h."""
    global _ONBOARD_CACHE_TS, _ONBOARD_MAP_MS
    now = time.monotonic()
    if _ONBOARD_MAP_MS and (now - _ONBOARD_CACHE_TS) < 6 * 3600:
        return _ONBOARD_MAP_MS
    data = _http_get_json("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout_s=10.0)
    if isinstance(data, dict) and isinstance(data.get("symbols"), list):
        out: dict[str, int] = {}
        for s in data["symbols"]:
            if not is_pure_crypto_fapi_symbol_info(s):
                continue
            sym = str(s.get("symbol") or "").upper()
            if sym in EXCLUDED_STABLES:
                continue
            try:
                out[sym] = int(s.get("onboardDate") or 0)
            except (TypeError, ValueError):
                out[sym] = 0
        if out:
            _ONBOARD_MAP_MS = out
            _ONBOARD_CACHE_TS = now
    return _ONBOARD_MAP_MS


def _fetch_btc_1d_stats_sync() -> dict[str, float]:
    """Fetch closed BTCUSDT 1d klines to compute causal 1d and 7d returns, cached 10m."""
    global _BTC_1D_CACHE_TS, _BTC_1D_STATS
    now = time.monotonic()
    if _BTC_1D_STATS and (now - _BTC_1D_CACHE_TS) < 600.0:
        return _BTC_1D_STATS
    rows = _http_get_json("https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1d&limit=12", timeout_s=8.0)
    if isinstance(rows, list) and len(rows) >= 9:
        # Use closed daily candle (-2) so macro regime never repaints intrabar
        c_last = float(rows[-2][4])
        c_prev1 = float(rows[-3][4])
        c_prev7 = float(rows[-9][4])
        _BTC_1D_STATS = {
            "btc_1d_pct": round((c_last / c_prev1 - 1.0) * 100.0, 2) if c_prev1 > 0 else 0.0,
            "btc_7d_pct": round((c_last / c_prev7 - 1.0) * 100.0, 2) if c_prev7 > 0 else 0.0,
        }
        _BTC_1D_CACHE_TS = now
    return _BTC_1D_STATS or {"btc_1d_pct": 0.0, "btc_7d_pct": 0.0}


def _fetch_binance_1h_df_sync(bsym: str, limit: int = 200) -> pd.DataFrame | None:
    rows = _http_get_json(
        f"https://fapi.binance.com/fapi/v1/klines?symbol={bsym}&interval=1h&limit={limit}",
        timeout_s=8.0,
    )
    if not isinstance(rows, list) or len(rows) < 80:
        return None
    parsed = []
    for r in rows:
        try:
            ts_ms = int(r[0])
            parsed.append({
                "open_time": ts_ms,
                "timestamp": datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).isoformat(),
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[5]),
                "quote_volume": float(r[7]),
                "taker_buy_quote_volume": float(r[10]),
            })
        except (IndexError, TypeError, ValueError):
            continue
    return pd.DataFrame(parsed) if len(parsed) >= 80 else None


def _fetch_recent_funding_history_sync(bsym: str, limit: int = 48) -> list[tuple[int, float]]:
    """Fetch recent Binance Futures funding rates as (funding_time_ms, rate_bps) for exact 24h/36h windows."""
    rows = _http_get_json(
        f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={bsym}&limit={limit}",
        timeout_s=6.0,
    )
    if not isinstance(rows, list):
        return []
    out: list[tuple[int, float]] = []
    for r in rows:
        try:
            ts_ms = int(r.get("fundingTime") or 0)
            rate_bps = float(r.get("fundingRate") or 0.0) * 10_000.0
            out.append((ts_ms, rate_bps))
        except (TypeError, ValueError):
            continue
    return out


def _funding_window_mins(
    fr_hist: list[Any],
    cur_fb_bps: float,
    now_ts_ms: int,
) -> tuple[float, float]:
    """Compute exact 24h and 36h minimum funding rate (bps) regardless of 1h/4h/8h settlement interval."""
    vals_24h = [cur_fb_bps]
    vals_36h = [cur_fb_bps]
    cut_24h = now_ts_ms - 24 * 3_600_000
    cut_36h = now_ts_ms - 36 * 3_600_000
    for item in fr_hist or []:
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            ts_ms, rate_bps = int(item[0]), float(item[1])
            if ts_ms >= cut_24h:
                vals_24h.append(rate_bps)
            if ts_ms >= cut_36h:
                vals_36h.append(rate_bps)
        else:
            # Backward-compatible fallback for plain float lists in tests
            vals_24h.append(float(item))
            vals_36h.append(float(item))
    return min(vals_24h), min(vals_36h)


# ---------------------------------------------------------------------------
# Main Production Live Engine (`adaptive_dna_v3_1h`)
# ---------------------------------------------------------------------------

class AdaptiveDnaV3Engine:
    """Live 1h multi-engine self-growing runner dispatched by LiveDSLStrategyRunner."""

    async def evaluate_deployment(
        self,
        db: Session,
        deployment: StrategyDeployment,
        *,
        runner: Any,
        dry_evaluate: bool = False,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        now_ts_ms = int(now.timestamp() * 1000)
        dsl = deployment.dsl_snapshot or {}
        cfg = dsl.get("adaptive_dna_config") if isinstance(dsl.get("adaptive_dna_config"), dict) else {}

        # 1. Pre-trade global firewall check for non-paper modes
        if deployment.execution_mode != "paper":
            fw_state = await AccountRiskFirewall().check("default", tenant_id=deployment.tenant_id)
            if not fw_state.allowed:
                deployment.last_evaluated_at = now
                deployment.last_error = f"Risk firewall blocked: {fw_state.reason_code}"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": fw_state.reason_code}
            rules = RiskRulesService().get_effective(db, tenant_id=deployment.tenant_id)
            if rules.kill_switch_active:
                deployment.last_evaluated_at = now
                deployment.last_error = "Kill switch active"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": "kill_switch_active"}

        raw_allowed = cfg.get("engines")
        engines_allowed = (
            {str(e) for e in raw_allowed if str(e) in ADAPTIVE_DNA_ENGINES}
            if isinstance(raw_allowed, list) and raw_allowed
            else set(ADAPTIVE_DNA_ENGINES)
        )
        use_macro = bool(cfg.get("use_macro_regime", True))
        use_bandit = bool(cfg.get("use_bandit_evolution", True))
        use_dd_lock = bool(cfg.get("use_dd_lock", True))
        use_kelly_weights = bool(cfg.get("use_kelly_weights", True))
        micro_scorer_mode = str(cfg.get("micro_scorer_mode") or "").strip().lower()
        raw_slot_caps = cfg.get("max_slots_per_engine")
        if isinstance(raw_slot_caps, dict):
            max_slots_per_engine: dict[str, int] = {
                str(k): max(0, int(v)) for k, v in raw_slot_caps.items()
            }
        else:
            max_slots_per_engine = dict(DEFAULT_MAX_SLOTS_PER_ENGINE)

        sidecar_meta = dict(deployment.sidecar_metadata or {})
        dna_state = dict(sidecar_meta.get("adaptive_dna_state") or {})
        eng_hist: dict[str, list[float]] = {
            k: list((dna_state.get("engine_history") or {}).get(k) or [])[-20:]
            for k in ADAPTIVE_DNA_ENGINES
        }
        eng_shadow: dict[str, bool] = {
            k: bool((dna_state.get("engine_shadow") or {}).get(k, False))
            for k in ADAPTIVE_DNA_ENGINES
        }
        eng_streak: dict[str, int] = {
            k: int((dna_state.get("engine_loss_streak") or {}).get(k, 0))
            for k in ADAPTIVE_DNA_ENGINES
        }
        pos_states: dict[str, dict[str, Any]] = dict(dna_state.get("positions") or {})
        shadow_positions: list[dict[str, Any]] = list(dna_state.get("shadow_positions") or [])
        cooldowns: dict[str, int] = {
            str(k): int(v) for k, v in (dna_state.get("cooldowns") or {}).items()
        }
        recent_sl_ts: list[int] = [int(x) for x in (dna_state.get("recent_sl_ts") or [])[-6:]]
        cool_until_ts = int(dna_state.get("cool_until_ts") or 0)
        last_scan_bar_ts: str | None = dna_state.get("last_scan_bar_ts")

        open_positions = runner._load_open_positions(db, deployment, sidecar_meta)
        max_positions = max(1, int(deployment.max_open_positions or 6))
        eff_leverage, eff_margin_mode = runner._resolve_leverage(dsl, sidecar_meta)
        capital_budget = max(100.0, float(deployment.capital_budget or 1000.0))

        # 2. Fetch live Binance Futures universe snapshot + onboard ages + BTC 1d stats
        batch, onboard_map, btc_stats = await asyncio.gather(
            asyncio.to_thread(_fetch_binance_fapi_batch_sync),
            asyncio.to_thread(_fetch_binance_onboard_map_sync),
            asyncio.to_thread(_fetch_btc_1d_stats_sync),
        )
        raw_tickers: dict[str, dict[str, float]] = (
            batch.get("all_crypto_tickers") or batch.get("tickers") or {}
        )
        fr_map: dict[str, float] = batch.get("funding") or {}
        # Restrict strictly to pure-crypto USDT-M perpetuals (exclude TradFi & stables; KEEP ETH/SOL/BNB/XRP/DOGE!)
        if onboard_map:
            ticker_map = {k: v for k, v in raw_tickers.items() if k in onboard_map}
        else:
            ticker_map = {k: v for k, v in raw_tickers.items() if k not in EXCLUDED_STABLES}

        if not ticker_map:
            deployment.last_evaluated_at = now
            deployment.last_error = "Binance Futures batch feed unavailable"
            db.flush()
            return {"deployment_id": deployment.id, "status": "skipped", "reason": "binance_feed_unavailable"}

        # Compute live altcoin 24h breadth for Macro Regime State Machine
        alt_chgs = [
            float(v.get("chg_24h_pct") or 0.0)
            for k, v in ticker_map.items()
            if k != "BTCUSDT" and float(v.get("qv_24h") or 0.0) >= 5_000_000.0
        ]
        n_alts = max(1, len(alt_chgs))
        alt_up10_pct = round(sum(1 for x in alt_chgs if x >= 10.0) / n_alts * 100.0, 2)
        alt_dn10_pct = round(sum(1 for x in alt_chgs if x <= -10.0) / n_alts * 100.0, 2)
        btc_1d_pct = float(btc_stats.get("btc_1d_pct") or 0.0)
        btc_7d_pct = float(btc_stats.get("btc_7d_pct") or 0.0)
        macro_regime = classify_macro_regime(
            btc_1d_pct=btc_1d_pct,
            btc_7d_pct=btc_7d_pct,
            alt_up10_pct=alt_up10_pct,
            alt_dn10_pct=alt_dn10_pct,
        )

        # Current 1h bar key (UTC top-of-hour for closed-bar idempotency)
        current_1h_bar_ts = now.replace(minute=0, second=0, microsecond=0).isoformat()

        actions: list[dict[str, Any]] = []
        last_sig_label = "hold"

        def _record_engine_outcome(eng: str, ret_pct: float, *, is_real: bool, exit_reason: str) -> None:
            nonlocal cool_until_ts
            if eng not in eng_hist:
                return
            eng_hist[eng] = (eng_hist[eng] + [round(float(ret_pct), 3)])[-20:]
            if ret_pct < 0:
                eng_streak[eng] = int(eng_streak.get(eng, 0)) + 1
            else:
                eng_streak[eng] = 0
            if is_real and use_dd_lock and exit_reason == "SL":
                recent_sl_ts.append(now_ts_ms)
                del recent_sl_ts[:-6]
                if len(recent_sl_ts) >= 3 and (recent_sl_ts[-1] - recent_sl_ts[-3]) <= 12 * 3_600_000:
                    cool_until_ts = max(cool_until_ts, now_ts_ms + 12 * 3_600_000)

        # 3a. Reconcile real positions already closed intrabar by Paper MTM (SL / TP)
        for sym_old in list(pos_states.keys()):
            if sym_old not in open_positions:
                old_st = pos_states.pop(sym_old)
                eng_old = str(old_st.get("engine") or "")
                # Look up realized PnL% from latest closed PaperSignalPosition if in paper mode
                closed_ret = 0.0
                closed_reason = "SL"
                if runner._is_paper_mode(deployment):
                    from app.domain.paper_signal import PaperSignalPosition

                    prefix = f"deployment:{deployment.id}"
                    q_closed = db.query(PaperSignalPosition).filter(
                        PaperSignalPosition.symbol == sym_old,
                        PaperSignalPosition.status == "closed",
                        (PaperSignalPosition.source_type == prefix)
                        | (PaperSignalPosition.source_type.like(f"{prefix}:%")),
                    )
                    if deployment.tenant_id is not None:
                        q_closed = q_closed.filter(PaperSignalPosition.tenant_id == deployment.tenant_id)
                    else:
                        q_closed = q_closed.filter(PaperSignalPosition.tenant_id.is_(None))
                    row_c = q_closed.order_by(PaperSignalPosition.closed_at.desc()).first()
                    if row_c is not None:
                        closed_ret = float(row_c.pnl_pct or 0.0)
                        ex_rsn = str(row_c.exit_reason or "").lower()
                        if ex_rsn == "trailing_stop" or closed_ret > 0:
                            closed_reason = "TRAIL" if ex_rsn == "trailing_stop" else "TP"
                        else:
                            closed_reason = "SL"
                        if not dry_evaluate and row_c.pnl_usdt is not None and not old_st.get("pnl_synced"):
                            deployment.realized_pnl = round(
                                float(deployment.realized_pnl or 0.0) + float(row_c.pnl_usdt), 4,
                            )
                if not dry_evaluate:
                    _record_engine_outcome(eng_old, closed_ret, is_real=True, exit_reason=closed_reason)
                    cooldowns[sym_old] = now_ts_ms + 48 * 3_600_000

        # 3b. Settle & update virtual Shadow Mode positions (keeps frozen engines learning!)
        next_shadows: list[dict[str, Any]] = []
        for sh in shadow_positions:
            bsym = _to_binance_symbol(str(sh.get("symbol") or ""))
            live_px = float((ticker_map.get(bsym) or {}).get("last") or 0.0)
            if live_px <= 0:
                next_shadows.append(sh)
                continue
            step = evaluate_position_step(sh, live_price=live_px, now_ts_ms=now_ts_ms)
            if step["exit"]:
                if not dry_evaluate:
                    _record_engine_outcome(
                        str(sh.get("engine") or ""),
                        float(step["ret_pct"]),
                        is_real=False,
                        exit_reason=str(step["reason"] or "TIME"),
                    )
                actions.append({
                    "symbol": sh.get("symbol"),
                    "engine": sh.get("engine"),
                    "action": "shadow_exit",
                    "reason": step["reason"],
                    "ret_pct": step["ret_pct"],
                    "executed": False,
                })
            else:
                next_shadows.append(step["updated_state"])
        shadow_positions = next_shadows[-30:]

        # 3c. Manage currently open real positions (trailing stop ratchet + max_h timeout)
        for sym, held in list(open_positions.items()):
            bsym = _to_binance_symbol(sym)
            live_px = float((ticker_map.get(bsym) or {}).get("last") or 0.0)
            if live_px <= 0:
                continue
            st = pos_states.get(sym) or {
                "symbol": sym,
                "engine": "E1_SQZ_L",
                "side": str(held.get("side") or "long").upper(),
                "entry_price": float(held.get("entry_price") or live_px),
                "entry_ts_ms": now_ts_ms,
                "sl_pct": 7.5,
                "tp_pct": 28.0,
                "trail_act_pct": 12.0,
                "trail_dist_pct": 6.0,
                "max_h": 24,
            }
            step = evaluate_position_step(st, live_price=live_px, now_ts_ms=now_ts_ms)
            pos_states[sym] = step["updated_state"]

            # Push ratcheted trailing stop into Paper DB stop_loss for 24/7 intrabar protection
            if (
                not dry_evaluate
                and step["new_stop_loss"] is not None
                and runner._is_paper_mode(deployment)
            ):
                from app.domain.paper_signal import PaperSignalPosition

                prefix = f"deployment:{deployment.id}"
                q_ts = db.query(PaperSignalPosition).filter(
                    PaperSignalPosition.symbol == sym,
                    PaperSignalPosition.status == "open",
                    (PaperSignalPosition.source_type == prefix)
                    | (PaperSignalPosition.source_type.like(f"{prefix}:%")),
                )
                if deployment.tenant_id is not None:
                    q_ts = q_ts.filter(PaperSignalPosition.tenant_id == deployment.tenant_id)
                else:
                    q_ts = q_ts.filter(PaperSignalPosition.tenant_id.is_(None))
                for pos_row in q_ts.all():
                    cand_sl = float(step["new_stop_loss"])
                    if pos_row.side == "long":
                        if pos_row.stop_loss is None or cand_sl > float(pos_row.stop_loss):
                            pos_row.stop_loss = cand_sl
                    else:
                        if pos_row.stop_loss is None or cand_sl < float(pos_row.stop_loss):
                            pos_row.stop_loss = cand_sl
                db.flush()

            if step["exit"]:
                close_side = "sell" if str(held.get("side") or "long").lower() == "long" else "buy"
                close_qty = float(held.get("qty") or 0.0)
                last_sig_label = f"exit:{sym}:{step['reason']}"
                if dry_evaluate:
                    actions.append({
                        "symbol": sym,
                        "engine": st.get("engine"),
                        "action": "exit",
                        "reason": step["reason"],
                        "price": live_px,
                        "qty": close_qty,
                        "executed": False,
                    })
                    continue
                try:
                    res = await runner._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side=close_side,
                        qty=close_qty,
                        price=live_px,
                        stop_loss=None,
                        take_profit=None,
                        reduce_only=True,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                        authoritative_price=True,
                    )
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    if isinstance(res, dict) and res.get("realized_pnl") is not None:
                        deployment.realized_pnl = round(
                            float(deployment.realized_pnl or 0.0) + float(res["realized_pnl"]), 4,
                        )
                    _record_engine_outcome(
                        str(st.get("engine") or ""),
                        float(step["ret_pct"]),
                        is_real=True,
                        exit_reason=str(step["reason"] or "TIME"),
                    )
                    open_positions.pop(sym, None)
                    pos_states.pop(sym, None)
                    cooldowns[sym] = now_ts_ms + 48 * 3_600_000
                    actions.append({
                        "symbol": sym,
                        "engine": st.get("engine"),
                        "action": "exit",
                        "reason": step["reason"],
                        "price": live_px,
                        "qty": close_qty,
                        "executed": True,
                        "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "exit", "executed": False, "error": str(exc)[:180]})

        # Compute live equity, HWM drawdown & Bandit engine weights
        realized_eq = max(100.0, capital_budget + float(deployment.realized_pnl or 0.0))
        peak_eq = max(float(dna_state.get("peak_equity") or capital_budget), realized_eq)
        current_dd_pct = round(max(0.0, (1.0 - realized_eq / max(peak_eq, 1.0)) * 100.0), 2)
        dd_mult = compute_dd_multiplier(current_dd_pct) if use_dd_lock else 1.0

        engine_weights: dict[str, float] = {}
        engine_pf: dict[str, float] = {}
        for eng in ADAPTIVE_DNA_ENGINES:
            if eng not in engines_allowed:
                engine_weights[eng] = 0.0
                engine_pf[eng] = 0.0
                continue
            if use_bandit:
                w, nxt_sh, nxt_st, pf_val = compute_bandit_weight(
                    eng_hist[eng],
                    is_shadow=eng_shadow[eng],
                    loss_streak=eng_streak[eng],
                )
                engine_weights[eng] = w
                eng_shadow[eng] = nxt_sh
                eng_streak[eng] = nxt_st
                engine_pf[eng] = pf_val
            else:
                engine_weights[eng] = 1.0
                engine_pf[eng] = 1.0

        # 4. Entry Scan across ALL pure-crypto Binance Futures (once per new closed 1h bar, or dry_evaluate)
        should_scan = dry_evaluate or (current_1h_bar_ts != last_scan_bar_ts)
        pre_screened_count = 0
        candidates_found = 0
        in_cooling_lock = use_dd_lock and (now_ts_ms < cool_until_ts)

        if should_scan:
            # Smart pre-screen across all 514 pure-crypto perps into 4 targeted buckets (capped at 72 kline calls)
            bucket_sqz: list[tuple[float, str]] = []
            bucket_leader: list[tuple[float, str]] = []
            bucket_dist: list[tuple[float, str]] = []
            bucket_flow: list[tuple[float, str]] = []

            for bsym, tk in ticker_map.items():
                if bsym == "BTCUSDT" or bsym in EXCLUDED_STABLES:
                    continue
                qv24 = float(tk.get("qv_24h") or 0.0)
                if qv24 < 20_000_000.0:
                    continue
                chg24 = float(tk.get("chg_24h_pct") or 0.0)
                fb_bps = float(fr_map.get(bsym, 0.0)) * 10_000.0

                # Bucket A: E1 / E2 / E8 / E9 negative-funding squeeze & carry longs
                if qv24 >= 30_000_000.0 and ((chg24 >= 10.0 and fb_bps <= -4.0) or (fb_bps <= -25.0 and chg24 >= -5.0)):
                    bucket_sqz.append((abs(fb_bps) * 2.5 + max(chg24, 0.0), bsym))
                # Bucket B: E6 >= $200M high-liquidity dragon-1 breakout longs (includes ETH/SOL/BNB/XRP/DOGE)
                if qv24 >= 180_000_000.0 and chg24 >= 8.0 and fb_bps <= 4.0:
                    bucket_leader.append((qv24 / 50e6 + chg24, bsym))
                # Bucket C: E3 right-shoulder distribution shorts (including post-pump -10~-25% drops!) + E7 fast climax fades
                if qv24 >= 30_000_000.0 and (chg24 >= 10.0 or chg24 <= -6.0 or fb_bps <= -4.0):
                    bucket_dist.append((abs(chg24) + abs(fb_bps) * 2.0 + min(qv24 / 20e6, 25.0), bsym))
                # Bucket D: E4 breakdown flow shorts (allows fresh 4h dump even when 24h is slightly positive)
                if chg24 <= 5.0 and fb_bps > -5.0:
                    bucket_flow.append((-chg24 * 3.0 + min(qv24 / 20e6, 15.0), bsym))

            bucket_sqz.sort(reverse=True)
            bucket_leader.sort(reverse=True)
            bucket_dist.sort(reverse=True)
            bucket_flow.sort(reverse=True)
            scan_list = list(dict.fromkeys(
                [b for _, b in bucket_sqz[:20]]
                + [b for _, b in bucket_leader[:16]]
                + [b for _, b in bucket_dist[:22]]
                + [b for _, b in bucket_flow[:20]]
            ))[:72]
            pre_screened_count = len(scan_list)

            sem = asyncio.Semaphore(12)
            kline_ok_count = 0

            async def _eval_symbol(bsym: str) -> list[dict[str, Any]]:
                nonlocal kline_ok_count
                async with sem:
                    df_1h = await asyncio.to_thread(_fetch_binance_1h_df_sync, bsym, 200)
                    if df_1h is None or len(df_1h) < 80:
                        return []
                    kline_ok_count += 1
                    fr_hist = await asyncio.to_thread(_fetch_recent_funding_history_sync, bsym, 48)
                    cur_fb = float(fr_map.get(bsym, 0.0)) * 10_000.0
                    min_24h, min_36h = _funding_window_mins(fr_hist, cur_fb, now_ts_ms)
                    onb = onboard_map.get(bsym, 0)
                    age_h = ((now_ts_ms - onb) / 3_600_000.0) if onb > 0 else 999.0

                    sigs = evaluate_adaptive_dna_1h_signals(
                        df_1h,
                        funding_bps=cur_fb,
                        funding_min_24h=min_24h,
                        funding_min_36h=min_36h,
                        age_h=age_h,
                        engines_allowed=engines_allowed,
                        eval_idx=-2,
                    )
                    live_px = float((ticker_map.get(bsym) or {}).get("last") or df_1h["close"].iloc[-1])
                    slash = _to_slash_symbol(bsym)
                    for s in sigs:
                        s["symbol"] = slash
                        s["bsym"] = bsym
                        s["exec_price"] = live_px
                    return sigs

            nested = await asyncio.gather(*(_eval_symbol(b) for b in scan_list))
            all_sigs = [s for sub in nested for s in sub]
            all_sigs.sort(key=lambda x: x["priority"], reverse=True)
            candidates_found = len(all_sigs)

            used_margin = sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())

            for sig in all_sigs:
                sym = sig["symbol"]
                eng = sig["engine"]
                side = sig["side"]
                exec_px = float(sig["exec_price"])
                if exec_px <= 0:
                    continue

                bw = float(engine_weights.get(eng, 0.0))
                # If engine is frozen in Shadow Mode, open a virtual shadow position so Bandit can auto-thaw!
                if bw <= 0.0:
                    if not dry_evaluate and not any(
                        sh.get("symbol") == sym and sh.get("engine") == eng for sh in shadow_positions
                    ):
                        shadow_positions.append({
                            "symbol": sym,
                            "engine": eng,
                            "side": side,
                            "entry_price": exec_px,
                            "entry_ts_ms": now_ts_ms,
                            "sl_pct": sig["sl_pct"],
                            "tp_pct": sig["tp_pct"],
                            "trail_act_pct": sig["trail_act_pct"],
                            "trail_dist_pct": sig["trail_dist_pct"],
                            "max_h": sig["max_h"],
                            "best_fav_pct": 0.0,
                            "cur_sl_ret": -float(sig["sl_pct"]),
                        })
                    actions.append({
                        "symbol": sym,
                        "engine": eng,
                        "side": side,
                        "action": "shadow_entry",
                        "price": exec_px,
                        "executed": False,
                    })
                    continue

                if sym in open_positions or len(open_positions) >= max_positions:
                    continue
                if cooldowns.get(sym, 0) > now_ts_ms:
                    continue
                if in_cooling_lock:
                    actions.append({"symbol": sym, "engine": eng, "action": "blocked_cooling_lock", "executed": False})
                    continue

                eng_cap = max_slots_per_engine.get(eng)
                if eng_cap is not None:
                    cur_eng_open = sum(
                        1
                        for sym_open in open_positions
                        if str((pos_states.get(sym_open) or {}).get("engine") or "") == eng
                    )
                    if cur_eng_open >= eng_cap:
                        actions.append({
                            "symbol": sym,
                            "engine": eng,
                            "action": "blocked_engine_slot_cap",
                            "executed": False,
                        })
                        continue

                if micro_scorer_mode == "dna_v6_skip_bot25":
                    bsym_cand = str(sig.get("bsym") or _to_binance_symbol(sym))
                    micro_dec = await asyncio.to_thread(
                        score_live_candidate_sync,
                        "dna_v6",
                        bsym_cand,
                        1 if side == "LONG" else -1,
                    )
                    if micro_dec.skip:
                        actions.append({
                            "symbol": sym,
                            "engine": eng,
                            "side": side,
                            "action": "blocked_micro_trap",
                            "micro_score": round(micro_dec.score, 4),
                            "micro_pct": round(micro_dec.percentile, 3),
                            "executed": False,
                        })
                        continue

                mw = compute_macro_multiplier(macro_regime, eng, side) if use_macro else 1.0
                kw = float(ADAPTIVE_DNA_KELLY_WEIGHTS.get(eng, 1.0)) if use_kelly_weights else 1.0
                eff_mult = float(np.clip(bw * mw * dd_mult * kw, 0.35, 1.50))
                alloc_margin = compute_dna_slot_margin(
                    realized_eq=realized_eq,
                    used_margin=used_margin,
                    open_positions_count=len(open_positions),
                    max_positions=max_positions,
                    eff_mult=eff_mult,
                )
                if alloc_margin < 15.0:
                    continue

                notional_usd = round(alloc_margin * eff_leverage, 2)
                qty = round(notional_usd / exec_px, 8)
                if qty <= 0:
                    continue

                if side == "LONG":
                    sl_px = round_price(exec_px * (1.0 - float(sig["sl_pct"]) / 100.0))
                    tp_px = round_price(exec_px * (1.0 + float(sig["tp_pct"]) / 100.0))
                    order_side = "buy"
                else:
                    sl_px = round_price(exec_px * (1.0 + float(sig["sl_pct"]) / 100.0))
                    tp_px = round_price(exec_px * (1.0 - float(sig["tp_pct"]) / 100.0))
                    order_side = "sell"

                last_sig_label = f"{eng}:{side.lower()}:{sym}"
                if dry_evaluate:
                    actions.append({
                        "symbol": sym,
                        "engine": eng,
                        "side": side,
                        "action": "entry",
                        "price": exec_px,
                        "qty": qty,
                        "stop_loss": sl_px,
                        "take_profit": tp_px,
                        "eff_mult": round(eff_mult, 2),
                        "executed": False,
                    })
                    continue

                try:
                    res = await runner._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side=order_side,
                        qty=qty,
                        price=exec_px,
                        stop_loss=sl_px,
                        take_profit=tp_px,
                        reduce_only=False,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                        authoritative_price=True,
                    )
                    fill_px = float((res or {}).get("fill_price") or exec_px)
                    actual_notional = float((res or {}).get("notional_usd") or notional_usd)
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    used_margin += actual_notional / eff_leverage
                    open_positions[sym] = {
                        "qty": qty,
                        "entry_price": fill_px,
                        "side": side.lower(),
                        "size_usdt": actual_notional,
                    }
                    pos_states[sym] = {
                        "symbol": sym,
                        "engine": eng,
                        "side": side,
                        "entry_price": fill_px,
                        "entry_ts_ms": now_ts_ms,
                        "sl_pct": sig["sl_pct"],
                        "tp_pct": sig["tp_pct"],
                        "trail_act_pct": sig["trail_act_pct"],
                        "trail_dist_pct": sig["trail_dist_pct"],
                        "max_h": sig["max_h"],
                        "best_fav_pct": 0.0,
                        "cur_sl_ret": -float(sig["sl_pct"]),
                        "eff_mult": round(eff_mult, 2),
                    }
                    actions.append({
                        "symbol": sym,
                        "engine": eng,
                        "side": side,
                        "action": "entry",
                        "price": fill_px,
                        "qty": qty,
                        "stop_loss": sl_px,
                        "take_profit": tp_px,
                        "eff_mult": round(eff_mult, 2),
                        "executed": True,
                        "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "engine": eng, "action": "entry", "executed": False, "error": str(exc)[:180]})

            if not dry_evaluate and (pre_screened_count == 0 or kline_ok_count > 0):
                last_scan_bar_ts = current_1h_bar_ts

        # 5. Persist telemetry & online Bandit state in sidecar_metadata
        deployment.last_evaluated_at = now
        deployment.last_signal = last_sig_label
        if not dry_evaluate:
            # Prune expired cooldowns
            cooldowns = {k: v for k, v in cooldowns.items() if v > now_ts_ms}
            if len(cooldowns) > 150:
                cooldowns = dict(list(cooldowns.items())[-150:])
            sidecar_meta["adaptive_dna_state"] = {
                "last_scan_bar_ts": last_scan_bar_ts,
                "macro_regime": macro_regime,
                "btc_1d_pct": btc_1d_pct,
                "btc_7d_pct": btc_7d_pct,
                "alt_up10_pct": alt_up10_pct,
                "alt_dn10_pct": alt_dn10_pct,
                "universe_size": len(ticker_map),
                "pre_screened": pre_screened_count,
                "candidates_found": candidates_found,
                "peak_equity": round(peak_eq, 2),
                "current_dd_pct": current_dd_pct,
                "dd_mult": dd_mult,
                "max_slots_per_engine": max_slots_per_engine,
                "margin_utilization_pct": round(
                    sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())
                    / max(realized_eq, 1.0)
                    * 100.0,
                    1,
                ),
                "cool_until_ts": cool_until_ts,
                "recent_sl_ts": recent_sl_ts,
                "engine_weights": engine_weights,
                "engine_pf": engine_pf,
                "engine_shadow": eng_shadow,
                "engine_loss_streak": eng_streak,
                "engine_history": eng_hist,
                "positions": pos_states,
                "shadow_positions": shadow_positions,
                "cooldowns": cooldowns,
            }
            sidecar_meta["open_positions"] = open_positions
            deployment.sidecar_metadata = sidecar_meta
            if not any(a.get("error") for a in actions):
                deployment.last_error = None
        db.flush()

        return {
            "deployment_id": deployment.id,
            "name": deployment.name,
            "engine_profile": "adaptive_dna_v3_1h",
            "status": "evaluated",
            "macro_regime": macro_regime,
            "btc_1d_pct": btc_1d_pct,
            "btc_7d_pct": btc_7d_pct,
            "alt_up10_pct": alt_up10_pct,
            "alt_dn10_pct": alt_dn10_pct,
            "universe_size": len(ticker_map),
            "pre_screened": pre_screened_count,
            "candidates_found": candidates_found,
            "engine_weights": engine_weights,
            "engine_shadow": eng_shadow,
            "current_dd_pct": current_dd_pct,
            "dd_mult": dd_mult,
            "open_positions": len(open_positions),
            "actions": actions,
            "evaluated_at": now.isoformat(),
        }
