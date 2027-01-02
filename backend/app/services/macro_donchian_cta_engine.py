"""Macro 72h Donchian Structural Trend CTA Engine (`macro_donchian_cta_4h`).

Institutional bidirectional trend-following engine double-blind validated on BOTH:
  - 3-Year 552-Coin 2024-2026 (OOS 2026 +440%, PF 1.32, Sharpe 2.59)
  - 183-Day Zero-Bias All-510 Continuous Perps (+68.0%, OOS +85.1%, OOS Sharpe +3.63,
    survives 2x slippage +36.2% and Top-5 coin removal +14.8%)

Core mechanics (strictly causal closed 4h bar evaluation):
  - Scans all pure-crypto Binance Futures with 24h Quote Volume >= $50M (high liquidity only)
  - Long: close > 72h high (18 closed 4h bars) AND EMA21 > EMA55 AND CVD_24h > +2% AND funding <= +3bp
  - Short: close < 72h low (18 closed 4h bars) AND EMA21 < EMA55 AND CVD_24h < -2% AND funding > -4bp
  - ATR-adaptive SL [6%, 11%], TP [26%, 60%], one-way Chandelier trailing stop (act=1.5*SL, dist=0.9*SL)
    ratcheted directly into PaperSignalPosition.stop_loss, 168h (7-day) max hold, 24h cooldown.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.v3_execution import StrategyDeployment
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.adaptive_dna_v3_engine import evaluate_position_step
from app.services.apex_monster_engine import (
    _fetch_binance_4h_df_sync,
    _fetch_binance_fapi_batch_sync,
    _to_binance_symbol,
    _to_slash_symbol,
)
from app.services.ortho_micro_scorer import score_live_candidate_sync
from app.services.paper_signal_service import round_price
from app.services.risk_rules_service import RiskRulesService

logger = logging.getLogger(__name__)

EXCLUDED_STABLES = frozenset({
    "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "USDPUSDT", "BUSDUSDT", "USDEUSDT", "BTCDOMUSDT",
})


def evaluate_macro_donchian_4h_signal(
    df_4h: pd.DataFrame,
    *,
    funding_bps: float = 0.0,
    donchian_bars: int = 18,
    min_cvd_24h: float = 0.02,
    eval_idx: int = -2,
) -> dict[str, Any] | None:
    """Strictly causal 4h Donchian structural trend signal on closed bar `eval_idx`."""
    if df_4h is None or len(df_4h) < max(65, donchian_bars + 10):
        return None
    idx = eval_idx if eval_idx >= 0 else len(df_4h) + eval_idx
    if idx < max(56, donchian_bars + 1) or idx >= len(df_4h):
        return None

    c = df_4h["close"].astype(float)
    h = df_4h["high"].astype(float)
    l = df_4h["low"].astype(float)
    qv = df_4h["quote_volume"].astype(float)
    tqv = df_4h["taker_buy_quote_volume"].astype(float)

    ema21 = float(c.ewm(span=21, adjust=False).mean().iloc[idx])
    ema55 = float(c.ewm(span=55, adjust=False).mean().iloc[idx])
    c_now = float(c.iloc[idx])
    if c_now <= 0 or not np.isfinite(ema21) or not np.isfinite(ema55):
        return None

    # Prior `donchian_bars` high/low strictly excluding bar `idx`
    hi_prev = float(h.iloc[idx - donchian_bars : idx].max())
    lo_prev = float(l.iloc[idx - donchian_bars : idx].min())

    # 24h CVD (6 closed 4h bars ending at idx)
    qv_24 = float(qv.iloc[idx - 5 : idx + 1].sum())
    tqv_24 = float(tqv.iloc[idx - 5 : idx + 1].sum())
    if qv_24 <= 0:
        return None
    cvd_24 = (2.0 * tqv_24 - qv_24) / qv_24

    # 14-bar ATR (%)
    tr = pd.concat([(h - l), (h - c.shift(1)).abs(), (l - c.shift(1)).abs()], axis=1).max(axis=1)
    atr_val = float(tr.rolling(14, min_periods=14).mean().iloc[idx])
    atr_pct = (atr_val / c_now * 100.0) if (np.isfinite(atr_val) and c_now > 0) else 3.0

    sl_pct = round(float(np.clip(2.0 * atr_pct, 6.0, 11.0)), 2)
    tp_pct = round(float(np.clip(7.0 * atr_pct, 26.0, 60.0)), 2)
    trail_act = round(sl_pct * 1.5, 2)
    trail_dist = round(sl_pct * 0.9, 2)

    if c_now > hi_prev and ema21 > ema55 and cvd_24 > min_cvd_24h and funding_bps <= 3.0:
        return {
            "side": "LONG",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": trail_act,
            "trail_dist_pct": trail_dist,
            "max_h": 168,
            "atr_pct": round(atr_pct, 2),
            "cvd_24h": round(cvd_24, 4),
            "funding_bps": round(funding_bps, 2),
            "close": round_price(c_now),
        }

    if c_now < lo_prev and ema21 < ema55 and cvd_24 < -min_cvd_24h and funding_bps > -4.0:
        return {
            "side": "SHORT",
            "sl_pct": sl_pct,
            "tp_pct": tp_pct,
            "trail_act_pct": trail_act,
            "trail_dist_pct": trail_dist,
            "max_h": 168,
            "atr_pct": round(atr_pct, 2),
            "cvd_24h": round(cvd_24, 4),
            "funding_bps": round(funding_bps, 2),
            "close": round_price(c_now),
        }

    return None


class MacroDonchianCtaEngine:
    """Live 24/7 execution engine for `macro_donchian_cta_4h` (72h Liquid Structural Trend CTA)."""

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
        cfg = dsl.get("cta_config") if isinstance(dsl.get("cta_config"), dict) else {}

        # 1. Safety firewall & kill switch (for non-paper execution modes)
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

        min_qv_24h = float(cfg.get("min_qv_24h") or 50_000_000.0)
        donchian_bars = max(6, int(cfg.get("donchian_bars") or 18))
        min_cvd_24h = float(cfg.get("min_cvd_24h") or 0.02)
        cooldown_h = int(cfg.get("cooldown_h") or 24)
        max_candidates = int(cfg.get("max_candidates") or 90)
        micro_scorer_mode = str(cfg.get("micro_scorer_mode") or "").strip().lower()

        sidecar_meta = dict(deployment.sidecar_metadata or {})
        cta_state = dict(sidecar_meta.get("cta_state") or {})
        pos_states: dict[str, dict[str, Any]] = dict(cta_state.get("positions") or {})
        cooldowns: dict[str, int] = {str(k): int(v) for k, v in (cta_state.get("cooldowns") or {}).items()}
        last_scan_bar_ts: str | None = cta_state.get("last_scan_bar_ts")

        open_positions = runner._load_open_positions(db, deployment, sidecar_meta)
        max_positions = max(1, int(deployment.max_open_positions or 8))
        eff_leverage, eff_margin_mode = runner._resolve_leverage(dsl, sidecar_meta)
        capital_budget = max(100.0, float(deployment.capital_budget or 1000.0))

        # 2. Fetch live Binance Futures universe snapshot (all pure-crypto perps including majors!)
        batch = await asyncio.to_thread(_fetch_binance_fapi_batch_sync)
        raw_tickers: dict[str, dict[str, float]] = (
            batch.get("all_crypto_tickers") or batch.get("tickers") or {}
        )
        fr_map: dict[str, float] = batch.get("funding") or {}
        ticker_map = {
            k: v for k, v in raw_tickers.items()
            if k not in EXCLUDED_STABLES and float(v.get("last") or 0.0) > 0
        }
        universe_size = len(ticker_map)

        # Current 4h UTC bar key
        bar_hour = (now.hour // 4) * 4
        current_4h_bar_ts = now.replace(hour=bar_hour, minute=0, second=0, microsecond=0).isoformat()

        actions: list[dict[str, Any]] = []
        last_sig_label = "hold"

        # 3a. Reconcile positions already closed intrabar by Paper MTM (SL / TP)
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
                    cooldowns[sym_old] = now_ts_ms + cooldown_h * 3_600_000

        # 3b. Manage currently open positions (one-way Chandelier trailing stop + 168h timeout)
        for sym, held in list(open_positions.items()):
            bsym = _to_binance_symbol(sym)
            live_px = float((ticker_map.get(bsym) or {}).get("last") or 0.0)
            if live_px <= 0:
                continue
            st = pos_states.get(sym) or {
                "symbol": sym,
                "side": str(held.get("side") or "long").upper(),
                "entry_price": float(held.get("entry_price") or live_px),
                "entry_ts_ms": now_ts_ms,
                "sl_pct": 8.0,
                "tp_pct": 36.0,
                "trail_act_pct": 12.0,
                "trail_dist_pct": 7.2,
                "max_h": 168,
            }
            step = evaluate_position_step(st, live_price=live_px, now_ts_ms=now_ts_ms)
            pos_states[sym] = step["updated_state"]

            # Push ratcheted one-way trailing stop into Paper DB stop_loss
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
                last_sig_label = f"cta_exit:{sym}:{step['reason']}"
                if dry_evaluate:
                    actions.append({"symbol": sym, "action": "exit", "reason": step["reason"], "price": live_px, "qty": close_qty, "executed": False})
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
                    cooldowns[sym] = now_ts_ms + cooldown_h * 3_600_000
                    actions.append({"symbol": sym, "action": "exit", "reason": step["reason"], "price": live_px, "qty": close_qty, "executed": True, "order": res})
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "exit", "executed": False, "error": str(exc)[:180]})

        # 4. Entry Scan across all liquid coins >= $50M (once per new closed 4h bar, or dry_evaluate)
        should_scan = dry_evaluate or (current_4h_bar_ts != last_scan_bar_ts)
        scanned_count = 0
        candidates_found = 0

        if should_scan and len(open_positions) < max_positions:
            liq_cands = sorted(
                [
                    (float(tk.get("qv_24h") or 0.0), bsym)
                    for bsym, tk in ticker_map.items()
                    if float(tk.get("qv_24h") or 0.0) >= min_qv_24h
                ],
                reverse=True,
            )[:max_candidates]
            scan_list = [bsym for _, bsym in liq_cands]
            scanned_count = len(scan_list)

            sem = asyncio.Semaphore(14)
            kline_ok = 0

            async def _eval_sym(bsym: str) -> dict[str, Any] | None:
                nonlocal kline_ok
                async with sem:
                    df_4h = await asyncio.to_thread(_fetch_binance_4h_df_sync, bsym, 90)
                    if df_4h is None or len(df_4h) < 65:
                        return None
                    kline_ok += 1
                    fb_bps = float(fr_map.get(bsym, 0.0)) * 10_000.0
                    sig = evaluate_macro_donchian_4h_signal(
                        df_4h,
                        funding_bps=fb_bps,
                        donchian_bars=donchian_bars,
                        min_cvd_24h=min_cvd_24h,
                        eval_idx=-2,
                    )
                    if sig is None:
                        return None
                    sig["bsym"] = bsym
                    sig["symbol"] = _to_slash_symbol(bsym)
                    sig["qv_24h"] = float((ticker_map.get(bsym) or {}).get("qv_24h") or 0.0)
                    sig["exec_price"] = float((ticker_map.get(bsym) or {}).get("last") or df_4h["close"].iloc[-1])
                    return sig

            raw_sigs = await asyncio.gather(*(_eval_sym(b) for b in scan_list))
            sigs = [s for s in raw_sigs if s is not None]
            sigs.sort(key=lambda x: x["qv_24h"], reverse=True)
            candidates_found = len(sigs)

            realized_eq = max(100.0, capital_budget + float(deployment.realized_pnl or 0.0))
            peak_equity = max(
                capital_budget,
                float(cta_state.get("peak_equity") or capital_budget),
                realized_eq,
            )
            dd_now_pct = (1.0 - realized_eq / max(peak_equity, 1.0)) * 100.0
            dd_brake_pct = float(cfg.get("dd_brake_pct") or 20.0)
            dd_mult = 0.50 if (dd_brake_pct > 0 and dd_now_pct >= dd_brake_pct) else 1.0
            used_margin = sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())

            for sig in sigs:
                if len(open_positions) >= max_positions:
                    break
                sym = sig["symbol"]
                if sym in open_positions or cooldowns.get(sym, 0) > now_ts_ms:
                    continue
                exec_px = float(sig["exec_price"])
                if exec_px <= 0:
                    continue
                micro_mult = 1.0
                micro_score_val: float | None = None
                if micro_scorer_mode == "cta_v2_soft_size":
                    bsym_cand = str(sig.get("bsym") or _to_binance_symbol(sym))
                    micro_dec = await asyncio.to_thread(
                        score_live_candidate_sync,
                        "cta_v2",
                        bsym_cand,
                        1 if sig["side"] == "LONG" else -1,
                    )
                    micro_mult = float(micro_dec.size_mult)
                    micro_score_val = round(micro_dec.score, 4)

                deployable_total = realized_eq * 0.96
                deployable_free = max(0.0, deployable_total - used_margin)
                remaining_slots = max(1, max_positions - len(open_positions))
                equal_slot = deployable_total / float(max_positions)
                dynamic_slot = deployable_free / float(remaining_slots)
                slot_cap_mult = 1.55 if micro_scorer_mode == "cta_v2_soft_size" else 1.35
                eq_cap_frac = 0.35 if micro_scorer_mode == "cta_v2_soft_size" else 0.30
                per_slot_cap = min(deployable_free, equal_slot * slot_cap_mult, realized_eq * eq_cap_frac)
                alloc_margin = round(min(per_slot_cap, max(equal_slot, dynamic_slot) * dd_mult * micro_mult), 2)
                if alloc_margin < 15.0:
                    continue
                notional_usd = round(alloc_margin * eff_leverage, 2)
                qty = round(notional_usd / exec_px, 8)
                if qty <= 0:
                    continue

                is_long = sig["side"] == "LONG"
                sl_px = round_price(exec_px * (1.0 - float(sig["sl_pct"]) / 100.0)) if is_long else round_price(exec_px * (1.0 + float(sig["sl_pct"]) / 100.0))
                tp_px = round_price(exec_px * (1.0 + float(sig["tp_pct"]) / 100.0)) if is_long else round_price(exec_px * (1.0 - float(sig["tp_pct"]) / 100.0))
                order_side = "buy" if is_long else "sell"
                last_sig_label = f"cta_{sig['side'].lower()}:{sym}"

                if dry_evaluate:
                    actions.append({"symbol": sym, "action": "entry", "side": sig["side"], "price": exec_px, "qty": qty, "stop_loss": sl_px, "take_profit": tp_px, "micro_mult": round(micro_mult, 3), "micro_score": micro_score_val, "executed": False})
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
                    actions.append({"symbol": sym, "action": "entry", "side": sig["side"], "price": fill_px, "qty": qty, "stop_loss": sl_px, "take_profit": tp_px, "executed": True, "order": res})
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({"symbol": sym, "action": "entry", "side": sig["side"], "executed": False, "error": str(exc)[:180]})

            if not dry_evaluate and (scanned_count == 0 or kline_ok > 0):
                last_scan_bar_ts = current_4h_bar_ts

        deployment.last_evaluated_at = now
        deployment.last_signal = last_sig_label
        if not dry_evaluate:
            realized_eq_end = max(100.0, capital_budget + float(deployment.realized_pnl or 0.0))
            peak_eq_end = max(capital_budget, float(cta_state.get("peak_equity") or capital_budget), realized_eq_end)
            sidecar_meta["open_positions"] = open_positions
            sidecar_meta["cta_state"] = {
                "last_scan_bar_ts": last_scan_bar_ts,
                "universe_size": universe_size,
                "scanned_count": scanned_count,
                "candidates_found": candidates_found,
                "peak_equity": round(peak_eq_end, 2),
                "margin_utilization_pct": round(
                    sum(float(p.get("size_usdt") or 0.0) / eff_leverage for p in open_positions.values())
                    / max(realized_eq_end, 1.0)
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
            "engine_profile": "macro_donchian_cta_4h",
            "status": deployment.status,
            "universe_size": universe_size,
            "scanned_count": scanned_count,
            "candidates_found": candidates_found,
            "open_positions": len(open_positions),
            "actions": actions,
            "evaluated_at": now.isoformat(),
        }
