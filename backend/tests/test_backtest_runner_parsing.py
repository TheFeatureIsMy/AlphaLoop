"""Tests for FreqtradeBacktestRunner result parsing — trade normalization + equity curve."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.services.backtest_runner import FreqtradeBacktestRunner, BacktestResult


def _freqtrade_raw():
    """A minimal freqtrade backtest export with 3 trades."""
    return {
        "strategy": {
            "AlphaLoopUniversalStrategy": {
                "total_trades": 3,
                "trades": [
                    {
                        "open_date": "2026-01-01 00:00:00",
                        "close_date": "2026-01-01 02:00:00",
                        "pair": "BTC/USDT",
                        "trade_direction": "long",
                        "open_rate": 40000.0,
                        "close_rate": 40500.0,
                        "amount": 0.01,
                        "profit_abs": 5.0,
                        "profit_ratio": 0.0125,
                    },
                    {
                        "open_date": "2026-01-02 03:00:00",
                        "close_date": "2026-01-02 06:00:00",
                        "pair": "ETH/USDT",
                        "trade_direction": "short",
                        "open_rate": 3000.0,
                        "close_rate": 2950.0,
                        "amount": 0.5,
                        "profit_abs": 25.0,
                        "profit_ratio": 0.0167,
                    },
                    {
                        "open_date": "2026-01-03 09:00:00",
                        "close_date": "2026-01-03 12:00:00",
                        "pair": "BTC/USDT",
                        "trade_direction": "long",
                        "open_rate": 40500.0,
                        "close_rate": 40000.0,
                        "amount": 0.01,
                        "profit_abs": -5.0,
                        "profit_ratio": -0.0123,
                    },
                ],
                "profit_total": 0.000625,
                "max_drawdown": -0.02,
                "trade_count": 3,
                "wins": 2,
                "profit_factor": 6.0,
                "sharpe": 1.5,
                "holding_avg": "3h 0m",
                "best_trade": 0.0167,
                "worst_trade": -0.0123,
            }
        }
    }


def test_parse_result_normalizes_trade_keys(tmp_path):
    """Trades from freqtrade use open_date/open_rate/profit_abs; runner must
    normalize to open_time/open_price/profit to match TradeRow schema."""
    raw = _freqtrade_raw()
    runner = FreqtradeBacktestRunner()
    # Point user_data to tmp_path so _parse_result finds our file
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir()
    (results_dir / "result.json").write_text(json.dumps(raw))
    result = runner._parse_result("result")

    assert result.success
    assert len(result.trades) == 3
    t0 = result.trades[0]
    assert t0["open_time"] == "2026-01-01 00:00:00"
    assert t0["close_time"] == "2026-01-01 02:00:00"
    assert t0["pair"] == "BTC/USDT"
    assert t0["side"] == "long"
    assert t0["open_price"] == 40000.0
    assert t0["close_price"] == 40500.0
    assert t0["quantity"] == 0.01
    assert t0["profit"] == 5.0
    assert "duration" in t0
    assert "mtf_state" in t0  # may be None


def test_parse_result_short_side_mapping(tmp_path):
    """freqtrade trade_direction 'short' maps to side 'short'."""
    raw = _freqtrade_raw()
    runner = FreqtradeBacktestRunner()
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir()
    (results_dir / "result.json").write_text(json.dumps(raw))
    result = runner._parse_result("result")

    assert result.trades[1]["side"] == "short"


def test_normalize_trade_maps_profit_ratio_to_percent():
    """Freqtrade reports the per-trade return as a FRACTION in `profit_ratio`; TradeRow.profit_pct
    is a percent, so the ratio must be scaled and the exit reason passed through."""
    trade = FreqtradeBacktestRunner._normalize_trade(
        {"pair": "BTC/USDT", "profit_abs": 5.0, "profit_ratio": 0.0125, "exit_reason": "roi"}
    )
    assert trade["profit_pct"] == pytest.approx(1.25)
    assert trade["exit_reason"] == "roi"


def test_normalize_trade_ignores_freqtrade_fractional_profit_pct_alias():
    """Freqtrade's legacy `profit_pct` key is an alias of `profit_ratio`, not a percentage."""
    trade = FreqtradeBacktestRunner._normalize_trade(
        {"pair": "BTC/USDT", "profit_abs": 5.0, "profit_ratio": 0.0125, "profit_pct": 0.0125}
    )
    assert trade["profit_pct"] == pytest.approx(1.25)


def test_normalize_trade_without_ratio_is_unknown_not_zero():
    """A trade with no ratio has an unknown rate; the UI must not read the absolute amount as one."""
    trade = FreqtradeBacktestRunner._normalize_trade(
        {"pair": "BTC/USDT", "profit_abs": -164.1024}
    )
    assert trade["profit"] == pytest.approx(-164.1024)
    assert trade["profit_pct"] is None
    assert trade["exit_reason"] is None


