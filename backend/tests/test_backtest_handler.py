"""Unit tests for StartBacktestHandler."""

import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from app.workers.backtest_handler import StartBacktestHandler
from app.domain.command import CommandBusCommand
from app.models.strategy import BacktestRun
from app.domain.ledger import ExecutionLedgerEvent
from app.services.backtest_runner import BacktestResult, BacktestMetrics


VALID_PAYLOAD = {
    "dsl": {
        "schema_version": "2.5",
        "timeframe": "1h",
        "symbols": ["BTC/USDT"],
        "entry": {
            "logic": "AND",
            "rules": [
                {
                    "type": "indicator_threshold",
                    "indicator": "rsi",
                    "params": {"period": 14},
                    "operator": "<",
                    "value": 30,
                }
            ],
        },
        "exit": {
            "logic": "OR",
            "rules": [
                {
                    "type": "indicator_threshold",
                    "indicator": "rsi",
                    "params": {"period": 14},
                    "operator": ">",
                    "value": 70,
                }
            ],
        },
        "filters": [],
        "position_sizing": {"type": "fixed_pct", "position_pct": 0.02},
        "risk": {"stoploss": -0.05, "max_open_trades": 3},
        "metadata": {},
    },
    "dsl_hash": "abc123",
    "timerange": "20250101-20250601",
    "symbols": ["BTC/USDT"],
    "initial_capital": 10000,
    "stake_amount": 100,
    "max_open_trades": 5,
    "exchange": "binance",
    "strategy_id": 1,
}


def _make_command(session, payload=None):
    cmd = CommandBusCommand(
        id=uuid.uuid4(),
        command_type="start_backtest",
        aggregate_type="strategy_version",
        payload=payload or VALID_PAYLOAD,
        status="running",
        idempotency_key=f"test-{uuid.uuid4()}",
        requested_by="test",
        timeout_sec=600,
        retry_count=0,
        max_retries=3,
    )
    session.add(cmd)
    session.flush()
    return cmd


def _success_metrics():
    return BacktestMetrics(
        sharpe_ratio=1.85,
        # B1: the persisted convention for win_rate is PERCENT (0-100).
        win_rate=62.0,
        max_drawdown_pct=8.0,
        total_trades=47,
        profit_factor=2.1,
        total_return_pct=18.3,
    )


def _success_result(metrics=None):
    return BacktestResult(
        success=True,
        metrics=metrics or _success_metrics(),
        trades=[
            {
                "open_time": "2026-01-01 00:00:00",
                "close_time": "2026-01-01 02:00:00",
                "pair": "BTC/USDT",
                "side": "long",
                "open_price": 40000.0,
                "close_price": 40500.0,
                "quantity": 0.01,
                "profit": 5.0,
                "duration": "2h",
                "mtf_state": None,
            },
        ],
        equity_curve=[
            {"timestamp": "2026-01-01 02:00:00", "equity": 10005.0, "drawdown": 0.0},
        ],
    )


