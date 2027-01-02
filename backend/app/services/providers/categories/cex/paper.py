"""Unified Simulated Paper Broker — bridges Signal Paper Ledger into the standard BrokerExecutionService protocol."""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import SignalIdentity
from app.services.market_data_bus import market_data_bus
from app.services.paper_signal_service import (
    LADDER_PARTIAL_EXIT_REASON,
    PAPER_MAKER_FEE_RATE,
    PAPER_SLIPPAGE_RATE,
    PAPER_TAKER_FEE_RATE,
    PaperSignalService,
    _fetch_binance_batch_prices,
    _fetch_binance_funding_rates,
    _fetch_binance_recent_1m_extrema,
    _load_funding_ledger,
    apply_execution_slippage,
    calc_liquidation_price,
    clear_funding_ledger,
    get_position_entry_fee_rate,
    get_position_funding_usdt,
    round_price,
    set_position_entry_fee_rate,
    transfer_partial_funding_usdt,
)
from app.services.system_settings import SystemSettingsService

DEFAULT_PAPER_STARTING_EQUITY = 100_000.0
PAPER_EQUITY_SETTING_PREFIX = "paper_account.starting_equity"
PAPER_REGIME_SETTING_PREFIX = "paper_account.regime"
PAPER_SETTING_CATEGORY = "trading"
_ACCOUNT_MTM_LAST_TS: dict[int | None, float] = {}
_ACCOUNT_MTM_COOLDOWN_S: float = 20.0
_LEV_PATTERN = re.compile(r":(\d+(?:\.\d+)?)x$", re.IGNORECASE)


def _starting_equity_key(tenant_id: int | None) -> str:
    return (
        f"{PAPER_EQUITY_SETTING_PREFIX}.tenant.{tenant_id}"
        if tenant_id is not None
        else PAPER_EQUITY_SETTING_PREFIX
    )


def _regime_key(tenant_id: int | None) -> str:
    return (
        f"{PAPER_REGIME_SETTING_PREFIX}.tenant.{tenant_id}"
        if tenant_id is not None
        else PAPER_REGIME_SETTING_PREFIX
    )


