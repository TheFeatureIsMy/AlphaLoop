"""StartBacktestHandler — Command Bus handler for backtest execution."""
from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from statistics import pstdev
from typing import Any

from sqlalchemy.orm import Session

from app.domain.command import CommandBusCommand
from app.domain.ledger import ExecutionLedgerEvent
from app.domain.mtf_guard import MTFGuardBacktestStats
from app.models.strategy import BacktestRun
from app.repositories.ledger_repository import LedgerRepository
from app.domain.strategy import StrategyVersion
from app.services.backtest_runner import (
    FreqtradeBacktestRunner,
    BacktestResult,
    MTFGuardReplayEngine,
    PROFIT_FACTOR_MEASURED,
    PROFIT_FACTOR_UNDEFINED_NO_LOSSES,
    PROFIT_FACTOR_UNREPORTED,
)
from app.services.strategy_transition import apply_backtest_success_status
from app.workers.handlers import CommandHandler

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Persisted convention for BacktestRun.win_rate / result.metrics.win_rate: PERCENT (0–100).
WIN_RATE_UNIT = "percent"

# Persisted convention for BacktestRun.result.metrics.sharpe_state, mirroring profit_factor_state:
# the numeric sharpe_ratio stays in place, this says whether it is a measurement.
SHARPE_MEASURED = "measured"
SHARPE_UNDEFINED_INSUFFICIENT_SAMPLES = "undefined_insufficient_samples"
SHARPE_UNDEFINED_ZERO_VARIANCE = "undefined_zero_variance"
SHARPE_UNREPORTED = "unreported"


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _universe_sharpe_state(raw_value: Any, equity_curve: list[dict[str, Any]]) -> str:
    """Universe engine branches: fewer than 3 equity points or zero return dispersion leave the ratio undefined."""
    if not _is_finite_number(raw_value):
        return SHARPE_UNREPORTED
    eq = [float(p.get("equity") or 0.0) for p in equity_curve]
    if len(eq) < 3:
        return SHARPE_UNDEFINED_INSUFFICIENT_SAMPLES
    rets = [(b - a) / max(a, 1e-6) for a, b in zip(eq, eq[1:])]
    if pstdev(rets) <= 1e-9:
        return SHARPE_UNDEFINED_ZERO_VARIANCE
    return SHARPE_MEASURED


def _freqtrade_sharpe_state(result: BacktestResult) -> str:
    """Classify from the engine document: the runner coerces an absent ratio to 0.0, which would
    otherwise be indistinguishable from a measured zero."""
    raw = result.raw_result if isinstance(result.raw_result, dict) else {}
    strategy = raw.get("strategy")
    summary: dict[str, Any] | None = None
    if isinstance(strategy, dict) and strategy:
        first = strategy[next(iter(strategy))]
        if isinstance(first, dict):
            summary = first
    if summary is None:
        comparison = raw.get("strategy_comparison")
        if isinstance(comparison, list) and comparison and isinstance(comparison[0], dict):
            summary = comparison[0]
    if not _is_finite_number(summary.get("sharpe") if summary else None):
        return SHARPE_UNREPORTED
    if int(result.metrics.total_trades or 0) <= 0 and not result.trades:
        return SHARPE_UNDEFINED_INSUFFICIENT_SAMPLES
    return SHARPE_MEASURED


