"""Tests for FreqtradeDB — equity curve base, drawdown sign, and dashboard KPIs.

Regression coverage for:
* the equity curve being anchored on a hardcoded $10,000 instead of the real
  ``dry_run_wallet`` (a 50k → 30k account rendered as 10k → 40k with 0% drawdown);
* drawdown being emitted as a negative number while
  ``portfolio_journal_service._drawdown_pct_series`` emits a positive magnitude;
* ``pnl_change_pct`` / ``sharpe_ratio`` / ``max_drawdown`` being hardcoded 0.0.
"""
from __future__ import annotations

import json
import math
import sqlite3
import statistics
from datetime import datetime, timedelta, timezone

import pytest

from app.services.freqtrade_db import MIN_SHARPE_SAMPLES, FreqtradeDB


_TRADES_DDL = """
CREATE TABLE trades (
    id INTEGER PRIMARY KEY,
    pair TEXT,
    is_open INTEGER,
    profit REAL,
    profit_ratio REAL,
    open_rate REAL,
    close_rate REAL,
    fee_open REAL,
    open_date TEXT,
    close_date TEXT,
    amount REAL,
    stop_loss REAL
)
"""


def _day(offset: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=offset)).strftime("%Y-%m-%d")


def _make_db(tmp_path, *, wallet: float | None, trades: list[tuple[str, float]]) -> FreqtradeDB:
    """Build a FreqtradeDB over a throwaway SQLite file.

    *trades* is a list of ``(close_date, profit)`` pairs for closed trades.
    """
    if wallet is not None:
        (tmp_path / "config.json").write_text(json.dumps({"dry_run_wallet": wallet}), encoding="utf-8")

    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute(_TRADES_DDL)
        for i, (close_date, profit) in enumerate(trades):
            conn.execute(
                "INSERT INTO trades (id, pair, is_open, profit, profit_ratio, open_rate,"
                " close_rate, fee_open, open_date, close_date, amount, stop_loss)"
                " VALUES (?, ?, 0, ?, ?, 1.0, 1.0, 0.0, ?, ?, 1.0, 0.0)",
                (i + 1, "BTC/USDT", profit, profit / 1000.0, close_date, close_date),
            )
        conn.commit()
    finally:
        conn.close()

    return FreqtradeDB(db_path=str(db_file))


# ── H3: equity curve base ───────────────────────────────────────────────────


def test_equity_curve_uses_real_starting_wallet(tmp_path):
    """Before: the curve started at a hardcoded 10,000, so a 50k account that lost
    20k rendered as 10k → -10k (and its peak stayed at the fake base)."""
    db = _make_db(
        tmp_path,
        wallet=50_000.0,
        trades=[(_day(-2), -20_000.0), (_day(-1), 1_000.0)],
    )
    points = db.get_equity_curve(days=3650)

    assert [p["value"] for p in points] == [30_000.0, 31_000.0]
    assert [p["date"] for p in points] == [_day(-2), _day(-1)]


def test_equity_curve_drawdown_is_positive_magnitude(tmp_path):
    """Sign convention must match portfolio_journal_service: positive = drawdown."""
    db = _make_db(
        tmp_path,
        wallet=50_000.0,
        trades=[(_day(-2), -20_000.0), (_day(-1), 1_000.0)],
    )
    points = db.get_equity_curve(days=3650)

    assert all(p["drawdown"] >= 0 for p in points)
    # (50,000 - 30,000) / 50,000 = 40%
    assert points[0]["drawdown"] == 40.0
    # Still below the 50,000 peak after the +1,000 rebound.
    assert points[1]["drawdown"] == 38.0


def test_equity_curve_tracks_peak_across_recovery(tmp_path):
    db = _make_db(
        tmp_path,
        wallet=50_000.0,
        trades=[(_day(-3), -20_000.0), (_day(-2), 25_000.0), (_day(-1), -11_000.0)],
    )
    points = db.get_equity_curve(days=3650)

    assert [p["value"] for p in points] == [30_000.0, 55_000.0, 44_000.0]
    # 40% from the 50k base, 0% at the new 55k peak, then (55k - 44k) / 55k = 20%.
    assert [p["drawdown"] for p in points] == [40.0, 0.0, 20.0]


