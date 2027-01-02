"""MTF Guard replay must measure only the trades it can actually evaluate."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.domain.mtf_guard import MTFGuardBacktestStats
from app.models.strategy import BacktestRun
from app.routers.backtest import _mtf_guard_absent_detail
from app.services.backtest_runner import MTFGuardReplayEngine
from app.workers.backtest_handler import StartBacktestHandler


def _bars(count: int = 60) -> list[dict]:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    return [
        {
            "timestamp": now_ms - (count - i) * 300_000,
            "open": 100.0 + i * 0.1,
            "high": (100.0 + i * 0.1) * 1.002,
            "low": (100.0 + i * 0.1) * 0.998,
            "close": 100.0 + i * 0.1,
            "volume": 10.0,
        }
        for i in range(count)
    ]


def _trade(**overrides) -> dict:
    trade = {
        "pair": "BTC/USDT",
        "open_date": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        "open_rate": 105.0,
        "close_rate": 104.0,
        "profit_abs": -1.0,
    }
    trade.update(overrides)
    return trade


def _patch_bars(monkeypatch, bars: list[dict]) -> None:
    from app.services import market_data

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(
        market_data.MarketDataService,
        "get_ohlcv_sync",
        lambda self, symbol, timeframe, limit=300: bars,
    )


def test_trades_without_bars_are_unmeasured_not_clean_passes(monkeypatch):
    _patch_bars(monkeypatch, [])

    stats = MTFGuardReplayEngine().replay(trades=[_trade()], symbol="BTC/USDT")

    assert stats.measured_trades == 0
    assert stats.unmeasured_trades == 1
    assert stats.replay_events == []
    assert stats.blocked_entries == 0


def test_pre_entry_bars_drive_the_guard(monkeypatch):
    _patch_bars(monkeypatch, _bars())

    stats = MTFGuardReplayEngine().replay(trades=[_trade()], symbol="BTC/USDT")

    assert stats.measured_trades == 1
    assert stats.unmeasured_trades == 0
    assert len(stats.replay_events) == 1
    json.dumps(stats.replay_events)


def test_bars_after_the_entry_never_count_as_measured(monkeypatch):
    _patch_bars(monkeypatch, _bars())

    stats = MTFGuardReplayEngine().replay(
        trades=[
            _trade(open_date=None),
            _trade(open_date=(datetime.now(timezone.utc) - timedelta(days=30)).isoformat()),
        ],
        symbol="BTC/USDT",
    )

    assert stats.measured_trades == 0
    assert stats.unmeasured_trades == 2
    assert stats.replay_events == []


def test_handler_persists_unavailable_marker_instead_of_no_replay(session):
    run = BacktestRun(
        strategy_id=1,
        command_id=str(uuid.uuid4()),
        status="completed",
        start_date="2026-01-01",
        end_date="2026-02-01",
        initial_capital=10000,
        symbols=["BTC/USDT"],
        config={"include_mtf_guard": True},
        result={"metrics": {}},
    )
    session.add(run)
    session.flush()

    marker = StartBacktestHandler()._run_mtf_guard_replay(
        session=session,
        backtest_run=run,
        trades=[_trade()],
        symbols=["BTC/USDT"],
        mtf_guard_config={},
    )

    assert marker["state"] == "unavailable"
    assert marker["measured_trades"] == 0
    assert marker["unmeasured_trades"] == 1
    assert run.result["mtf_guard_replay"]["state"] == "unavailable"
    assert session.query(MTFGuardBacktestStats).count() == 0


def test_absent_detail_separates_requested_from_not_requested():
    requested = _mtf_guard_absent_detail(
        SimpleNamespace(config={"include_mtf_guard": True}), "replay"
    )
    not_requested = _mtf_guard_absent_detail(
        SimpleNamespace(config={"include_mtf_guard": False}), "replay"
    )

    assert "requested for this backtest" in requested
    assert "not run with include_mtf_guard=true" in not_requested
