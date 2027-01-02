import json
import math
import os
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text
from app.config import settings
from typing import List,  Optional

# A Sharpe ratio over fewer daily returns than this is statistically meaningless.
MIN_SHARPE_SAMPLES = 30
# Crypto markets trade every day, so daily returns annualize on 365 periods.
SHARPE_ANNUALIZATION = 365.0

# Freqtrade renamed the persisted PnL columns (`profit` → `close_profit_abs`,
# `profit_ratio` → `close_profit`) and the compose file pins a floating `:stable`
# image, so a reader pinned to the old names raises "no such column" against a live
# database. Both spellings are accepted; the modern one wins when a table has both.
_PNL_CURRENCY_COLUMNS = ("close_profit_abs", "profit")
_PNL_RATIO_COLUMNS = ("close_profit", "profit_ratio")


def _daily_equity_values(base: float, points: List[dict]) -> Optional[List[float]]:
    """End-of-day equity for every calendar day spanned by *points*.

    ``points`` only carries days that closed a trade, so a day without one leaves equity
    flat and its return is a real 0.0. Treating each point as a day annualises a series
    of unevenly spaced observations as if they were consecutive days. Returns None when
    the span cannot be read.
    """
    try:
        first = datetime.strptime(str(points[0]["date"]), "%Y-%m-%d").date()
        last = datetime.strptime(str(points[-1]["date"]), "%Y-%m-%d").date()
    except (KeyError, TypeError, ValueError):
        return None
    if last < first:
        return None

    by_date = {str(p["date"]): float(p["value"]) for p in points}
    values = [float(base)]
    current = float(base)
    day = first
    while day <= last:
        current = by_date.get(day.isoformat(), current)
        values.append(current)
        day += timedelta(days=1)
    return values


