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

# Display-only caps. Aggregates (`calendar_pnl`, `source_expectancy`, summary
# totals) are always computed over the full row set, never over these slices.
_JOURNAL_DISPLAY_LIMIT = 200
_PAPER_DISPLAY_LIMIT = 150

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


# Marks a snapshot whose broker balance could not be read: the stored broker 0.0 is a
# placeholder, not a measured balance, so the unified total is incomplete.
_BROKER_UNMEASURED_KEY = "_broker_unmeasured"


def broker_component_unmeasured(breakdown: Any) -> bool:
    """True when the snapshot's broker component is a placeholder rather than a reading."""
    return isinstance(breakdown, dict) and _BROKER_UNMEASURED_KEY in breakdown


def _breakdown_has_broker_key(breakdown: Any) -> bool:
    return any(str(k) not in ("paper", _BROKER_UNMEASURED_KEY) for k in (breakdown or {}))


def _to_usd(amount: float, currency: str | None) -> float:
    cur = (currency or "USD").strip().upper()
    return float(amount) * FX_TO_USD.get(cur, 1.0)


def _correlation_payload(
    symbols: list[str],
    matrix: list[list[float]],
    high_pairs: list[dict[str, Any]],
    threshold: float,
    *,
    state: str,
) -> dict[str, Any]:
    """Correlation payload that states whether a matrix was actually computed.

    ``measured`` is False whenever no matrix exists, so a client never reads an empty
    pair list as "no correlated positions".
    """
    return {
        "symbols": symbols,
        "matrix": matrix,
        "high_correlation_pairs": high_pairs,
        "threshold": threshold,
        "state": state,
        "measured": state == "ok",
    }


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


def _unified_equity(row: PortfolioEquitySnapshot) -> float:
    """Broker + paper equity for the unified ("all") view.

    ``PortfolioEquitySnapshot.total_equity_usd`` keeps its legacy broker-preferred
    meaning (``broker if broker > 0 else paper``) so historical rows stay
    comparable; the unified view derives the honest sum from the two components
    that have always been persisted alongside it.
    """
    return round(float(row.broker_equity_usd or 0.0) + float(row.paper_equity_usd or 0.0), 2)


def _initial_stop_from_signal(payload: Any, side: str, entry: float) -> float | None:
    """Re-derive the *initial* stop loss from the originating signal payload.

    ``PaperSignalPosition.stop_loss`` is ratcheted by the trailing-stop logic, so it
    can no longer represent the risk taken at entry.  The signal payload keeps the
    original level, so the same resolution rules used when the position was opened
    are replayed here.  Returns ``None`` when the position has no usable payload.
    """
    if payload is None or entry <= 0:
        return None

    from app.services.paper_signal_service import _parse_pct, round_price

    trig = payload.trigger_condition if isinstance(payload.trigger_condition, dict) else {}
    struct = payload.structured_output if isinstance(payload.structured_output, dict) else {}
    raw = trig.get("stop_loss") or struct.get("stop_loss")
    is_short = str(side).lower() == "short"

    value: float | None = None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and float(raw) > 0:
        value = float(raw)
    elif isinstance(raw, str) and "%" not in raw:
        try:
            value = float(raw.strip().lstrip("$¥"))
        except ValueError:
            value = None
    if value is not None and value > 0:
        on_correct_side = (value > entry) if is_short else (value < entry)
        if on_correct_side:
            return round_price(value)

    pct = _parse_pct(raw, 0.03)
    return round_price(entry * (1.0 + pct) if is_short else entry * (1.0 - pct))