def test_equity_curve_without_wallet_config_has_no_fabricated_base(tmp_path):
    """No `dry_run_wallet` → cumulative PnL only, no invented $10,000 anchor."""
    db = _make_db(tmp_path, wallet=None, trades=[(_day(-1), -500.0)])
    points = db.get_equity_curve(days=3650)

    assert [p["value"] for p in points] == [-500.0]
    # A non-positive peak cannot express a percentage drawdown.
    assert points[0]["drawdown"] == 0


# ── H3: dashboard KPIs ─────────────────────────────────────────────────────


def test_kpis_compute_real_percentages(tmp_path):
    """Before: pnl_change_pct / sharpe_ratio / max_drawdown were literal 0.0."""
    db = _make_db(
        tmp_path,
        wallet=50_000.0,
        trades=[(_day(-2), -20_000.0), (_day(-1), 1_000.0)],
    )
    kpis = db.get_kpis()

    assert kpis["total_pnl"] == -19_000.0
    assert kpis["pnl_change_pct"] == -38.0
    assert kpis["max_drawdown"] == 40.0
    # Only 2 daily returns — far below the minimum sample count.
    assert kpis["sharpe_ratio"] == 0.0
    assert kpis["sharpe_ratio_known"] is False


def test_kpis_are_unknown_when_starting_wallet_is_unknown(tmp_path):
    """Percentages of an unknown base are undefined; the flag says so, the number stays numeric."""
    db = _make_db(tmp_path, wallet=None, trades=[(_day(-1), -500.0)])
    kpis = db.get_kpis()

    assert kpis["total_pnl"] == -500.0
    assert kpis["pnl_change_pct"] == 0.0
    assert kpis["pnl_change_pct_known"] is False
    assert kpis["max_drawdown"] == 0.0
    assert kpis["max_drawdown_known"] is False
    assert kpis["sharpe_ratio_known"] is False


def test_kpis_compute_sharpe_with_enough_samples(tmp_path):
    trades = [
        (_day(-(MIN_SHARPE_SAMPLES + 5 - i)), 200.0 if i % 2 else -150.0)
        for i in range(MIN_SHARPE_SAMPLES + 5)
    ]
    db = _make_db(tmp_path, wallet=50_000.0, trades=trades)
    kpis = db.get_kpis()

    assert kpis["sharpe_ratio_known"] is True
    assert isinstance(kpis["sharpe_ratio"], float)


def test_kpis_sharpe_is_unknown_when_returns_are_flat(tmp_path):
    trades = [(_day(-(MIN_SHARPE_SAMPLES + 5 - i)), 0.0) for i in range(MIN_SHARPE_SAMPLES + 5)]
    db = _make_db(tmp_path, wallet=50_000.0, trades=trades)
    kpis = db.get_kpis()
    assert kpis["sharpe_ratio"] == 0.0
    assert kpis["sharpe_ratio_known"] is False


def test_kpis_on_empty_database(tmp_path):
    db = _make_db(tmp_path, wallet=50_000.0, trades=[])
    kpis = db.get_kpis()

    assert kpis["total_pnl"] == 0.0
    assert kpis["pnl_change_pct"] == 0.0
    assert kpis["max_drawdown"] == 0.0
    assert kpis["sharpe_ratio_known"] is False
    assert kpis["win_rate"] == 0.0


def test_unavailable_database_reports_source_status(tmp_path):
    db = FreqtradeDB(db_path=str(tmp_path / "missing.sqlite"))
    assert db.is_available() is False
    assert db.source_status()["source"] == "unavailable"
    assert db.get_kpis()["total_pnl"] == 0.0


