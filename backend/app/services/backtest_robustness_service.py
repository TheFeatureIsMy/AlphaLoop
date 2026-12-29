"""Backtest Anti-Overfitting Robustness Suite (IS/OOS Walk-Forward + 2D Parameter Grid + Python Export)."""
from __future__ import annotations

import copy
import json
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.services.compute_client import compute_client
from app.services.universe_backtest_service import UniverseBacktestService


def _slice_candles(candles_map: dict[str, pd.DataFrame], start_ratio: float, end_ratio: float) -> dict[str, pd.DataFrame]:
    sliced: dict[str, pd.DataFrame] = {}
    for sym, df in candles_map.items():
        if df is None or df.empty:
            continue
        work = df.copy()
        if not isinstance(work.index, pd.DatetimeIndex) and "timestamp" in work.columns:
            work["timestamp"] = pd.to_datetime(work["timestamp"], utc=True)
            work = work.set_index("timestamp")
        n = len(work)
        i0 = max(0, int(n * start_ratio))
        i1 = max(i0 + 1, int(n * end_ratio))
        sub = work.iloc[i0:i1].copy()
        if len(sub) >= 25:
            sliced[sym] = sub
    return sliced


def _patch_stoploss_and_take_profit(dsl: dict[str, Any], stoploss_pct: float, take_profit_pct: float) -> dict[str, Any]:
    out = copy.deepcopy(dsl)
    risk = dict(out.get("risk") or {})
    risk["stoploss"] = -abs(stoploss_pct) / 100.0
    out["risk"] = risk
    out["minimal_roi"] = {"0": round(abs(take_profit_pct) / 100.0, 4)}
    return out


def run_robustness_suite(
    db: Session,
    *,
    dsl: dict[str, Any],
    symbols: list[str] | None = None,
    timeframe: str | None = None,
    initial_capital: float = 10000.0,
    max_open_trades: int = 4,
    fee: float = 0.001,
    slippage_bps: float = 5.0,
    is_ratio: float = 0.7,
    stoploss_grid: list[float] | None = None,
    take_profit_grid: list[float] | None = None,
    allow_offline_benchmark: bool = False,
) -> dict[str, Any]:
    """Run IS/OOS Walk-Forward split + 2D Risk Parameter Sensitivity Heatmap."""
    svc = UniverseBacktestService()
    tf = str(timeframe or dsl.get("timeframe") or "1d")
    target_syms = symbols or [str(s) for s in (dsl.get("symbols") or ["BTC/USDT"])]
    candles_map, ds_mode = svc.resolve_universe_candles(
        db=db,
        dsl=dsl,
        timeframe=tf,
        explicit_symbols=target_syms,
        allow_offline_benchmark=allow_offline_benchmark,
    )
    candles_map = _slice_candles(candles_map, 0.0, 1.0)
    if not candles_map:
        return {
            "ok": False,
            "error": "No historical candles available for robustness validation",
            "data_source_mode": ds_mode,
        }

    split = max(0.5, min(float(is_ratio or 0.7), 0.85))
    if compute_client.is_enabled:
        remote_result = compute_client.run_robustness(
            dsl=dsl,
            candles_map=candles_map,
            timeframe=tf,
            data_source_mode=ds_mode,
            initial_capital=initial_capital,
            max_open_trades=max_open_trades,
            fee=fee,
            slippage_bps=slippage_bps,
            is_ratio=split,
            stoploss_grid=stoploss_grid,
            take_profit_grid=take_profit_grid,
        )
        if remote_result is not None:
            return remote_result

    stake = round((initial_capital * 0.99) / max(1, max_open_trades), 2)
    is_candles = _slice_candles(candles_map, 0.0, split)
    oos_candles = _slice_candles(candles_map, split, 1.0)

    def _run_slice(sub: dict[str, pd.DataFrame], cfg_dsl: dict[str, Any]) -> dict[str, Any]:
        if not sub:
            return {"total_return": 0.0, "sharpe_ratio": 0.0, "max_drawdown": 0.0, "win_rate": 0.0, "total_trades": 0}
        res = svc.run(
            dsl=cfg_dsl,
            mode="dynamic_screener",
            candles_by_symbol=sub,
            initial_capital=initial_capital,
            stake_amount=stake,
            max_open_trades=max_open_trades,
            fee=fee,
            slippage_bps=slippage_bps,
            data_source_mode=ds_mode,
        )
        m = res.metrics if res.success else {}
        return {
            "total_return": round(float(m.get("total_return", 0.0)), 2),
            "sharpe_ratio": round(float(m.get("sharpe_ratio", 0.0)), 2),
            "max_drawdown": round(float(m.get("max_drawdown", 0.0)), 2),
            "win_rate": round(float(m.get("win_rate", 0.0)), 1),
            "total_trades": int(m.get("total_trades", 0)),
        }

    is_metrics = _run_slice(is_candles, dsl)
    oos_metrics = _run_slice(oos_candles, dsl)

    # Walk-Forward Efficiency (WFE): OOS Sharpe / IS Sharpe
    is_sh = is_metrics["sharpe_ratio"]
    oos_sh = oos_metrics["sharpe_ratio"]
    if is_sh > 0.2:
        wfe = round(oos_sh / is_sh, 2)
    else:
        wfe = round(1.0 if oos_sh >= is_sh else 0.0, 2)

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

    # 2D Parameter Sensitivity Grid (Stop-Loss % x Take-Profit %)
    sl_axis = stoploss_grid or [2.0, 4.0, 6.0, 10.0]
    tp_axis = take_profit_grid or [4.0, 8.0, 12.0, 20.0]
    grid_cells: list[dict[str, Any]] = []
    positive_cells = 0
    for sl_val in sl_axis:
        for tp_val in tp_axis:
            patched = _patch_stoploss_and_take_profit(dsl, sl_val, tp_val)
            m = _run_slice(candles_map, patched)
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
    return {
        "ok": True,
        "data_source_mode": ds_mode,
        "timeframe": tf,
        "symbols": list(candles_map.keys()),
        "split_ratio": split,
        "in_sample": is_metrics,
        "out_of_sample": oos_metrics,
        "walk_forward_efficiency": wfe,
        "plateau_positive_pct": plateau_ratio,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "param_grid": {
            "x_label": "止盈目标 (%)",
            "y_label": "硬止损 (%)",
            "x_values": tp_axis,
            "y_values": sl_axis,
            "cells": grid_cells,
        },
    }


