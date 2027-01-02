"""Spot-Backed OI + Whale/Retail Crowding 15m Bidirectional Microstructure Engine (`micro_oi_spot_15m`).

Validated on real Binance Futures + Spot microstructure data (55 Spot+Perp coins,
exact historical funding cashflows, isolated-margin liquidation checks, 20bps base
and 40bps 2x fee stress test, H1 vs H2 chronological split during a -19% BTC month):
  - Anti-Manipulation Gate: STRICTLY requires an active Binance Spot USDT pair
    (eliminating thin perp-only casino traps that crashed OI breakout PF 1.95 -> 1.26).
  - 4 Orthogonal Microstructure Sub-Engines (individually positive expectancy):
      1. L1_OI_BRK   (LONG)  : 24h/12h OI surge + Spot Taker supportive + 15m 12h-high breakout
      2. L2_1H_DELEV (LONG)  : 1h-confirmed OI de-leveraging flush (<-11%) + sharp drop + Spot stabilization
      3. S5_CROWD_S  (SHORT) : Retail overcrowded long (>68%) + Whale short divergence + BTC weak breakdown
      4. S2_DIST_S   (SHORT) : Perp pump while Spot actively distributes (Spot-Perp CVD divergence) + 15m break
  - Profiles:
      * C3 (1L + 2S: L1 + S5 + S2, 5x · 6 slots): +381.3% (30d), WR 54.1%, PF 1.73, MaxDD -18.6%
      * C5 (2L + 2S: all 4 arms,   5x · 6 slots): +428.3% (30d), WR 53.7%, PF 1.55, MaxDD -28.9%
      * C5 (2L + 2S: all 4 arms,   6x · 5 slots): +862.9% (30d), WR 53.9%, PF 1.61, MaxDD -39.6%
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
from app.services.adaptive_dna_v3_engine import evaluate_position_step
from app.services.apex_monster_engine import (
    _fetch_binance_fapi_batch_sync,
    _http_get_json,
    _to_binance_symbol,
    _to_slash_symbol,
)
from app.services.hf_3e_bandit_engine import (
    EXCLUDED_STABLES,
    _fetch_binance_15m_df_sync,
)
from app.services.paper_signal_service import round_price
from app.services.risk_rules_service import RiskRulesService

logger = logging.getLogger(__name__)

ALL_MICRO_ARMS = ("L1_OI_BRK", "L2_1H_DELEV", "S5_CROWD_S", "S2_DIST_S")
DEFAULT_C3_ARMS = ("L1_OI_BRK", "S5_CROWD_S", "S2_DIST_S")

# Process-level caches shared across all parallel C3/C5 deployments so Binance API
# is called ONCE per symbol per hour/bar instead of N times.
_SPOT_SET_CACHE: tuple[float, frozenset[str]] = (0.0, frozenset())
_SPOT_SET_TTL_S = 4 * 3600.0

_MICRO_1H_CACHE: dict[tuple[str, str], tuple[float, dict[str, float]]] = {}
_MICRO_1H_TTL_S = 3900.0


def _fetch_binance_spot_usdt_set_sync() -> frozenset[str]:
    """Fetch active Binance Spot USDT symbols via lightweight /api/v3/ticker/price."""
    global _SPOT_SET_CACHE
    now_m = time.monotonic()
    if _SPOT_SET_CACHE[1] and (now_m - _SPOT_SET_CACHE[0]) < _SPOT_SET_TTL_S:
        return _SPOT_SET_CACHE[1]
    rows = _http_get_json("https://api.binance.com/api/v3/ticker/price", timeout_s=12.0)
    if isinstance(rows, list) and rows:
        spot_set = frozenset(
            str(r.get("symbol", "")).upper()
            for r in rows
            if isinstance(r, dict) and str(r.get("symbol", "")).upper().endswith("USDT")
        )
        if spot_set:
            _SPOT_SET_CACHE = (now_m, spot_set)
            return spot_set
    return _SPOT_SET_CACHE[1]


def resolve_spot_symbol(binance_perp_sym: str, spot_set: frozenset[str]) -> str | None:
    """Return matching Binance Spot USDT symbol (supports 1000PEPEUSDT -> PEPEUSDT), or None."""
    sym = str(binance_perp_sym or "").upper()
    if sym in spot_set:
        return sym
    if sym.startswith("1000") and sym[4:] in spot_set:
        return sym[4:]
    return None


def _compute_taker_imbalance_6h(kline_rows: Any) -> float | None:
    """Compute average taker-buy imbalance `(tqv/qv - 0.5)` over the last 6 completed 1h bars."""
    if not isinstance(kline_rows, list) or len(kline_rows) < 7:
        return None
    # Exclude the last (currently forming) bar -> use [-7:-1]
    completed = kline_rows[-7:-1]
    vals: list[float] = []
    for r in completed:
        try:
            qv = float(r[7])
            tqv = float(r[10])
            if qv > 0:
                vals.append(tqv / qv - 0.5)
        except Exception:
            continue
    return float(np.mean(vals)) if len(vals) >= 4 else None


def _fetch_symbol_micro_1h_sync(
    binance_sym: str,
    spot_sym: str,
    *,
    hour_key: str,
) -> dict[str, float] | None:
    """Fetch causal 1h OI, Top/Global L/S ratio, and Spot/Perp 6h Taker Imbalance for one coin."""
    now_m = time.monotonic()
    cached = _MICRO_1H_CACHE.get((binance_sym, hour_key))
    if cached is not None and (now_m - cached[0]) < _MICRO_1H_TTL_S:
        return cached[1]
    if len(_MICRO_1H_CACHE) > 280:
        stale = [k for k, (ts_m, _) in _MICRO_1H_CACHE.items() if (now_m - ts_m) >= _MICRO_1H_TTL_S]
        for k in stale:
            _MICRO_1H_CACHE.pop(k, None)

    oi_rows = _http_get_json(
        f"https://fapi.binance.com/futures/data/openInterestHist?symbol={binance_sym}&period=1h&limit=30",
        timeout_s=10.0,
    )
    if not isinstance(oi_rows, list) or len(oi_rows) < 25:
        return None
    try:
        oi_vals = [float(r["sumOpenInterestValue"]) for r in oi_rows if float(r.get("sumOpenInterestValue") or 0) > 0]
    except Exception:
        return None
    if len(oi_vals) < 25:
        return None
    oi_now = oi_vals[-1]
    oi_12h = oi_vals[-13]
    oi_24h = oi_vals[-25]
    oi_chg_12h = (oi_now / oi_12h - 1.0) * 100.0 if oi_12h > 0 else 0.0
    oi_chg_24h = (oi_now / oi_24h - 1.0) * 100.0 if oi_24h > 0 else 0.0

    top_rows = _http_get_json(
        f"https://fapi.binance.com/futures/data/topLongShortPositionRatio?symbol={binance_sym}&period=1h&limit=5",
        timeout_s=10.0,
    )
    glob_rows = _http_get_json(
        f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={binance_sym}&period=1h&limit=5",
        timeout_s=10.0,
    )
    top_long_pct = float(top_rows[-1]["longAccount"]) if isinstance(top_rows, list) and top_rows else 0.5
    glob_long_pct = float(glob_rows[-1]["longAccount"]) if isinstance(glob_rows, list) and glob_rows else 0.5
    whale_diff = top_long_pct - glob_long_pct

    spot_k = _http_get_json(
        f"https://api.binance.com/api/v3/klines?symbol={spot_sym}&interval=1h&limit=9",
        timeout_s=10.0,
    )
    perp_k = _http_get_json(
        f"https://fapi.binance.com/fapi/v1/klines?symbol={binance_sym}&interval=1h&limit=9",
        timeout_s=10.0,
    )
    spot_tbi_6h = _compute_taker_imbalance_6h(spot_k)
    perp_tbi_6h = _compute_taker_imbalance_6h(perp_k)
    if spot_tbi_6h is None or perp_tbi_6h is None:
        return None
    tbi_div_6h = spot_tbi_6h - perp_tbi_6h

    out = {
        "oi_chg_12h": round(oi_chg_12h, 3),
        "oi_chg_24h": round(oi_chg_24h, 3),
        "top_long_pct": round(top_long_pct, 4),
        "glob_long_pct": round(glob_long_pct, 4),
        "whale_diff": round(whale_diff, 4),
        "spot_tbi_6h": round(spot_tbi_6h, 4),
        "perp_tbi_6h": round(perp_tbi_6h, 4),
        "tbi_div_6h": round(tbi_div_6h, 4),
    }
    _MICRO_1H_CACHE[(binance_sym, hour_key)] = (now_m, out)
    return out


# ---------------------------------------------------------------------------
# Pure, Deterministic Signal Evaluator (100% Unit-Testable)
# ---------------------------------------------------------------------------

def evaluate_micro_oi_spot_15m_signals(
    df_15m: pd.DataFrame,
    *,
    micro_1h: dict[str, float],
    btc_bull: bool,
    btc_ret4h_pct: float = 0.0,
    is_hour_close: bool = False,
    enabled_arms: tuple[str, ...] | list[str] = DEFAULT_C3_ARMS,
    eval_idx: int = -2,
    min_qv_1h_usd: float = 300_000.0,
    funding_bps: float | None = None,
    funding_short_floor_bps: float = -4.0,
) -> list[dict[str, Any]]:
    """Evaluate all enabled Spot+OI 15m microstructure arms on closed bar `eval_idx`.

    Returns candidate dicts sorted by conviction score descending.
    """
    if df_15m is None or len(df_15m) < 105 or not micro_1h:
        return []
    idx = eval_idx if eval_idx >= 0 else len(df_15m) + eval_idx
    if idx < 96 or idx >= len(df_15m):
        return []

    h = df_15m["high"].astype(float)
    l = df_15m["low"].astype(float)
    c = df_15m["close"].astype(float)
    qv = df_15m["quote_volume"].astype(float)
    tqv = df_15m["taker_buy_quote_volume"].astype(float)

    c_now = float(c.iloc[idx])
    qv_now = float(qv.iloc[idx])
    tqv_now = float(tqv.iloc[idx])
    if c_now <= 0 or qv_now <= 0 or not np.isfinite(c_now):
        return []

    # 24h average hourly quote volume gate (same >= $300k/h filter as Stage 3 research)
    qv_1h_avg = float(qv.iloc[idx - 95 : idx + 1].mean()) * 4.0
    if qv_1h_avg < min_qv_1h_usd:
        return []

    c_15m = float(c.iloc[idx - 1])
    c_1h = float(c.iloc[idx - 4])
    c_4h = float(c.iloc[idx - 16])
    c_24h = float(c.iloc[idx - 96])
    if min(c_15m, c_1h, c_4h, c_24h) <= 0:
        return []

    r15m = (c_now / c_15m - 1.0) * 100.0
    r1h = (c_now / c_1h - 1.0) * 100.0
    r4h = (c_now / c_4h - 1.0) * 100.0
    r24h = (c_now / c_24h - 1.0) * 100.0

    hi_12h = float(h.iloc[idx - 48 : idx].max())
    ema_20 = float(c.ewm(span=20).mean().iloc[idx])
    ema_60 = float(c.ewm(span=60).mean().iloc[idx])
    tbi_15m = (tqv_now / qv_now) - 0.5

    oi_12h = float(micro_1h.get("oi_chg_12h", 0.0))
    oi_24h = float(micro_1h.get("oi_chg_24h", 0.0))
    glob_long = float(micro_1h.get("glob_long_pct", 0.5))
    whale_diff = float(micro_1h.get("whale_diff", 0.0))
    spot_tbi_6h = float(micro_1h.get("spot_tbi_6h", 0.0))
    tbi_div_6h = float(micro_1h.get("tbi_div_6h", 0.0))

    arms_set = {str(a).strip().upper() for a in enabled_arms}
    hits: list[dict[str, Any]] = []

    base_meta = {
        "close": round_price(c_now),
        "r24h_pct": round(r24h, 2),
        "oi_chg_24h": round(oi_24h, 2),
        "spot_tbi_6h": round(spot_tbi_6h, 4),
        "tbi_div_6h": round(tbi_div_6h, 4),
        "tbi_15m": round(tbi_15m, 4),
        "glob_long_pct": round(glob_long, 4),
        "whale_diff": round(whale_diff, 4),
    }

    # Arm 1: L1_OI_BRK (LONG) — Institutional OI Build + Spot Taker Supportive + 15m 12h-High Breakout
    if (
        "L1_OI_BRK" in arms_set
        and (oi_24h > 10.0 or oi_12h > 7.5)
        and r24h > 2.5
        and c_now > hi_12h
        and tbi_15m > 0.04
        and spot_tbi_6h > -0.015
    ):
        hits.append({
            "engine": "L1_OI_BRK",
            "side": "LONG",
            "priority": round(oi_24h + r24h * 1.5, 4),
            "sl_pct": 4.5,
            "tp_pct": 24.0,
            "trail_act_pct": 6.5,
            "trail_dist_pct": 3.0,
            "max_h": 32.0,
            **base_meta,
        })

    # Arm 2: L2_1H_DELEV (LONG) — Strictly 1h-bar-close confirmed OI De-leveraging Flush Rebound
    if (
        "L2_1H_DELEV" in arms_set
        and is_hour_close
        and oi_24h < -11.0
        and r24h < -5.5
        and r4h > -1.5
        and tbi_div_6h > -0.01
    ):
        hits.append({
            "engine": "L2_1H_DELEV",
            "side": "LONG",
            "priority": round(-oi_24h - r24h, 4),
            "sl_pct": 5.0,
            "tp_pct": 20.0,
            "trail_act_pct": 7.0,
            "trail_dist_pct": 3.5,
            "max_h": 48.0,
            **base_meta,
        })

    short_funding_ok = (funding_bps is None) or (float(funding_bps) > float(funding_short_floor_bps))

    # Arm 3: S5_CROWD_S (SHORT) — Retail Overcrowded Long + Whale Short Divergence + Bear Breakdown
    if (
        "S5_CROWD_S" in arms_set
        and (not btc_bull)
        and short_funding_ok
        and glob_long > 0.68
        and whale_diff < -0.04
        and c_now < ema_20
        and ema_20 < ema_60
        and r1h < -0.8
        and tbi_15m < -0.05
    ):
        hits.append({
            "engine": "S5_CROWD_S",
            "side": "SHORT",
            "priority": round(-whale_diff * 100.0 + glob_long * 10.0, 4),
            "sl_pct": 4.0,
            "tp_pct": 16.0,
            "trail_act_pct": 5.5,
            "trail_dist_pct": 2.5,
            "max_h": 24.0,
            **base_meta,
        })

    # Arm 4: S2_DIST_S (SHORT) — Perp Pump while Spot Distributes (CVD Divergence) + 15m Breakdown
    if (
        "S2_DIST_S" in arms_set
        and btc_ret4h_pct < 1.2
        and short_funding_ok
        and r24h > 4.0
        and spot_tbi_6h < -0.03
        and tbi_div_6h < -0.03
        and r15m < -0.5
        and tbi_15m < -0.06
        and c_now < ema_20
    ):
        hits.append({
            "engine": "S2_DIST_S",
            "side": "SHORT",
            "priority": round(-tbi_div_6h * 100.0 + r24h, 4),
            "sl_pct": 4.0,
            "tp_pct": 10.0,
            "trail_act_pct": 4.5,
            "trail_dist_pct": 2.0,
            "max_h": 16.0,
            **base_meta,
        })

    hits.sort(key=lambda x: float(x["priority"]), reverse=True)
    return hits


# ---------------------------------------------------------------------------
# Live 24/7 Execution Engine
# ---------------------------------------------------------------------------

class MicroOISpot15mEngine:
    """Live 15m Bidirectional Spot-Backed OI + Whale/Retail Microstructure Engine."""

    async def evaluate(
        self,
        db: Session,
        deployment: StrategyDeployment,
        runner: Any,
        *,
        dry_evaluate: bool = False,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        now_ts_ms = int(now.timestamp() * 1000)
        dsl = deployment.dsl_snapshot if isinstance(deployment.dsl_snapshot, dict) else {}
        cfg = dsl.get("micro_oi_config") if isinstance(dsl.get("micro_oi_config"), dict) else {}

        # 1. Safety firewall & kill switch (for non-paper modes)
        if deployment.execution_mode != "paper" and not dry_evaluate:
            fw_state = await AccountRiskFirewall().check("default", tenant_id=deployment.tenant_id)
            if not fw_state.allowed:
                deployment.last_evaluated_at = now
                deployment.last_error = f"Firewall blocked: {fw_state.reason_code}"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": fw_state.reason_code}
            rules = RiskRulesService().get_effective(db, tenant_id=deployment.tenant_id)
            if rules.kill_switch_active:
                deployment.last_evaluated_at = now
                deployment.last_error = "Kill switch active"
                db.flush()
                return {"deployment_id": deployment.id, "status": "blocked", "reason": "kill_switch_active"}

        raw_arms = cfg.get("arms")
        enabled_arms = (
            tuple(str(a).strip().upper() for a in raw_arms if str(a).strip())
            if isinstance(raw_arms, list) and raw_arms
            else DEFAULT_C3_ARMS
        )
        min_qv_24h = float(cfg.get("min_qv_24h") or 10_000_000.0)
        max_coins = max(10, int(cfg.get("max_coins") or 60))
        cooldown_min = max(15, int(cfg.get("cooldown_min") or 180))

        sidecar_meta = dict(deployment.sidecar_metadata or {})
        m_state = dict(sidecar_meta.get("micro_oi_state") or {})
        pos_states: dict[str, dict[str, Any]] = dict(m_state.get("positions") or {})
        cooldowns: dict[str, int] = {str(k): int(v) for k, v in (m_state.get("cooldowns") or {}).items()}
        last_scan_bar_ts: str | None = m_state.get("last_scan_bar_ts")

        open_positions = runner._load_open_positions(db, deployment, sidecar_meta)
        max_positions = max(1, int(deployment.max_open_positions or 6))
        eff_leverage, eff_margin_mode = runner._resolve_leverage(dsl, sidecar_meta)
        capital_budget = max(100.0, float(deployment.capital_budget or 1000.0))
        peak_equity = max(
            capital_budget,
            float(m_state.get("peak_equity") or capital_budget),
            capital_budget + float(deployment.realized_pnl or 0.0),
        )

        # 2. Fetch live Binance Futures universe snapshot + Spot symbol whitelist (anti-manipulation gate)
        batch, spot_set = await asyncio.gather(
            asyncio.to_thread(_fetch_binance_fapi_batch_sync),
            asyncio.to_thread(_fetch_binance_spot_usdt_set_sync),
        )
        raw_tickers: dict[str, dict[str, float]] = (
            batch.get("all_crypto_tickers") or batch.get("tickers") or {}
        )
        ticker_map = {
            k: v for k, v in raw_tickers.items()
            if k not in EXCLUDED_STABLES and float(v.get("last") or 0.0) > 0
        }
        universe_size = len(ticker_map)

        bar_min = (now.minute // 15) * 15
        current_15m_bar_ts = now.replace(minute=bar_min, second=0, microsecond=0).isoformat()
        current_hour_key = now.replace(minute=0, second=0, microsecond=0).isoformat()
        is_hour_close = bar_min == 0

        actions: list[dict[str, Any]] = []
        last_sig_label = "hold"

        # 3a. Reconcile positions closed intrabar by Paper MTM (SL / TP)
        for sym_old in list(pos_states.keys()):
            if sym_old not in open_positions:
                old_st = pos_states.pop(sym_old)
                if not dry_evaluate and runner._is_paper_mode(deployment) and not old_st.get("pnl_synced"):
                    from app.domain.paper_signal import PaperSignalPosition

                    prefix = f"deployment:{deployment.id}"
                    q_c = db.query(PaperSignalPosition).filter(
                        PaperSignalPosition.symbol == sym_old,
                        PaperSignalPosition.status == "closed",
                        (PaperSignalPosition.source_type == prefix)
                        | (PaperSignalPosition.source_type.like(f"{prefix}:%")),
                    )
                    if deployment.tenant_id is not None:
                        q_c = q_c.filter(PaperSignalPosition.tenant_id == deployment.tenant_id)
                    else:
                        q_c = q_c.filter(PaperSignalPosition.tenant_id.is_(None))
                    row_c = q_c.order_by(PaperSignalPosition.closed_at.desc()).first()
                    if row_c is not None and row_c.pnl_usdt is not None:
                        deployment.realized_pnl = round(
                            float(deployment.realized_pnl or 0.0) + float(row_c.pnl_usdt), 4,
                        )
                if not dry_evaluate:
                    cooldowns[sym_old] = now_ts_ms + cooldown_min * 60_000

        # 3b. Manage open positions on every 60s tick (ratcheted trailing stop + max hold timeout)
        for sym, held in list(open_positions.items()):
            bsym = _to_binance_symbol(sym)
            live_px = float((ticker_map.get(bsym) or {}).get("last") or 0.0)
            if live_px <= 0:
                continue
            st = pos_states.get(sym) or {
                "symbol": sym,
                "engine": "L1_OI_BRK",
                "side": str(held.get("side") or "long").upper(),
                "entry_price": float(held.get("entry_price") or live_px),
                "entry_ts_ms": now_ts_ms,
                "sl_pct": 4.5,
                "tp_pct": 24.0,
                "trail_act_pct": 6.5,
                "trail_dist_pct": 3.0,
                "max_h": 32.0,
            }
            step = evaluate_position_step(st, live_price=live_px, now_ts_ms=now_ts_ms)
            pos_states[sym] = step["updated_state"]

            if not dry_evaluate and step["new_stop_loss"] is not None and runner._is_paper_mode(deployment):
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
                last_sig_label = f"micro_oi_exit:{sym}:{step['reason']}"
                if dry_evaluate:
                    actions.append({
                        "symbol": sym, "action": "exit", "reason": step["reason"],
                        "price": live_px, "qty": close_qty, "executed": False,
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
                    open_positions.pop(sym, None)
                    pos_states.pop(sym, None)
                    cooldowns[sym] = now_ts_ms + cooldown_min * 60_000
                    actions.append({
                        "symbol": sym, "action": "exit", "reason": step["reason"],
                        "price": live_px, "qty": close_qty, "executed": True, "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "exit", "executed": False, "error": str(exc)[:180]})

        realized_eq = max(100.0, capital_budget + float(deployment.realized_pnl or 0.0))
        peak_equity = max(peak_equity, realized_eq)
        dd_now_pct = (1.0 - realized_eq / max(peak_equity, 1.0)) * 100.0

        # 4. Entry Scan across Spot+Perp Whitelisted Liquid Coins (once per new closed 15m bar)
        should_scan = dry_evaluate or (current_15m_bar_ts != last_scan_bar_ts)
        scanned_count = 0
        candidates_found = 0

        if should_scan:
            # BTC 15m regime (EMA96 = 24h EMA + 4h return)
            btc_bull = True
            btc_ret4h_pct = 0.0
            btc_df = await asyncio.to_thread(_fetch_binance_15m_df_sync, "BTCUSDT", limit=160, bar_key=current_15m_bar_ts)
            if btc_df is not None and len(btc_df) >= 100:
                bc = btc_df["close"].astype(float)
                bc_now = float(bc.iloc[-2])
                bc_ema96 = float(bc.ewm(span=96).mean().iloc[-2])
                bc_4h = float(bc.iloc[-18])
                btc_bull = bc_now > bc_ema96
                if bc_4h > 0:
                    btc_ret4h_pct = (bc_now / bc_4h - 1.0) * 100.0

            # STRICT Spot+Perp intersection filter (anti-manipulation gate!)
            spot_backed: list[tuple[float, str, str]] = []
            for bsym, tk in ticker_map.items():
                if bsym == "BTCUSDT":
                    continue
                qv_24h = float(tk.get("qv_24h") or 0.0)
                if qv_24h < min_qv_24h:
                    continue
                sp_sym = resolve_spot_symbol(bsym, spot_set)
                if sp_sym is None:
                    continue
                spot_backed.append((qv_24h, bsym, sp_sym))
            spot_backed.sort(reverse=True)
            targets = spot_backed[:max_coins]
            scanned_count = len(targets)

            sem = asyncio.Semaphore(10)
            fetch_ok = 0

            async def _eval_one(bsym: str, sp_sym: str) -> list[dict[str, Any]]:
                nonlocal fetch_ok
                async with sem:
                    df_15m, micro_1h = await asyncio.gather(
                        asyncio.to_thread(_fetch_binance_15m_df_sync, bsym, limit=160, bar_key=current_15m_bar_ts),
                        asyncio.to_thread(_fetch_symbol_micro_1h_sync, bsym, sp_sym, hour_key=current_hour_key),
                    )
                    if df_15m is None or len(df_15m) < 105 or not micro_1h:
                        return []
                    fetch_ok += 1
                    fb_bps = float((batch.get("funding") or {}).get(bsym, 0.0)) * 10_000.0
                    hits = evaluate_micro_oi_spot_15m_signals(
                        df_15m,
                        micro_1h=micro_1h,
                        btc_bull=btc_bull,
                        btc_ret4h_pct=btc_ret4h_pct,
                        is_hour_close=is_hour_close,
                        enabled_arms=enabled_arms,
                        eval_idx=-2,
                        funding_bps=fb_bps,
                    )
                    if not hits:
                        return []
                    # Keep highest-conviction signal for this coin
                    top_sig = hits[0]
                    top_sig["bsym"] = bsym
                    top_sig["symbol"] = _to_slash_symbol(bsym)
                    top_sig["exec_price"] = float((ticker_map.get(bsym) or {}).get("last") or df_15m["close"].iloc[-1])
                    return [top_sig]

            nested = await asyncio.gather(*(_eval_one(b, s) for _, b, s in targets))
            all_sigs = [sig for sub in nested for sig in sub]
            all_sigs.sort(key=lambda x: float(x.get("priority", 0.0)), reverse=True)
            candidates_found = len(all_sigs)

            used_margin = sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())
            dd_brake_pct = float(cfg.get("dd_brake_pct") or 18.0)
            dd_mult = 0.50 if (dd_brake_pct > 0 and dd_now_pct >= dd_brake_pct) else 1.0

            for sig in all_sigs:
                if len(open_positions) >= max_positions:
                    break
                sym = str(sig["symbol"])
                eng = str(sig["engine"])
                exec_px = float(sig["exec_price"])
                if exec_px <= 0 or sym in open_positions or cooldowns.get(sym, 0) > now_ts_ms:
                    continue

                deployable_total = realized_eq * 0.96
                deployable_free = max(0.0, deployable_total - used_margin)
                remaining_slots = max(1, max_positions - len(open_positions))
                equal_slot = deployable_total / float(max_positions)
                dynamic_slot = deployable_free / float(remaining_slots)
                per_slot_cap = min(deployable_free, equal_slot * 1.35, realized_eq * 0.35)
                alloc_margin = round(min(per_slot_cap, max(equal_slot, dynamic_slot) * dd_mult), 2)
                if alloc_margin < 10.0:
                    continue

                notional_usd = round(alloc_margin * eff_leverage, 2)
                qty = round(notional_usd / exec_px, 8)
                if qty <= 0:
                    continue

                is_long = sig["side"] == "LONG"
                sl_px = round_price(exec_px * (1.0 - float(sig["sl_pct"]) / 100.0)) if is_long else round_price(exec_px * (1.0 + float(sig["sl_pct"]) / 100.0))
                tp_px = round_price(exec_px * (1.0 + float(sig["tp_pct"]) / 100.0)) if is_long else round_price(exec_px * (1.0 - float(sig["tp_pct"]) / 100.0))
                order_side = "buy" if is_long else "sell"
                last_sig_label = f"micro_oi_{eng.lower()}_{sig['side'].lower()}:{sym}"

                if dry_evaluate:
                    actions.append({
                        "symbol": sym, "engine": eng, "action": "entry", "side": sig["side"],
                        "price": exec_px, "qty": qty, "margin": alloc_margin,
                        "stop_loss": sl_px, "take_profit": tp_px, "executed": False,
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
                        "side": sig["side"].lower(),
                        "size_usdt": actual_notional,
                    }
                    pos_states[sym] = {
                        "symbol": sym,
                        "engine": eng,
                        "side": sig["side"],
                        "entry_price": fill_px,
                        "entry_ts_ms": now_ts_ms,
                        "sl_pct": sig["sl_pct"],
                        "tp_pct": sig["tp_pct"],
                        "trail_act_pct": sig["trail_act_pct"],
                        "trail_dist_pct": sig["trail_dist_pct"],
                        "max_h": sig["max_h"],
                        "best_fav_pct": 0.0,
                        "cur_sl_ret": -float(sig["sl_pct"]),
                    }
                    actions.append({
                        "symbol": sym, "engine": eng, "action": "entry", "side": sig["side"],
                        "price": fill_px, "qty": qty, "margin": alloc_margin,
                        "stop_loss": sl_px, "take_profit": tp_px, "executed": True, "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "engine": eng, "action": "entry", "side": sig["side"], "executed": False, "error": str(exc)[:180]})

            if not dry_evaluate and (scanned_count == 0 or fetch_ok > 0):
                last_scan_bar_ts = current_15m_bar_ts

        deployment.last_evaluated_at = now
        deployment.last_signal = last_sig_label
        if not dry_evaluate:
            sidecar_meta["open_positions"] = open_positions
            sidecar_meta["micro_oi_state"] = {
                "last_scan_bar_ts": last_scan_bar_ts,
                "arms": list(enabled_arms),
                "universe_size": universe_size,
                "scanned_count": scanned_count if should_scan else int(m_state.get("scanned_count") or 0),
                "candidates_found": candidates_found if should_scan else int(m_state.get("candidates_found") or 0),
                "peak_equity": round(peak_equity, 2),
                "dd_now_pct": round(dd_now_pct, 2),
                "margin_utilization_pct": round(
                    sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())
                    / max(realized_eq, 1.0)
                    * 100.0,
                    1,
                ),
                "positions": pos_states,
                "cooldowns": {k: v for k, v in cooldowns.items() if v > now_ts_ms},
                "updated_at": now.isoformat(),
            }
            deployment.sidecar_metadata = sidecar_meta
            if actions or not deployment.last_error:
                deployment.last_error = None
            db.flush()

        return {
            "deployment_id": deployment.id,
            "engine_profile": "micro_oi_spot_15m",
            "arms": list(enabled_arms),
            "status": deployment.status,
            "universe_size": universe_size,
            "scanned_count": scanned_count,
            "candidates_found": candidates_found,
            "open_positions": len(open_positions),
            "dd_now_pct": round(dd_now_pct, 2),
            "actions": actions,
            "evaluated_at": now.isoformat(),
        }
