"""Self-contained Backtest Robustness Runner (IS/OOS Walk-Forward + 2D Grid + Monte Carlo)."""
from __future__ import annotations

import copy
import math
import time
from typing import Any

import numpy as np
import pandas as pd


def _bars_to_df(bars: list[dict[str, Any]]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame()
    df = pd.DataFrame(bars)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df.get(col, 0.0), errors="coerce")
    ts = pd.to_numeric(df["timestamp"], errors="coerce")
    if ts.notna().any():
        unit = "ms" if float(ts.dropna().iloc[0]) > 1e11 else "s"
        df["timestamp"] = pd.to_datetime(ts, unit=unit, utc=True)
    else:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)
    return df.dropna(subset=["timestamp", "close"]).set_index("timestamp").sort_index()


def _compute_indicator(df: pd.DataFrame, spec: dict[str, Any]) -> pd.Series:
    ind_type = str(spec.get("type") or spec.get("indicator") or "").lower()
    params = spec.get("params") or {}
    period = int(params.get("period") or params.get("window") or spec.get("period") or 14)
    close = df["close"].astype(float)
    vol = df["volume"].astype(float)

    if ind_type == "ema":
        return close.ewm(span=max(1, period), adjust=False).mean()
    if ind_type == "sma":
        return close.rolling(max(1, period)).mean()
    if ind_type == "rsi":
        delta = close.diff()
        gain = delta.where(delta > 0, 0.0).rolling(max(1, period)).mean()
        loss = (-delta.where(delta < 0, 0.0)).rolling(max(1, period)).mean()
        rs = gain / loss.replace(0, np.nan)
        return (100.0 - 100.0 / (1.0 + rs)).fillna(50.0)
    if ind_type == "macd":
        fast = int(params.get("fast", 12))
        slow = int(params.get("slow", 26))
        return close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    if ind_type == "volume_sma":
        return vol.rolling(max(1, period)).mean()
    if ind_type == "pct_change":
        return close.pct_change(max(1, period)) * 100.0
    if ind_type == "atr":
        high = df["high"].astype(float)
        low = df["low"].astype(float)
        tr = pd.concat(
            [(high - low), (high - close.shift(1)).abs(), (low - close.shift(1)).abs()],
            axis=1,
        ).max(axis=1)
        return tr.rolling(max(1, period)).mean()
    return close


def _build_indicator_cache(df: pd.DataFrame, dsl: dict[str, Any]) -> dict[str, pd.Series]:
    cache: dict[str, pd.Series] = {
        "close": df["close"].astype(float),
        "open": df["open"].astype(float),
        "high": df["high"].astype(float),
        "low": df["low"].astype(float),
        "volume": df["volume"].astype(float),
    }
    raw_inds = dsl.get("indicators") or []
    if isinstance(raw_inds, dict):
        for key, spec in raw_inds.items():
            if isinstance(spec, dict):
                cache[key] = _compute_indicator(df, spec)
    elif isinstance(raw_inds, list):
        for spec in raw_inds:
            if isinstance(spec, dict):
                name = str(spec.get("name") or spec.get("id") or spec.get("type") or "")
                if name:
                    cache[name] = _compute_indicator(df, spec)
    return cache


def _resolve_operand(val: Any, cache: dict[str, pd.Series], index: pd.Index) -> pd.Series:
    if isinstance(val, (int, float)):
        return pd.Series(float(val), index=index)
    if isinstance(val, str):
        if val in cache:
            return cache[val]
        try:
            return pd.Series(float(val), index=index)
        except ValueError:
            pass
    return pd.Series(np.nan, index=index)


def _eval_condition(cond: dict[str, Any], cache: dict[str, pd.Series], index: pd.Index) -> pd.Series:
    if "conditions" in cond or "rules" in cond:
        return _eval_group(cond, cache, index)
    left = _resolve_operand(cond.get("left") or cond.get("indicator") or cond.get("field"), cache, index)
    right = _resolve_operand(cond.get("right") if "right" in cond else cond.get("value"), cache, index)
    op = str(cond.get("op") or cond.get("operator") or ">").lower()
    if op in (">", "gt"):
        return (left > right).fillna(False)
    if op in (">=", "gte"):
        return (left >= right).fillna(False)
    if op in ("<", "lt"):
        return (left < right).fillna(False)
    if op in ("<=", "lte"):
        return (left <= right).fillna(False)
    if op in ("==", "eq"):
        return (left == right).fillna(False)
    if op in ("crosses_above", "cross_above"):
        return ((left > right) & (left.shift(1) <= right.shift(1))).fillna(False)
    if op in ("crosses_below", "cross_below"):
        return ((left < right) & (left.shift(1) >= right.shift(1))).fillna(False)
    return pd.Series(False, index=index)


