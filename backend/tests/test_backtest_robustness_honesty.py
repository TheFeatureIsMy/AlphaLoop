"""A backtest slice that could not be measured is not a zero result.

Before: an empty candle window, a failed backtest run and a run with no closed trade all
produced `0.0` metrics, so the robustness panel showed `+0.00%` / `SR 0.00` for combinations
that were never measured, and a walk-forward efficiency of `1.00` was invented whenever the
in-sample Sharpe was too small for the ratio to mean anything.
"""
from __future__ import annotations

from unittest.mock import patch

import numpy as np
import pandas as pd

from app.services.backtest_robustness_service import run_robustness_suite
from app.services.universe_backtest_service import (
    UniverseBacktestOutcome,
    UniverseBacktestService,
)

DSL = {
    "timeframe": "1d",
    "symbols": ["BTC/USDT"],
    "entry": {"logic": "AND", "rules": []},
    "exit": {"logic": "AND", "rules": []},
    "filters": [],
    "risk": {"stoploss": -0.05},
}


def _df(n: int) -> pd.DataFrame:
    dates = pd.date_range("2025-01-01", periods=n, freq="1D", tz="UTC")
    base = 100.0 + np.linspace(0, 20, n)
    return pd.DataFrame(
        {
            "timestamp": dates,
            "open": base - 0.5,
            "high": base + 1.5,
            "low": base - 1.5,
            "close": base,
            "volume": np.full(n, 50_000.0),
        }
    )


def _outcome(**metrics) -> UniverseBacktestOutcome:
    base = {
        "total_return": 4.0,
        "sharpe_ratio": 1.0,
        "max_drawdown": -3.0,
        "win_rate": 55.0,
        "total_trades": 12,
    }
    base.update(metrics)
    return UniverseBacktestOutcome(
        success=True,
        mode="dynamic_screener",
        data_source_mode="test",
        universe_symbols=["BTC/USDT"],
        metrics=base,
    )


def _failed_outcome() -> UniverseBacktestOutcome:
    return UniverseBacktestOutcome(
        success=False,
        mode="dynamic_screener",
        data_source_mode="test",
        universe_symbols=[],
        error_message="engine unavailable",
    )


def _run(candles: dict[str, pd.DataFrame], run_impl=None, **kwargs):
    with (
        patch(
            "app.services.backtest_robustness_service.UniverseBacktestService.resolve_universe_candles",
            return_value=(candles, "test"),
        ),
        patch.object(
            UniverseBacktestService,
            "run",
            side_effect=run_impl or (lambda **_: _outcome()),
        ),
    ):
        return run_robustness_suite(
            None,  # type: ignore[arg-type]
            dsl=DSL,
            symbols=["BTC/USDT"],
            timeframe="1d",
            stoploss_grid=[3.0, 6.0],
            take_profit_grid=[6.0, 12.0],
            **kwargs,
        )


def test_an_empty_out_of_sample_window_is_not_a_zero_result():
    # 60 bars at a 0.7 split leaves 18 out-of-sample bars, below the 25-bar floor.
    res = _run({"BTC/USDT": _df(60)})
    oos = res["out_of_sample"]
    assert oos["available"] is False
    assert oos["reason"] == "no_candles_in_window"
    assert oos["total_return"] is None and oos["sharpe_ratio"] is None
    assert res["verdict"] == "DATA_UNAVAILABLE"
    assert res["walk_forward_efficiency"] is None


def test_a_failed_backtest_slice_is_not_a_zero_result():
    res = _run({"BTC/USDT": _df(200)}, run_impl=lambda **_: _failed_outcome())
    for slice_metrics in (res["in_sample"], res["out_of_sample"]):
        assert slice_metrics["available"] is False
        assert slice_metrics["reason"] == "backtest_failed"
        assert slice_metrics["total_trades"] is None
    assert res["verdict"] == "DATA_UNAVAILABLE"
    assert all(cell["available"] is False for cell in res["param_grid"]["cells"])
    assert res["plateau_positive_pct"] is None
    assert res["plateau_cells_evaluated"] == 0
    assert res["plateau_cells_total"] == 4


def test_a_run_without_closed_trades_reports_no_sharpe_and_no_win_rate():
    res = _run(
        {"BTC/USDT": _df(200)},
        run_impl=lambda **_: _outcome(total_trades=0, total_return=0.0, max_drawdown=0.0),
    )
    oos = res["out_of_sample"]
    assert oos["available"] is True
    assert oos["reason"] == "no_trades"
    assert oos["total_return"] == 0.0
    assert oos["sharpe_ratio"] is None
    assert oos["win_rate"] is None
    assert res["verdict"] == "INSUFFICIENT_OOS_TRADES"


def test_an_undefined_walk_forward_efficiency_is_not_a_sentinel():
    calls = {"n": 0}

    def run_impl(**_):
        calls["n"] += 1
        # First call is the in-sample slice, second the out-of-sample slice.
        if calls["n"] == 1:
            return _outcome(sharpe_ratio=0.1, total_return=1.0)
        return _outcome(sharpe_ratio=0.9, total_return=5.0)

    res = _run({"BTC/USDT": _df(200)}, run_impl=run_impl)
    assert res["walk_forward_efficiency"] is None
    assert res["walk_forward_efficiency_reason"] == "in_sample_sharpe_too_low"
    assert res["verdict"] == "INSUFFICIENT_IS_EDGE"


def test_a_measured_walk_forward_efficiency_is_still_computed():
    calls = {"n": 0}

    def run_impl(**_):
        calls["n"] += 1
        if calls["n"] == 1:
            return _outcome(sharpe_ratio=1.0, total_return=8.0)
        return _outcome(sharpe_ratio=0.8, total_return=5.0)

    res = _run({"BTC/USDT": _df(200)}, run_impl=run_impl)
    assert res["walk_forward_efficiency"] == 0.8
    assert res["walk_forward_efficiency_reason"] is None
    assert res["verdict"] == "ROBUST"


def test_the_plateau_share_ignores_unevaluated_cells():
    def run_impl(**kwargs):
        # A patched stop-loss of -6% cannot be backtested; the other combination can.
        if kwargs["dsl"]["risk"]["stoploss"] == -0.06:
            return _failed_outcome()
        return _outcome(total_return=2.0)

    res = _run({"BTC/USDT": _df(200)}, run_impl=run_impl)
    assert res["plateau_cells_total"] == 4
    assert res["plateau_cells_evaluated"] == 2
    assert res["plateau_positive_pct"] == 100.0
