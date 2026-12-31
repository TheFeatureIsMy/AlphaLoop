"""Portfolio Equity Snapshot, Trading Journal, and Open-Position Correlation Matrix service."""
from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from app.domain.paper_signal import PaperSignalPosition
from app.models.v3_execution import PortfolioEquitySnapshot, TradeJournalEntry
from app.services.broker_execution_service import BrokerExecutionService
from app.services.market_data_bus import market_data_bus
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.risk_rules_service import RiskRulesService

logger = logging.getLogger(__name__)

# Short in-memory TTL caches so repeated cockpit/dashboard polls return in <50ms
_SNAPSHOT_LAST_TS: dict[tuple[int | None, bool], float] = {}
_SNAPSHOT_COOLDOWN_S: float = 20.0
_CORR_CACHE: dict[tuple[int | None, tuple[str, ...]], tuple[float, dict[str, Any]]] = {}
_CORR_TTL_S: float = 300.0

# Conservative reference FX rates to USD for unified multi-currency equity reporting
FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "USDT": 1.0,
    "USDC": 1.0,
    "CNY": 1.0 / 7.25,
    "RMB": 1.0 / 7.25,
    "HKD": 1.0 / 7.80,
}


def _to_usd(amount: float, currency: str | None) -> float:
    cur = (currency or "USD").strip().upper()
    return float(amount) * FX_TO_USD.get(cur, 1.0)


def _ts_seconds(dt: datetime | None) -> float:
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _in_paper_regime(row: PortfolioEquitySnapshot, regime: dict[str, Any] | None, today_str: str) -> bool:
    if not regime or not regime.get("start_date"):
        return True
    start_date = str(regime["start_date"])
    if row.snapshot_date > start_date:
        return True
    if row.snapshot_date < start_date:
        return False
    if row.snapshot_date == today_str:
        return True
    started_ts = 0.0
    raw = regime.get("started_at")
    if raw:
        try:
            started_ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
        except ValueError:
            started_ts = 0.0
    row_ts = _ts_seconds(row.updated_at or row.created_at)
    return row_ts + 1.0 >= started_ts


def _drawdown_pct_series(values: list[float], base_peak: float = 0.0) -> tuple[list[float], float, float]:
    """Return (per-point, current, max) drawdown as non-negative percentage magnitudes."""
    peak = float(base_peak) if base_peak > 0 else 0.0
    dds: list[float] = []
    max_dd = 0.0
    for v in values:
        if v > peak:
            peak = v
        dd = round(((peak - v) / peak * 100.0) if peak > 0 and v < peak else 0.0, 3)
        dds.append(dd)
        if dd > max_dd:
            max_dd = dd
    cur_dd = dds[-1] if dds else 0.0
    return dds, cur_dd, round(max(max_dd, cur_dd), 3)