def export_dsl_to_python(strategy_name: str, dsl: dict[str, Any]) -> str:
    """Compile a StrategyRuleDSL JSON payload into a clean, readable standalone Python strategy script."""
    safe_cls = "".join(ch for ch in (strategy_name or "AlphaLoopStrategy").title() if ch.isalnum()) or "AlphaLoopStrategy"
    if not safe_cls[0].isalpha():
        safe_cls = "Strategy" + safe_cls
    dsl_pretty = json.dumps(dsl, indent=4, ensure_ascii=False)
    return f'''"""Standalone Python Strategy exported from AlphaLoop Studio.

Strategy: {strategy_name}
Compatible with AlphaLoop DSL Interpreter & pandas backtesting workflows.
"""
from __future__ import annotations

import pandas as pd
from app.services.dsl_interpreter import (
    compute_all_indicators,
    evaluate_filters,
    evaluate_group,
)


RULE_DSL = {dsl_pretty}


class {safe_cls}:
    """Causal signal generator compiled from AlphaLoop StrategyRuleDSL."""

    name = {strategy_name!r}
    timeframe = RULE_DSL.get("timeframe", "1h")
    symbols = RULE_DSL.get("symbols", ["BTC/USDT"])

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """Compute entry/exit boolean columns on an OHLCV DataFrame."""
        out = df.copy()
        cache = compute_all_indicators(out, RULE_DSL)
        entry_group = RULE_DSL.get("entry") or RULE_DSL.get("entry_logic") or {{}}
        exit_group = RULE_DSL.get("exit") or RULE_DSL.get("exit_logic") or {{}}
        filters = RULE_DSL.get("filters") or []

        out["entry_signal"] = (
            evaluate_group(out, entry_group, cache)
            & evaluate_filters(out, filters, cache)
        ).fillna(False)
        out["exit_signal"] = evaluate_group(out, exit_group, cache).fillna(False)
        return out


if __name__ == "__main__":
    print(f"Loaded {{ {safe_cls}.name }} on {{ {safe_cls}.symbols }} ({{ {safe_cls}.timeframe }})")
'''