class FreqtradeDB:
    """Read Freqtrade's SQLite database directly."""
    def __init__(self, db_path: Optional[str] = None):
        path = db_path or settings.freqtrade_db_path
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(__file__), "..", "..", path)
        self.db_path = os.path.normpath(path)
        self._engine = None
        self._columns: Optional[set[str]] = None
    @property
    def engine(self):
        if self._engine is None:
            if os.path.exists(self.db_path):
                self._engine = create_engine(f"sqlite:///{self.db_path}")
            else:
                return None
        return self._engine

    def _trade_columns(self) -> set[str]:
        """Column names of the ``trades`` table; empty when the table does not exist."""
        if self._columns is not None:
            return self._columns
        if self.engine is None:
            return set()
        with self.engine.connect() as conn:
            rows = conn.execute(text("PRAGMA table_info(trades)")).fetchall()
        cols = {str(row[1]) for row in rows}
        # Only a real table is cached: freqtrade may create it after we first look.
        if cols:
            self._columns = cols
        return cols

    def _pnl_columns(self) -> Optional[tuple[str, str]]:
        """``(currency, ratio)`` PnL column names, or ``None`` for an unknown schema."""
        cols = self._trade_columns()
        currency = next((c for c in _PNL_CURRENCY_COLUMNS if c in cols), None)
        ratio = next((c for c in _PNL_RATIO_COLUMNS if c in cols), None)
        if currency is None or ratio is None:
            return None
        return currency, ratio

    def is_available(self) -> bool:
        """True when the trades table exists and its PnL columns are recognisable.

        A table whose PnL columns belong to neither schema cannot be read without
        inventing numbers, so it is reported as unavailable instead of raising
        "no such column" out of every query.
        """
        try:
            cols = self._trade_columns()
        except Exception:
            return False
        return "is_open" in cols and self._pnl_columns() is not None

    def source_status(self, simulated: bool = False, detail: Optional[str] = None) -> dict:
        if simulated:
            return {
                "source": "simulated",
                "simulated": True,
                "available": False,
                "detail": detail or "Freqtrade trade database is unavailable; deterministic simulated data is shown.",
            }
        if self.is_available():
            return {
                "source": "freqtrade_db",
                "simulated": False,
                "available": True,
                "detail": None,
            }
        if detail is None:
            try:
                has_table = bool(self._trade_columns())
            except Exception:
                has_table = False
            detail = (
                "Freqtrade trade database has no recognisable PnL columns "
                "(expected close_profit_abs/close_profit or profit/profit_ratio)."
                if has_table
                else "Freqtrade trade database is unavailable or has no trades table."
            )
        return {
            "source": "unavailable",
            "simulated": False,
            "available": False,
            "detail": detail,
        }

    def _query(self, sql: str, params: Optional[dict] = None) -> List[dict]:
        if not self.is_available():
            return []
        with self.engine.connect() as conn:
            result = conn.execute(text(sql), params or {})
            columns = result.keys()
            return [dict(zip(columns, row)) for row in result.fetchall()]
    def get_trades(self, limit: int = 50) -> List[dict]:
        pnl = self._pnl_columns()
        if pnl is None:
            return []
        currency, ratio = pnl
        if "is_short" in self._trade_columns():
            # The exit of a short is a buy and its entry a sell; a constant
            # 'SELL'/'BUY' mislabels every short trade.
            side_sql = (
                "CASE WHEN is_open = 0 THEN (CASE WHEN is_short = 1 THEN 'BUY' ELSE 'SELL' END) "
                "ELSE (CASE WHEN is_short = 1 THEN 'SELL' ELSE 'BUY' END) END"
            )
        else:
            side_sql = "CASE WHEN is_open = 0 THEN 'SELL' ELSE 'BUY' END"
        sql = f"""
            SELECT id, pair as symbol, is_open,
                   CASE WHEN is_open = 0 THEN {currency} ELSE 0 END as profit,
                   CASE WHEN is_open = 0 THEN {ratio} * 100.0 ELSE 0 END as pnl_pct,
                   open_rate as price, close_rate as filled_price,
                   fee_open as fee, open_date as timestamp,
                   CASE WHEN is_open = 1 THEN 'open' ELSE 'filled' END as status,
                   {side_sql} as side,
                   amount as quantity, 'market' as order_type,
                   0 as slippage, 1 as strategy_id
            FROM trades ORDER BY open_date DESC LIMIT :limit
        """
        return self._query(sql, {"limit": limit})
    def get_open_trades(self) -> List[dict]:
        """Open trades as the database knows them.

        Freqtrade persists no live unrealized PnL for an open trade under either
        schema, so this reader never emits one; a caller that needs it must read
        ``/status``.
        """
        if "is_short" in self._trade_columns():
            side_sql = "CASE WHEN is_short = 1 THEN 'short' ELSE 'long' END"
        else:
            side_sql = "'long'"
        sql = f"""
            SELECT id, pair as symbol, open_rate as avg_price,
                   amount as quantity, stop_loss as stop_loss_price,
                   {side_sql} as side, 'open' as status,
                   open_date as opened_at, 1 as strategy_id, 1 as user_id
            FROM trades WHERE is_open = 1
        """
        return self._query(sql)
    def _starting_wallet(self) -> Optional[float]:
        """Read Freqtrade's real starting wallet (``dry_run_wallet``) from its config.

        Returns ``None`` when the config is missing/unreadable, so callers can
        report an unknown base instead of a fabricated $10,000.
        """
        cfg_path = os.path.join(os.path.dirname(self.db_path), "config.json")
        try:
            with open(cfg_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
        except Exception:
            return None
        try:
            wallet = float(cfg.get("dry_run_wallet") or 0)
        except (TypeError, ValueError):
            return None
        return wallet if wallet > 0 else None

    def _equity_points(self, start: Optional[str] = None) -> tuple[List[dict], Optional[float]]:
        """Build the equity curve from real closed-trade PnL on top of the real wallet.

        Returns ``(points, base)`` where *base* is the starting wallet actually used
        (``None`` when unknown).  Drawdown is emitted as a **positive magnitude**,
        matching ``portfolio_journal_service._drawdown_pct_series``.
        """
        pnl = self._pnl_columns()
        if pnl is None:
            return [], None
        currency, _ratio = pnl
        if start:
            sql = f"""
                SELECT DATE(close_date) as date,
                       SUM({currency}) as daily_pnl
                FROM trades
                WHERE is_open = 0 AND close_date >= :start
                GROUP BY DATE(close_date)
                ORDER BY date
            """
            rows = self._query(sql, {"start": start})
        else:
            sql = f"""
                SELECT DATE(close_date) as date,
                       SUM({currency}) as daily_pnl
                FROM trades
                WHERE is_open = 0
                GROUP BY DATE(close_date)
                ORDER BY date
            """
            rows = self._query(sql)

        base = self._starting_wallet()
        # Without a known wallet the series is cumulative PnL only; drawdown cannot be
        # expressed as a percentage of a non-positive peak, so it stays 0.0.
        cumulative = peak = float(base or 0.0)
        result: List[dict] = []
        for row in rows:
            cumulative += float(row["daily_pnl"] or 0)
            if cumulative > peak:
                peak = cumulative
            drawdown = ((peak - cumulative) / peak * 100) if peak > 0 and cumulative < peak else 0
            result.append({
                "date": row["date"],
                "value": round(cumulative, 2),
                "drawdown": round(drawdown, 2),
            })
        return result, base

    def get_kpis(self) -> dict:
        pnl = self._pnl_columns()
        if pnl is None:
            # Same payload an unreadable database produces; source_status() says why.
            return {
                "total_pnl": 0.0,
                "pnl_change_pct": 0.0,
                "pnl_change_pct_known": False,
                "sharpe_ratio": 0.0,
                "sharpe_ratio_known": False,
                "max_drawdown": 0.0,
                "max_drawdown_known": False,
                "win_rate": 0.0,
                "active_strategies": 0,
                "todays_trades": 0,
                "open_positions": 0,
            }
        currency, _ratio = pnl
        total = self._query("SELECT COUNT(*) as cnt FROM trades WHERE is_open = 0")
        wins = self._query(f"SELECT COUNT(*) as cnt FROM trades WHERE is_open = 0 AND {currency} > 0")
        total_pnl = self._query(f"SELECT COALESCE(SUM({currency}), 0) as val FROM trades WHERE is_open = 0")
        active = self._query("SELECT COUNT(*) as cnt FROM trades WHERE is_open = 1")
        today = self._query(
            "SELECT COUNT(*) as cnt FROM trades WHERE open_date >= :today",
            {"today": datetime.now(timezone.utc).strftime("%Y-%m-%d")},
        )
        total_count = total[0]["cnt"] if total else 0
        win_count = wins[0]["cnt"] if wins else 0
        total_pnl_val = float(total_pnl[0]["val"] if total_pnl else 0)

        points, base = self._equity_points(None)
        if base and base > 0:
            pnl_change_pct = round(total_pnl_val / base * 100.0, 2)
            max_drawdown = round(max((p["drawdown"] for p in points), default=0.0), 2)
            pnl_change_pct_known = max_drawdown_known = True
        else:
            # No real starting wallet → these percentages are undefined. The numbers stay
            # 0.0 for decoder compatibility and the `*_known` flags carry the truth.
            pnl_change_pct = max_drawdown = 0.0
            pnl_change_pct_known = max_drawdown_known = False

        sharpe_ratio = 0.0
        sharpe_ratio_known = False
        # A percentage return needs a known, positive equity base; cumulative PnL is not one.
        daily_values = (
            _daily_equity_values(float(base), points)
            if base is not None and base > 0 and points
            else None
        )
        if daily_values:
            returns = [
                (daily_values[i] - daily_values[i - 1]) / daily_values[i - 1]
                for i in range(1, len(daily_values))
                if daily_values[i - 1] > 0
            ]
            if len(returns) >= MIN_SHARPE_SAMPLES:
                mean = sum(returns) / len(returns)
                variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
                std = math.sqrt(variance)
                if std > 0:
                    sharpe_ratio = round(mean / std * math.sqrt(SHARPE_ANNUALIZATION), 3)
                    sharpe_ratio_known = True

        return {
            "total_pnl": round(total_pnl_val, 2),
            "pnl_change_pct": pnl_change_pct,
            "pnl_change_pct_known": pnl_change_pct_known,
            "sharpe_ratio": sharpe_ratio,
            "sharpe_ratio_known": sharpe_ratio_known,
            "max_drawdown": max_drawdown,
            "max_drawdown_known": max_drawdown_known,
            "win_rate": round((win_count / total_count * 100) if total_count > 0 else 0, 1),
            "active_strategies": active[0]["cnt"] if active else 0,
            "todays_trades": today[0]["cnt"] if today else 0,
            "open_positions": active[0]["cnt"] if active else 0,
        }
    def get_equity_curve(self, days: int = 90) -> List[dict]:
        start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        points, _base = self._equity_points(start)
        return points

    def compute_correlations(self, days: int = 30) -> List[dict]:
        pnl = self._pnl_columns()
        if pnl is None:
            return []
        currency, _ratio = pnl
        start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        # Per-day PnL is summed, and only the currency column is additive: two trades
        # worth +1% and -1% of different stakes do not net to 0% of anything.
        sql = f"""
            SELECT pair as symbol, DATE(close_date) as date, {currency} as pnl
            FROM trades
            WHERE is_open = 0 AND close_date >= :start
            ORDER BY pair, date
        """
        rows = self._query(sql, {"start": start})
        if not rows:
            return []
        by_pair: dict[str, list[tuple[str, float]]] = {}
        for r in rows:
            sym = r["symbol"]
            if sym not in by_pair:
                by_pair[sym] = []
            by_pair[sym].append((r["date"], float(r["pnl"] or 0)))
        pairs = list(by_pair.keys())
        if len(pairs) < 2:
            return []
        results = []
        from collections import defaultdict
        daily_returns: dict[str, dict[str, float]] = defaultdict(dict)
        for sym, trades in by_pair.items():
            for date, pnl in trades:
                daily_returns[sym][date] = daily_returns[sym].get(date, 0) + pnl
        import math
        for i in range(len(pairs)):
            for j in range(i + 1, len(pairs)):
                a, b = pairs[i], pairs[j]
                common_dates = sorted(set(daily_returns[a].keys()) & set(daily_returns[b].keys()))
                if len(common_dates) < 2:
                    continue
                ra = [daily_returns[a][d] for d in common_dates]
                rb = [daily_returns[b][d] for d in common_dates]
                mean_a = sum(ra) / len(ra)
                mean_b = sum(rb) / len(rb)
                cov = sum((ra[k] - mean_a) * (rb[k] - mean_b) for k in range(len(ra)))
                std_a = math.sqrt(sum((x - mean_a) ** 2 for x in ra))
                std_b = math.sqrt(sum((x - mean_b) ** 2 for x in rb))
                if std_a == 0 or std_b == 0:
                    # A series with no variance has no defined correlation; reporting 0.0
                    # would claim "uncorrelated" for something unmeasurable.
                    continue
                corr = cov / (std_a * std_b)
                corr = max(-1.0, min(1.0, corr))
                level = "red" if abs(corr) > 0.85 else ("yellow" if abs(corr) > 0.7 else "normal")
                results.append({
                    "symbol_a": a,
                    "symbol_b": b,
                    "correlation": round(corr, 3),
                    "window_days": days,
                    "alert_level": level,
                })
        return results

freqtrade_db = FreqtradeDB()