def _eval_group(group: Any, cache: dict[str, pd.Series], index: pd.Index) -> pd.Series:
    if not group or not isinstance(group, dict):
        return pd.Series(False, index=index)
    items = group.get("conditions") or group.get("rules") or []
    if not items:
        return pd.Series(False, index=index)
    logic = str(group.get("logic") or group.get("operator") or "AND").upper()
    series_list = [_eval_condition(item, cache, index) for item in items if isinstance(item, dict)]
    if not series_list:
        return pd.Series(False, index=index)
    acc = series_list[0].copy()
    for s in series_list[1:]:
        acc = (acc | s) if logic == "OR" else (acc & s)
    return acc.fillna(False)


def _simulate_slice(
    candles_map: dict[str, pd.DataFrame],
    dsl: dict[str, Any],
    *,
    initial_capital: float,
    max_open_trades: int,
    fee: float,
    slippage_bps: float,
) -> tuple[dict[str, Any], list[float]]:
    if not candles_map:
        return (
            {"total_return": 0.0, "sharpe_ratio": 0.0, "max_drawdown": 0.0, "win_rate": 0.0, "total_trades": 0},
            [],
        )

    risk = dsl.get("risk") or {}
    stoploss = float(risk.get("stoploss", -0.05))
    if stoploss > 0:
        stoploss = -stoploss
    roi_map = dsl.get("minimal_roi") or {"0": 0.10}
    take_profit = float(roi_map.get("0", 0.10)) if isinstance(roi_map, dict) else 0.10

    entry_group = dsl.get("entry") or dsl.get("entry_logic") or {}
    exit_group = dsl.get("exit") or dsl.get("exit_logic") or {}

    signals_by_sym: dict[str, tuple[pd.DataFrame, pd.Series, pd.Series]] = {}
    all_ts: set[pd.Timestamp] = set()
    for sym, df in candles_map.items():
        if len(df) < 10:
            continue
        cache = _build_indicator_cache(df, dsl)
        entry_sig = _eval_group(entry_group, cache, df.index)
        exit_sig = _eval_group(exit_group, cache, df.index)
        # Fallback momentum crossover if DSL uses custom expression not covered above
        if not entry_sig.any() and not entry_group:
            fast = df["close"].ewm(span=9, adjust=False).mean()
            slow = df["close"].ewm(span=21, adjust=False).mean()
            entry_sig = ((fast > slow) & (fast.shift(1) <= slow.shift(1))).fillna(False)
            exit_sig = ((fast < slow) & (fast.shift(1) >= slow.shift(1))).fillna(False)
        signals_by_sym[sym] = (df, entry_sig, exit_sig)
        all_ts.update(df.index)

    timeline = sorted(all_ts)
    if not timeline:
        return (
            {"total_return": 0.0, "sharpe_ratio": 0.0, "max_drawdown": 0.0, "win_rate": 0.0, "total_trades": 0},
            [],
        )

    slip = slippage_bps / 10000.0
    cash = float(initial_capital)
    positions: dict[str, dict[str, float]] = {}
    trade_returns: list[float] = []
    equity_curve: list[float] = []

    for ts in timeline:
        # 1. Check exits on open positions
        for sym in list(positions.keys()):
            df, _, exit_sig = signals_by_sym[sym]
            if ts not in df.index:
                continue
            row = df.loc[ts]
            close_p = float(row["close"])
            low_p = float(row["low"])
            high_p = float(row["high"])
            pos = positions[sym]
            entry_p = pos["entry_price"]

            exit_price: float | None = None
            if low_p <= entry_p * (1.0 + stoploss):
                exit_price = entry_p * (1.0 + stoploss) * (1.0 - slip)
            elif high_p >= entry_p * (1.0 + take_profit):
                exit_price = entry_p * (1.0 + take_profit) * (1.0 - slip)
            elif bool(exit_sig.loc[ts]):
                exit_price = close_p * (1.0 - slip)

            if exit_price is not None:
                proceeds = pos["qty"] * exit_price * (1.0 - fee)
                cost = pos["stake"]
                trade_ret = (proceeds - cost) / max(cost, 1e-9)
                trade_returns.append(trade_ret)
                cash += proceeds
                del positions[sym]

        # 2. Check new entries
        if len(positions) < max_open_trades:
            for sym, (df, entry_sig, _) in signals_by_sym.items():
                if len(positions) >= max_open_trades:
                    break
                if sym in positions or ts not in df.index:
                    continue
                if bool(entry_sig.loc[ts]):
                    slots_left = max(1, max_open_trades - len(positions))
                    stake = min(cash * 0.99, (cash * 0.99) / slots_left)
                    if stake <= 1.0:
                        continue
                    fill_p = float(df.loc[ts]["close"]) * (1.0 + slip)
                    qty = (stake * (1.0 - fee)) / max(fill_p, 1e-9)
                    cash -= stake
                    positions[sym] = {"entry_price": fill_p, "qty": qty, "stake": stake}

        # 3. Mark-to-market equity
        mtm = cash
        for sym, pos in positions.items():
            df = signals_by_sym[sym][0]
            if ts in df.index:
                mtm += pos["qty"] * float(df.loc[ts]["close"])
            else:
                mtm += pos["stake"]
        equity_curve.append(mtm)

    # Close remaining open positions at final bar
    for sym, pos in list(positions.items()):
        df = signals_by_sym[sym][0]
        last_p = float(df["close"].iloc[-1]) * (1.0 - slip)
        proceeds = pos["qty"] * last_p * (1.0 - fee)
        trade_returns.append((proceeds - pos["stake"]) / max(pos["stake"], 1e-9))
        cash += proceeds
        del positions[sym]

    eq = np.asarray(equity_curve, dtype=float)
    total_ret = ((eq[-1] / initial_capital) - 1.0) * 100.0 if len(eq) else 0.0
    peaks = np.maximum.accumulate(eq) if len(eq) else np.array([initial_capital])
    dd = ((eq - peaks) / np.where(peaks > 0, peaks, 1.0)) * 100.0 if len(eq) else np.array([0.0])
    max_dd = abs(float(dd.min())) if len(dd) else 0.0

    rets = np.diff(eq) / np.where(eq[:-1] > 0, eq[:-1], 1.0) if len(eq) > 1 else np.array([])
    sharpe = (
        float(rets.mean() / rets.std() * math.sqrt(365.0))
        if len(rets) > 1 and float(rets.std()) > 1e-12
        else 0.0
    )
    wins = sum(1 for r in trade_returns if r > 0)
    win_rate = (wins / len(trade_returns) * 100.0) if trade_returns else 0.0

    return (
        {
            "total_return": round(total_ret, 2),
            "sharpe_ratio": round(sharpe, 2),
            "max_drawdown": round(max_dd, 2),
            "win_rate": round(win_rate, 1),
            "total_trades": len(trade_returns),
        },
        trade_returns,
    )