def normalize_win_rate_pct(raw: object) -> float:
    """Coerce an engine-reported win rate to the persisted PERCENT convention.

    Documented rule: values are NEVER rescaled. A fraction cannot be told apart
    from a genuine 0.5% / 1.0% win rate, so ambiguous values prefer the new
    percent convention (both engines now emit percent). Legacy rows written by
    FreqtradeBacktestRunner before this change hold a fraction and need a
    one-off x100 backfill.
    """
    try:
        val = float(raw or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if val != val:  # NaN
        return 0.0
    return round(min(max(val, 0.0), 100.0), 4)


class StartBacktestHandler(CommandHandler):
    def execute(self, command: CommandBusCommand, session: Session) -> dict[str, Any]:
        payload = command.payload
        dsl = payload["dsl"]
        timerange = payload["timerange"]
        symbols = payload.get("symbols", ["BTC/USDT"])
        initial_capital = float(payload.get("initial_capital") or 10000)
        max_open_trades = max(1, int(payload.get("max_open_trades") or 5))
        raw_stake = payload.get("stake_amount")
        stake_amount = (
            float(raw_stake)
            if raw_stake is not None and float(raw_stake) > 0
            else round((initial_capital * 0.99) / max_open_trades, 2)
        )
        exchange = payload.get("exchange", "binance")
        fee = payload.get("fee")
        timeout_sec = command.timeout_sec or 600
        include_mtf_guard = payload.get("include_mtf_guard", False)

        run_id = str(command.id).replace("-", "")[:16]
        raw_strategy_id = payload.get("strategy_id", 0)
        strategy_id = raw_strategy_id if isinstance(raw_strategy_id, int) and not isinstance(raw_strategy_id, bool) else 0

        dates = timerange.split("-")
        start_date = f"{dates[0][:4]}-{dates[0][4:6]}-{dates[0][6:8]}" if len(dates) >= 1 else ""
        end_date = f"{dates[1][:4]}-{dates[1][4:6]}-{dates[1][6:8]}" if len(dates) >= 2 else ""

        strategy_uuid: uuid.UUID | None = None
        strategy_version_uuid: uuid.UUID | None = None
        raw_ver_id = payload.get("strategy_version_id")
        if raw_ver_id:
            try:
                strategy_version_uuid = uuid.UUID(str(raw_ver_id))
                ver = session.get(StrategyVersion, strategy_version_uuid)
                if ver is not None:
                    strategy_uuid = ver.strategy_id
            except (TypeError, ValueError):
                strategy_version_uuid = None

        backtest_run = BacktestRun(
            strategy_id=strategy_id,
            strategy_version_id=raw_ver_id,
            strategy_uuid=strategy_uuid,
            strategy_version_uuid=strategy_version_uuid,
            command_id=str(command.id),
            dsl_hash=payload.get("dsl_hash", ""),
            tenant_id=payload.get("tenant_id"),
            status="running",
            start_date=start_date,
            end_date=end_date,
            initial_capital=initial_capital,
            symbols=symbols,
            config={
                "timerange": timerange,
                "stake_amount": stake_amount,
                "max_open_trades": max_open_trades,
                "exchange": exchange,
                "fee": fee,
                "include_mtf_guard": include_mtf_guard,
            },
        )
        session.add(backtest_run)
        session.flush()

        ledger = LedgerRepository(session)
        self._write_ledger(
            ledger, command, "FREQTRADE_BACKTEST_STARTED",
            {"backtest_run_id": backtest_run.id, "timerange": timerange, "symbols": symbols},
        )
        # Persist the start event before the long-running subprocess so a crash
        # or handler exception cannot erase the fact that the run was started.
        session.commit()

        univ_mode = payload.get("mode") or (
            (dsl.get("universe") or {}).get("mode")
            if isinstance(dsl.get("universe"), dict)
            else None
        )
        if univ_mode in ("dynamic_screener", "scanner_replay") or "__ALL__" in symbols:
            sharpe_state = SHARPE_UNREPORTED
            from app.services.backtest_runner import BacktestMetrics
            from app.services.universe_backtest_service import UniverseBacktestService

            eff_mode = univ_mode if univ_mode in ("dynamic_screener", "scanner_replay") else "dynamic_screener"
            u_svc = UniverseBacktestService()
            timeframe = str(dsl.get("timeframe") or (dsl.get("strategy") or {}).get("timeframe") or "1h")
            candles_map, ds_mode = u_svc.resolve_universe_candles(
                db=session,
                dsl=dsl,
                timeframe=timeframe,
                explicit_symbols=symbols,
                allow_offline_benchmark=bool(payload.get("allow_offline_benchmark", False)),
            )
            outcome = u_svc.run(
                dsl=dsl,
                mode=eff_mode,
                candles_by_symbol=candles_map,
                initial_capital=initial_capital,
                stake_amount=float(stake_amount),
                max_open_trades=int(max_open_trades),
                fee=float(fee) if fee is not None else 0.001,
                slippage_bps=float(payload.get("slippage_bps") or 5.0),
                data_source_mode=ds_mode,
            )
            if outcome.success:
                backtest_run.symbols = outcome.universe_symbols
                backtest_run.data_source = {"mode": outcome.data_source_mode, "universe_mode": outcome.mode}
                if outcome.equity_curve:
                    backtest_run.start_date = str(outcome.equity_curve[0]["timestamp"])[:10]
                    backtest_run.end_date = str(outcome.equity_curve[-1]["timestamp"])[:10]
                m_dict = outcome.metrics
                # The universe engine reports None only when wins exist without a losing
                # trade, so the ratio is undefined rather than zero.
                pf_raw = m_dict.get("profit_factor")
                pf_value = (
                    float(pf_raw)
                    if isinstance(pf_raw, (int, float)) and not isinstance(pf_raw, bool)
                    else None
                )
                pf_state = (
                    PROFIT_FACTOR_MEASURED
                    if pf_value is not None
                    else (
                        PROFIT_FACTOR_UNDEFINED_NO_LOSSES
                        if int(m_dict.get("total_trades") or 0) > 0
                        else PROFIT_FACTOR_UNREPORTED
                    )
                )
                sharpe_state = _universe_sharpe_state(m_dict.get("sharpe_ratio"), outcome.equity_curve)
                result = BacktestResult(
                    success=True,
                    metrics=BacktestMetrics(
                        total_return_pct=float(m_dict.get("total_return", 0.0)),
                        sharpe_ratio=float(m_dict.get("sharpe_ratio", 0.0)),
                        max_drawdown_pct=float(m_dict.get("max_drawdown", 0.0)),
                        win_rate=float(m_dict.get("win_rate", 0.0)),
                        profit_factor=pf_value,
                        profit_factor_state=pf_state,
                        total_trades=int(m_dict.get("total_trades", 0)),
                        absolute_profit=(
                            float(m_dict["absolute_profit"])
                            if m_dict.get("absolute_profit") is not None
                            else None
                        ),
                        avg_trade_duration=str(m_dict.get("avg_trade_duration") or ""),
                        best_trade_pct=(
                            float(m_dict["best_trade"]) if m_dict.get("best_trade") is not None else None
                        ),
                        worst_trade_pct=(
                            float(m_dict["worst_trade"]) if m_dict.get("worst_trade") is not None else None
                        ),
                    ),
                    trades=outcome.trades,
                    equity_curve=outcome.equity_curve,
                )
            else:
                result = BacktestResult(success=False, error_message=outcome.error_message)
        else:
            outcome = None
            runner = FreqtradeBacktestRunner()
            result = runner.run(
                dsl=dsl,
                timerange=timerange,
                symbols=symbols,
                initial_capital=initial_capital,
                stake_amount=stake_amount,
                max_open_trades=max_open_trades,
                exchange=exchange,
                fee=fee,
                timeout_sec=timeout_sec,
                run_id=run_id,
            )
            sharpe_state = _freqtrade_sharpe_state(result)

        if result.success:
            self._handle_success(session, ledger, command, backtest_run, result, sharpe_state=sharpe_state)
            if outcome is not None and outcome.success:
                res_obj = dict(backtest_run.result or {})
                res_obj["universe_mode"] = outcome.mode
                res_obj["data_source_mode"] = outcome.data_source_mode
                res_obj["symbol_breakdown"] = outcome.symbol_breakdown
                res_obj["universe_windows"] = outcome.universe_windows
                res_obj["scanner_events_summary"] = outcome.scanner_events_summary
                res_obj["benchmark_return_pct"] = outcome.metrics.get("benchmark_return_pct", 0.0)
                res_obj["alpha_pct"] = outcome.metrics.get("alpha_pct", 0.0)
                backtest_run.result = res_obj
                session.flush()
        else:
            self._handle_failure(session, ledger, command, backtest_run, result)
            # Keep the failure ledger even though the worker will roll back and
            # record ALPHALOOP_COMMAND_FAILED on its own session.
            session.commit()
            raise RuntimeError(result.error_message or "backtest failed")

        response = {
            "backtest_run_id": backtest_run.id,
            "total_trades": result.metrics.total_trades,
            "total_return_pct": result.metrics.total_return_pct,
            "sharpe_ratio": result.metrics.sharpe_ratio,
            "sharpe_state": sharpe_state,
            "max_drawdown_pct": result.metrics.max_drawdown_pct,
            "win_rate": normalize_win_rate_pct(result.metrics.win_rate),
        }

        # ── MTF Guard Replay ──
        if include_mtf_guard and result.success and result.trades:
            try:
                mtf_guard_config = payload.get("mtf_guard_config", {})
                guard_stats = self._run_mtf_guard_replay(
                    session=session,
                    backtest_run=backtest_run,
                    trades=result.trades,
                    symbols=symbols,
                    mtf_guard_config=mtf_guard_config,
                )
                response["mtf_guard_stats"] = guard_stats
            except Exception:
                logger.exception(
                    "MTF Guard replay failed for backtest_run_id=%s",
                    backtest_run.id,
                )
                # Non-fatal: backtest itself succeeded

        return response

    def _run_mtf_guard_replay(
        self,
        session: Session,
        backtest_run: BacktestRun,
        trades: list[dict[str, Any]],
        symbols: list[str],
        mtf_guard_config: dict[str, Any],
    ) -> dict[str, Any]:
        """Run MTF Guard replay over trades and persist stats."""
        engine = MTFGuardReplayEngine()
        primary_symbol = symbols[0] if symbols else "BTC/USDT"

        fast_tf = mtf_guard_config.get("fast_timeframe", "5m")
        slow_tf = mtf_guard_config.get("slow_timeframe", "1h")
        zone_top = mtf_guard_config.get("zone_top", 0.0)
        zone_bottom = mtf_guard_config.get("zone_bottom", 0.0)
        zone_direction = mtf_guard_config.get("zone_direction", "bullish")

        replay = engine.replay(
            trades=trades,
            symbol=primary_symbol,
            fast_timeframe=fast_tf,
            slow_timeframe=slow_tf,
            zone_top=zone_top,
            zone_bottom=zone_bottom,
            zone_direction=zone_direction,
            guard_config=mtf_guard_config.get("guard_config"),
        )

        if replay.measured_trades == 0:
            return self._record_mtf_guard_unavailable(
                session,
                backtest_run,
                reason="no_historical_bars_for_trades",
                trades=replay.unmeasured_trades,
            )

        # Convert backtest_run.id (int) to a deterministic UUID for the FK
        backtest_uuid = uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"backtest_run:{backtest_run.id}",
        )
        strategy_uuid = uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"strategy:{backtest_run.strategy_id}",
        )

        stats_row = MTFGuardBacktestStats(
            id=uuid.uuid4(),
            backtest_id=backtest_uuid,
            strategy_id=strategy_uuid,
            symbol=primary_symbol,
            blocked_entries_count=replay.blocked_entries,
            reduced_size_count=replay.reduced_size,
            temporary_violation_count=replay.temporary_violation_count,
            reclaim_confirmed_count=replay.reclaim_confirmed_count,
            invalidated_count=replay.invalidated_count,
            pnl_delta=Decimal(str(round(replay.pnl_delta, 6))),
            max_drawdown_delta=Decimal(str(round(replay.max_drawdown_delta, 6))),
            false_breakout_avoided_count=replay.false_breakout_avoided_count,
        )
        session.add(stats_row)
        session.flush()

        # Store replay events in the backtest result JSON for retrieval
        existing_result = dict(backtest_run.result or {})
        existing_result["mtf_guard_replay"] = {
            "state": "measured",
            "stats_id": str(stats_row.id),
            "measured_trades": replay.measured_trades,
            "unmeasured_trades": replay.unmeasured_trades,
            "events": replay.replay_events,
            "summary": {
                "total_candles_evaluated": len(replay.replay_events),
                "violations_detected": replay.temporary_violation_count,
                "entries_blocked": replay.blocked_entries,
                "sizes_reduced": replay.reduced_size,
                "reclaims_confirmed": replay.reclaim_confirmed_count,
                "structures_invalidated": replay.invalidated_count,
                "false_breakouts_avoided": replay.false_breakout_avoided_count,
                "pnl_delta": replay.pnl_delta,
                "max_drawdown_delta": replay.max_drawdown_delta,
            },
        }
        backtest_run.result = existing_result
        session.flush()

        logger.info(
            "MTF Guard replay complete: backtest=%s blocked=%d avoided=%d pnl_delta=%.4f",
            backtest_run.id,
            replay.blocked_entries,
            replay.false_breakout_avoided_count,
            replay.pnl_delta,
        )

        return {
            "state": "measured",
            "stats_id": str(stats_row.id),
            "measured_trades": replay.measured_trades,
            "unmeasured_trades": replay.unmeasured_trades,
            "blocked_entries": replay.blocked_entries,
            "reduced_size": replay.reduced_size,
            "temporary_violation_count": replay.temporary_violation_count,
            "reclaim_confirmed_count": replay.reclaim_confirmed_count,
            "invalidated_count": replay.invalidated_count,
            "false_breakout_avoided_count": replay.false_breakout_avoided_count,
            "pnl_delta": replay.pnl_delta,
            "max_drawdown_delta": replay.max_drawdown_delta,
        }

    def _record_mtf_guard_unavailable(
        self,
        session: Session,
        backtest_run: BacktestRun,
        *,
        reason: str,
        trades: int,
    ) -> dict[str, Any]:
        """Persist an explicit 'requested but unmeasured' marker instead of no replay at all."""
        existing_result = dict(backtest_run.result or {})
        marker = {
            "state": "unavailable",
            "reason": reason,
            "measured_trades": 0,
            "unmeasured_trades": trades,
        }
        existing_result["mtf_guard_replay"] = marker
        backtest_run.result = existing_result
        session.flush()
        return marker

    def _handle_success(
        self,
        session: Session,
        ledger: LedgerRepository,
        command: CommandBusCommand,
        backtest_run: BacktestRun,
        result: BacktestResult,
        *,
        sharpe_state: str,
    ) -> None:
        m = result.metrics
        win_rate_pct = normalize_win_rate_pct(m.win_rate)
        backtest_run.status = "completed"
        backtest_run.sharpe_ratio = m.sharpe_ratio
        backtest_run.max_drawdown = m.max_drawdown_pct
        backtest_run.win_rate = win_rate_pct
        backtest_run.total_return = m.total_return_pct
        backtest_run.profit_factor = m.profit_factor
        backtest_run.total_trades = m.total_trades
        backtest_run.result = {
            "metrics": {
                "total_return": m.total_return_pct,
                "sharpe_ratio": m.sharpe_ratio,
                "sharpe_state": sharpe_state,
                "max_drawdown": m.max_drawdown_pct,
                "win_rate": win_rate_pct,
                "profit_factor": m.profit_factor,
                "profit_factor_state": m.profit_factor_state,
                "total_trades": m.total_trades,
                "absolute_profit": m.absolute_profit,
                "avg_trade_duration": m.avg_trade_duration,
                "best_trade": m.best_trade_pct,
                "worst_trade": m.worst_trade_pct,
            },
            "trade_count": len(result.trades),
            "equity_curve": [
                {
                    "timestamp": p.get("timestamp", ""),
                    "equity": p.get("equity", 0.0),
                    "drawdown": p.get("drawdown", 0.0),
                }
                for p in result.equity_curve
            ],
            "trades": [
                {
                    "open_time": t.get("open_time", ""),
                    "close_time": t.get("close_time", ""),
                    "pair": t.get("pair", ""),
                    "side": t.get("side", ""),
                    "open_price": t.get("open_price", 0.0),
                    "close_price": t.get("close_price", 0.0),
                    "quantity": t.get("quantity", 0.0),
                    "profit": t.get("profit", 0.0),
                    "profit_pct": t.get("profit_pct"),
                    "duration": t.get("duration", ""),
                    "exit_reason": t.get("exit_reason"),
                    "mfe_pct": t.get("mfe_pct"),
                    "mae_pct": t.get("mae_pct"),
                    "mtf_state": t.get("mtf_state"),
                }
                for t in result.trades
            ],
        }
        backtest_run.completed_at = _utcnow()
        self._mark_version_backtested(session, backtest_run.strategy_version_id)
        session.flush()

        self._write_ledger(
            ledger, command, "FREQTRADE_BACKTEST_COMPLETED",
            {
                "backtest_run_id": backtest_run.id,
                "total_trades": m.total_trades,
                "sharpe_ratio": m.sharpe_ratio,
                "total_return_pct": m.total_return_pct,
                "max_drawdown_pct": m.max_drawdown_pct,
            },
        )

    def _mark_version_backtested(self, session: Session, version_id: str | None) -> None:
        if not version_id:
            return
        try:
            parsed = uuid.UUID(str(version_id))
        except ValueError:
            return
        version = session.get(StrategyVersion, parsed)
        if version is None:
            return
        apply_backtest_success_status(version)

    def _handle_failure(
        self,
        session: Session,
        ledger: LedgerRepository,
        command: CommandBusCommand,
        backtest_run: BacktestRun,
        result: BacktestResult,
    ) -> None:
        backtest_run.status = "failed"
        backtest_run.error_message = (result.error_message or "unknown error")[:2000]
        backtest_run.completed_at = _utcnow()
        session.flush()

        self._write_ledger(
            ledger, command, "FREQTRADE_BACKTEST_FAILED",
            {
                "backtest_run_id": backtest_run.id,
                "exit_code": result.exit_code,
                "error_message": backtest_run.error_message,
            },
        )

    def _write_ledger(
        self,
        ledger: LedgerRepository,
        command: CommandBusCommand,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        now = _utcnow()
        full_payload = {
            "command_id": str(command.id),
            "command_type": command.command_type,
            **payload,
        }
        event_hash = LedgerRepository.compute_event_hash(
            "freqtrade", str(command.id), event_type, full_payload, now,
        )
        evt = ExecutionLedgerEvent(
            id=uuid.uuid4(),
            event_time=now,
            event_type=event_type,
            source_system="freqtrade",
            source_event_id=str(command.id),
            event_hash=event_hash,
            command_id=command.id,
            strategy_run_id=command.aggregate_id,
            correlation_id=command.correlation_id,
            causation_id=command.id,
            normalized_payload=full_payload,
        )
        ledger.append(evt)