def _failure_result(error_msg="Insufficient data for BTC/USDT"):
    return BacktestResult(
        success=False,
        error_message=error_msg,
        exit_code=1,
    )


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_success(mock_runner_cls, session):
    metrics = _success_metrics()
    mock_runner_cls.return_value.run.return_value = _success_result(metrics)

    cmd = _make_command(session)
    handler = StartBacktestHandler()
    result = handler.execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.status == "completed"
    assert bt_run.sharpe_ratio == pytest.approx(1.85)
    assert bt_run.win_rate == pytest.approx(62.0)

    events = (
        session.query(ExecutionLedgerEvent)
        .filter_by(command_id=cmd.id)
        .order_by(ExecutionLedgerEvent.event_time)
        .all()
    )
    event_types = [e.event_type for e in events]
    assert "FREQTRADE_BACKTEST_STARTED" in event_types
    assert "FREQTRADE_BACKTEST_COMPLETED" in event_types

    assert "backtest_run_id" in result
    assert result["backtest_run_id"] == bt_run.id


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_failure_raises(mock_runner_cls, session):
    error_msg = "Insufficient data for BTC/USDT"
    mock_runner_cls.return_value.run.return_value = _failure_result(error_msg)

    cmd = _make_command(session)
    handler = StartBacktestHandler()

    with pytest.raises(RuntimeError):
        handler.execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.status == "failed"
    assert error_msg in (bt_run.error_message or "")

    events = (
        session.query(ExecutionLedgerEvent)
        .filter_by(command_id=cmd.id)
        .all()
    )
    event_types = [e.event_type for e in events]
    assert "FREQTRADE_BACKTEST_FAILED" in event_types


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_creates_backtest_run(mock_runner_cls, session):
    mock_runner_cls.return_value.run.return_value = _success_result()

    cmd = _make_command(session)
    handler = StartBacktestHandler()
    handler.execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()

    assert bt_run.command_id == str(cmd.id)
    assert bt_run.symbols == ["BTC/USDT"]
    assert bt_run.start_date == "2025-01-01"
    assert bt_run.end_date == "2025-06-01"


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_success_persists_trades_and_equity_curve(mock_runner_cls, session):
    """_handle_success must write result.trades and result.equity_curve into
    BacktestRun.result so BacktestRunResponse can extract them."""
    metrics = _success_metrics()
    mock_runner_cls.return_value.run.return_value = _success_result(metrics)

    cmd = _make_command(session)
    handler = StartBacktestHandler()
    handler.execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.status == "completed"
    assert "equity_curve" in bt_run.result
    assert "trades" in bt_run.result
    assert len(bt_run.result["equity_curve"]) == 1
    assert len(bt_run.result["trades"]) == 1
    persisted_trade = bt_run.result["trades"][0]
    assert persisted_trade["open_time"] == "2026-01-01 00:00:00"
    assert persisted_trade["pair"] == "BTC/USDT"
    assert persisted_trade["side"] == "long"
    assert persisted_trade["open_price"] == 40000.0
    assert persisted_trade["profit"] == 5.0
    persisted_point = bt_run.result["equity_curve"][0]
    assert persisted_point["timestamp"] == "2026-01-01 02:00:00"
    assert persisted_point["equity"] == 10005.0
    assert persisted_point["drawdown"] == 0.0


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_persists_trade_rate_and_exit_reason(mock_runner_cls, session):
    """The persisted projection must keep profit_pct / exit_reason. Dropping them left the trade
    tables to read an absolute amount as a percentage and to show "—" for every exit reason."""
    result = _success_result()
    result.trades[0]["profit_pct"] = 1.25
    result.trades[0]["exit_reason"] = "roi"
    result.trades[0]["mfe_pct"] = 3.5
    result.trades[0]["mae_pct"] = -1.2
    mock_runner_cls.return_value.run.return_value = result

    cmd = _make_command(session)
    StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    persisted = bt_run.result["trades"][0]
    assert persisted["profit"] == pytest.approx(5.0)
    assert persisted["profit_pct"] == pytest.approx(1.25)
    assert persisted["exit_reason"] == "roi"
    assert persisted["mfe_pct"] == pytest.approx(3.5)
    assert persisted["mae_pct"] == pytest.approx(-1.2)


# ── B1: persisted win_rate unit is PERCENT (0-100) ────────────────────

def test_normalize_win_rate_pct_documented_rule():
    """The read/persist boundary coerces to percent and NEVER rescales.

    A fraction cannot be distinguished from a genuine 0.5% / 1.0% win rate, so
    ambiguous values prefer the percent convention both engines now emit.
    """
    from app.workers.backtest_handler import WIN_RATE_UNIT, normalize_win_rate_pct

    assert WIN_RATE_UNIT == "percent"
    assert normalize_win_rate_pct(62.0) == 62.0
    assert normalize_win_rate_pct(0.0) == 0.0
    assert normalize_win_rate_pct(100.0) == 100.0
    # Out-of-range values are clamped, never rescaled.
    assert normalize_win_rate_pct(140.0) == 100.0
    assert normalize_win_rate_pct(-5.0) == 0.0
    # Missing / non-numeric / NaN degrade to 0.0 instead of raising.
    assert normalize_win_rate_pct(None) == 0.0
    assert normalize_win_rate_pct("n/a") == 0.0
    assert normalize_win_rate_pct(float("nan")) == 0.0
    # 0.62 is treated as 0.62 PERCENT, not 62% — legacy fraction rows need a
    # one-off x100 backfill rather than a silent heuristic.
    assert normalize_win_rate_pct(0.62) == 0.62


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_persists_win_rate_as_percent(mock_runner_cls, session):
    metrics = _success_metrics()
    metrics.win_rate = 66.6667
    mock_runner_cls.return_value.run.return_value = _success_result(metrics)

    cmd = _make_command(session)
    StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.win_rate == pytest.approx(66.6667)
    assert bt_run.result["metrics"]["win_rate"] == pytest.approx(66.6667)


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_persists_an_undefined_profit_factor_as_unknown(mock_runner_cls, session):
    """Zero gross loss leaves the ratio undefined; storing 0.0 would read as a losing strategy."""
    metrics = _success_metrics()
    metrics.profit_factor = None
    metrics.profit_factor_state = "undefined_no_losses"
    mock_runner_cls.return_value.run.return_value = _success_result(metrics)

    cmd = _make_command(session)
    StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.status == "completed"
    assert bt_run.profit_factor is None
    assert bt_run.result["metrics"]["profit_factor"] is None
    assert bt_run.result["metrics"]["profit_factor_state"] == "undefined_no_losses"