def _monte_carlo_bootstrap(trade_returns: list[float], n_runs: int) -> dict[str, Any] | None:
    if n_runs <= 0 or len(trade_returns) < 3:
        return None
    rng = np.random.default_rng(42)
    arr = np.asarray(trade_returns, dtype=float)
    n_trades = len(arr)
    samples = rng.choice(arr, size=(n_runs, n_trades), replace=True)
    curves = np.cumprod(1.0 + samples, axis=1)
    final_rets = (curves[:, -1] - 1.0) * 100.0
    peaks = np.maximum.accumulate(curves, axis=1)
    max_dds = np.abs(((curves - peaks) / np.where(peaks > 0, peaks, 1.0)).min(axis=1)) * 100.0
    return {
        "runs": n_runs,
        "trade_count": n_trades,
        "return_p5_pct": round(float(np.percentile(final_rets, 5)), 2),
        "return_p50_pct": round(float(np.percentile(final_rets, 50)), 2),
        "return_p95_pct": round(float(np.percentile(final_rets, 95)), 2),
        "max_drawdown_p95_pct": round(float(np.percentile(max_dds, 95)), 2),
        "prob_positive_pct": round(float((final_rets > 0).mean() * 100.0), 1),
    }


def _slice_map(candles_map: dict[str, pd.DataFrame], start_r: float, end_r: float) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for sym, df in candles_map.items():
        n = len(df)
        i0 = max(0, int(n * start_r))
        i1 = max(i0 + 1, int(n * end_r))
        sub = df.iloc[i0:i1].copy()
        if len(sub) >= 25:
            out[sym] = sub
    return out


def _patch_risk(dsl: dict[str, Any], sl_pct: float, tp_pct: float) -> dict[str, Any]:
    patched = copy.deepcopy(dsl)
    risk = dict(patched.get("risk") or {})
    risk["stoploss"] = -abs(sl_pct) / 100.0
    patched["risk"] = risk
    patched["minimal_roi"] = {"0": round(abs(tp_pct) / 100.0, 4)}
    return patched