class PaperBrokerService:
    """Manages unified simulated multi-asset orders & positions via PaperSignalPosition ledger."""

    @staticmethod
    def get_starting_equity(db: Session, *, tenant_id: int | None) -> float:
        row = SystemSettingsService().get(db, _starting_equity_key(tenant_id))
        if row is not None and isinstance(row.value, dict):
            try:
                val = float(row.value.get("starting_equity", DEFAULT_PAPER_STARTING_EQUITY))
                if val >= 100.0:
                    return round(val, 2)
            except (TypeError, ValueError):
                pass
        return DEFAULT_PAPER_STARTING_EQUITY

    @staticmethod
    def set_starting_equity(
        db: Session,
        *,
        tenant_id: int | None,
        starting_equity: float,
        updated_by: str = "web",
    ) -> float:
        clean = round(max(100.0, float(starting_equity)), 2)
        SystemSettingsService().upsert(
            db,
            _starting_equity_key(tenant_id),
            {"starting_equity": clean},
            PAPER_SETTING_CATEGORY,
            updated_by=updated_by,
        )
        db.flush()
        return clean

    @staticmethod
    def get_equity_regime(db: Session, *, tenant_id: int | None) -> dict[str, Any] | None:
        """Return the current paper capital regime for equity/drawdown series.

        Capital changes start a new drawdown peak regime. Accounts that changed
        starting equity before regime markers existed fall back to the starting
        equity setting's updated_at so old capital peaks (e.g. $100k -> $1k) do not
        masquerade as drawdown losses.
        """
        row = SystemSettingsService().get(db, _regime_key(tenant_id))
        if row is not None and isinstance(row.value, dict) and row.value.get("start_date"):
            return row.value
        se_row = SystemSettingsService().get(db, _starting_equity_key(tenant_id))
        if se_row is not None and isinstance(se_row.value, dict) and se_row.updated_at is not None:
            upd = se_row.updated_at
            if upd.tzinfo is None:
                upd = upd.replace(tzinfo=timezone.utc)
            try:
                base_eq = float(se_row.value.get("starting_equity", DEFAULT_PAPER_STARTING_EQUITY))
            except (TypeError, ValueError):
                base_eq = DEFAULT_PAPER_STARTING_EQUITY
            return {
                "started_at": upd.isoformat(),
                "start_date": upd.strftime("%Y-%m-%d"),
                "base_equity": round(base_eq, 2),
            }
        return None

    @staticmethod
    def _tenant_filter(query: Any, tenant_id: int | None) -> Any:
        if tenant_id is not None:
            return query.filter(PaperSignalPosition.tenant_id == tenant_id)
        return query.filter(PaperSignalPosition.tenant_id.is_(None))

    @staticmethod
    def _resolve_position_leverages(
        db: Session,
        rows: list[PaperSignalPosition],
    ) -> dict[str, float]:
        """Resolve effective leverage for open/pending positions from source_type or StrategyDeployment."""
        dep_ids: set[int] = set()
        for r in rows:
            src = str(r.source_type or "")
            if src.startswith("deployment:"):
                try:
                    dep_ids.add(int(src.split(":", 2)[1]))
                except (IndexError, ValueError):
                    pass
        dep_lev_map: dict[int, float] = {}
        if dep_ids:
            try:
                from app.models.v3_execution import StrategyDeployment

                deps = db.query(StrategyDeployment).filter(StrategyDeployment.id.in_(dep_ids)).all()
                for d in deps:
                    dsl = d.dsl_snapshot if isinstance(d.dsl_snapshot, dict) else {}
                    risk = dsl.get("risk") if isinstance(dsl.get("risk"), dict) else {}
                    raw_lev = risk.get("leverage")
                    if raw_lev is None and isinstance(d.sidecar_metadata, dict):
                        raw_lev = d.sidecar_metadata.get("leverage")
                    try:
                        dep_lev_map[d.id] = max(1.0, min(float(raw_lev or 1.0), 50.0))
                    except (TypeError, ValueError):
                        dep_lev_map[d.id] = 1.0
            except Exception:
                pass

        out: dict[str, float] = {}
        for r in rows:
            src = str(r.source_type or "")
            lev = 1.0
            m = _LEV_PATTERN.search(src)
            if m:
                try:
                    lev = max(1.0, min(float(m.group(1)), 50.0))
                except ValueError:
                    lev = 1.0
            elif src.startswith("deployment:"):
                try:
                    did = int(src.split(":", 2)[1])
                    lev = dep_lev_map.get(did, 1.0)
                except (IndexError, ValueError):
                    lev = 1.0
            out[str(r.id)] = lev
        return out

    async def get_account_summary(self, db: Session, *, tenant_id: int | None) -> dict[str, Any]:
        # In production (BACKGROUND_LOOPS_ENABLED=false), the dedicated worker container runs
        # PaperSignalMarkToMarketScheduler every 15s, so API reads return directly from PostgreSQL (<10ms).
        # In single-process dev mode, opportunistically warm batch prices at most once per 20s (2s cap).
        from app.config import settings

        if settings.background_loops_enabled and not os.environ.get("PYTEST_CURRENT_TEST"):
            now_m = time.monotonic()
            if (now_m - _ACCOUNT_MTM_LAST_TS.get(tenant_id, 0.0)) >= _ACCOUNT_MTM_COOLDOWN_S:
                _ACCOUNT_MTM_LAST_TS[tenant_id] = now_m
                try:
                    import asyncio

                    open_syms = [
                        r.symbol
                        for r in self._tenant_filter(
                            db.query(PaperSignalPosition).filter(
                                PaperSignalPosition.status.in_(("open", "pending"))
                            ),
                            tenant_id,
                        ).all()
                        if r.symbol
                    ]
                    if open_syms:
                        await asyncio.wait_for(
                            asyncio.to_thread(_fetch_binance_batch_prices, open_syms),
                            timeout=2.0,
                        )
                        mtm_res = PaperSignalService(db).refresh_open_positions(
                            tenant_id=tenant_id,
                            fetch_1m_extrema=False,
                        )
                        if mtm_res.get("updated", 0) > 0 or mtm_res.get("closed", 0) > 0:
                            db.commit()
                except Exception:
                    pass

        all_rows = self._tenant_filter(db.query(PaperSignalPosition), tenant_id).all()
        starting_equity = self.get_starting_equity(db, tenant_id=tenant_id)
        closed_rows = [r for r in all_rows if r.status == "closed"]
        # Ladder partial-TP tranches are slices of ONE position: keep their realized
        # PnL, but never count them as closed trades or wins.
        closed_trade_rows = [r for r in closed_rows if r.exit_reason != LADDER_PARTIAL_EXIT_REASON]
        open_rows = [r for r in all_rows if r.status == "open"]
        pending_rows = [r for r in all_rows if r.status == "pending"]
        cancelled_rows = [r for r in all_rows if r.status == "cancelled"]

        lev_map = self._resolve_position_leverages(db, open_rows + pending_rows)
        realized = sum(float(r.pnl_usdt or 0.0) for r in closed_rows)
        unrealized = sum(float(r.pnl_usdt or 0.0) for r in open_rows)
        notional_exposure = sum(float(r.size_usdt or 0.0) for r in open_rows)
        used_margin = sum(float(r.size_usdt or 0.0) / lev_map.get(str(r.id), 1.0) for r in open_rows)
        frozen_margin = sum(float(r.size_usdt or 0.0) / lev_map.get(str(r.id), 1.0) for r in pending_rows)
        equity = starting_equity + realized + unrealized
        buying_power = max(0.0, equity - used_margin - frozen_margin)
        wins = sum(1 for r in closed_trade_rows if float(r.pnl_usdt or 0.0) > 0)
        win_rate_pct = (
            round((wins / len(closed_trade_rows)) * 100.0, 2) if closed_trade_rows else None
        )
        funding_ledger = _load_funding_ledger(db, tenant_id)
        open_ids = {str(r.id) for r in open_rows}
        funding_pnl_usdt = round(
            sum(
                float(v.get("accrued_usdt") or 0.0)
                for k, v in funding_ledger.items()
                if k in open_ids and isinstance(v, dict)
            ),
            2,
        )

        return {
            "provider": "paper",
            "mode": "paper",
            "currency": "USD",
            "starting_equity": round(starting_equity, 2),
            "equity": round(equity, 2),
            "cash": round(buying_power, 2),
            "buying_power": round(buying_power, 2),
            "margin_buying_power_2x": round(buying_power * 2.0, 2),
            "day_trade_buying_power_4x": round(buying_power * 4.0, 2),
            "used_margin": round(used_margin, 2),
            "notional_exposure": round(notional_exposure, 2),
            "frozen_margin": round(frozen_margin, 2),
            "realized_pnl": round(realized, 2),
            "unrealized_pnl": round(unrealized, 2),
            "funding_pnl_usdt": funding_pnl_usdt,
            "total_pnl": round(realized + unrealized, 2),
            "open_count": len(open_rows),
            "pending_count": len(pending_rows),
            "closed_count": len(closed_trade_rows),
            "cancelled_count": len(cancelled_rows),
            "win_rate_pct": win_rate_pct,
            "fee_model": {
                "taker_bps": round(PAPER_TAKER_FEE_RATE * 10_000, 2),
                "maker_bps": round(PAPER_MAKER_FEE_RATE * 10_000, 2),
                "slippage_bps": round(PAPER_SLIPPAGE_RATE * 10_000, 2),
            },
        }

    async def reset_account(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        starting_equity: float = DEFAULT_PAPER_STARTING_EQUITY,
        clear_positions: bool = False,
        updated_by: str = "web",
    ) -> dict[str, Any]:
        self.set_starting_equity(
            db,
            tenant_id=tenant_id,
            starting_equity=starting_equity,
            updated_by=updated_by,
        )
        cleared_count = 0
        if clear_positions:
            q = self._tenant_filter(db.query(PaperSignalPosition), tenant_id)
            cleared_count = q.delete(synchronize_session="fetch")
            clear_funding_ledger(db, tenant_id)
            db.flush()
        summary = await self.get_account_summary(db, tenant_id=tenant_id)
        now_dt = datetime.now(timezone.utc)
        SystemSettingsService().upsert(
            db,
            _regime_key(tenant_id),
            {
                "started_at": now_dt.isoformat(),
                "start_date": now_dt.strftime("%Y-%m-%d"),
                "base_equity": summary["equity"],
                "starting_equity": summary["starting_equity"],
            },
            PAPER_SETTING_CATEGORY,
            updated_by=updated_by,
        )
        db.flush()
        summary["cleared_count"] = int(cleared_count)
        return summary

    async def place_paper_order(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        symbol: str,
        side: str,
        qty: float,
        order_type: str = "market",
        limit_price: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        source_type: str = "unified_paper",
        reduce_only: bool = False,
        leverage: float | None = None,
        margin_mode: str | None = None,
        authoritative_price: bool = False,
    ) -> dict[str, Any]:
        clean_sym = symbol.strip().upper()
        clean_side = "short" if str(side).lower() in ("sell", "short") else "long"
        clean_order_type = "limit" if str(order_type).lower() == "limit" else "market"

        explicit_limit = float(limit_price) if limit_price and float(limit_price) > 0 else 0.0
        if clean_order_type == "limit" and explicit_limit <= 0:
            raise ValueError("Limit order requires a positive limit_price")

        # Fetch live market quote unless caller already supplied an authoritative Futures price
        # (prevents Spot-vs-Futures basis distortion on squeezed perpetuals with negative funding).
        market_price = 0.0
        if not (authoritative_price and explicit_limit > 0 and clean_order_type == "market"):
            try:
                q = await market_data_bus.get_quote(clean_sym)
                if q and float(q.get("price") or 0) > 0:
                    market_price = float(q["price"])
            except Exception:
                market_price = 0.0

        # Determine whether a limit order rests on the book as `pending` or executes immediately
        is_pending_limit = False
        if clean_order_type == "limit" and not reduce_only:
            if market_price > 0:
                marketable = (
                    explicit_limit >= market_price
                    if clean_side == "long"
                    else explicit_limit <= market_price
                )
                is_pending_limit = not marketable
            else:
                # Without a live quote, honor the user's explicit limit order as pending
                is_pending_limit = True

        # Resolve execution / order price (apply adverse slippage on market orders, 0 on limit orders)
        is_maker_order = clean_order_type == "limit"
        if is_pending_limit:
            exec_price = explicit_limit
            ref_market_price = market_price if market_price > 0 else explicit_limit
        else:
            if clean_order_type == "limit" and market_price > 0:
                # Marketable limit fills at the prevailing market price (price improvement)
                raw_exec = market_price
            else:
                raw_exec = market_price if market_price > 0 else explicit_limit
            ref_market_price = raw_exec
            exec_price = raw_exec

        if exec_price <= 0:
            raise ValueError(f"Unable to resolve real-time fill price for {clean_sym}")

        # If immediate fill AND (reduce_only or closing opposite open position), settle matching open position
        if not is_pending_limit:
            open_q = self._tenant_filter(
                db.query(PaperSignalPosition).filter(
                    PaperSignalPosition.symbol == clean_sym,
                    PaperSignalPosition.status == "open",
                ),
                tenant_id,
            )
            # Scope deployment-owned orders to their own deployment prefix so multiple active
            # strategies can hold independent positions on the same symbol without interfering.
            if str(source_type or "").startswith("deployment:"):
                target_q = open_q.filter(
                    (PaperSignalPosition.source_type == source_type)
                    | (PaperSignalPosition.source_type.like(f"{source_type}:%"))
                )
            else:
                target_q = open_q

            existing_opposite = target_q.filter(PaperSignalPosition.side != clean_side).first()
            if reduce_only or existing_opposite is not None:
                target = existing_opposite or target_q.first()
                if target is not None:
                    entry = float(target.entry_price or exec_price)
                    cur_size_usdt = float(target.size_usdt or 1000.0)
                    open_qty = (cur_size_usdt / entry) if entry > 0 else 0.0
                    target_entry_fee_rate = get_position_entry_fee_rate(db, tenant_id, str(target.id))

                    # Support partial reduce-only close (e.g. APEX resting limit ladder TP tranches)
                    if reduce_only and open_qty > 0 and 0.0 < float(qty) < (open_qty * 0.98):
                        close_fraction = float(qty) / open_qty
                        closed_entry_notional = round(cur_size_usdt * close_fraction, 2)
                        remaining_entry_notional = round(cur_size_usdt - closed_entry_notional, 2)
                        if closed_entry_notional >= 1.0 and remaining_entry_notional >= 10.0:
                            # Ladder TP tranches execute as resting limit orders (maker fee, 0 slippage)
                            partial_fill_px = apply_execution_slippage(
                                exec_price, target.side, is_entry=False, is_maker=True
                            )
                            partial_funding = transfer_partial_funding_usdt(
                                db, tenant_id, str(target.id), close_fraction
                            )
                            part_pnl_pct, realized_pnl = PaperSignalService._calc_pnl(
                                target.side,
                                entry,
                                partial_fill_px,
                                closed_entry_notional,
                                entry_fee_rate=target_entry_fee_rate,
                                exit_fee_rate=PAPER_MAKER_FEE_RATE,
                                funding_usdt=partial_funding,
                                include_exit_fee=True,
                            )
                            rem_funding = get_position_funding_usdt(db, tenant_id, str(target.id))
                            rem_pnl_pct, rem_pnl_usdt = PaperSignalService._calc_pnl(
                                target.side,
                                entry,
                                partial_fill_px,
                                remaining_entry_notional,
                                entry_fee_rate=target_entry_fee_rate,
                                funding_usdt=rem_funding,
                                include_exit_fee=False,
                            )
                            partial_identity = SignalIdentity()
                            db.add(partial_identity)
                            db.flush()
                            partial_row = PaperSignalPosition(
                                tenant_id=tenant_id,
                                signal_id=partial_identity.id,
                                symbol=target.symbol,
                                side=target.side,
                                source_type=f"{target.source_type}:partial",
                                entry_price=entry,
                                current_price=partial_fill_px,
                                exit_price=partial_fill_px,
                                stop_loss=target.stop_loss,
                                take_profit=target.take_profit,
                                size_usdt=closed_entry_notional,
                                pnl_pct=part_pnl_pct,
                                pnl_usdt=realized_pnl,
                                status="closed",
                                exit_reason="ladder_partial_tp",
                                closed_at=datetime.now(timezone.utc),
                            )
                            db.add(partial_row)
                            target.size_usdt = remaining_entry_notional
                            target.current_price = partial_fill_px
                            target.pnl_pct = rem_pnl_pct
                            target.pnl_usdt = rem_pnl_usdt
                            db.flush()
                            return {
                                "provider": "paper",
                                "order_id": f"paper-partial-{partial_row.id}",
                                "position_id": str(target.id),
                                "partial_position_id": str(partial_row.id),
                                "symbol": clean_sym,
                                "side": side,
                                "order_type": clean_order_type,
                                "qty": float(qty),
                                "fill_price": partial_fill_px,
                                "status": "filled",
                                "partial_close": True,
                                "remaining_size_usdt": remaining_entry_notional,
                                "realized_pnl": realized_pnl,
                                "mode": "paper",
                            }

                    close_fill_px = apply_execution_slippage(
                        exec_price, target.side, is_entry=False, is_maker=is_maker_order
                    )
                    close_funding = get_position_funding_usdt(db, tenant_id, str(target.id))
                    close_pnl_pct, close_pnl_usdt = PaperSignalService._calc_pnl(
                        target.side,
                        entry,
                        close_fill_px,
                        cur_size_usdt,
                        entry_fee_rate=target_entry_fee_rate,
                        exit_fee_rate=PAPER_MAKER_FEE_RATE if is_maker_order else PAPER_TAKER_FEE_RATE,
                        funding_usdt=close_funding,
                        include_exit_fee=True,
                    )
                    target.current_price = close_fill_px
                    target.exit_price = close_fill_px
                    target.pnl_pct = close_pnl_pct
                    target.pnl_usdt = close_pnl_usdt
                    target.status = "closed"
                    target.exit_reason = "paper_broker_close"
                    target.closed_at = datetime.now(timezone.utc)
                    db.flush()
                    return {
                        "provider": "paper",
                        "order_id": f"paper-close-{target.id}",
                        "position_id": str(target.id),
                        "symbol": clean_sym,
                        "side": side,
                        "order_type": clean_order_type,
                        "qty": qty,
                        "fill_price": close_fill_px,
                        "status": "filled",
                        "partial_close": False,
                        "realized_pnl": target.pnl_usdt,
                        "mode": "paper",
                    }
                if reduce_only:
                    raise ValueError(f"No open paper position found for {clean_sym} to close")

        # Opening a new position: apply adverse market entry slippage (0 on limit orders)
        if not is_pending_limit and not is_maker_order:
            exec_price = apply_execution_slippage(
                exec_price, clean_side, is_entry=True, is_maker=False
            )

        # Resolve effective leverage & margin mode (supports Crypto 1x..50x and US Equity 2x Reg-T / 4x Day-Trade)
        resolved_margin_mode = (margin_mode or "").strip().lower()
        if resolved_margin_mode == "reg_t_2x":
            eff_leverage = round(min(max(float(leverage or 2.0), 1.0), 2.0), 2)
        elif resolved_margin_mode == "day_trade_4x":
            eff_leverage = round(min(max(float(leverage or 4.0), 1.0), 4.0), 2)
        elif resolved_margin_mode == "cash":
            eff_leverage = 1.0
        else:
            eff_leverage = round(min(max(float(leverage or 1.0), 1.0), 50.0), 2)
            if not resolved_margin_mode:
                resolved_margin_mode = "isolated" if eff_leverage > 1.0 else "cash"

        size_usdt = round(max(10.0, float(qty) * exec_price), 2)
        # The ledger is notional-denominated and enforces a $10 dust floor, so the
        # response must report the quantity that was actually booked — never the
        # requested one, which would make qty * fill_price disagree with notional_usd.
        effective_qty = round(size_usdt / exec_price, 8)
        required_margin = round(size_usdt / eff_leverage, 2)
        est_liq = calc_liquidation_price(clean_side, exec_price, eff_leverage)

        sl = (
            round_price(float(stop_loss))
            if (stop_loss and float(stop_loss) > 0)
            else (round_price(exec_price * 0.97) if clean_side == "long" else round_price(exec_price * 1.03))
        )
        tp = (
            round_price(float(take_profit))
            if (take_profit and float(take_profit) > 0)
            else (round_price(exec_price * 1.06) if clean_side == "long" else round_price(exec_price * 0.94))
        )

        # Ensure parent SignalIdentity row exists so PostgreSQL FK constraint is satisfied
        identity = SignalIdentity()
        db.add(identity)
        db.flush()

        effective_source = source_type
        if eff_leverage > 1.0 and source_type == "unified_paper":
            effective_source = f"unified_paper:{resolved_margin_mode}:{eff_leverage:g}x"

        row_status = "pending" if is_pending_limit else "open"
        entry_fee_rate = PAPER_MAKER_FEE_RATE if is_maker_order else PAPER_TAKER_FEE_RATE
        init_pnl_pct, init_pnl_usdt = (0.0, 0.0)
        if row_status == "open":
            init_pnl_pct, init_pnl_usdt = PaperSignalService._calc_pnl(
                clean_side,
                exec_price,
                ref_market_price,
                size_usdt,
                entry_fee_rate=entry_fee_rate,
                include_exit_fee=False,
            )
        pos = PaperSignalPosition(
            tenant_id=tenant_id,
            signal_id=identity.id,
            symbol=clean_sym,
            source_type=effective_source,
            side=clean_side,
            entry_price=exec_price,
            current_price=ref_market_price,
            stop_loss=sl,
            take_profit=tp,
            size_usdt=size_usdt,
            status=row_status,
            pnl_pct=init_pnl_pct,
            pnl_usdt=init_pnl_usdt,
        )
        db.add(pos)
        db.flush()
        if row_status == "open":
            # A pending limit row records its rate when it fills, not here.
            set_position_entry_fee_rate(db, tenant_id, str(pos.id), entry_fee_rate)
        return {
            "provider": "paper",
            "order_id": f"paper-{pos.id}",
            "position_id": str(pos.id),
            "signal_id": str(identity.id),
            "symbol": clean_sym,
            "side": side,
            "order_type": clean_order_type,
            "qty": effective_qty,
            "requested_qty": qty,
            "limit_price": explicit_limit if clean_order_type == "limit" else None,
            "fill_price": None if is_pending_limit else exec_price,
            "stop_loss": sl,
            "take_profit": tp,
            "notional_usd": size_usdt,
            "leverage": eff_leverage,
            "margin_mode": resolved_margin_mode,
            "required_margin": required_margin,
            "est_liquidation_price": est_liq,
            "status": "pending" if is_pending_limit else "filled",
            "mode": "paper",
        }

    async def cancel_paper_order(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        order_id: str,
    ) -> dict[str, Any]:
        raw = order_id.strip()
        if raw.startswith("paper-"):
            raw = raw[len("paper-"):]
        try:
            target_uuid = uuid.UUID(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid paper order id: {order_id}") from exc

        q = self._tenant_filter(
            db.query(PaperSignalPosition).filter(
                (PaperSignalPosition.id == target_uuid) | (PaperSignalPosition.signal_id == target_uuid)
            ),
            tenant_id,
        )
        row = q.first()
        if row is None:
            raise LookupError(f"Paper order {order_id} not found")
        if row.status != "pending":
            raise ValueError(f"Paper order {order_id} is '{row.status}' and cannot be cancelled")

        row.status = "cancelled"
        row.exit_reason = "cancelled"
        row.pnl_pct = 0.0
        row.pnl_usdt = 0.0
        row.closed_at = datetime.now(timezone.utc)
        db.flush()
        return {
            "provider": "paper",
            "order_id": f"paper-{row.id}",
            "position_id": str(row.id),
            "symbol": row.symbol,
            "status": "cancelled",
            "mode": "paper",
        }
