"""Portfolio Equity Snapshot, Trading Journal, and Open-Position Correlation Matrix service."""
from __future__ import annotations

import logging
import math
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


class PortfolioJournalService:
    """Aggregates unified multi-market equity curves, trade journal logs, and open-position correlations."""

    async def capture_daily_snapshot(
        self,
        db: Session,
        *,
        tenant_id: int | None,
    ) -> PortfolioEquitySnapshot:
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # 1. Direct Broker Accounts (OKX / Alpaca / Futu / LongPort / QMT)
        broker_usd = 0.0
        breakdown: dict[str, float] = {}
        try:
            ov = await BrokerExecutionService().get_overview(db, tenant_id=tenant_id)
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
        prev_eq = float(prev_rows[-1].total_equity_usd) if prev_rows else total_usd
        daily_pnl = round(total_usd - prev_eq, 2)
        daily_ret_pct = round((daily_pnl / prev_eq * 100.0) if prev_eq > 0 else 0.0, 3)

        peak = max([total_usd] + [float(r.total_equity_usd or 0.0) for r in prev_rows]) if prev_rows else total_usd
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
    ) -> dict[str, Any]:
        """Compute pairwise 30-day return Pearson correlation across all currently open positions."""
        symbols: list[str] = []
        try:
            ov = await BrokerExecutionService().get_overview(db, tenant_id=tenant_id)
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

        returns_map: dict[str, np.ndarray] = {}
        for sym in symbols:
            candles = await market_data_bus.get_candles(sym, "1d", limit=35, ttl_s=60.0)
            closes = [float(c["close"]) for c in candles if float(c.get("close", 0)) > 0]
            if len(closes) >= 10:
                arr = np.array(closes, dtype=float)
                rets = np.diff(arr) / arr[:-1]
                returns_map[sym] = rets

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
        return {
            "symbols": valid_syms,
            "matrix": matrix,
            "high_correlation_pairs": high_pairs,
            "threshold": threshold,
        }

    async def get_overview(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        account_mode: str = "all",
    ) -> dict[str, Any]:
        # Ensure today's snapshot is fresh
        today_snap = await self.capture_daily_snapshot(db, tenant_id=tenant_id)

        sq = db.query(PortfolioEquitySnapshot)
        sq = sq.filter(PortfolioEquitySnapshot.tenant_id.is_(None)) if tenant_id is None else sq.filter(PortfolioEquitySnapshot.tenant_id == tenant_id)
        snaps = sq.order_by(PortfolioEquitySnapshot.snapshot_date.asc()).limit(180).all()

        equity_curve = [
            {
                "date": s.snapshot_date,
                "total_equity_usd": s.total_equity_usd,
                "broker_equity_usd": s.broker_equity_usd,
                "paper_equity_usd": s.paper_equity_usd,
                "daily_pnl_usd": s.daily_pnl_usd,
                "daily_return_pct": s.daily_return_pct,
                "drawdown_pct": s.drawdown_pct,
            }
            for s in snaps
        ]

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

        corr = await self.compute_open_correlation_matrix(db, tenant_id=tenant_id)
        total_trades = len(trades)
        win_trades = sum(1 for t in trades if float(t["pnl_usd"]) > 0)
        total_pnl = round(sum(float(t["pnl_usd"]) for t in trades), 2)

        return {
            "summary": {
                "total_equity_usd": today_snap.total_equity_usd,
                "broker_equity_usd": today_snap.broker_equity_usd,
                "paper_equity_usd": today_snap.paper_equity_usd,
                "daily_pnl_usd": today_snap.daily_pnl_usd,
                "drawdown_pct": today_snap.drawdown_pct,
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
