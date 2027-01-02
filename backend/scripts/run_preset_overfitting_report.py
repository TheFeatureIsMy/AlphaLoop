#!/usr/bin/env python3
"""Evaluate all strategy presets in ``strategy_presets.py`` through the 5-pillar Overfitting Gate.

Usage:
    cd backend
    .venv/bin/python scripts/run_preset_overfitting_report.py
    .venv/bin/python scripts/run_preset_overfitting_report.py --live
    .venv/bin/python scripts/run_preset_overfitting_report.py --output ../docs/superpowers/specs/2027-01-02-preset-overfitting-gate-report.md
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.backtest_robustness_service import run_robustness_suite
from app.services.strategy_presets import (
    A_SHARE_STRATEGY_PRESETS,
    CRYPTO_CORE_SATELLITE_PRESETS,
)
from app.services.universe_backtest_service import generate_synthetic_universe_ohlcv


def _fmt(val: Any, suffix: str = "", digits: int = 2) -> str:
    if val is None:
        return "—"
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return f"{val:.{digits}f}{suffix}"
    return str(val)


def _preset_symbols(dsl: dict[str, Any]) -> list[str]:
    syms = dsl.get("symbols")
    if isinstance(syms, list) and syms and "__ALL__" not in syms:
        return [str(s) for s in syms][:8]
    univ = dsl.get("universe") if isinstance(dsl.get("universe"), dict) else {}
    mkt = str(univ.get("market_id") or "crypto").lower()
    if mkt == "a_share":
        return ["600519.SH", "000858.SZ", "300750.SZ", "601318.SH", "600036.SH"]
    return ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT", "DOGE/USDT"]


def evaluate_all_presets(*, live: bool = False, bars: int = 600, seed: int = 42) -> list[dict[str, Any]]:
    presets = [
        *[("crypto", p) for p in CRYPTO_CORE_SATELLITE_PRESETS],
        *[("a_share", p) for p in A_SHARE_STRATEGY_PRESETS],
    ]
    rows: list[dict[str, Any]] = []
    for market, preset in presets:
        dsl = preset["dsl"]
        tf = str(dsl.get("timeframe") or "1d")
        syms = _preset_symbols(dsl)

        if live:
            res = run_robustness_suite(
                None,
                dsl=dsl,
                symbols=syms,
                timeframe=tf,
                allow_offline_benchmark=False,
                wf_folds=4,
                monte_carlo_runs=500,
                cscv_subsets=8,
                candles_limit=bars,
            )
        else:
            candles = generate_synthetic_universe_ohlcv(
                syms,
                bars=bars,
                timeframe=tf,
                seed=seed,
            )
            res = run_robustness_suite(
                None,
                dsl=dsl,
                symbols=syms,
                timeframe=tf,
                wf_folds=4,
                monte_carlo_runs=500,
                cscv_subsets=8,
                preloaded_candles=candles,
                preloaded_data_source_mode="offline_benchmark",
            )

        rows.append({
            "market": market,
            "key": preset["key"],
            "name": preset["name"],
            "timeframe": tf,
            "result": res,
        })
    return rows


def render_markdown(rows: list[dict[str, Any]], *, live: bool, bars: int, seed: int) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    passed_cnt = sum(1 for r in rows if (r["result"].get("overfitting_gate") or {}).get("passed"))
    failed_cnt = sum(
        1 for r in rows if (r["result"].get("overfitting_gate") or {}).get("status") == "FAILED"
    )
    insuff_cnt = len(rows) - passed_cnt - failed_cnt

    lines: list[str] = [
        "# Strategy Presets Overfitting Gate Benchmark Report",
        "",
        f"> Generated: {now} · Mode: `{'live_market' if live else f'offline_benchmark (bars={bars}, seed={seed})'}`",
        f"> Summary: **{len(rows)} presets evaluated** — `{passed_cnt}` PASSED, `{failed_cnt}` FAILED (blocked on measured metrics), `{insuff_cnt}` INSUFFICIENT_DATA (fail-closed blocked).",
        "",
        "## Results Matrix",
        "",
        "| Preset | Market | TF | Trades | Full SR | WF OOS SR | WF WFE | MC P(>0) | MC P95 DD | DSR (N) | PBO | Plateau | Gate | Blocking Reasons |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]

    for row in rows:
        res = row["result"]
        if not res.get("ok"):
            lines.append(
                f"| `{row['key']}` | {row['market']} | {row['timeframe']} | — | — | — | — | — | — | — | — | — | ERROR | `{res.get('error')}` |"
            )
            continue

        full = res.get("full_sample") or {}
        wf = res.get("rolling_walk_forward") or {}
        mc = res.get("monte_carlo") or {}
        dsr = res.get("deflated_sharpe") or {}
        pbo = res.get("pbo") or {}
        gate = res.get("overfitting_gate") or {}

        dsr_cell = (
            f"{dsr['dsr']:.3f} ({dsr.get('n_trials', '?')})"
            if dsr.get("available") and dsr.get("dsr") is not None
            else "—"
        )
        pbo_cell = f"{pbo['pbo_pct']:.1f}%" if pbo.get("available") and pbo.get("pbo_pct") is not None else "—"
        reasons = ", ".join(gate.get("blocking_reasons") or []) or "none"

        lines.append(
            f"| `{row['key']}` | {row['market']} | {row['timeframe']} "
            f"| {full.get('total_trades', '—')} "
            f"| {_fmt(full.get('sharpe_ratio'))} "
            f"| {_fmt(wf.get('mean_oos_sharpe'))} "
            f"| {_fmt(wf.get('mean_wfe'))} "
            f"| {_fmt(mc.get('prob_positive_pct'), '%', 1)} "
            f"| {_fmt(mc.get('max_drawdown_p95_pct'), '%', 1)} "
            f"| {dsr_cell} "
            f"| {pbo_cell} "
            f"| {_fmt(res.get('plateau_positive_pct'), '%', 1)} "
            f"| **{gate.get('status', 'UNKNOWN')}** "
            f"| `{reasons}` |"
        )

    lines.extend([
        "",
        "## Acceptance Check",
        "",
        f"- Total presets audited: **{len(rows)}** (all 9 crypto + 3 A-share presets in `strategy_presets.py`).",
        f"- Presets blocked by hard gate: **{len(rows) - passed_cnt}/{len(rows)}** (`{failed_cnt}` metric failures + `{insuff_cnt}` fail-closed insufficient-data).",
        "- Every preset evaluated with the exact same fail-closed 5-pillar policy enforced by `StrategyPromotionService` (`PAPER_RUNNING -> PAPER_PASSED`), `LiveSmallService`, and live managed deployments.",
        "- Note: offline benchmark runs use deterministic multi-regime synthetic OHLCV (`data_source_mode=\"offline_benchmark\"`) and are additionally rejected by production promotion (`overfitting_gate_offline_benchmark_only`) unless re-run on real historical market data.",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark all strategy_presets against Overfitting Gate.")
    parser.add_argument("--live", action="store_true", help="Fetch real market candles instead of deterministic offline benchmark")
    parser.add_argument("--bars", type=int, default=600, help="Number of historical bars per symbol (default: 600)")
    parser.add_argument("--seed", type=int, default=42, help="Synthetic benchmark seed (default: 42)")
    parser.add_argument("--output", type=str, default="", help="Optional markdown file output path")
    args = parser.parse_args()

    rows = evaluate_all_presets(live=args.live, bars=args.bars, seed=args.seed)
    md = render_markdown(rows, live=args.live, bars=args.bars, seed=args.seed)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"Wrote report to {out_path}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