def test_parse_result_builds_equity_curve(tmp_path):
    """Runner must derive an equity_curve from trades, cumulative on initial capital."""
    raw = _freqtrade_raw()
    runner = FreqtradeBacktestRunner()
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir()
    (results_dir / "result.json").write_text(json.dumps(raw))
    result = runner._parse_result("result")

    assert len(result.equity_curve) >= 3
    # Each point has timestamp/equity/drawdown
    for p in result.equity_curve:
        assert "timestamp" in p
        assert "equity" in p
        assert "drawdown" in p
    # Equity is cumulative starting from initial capital (default 10000)
    # Trade 0 profit +5 → 10005, Trade 1 +25 → 10030, Trade 2 -5 → 10025
    assert result.equity_curve[0]["equity"] == pytest.approx(10005.0)
    assert result.equity_curve[1]["equity"] == pytest.approx(10030.0)
    assert result.equity_curve[2]["equity"] == pytest.approx(10025.0)


def test_parse_result_drawdown_is_positive_fraction(tmp_path):
    """B2: drawdown is a POSITIVE FRACTION (peak-equity)/peak, identical to the
    unit UniverseBacktestService emits. Before it was an absolute negative dollar
    delta (equity - peak), which made the two engines incomparable."""
    raw = _freqtrade_raw()
    runner = FreqtradeBacktestRunner()
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir()
    (results_dir / "result.json").write_text(json.dumps(raw))
    result = runner._parse_result("result")

    for p in result.equity_curve:
        assert 0.0 <= p["drawdown"] <= 1.0
    # Peak after trade 1 is 10030; trade 2 closes at 10025 -> 5/10030.
    assert result.equity_curve[2]["drawdown"] == pytest.approx(5.0 / 10030.0, abs=1e-6)
    # Monotonically non-decreasing equity means zero drawdown on the way up.
    assert result.equity_curve[0]["drawdown"] == 0.0
    assert result.equity_curve[1]["drawdown"] == 0.0


def test_closed_and_win_rate_is_percent():
    """B1: FreqtradeBacktestRunner must report win rate as PERCENT (0-100)."""
    closed, win_rate = FreqtradeBacktestRunner._closed_and_win_rate(
        {"total_trades": 4, "wins": 3}
    )
    assert closed == 4
    assert win_rate == pytest.approx(75.0)
    # Older exports used trade_count.
    assert FreqtradeBacktestRunner._closed_and_win_rate(
        {"trade_count": 2, "wins": 1}
    ) == (2, pytest.approx(50.0))
    assert FreqtradeBacktestRunner._closed_and_win_rate({"total_trades": 0}) == (0, 0.0)


def test_parse_result_win_rate_is_percent(tmp_path):
    raw = _freqtrade_raw()
    runner = FreqtradeBacktestRunner()
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir()
    (results_dir / "result.json").write_text(json.dumps(raw))
    result = runner._parse_result("result")
    # 2 wins / 3 closed trades -> 66.67 (percent), not 0.6667 (fraction).
    assert result.metrics.win_rate == pytest.approx(200.0 / 3.0, rel=1e-6)
    assert result.metrics.win_rate > 1.0


def test_strategy_comparison_branch_win_rate_is_percent(tmp_path):
    raw = {
        "strategy_comparison": [
            {"profit_total": 0.1, "trades": 4, "wins": 1, "max_drawdown": -0.02, "sharpe": 1.0}
        ]
    }
    runner = FreqtradeBacktestRunner()
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir()
    (results_dir / "result.json").write_text(json.dumps(raw))
    result = runner._parse_result("result")
    assert result.success
    assert result.metrics.win_rate == pytest.approx(25.0)