@pytest.mark.parametrize("wallet", [0, -1, "not-a-number"])
def test_invalid_wallet_is_treated_as_unknown(tmp_path, wallet):
    (tmp_path / "config.json").write_text(json.dumps({"dry_run_wallet": wallet}), encoding="utf-8")
    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(_TRADES_DDL)
    conn.execute(
        "INSERT INTO trades (id, pair, is_open, profit, profit_ratio, open_rate, close_rate,"
        " fee_open, open_date, close_date, amount, stop_loss)"
        " VALUES (1, 'BTC/USDT', 0, -500.0, -0.5, 1.0, 1.0, 0.0, ?, ?, 1.0, 0.0)",
        (_day(-1), _day(-1)),
    )
    conn.commit()
    conn.close()

    db = FreqtradeDB(db_path=str(db_file))
    assert db._starting_wallet() is None
    assert db.get_kpis()["pnl_change_pct_known"] is False


def test_get_trades_reports_pnl_pct_in_percentage_points(tmp_path):
    """`pnl_pct` must be percentage points, not freqtrade's profit_ratio.

    A ratio printed with a `%` suffix understates the move by 100x.
    """
    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(_TRADES_DDL)
    conn.execute(
        "INSERT INTO trades (id, pair, is_open, profit, profit_ratio, open_rate, close_rate,"
        " fee_open, open_date, close_date, amount, stop_loss)"
        " VALUES (1, 'BTC/USDT', 0, 15.0, 0.015, 1.0, 1.0, 0.0, ?, ?, 1.0, 0.0)",
        (_day(-1), _day(-1)),
    )
    conn.commit()
    conn.close()

    db = FreqtradeDB(db_path=str(db_file))
    trades = db.get_trades(limit=5)
    assert len(trades) == 1
    assert trades[0]["pnl_pct"] == pytest.approx(1.5)


# ── Schema drift: freqtrade renamed the persisted PnL columns ────────────────
#
# `profit` → `close_profit_abs` and `profit_ratio` → `close_profit`. The compose
# file pins a floating `:stable` image, so a reader pinned to the old names raises
# "no such column" against a live database and every direct-DB number in the app
# (dashboard KPIs, equity curve, order history, correlations, stop protection)
# disappears.

_MODERN_TRADES_DDL = """
CREATE TABLE trades (
    id INTEGER PRIMARY KEY,
    pair TEXT,
    is_open INTEGER,
    close_profit REAL,
    close_profit_abs REAL,
    realized_profit REAL,
    is_short INTEGER,
    open_rate REAL,
    close_rate REAL,
    fee_open REAL,
    open_date TEXT,
    close_date TEXT,
    amount REAL,
    stop_loss REAL
)
"""

_UNRECOGNISABLE_TRADES_DDL = """
CREATE TABLE trades (
    id INTEGER PRIMARY KEY,
    pair TEXT,
    is_open INTEGER,
    open_rate REAL,
    close_rate REAL,
    open_date TEXT,
    close_date TEXT,
    amount REAL
)
"""


def _make_modern_db(tmp_path, *, wallet: float | None, trades: list[tuple[str, float, str]]) -> FreqtradeDB:
    """Build a FreqtradeDB over a throwaway SQLite file using the modern column names.

    *trades* is a list of ``(pair, close_date, profit)`` for closed trades.
    """
    if wallet is not None:
        (tmp_path / "config.json").write_text(json.dumps({"dry_run_wallet": wallet}), encoding="utf-8")

    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute(_MODERN_TRADES_DDL)
        for i, (pair, close_date, profit) in enumerate(trades):
            conn.execute(
                "INSERT INTO trades (id, pair, is_open, close_profit, close_profit_abs,"
                " realized_profit, is_short, open_rate, close_rate, fee_open, open_date,"
                " close_date, amount, stop_loss)"
                " VALUES (?, ?, 0, ?, ?, ?, 0, 1.0, 1.0, 0.0, ?, ?, 1.0, 0.0)",
                (i + 1, pair, profit / 1000.0, profit, profit, close_date, close_date),
            )
        conn.commit()
    finally:
        conn.close()

    return FreqtradeDB(db_path=str(db_file))


