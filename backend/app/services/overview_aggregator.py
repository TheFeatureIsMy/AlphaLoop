"""OverviewAggregatorService — parallel dashboard aggregation with safe fallbacks."""
from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from datetime import date, timedelta
from typing import Any

logger = logging.getLogger(__name__)

_SYSTEM_PROBE_CACHE: dict[int | None, tuple[float, dict[str, Any]]] = {}
_SYSTEM_PROBE_TTL_S: float = 15.0

# A Sharpe ratio over fewer daily returns than this is statistically meaningless.
_MIN_SHARPE_SAMPLES = 30
# Crypto markets trade every day, so daily returns annualize on 365 periods.
_SHARPE_ANNUALIZATION = 365.0

# The dashboard schema exposes alerts as level/title/symbol/time; the ledger only stores machine
# codes, so the operator-facing headline is derived here instead of leaking the raw event type.
_ALERT_HEADLINES = {
    "CIRCUIT_BREAKER_TRIPPED": "熔断已触发",
    "FREQTRADE_RUN_DEGRADED": "执行器心跳中断",
    "ALPHALOOP_COMMAND_FAILED": "指令执行失败",
    "PULSEDESK_COMMAND_FAILED": "指令执行失败",
}
_ALERT_REASON_CN = {"heartbeat_timeout": "心跳超时"}


def _provider_category_state(
    category: str,
    db=None,
    tenant_id: int | None = None,
) -> str:
    """Derive a health state for a provider category from persisted health rows.

    Returns ok / degraded / error / unknown / unconfigured based on the
    provider_configs status field maintained by ProviderHealthScheduler.
    """
    own_session = db is None
    try:
        from sqlalchemy import select

        from app.database import SessionLocal
        from app.models.provider_config import ProviderConfig

        session = db or SessionLocal()
        try:
            stmt = select(ProviderConfig).where(
                ProviderConfig.category == category,
                ProviderConfig.enabled.is_(True),
            )
            if tenant_id is not None:
                stmt = stmt.where(ProviderConfig.tenant_id == tenant_id)
            rows = list(session.scalars(stmt).all())
        finally:
            if own_session:
                session.close()

        if not rows:
            return "unconfigured"
        statuses = [r.status for r in rows]
        if any(s == "active" for s in statuses):
            return "ok"
        if any(s in ("rate_limited", "unknown") for s in statuses):
            return "degraded"
        return "error"
    except Exception:
        logger.exception("provider category state lookup failed for %s", category)
        return "unknown"