# ── sharpe_state: an undefined ratio must never read as a measured 0.0 ────

@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_persists_a_measured_sharpe_state(mock_runner_cls, session):
    result = _success_result()
    result.raw_result = {
        "strategy": {"AlphaLoopUniversalStrategy": {"sharpe": 1.85, "total_trades": 47}}
    }
    mock_runner_cls.return_value.run.return_value = result

    cmd = _make_command(session)
    response = StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.sharpe_ratio == pytest.approx(1.85)
    assert bt_run.result["metrics"]["sharpe_ratio"] == pytest.approx(1.85)
    assert bt_run.result["metrics"]["sharpe_state"] == "measured"
    assert response["sharpe_state"] == "measured"


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_marks_a_ratio_the_engine_never_reported(mock_runner_cls, session):
    """The runner coerces an absent `sharpe` to 0.0, so only the engine document can tell a
    measured zero from a ratio that was never computed."""
    metrics = _success_metrics()
    metrics.sharpe_ratio = 0.0
    result = _success_result(metrics)
    result.raw_result = {"strategy": {"AlphaLoopUniversalStrategy": {"total_trades": 47}}}
    mock_runner_cls.return_value.run.return_value = result

    cmd = _make_command(session)
    response = StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.sharpe_ratio == 0.0
    assert bt_run.result["metrics"]["sharpe_ratio"] == 0.0
    assert bt_run.result["metrics"]["sharpe_state"] == "unreported"
    assert response["sharpe_state"] == "unreported"


@patch("app.workers.backtest_handler.FreqtradeBacktestRunner")
def test_handler_marks_a_zero_trade_sharpe_as_undefined(mock_runner_cls, session):
    metrics = _success_metrics()
    metrics.sharpe_ratio = 0.0
    metrics.total_trades = 0
    result = _success_result(metrics)
    result.trades = []
    result.raw_result = {"strategy_comparison": [{"sharpe": 0.0, "trades": 0}]}
    mock_runner_cls.return_value.run.return_value = result

    cmd = _make_command(session)
    StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.sharpe_ratio == 0.0
    assert bt_run.result["metrics"]["sharpe_state"] == "undefined_insufficient_samples"


def _stub_universe_engine(monkeypatch, equity_curve):
    import app.services.universe_backtest_service as ubs
    from app.services.universe_backtest_service import UniverseBacktestOutcome

    class _StubService:
        def resolve_universe_candles(self, **kwargs):
            return {}, "offline_benchmark"

        def run(self, **kwargs):
            return UniverseBacktestOutcome(
                success=True,
                mode="dynamic_screener",
                data_source_mode="offline_benchmark",
                universe_symbols=["BTC/USDT"],
                metrics={
                    "total_return": 0.0,
                    "sharpe_ratio": 0.0,
                    "max_drawdown": 0.0,
                    "win_rate": 0.0,
                    "profit_factor": None,
                    "total_trades": 0,
                },
                equity_curve=equity_curve,
                trades=[],
            )

    monkeypatch.setattr(ubs, "UniverseBacktestService", _StubService)


@pytest.mark.parametrize(
    "equity_values,expected_state",
    [
        ([10_000.0, 10_000.0], "undefined_insufficient_samples"),
        ([10_000.0, 10_000.0, 10_000.0, 10_000.0], "undefined_zero_variance"),
        ([10_000.0, 10_100.0, 10_050.0, 10_200.0], "measured"),
    ],
)
def test_handler_persists_universe_sharpe_state(monkeypatch, session, equity_values, expected_state):
    _stub_universe_engine(
        monkeypatch,
        [
            {"timestamp": f"2026-01-{i + 1:02d}", "equity": v, "drawdown": 0.0}
            for i, v in enumerate(equity_values)
        ],
    )

    cmd = _make_command(session, dict(VALID_PAYLOAD, mode="dynamic_screener"))
    response = StartBacktestHandler().execute(cmd, session)

    bt_run = session.query(BacktestRun).filter_by(command_id=str(cmd.id)).one()
    assert bt_run.status == "completed"
    assert bt_run.sharpe_ratio == 0.0
    assert bt_run.result["metrics"]["sharpe_state"] == expected_state
    assert response["sharpe_state"] == expected_state


def test_universe_sharpe_state_reports_an_absent_ratio():
    from app.workers.backtest_handler import _universe_sharpe_state

    curve = [{"equity": 10_000.0}, {"equity": 10_100.0}, {"equity": 10_050.0}]
    assert _universe_sharpe_state(None, curve) == "unreported"
    assert _universe_sharpe_state(float("nan"), curve) == "unreported"
    assert _universe_sharpe_state(0.0, curve) == "measured"