def test_modern_schema_reproduces_the_legacy_schema_numbers(tmp_path):
    """The same trades must produce the same KPIs and curve under both spellings."""
    rows = [(_day(-2), -20_000.0), (_day(-1), 1_000.0)]
    legacy_dir, modern_dir = tmp_path / "legacy", tmp_path / "modern"
    legacy_dir.mkdir()
    modern_dir.mkdir()
    legacy = _make_db(legacy_dir, wallet=50_000.0, trades=rows)
    modern = _make_modern_db(
        modern_dir,
        wallet=50_000.0,
        trades=[("BTC/USDT", date, profit) for date, profit in rows],
    )

    assert modern.is_available() is True
    assert modern.get_kpis() == legacy.get_kpis()
    assert modern.get_equity_curve(days=3650) == legacy.get_equity_curve(days=3650)


def test_modern_schema_get_trades_reports_pnl_pct_in_percentage_points(tmp_path):
    db = _make_modern_db(tmp_path, wallet=None, trades=[("BTC/USDT", _day(-1), 15.0)])
    trades = db.get_trades(limit=5)

    assert len(trades) == 1
    assert trades[0]["profit"] == pytest.approx(15.0)
    assert trades[0]["pnl_pct"] == pytest.approx(1.5)


def test_closed_short_is_labelled_with_its_exit_side(tmp_path):
    """A short exits with a buy; labelling every closed trade SELL mislabels shorts."""
    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(_MODERN_TRADES_DDL)
    conn.execute(
        "INSERT INTO trades (id, pair, is_open, close_profit, close_profit_abs, realized_profit,"
        " is_short, open_rate, close_rate, fee_open, open_date, close_date, amount, stop_loss)"
        " VALUES (1, 'BTC/USDT', 0, 0.01, 10.0, 10.0, 1, 1.0, 1.0, 0.0, ?, ?, 1.0, 0.0)",
        (_day(-1), _day(-1)),
    )
    conn.commit()
    conn.close()

    db = FreqtradeDB(db_path=str(db_file))
    assert db.get_trades(limit=5)[0]["side"] == "BUY"


def test_open_short_is_reported_as_short(tmp_path):
    """`side` used to be the constant 'long', so every short position was mislabelled."""
    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(_MODERN_TRADES_DDL)
    conn.execute(
        "INSERT INTO trades (id, pair, is_open, close_profit, close_profit_abs, realized_profit,"
        " is_short, open_rate, close_rate, fee_open, open_date, close_date, amount, stop_loss)"
        " VALUES (1, 'BTC/USDT', 1, NULL, 0.0, 0.0, 1, 100.0, NULL, 0.0, ?, NULL, 2.0, 90.0)",
        (_day(-1),),
    )
    conn.commit()
    conn.close()

    db = FreqtradeDB(db_path=str(db_file))
    open_trades = db.get_open_trades()

    assert len(open_trades) == 1
    assert open_trades[0]["side"] == "short"
    # Freqtrade persists no live unrealized PnL for an open trade under either
    # schema, so the reader must not emit one at all.
    assert "unrealized_pnl" not in open_trades[0]


def test_modern_schema_correlations_are_computed(tmp_path):
    trades = [
        ("BTC/USDT", _day(-3), 12.0),
        ("BTC/USDT", _day(-2), -8.0),
        ("BTC/USDT", _day(-1), 5.0),
        ("ETH/USDT", _day(-3), 9.0),
        ("ETH/USDT", _day(-2), -6.0),
        ("ETH/USDT", _day(-1), 4.0),
    ]
    db = _make_modern_db(tmp_path, wallet=None, trades=trades)

    pairs = db.compute_correlations(days=30)

    assert len(pairs) == 1
    assert pairs[0]["symbol_a"] == "BTC/USDT"
    assert pairs[0]["symbol_b"] == "ETH/USDT"
    assert pairs[0]["correlation"] == pytest.approx(1.0)


def test_unrecognisable_schema_is_unavailable_instead_of_raising(tmp_path):
    """A trades table with no known PnL columns must read as unavailable, not crash."""
    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute(_UNRECOGNISABLE_TRADES_DDL)
    conn.execute(
        "INSERT INTO trades (id, pair, is_open, open_rate, close_rate, open_date, close_date, amount)"
        " VALUES (1, 'BTC/USDT', 0, 1.0, 1.0, ?, ?, 1.0)",
        (_day(-1), _day(-1)),
    )
    conn.commit()
    conn.close()

    db = FreqtradeDB(db_path=str(db_file))

    assert db.is_available() is False
    status = db.source_status()
    assert status["available"] is False
    assert "close_profit_abs" in status["detail"]
    assert db.get_trades() == []
    assert db.get_open_trades() == []
    assert db.get_equity_curve() == []
    assert db.compute_correlations() == []
    kpis = db.get_kpis()
    assert kpis["total_pnl"] == 0.0
    assert kpis["pnl_change_pct_known"] is False
    assert kpis["max_drawdown_known"] is False


