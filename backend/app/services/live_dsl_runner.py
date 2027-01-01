"""LiveDSLStrategyRunner — unified multi-asset automated strategy execution engine.

Evaluates active `StrategyDeployment` rows on closed bars via SharedMarketDataBus
with point-in-time Derivatives (Funding Rate / OI) + persisted Manipulation Radar
context, strict per-bar idempotency, real open-position lookup, and exact close sizing.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.database import WorkerSessionLocal
from app.domain.paper_signal import PaperSignalPosition
from app.models.v3_execution import StrategyDeployment
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.broker_execution_service import BrokerExecutionService
from app.services.dsl_interpreter import compute_all_indicators, evaluate_filters, evaluate_group
from app.services.market_data_bus import market_data_bus
from app.services.position_sizer import compute_position_size
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.risk_rules_service import RiskRulesService
from app.services.strategy_context_service import (
    dsl_requires_derivatives,
    enrich_ohlcv_with_derivatives_df,
    extract_required_htfs,
    fetch_binance_derivatives_history,
    inject_manipulation_context,
)

logger = logging.getLogger(__name__)


class LiveDSLStrategyRunner:
    """Evaluates a StrategyDeployment against closed OHLCV bars and executes signals."""

    def __init__(self) -> None:
        self._broker = BrokerExecutionService()
        self._paper = PaperBrokerService()

    @staticmethod
    def _is_paper_mode(deployment: StrategyDeployment) -> bool:
        return deployment.broker_provider == "paper" or deployment.execution_mode == "paper"

    @staticmethod
    def _load_open_positions(
        db: Session,
        deployment: StrategyDeployment,
        sidecar_meta: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        """Load actual open positions for this deployment (never assume blind qty=1.0)."""
        if LiveDSLStrategyRunner._is_paper_mode(deployment):
            prefix = f"deployment:{deployment.id}"
            q = db.query(PaperSignalPosition).filter(
                PaperSignalPosition.status == "open",
                (PaperSignalPosition.source_type == prefix)
                | (PaperSignalPosition.source_type.like(f"{prefix}:%")),
            )
            if deployment.tenant_id is not None:
                q = q.filter(PaperSignalPosition.tenant_id == deployment.tenant_id)
            else:
                q = q.filter(PaperSignalPosition.tenant_id.is_(None))
            positions: dict[str, dict[str, Any]] = {}
            for row in q.all():
                entry_px = float(row.entry_price or 0.0)
                size_usd = float(row.size_usdt or 0.0)
                qty = round(size_usd / entry_px, 8) if entry_px > 0 and size_usd > 0 else 0.0
                if qty > 0:
                    positions[row.symbol.strip().upper()] = {
                        "qty": qty,
                        "entry_price": entry_px,
                        "side": row.side,
                        "size_usdt": size_usd,
                    }
            return positions

        raw_pos = sidecar_meta.get("open_positions")
        if not isinstance(raw_pos, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for k, v in raw_pos.items():
            if isinstance(v, dict) and float(v.get("qty") or 0.0) > 0:
                out[str(k).strip().upper()] = dict(v)
        return out

    @staticmethod
    def _resolve_leverage(dsl: dict[str, Any], sidecar_meta: dict[str, Any]) -> tuple[float, str]:
        risk_cfg = dsl.get("risk") if isinstance(dsl.get("risk"), dict) else {}
        raw_lev = risk_cfg.get("leverage")
        if raw_lev is None:
            raw_lev = sidecar_meta.get("leverage")
        try:
            lev = round(min(max(float(raw_lev or 1.0), 1.0), 20.0), 2)
        except (TypeError, ValueError):
            lev = 1.0
        margin_mode = "isolated" if lev > 1.0 else "cash"
        return lev, margin_mode

    @staticmethod
    def _resolve_universe_exchange(deployment: StrategyDeployment, dsl: dict[str, Any]) -> str:
        broker = str(deployment.broker_provider or "").strip().lower()
        if broker in ("okx", "binance", "bitget"):
            return broker
        univ = dsl.get("universe") if isinstance(dsl.get("universe"), dict) else {}
        return str(univ.get("exchange") or "binance").strip().lower()

    @staticmethod
    def _scan_dynamic_universe_sync(
        db: Session | None,
        dsl: dict[str, Any],
        *,
        exchange_override: str | None = None,
    ) -> list[str]:
        univ = dsl.get("universe") if isinstance(dsl.get("universe"), dict) else {}
        if str(univ.get("mode") or "explicit") not in ("dynamic_screener", "scanner_replay"):
            return []
        from app.services.market_scanner_service import score_universe
        from app.services.market_snapshot_service import (
            L0FilterConfig,
            MarketSnapshotService,
            apply_l0_filters,
        )

        filters = univ.get("filters") if isinstance(univ.get("filters"), dict) else {}
        market_id = str(univ.get("market_id") or "crypto")
        exchange = (exchange_override or str(univ.get("exchange") or "binance")).strip().lower()
        quote_asset = str(filters.get("quote_asset") or "USDT")
        snap = MarketSnapshotService(cache_ttl_s=120.0).get_or_refresh_snapshot(
            db=db,
            market_id=market_id,
            exchange=exchange,
            quote_asset=quote_asset,
            allow_offline_benchmark=False,
        )
        items = snap.get("items") or []
        if not items:
            return []
        l0_cfg = L0FilterConfig(
            market_id=market_id,
            exchange=exchange,
            quote_asset=quote_asset,
            min_24h_volume=float(filters.get("min_24h_volume") or 10_000_000.0),
            max_24h_volume=float(filters["max_24h_volume"]) if filters.get("max_24h_volume") is not None else None,
            max_spread_bps=float(filters.get("max_spread_bps") or 30.0),
            min_24h_range_pct=float(filters["min_24h_range_pct"]) if filters.get("min_24h_range_pct") is not None else None,
            max_24h_range_pct=float(filters["max_24h_range_pct"]) if filters.get("max_24h_range_pct") is not None else None,
            min_volume_ratio=float(filters["min_volume_ratio"]) if filters.get("min_volume_ratio") is not None else None,
            perp_only=bool(filters.get("perp_only", False)),
            exclude_bases=tuple(str(b).upper() for b in (filters.get("exclude_bases") or [])),
            exclude_stables=bool(filters.get("exclude_stables", True)),
            exclude_leveraged_tokens=bool(filters.get("exclude_leveraged_tokens", True)),
        )
        eligible = apply_l0_filters(items, l0_cfg)
        if not eligible:
            return []
        rank_by = str(univ.get("rank_by") or "composite")
        scored = score_universe(eligible, preset_id=rank_by)
        top_k = max(1, min(int(univ.get("top_k") or 15), 60))
        return [str(it["symbol"]).strip().upper() for it in scored[:top_k] if it.get("symbol")]

    async def evaluate_deployment(
        self,
        db: Session,
        deployment: StrategyDeployment,
        *,
        dry_evaluate: bool = False,
        closed_bar_only: bool = True,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        dsl = deployment.dsl_snapshot or {}
        engine_profile = str(dsl.get("engine_profile") or "").strip().lower()
        if engine_profile == "apex_512_monster_4h":
            from app.services.apex_monster_engine import ApexMonsterEngine

            return await ApexMonsterEngine().evaluate_deployment(
                db,
                deployment,
                runner=self,
                dry_evaluate=dry_evaluate,
            )
        if engine_profile == "adaptive_dna_v3_1h":
            from app.services.adaptive_dna_v3_engine import AdaptiveDnaV3Engine

            return await AdaptiveDnaV3Engine().evaluate_deployment(
                db,
                deployment,
                runner=self,
                dry_evaluate=dry_evaluate,
            )
        if engine_profile == "market_neutral_mom_24h":
            from app.services.market_neutral_mom_engine import MarketNeutralMomEngine

            return await MarketNeutralMomEngine().evaluate(
                db,
                deployment,
                runner=self,
                dry_evaluate=dry_evaluate,
            )
        if engine_profile == "macro_donchian_cta_4h":
            from app.services.macro_donchian_cta_engine import MacroDonchianCtaEngine

            return await MacroDonchianCtaEngine().evaluate(
                db,
                deployment,
                runner=self,
                dry_evaluate=dry_evaluate,
            )
        if engine_profile == "hf_3e_bandit_15m":
            from app.services.hf_3e_bandit_engine import HF3EngineBanditEngine

            return await HF3EngineBanditEngine().evaluate(
                db,
                deployment,
                runner=self,
                dry_evaluate=dry_evaluate,
            )
        if engine_profile == "micro_oi_spot_15m":
            from app.services.micro_oi_spot_15m_engine import MicroOISpot15mEngine

            return await MicroOISpot15mEngine().evaluate(
                db,
                deployment,
                runner=self,
                dry_evaluate=dry_evaluate,
            )
        static_symbols = [
            str(s).strip().upper()
            for s in (deployment.symbols or dsl.get("symbols") or [])
            if str(s).strip()
        ]
        dynamic_symbols: list[str] = []
        univ = dsl.get("universe") if isinstance(dsl.get("universe"), dict) else {}
        eff_exchange = self._resolve_universe_exchange(deployment, dsl)
        if str(univ.get("mode") or "explicit") in ("dynamic_screener", "scanner_replay"):
            try:
                dynamic_symbols = await asyncio.to_thread(
                    self._scan_dynamic_universe_sync,
                    None,
                    dsl,
                    exchange_override=eff_exchange,
                )
            except Exception as exc:
                logger.debug("Dynamic universe scan skipped for deployment=%s: %s", deployment.id, exc)

        target_symbols = dynamic_symbols or static_symbols
        if not target_symbols:
            deployment.last_evaluated_at = now
            deployment.last_error = "No target symbols configured"
            db.flush()
            return {"deployment_id": deployment.id, "status": "skipped", "reason": "no_symbols"}

        # 1. Pre-trade global risk check (for live & broker_demo modes)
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

        sidecar_meta = dict(deployment.sidecar_metadata or {})
        last_bar_by_symbol = dict(sidecar_meta.get("last_bar_by_symbol") or {})
        open_positions = self._load_open_positions(db, deployment, sidecar_meta)
        max_positions = max(1, int(deployment.max_open_positions or 3))
        eff_leverage, eff_margin_mode = self._resolve_leverage(dsl, sidecar_meta)

        entry_group = dsl.get("entry") or dsl.get("entry_logic") or {}
        exit_group = dsl.get("exit") or dsl.get("exit_logic") or {}
        short_entry_group = dsl.get("short_entry") or dsl.get("short_entry_logic") or {}
        short_exit_group = dsl.get("short_exit") or dsl.get("short_exit_logic") or {}
        filters = dsl.get("filters") or []
        need_derivs = dsl_requires_derivatives(dsl)
        tf = deployment.timeframe or "1h"
        required_htfs = extract_required_htfs(dsl, tf)

        # Always evaluate currently open symbols first so exits never get starved;
        # cap total scan pool at 60 instruments per deployment to stay within exchange rate limits.
        eval_pool = list(dict.fromkeys(
            list(open_positions.keys()) + target_symbols[:60]
        ))

        actions: list[dict[str, Any]] = []
        last_sig_label = "hold"
        min_bars = 32 if closed_bar_only else 30

        # Pre-fetch base candles, HTF candles, and derivatives concurrently (bounded)
        # so 50-symbol whole-market deployments evaluate within ~5-12s instead of timing out.
        sem = asyncio.Semaphore(8)

        async def _fetch_symbol_bundle(sym: str) -> dict[str, Any]:
            async with sem:
                candles = await market_data_bus.get_candles(sym, tf, limit=120, ttl_s=20.0, exchange=eff_exchange)
                if len(candles) < min_bars:
                    return {"symbol": sym, "candles": candles, "skip": "insufficient_bars"}
                df_local = pd.DataFrame(candles)
                eval_i = -2 if (closed_bar_only and len(df_local) >= 3) else -1
                b_ts = str(df_local["timestamp"].iloc[eval_i]) if "timestamp" in df_local.columns else str(df_local.index[eval_i])
                if not dry_evaluate and last_bar_by_symbol.get(sym) == b_ts:
                    return {"symbol": sym, "candles": candles, "bar_ts": b_ts, "skip": "already_evaluated"}

                fr_rows: list[dict[str, Any]] = []
                oi_rows: list[dict[str, Any]] = []
                htf_dfs_local: dict[str, pd.DataFrame] = {}

                async def _get_derivs() -> None:
                    nonlocal fr_rows, oi_rows
                    if not need_derivs:
                        return
                    try:
                        fr_rows, oi_rows = await fetch_binance_derivatives_history(sym, tf, limit=120)
                    except Exception as exc:
                        logger.debug("Derivatives enrich failed for %s: %s", sym, exc)

                async def _get_htf(htf_name: str) -> None:
                    try:
                        htf_rows = await market_data_bus.get_candles(sym, htf_name, limit=120, ttl_s=60.0, exchange=eff_exchange)
                        if htf_rows:
                            htf_dfs_local[htf_name] = pd.DataFrame(htf_rows)
                    except Exception as exc:
                        logger.debug("HTF %s fetch failed for %s: %s", htf_name, sym, exc)

                tasks = [_get_derivs(), *(_get_htf(h) for h in required_htfs)]
                await asyncio.gather(*tasks)
                return {
                    "symbol": sym,
                    "df": df_local,
                    "eval_idx": eval_i,
                    "bar_ts": b_ts,
                    "fr_rows": fr_rows,
                    "oi_rows": oi_rows,
                    "htf_dfs": htf_dfs_local,
                    "skip": None,
                }

        bundles = await asyncio.gather(*(_fetch_symbol_bundle(s) for s in eval_pool))
        allow_inline_manip_refresh = (not dry_evaluate) and len(eval_pool) <= 5

        for bundle in bundles:
            sym = bundle["symbol"]
            skip_reason = bundle.get("skip")
            if skip_reason == "insufficient_bars":
                continue
            if skip_reason == "already_evaluated":
                actions.append({
                    "symbol": sym,
                    "action": "already_evaluated",
                    "bar_ts": bundle["bar_ts"],
                    "executed": False,
                })
                continue

            df = bundle["df"]
            eval_idx = bundle["eval_idx"]
            bar_ts = bundle["bar_ts"]
            if need_derivs:
                df = enrich_ohlcv_with_derivatives_df(df, bundle.get("fr_rows"), bundle.get("oi_rows"))
            htf_dfs: dict[str, pd.DataFrame] = bundle.get("htf_dfs") or {}

            try:
                cache: dict[str, Any] = compute_all_indicators(
                    df, dsl, base_timeframe=tf, htf_dfs=htf_dfs or None,
                )
                cache["__runtime_context_injected__"] = True

                if need_derivs:
                    alt_ctx: dict[str, Any] = {}
                    for col in ("funding_rate", "open_interest", "oi_change_pct"):
                        if col in df.columns:
                            val = df[col].iloc[eval_idx]
                            alt_ctx[col] = None if pd.isna(val) else float(val)
                        else:
                            alt_ctx[col] = None
                    cache["__alt_context__"] = alt_ctx

                inject_manipulation_context(
                    db,
                    dsl,
                    sym,
                    cache,
                    timeframe=tf,
                    refresh_if_missing=allow_inline_manip_refresh,
                )

                filters_mask = evaluate_filters(df, filters, cache)
                entry_mask = evaluate_group(df, entry_group, cache) & filters_mask
                exit_mask = evaluate_group(df, exit_group, cache)
                short_entry_mask = (
                    (evaluate_group(df, short_entry_group, cache) & filters_mask)
                    if short_entry_group.get("rules")
                    else pd.Series(False, index=df.index)
                )
                short_exit_mask = (
                    evaluate_group(df, short_exit_group, cache)
                    if short_exit_group.get("rules")
                    else pd.Series(False, index=df.index)
                )
                entry_now = bool(entry_mask.iloc[eval_idx]) if len(entry_mask) else False
                exit_now = bool(exit_mask.iloc[eval_idx]) if len(exit_mask) else False
                short_entry_now = bool(short_entry_mask.iloc[eval_idx]) if len(short_entry_mask) else False
                short_exit_now = bool(short_exit_mask.iloc[eval_idx]) if len(short_exit_mask) else False
                exec_price = float(df["close"].iloc[-1])
            except Exception as exc:
                logger.warning("LiveDSLRunner eval error on deployment=%s sym=%s: %s", deployment.id, sym, exc)
                deployment.last_error = str(exc)[:240]
                continue

            held = open_positions.get(sym)
            held_side = str(held.get("side") or "long").lower() if held is not None else None
            # When holding a position, only check the matching side's exit;
            # when flat, never let an irrelevant exit rule block an entry trigger.
            should_exit = (short_exit_now if held_side == "short" else exit_now) if held is not None else False
            orphan_exit = (held is None) and (not entry_now and not short_entry_now) and (exit_now or short_exit_now)

            if not entry_now and not short_entry_now and not should_exit and not orphan_exit:
                if not dry_evaluate:
                    last_bar_by_symbol[sym] = bar_ts
                continue

            if should_exit or orphan_exit:
                last_sig_label = f"exit:{sym}"
                if held is None or float(held.get("qty") or 0.0) <= 0:
                    actions.append({
                        "symbol": sym,
                        "action": "exit_skipped_no_position",
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "executed": False,
                    })
                    if not dry_evaluate:
                        last_bar_by_symbol[sym] = bar_ts
                    continue

                close_qty = float(held["qty"])
                close_side = "buy" if held_side == "short" else "sell"
                if dry_evaluate:
                    actions.append({
                        "symbol": sym,
                        "action": "exit",
                        "side": held_side,
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "qty": close_qty,
                        "executed": False,
                    })
                    continue

                try:
                    res = await self._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side=close_side,
                        qty=close_qty,
                        price=exec_price,
                        stop_loss=None,
                        take_profit=None,
                        reduce_only=True,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                    )
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    if isinstance(res, dict) and res.get("realized_pnl") is not None:
                        deployment.realized_pnl = round(
                            float(deployment.realized_pnl or 0.0) + float(res["realized_pnl"]),
                            4,
                        )
                    open_positions.pop(sym, None)
                    last_bar_by_symbol[sym] = bar_ts
                    actions.append({
                        "symbol": sym,
                        "action": "exit",
                        "side": held_side,
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "qty": close_qty,
                        "executed": True,
                        "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({
                        "symbol": sym,
                        "action": "exit",
                        "side": held_side,
                        "bar_ts": bar_ts,
                        "qty": close_qty,
                        "executed": False,
                        "error": str(exc)[:180],
                    })

            elif entry_now or short_entry_now:
                open_side = "buy" if entry_now else "sell"
                pos_side = "short" if open_side == "sell" else "long"
                last_sig_label = f"entry_{pos_side}:{sym}"
                if sym in open_positions:
                    actions.append({
                        "symbol": sym,
                        "action": "entry_skipped_already_open",
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "executed": False,
                    })
                    if not dry_evaluate:
                        last_bar_by_symbol[sym] = bar_ts
                    continue

                if len(open_positions) >= max_positions:
                    actions.append({
                        "symbol": sym,
                        "action": "entry_skipped_max_positions",
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "executed": False,
                    })
                    if not dry_evaluate:
                        last_bar_by_symbol[sym] = bar_ts
                    continue

                sl_pct = max(0.5, float(deployment.stop_loss_pct or 3.0)) / 100.0
                tp_pct = max(1.0, float(deployment.take_profit_pct or 6.0)) / 100.0
                if pos_side == "short":
                    sl_px = round(exec_price * (1.0 + sl_pct), 6)
                    tp_px = round(exec_price * (1.0 - tp_pct), 6)
                else:
                    sl_px = round(exec_price * (1.0 - sl_pct), 6)
                    tp_px = round(exec_price * (1.0 + tp_pct), 6)
                size_res = compute_position_size(
                    symbol=sym,
                    side=open_side,
                    entry_price=exec_price,
                    stop_loss=sl_px,
                    take_profit=tp_px,
                    account_equity=max(100.0, float(deployment.capital_budget or 10000.0)),
                    risk_pct=max(0.1, min(float(deployment.risk_per_trade_pct or 1.0), 10.0)),
                    leverage=eff_leverage,
                )
                if size_res.recommended_qty <= 0:
                    actions.append({
                        "symbol": sym,
                        "action": "entry_skipped_zero_qty",
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "executed": False,
                    })
                    if not dry_evaluate:
                        last_bar_by_symbol[sym] = bar_ts
                    continue

                if dry_evaluate:
                    actions.append({
                        "symbol": sym,
                        "action": "entry",
                        "side": pos_side,
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "qty": size_res.recommended_qty,
                        "stop_loss": sl_px,
                        "take_profit": tp_px,
                        "executed": False,
                    })
                    continue

                try:
                    res = await self._execute_order(
                        db,
                        deployment=deployment,
                        symbol=sym,
                        side=open_side,
                        qty=size_res.recommended_qty,
                        price=exec_price,
                        stop_loss=sl_px,
                        take_profit=tp_px,
                        reduce_only=False,
                        leverage=eff_leverage,
                        margin_mode=eff_margin_mode,
                    )
                    deployment.total_orders = int(deployment.total_orders or 0) + 1
                    fill_px = float((res or {}).get("fill_price") or exec_price)
                    open_positions[sym] = {
                        "qty": size_res.recommended_qty,
                        "entry_price": fill_px,
                        "side": pos_side,
                        "bar_ts": bar_ts,
                    }
                    last_bar_by_symbol[sym] = bar_ts
                    actions.append({
                        "symbol": sym,
                        "action": "entry",
                        "side": pos_side,
                        "bar_ts": bar_ts,
                        "price": exec_price,
                        "qty": size_res.recommended_qty,
                        "executed": True,
                        "order": res,
                    })
                except Exception as exc:
                    deployment.last_error = str(exc)[:240]
                    actions.append({
                        "symbol": sym,
                        "action": "entry",
                        "bar_ts": bar_ts,
                        "executed": False,
                        "error": str(exc)[:180],
                    })

        deployment.last_evaluated_at = now
        deployment.last_signal = last_sig_label
        if not dry_evaluate:
            # Keep bounded per-symbol bar tracking in sidecar_metadata
            if len(last_bar_by_symbol) > 100:
                trimmed = dict(list(last_bar_by_symbol.items())[-100:])
                last_bar_by_symbol = trimmed
            sidecar_meta["last_bar_by_symbol"] = last_bar_by_symbol
            sidecar_meta["open_positions"] = open_positions
            deployment.sidecar_metadata = sidecar_meta
        if actions and all(a.get("executed", True) or str(a.get("action", "")).startswith(("already_", "entry_skipped_", "exit_skipped_")) for a in actions):
            deployment.last_error = None
        db.flush()
        return {
            "deployment_id": deployment.id,
            "name": deployment.name,
            "status": "evaluated",
            "signal": last_sig_label,
            "open_positions": len(open_positions),
            "actions": actions,
            "evaluated_at": now.isoformat(),
        }

    async def _execute_order(
        self,
        db: Session,
        *,
        deployment: StrategyDeployment,
        symbol: str,
        side: str,
        qty: float,
        price: float,
        stop_loss: float | None,
        take_profit: float | None,
        reduce_only: bool,
        leverage: float = 1.0,
        margin_mode: str = "cash",
        authoritative_price: bool = False,
    ) -> dict[str, Any]:
        if self._is_paper_mode(deployment):
            res = await self._paper.place_paper_order(
                db,
                tenant_id=deployment.tenant_id,
                symbol=symbol,
                side=side,
                qty=qty,
                limit_price=price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                source_type=f"deployment:{deployment.id}",
                reduce_only=reduce_only,
                leverage=leverage,
                margin_mode=margin_mode,
                authoritative_price=authoritative_price,
            )
        else:
            res = await self._broker.place_order(
                db,
                tenant_id=deployment.tenant_id,
                symbol=symbol,
                side=side,
                qty=qty,
                order_type="market",
                provider_name=deployment.broker_provider,
                reduce_only=reduce_only,
                stop_loss=stop_loss,
                take_profit=take_profit,
                leverage=leverage,
                margin_mode=margin_mode,
            )

        # Real-time iPhone Bark + WebSocket push on every executed strategy trade
        try:
            from app.services.notification_dispatcher import notify_trade_event

            mode_tag = "模拟" if self._is_paper_mode(deployment) else "实盘"
            dep_name = (deployment.name or f"策略 #{deployment.id}").strip()
            fill_px = float(res.get("fill_price") or price or 0.0)
            px_str = f"{fill_px:.6g}" if fill_px > 0 else "-"
            is_partial = bool(res.get("partial_close"))

            if is_partial:
                rpnl = float(res.get("realized_pnl") or 0.0)
                rem = float(res.get("remaining_size_usdt") or 0.0)
                sign = "+" if rpnl >= 0 else ""
                title = f"🎯 阶梯止盈 · {symbol}"
                body = f"[{mode_tag}] {dep_name}｜成交 {px_str}｜落袋 {sign}${rpnl:.2f}｜剩余 ${rem:.2f}"
                ws_ch = "signal_new"
            elif reduce_only:
                rpnl = float(res.get("realized_pnl") or 0.0)
                sign = "+" if rpnl >= 0 else ""
                emoji = "✅" if rpnl >= 0 else "🔻"
                title = f"{emoji} 策略平仓 · {symbol}"
                body = f"[{mode_tag}] {dep_name}｜成交 {px_str}｜实现盈亏 {sign}${rpnl:.2f}"
                ws_ch = "signal_new"
            else:
                dir_cn = "开空" if str(side).lower() in ("sell", "short") else "开多"
                emoji = "⚡" if dir_cn == "开空" else "🚀"
                notional = float(res.get("notional_usd") or (qty * fill_px) or 0.0)
                lev_txt = f" · {leverage:g}x" if leverage and leverage > 1.0 else ""
                sl_txt = f"｜SL {stop_loss:.6g}" if stop_loss else ""
                tp_txt = f"｜TP {take_profit:.6g}" if take_profit else ""
                title = f"{emoji} 策略{dir_cn} · {symbol}"
                body = f"[{mode_tag}] {dep_name}｜价 {px_str}｜仓位 ${notional:.0f}{lev_txt}{sl_txt}{tp_txt}"
                ws_ch = "signal_new"

            await notify_trade_event(
                db,
                deployment.tenant_id,
                title=title,
                body=body,
                deep_link="alphaloop://strategies",
                group="AlphaLoop-Trade",
                sound="minuet",
                level="timeSensitive",
                ws_channel=ws_ch,
                ws_payload={
                    "symbol": symbol,
                    "direction": side,
                    "deployment_id": deployment.id,
                    "fill_price": fill_px,
                    "reduce_only": reduce_only,
                },
            )
        except Exception as exc:
            logger.debug("Strategy trade notification skipped for %s: %s", symbol, exc)

        return res

    @staticmethod
    def _record_cycle_heartbeat(payload: dict[str, Any]) -> None:
        try:
            market_data_bus._write_cache("alphaloop:worker:dsl_runner_heartbeat", payload, ttl_s=300.0)
        except Exception:
            pass

    async def run_cycle(self) -> int:
        # Use WorkerSessionLocal (BYPASSRLS in production PostgreSQL) so the background
        # scheduler can see active StrategyDeployment rows across all tenants.
        db = WorkerSessionLocal()
        cycle_err: str | None = None
        active_count = 0
        processed = 0
        try:
            active = (
                db.query(StrategyDeployment)
                .filter(
                    StrategyDeployment.status == "active",
                    (StrategyDeployment.engine_driver == "native_oms") | (StrategyDeployment.engine_driver.is_(None)),
                )
                .order_by(StrategyDeployment.id.asc())
                .limit(50)
                .all()
            )
            active_count = len(active)
            for dep in active:
                try:
                    await self.evaluate_deployment(db, dep, dry_evaluate=False)
                    db.commit()
                    processed += 1
                except Exception as exc:
                    db.rollback()
                    cycle_err = f"dep={dep.id}: {type(exc).__name__}: {str(exc)[:180]}"
                    logger.warning("Deployment %s cycle error: %s", dep.id, exc)
            self._record_cycle_heartbeat({
                "ts": datetime.now(timezone.utc).isoformat(),
                "active_found": active_count,
                "processed": processed,
                "error": cycle_err,
            })
            return processed
        except Exception as exc:
            db.rollback()
            self._record_cycle_heartbeat({
                "ts": datetime.now(timezone.utc).isoformat(),
                "active_found": active_count,
                "processed": processed,
                "error": f"{type(exc).__name__}: {str(exc)[:180]}",
            })
            raise
        finally:
            db.close()


class LiveDSLRunnerScheduler:
    """Periodic background scheduler for managed multi-asset DSL deployments."""

    def __init__(self, interval_s: float = 60.0) -> None:
        self._interval_s = max(15.0, float(interval_s))
        self._runner = LiveDSLStrategyRunner()
        self._task: asyncio.Task | None = None

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self._runner.run_cycle(), timeout=120.0)
            except asyncio.CancelledError:
                raise
            except asyncio.TimeoutError:
                logger.warning("LiveDSLRunnerScheduler cycle timed out after 120s; will retry next interval")
            except Exception as exc:
                logger.warning("LiveDSLRunnerScheduler cycle failed: %s", exc)
            await asyncio.sleep(self._interval_s)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