def compute_robustness_suite(
    *,
    dsl: dict[str, Any],
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    timeframe: str = "1d",
    data_source_mode: str = "exchange_live",
    initial_capital: float = 10000.0,
    max_open_trades: int = 4,
    fee: float = 0.001,
    slippage_bps: float = 5.0,
    is_ratio: float = 0.7,
    stoploss_grid: list[float] | None = None,
    take_profit_grid: list[float] | None = None,
    monte_carlo_runs: int = 200,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    candles_map: dict[str, pd.DataFrame] = {}
    for sym, bars in candles_by_symbol.items():
        df = _bars_to_df(bars)
        if len(df) >= 25:
            candles_map[sym] = df

    if not candles_map:
        return {
            "ok": False,
            "error": "No historical candles available for robustness validation",
            "data_source_mode": data_source_mode,
            "compute_backend": "cloud_run",
        }

    split = max(0.5, min(float(is_ratio or 0.7), 0.85))
    is_candles = _slice_map(candles_map, 0.0, split)
    oos_candles = _slice_map(candles_map, split, 1.0)

    is_metrics, _ = _simulate_slice(
        is_candles, dsl,
        initial_capital=initial_capital, max_open_trades=max_open_trades,
        fee=fee, slippage_bps=slippage_bps,
    )
    oos_metrics, _ = _simulate_slice(
        oos_candles, dsl,
        initial_capital=initial_capital, max_open_trades=max_open_trades,
        fee=fee, slippage_bps=slippage_bps,
    )
    _, full_trade_returns = _simulate_slice(
        candles_map, dsl,
        initial_capital=initial_capital, max_open_trades=max_open_trades,
        fee=fee, slippage_bps=slippage_bps,
    )

    is_sh = is_metrics["sharpe_ratio"]
    oos_sh = oos_metrics["sharpe_ratio"]
    wfe = round(oos_sh / is_sh, 2) if is_sh > 0.2 else round(1.0 if oos_sh >= is_sh else 0.0, 2)

    if oos_metrics["total_trades"] < 2:
        verdict = "INSUFFICIENT_OOS_TRADES"
        verdict_label = "样本外交易笔数偏少，建议拉长回测区间"
    elif oos_sh >= 0.5 and wfe >= 0.5 and oos_metrics["total_return"] > 0:
        verdict = "ROBUST"
        verdict_label = "通过样本外稳健性检验（无明显过拟合）"
    elif oos_metrics["total_return"] > 0 or wfe >= 0.3:
        verdict = "CAUTION"
        verdict_label = "样本外存在一定衰减，建议小仓位模拟验证"
    else:
        verdict = "OVERFIT_RISK"
        verdict_label = "高过拟合风险：样本外表现转负，不建议直接实盘"

    sl_axis = stoploss_grid or [2.0, 4.0, 6.0, 10.0]
    tp_axis = take_profit_grid or [4.0, 8.0, 12.0, 20.0]
    grid_cells: list[dict[str, Any]] = []
    positive_cells = 0
    for sl_val in sl_axis:
        for tp_val in tp_axis:
            m, _ = _simulate_slice(
                candles_map,
                _patch_risk(dsl, sl_val, tp_val),
                initial_capital=initial_capital,
                max_open_trades=max_open_trades,
                fee=fee,
                slippage_bps=slippage_bps,
            )
            if m["total_return"] > 0:
                positive_cells += 1
            grid_cells.append(
                {
                    "stoploss_pct": sl_val,
                    "take_profit_pct": tp_val,
                    "total_return": m["total_return"],
                    "sharpe_ratio": m["sharpe_ratio"],
                    "max_drawdown": m["max_drawdown"],
                    "total_trades": m["total_trades"],
                }
            )

    plateau_ratio = round(positive_cells / max(1, len(grid_cells)) * 100.0, 1)
    mc = _monte_carlo_bootstrap(full_trade_returns, monte_carlo_runs)

    return {
        "ok": True,
        "compute_backend": "cloud_run",
        "compute_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "data_source_mode": data_source_mode,
        "timeframe": timeframe,
        "symbols": list(candles_map.keys()),
        "split_ratio": split,
        "in_sample": is_metrics,
        "out_of_sample": oos_metrics,
        "walk_forward_efficiency": wfe,
        "plateau_positive_pct": plateau_ratio,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "monte_carlo": mc,
        "param_grid": {
            "x_label": "止盈目标 (%)",
            "y_label": "硬止损 (%)",
            "x_values": tp_axis,
            "y_values": sl_axis,
            "cells": grid_cells,
        },
    }