# ── Sharpe annualisation and correlation aggregation ────────────────────────
#
# `get_kpis` treated every day that closed a trade as one day, so a strategy
# trading every other day annualised half the calendar and overstated its Sharpe.
# `compute_correlations` summed per-day *ratios*, which are not additive, and
# reported a pair with no variance as 0.0 ("uncorrelated") instead of leaving it out.


def _daily_returns(values: list[float]) -> list[float]:
    return [
        (values[i] - values[i - 1]) / values[i - 1]
        for i in range(1, len(values))
        if values[i - 1] > 0
    ]


def _annualised_sharpe(values: list[float]) -> float | None:
    returns = _daily_returns(values)
    if len(returns) < MIN_SHARPE_SAMPLES:
        return None
    std = statistics.stdev(returns)
    if std <= 0:
        return None
    return statistics.mean(returns) / std * math.sqrt(365.0)


def _calendar_equity(base: float, trades: list[tuple[str, float]]) -> list[float]:
    """End-of-day equity for every calendar day the trades span, flat days included."""
    by_date: dict[str, float] = {}
    running = base
    for date, pnl in sorted(trades):
        running += pnl
        by_date[date] = running

    first = datetime.strptime(min(by_date), "%Y-%m-%d").date()
    last = datetime.strptime(max(by_date), "%Y-%m-%d").date()
    values = [base]
    current = base
    day = first
    while day <= last:
        current = by_date.get(day.isoformat(), current)
        values.append(current)
        day += timedelta(days=1)
    return values


def _observation_equity(base: float, trades: list[tuple[str, float]]) -> list[float]:
    """Equity after each closed-trade day only — the series the old code annualised."""
    values = [base]
    running = base
    for _date, pnl in sorted(trades):
        running += pnl
        values.append(running)
    return values


def _pearson(a: list[float], b: list[float]) -> float | None:
    mean_a = sum(a) / len(a)
    mean_b = sum(b) / len(b)
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b))
    std_a = math.sqrt(sum((x - mean_a) ** 2 for x in a))
    std_b = math.sqrt(sum((y - mean_b) ** 2 for y in b))
    if std_a == 0 or std_b == 0:
        return None
    return max(-1.0, min(1.0, cov / (std_a * std_b)))


def _make_explicit_pnl_db(tmp_path, rows: list[tuple[str, str, float, float]]) -> FreqtradeDB:
    """Build a FreqtradeDB whose rows carry independent currency and ratio PnL.

    *rows* is a list of ``(pair, close_date, close_profit_abs, close_profit)``.
    """
    db_file = tmp_path / "tradesv3.sqlite"
    conn = sqlite3.connect(db_file)
    try:
        conn.execute(_MODERN_TRADES_DDL)
        for i, (pair, close_date, profit_abs, profit_ratio) in enumerate(rows):
            conn.execute(
                "INSERT INTO trades (id, pair, is_open, close_profit, close_profit_abs,"
                " realized_profit, is_short, open_rate, close_rate, fee_open, open_date,"
                " close_date, amount, stop_loss)"
                " VALUES (?, ?, 0, ?, ?, ?, 0, 1.0, 1.0, 0.0, ?, ?, 1.0, 0.0)",
                (i + 1, pair, profit_ratio, profit_abs, profit_abs, close_date, close_date),
            )
        conn.commit()
    finally:
        conn.close()
    return FreqtradeDB(db_path=str(db_file))