class PortfolioJournalService:
    """Aggregates unified multi-market equity curves, trade journal logs, and open-position correlations."""

    async def capture_daily_snapshot(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        include_brokers: bool = True,
        persist: bool = True,
    ) -> PortfolioEquitySnapshot:
        """Measure today's unified equity and, unless ``persist`` is False, store it.

        A read-only caller passes ``persist=False`` so the measurement is returned as a
        transient row: a GET must not take the database write lock, and this session is
        never committed on such a path, so the INSERT would be rolled back anyway.
        """
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # 1. Direct Broker Accounts (skip when querying paper-only cockpit so page load never stalls on external broker APIs)
        broker_usd = 0.0
        breakdown: dict[str, float] = {}
        broker_read_failed = False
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
                # A per-provider failure leaves the sum short by that provider's balance.
                broker_read_failed = bool(ov.get("errors"))
            except Exception as exc:
                logger.debug("Broker overview skipped during equity snapshot: %s", exc)
                broker_read_failed = True
            if broker_read_failed:
                breakdown[_BROKER_UNMEASURED_KEY] = 1.0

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

        if not persist:
            measured_at = datetime.now(timezone.utc)
            return PortfolioEquitySnapshot(
                tenant_id=tenant_id,
                snapshot_date=today_str,
                total_equity_usd=total_usd,
                broker_equity_usd=round(broker_usd, 2),
                paper_equity_usd=paper_usd,
                daily_pnl_usd=daily_pnl,
                daily_return_pct=daily_ret_pct,
                drawdown_pct=dd_pct,
                breakdown_json=breakdown,
                created_at=measured_at,
                updated_at=measured_at,
            )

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

    @staticmethod
    def _effective_correlation_threshold(db: Session, *, tenant_id: int | None) -> float:
        """The threshold the matrix flags pairs with.

        A stored value outside (0, 1] can never be crossed by |ρ| ≤ 1, so it would flag
        nothing at all; the service default is used instead of an inert threshold.
        """
        rules = RiskRulesService().get_effective(db, tenant_id=tenant_id)
        stored = float(rules.correlation_threshold or 0.0)
        return stored if 0.0 < stored <= 1.0 else RiskRulesService.DEFAULT_CORRELATION_THRESHOLD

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
        threshold = self._effective_correlation_threshold(db, tenant_id=tenant_id)

        if len(symbols) < 2:
            return _correlation_payload(symbols, [], [], threshold, state="insufficient_positions")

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
                closes = [v for v in closes if math.isfinite(v)]
                if len(closes) >= 10:
                    arr = np.array(closes, dtype=float)
                    rets = np.diff(arr) / arr[:-1]
                    # Pearson correlation is undefined for a flat series, so such a symbol is
                    # dropped instead of being reported as uncorrelated (0.0).
                    if np.all(np.isfinite(rets)) and float(np.std(rets)) > 0:
                        return sym, rets
            except Exception:
                pass
            return sym, None

        fetched = await asyncio.gather(*(_pull_returns(s) for s in symbols))
        returns_map: dict[str, np.ndarray] = {s: r for s, r in fetched if r is not None}

        valid_syms = [s for s in symbols if s in returns_map]
        if len(valid_syms) < 2:
            return _correlation_payload(valid_syms, [], [], threshold, state="data_source_unavailable")

        min_len = min(len(returns_map[s]) for s in valid_syms)
        aligned = np.vstack([returns_map[s][-min_len:] for s in valid_syms])
        corr = np.corrcoef(aligned)
        if not np.all(np.isfinite(corr)):
            return _correlation_payload(valid_syms, [], [], threshold, state="data_source_unavailable")

        matrix: list[list[float]] = []
        high_pairs: list[dict[str, Any]] = []
        for i, sa in enumerate(valid_syms):
            row_vals: list[float] = []
            for j, sb in enumerate(valid_syms):
                v = round(float(corr[i, j]), 3)
                row_vals.append(v)
                if j > i and abs(v) >= threshold:
                    high_pairs.append({"a": sa, "b": sb, "correlation": v})
            matrix.append(row_vals)

        high_pairs.sort(key=lambda x: abs(x["correlation"]), reverse=True)
        result = _correlation_payload(valid_syms, matrix, high_pairs, threshold, state="ok")
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            _CORR_CACHE[cache_key] = (now_m, result)
        return result

    def _aggregate_closed_trades(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        account_mode: str,
    ) -> tuple[int, int, float]:
        """Return (closed_trades, wins, realized_pnl_usd) over ALL closed trades.

        Mirrors the de-duplication used to build the display list: a journal entry
        that annotates a closed paper position is represented by that position, so
        it must not be counted twice.
        """
        from sqlalchemy import case, func

        paper_count = paper_wins = 0
        paper_pnl = 0.0
        paper_refs: set[str] = set()
        if account_mode in ("all", "paper"):
            pq = db.query(PaperSignalPosition).filter(PaperSignalPosition.status == "closed")
            pq = (
                pq.filter(PaperSignalPosition.tenant_id == tenant_id)
                if tenant_id is not None
                else pq.filter(PaperSignalPosition.tenant_id.is_(None))
            )
            paper_count, paper_wins, paper_pnl = pq.with_entities(
                func.count(PaperSignalPosition.id),
                func.coalesce(func.sum(case((PaperSignalPosition.pnl_usdt > 0, 1), else_=0)), 0),
                func.coalesce(func.sum(PaperSignalPosition.pnl_usdt), 0.0),
            ).one()
            paper_refs = {f"paper:{pid}" for (pid,) in pq.with_entities(PaperSignalPosition.id).all()}

        jq = db.query(TradeJournalEntry)
        jq = (
            jq.filter(TradeJournalEntry.tenant_id == tenant_id)
            if tenant_id is not None
            else jq.filter(TradeJournalEntry.tenant_id.is_(None))
        )
        if account_mode != "all":
            jq = jq.filter(TradeJournalEntry.account_mode == account_mode)
        journal_count, journal_wins, journal_pnl = jq.with_entities(
            func.count(TradeJournalEntry.id),
            func.coalesce(func.sum(case((TradeJournalEntry.pnl_usd > 0, 1), else_=0)), 0),
            func.coalesce(func.sum(TradeJournalEntry.pnl_usd), 0.0),
        ).one()

        # Subtract journal rows already represented by a closed paper position.
        if paper_refs:
            dup_rows = jq.filter(TradeJournalEntry.trade_ref.like("paper:%")).all()
            dups = [r for r in dup_rows if r.trade_ref in paper_refs]
            if dups:
                journal_count -= len(dups)
                journal_wins -= sum(1 for r in dups if float(r.pnl_usd or 0.0) > 0)
                journal_pnl -= sum(float(r.pnl_usd or 0.0) for r in dups)

        total_trades = int(paper_count or 0) + int(journal_count or 0)
        win_trades = int(paper_wins or 0) + int(journal_wins or 0)
        total_pnl = round(float(paper_pnl or 0.0) + float(journal_pnl or 0.0), 2)
        return total_trades, win_trades, total_pnl

    async def get_overview(
        self,
        db: Session,
        *,
        tenant_id: int | None,
        account_mode: str = "all",
        include_correlation: bool = True,
        persist_snapshot: bool = True,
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
                db,
                tenant_id=tenant_id,
                include_brokers=include_brokers,
                persist=persist_snapshot,
            )
            if persist_snapshot:
                _SNAPSHOT_LAST_TS[snap_key] = now_m
        else:
            today_snap = existing_today

        snaps_desc = sq.order_by(PortfolioEquitySnapshot.snapshot_date.desc()).limit(500).all()
        snaps = list(reversed(snaps_desc))
        if need_capture and not persist_snapshot:
            # Nothing was written, so the series carries the fresh measurement in memory
            # in place of the stale row (or missing row) the query returned.
            snaps = [s for s in snaps if s.snapshot_date != today_snap.snapshot_date]
            snaps.append(today_snap)
            snaps.sort(key=lambda r: str(r.snapshot_date or ""))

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
            live_snaps = [
                s for s in snaps
                if float(s.broker_equity_usd or 0.0) > 0
                and not broker_component_unmeasured(s.breakdown_json)
            ][-180:]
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
            # A snapshot whose broker read failed carries a placeholder 0.0; keeping it in the
            # series would draw a cliff that never happened.
            today_incomplete = broker_component_unmeasured(today_snap.breakdown_json)
            paper_backed = float(today_snap.broker_equity_usd or 0.0) <= 0 and not today_incomplete
            all_snaps = [s for s in snaps if not broker_component_unmeasured(s.breakdown_json)]
            if paper_backed:
                all_snaps = [
                    s for s in all_snaps
                    if _in_paper_regime(s, paper_regime, today_snap.snapshot_date)
                ]
            equity_curve = [
                {
                    "date": s.snapshot_date,
                    "total_equity_usd": _unified_equity(s),
                    "broker_equity_usd": s.broker_equity_usd,
                    "paper_equity_usd": s.paper_equity_usd,
                    "daily_pnl_usd": 0.0,
                    "daily_return_pct": 0.0,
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
                prev_val = values[i - 1] if i > 0 else (base_eq if paper_backed else 0.0)
                if prev_val > 0:
                    pnl = round(values[i] - prev_val, 2)
                    row["daily_pnl_usd"] = pnl
                    row["daily_return_pct"] = round(pnl / prev_val * 100.0, 3)
            summary_total = _unified_equity(today_snap)
            if len(values) >= 2:
                summary_daily_pnl = round(values[-1] - values[-2], 2)
            elif base_eq > 0 and values and paper_backed:
                summary_daily_pnl = round(values[-1] - base_eq, 2)
            else:
                summary_daily_pnl = 0.0

        # A provider key in the breakdown is the only evidence that a broker balance read
        # happened: with no account configured, or a read that failed, the stored 0.0 is a
        # placeholder and must not be published as a measured zero.
        broker_measured = _breakdown_has_broker_key(today_snap.breakdown_json)
        broker_incomplete = broker_component_unmeasured(today_snap.breakdown_json)
        has_baseline = len(values) >= 2
        paper_backed_today = float(today_snap.broker_equity_usd or 0.0) <= 0
        if mode == "paper":
            total_equity_known = True
            daily_pnl_known = has_baseline or (base_eq > 0 and len(values) >= 1)
            realized_pnl_known = True
        elif mode in ("live", "broker_demo"):
            total_equity_known = broker_measured and not broker_incomplete
            daily_pnl_known = total_equity_known and has_baseline
            # An empty ledger only proves zero realized P&L while the broker feed is live.
            realized_pnl_known = False
        else:
            # A failed broker read leaves the unified sum short by that balance, so every
            # figure derived from it is unknown — not zero, and not the paper-only total.
            total_equity_known = not broker_incomplete
            daily_pnl_known = (
                has_baseline or (paper_backed_today and base_eq > 0 and len(values) >= 1)
            ) and not broker_incomplete
            realized_pnl_known = not broker_incomplete
        # A drawdown needs a peak, so it shares the baseline requirement of the daily return.
        drawdown_known = daily_pnl_known

        # Journal entries indexed by trade_ref (strict tenant isolation)
        jq = db.query(TradeJournalEntry)
        jq = jq.filter(TradeJournalEntry.tenant_id.is_(None)) if tenant_id is None else jq.filter(TradeJournalEntry.tenant_id == tenant_id)
        # `calendar_pnl` / `source_expectancy` are aggregates over EVERY row, so the
        # full set is loaded; only the display list below stays capped.
        journal_all = jq.order_by(TradeJournalEntry.closed_at.desc()).all()
        journal_by_ref = {r.trade_ref: r for r in journal_all}
        journal_display = journal_all[:_JOURNAL_DISPLAY_LIMIT]

        # Merge closed paper positions into unified trade log (strict tenant isolation)
        pq = db.query(PaperSignalPosition).filter(PaperSignalPosition.status == "closed")
        pq = pq.filter(PaperSignalPosition.tenant_id == tenant_id) if tenant_id is not None else pq.filter(PaperSignalPosition.tenant_id.is_(None))
        # Display list only — totals/win rate are aggregated in SQL below over ALL rows.
        closed_paper_all = pq.order_by(PaperSignalPosition.closed_at.desc()).all()
        closed_paper = closed_paper_all[:_PAPER_DISPLAY_LIMIT]

        # Initial stop losses for the R-multiple (the stored stop is ratcheted by trailing logic)
        signal_payloads: dict[Any, Any] = {}
        if closed_paper:
            try:
                from app.domain.signal import SignalPayload

                wanted = {p.signal_id for p in closed_paper}
                for row in db.query(SignalPayload).filter(SignalPayload.signal_id.in_(wanted)).all():
                    signal_payloads[row.signal_id] = row
            except Exception:
                logger.debug("signal payload lookup for initial stop failed", exc_info=True)

        trades: list[dict[str, Any]] = []
        seen_refs: set[str] = set()
        calendar_map: dict[str, dict[str, Any]] = defaultdict(lambda: {"date": "", "pnl_usd": 0.0, "trades": 0, "wins": 0})
        source_buckets: dict[str, list[float]] = defaultdict(list)

        # ── Aggregates over the FULL closed set ──────────────────────────────
        # Mirrors `_aggregate_closed_trades`: a journal row that annotates a closed
        # paper position is represented by that position and must not count twice.
        if account_mode in ("all", "paper"):
            for p in closed_paper_all:
                seen_refs.add(f"paper:{p.id}")
                pnl_usd = float(p.pnl_usdt or 0.0)
                closed_dt = p.closed_at or p.opened_at or datetime.now(timezone.utc)
                date_key = closed_dt.strftime("%Y-%m-%d")
                calendar_map[date_key]["date"] = date_key
                calendar_map[date_key]["pnl_usd"] = round(calendar_map[date_key]["pnl_usd"] + pnl_usd, 2)
                calendar_map[date_key]["trades"] += 1
                if pnl_usd > 0:
                    calendar_map[date_key]["wins"] += 1
                source_buckets[str(p.source_type or "signal")].append(pnl_usd)

        for j in journal_all:
            if j.trade_ref in seen_refs:
                continue
            if account_mode != "all" and j.account_mode != account_mode:
                continue
            j_pnl = float(j.pnl_usd or 0.0)
            date_key = (j.closed_at or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
            calendar_map[date_key]["date"] = date_key
            calendar_map[date_key]["pnl_usd"] = round(calendar_map[date_key]["pnl_usd"] + j_pnl, 2)
            calendar_map[date_key]["trades"] += 1
            if j_pnl > 0:
                calendar_map[date_key]["wins"] += 1
            source_buckets[j.account_mode or "live"].append(j_pnl)

        # ── Display list (capped) ────────────────────────────────────────────
        for p in closed_paper:
            if account_mode not in ("all", "paper"):
                continue
            ref = f"paper:{p.id}"
            j = journal_by_ref.get(ref)
            pnl_usd = float(p.pnl_usdt or 0.0)
            pnl_pct = float(p.pnl_pct or 0.0)
            entry = float(p.entry_price or 0.0)
            sl = float(p.stop_loss or 0.0)
            initial_sl = _initial_stop_from_signal(signal_payloads.get(p.signal_id), p.side, entry)
            risk_sl = initial_sl if initial_sl and initial_sl > 0 else sl
            is_short = str(p.side or "").lower() == "short"
            # A stop on the wrong side of entry means the initial risk is unrecoverable
            # (trailing ratchet); report None rather than a fabricated R-multiple.
            stop_ratcheted = risk_sl > 0 and ((risk_sl < entry) if is_short else (risk_sl > entry))
            risk_pct = abs(entry - risk_sl) / entry * 100.0 if entry > 0 and risk_sl > 0 else 3.0
            r_mult = None if stop_ratcheted else (round(pnl_pct / risk_pct, 2) if risk_pct > 0 else None)
            closed_dt = p.closed_at or p.opened_at or datetime.now(timezone.utc)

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

        for j in journal_display:
            if j.trade_ref in seen_refs:
                continue
            if account_mode != "all" and j.account_mode != account_mode:
                continue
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
                    # An average over an empty set is undefined, not $0.00: the 0.0 above stands for
                    # "this bucket has no winning / no losing trade" and must not be displayed as one.
                    "avg_win_known": bool(wins),
                    "avg_loss_known": bool(losses),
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
            corr = _correlation_payload(
                [],
                [],
                [],
                self._effective_correlation_threshold(db, tenant_id=tenant_id),
                state="not_requested",
            )

        # Totals / win rate aggregate ALL closed trades in SQL; the `trades` list above
        # stays limited to the most recent rows for display only.
        total_trades, win_trades, total_pnl = self._aggregate_closed_trades(
            db, tenant_id=tenant_id, account_mode=account_mode
        )

        summary_dd = round(max(0.0, summary_dd), 3)
        summary_max_dd = round(max(summary_max_dd, summary_dd, 0.0), 3)
        breakdown_public = {
            str(k): v for k, v in (today_snap.breakdown_json or {}).items()
            if str(k) != _BROKER_UNMEASURED_KEY
        }
        return {
            "summary": {
                "total_equity_usd": summary_total,
                "broker_equity_usd": today_snap.broker_equity_usd,
                "paper_equity_usd": today_snap.paper_equity_usd,
                "daily_pnl_usd": summary_daily_pnl,
                "drawdown_pct": summary_dd,
                "max_drawdown_pct": summary_max_dd,
                "breakdown": breakdown_public,
                "closed_trades": total_trades,
                "win_rate_pct": round((win_trades / total_trades * 100.0) if total_trades else 0.0, 1),
                "total_realized_pnl_usd": total_pnl,
                # Additive honesty flags: the numbers above stay numeric for strict clients,
                # and a false flag says the figure was never measured.
                "total_equity_known": total_equity_known,
                "broker_equity_known": broker_measured and not broker_incomplete,
                "daily_pnl_known": daily_pnl_known,
                "drawdown_known": drawdown_known,
                "total_realized_pnl_known": (
                    realized_pnl_known or broker_measured or total_trades > 0
                ) and not broker_incomplete,
            },
            "equity_curve": equity_curve,
            "calendar_pnl": sorted(calendar_map.values(), key=lambda x: x["date"]),
            "trades": trades[:100],
            "source_expectancy": source_expectancy,
            "correlation": corr,
        }