def test_both_engines_agree_on_drawdown_unit_and_values():
    """B2: run the universe engine on synthetic candles, then replay the very same
    equity path through FreqtradeBacktestRunner._build_equity_curve. Both engines
    must emit the identical positive-fraction drawdown series."""
    from app.services.universe_backtest_service import (
        UniverseBacktestService,
        generate_synthetic_universe_ohlcv,
    )

    syms = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "SUI/USDT"]
    candles = generate_synthetic_universe_ohlcv(syms, bars=120, timeframe="1h", seed=7)
    dsl = {
        "schema_version": "2.5",
        "timeframe": "1h",
        "symbols": ["BTC/USDT"],
        "universe": {
            "mode": "dynamic_screener",
            "rank_by": "volume_surge",
            "top_k": 2,
            "rebalance_interval": "4h",
            "max_open_trades": 2,
        },
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi",
                       "params": {"period": 14}, "operator": ">", "value": 48}],
        },
        "exit": {
            "logic": "OR",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi",
                       "params": {"period": 14}, "operator": ">", "value": 74}],
        },
        "position_sizing": {"type": "fixed_stake", "stake_amount": 1500},
        "risk": {"stoploss": -0.04, "max_open_trades": 2},
    }
    initial_capital = 10_000.0
    outcome = UniverseBacktestService().run(
        dsl=dsl,
        mode="dynamic_screener",
        candles_by_symbol=candles,
        initial_capital=initial_capital,
        stake_amount=1_500.0,
        max_open_trades=2,
        data_source_mode="offline_benchmark",
    )
    assert outcome.success
    uni_curve = outcome.equity_curve
    assert len(uni_curve) > 10

    # Universe engine unit: positive fraction in [0, 1].
    for p in uni_curve:
        assert 0.0 <= p["drawdown"] <= 1.0

    # Replay the same equity path through the freqtrade curve builder.
    replay_trades = []
    prev = initial_capital
    for i, p in enumerate(uni_curve):
        replay_trades.append({"close_time": str(i), "profit": float(p["equity"]) - prev})
        prev = float(p["equity"])
    ft_curve = FreqtradeBacktestRunner._build_equity_curve(
        replay_trades, initial_capital=initial_capital
    )

    assert len(ft_curve) == len(uni_curve)
    for u, f in zip(uni_curve, ft_curve):
        assert f["equity"] == pytest.approx(u["equity"], abs=1e-6)
        assert 0.0 <= f["drawdown"] <= 1.0
        # universe rounds to 5 dp, freqtrade to 6 dp; allow the rounding gap.
        assert f["drawdown"] == pytest.approx(u["drawdown"], abs=2e-4)

    # B1: the universe engine's win rate is a PERCENT too.
    assert 0.0 <= outcome.metrics["win_rate"] <= 100.0


def _parse_raw(tmp_path, raw):
    runner = FreqtradeBacktestRunner()
    runner._user_data = tmp_path
    results_dir = tmp_path / "backtest_results"
    results_dir.mkdir(exist_ok=True)
    (results_dir / "result.json").write_text(json.dumps(raw))
    return runner._parse_result("result")


def test_result_without_a_strategy_summary_fails_instead_of_zero_metrics(tmp_path):
    """A document with no summary used to parse as a completed run whose every metric was
    the 0.0 dataclass default, which the handler then persisted as a measurement."""
    result = _parse_raw(tmp_path, {"strategy": {}})
    assert result.success is False
    assert "no strategy metrics" in result.error_message

    result = _parse_raw(tmp_path, {"strategy": {}, "strategy_comparison": []})
    assert result.success is False
    assert "no strategy metrics" in result.error_message


def test_comparison_branch_parses_profit_factor_and_absolute_profit(tmp_path):
    result = _parse_raw(
        tmp_path,
        {
            "strategy_comparison": [
                {
                    "profit_total": 0.1,
                    "profit_total_abs": 250.5,
                    "trades": 4,
                    "wins": 1,
                    "losses": 3,
                    "max_drawdown": -0.02,
                    "sharpe": 1.0,
                    "profit_factor": 0.4,
                    "best_trade": 0.05,
                    "worst_trade": -0.02,
                }
            ]
        },
    )
    assert result.success is True
    assert result.metrics.profit_factor == pytest.approx(0.4)
    assert result.metrics.profit_factor_state == "measured"
    assert result.metrics.absolute_profit == pytest.approx(250.5)
    assert result.metrics.best_trade_pct == pytest.approx(5.0)
    assert result.metrics.worst_trade_pct == pytest.approx(-2.0)


def test_comparison_branch_leaves_an_unreported_profit_factor_unknown(tmp_path):
    result = _parse_raw(
        tmp_path,
        {
            "strategy_comparison": [
                {
                    "profit_total": 0.1,
                    "trades": 4,
                    "wins": 1,
                    "max_drawdown": -0.02,
                    "sharpe": 1.0,
                }
            ]
        },
    )
    assert result.success is True
    assert result.metrics.profit_factor is None
    # The row carries no loss count, so the ratio is neither measured nor known to be infinite.
    assert result.metrics.profit_factor_state == "unreported"
    assert result.metrics.absolute_profit is None


def test_profit_factor_without_a_losing_trade_is_undefined_not_zero(tmp_path):
    result = _parse_raw(
        tmp_path,
        {
            "strategy": {
                "AlphaLoopUniversalStrategy": {
                    "total_trades": 2,
                    "wins": 2,
                    "losses": 0,
                    "profit_total": 0.02,
                    "profit_total_abs": 200.0,
                    "trades": [],
                }
            }
        },
    )
    assert result.success is True
    assert result.metrics.profit_factor is None
    assert result.metrics.profit_factor_state == "undefined_no_losses"


def test_profit_factor_missing_from_a_losing_summary_is_unreported(tmp_path):
    result = _parse_raw(
        tmp_path,
        {
            "strategy": {
                "AlphaLoopUniversalStrategy": {
                    "total_trades": 2,
                    "wins": 1,
                    "losses": 1,
                    "profit_total": 0.01,
                    "trades": [],
                }
            }
        },
    )
    assert result.success is True
    assert result.metrics.profit_factor is None
    assert result.metrics.profit_factor_state == "unreported"