class OverviewAggregatorService:
    """Aggregates data from multiple sub-services into a single dashboard response.

    Each sub-fetcher is isolated: if one fails, the others still return data.
    The aggregator derives top-level ``state``, ``reason_codes``, and
    ``available_actions`` from the collected data.
    """

    async def aggregate(self, db=None, tenant_id: int | None = None) -> dict:
        results = await asyncio.gather(
            self._fetch_account(db=db, tenant_id=tenant_id),
            self._fetch_runtime(db=db, tenant_id=tenant_id),
            self._fetch_risk(db=db, tenant_id=tenant_id),
            self._fetch_system(db=db, tenant_id=tenant_id),
            return_exceptions=True,
        )

        account = self._safe_result(results[0], self._default_account())
        runtime = self._safe_result(results[1], self._default_runtime())
        risk = self._safe_result(results[2], self._default_risk())
        system = self._safe_result(results[3], self._default_system())

        state, reason_codes = self._derive_state(risk, system)
        available_actions = self._derive_actions(state)

        recent_decisions = await self._fetch_recent_decisions(db=db, tenant_id=tenant_id)
        alerts = await self._fetch_alerts(db=db, tenant_id=tenant_id)

        return {
            "state": state,
            "reason_codes": reason_codes,
            "available_actions": available_actions,
            "account": account,
            "runtime": runtime,
            "risk": risk,
            "system": system,
            "recent_decisions": recent_decisions,
            "alerts": alerts,
        }

    async def global_status(self, db=None, tenant_id: int | None = None) -> dict:
        """Unified global status summary backed by real probes and tenant risk state."""
        from app.services.bff.risk_aggregator import RiskAggregator

        account_id = f"tenant:{tenant_id}" if tenant_id is not None else "default"
        # The same firewall view the risk page renders, so the ticker tape and the risk page
        # cannot disagree about the account — including about which limits are enforced.
        overview = await RiskAggregator().overview(account_id, db=db, tenant_id=tenant_id)
        risk_display, risk_reasons = self._risk_display_state(overview)
        # `state` is a display classification; the enforcement decision is `account_state`.
        account_state = overview.get("account_state")
        if isinstance(account_state, str) and account_state:
            risk_allowed = account_state.lower() in {"allow", "normal"}
        else:
            risk_allowed = overview.get("state") == "normal"
        emergency_locked = overview.get("emergency_locked")
        system = await self._fetch_system(db=db, tenant_id=tenant_id)

        reason_codes = list(system.get("reason_codes") or [])
        if risk_display != "normal":
            reason_codes.extend(risk_reasons)
        ft_connected = system.get("freqtrade_state") == "connected"
        if not ft_connected:
            reason_codes.append("freqtrade_unavailable")

        if emergency_locked:
            system_state = "EMERGENCY_LOCKED"
        elif not risk_allowed:
            system_state = "RISK_LOCKED"
        elif not ft_connected:
            system_state = "PAPER_ONLY"
        else:
            system_state = "LIVE_SMALL_READY"

        from app.services.providers.realtime.ticker_cache import ticker_cache

        market_data_state, market_data_age_s = ticker_cache.feed_state()
        runtime = await self._fetch_runtime(db=db, tenant_id=tenant_id)

        return {
            "system_state": system_state,
            "risk_state": risk_display,
            "fast_track_latency_ms": system.get("fast_track_latency_ms", -1),
            "freqtrade_state": "healthy" if ft_connected else "unavailable",
            "redis_rtt_ms": system.get("redis_rtt_ms", -1),
            "exchange_state": system.get("exchange_state", "unknown"),
            "market_data_state": market_data_state,
            "market_data_age_s": market_data_age_s,
            # This used to be a hardcoded 0, so the dock could never show that positions were
            # open and the status bar reported "no positions" regardless of the account.
            "open_positions": runtime["open_positions"],
            "open_positions_known": runtime.get("counts_known", True),
            "open_positions_partial": bool(runtime.get("open_positions_partial", False)),
            # Manual block (POST /api/v2/emergency/stop) locks entries too.
            "emergency_locked": bool(emergency_locked),
            "emergency_locked_known": isinstance(emergency_locked, bool),
            "reason_codes": reason_codes,
        }

    # ── Sub-fetchers ──────────────────────────────────────────────────

    async def _fetch_account(self, db=None, tenant_id: int | None = None) -> dict:
        from app.services.freqtrade_client import FreqtradeClient

        base_url = None
        skip_balance = False
        if db is not None and tenant_id is not None:
            from app.models.tenant import TenantExecutionProfile

            profile = db.query(TenantExecutionProfile).filter(
                TenantExecutionProfile.tenant_id == tenant_id,
                TenantExecutionProfile.enabled.is_(True),
            ).first()
            if profile and profile.freqtrade_url:
                base_url = profile.freqtrade_url
            elif profile is None:
                # Non-admin tenants without a dedicated runtime profile do not read shared balance.
                skip_balance = True

        total = 0.0
        currency = "USDT"
        balance_known = False
        if not skip_balance:
            ft = FreqtradeClient(base_url=base_url) if base_url else FreqtradeClient()
            balance = await ft.get_balance()
            if FreqtradeClient.is_success(balance):
                total = float(balance.get("total", 0))
                raw_currency = balance.get("stake", balance.get("symbol", "USDT"))
                currency = raw_currency if isinstance(raw_currency, str) else "USDT"
                balance_known = True
            else:
                logger.warning("FreqtradeClient.get_balance failed: %s", balance.get("error"))

        # PnL / drawdown / Sharpe come from the real tenant equity series, never constants.
        perf = await self._fetch_performance(db=db, tenant_id=tenant_id)
        return {
            "equity": total,
            "equity_known": balance_known,
            "currency": currency,
            "today_pnl_pct": perf["today_pnl_pct"],
            "week_pnl_pct": perf["week_pnl_pct"],
            "max_drawdown_pct": perf["max_drawdown_pct"],
            "sharpe_ratio": perf["sharpe_ratio"],
            "today_pnl_known": perf["today_pnl_known"],
            "week_pnl_known": perf["week_pnl_known"],
            "max_drawdown_known": perf["max_drawdown_known"],
        }

    async def _fetch_performance(self, db=None, tenant_id: int | None = None) -> dict:
        """Derive today/week PnL %, peak-to-trough drawdown and Sharpe from the journal.

        ``PortfolioJournalService`` already owns the equity curve, the drawdown
        series and the realized-PnL aggregation, so it is reused rather than
        recomputed here.
        """
        from app.database import SessionLocal
        from app.services.portfolio_journal_service import PortfolioJournalService

        own_session = db is None
        session = db or SessionLocal()
        try:
            overview = await PortfolioJournalService().get_overview(
                session,
                tenant_id=tenant_id,
                account_mode="all",
                include_correlation=False,
                # The dashboard is a read: it must not take the database write lock, and
                # this session is never committed, so a snapshot INSERT here would only
                # stall every concurrent writer until it is rolled back.
                persist_snapshot=False,
            )
        except Exception:
            logger.exception("portfolio journal performance lookup failed")
            return self._default_performance()
        finally:
            if own_session:
                session.close()

        summary = overview.get("summary") or {}
        curve = overview.get("equity_curve") or []
        points = [
            (str(row.get("date") or ""), float(row.get("total_equity_usd") or 0.0))
            for row in curve
        ]

        today_pct: float | None = None
        week_pct: float | None = None
        latest_date = str(curve[-1].get("date") or "") if curve else ""
        if latest_date:
            today_pct = self._period_return_pct(
                curve, latest_date, inclusive=False, max_baseline_gap_days=1
            )
            try:
                week_cutoff = (date.fromisoformat(latest_date) - timedelta(days=7)).isoformat()
            except ValueError:
                week_cutoff = None
            if week_cutoff is not None:
                week_pct = self._period_return_pct(
                    curve, week_cutoff, inclusive=True, max_baseline_gap_days=2
                )

        raw_drawdown = summary.get("max_drawdown_pct")
        # The ledger flags a drawdown it never measured; publishing 0.0 as "known" would
        # claim the account never went underwater.
        drawdown_known = isinstance(raw_drawdown, (int, float)) and summary.get("drawdown_known", True) is not False

        def _clean_pct(value: float | None) -> float:
            # A rounded-away negative return must not serialize as "-0.0".
            if value is None:
                return 0.0
            rounded = round(value, 6)
            return 0.0 if rounded == 0 else rounded

        return {
            # A return that could not be measured is a placeholder plus a false flag — never a
            # measured 0.00%, which reads as "today was flat".
            "today_pnl_pct": _clean_pct(today_pct),
            "week_pnl_pct": _clean_pct(week_pct),
            "max_drawdown_pct": round(float(raw_drawdown), 3) if drawdown_known else 0.0,
            "sharpe_ratio": self._sharpe_ratio(points),
            "today_pnl_known": today_pct is not None,
            "week_pnl_known": week_pct is not None,
            "max_drawdown_known": drawdown_known,
        }

    @staticmethod
    def _period_return_pct(
        curve: list[dict],
        cutoff: str,
        *,
        inclusive: bool,
        max_baseline_gap_days: int,
    ) -> float | None:
        """% change from the equity at the start of the period to the latest point.

        The start-of-period equity is the last point strictly before *cutoff*
        (``inclusive=False``, "since the previous close") or the last point on or
        before it (``inclusive=True``, "since N days ago").  Returns ``None`` when the
        series has no point that far back — an unknown return must not be invented.

        The nearest baseline may also be too old to describe the period: snapshots are
        only written when the journal is read, so a gap of several days would otherwise
        turn a multi-day move into "today's PnL".  ``max_baseline_gap_days`` bounds how
        far the baseline may sit behind *cutoff*; beyond it the return is unknown.
        """
        if len(curve) < 2:
            return None
        latest_val = float(curve[-1].get("total_equity_usd") or 0.0)
        base = None
        base_date = ""
        for row in curve:
            row_date = str(row.get("date") or "")
            in_window = row_date <= cutoff if inclusive else row_date < cutoff
            if not in_window:
                break
            base = float(row.get("total_equity_usd") or 0.0)
            base_date = row_date
        if base is None or base <= 0 or not base_date:
            return None
        try:
            gap_days = (date.fromisoformat(cutoff) - date.fromisoformat(base_date)).days
        except ValueError:
            return None
        if gap_days > max_baseline_gap_days:
            return None
        return round((latest_val - base) / base * 100.0, 3)

    @staticmethod
    def _sharpe_ratio(points: list[tuple[str, float]]) -> float | None:
        """Annualized Sharpe (rf = 0) over adjacent one-day equity returns, or None when undefined.

        Snapshots are written once per calendar day and only when the journal is read, so a
        pair of rows several days apart is a multi-day return; annualizing it as a single
        day would understate volatility and inflate the ratio.
        """
        returns: list[float] = []
        for i in range(1, len(points)):
            prev_date, prev_val = points[i - 1]
            cur_date, cur_val = points[i]
            if prev_val <= 0:
                continue
            try:
                if (date.fromisoformat(cur_date) - date.fromisoformat(prev_date)).days != 1:
                    continue
            except ValueError:
                continue
            returns.append((cur_val - prev_val) / prev_val)
        if len(returns) < _MIN_SHARPE_SAMPLES:
            return None
        mean = sum(returns) / len(returns)
        variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        std = math.sqrt(variance)
        if std <= 0:
            return None
        return round(mean / std * math.sqrt(_SHARPE_ANNUALIZATION), 3)

    async def _fetch_runtime(self, db=None, tenant_id: int | None = None) -> dict:
        from app.database import SessionLocal
        from app.domain.execution import StrategyRun, FreqtradeRun
        from app.domain.order import ExecutionOrder
        from app.domain.paper_signal import PaperSignalPosition
        from app.domain.strategy import StrategyVersion
        from app.models.dryrun import DryRunRun
        from sqlalchemy import or_, select, func

        own_session = db is None
        session = db or SessionLocal()
        try:
            sr_stmt = select(func.count()).select_from(StrategyRun).where(
                StrategyRun.status == "running"
            )
            ord_open_stmt = select(func.count()).select_from(ExecutionOrder).where(
                ExecutionOrder.status.in_(["open", "partially_filled"])
            )
            ord_pend_stmt = select(func.count()).select_from(ExecutionOrder).where(
                ExecutionOrder.status == "pending"
            )
            ft_stmt = select(func.count()).select_from(FreqtradeRun).where(
                FreqtradeRun.status == "reconciliating"
            )
            # Paper engines are real running engines: counting only live runs made the ribbon claim
            # "0 运行" while this tenant's own dry-runs were running.
            dr_stmt = select(func.count()).select_from(DryRunRun).where(
                DryRunRun.status == "running"
            )
            pp_stmt = select(func.count()).select_from(PaperSignalPosition).where(
                PaperSignalPosition.status == "open"
            )
            # A container-backed dry-run keeps its trades inside Freqtrade, which no table here
            # mirrors, so the position count stays a lower bound while one is active.
            container_stmt = select(func.count()).select_from(DryRunRun).where(
                DryRunRun.status == "running",
                or_(DryRunRun.exchange.is_(None), DryRunRun.exchange != "paper_native"),
            )
            if tenant_id is not None:
                sr_stmt = sr_stmt.join(
                    StrategyVersion, StrategyVersion.id == StrategyRun.strategy_version_id
                ).where(StrategyVersion.tenant_id == tenant_id)
                ord_open_stmt = ord_open_stmt.where(ExecutionOrder.tenant_id == tenant_id)
                ord_pend_stmt = ord_pend_stmt.where(ExecutionOrder.tenant_id == tenant_id)
                ft_stmt = ft_stmt.where(FreqtradeRun.tenant_id == tenant_id)
                dr_stmt = dr_stmt.where(DryRunRun.tenant_id == tenant_id)
                pp_stmt = pp_stmt.where(PaperSignalPosition.tenant_id == tenant_id)
                container_stmt = container_stmt.where(DryRunRun.tenant_id == tenant_id)

            running_live = session.scalar(sr_stmt) or 0
            running_paper = session.scalar(dr_stmt) or 0
            open_live = session.scalar(ord_open_stmt) or 0
            open_paper = session.scalar(pp_stmt) or 0
            pending_orders = session.scalar(ord_pend_stmt) or 0
            reconciling_count = session.scalar(ft_stmt) or 0
            open_positions_partial = (session.scalar(container_stmt) or 0) > 0

            if tenant_id is None and (running_live + running_paper == 0 or open_live + open_paper == 0):
                from app.services.demo_process import read_demo_process

                proc = await read_demo_process()
                if proc.reachable and proc.state.lower() == "running" and running_live + running_paper == 0:
                    running_paper = 1
                if proc.open_trades and open_live + open_paper == 0:
                    open_paper = proc.open_trades

            return {
                "running_strategies": running_live + running_paper,
                "open_positions": open_live + open_paper,
                "pending_orders": pending_orders,
                "reconciling_count": reconciling_count,
                "running_live": running_live,
                "running_paper": running_paper,
                "open_live": open_live,
                "open_paper": open_paper,
                "open_positions_partial": open_positions_partial,
                "counts_known": True,
            }
        except Exception:
            logger.exception("Failed to fetch runtime from DB")
            return self._default_runtime()
        finally:
            if own_session:
                session.close()

    async def _fetch_risk(self, db=None, tenant_id: int | None = None) -> dict:
        """Dashboard risk block, projected from the firewall view `/api/risk/overview` renders.

        This used to read a ``global_risk_state`` runtime record that nothing in the codebase
        writes, so every field silently fell back to a permissive default: ``global_state``
        "normal", no reason codes, and no budget — a fail-open "healthy" dashboard while the
        firewall refused entries.
        """
        from app.services.bff.risk_aggregator import RiskAggregator

        account_id = f"tenant:{tenant_id}" if tenant_id is not None else "default"
        overview = await RiskAggregator().overview(account_id, db=db, tenant_id=tenant_id)
        guards = {g.get("key"): g for g in overview.get("guards") or []}

        def _remaining_pct(key: str) -> float | None:
            # Guard budgets are fractions of the limit; this block is a 0-100 percentage.
            value = (guards.get(key) or {}).get("remaining_pct")
            return float(value) * 100.0 if isinstance(value, (int, float)) else None

        daily_pct = _remaining_pct("daily_loss")
        weekly_pct = _remaining_pct("weekly_loss")
        locked = overview.get("emergency_locked")
        display_state, reason_codes = self._risk_display_state(overview)

        return {
            "global_state": display_state,
            "daily_loss_remaining_pct": daily_pct if daily_pct is not None else 0.0,
            "weekly_loss_remaining_pct": weekly_pct if weekly_pct is not None else 0.0,
            "emergency_locked": bool(locked),
            "daily_loss_remaining_known": daily_pct is not None,
            "weekly_loss_remaining_known": weekly_pct is not None,
            "emergency_locked_known": isinstance(locked, bool),
            "reason_codes": reason_codes,
        }

    @staticmethod
    def _risk_display_state(overview: dict) -> tuple[str, list[str]]:
        """Classify the firewall view for display, never for enforcement.

        A firewall that could not measure a guard enforces none of them, so ``normal``
        would claim a clear defence line nobody verified. ``blocked`` stays blocked —
        the firewall refuses entries — and anything else is ``unknown``.
        """
        guards = overview.get("guards") or []
        reasons = list(overview.get("reason_codes") or [])
        state = overview.get("state")
        if state == "unknown":
            # Fail-open: entries are allowed, but no guard was measurable.
            for guard in guards:
                for code in guard.get("reason_codes") or []:
                    if code not in reasons:
                        reasons.append(code)
            return "unknown", reasons
        if state != "normal":
            return "blocked", reasons
        if guards and all(str(g.get("status") or "").lower() != "unavailable" for g in guards):
            return "normal", reasons
        for guard in guards:
            for code in guard.get("reason_codes") or []:
                if code not in reasons:
                    reasons.append(code)
        return "unknown", reasons

    async def _fetch_system(self, db=None, tenant_id: int | None = None) -> dict:
        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        now_m = time.monotonic()
        if not in_pytest:
            cached = _SYSTEM_PROBE_CACHE.get(tenant_id)
            if cached and (now_m - cached[0]) < _SYSTEM_PROBE_TTL_S:
                return dict(cached[1])

        from app.config import settings
        from app.services.freqtrade_client import FreqtradeClient
        from app.services.runtime_redis_store import RuntimeRedisStore

        ft = FreqtradeClient()
        store = RuntimeRedisStore(redis_url=settings.redis_url)

        async def _fast_ft_ping() -> bool:
            try:
                return bool(await asyncio.wait_for(ft.ping(), timeout=1.0))
            except Exception:
                return False

        async def _fast_redis_probe() -> tuple[bool, float | None, float | None]:
            try:
                ok = bool(await asyncio.wait_for(store.ping(), timeout=1.0))
                if not ok:
                    return False, None, None
                rtt, ft_ms = await asyncio.wait_for(
                    asyncio.gather(store.ping_rtt_ms(), store.probe_fast_track_latency_ms()),
                    timeout=1.5,
                )
                return True, rtt, ft_ms
            except Exception:
                return False, None, None

        ft_connected, (redis_ok, redis_rtt, fast_track) = await asyncio.gather(
            _fast_ft_ping(),
            _fast_redis_probe(),
        )
        ft_state = "connected" if ft_connected else "disconnected"

        reason_codes: list[str] = []
        if store.is_degraded:
            reason_codes.append("redis_degraded_in_memory")
        if fast_track is None:
            reason_codes.append("fast_track_unavailable")

        result = {
            "live_readiness_state": "live_ready" if (ft_connected and redis_ok) else "NOT_READY",
            "fast_track_latency_ms": fast_track if fast_track is not None else -1,
            "redis_rtt_ms": redis_rtt if redis_rtt is not None else -1,
            "freqtrade_state": ft_state,
            "exchange_state": _provider_category_state("cex", db=db, tenant_id=tenant_id),
            "reason_codes": reason_codes,
        }
        if not in_pytest:
            _SYSTEM_PROBE_CACHE[tenant_id] = (now_m, result)
        return result

    async def _fetch_recent_decisions(self, db=None, tenant_id: int | None = None) -> list[dict]:
        """Fetch last 10 risk decisions from Ledger."""
        from app.database import SessionLocal
        from app.domain.ledger import ExecutionLedgerEvent
        from sqlalchemy import select

        own_session = db is None
        session = db or SessionLocal()
        try:
            stmt = select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.event_type.in_([
                    "ALPHALOOP_RISK_DECISION_CREATED",
                    "PULSEDESK_RISK_DECISION_CREATED",
                ])
            )
            if tenant_id is not None:
                stmt = stmt.where(ExecutionLedgerEvent.tenant_id == tenant_id)
            events = list(session.scalars(
                stmt.order_by(ExecutionLedgerEvent.event_time.desc()).limit(10)
            ).all())
            out: list[dict[str, Any]] = []
            for e in events:
                payload = e.normalized_payload or {}
                stamp = e.event_time.isoformat() if e.event_time else ""
                raw_codes = payload.get("reason_codes")
                codes = [str(c) for c in raw_codes] if isinstance(raw_codes, (list, tuple)) else []
                out.append({
                    "time": stamp,
                    "symbol": str(payload.get("symbol") or ""),
                    "decision": str(payload.get("decision") or ""),
                    "reason_codes": codes,
                    "id": str(e.id),
                    "timestamp": stamp,
                })
            return out
        except Exception:
            return []
        finally:
            if own_session:
                session.close()

    async def _fetch_alerts(self, db=None, tenant_id: int | None = None) -> list[dict]:
        """Fetch last 10 alert-level Ledger events."""
        from app.database import SessionLocal
        from app.domain.ledger import ExecutionLedgerEvent
        from sqlalchemy import select

        alert_types = [
            "CIRCUIT_BREAKER_TRIPPED",
            "FREQTRADE_RUN_DEGRADED",
            "ALPHALOOP_COMMAND_FAILED",
            "PULSEDESK_COMMAND_FAILED",
        ]
        own_session = db is None
        session = db or SessionLocal()
        try:
            stmt = select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.event_type.in_(alert_types)
            )
            if tenant_id is not None:
                stmt = stmt.where(ExecutionLedgerEvent.tenant_id == tenant_id)
            events = list(session.scalars(
                stmt.order_by(ExecutionLedgerEvent.event_time.desc()).limit(10)
            ).all())
            out: list[dict[str, Any]] = []
            for e in events:
                payload = e.normalized_payload or {}
                reasons = payload.get("reasons")
                if not isinstance(reasons, (list, tuple)) or not reasons:
                    reason = payload.get("reason")
                    reasons = [reason] if isinstance(reason, str) and reason else []
                detail = "、".join(_ALERT_REASON_CN.get(str(r), str(r)) for r in reasons)
                headline = _ALERT_HEADLINES.get(e.event_type, e.event_type)
                stamp = e.event_time.isoformat() if e.event_time else ""
                out.append({
                    "level": "critical" if e.event_type == "CIRCUIT_BREAKER_TRIPPED" else "warning",
                    "title": f"{headline}：{detail}" if detail else headline,
                    "symbol": str(payload.get("symbol") or ""),
                    "time": stamp,
                    "id": str(e.id),
                    "type": e.event_type,
                    "message": detail or headline,
                    "timestamp": stamp,
                })
            return out
        except Exception:
            return []
        finally:
            if own_session:
                session.close()

        # ── State derivation ──────────────────────────────────────────────

    @staticmethod
    def _derive_state(risk: dict, system: dict) -> tuple[str, list[str]]:
        # Priority 1: emergency lock
        if risk.get("emergency_locked"):
            return "locked", ["emergency_locked"]

        # Priority 2: risk blocked/locked — carry the firewall's own reason so the operator
        # is told *why*, not just that something is blocked.
        global_state = risk.get("global_state", "unknown")
        risk_reasons = list(risk.get("reason_codes") or [])
        if global_state in ("blocked", "locked"):
            return "blocked", risk_reasons or [f"risk_{global_state}"]

        # Priority 3: freqtrade disconnected
        ft_state = system.get("freqtrade_state", "unknown")
        if ft_state == "disconnected":
            return "warning", ["freqtrade_disconnected"]

        # Priority 4: risk warning
        if global_state == "warning":
            return "warning", risk_reasons or ["risk_warning"]

        # An unverified risk block is not "all clear": the firewall state was never read.
        if global_state != "normal":
            return "warning", risk_reasons or ["risk_state_unknown"]

        return "healthy", ["all_services_healthy"]

    @staticmethod
    def _derive_actions(state: str) -> list[dict]:
        """Return up to 3 contextual actions based on current state."""
        if state == "locked":
            return [
                {"type": "unlock_emergency", "enabled": True, "label": "Unlock Emergency Stop", "confirm_required": True},
            ]
        if state == "blocked":
            return [
                {"type": "review_risk", "enabled": True, "label": "Review Risk State", "confirm_required": False},
                {"type": "emergency_stop", "enabled": True, "label": "Emergency Stop", "confirm_required": True},
            ]
        if state == "warning":
            return [
                {"type": "review_warnings", "enabled": True, "label": "Review Warnings", "confirm_required": False},
                {"type": "tighten_stops", "enabled": True, "label": "Tighten Stop-Losses", "confirm_required": True},
                {"type": "emergency_stop", "enabled": True, "label": "Emergency Stop", "confirm_required": True},
            ]
        # healthy
        return [
            {"type": "deploy_strategy", "enabled": True, "label": "Deploy Strategy", "confirm_required": False},
            {"type": "review_signals", "enabled": True, "label": "Review Signals", "confirm_required": False},
            {"type": "start_paper", "enabled": True, "label": "Start Paper Trading", "confirm_required": False},
        ]

    # ── Helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _safe_result(result: Any, default: Any) -> Any:
        if isinstance(result, BaseException):
            logger.warning("Sub-fetcher failed: %s", result)
            return default
        return result

    @staticmethod
    def _default_performance() -> dict:
        return {
            "today_pnl_pct": 0.0,
            "week_pnl_pct": 0.0,
            "max_drawdown_pct": 0.0,
            # Undefined with too few samples — never report 0.0 as a real Sharpe.
            "sharpe_ratio": None,
            "today_pnl_known": False,
            "week_pnl_known": False,
            "max_drawdown_known": False,
        }

    @staticmethod
    def _default_account() -> dict:
        return {
            "equity": 0, "equity_known": False, "currency": "USDT",
            **OverviewAggregatorService._default_performance(),
        }

    @staticmethod
    def _default_runtime() -> dict:
        return {
            "running_strategies": 0, "open_positions": 0,
            "pending_orders": 0, "reconciling_count": 0,
            "running_live": 0, "running_paper": 0,
            "open_live": 0, "open_paper": 0,
            "open_positions_partial": False,
            "counts_known": False,
        }

    @staticmethod
    def _default_risk() -> dict:
        return {
            # The risk block could not be read at all; "normal" here would report a
            # fail-open dashboard for an account nobody verified.
            "global_state": "unknown",
            # Placeholder numbers paired with false `*_known` flags: a surface that cannot read
            # the flags still decodes, while the web renders "—" instead of an exhausted budget
            # (0%) or a clear guard (false).
            "daily_loss_remaining_pct": 0.0,
            "weekly_loss_remaining_pct": 0.0,
            "emergency_locked": False,
            "daily_loss_remaining_known": False,
            "weekly_loss_remaining_known": False,
            "emergency_locked_known": False,
            "reason_codes": ["risk_state_unavailable"],
        }

    @staticmethod
    def _default_system() -> dict:
        return {
            "live_readiness_state": "NOT_READY",
            "fast_track_latency_ms": -1,
            "redis_rtt_ms": -1,
            "freqtrade_state": "unknown",
            "exchange_state": "unknown",
            "reason_codes": ["system_probe_failed"],
        }