class PortfolioJournalService:
    """Aggregates unified multi-market equity curves, trade journal logs, and open-position correlations."""

    async def capture_daily_snapshot(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        include_brokers: bool = True,
    ) -> PortfolioEquitySnapshot:
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # 1. Direct Broker Accounts (skip when querying paper-only cockpit so page load never stalls on external broker APIs)
        broker_usd = 0.0
        breakdown: dict[str, float] = {}
        if include_brokers:
            try:
                ov = await asyncio.wait_for(
                    BrokerExecutionService().get_overview(db, tenant_id=tenant_id),
                    timeout=3.5,
                )
                for acc in ov.get("accounts") or []:
                    eq = float(acc.get("equity") or acc.get("cash") or 0.0)
                    cur = str(acc.get("currency") or "USD")
                    usd_val = round(_to_usd(eq, cur), 2)
                    prov = str(acc.get("provider") or "broker")
                    broker_usd += usd_val
                    breakdown[prov] = round(breakdown.get(prov, 0.0) + usd_val, 2)
            except Exception as exc:
                logger.debug("Broker overview skipped during equity snapshot: %s", exc)

        # 2. Unified Paper Broker Equity
        paper_acc = await PaperBrokerService().get_account_summary(db, tenant_id=tenant_id)
        paper_usd = round(float(paper_acc.get("equity") or 0.0), 2)
        breakdown["paper"] = paper_usd

        # When live brokers are funded, total tracks broker + paper separately; total_equity_usd = broker if funded else paper
        total_usd = round(broker_usd if broker_usd > 0 else paper_usd, 2)

        # Compute previous day delta & peak drawdown
        q = db.query(PortfolioEquitySnapshot)
        q = q.filter(PortfolioEquitySnapshot.tenant_id.is_(None)) if tenant_id is None else q.filter(PortfolioEquitySnapshot.tenant_id == tenant_id)
        history = q.order_by(PortfolioEquitySnapshot.snapshot_date.asc()).all()
        prev_rows = [r for r in history if r.snapshot_date < today_str]
        paper_regime = PaperBrokerService.get_equity_regime(db, tenant_id=tenant_id)
        paper_tracked = broker_usd <= 0
        base_eq = float(paper_regime.get("base_equity") or 0.0) if (paper_tracked and paper_regime) else 0.0
        filtered_prev = [
            r for r in prev_rows
            if not paper_tracked or _in_paper_regime(r, paper_regime, today_str)
        ]
        series_col = "paper_equity_usd" if paper_tracked else "total_equity_usd"
        prev_vals = [
            float(getattr(r, series_col) or 0.0)
            for r in filtered_prev
            if float(getattr(r, series_col) or 0.0) > 0
        ]
        prev_eq = prev_vals[-1] if prev_vals else (base_eq if base_eq > 0 else total_usd)
        daily_pnl = round(total_usd - prev_eq, 2)
        daily_ret_pct = round((daily_pnl / prev_eq * 100.0) if prev_eq > 0 else 0.0, 3)

        peak = max([total_usd] + prev_vals + ([base_eq] if base_eq > 0 else []))
        dd_pct = round(((total_usd - peak) / peak * 100.0) if peak > 0 else 0.0, 3)

        existing = next((r for r in history if r.snapshot_date == today_str), None)
        if existing is None:
            snap = PortfolioEquitySnapshot(
                tenant_id=tenant_id,
                snapshot_date=today_str,
                total_equity_usd=total_usd,
                broker_equity_usd=round(broker_usd, 2),
                paper_equity_usd=paper_usd,
                daily_pnl_usd=daily_pnl,
                daily_return_pct=daily_ret_pct,
                drawdown_pct=dd_pct,
                breakdown_json=breakdown,
            )
            db.add(snap)
        else:
            snap = existing
            snap.total_equity_usd = total_usd
            snap.broker_equity_usd = round(broker_usd, 2)
            snap.paper_equity_usd = paper_usd
            snap.daily_pnl_usd = daily_pnl
            snap.daily_return_pct = daily_ret_pct
            snap.drawdown_pct = dd_pct
            snap.breakdown_json = breakdown
        db.flush()
        return snap

    async def compute_open_correlation_matrix(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        include_brokers: bool = True,
    ) -> dict[str, Any]:
        """Compute pairwise 30-day return Pearson correlation across open positions (parallel + 5m cached)."""
        symbols: list[str] = []
        if include_brokers:
            try:
                ov = await asyncio.wait_for(
                    BrokerExecutionService().get_overview(db, tenant_id=tenant_id),
                    timeout=3.0,
                )
                for p in ov.get("positions") or []:
                    s = str(p.get("symbol") or "").strip().upper()
                    if s and s not in symbols:
                        symbols.append(s)
            except Exception:
                pass

        pq = db.query(PaperSignalPosition).filter(PaperSignalPosition.status == "open")
        pq = pq.filter(PaperSignalPosition.tenant_id == tenant_id) if tenant_id is not None else pq.filter(PaperSignalPosition.tenant_id.is_(None))
        for p in pq.limit(12).all():
            s = str(p.symbol or "").strip().upper()
            if s and s not in symbols:
                symbols.append(s)

        symbols = symbols[:8]
        rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
        threshold = float(rules.correlation_threshold or 0.75)

        if len(symbols) < 2:
            return {
                "symbols": symbols,
                "matrix": [],
                "high_correlation_pairs": [],
                "threshold": threshold,
            }

        cache_key = (tenant_id, tuple(symbols))
        now_m = time.monotonic()
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            cached = _CORR_CACHE.get(cache_key)
            if cached and (now_m - cached[0]) < _CORR_TTL_S:
                return {**cached[1], "threshold": threshold}

        async def _pull_returns(sym: str) -> tuple[str, np.ndarray | None]:
            try:
                candles = await asyncio.wait_for(
                    market_data_bus.get_candles(sym, "1d", limit=35, ttl_s=300.0),
                    timeout=3.0,
                )
                closes = [float(c["close"]) for c in candles if float(c.get("close", 0)) > 0]
                if len(closes) >= 10:
                    arr = np.array(closes, dtype=float)
                    return sym, np.diff(arr) / arr[:-1]
            except Exception:
                pass
            return sym, None

        fetched = await asyncio.gather(*(_pull_returns(s) for s in symbols))
        returns_map: dict[str, np.ndarray] = {s: r for s, r in fetched if r is not None}

        valid_syms = [s for s in symbols if s in returns_map]
        if len(valid_syms) < 2:
            return {
                "symbols": valid_syms,
                "matrix": [],
                "high_correlation_pairs": [],
                "threshold": threshold,
            }

        min_len = min(len(returns_map[s]) for s in valid_syms)
        aligned = np.vstack([returns_map[s][-min_len:] for s in valid_syms])
        corr = np.corrcoef(aligned)

        matrix: list[list[float]] = []
        high_pairs: list[dict[str, Any]] = []
        for i, sa in enumerate(valid_syms):
            row_vals: list[float] = []
            for j, sb in enumerate(valid_syms):
                v = float(corr[i, j])
                if math.isnan(v) or math.isinf(v):
                    v = 1.0 if i == j else 0.0
                v = round(v, 3)
                row_vals.append(v)
                if j > i and abs(v) >= threshold:
                    high_pairs.append({"a": sa, "b": sb, "correlation": v})
            matrix.append(row_vals)

        high_pairs.sort(key=lambda x: abs(x["correlation"]), reverse=True)
        result = {
            "symbols": valid_syms,
            "matrix": matrix,
            "high_correlation_pairs": high_pairs,
            "threshold": threshold,
        }
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            _CORR_CACHE[cache_key] = (now_m, result)
        return result

    async def get_overview(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        account_mode: str = "all",
        include_correlation: bool = True,
    ) -> dict[str, Any]:
        mode = account_mode if account_mode in ("all", "paper", "broker_demo", "live") else "all"
        include_brokers = mode != "paper"
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        sq = db.query(PortfolioEquitySnapshot)
        sq = sq.filter(PortfolioEquitySnapshot.tenant_id.is_(None)) if tenant_id is None else sq.filter(PortfolioEquitySnapshot.tenant_id == tenant_id)
        existing_today = sq.filter(PortfolioEquitySnapshot.snapshot_date == today_str).first()

        # Refresh today's snapshot at most once per 20s in production (always fresh in tests or if missing)
        snap_key = (tenant_id, include_brokers)
        now_m = time.monotonic()
        need_capture = (
            existing_today is None
            or bool(os.environ.get("PYTEST_CURRENT_TEST"))
            or (now_m - _SNAPSHOT_LAST_TS.get(snap_key, 0.0)) >= _SNAPSHOT_COOLDOWN_S
        )
        if need_capture:
            today_snap = await self.capture_daily_snapshot(
                db, tenant_id=tenant_id, include_brokers=include_brokers
            )
            _SNAPSHOT_LAST_TS[snap_key] = now_m
        else:
            today_snap = existing_today

        snaps_desc = sq.order_by(PortfolioEquitySnapshot.snapshot_date.desc()).limit(500).all()
        snaps = list(reversed(snaps_desc))

        paper_regime = PaperBrokerService.get_equity_regime(db, tenant_id=tenant_id)
        start_date = str(paper_regime.get("start_date") or "") if paper_regime else ""
        base_eq = float(paper_regime.get("base_equity") or 0.0) if paper_regime else 0.0

        summary_total = round(float(today_snap.total_equity_usd or 0.0), 2)
        summary_daily_pnl = round(float(today_snap.daily_pnl_usd or 0.0), 2)

        if mode == "paper":
            regime_snaps = [
                s for s in snaps
                if _in_paper_regime(s, paper_regime, today_snap.snapshot_date) and float(s.paper_equity_usd or 0.0) > 0
            ]
            equity_curve = [
                {
                    "date": s.snapshot_date,
                    "total_equity_usd": round(float(s.paper_equity_usd or 0.0), 2),
                    "broker_equity_usd": s.broker_equity_usd,
                    "paper_equity_usd": s.paper_equity_usd,
                    "daily_pnl_usd": 0.0,
                    "daily_return_pct": 0.0,
                    "drawdown_pct": 0.0,
                }
                for s in regime_snaps
            ]
            if base_eq > 0 and start_date and (not equity_curve or equity_curve[0]["date"] > start_date):
                equity_curve.insert(
                    0,
                    {
                        "date": start_date,
                        "total_equity_usd": round(base_eq, 2),
                        "broker_equity_usd": round(float(today_snap.broker_equity_usd or 0.0), 2),
                        "paper_equity_usd": round(base_eq, 2),
                        "daily_pnl_usd": 0.0,
                        "daily_return_pct": 0.0,
                        "drawdown_pct": 0.0,
                    },
                )
            equity_curve = equity_curve[-180:]
            values = [float(r["total_equity_usd"]) for r in equity_curve]
            dd_list, summary_dd, summary_max_dd = _drawdown_pct_series(
                values if values else [round(float(today_snap.paper_equity_usd or 0.0), 2)],
                base_peak=base_eq,
            )
            for i, row in enumerate(equity_curve):
                row["drawdown_pct"] = dd_list[i]
                prev_val = values[i - 1] if i > 0 else base_eq
                if prev_val > 0:
                    pnl = round(values[i] - prev_val, 2)
                    row["daily_pnl_usd"] = pnl
                    row["daily_return_pct"] = round(pnl / prev_val * 100.0, 3)
            summary_total = round(float(today_snap.paper_equity_usd or 0.0), 2)
            if len(values) >= 2:
                summary_daily_pnl = round(values[-1] - values[-2], 2)
            elif base_eq > 0 and values:
                summary_daily_pnl = round(values[-1] - base_eq, 2)
            else:
                summary_daily_pnl = 0.0
        elif mode in ("live", "broker_demo"):
            live_snaps = [s for s in snaps if float(s.broker_equity_usd or 0.0) > 0][-180:]
            equity_curve = [
                {
                    "date": s.snapshot_date,
                    "total_equity_usd": round(float(s.broker_equity_usd or 0.0), 2),
                    "broker_equity_usd": s.broker_equity_usd,
                    "paper_equity_usd": s.paper_equity_usd,
                    "daily_pnl_usd": 0.0,
                    "daily_return_pct": 0.0,
                    "drawdown_pct": 0.0,
                }
                for s in live_snaps
            ]
            values = [float(r["total_equity_usd"]) for r in equity_curve]
            dd_list, summary_dd, summary_max_dd = _drawdown_pct_series(values)
            for i, row in enumerate(equity_curve):
                row["drawdown_pct"] = dd_list[i]
                if i > 0:
                    pnl = round(values[i] - values[i - 1], 2)
                    row["daily_pnl_usd"] = pnl
                    row["daily_return_pct"] = round(pnl / values[i - 1] * 100.0, 3) if values[i - 1] > 0 else 0.0
            summary_total = round(float(today_snap.broker_equity_usd or 0.0), 2)
            summary_daily_pnl = round(values[-1] - values[-2], 2) if len(values) >= 2 else 0.0
        else:
            paper_backed = float(today_snap.broker_equity_usd or 0.0) <= 0
            all_snaps = (
                [s for s in snaps if _in_paper_regime(s, paper_regime, today_snap.snapshot_date)]
                if paper_backed else list(snaps)
            )
            equity_curve = [
                {
                    "date": s.snapshot_date,
                    "total_equity_usd": s.total_equity_usd,
                    "broker_equity_usd": s.broker_equity_usd,
                    "paper_equity_usd": s.paper_equity_usd,
                    "daily_pnl_usd": s.daily_pnl_usd,
                    "daily_return_pct": s.daily_return_pct,
                    "drawdown_pct": 0.0,
                }
                for s in all_snaps[-180:]
            ]
            values = [float(r["total_equity_usd"] or 0.0) for r in equity_curve]
            dd_list, summary_dd, summary_max_dd = _drawdown_pct_series(
                values, base_peak=(base_eq if paper_backed else 0.0)
            )
            for i, row in enumerate(equity_curve):
                row["drawdown_pct"] = dd_list[i]

        # Journal entries indexed by trade_ref (strict tenant isolation)
        jq = db.query(TradeJournalEntry)
        jq = jq.filter(TradeJournalEntry.tenant_id.is_(None)) if tenant_id is None else jq.filter(TradeJournalEntry.tenant_id == tenant_id)
        journal_rows = jq.order_by(TradeJournalEntry.closed_at.desc()).limit(200).all()
        journal_by_ref = {r.trade_ref: r for r in journal_rows}

        # Merge closed paper positions into unified trade log (strict tenant isolation)
        pq = db.query(PaperSignalPosition).filter(PaperSignalPosition.status == "closed")
        pq = pq.filter(PaperSignalPosition.tenant_id == tenant_id) if tenant_id is not None else pq.filter(PaperSignalPosition.tenant_id.is_(None))
        closed_paper = pq.order_by(PaperSignalPosition.closed_at.desc()).limit(150).all()

        trades: list[dict[str, Any]] = []
        seen_refs: set[str] = set()
        calendar_map: dict[str, dict[str, Any]] = defaultdict(lambda: {"date": "", "pnl_usd": 0.0, "trades": 0, "wins": 0})
        source_buckets: dict[str, list[float]] = defaultdict(list)

        for p in closed_paper:
            if account_mode not in ("all", "paper"):
                continue
            ref = f"paper:{p.id}"
            seen_refs.add(ref)
            j = journal_by_ref.get(ref)
            pnl_usd = float(p.pnl_usdt or 0.0)
            pnl_pct = float(p.pnl_pct or 0.0)
            entry = float(p.entry_price or 0.0)
            sl = float(p.stop_loss or 0.0)
            risk_pct = abs(entry - sl) / entry * 100.0 if entry > 0 and sl > 0 else 3.0
            r_mult = round(pnl_pct / risk_pct, 2) if risk_pct > 0 else None
            closed_dt = p.closed_at or p.opened_at or datetime.now(timezone.utc)
            date_key = closed_dt.strftime("%Y-%m-%d")

            calendar_map[date_key]["date"] = date_key
            calendar_map[date_key]["pnl_usd"] = round(calendar_map[date_key]["pnl_usd"] + pnl_usd, 2)
            calendar_map[date_key]["trades"] += 1
            if pnl_usd > 0:
                calendar_map[date_key]["wins"] += 1
            source_buckets[str(p.source_type or "signal")].append(pnl_usd)

            trades.append(
                {
                    "trade_ref": ref,
                    "journal_id": j.id if j else None,
                    "account_mode": "paper",
                    "symbol": p.symbol,
                    "side": p.side,
                    "source_type": p.source_type,
                    "entry_price": entry,
                    "exit_price": float(p.exit_price or p.current_price or 0.0),
                    "pnl_usd": round(pnl_usd, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "r_multiple": j.r_multiple if (j and j.r_multiple is not None) else r_mult,
                    "mfe_pct": j.mfe_pct if j else None,
                    "mae_pct": j.mae_pct if j else None,
                    "setup_tag": j.setup_tag if j else None,
                    "mistake_tags": (j.mistake_tags if j else []) or [],
                    "notes": j.notes if j else "",
                    "exit_reason": p.exit_reason,
                    "closed_at": closed_dt.isoformat(),
                }
            )

        for j in journal_rows:
            if j.trade_ref in seen_refs:
                continue
            if account_mode != "all" and j.account_mode != account_mode:
                continue
            date_key = (j.closed_at or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
            calendar_map[date_key]["date"] = date_key
            calendar_map[date_key]["pnl_usd"] = round(calendar_map[date_key]["pnl_usd"] + float(j.pnl_usd or 0.0), 2)
            calendar_map[date_key]["trades"] += 1
            if float(j.pnl_usd or 0.0) > 0:
                calendar_map[date_key]["wins"] += 1
            source_buckets[j.account_mode or "live"].append(float(j.pnl_usd or 0.0))
            trades.append(
                {
                    "trade_ref": j.trade_ref,
                    "journal_id": j.id,
                    "account_mode": j.account_mode,
                    "symbol": j.symbol,
                    "side": j.side,
                    "source_type": j.setup_tag or j.account_mode,
                    "entry_price": j.entry_price,
                    "exit_price": j.exit_price,
                    "pnl_usd": round(float(j.pnl_usd or 0.0), 2),
                    "pnl_pct": round(float(j.pnl_pct or 0.0), 2),
                    "r_multiple": j.r_multiple,
                    "mfe_pct": j.mfe_pct,
                    "mae_pct": j.mae_pct,
                    "setup_tag": j.setup_tag,
                    "mistake_tags": j.mistake_tags or [],
                    "notes": j.notes or "",
                    "exit_reason": "journal",
                    "closed_at": j.closed_at.isoformat() if j.closed_at else None,
                }
            )

        source_expectancy = []
        for src, pnls in source_buckets.items():
            wins = [x for x in pnls if x > 0]
            losses = [x for x in pnls if x <= 0]
            wr = len(wins) / len(pnls) if pnls else 0.0
            avg_win = sum(wins) / len(wins) if wins else 0.0
            avg_loss = abs(sum(losses) / len(losses)) if losses else 0.0
            expectancy = wr * avg_win - (1.0 - wr) * avg_loss
            source_expectancy.append(
                {
                    "source": src,
                    "trades": len(pnls),
                    "win_rate_pct": round(wr * 100.0, 1),
                    "avg_win_usd": round(avg_win, 2),
                    "avg_loss_usd": round(avg_loss, 2),
                    "expectancy_usd": round(expectancy, 2),
                    "total_pnl_usd": round(sum(pnls), 2),
                }
            )
        source_expectancy.sort(key=lambda x: x["total_pnl_usd"], reverse=True)

        if include_correlation:
            corr = await self.compute_open_correlation_matrix(
                db, tenant_id=tenant_id, include_brokers=include_brokers
            )
        else:
            corr = {"symbols": [], "matrix": [], "high_correlation_pairs": [], "threshold": 0.75}
        total_trades = len(trades)
        win_trades = sum(1 for t in trades if float(t["pnl_usd"]) > 0)
        total_pnl = round(sum(float(t["pnl_usd"]) for t in trades), 2)

        summary_dd = round(max(0.0, summary_dd), 3)
        summary_max_dd = round(max(summary_max_dd, summary_dd, 0.0), 3)
        return {
            "summary": {
                "total_equity_usd": summary_total,
                "broker_equity_usd": today_snap.broker_equity_usd,
                "paper_equity_usd": today_snap.paper_equity_usd,
                "daily_pnl_usd": summary_daily_pnl,
                "drawdown_pct": summary_dd,
                "max_drawdown_pct": summary_max_dd,
                "breakdown": today_snap.breakdown_json,
                "closed_trades": total_trades,
                "win_rate_pct": round((win_trades / total_trades * 100.0) if total_trades else 0.0, 1),
                "total_realized_pnl_usd": total_pnl,
            },
            "equity_curve": equity_curve,
            "calendar_pnl": sorted(calendar_map.values(), key=lambda x: x["date"]),
            "trades": trades[:100],
            "source_expectancy": source_expectancy,
            "correlation": corr,
        }