def test_sharpe_annualises_calendar_days_not_trade_observations(tmp_path):
    """A day without a closed trade is a real 0.0 return, not a missing day."""
    base = 10_000.0
    # One closed trade every other day: 40 observations spanning 79 calendar days.
    trades = [(_day(-(80 - 2 * i)), 120.0 if i % 2 else -90.0) for i in range(40)]
    db = _make_db(tmp_path, wallet=base, trades=trades)

    kpis = db.get_kpis()

    calendar_values = _calendar_equity(base, trades)
    assert len(_daily_returns(calendar_values)) == 79
    expected = _annualised_sharpe(calendar_values)
    observation_only = _annualised_sharpe(_observation_equity(base, trades))
    assert expected is not None and observation_only is not None

    assert kpis["sharpe_ratio"] == pytest.approx(round(expected, 3))
    assert kpis["sharpe_ratio"] != pytest.approx(round(observation_only, 3))


def test_sharpe_is_none_without_a_known_starting_wallet_even_with_many_trades(tmp_path):
    """Cumulative PnL is not an equity base, so no percentage return can be derived."""
    trades = [(_day(-(60 - i)), 200.0 if i % 2 else -150.0) for i in range(60)]
    db = _make_db(tmp_path, wallet=None, trades=trades)

    kpis = db.get_kpis()

    assert kpis["total_pnl"] == pytest.approx(sum(pnl for _d, pnl in trades))
    assert kpis["sharpe_ratio_known"] is False


def test_correlations_aggregate_currency_pnl_not_ratios(tmp_path):
    """Summing ratios of different stakes produces a correlation of nothing."""
    rows = [
        ("BTC/USDT", _day(-3), 0.0, 0.08),
        ("BTC/USDT", _day(-2), 50.0, 0.05),
        ("BTC/USDT", _day(-1), -20.0, -0.02),
        ("ETH/USDT", _day(-3), 10.0, 0.01),
        ("ETH/USDT", _day(-2), 30.0, 0.03),
        ("ETH/USDT", _day(-1), -5.0, -0.005),
    ]
    db = _make_explicit_pnl_db(tmp_path, rows)

    (pair,) = db.compute_correlations(days=30)

    currency = _pearson([0.0, 50.0, -20.0], [10.0, 30.0, -5.0])
    ratio = _pearson([0.08, 0.05, -0.02], [0.01, 0.03, -0.005])
    assert currency == pytest.approx(0.987, abs=0.001)
    assert ratio == pytest.approx(0.620, abs=0.001)

    assert pair["correlation"] == round(currency, 3)
    assert pair["correlation"] != round(ratio, 3)
    assert pair["alert_level"] == "red"


def test_pair_without_variance_is_not_reported_as_uncorrelated(tmp_path):
    rows = [
        ("BTC/USDT", _day(-3), 5.0, 0.005),
        ("BTC/USDT", _day(-2), 5.0, 0.005),
        ("BTC/USDT", _day(-1), 5.0, 0.005),
        ("ETH/USDT", _day(-3), 9.0, 0.009),
        ("ETH/USDT", _day(-2), -6.0, -0.006),
        ("ETH/USDT", _day(-1), 4.0, 0.004),
    ]
    db = _make_explicit_pnl_db(tmp_path, rows)

    assert db.compute_correlations(days=30) == []


def test_zero_variance_pair_is_skipped_without_hiding_other_pairs(tmp_path):
    rows = [
        ("BTC/USDT", _day(-3), 5.0, 0.005),
        ("BTC/USDT", _day(-2), 5.0, 0.005),
        ("BTC/USDT", _day(-1), 5.0, 0.005),
        ("ETH/USDT", _day(-3), 9.0, 0.009),
        ("ETH/USDT", _day(-2), -6.0, -0.006),
        ("ETH/USDT", _day(-1), 4.0, 0.004),
        ("SOL/USDT", _day(-3), 4.0, 0.004),
        ("SOL/USDT", _day(-2), -3.0, -0.003),
        ("SOL/USDT", _day(-1), 2.0, 0.002),
    ]
    db = _make_explicit_pnl_db(tmp_path, rows)

    pairs = db.compute_correlations(days=30)

    assert [(p["symbol_a"], p["symbol_b"]) for p in pairs] == [("ETH/USDT", "SOL/USDT")]
    assert pairs[0]["correlation"] == pytest.approx(1.0, abs=0.002)
