"""Backtest Anti-Overfitting Robustness Suite & Hard Overfitting Gate.

Five statistical pillars (pure Python + NumPy, zero scipy dependency):
  1. Single IS/OOS split + Rolling k-fold Walk-Forward (with purge gap)
  2. Trade-Bootstrap Monte Carlo (portfolio return & tail drawdown distribution)
  3. Deflated Sharpe Ratio — DSR (Bailey & Lopez de Prado, 2014) + PSR
  4. Probability of Backtest Overfitting — PBO via CSCV (Bailey et al., 2017)
  5. 2D Risk Parameter Sensitivity Plateau (Stop-Loss % x Take-Profit %)

All unmeasurable metrics report ``available: False`` and ``None`` (never fabricated zeros
or non-finite floats), and the unified Overfitting Gate is fail-closed.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.services.compute_client import compute_client
from app.services.dsl_hasher import compute_dsl_hash
from app.services.universe_backtest_service import (
    UniverseBacktestOutcome,
    UniverseBacktestService,
    _periods_per_year,
)

_EULER_MASCHERONI = 0.5772156649015329
_MIN_SLICE_BARS = 25


# ══════════════════════════════════════════════════════════════════════
# Pure Statistical Primitives (Zero scipy Dependency)
# ══════════════════════════════════════════════════════════════════════


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _norm_cdf(z: float) -> float:
    """Standard normal cumulative distribution function Phi(z)."""
    if not math.isfinite(z):
        return 1.0 if z > 0 else 0.0
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    """Inverse standard normal CDF Phi^-1(p) via Peter Acklam's rational approximation.

    Max relative error < 1.15e-9 across (0, 1).
    """
    p = min(max(float(p), 1e-12), 1.0 - 1e-12)
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    p_low = 0.02425
    p_high = 1.0 - p_low

    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        num = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        return num / den
    if p <= p_high:
        q = p - 0.5
        r = q * q
        num = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        den = (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        return num / den
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    num = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
    den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    return num / den


def _equity_curve_to_returns(equity_curve: list[dict[str, Any]] | None) -> np.ndarray:
    """Extract per-bar simple returns from an outcome equity_curve list."""
    if not equity_curve or len(equity_curve) < 3:
        return np.array([], dtype=float)
    vals: list[float] = []
    for pt in equity_curve:
        eq = pt.get("equity") if isinstance(pt, dict) else None
        if _is_finite_number(eq) and float(eq) > 0:
            vals.append(float(eq))
    if len(vals) < 3:
        return np.array([], dtype=float)
    arr = np.asarray(vals, dtype=float)
    rets = np.diff(arr) / np.maximum(arr[:-1], 1e-9)
    rets = np.where(np.isfinite(rets), rets, 0.0)
    return rets


def _extract_portfolio_trade_returns(
    trades: list[dict[str, Any]] | None,
    initial_capital: float,
    max_open_trades: int,
) -> list[float]:
    """Convert closed trade dicts to portfolio-level fractional returns per trade."""
    if not trades:
        return []
    cap = max(float(initial_capital), 1e-6)
    slots = max(1, int(max_open_trades))
    out: list[float] = []
    for t in trades:
        if not isinstance(t, dict):
            continue
        if _is_finite_number(t.get("profit")):
            r = float(t["profit"]) / cap
        elif _is_finite_number(t.get("profit_pct")):
            r = (float(t["profit_pct"]) / 100.0) / slots
        else:
            continue
        out.append(max(-0.999, min(r, 10.0)))
    return out


# ══════════════════════════════════════════════════════════════════════
# Pillar 2: Trade-Bootstrap Monte Carlo
# ══════════════════════════════════════════════════════════════════════


def compute_monte_carlo_bootstrap(
    trade_returns: list[float],
    *,
    n_runs: int = 500,
    seed: int = 42,
    ruin_drawdown_pct: float = 30.0,
    min_trades: int = 5,
) -> dict[str, Any]:
    """Resample closed-trade portfolio returns with replacement to bound path risk."""
    clean = [max(-0.999, min(float(r), 10.0)) for r in trade_returns if _is_finite_number(r)]
    n_trades = len(clean)
    base_unavailable = {
        "available": False,
        "runs": 0,
        "trade_count": n_trades,
        "return_p5_pct": None,
        "return_p25_pct": None,
        "return_p50_pct": None,
        "return_p75_pct": None,
        "return_p95_pct": None,
        "max_drawdown_p50_pct": None,
        "max_drawdown_p95_pct": None,
        "prob_positive_pct": None,
        "prob_ruin_pct": None,
    }
    if n_runs <= 0:
        return {**base_unavailable, "reason": "disabled"}
    if n_trades < min_trades:
        return {**base_unavailable, "reason": "insufficient_trades"}

    eff_runs = min(int(n_runs), 5000)
    rng = np.random.default_rng(seed)
    arr = np.asarray(clean, dtype=float)
    samples = rng.choice(arr, size=(eff_runs, n_trades), replace=True)
    curves = np.cumprod(1.0 + samples, axis=1)
    final_rets = (curves[:, -1] - 1.0) * 100.0

    # Prepend initial equity 1.0 so drawdowns starting on the very first trade are counted.
    curves_with_start = np.hstack([np.ones((eff_runs, 1), dtype=float), curves])
    peaks = np.maximum.accumulate(curves_with_start, axis=1)
    drawdowns = (peaks - curves_with_start) / np.where(peaks > 0, peaks, 1.0) * 100.0
    max_dds = drawdowns.max(axis=1)

    return {
        "available": True,
        "reason": None,
        "runs": eff_runs,
        "trade_count": n_trades,
        "return_p5_pct": round(float(np.percentile(final_rets, 5)), 2),
        "return_p25_pct": round(float(np.percentile(final_rets, 25)), 2),
        "return_p50_pct": round(float(np.percentile(final_rets, 50)), 2),
        "return_p75_pct": round(float(np.percentile(final_rets, 75)), 2),
        "return_p95_pct": round(float(np.percentile(final_rets, 95)), 2),
        "max_drawdown_p50_pct": round(float(np.percentile(max_dds, 50)), 2),
        "max_drawdown_p95_pct": round(float(np.percentile(max_dds, 95)), 2),
        "prob_positive_pct": round(float((final_rets > 0.0).mean() * 100.0), 1),
        "prob_ruin_pct": round(float((max_dds >= ruin_drawdown_pct).mean() * 100.0), 1),
    }


# ══════════════════════════════════════════════════════════════════════
# Pillar 3: Deflated Sharpe Ratio (Bailey & Lopez de Prado, 2014)
# ══════════════════════════════════════════════════════════════════════


def compute_deflated_sharpe_ratio(
    returns: np.ndarray,
    *,
    n_trials: int = 1,
    periods_per_year: float = 365.0,
    trial_sharpes_non_ann: list[float] | None = None,
    total_trades: int | None = None,
    min_obs: int = 20,
    min_trades: int = 5,
) -> dict[str, Any]:
    """Compute Deflated Sharpe Ratio (DSR) and Probabilistic Sharpe Ratio (PSR).

    Uses Pearson kurtosis gamma_4 (Normal = 3.0) per Bailey & Lopez de Prado (2014) Eq. (2):
        se(SR) = sqrt((1 - gamma_3 * SR + ((gamma_4 - 1) / 4) * SR^2) / (T - 1))
    and applies a null-hypothesis variance floor 1 / (T - 1) when estimating E[max SR]
    across N trials so tightly clustered parameter grids cannot under-penalize multiple testing.
    """
    eff_trials = max(1, int(n_trials))
    base_unavailable = {
        "available": False,
        "dsr": None,
        "psr": None,
        "observed_sharpe": None,
        "observed_sharpe_ann": None,
        "expected_max_sharpe": None,
        "expected_max_sharpe_ann": None,
        "sharpe_se": None,
        "skewness": None,
        "kurtosis_pearson": None,
        "kurtosis_excess": None,
        "n_trials": eff_trials,
        "observations": 0,
    }
    if total_trades is not None and int(total_trades) < min_trades:
        return {**base_unavailable, "reason": "insufficient_trades"}

    arr = np.asarray(returns, dtype=float)
    arr = arr[np.isfinite(arr)]
    n_obs = int(len(arr))
    if n_obs < min_obs:
        return {**base_unavailable, "reason": "insufficient_observations", "observations": n_obs}

    mean_r = float(np.mean(arr))
    std_r = float(np.std(arr, ddof=1))
    if std_r <= 1e-12:
        return {**base_unavailable, "reason": "zero_return_variance", "observations": n_obs}

    sr = mean_r / std_r
    ann_factor = math.sqrt(max(float(periods_per_year), 1.0))
    sr_ann = sr * ann_factor

    z_r = (arr - mean_r) / std_r
    skew = float(np.mean(z_r ** 3))
    kurt_pearson = float(np.mean(z_r ** 4))
    kurt_excess = kurt_pearson - 3.0

    denom = 1.0 - skew * sr + ((kurt_pearson - 1.0) / 4.0) * (sr ** 2)
    denom = max(denom, 1e-9)
    se_sr = math.sqrt(denom / max(1, n_obs - 1))

    psr = _norm_cdf(sr / se_sr)

    if eff_trials <= 1:
        sr_0 = 0.0
    else:
        valid_trials = [float(s) for s in (trial_sharpes_non_ann or []) if _is_finite_number(s)]
        null_var = 1.0 / max(1, n_obs - 1)
        if len(valid_trials) >= 2:
            emp_var = float(np.var(np.asarray(valid_trials, dtype=float), ddof=1))
            var_sr = max(emp_var, null_var)
        else:
            var_sr = null_var
        z1 = _norm_ppf(1.0 - 1.0 / eff_trials)
        z2 = _norm_ppf(1.0 - 1.0 / (eff_trials * math.e))
        e_max_z = max(0.0, (1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2)
        sr_0 = math.sqrt(var_sr) * e_max_z

    dsr = _norm_cdf((sr - sr_0) / se_sr)

    return {
        "available": True,
        "reason": None,
        "dsr": round(float(dsr), 4),
        "psr": round(float(psr), 4),
        "observed_sharpe": round(float(sr), 4),
        "observed_sharpe_ann": round(float(sr_ann), 3),
        "expected_max_sharpe": round(float(sr_0), 4),
        "expected_max_sharpe_ann": round(float(sr_0 * ann_factor), 3),
        "sharpe_se": round(float(se_sr), 4),
        "skewness": round(float(skew), 3),
        "kurtosis_pearson": round(float(kurt_pearson), 3),
        "kurtosis_excess": round(float(kurt_excess), 3),
        "n_trials": eff_trials,
        "observations": n_obs,
    }


# ══════════════════════════════════════════════════════════════════════
# Pillar 4: Probability of Backtest Overfitting — PBO via CSCV
# ══════════════════════════════════════════════════════════════════════


def compute_pbo_cscv(
    variant_returns: list[np.ndarray],
    *,
    requested_subsets: int = 8,
    min_variants: int = 4,
    min_bars_per_subset: int = 15,
) -> dict[str, Any]:
    """Combinatorially Symmetric Cross-Validation (Bailey, Borwein, Lopez de Prado & Zhu, 2017).

    Takes a list of N per-bar return series (one per strategy variant evaluated over the
    same market history) and estimates PBO = P(OOS rank of IS-optimal variant <= median).
    """
    valid: list[np.ndarray] = []
    for series in variant_returns:
        arr = np.asarray(series, dtype=float)
        if len(arr) > 0 and np.all(np.isfinite(arr)):
            valid.append(arr)

    n_variants = len(valid)
    base_unavailable = {
        "available": False,
        "pbo": None,
        "pbo_pct": None,
        "logit_median": None,
        "prob_oos_loss_pct": None,
        "degradation_slope": None,
        "subsets": 0,
        "combinations": 0,
        "variants_evaluated": n_variants,
        "bars_used": 0,
    }
    if n_variants < min_variants:
        return {**base_unavailable, "reason": "insufficient_variants"}

    common_t = min(len(a) for a in valid)
    # Clamp requested subsets to even integer in [4, 12], then step down if history is short.
    s = max(4, min(12, int(requested_subsets)))
    if s % 2 != 0:
        s -= 1
    while s >= 4 and (common_t // s) < min_bars_per_subset:
        s -= 2
    if s < 4:
        return {**base_unavailable, "reason": "insufficient_bars_for_cscv", "bars_used": common_t}

    t_trim = (common_t // s) * s
    block_len = t_trim // s
    mat = np.column_stack([a[-t_trim:] for a in valid])  # shape (t_trim, n_variants)
    blocks = mat.reshape(s, block_len, n_variants)

    all_indices = set(range(s))
    combos = list(itertools.combinations(range(s), s // 2))
    logits: list[float] = []
    winner_is_srs: list[float] = []
    winner_oos_srs: list[float] = []

    for is_idx in combos:
        oos_idx = tuple(sorted(all_indices.difference(is_idx)))
        is_mat = blocks[list(is_idx)].reshape(-1, n_variants)
        oos_mat = blocks[list(oos_idx)].reshape(-1, n_variants)

        is_std = np.std(is_mat, axis=0, ddof=1)
        oos_std = np.std(oos_mat, axis=0, ddof=1)
        is_sr = np.where(is_std > 1e-12, np.mean(is_mat, axis=0) / np.where(is_std > 1e-12, is_std, 1.0), 0.0)
        oos_sr = np.where(oos_std > 1e-12, np.mean(oos_mat, axis=0) / np.where(oos_std > 1e-12, oos_std, 1.0), 0.0)

        if float(np.ptp(is_sr)) <= 1e-9 and float(np.ptp(oos_sr)) <= 1e-9:
            continue

        n_star = int(np.argmax(is_sr))
        is_star = float(is_sr[n_star])
        oos_star = float(oos_sr[n_star])

        # Symmetric mid-rank in [1, N] with floating-point tie tolerance -> omega in (0, 1).
        # Parameter-insensitive strategies that tie identically in OOS get omega = 0.5 (logit = 0)
        # and are NOT penalized as strictly below median.
        less = int(np.sum(oos_sr < (oos_star - 1e-9)))
        equal = int(np.sum(np.abs(oos_sr - oos_star) <= 1e-9))
        rank = less + 0.5 * (equal + 1.0)
        omega = min(max(rank / (n_variants + 1.0), 1e-9), 1.0 - 1e-9)
        logit = math.log(omega / (1.0 - omega))

        logits.append(logit)
        winner_is_srs.append(is_star)
        winner_oos_srs.append(oos_star)

    if len(logits) < max(1, len(combos) // 2):
        return {
            **base_unavailable,
            "reason": "degenerate_zero_variance_variants",
            "subsets": s,
            "bars_used": t_trim,
        }

    logits_arr = np.asarray(logits, dtype=float)
    is_arr = np.asarray(winner_is_srs, dtype=float)
    oos_arr = np.asarray(winner_oos_srs, dtype=float)

    # Strictly below OOS median (logit < 0); exact ties at median (logit == 0) are neutral.
    pbo = float(np.mean(logits_arr < -1e-9))
    prob_oos_loss_pct = float(np.mean(oos_arr <= 0.0) * 100.0)

    is_var = float(np.var(is_arr))
    if is_var > 1e-12 and len(is_arr) >= 2:
        cov = float(np.mean((is_arr - np.mean(is_arr)) * (oos_arr - np.mean(oos_arr))))
        slope: float | None = round(cov / is_var, 4)
    else:
        slope = None

    return {
        "available": True,
        "reason": None,
        "pbo": round(pbo, 4),
        "pbo_pct": round(pbo * 100.0, 1),
        "logit_median": round(float(np.median(logits_arr)), 4),
        "prob_oos_loss_pct": round(prob_oos_loss_pct, 1),
        "degradation_slope": slope,
        "subsets": s,
        "combinations": len(logits),
        "variants_evaluated": n_variants,
        "bars_used": t_trim,
    }


# ══════════════════════════════════════════════════════════════════════
# Unified Hard Overfitting Gate Policy & Evaluator
# ══════════════════════════════════════════════════════════════════════


@dataclass
class OverfittingGatePolicy:
    min_wf_folds: int = 2
    min_wf_oos_trades: int = 5
    min_wf_positive_fold_ratio: float = 0.50
    min_wf_mean_oos_sharpe: float = 0.30
    min_wf_mean_wfe: float = 0.40
    min_mc_prob_positive_pct: float = 60.0
    max_mc_drawdown_p95_pct: float = 35.0
    min_dsr: float = 0.55
    max_pbo: float = 0.50
    min_plateau_positive_pct: float = 50.0


def evaluate_overfitting_gate(
    *,
    dsl_hash: str,
    rolling_wf: dict[str, Any] | None,
    monte_carlo: dict[str, Any] | None,
    deflated_sharpe: dict[str, Any] | None,
    pbo: dict[str, Any] | None,
    plateau_positive_pct: float | None,
    policy: OverfittingGatePolicy | None = None,
) -> dict[str, Any]:
    """Fail-closed evaluation of all 5 anti-overfitting pillars."""
    pol = policy or OverfittingGatePolicy()
    checks: list[dict[str, Any]] = []
    blocking_reasons: list[str] = []

    # 1. Rolling Walk-Forward
    wf = rolling_wf or {}
    if not wf.get("available") or int(wf.get("folds_evaluated") or 0) < pol.min_wf_folds:
        reason = str(wf.get("reason") or "wf_unavailable")
        checks.append({
            "key": "rolling_walk_forward",
            "label": "滚动样本外 Walk-Forward",
            "passed": False,
            "status": "insufficient_data",
            "value": wf.get("folds_evaluated", 0),
            "threshold": f">={pol.min_wf_folds} folds, OOS SR>={pol.min_wf_mean_oos_sharpe}, WFE>={pol.min_wf_mean_wfe}",
            "reason": reason,
        })
        blocking_reasons.append("wf_unavailable")
    else:
        wf_failures: list[str] = []
        oos_trades = int(wf.get("total_oos_trades") or 0)
        pos_ratio = wf.get("oos_positive_fold_ratio")
        mean_oos_sh = wf.get("mean_oos_sharpe")
        mean_wfe = wf.get("mean_wfe")

        if oos_trades < pol.min_wf_oos_trades:
            wf_failures.append("wf_insufficient_oos_trades")
        if pos_ratio is None or float(pos_ratio) < pol.min_wf_positive_fold_ratio:
            wf_failures.append("wf_positive_fold_ratio_low")
        if mean_oos_sh is None or float(mean_oos_sh) < pol.min_wf_mean_oos_sharpe:
            wf_failures.append("wf_oos_sharpe_low")
        if mean_wfe is None or float(mean_wfe) < pol.min_wf_mean_wfe:
            wf_failures.append("wf_wfe_low")

        passed = len(wf_failures) == 0
        checks.append({
            "key": "rolling_walk_forward",
            "label": "滚动样本外 Walk-Forward",
            "passed": passed,
            "status": "passed" if passed else "failed",
            "value": {
                "folds_evaluated": wf.get("folds_evaluated"),
                "oos_positive_fold_ratio": pos_ratio,
                "mean_oos_sharpe": mean_oos_sh,
                "mean_wfe": mean_wfe,
                "total_oos_trades": oos_trades,
            },
            "threshold": {
                "min_folds": pol.min_wf_folds,
                "min_oos_trades": pol.min_wf_oos_trades,
                "min_positive_fold_ratio": pol.min_wf_positive_fold_ratio,
                "min_mean_oos_sharpe": pol.min_wf_mean_oos_sharpe,
                "min_mean_wfe": pol.min_wf_mean_wfe,
            },
            "reason": None if passed else ",".join(wf_failures),
        })
        blocking_reasons.extend(wf_failures)

    # 2. Trade-Bootstrap Monte Carlo
    mc = monte_carlo or {}
    if not mc.get("available"):
        reason = str(mc.get("reason") or "mc_unavailable")
        checks.append({
            "key": "monte_carlo",
            "label": "蒙特卡洛交易序列扰动",
            "passed": False,
            "status": "insufficient_data",
            "value": mc.get("trade_count", 0),
            "threshold": f"P(>0)>={pol.min_mc_prob_positive_pct}%, P95 DD<={pol.max_mc_drawdown_p95_pct}%",
            "reason": reason,
        })
        blocking_reasons.append("mc_unavailable")
    else:
        mc_failures: list[str] = []
        prob_pos = mc.get("prob_positive_pct")
        dd_p95 = mc.get("max_drawdown_p95_pct")
        if prob_pos is None or float(prob_pos) < pol.min_mc_prob_positive_pct:
            mc_failures.append("mc_prob_positive_low")
        if dd_p95 is None or float(dd_p95) > pol.max_mc_drawdown_p95_pct:
            mc_failures.append("mc_tail_drawdown_high")
        passed = len(mc_failures) == 0
        checks.append({
            "key": "monte_carlo",
            "label": "蒙特卡洛交易序列扰动",
            "passed": passed,
            "status": "passed" if passed else "failed",
            "value": {
                "prob_positive_pct": prob_pos,
                "max_drawdown_p95_pct": dd_p95,
                "return_p5_pct": mc.get("return_p5_pct"),
            },
            "threshold": {
                "min_prob_positive_pct": pol.min_mc_prob_positive_pct,
                "max_drawdown_p95_pct": pol.max_mc_drawdown_p95_pct,
            },
            "reason": None if passed else ",".join(mc_failures),
        })
        blocking_reasons.extend(mc_failures)

    # 3. Deflated Sharpe Ratio
    dsr_blk = deflated_sharpe or {}
    if not dsr_blk.get("available") or dsr_blk.get("dsr") is None:
        reason = str(dsr_blk.get("reason") or "dsr_unavailable")
        checks.append({
            "key": "deflated_sharpe",
            "label": "Deflated Sharpe Ratio (DSR)",
            "passed": False,
            "status": "insufficient_data",
            "value": None,
            "threshold": f">={pol.min_dsr}",
            "reason": reason,
        })
        blocking_reasons.append("dsr_unavailable")
    else:
        dsr_val = float(dsr_blk["dsr"])
        passed = dsr_val >= pol.min_dsr
        checks.append({
            "key": "deflated_sharpe",
            "label": "Deflated Sharpe Ratio (DSR)",
            "passed": passed,
            "status": "passed" if passed else "failed",
            "value": dsr_val,
            "threshold": pol.min_dsr,
            "reason": None if passed else "dsr_below_threshold",
        })
        if not passed:
            blocking_reasons.append("dsr_below_threshold")

    # 4. PBO via CSCV
    pbo_blk = pbo or {}
    if not pbo_blk.get("available") or pbo_blk.get("pbo") is None:
        reason = str(pbo_blk.get("reason") or "pbo_unavailable")
        checks.append({
            "key": "pbo_cscv",
            "label": "CSCV 过拟合概率 (PBO)",
            "passed": False,
            "status": "insufficient_data",
            "value": None,
            "threshold": f"<={pol.max_pbo}",
            "reason": reason,
        })
        blocking_reasons.append("pbo_unavailable")
    else:
        pbo_val = float(pbo_blk["pbo"])
        passed = pbo_val <= pol.max_pbo
        checks.append({
            "key": "pbo_cscv",
            "label": "CSCV 过拟合概率 (PBO)",
            "passed": passed,
            "status": "passed" if passed else "failed",
            "value": pbo_val,
            "threshold": pol.max_pbo,
            "reason": None if passed else "pbo_above_threshold",
        })
        if not passed:
            blocking_reasons.append("pbo_above_threshold")

    # 5. Parameter Sensitivity Plateau
    if plateau_positive_pct is None:
        checks.append({
            "key": "param_plateau",
            "label": "2D 参数正收益高原率",
            "passed": False,
            "status": "insufficient_data",
            "value": None,
            "threshold": f">={pol.min_plateau_positive_pct}%",
            "reason": "plateau_unavailable",
        })
        blocking_reasons.append("plateau_unavailable")
    else:
        plat_val = float(plateau_positive_pct)
        passed = plat_val >= pol.min_plateau_positive_pct
        checks.append({
            "key": "param_plateau",
            "label": "2D 参数正收益高原率",
            "passed": passed,
            "status": "passed" if passed else "failed",
            "value": plat_val,
            "threshold": pol.min_plateau_positive_pct,
            "reason": None if passed else "plateau_below_threshold",
        })
        if not passed:
            blocking_reasons.append("plateau_below_threshold")

    all_passed = all(c["passed"] for c in checks)
    has_metric_failure = any(c["status"] == "failed" for c in checks)
    if all_passed:
        status = "PASSED"
        summary = "通过全部 5 项防过拟合门禁（滚动 WF / 蒙特卡洛 / DSR / PBO / 参数高原），允许晋级"
    elif has_metric_failure:
        status = "FAILED"
        failed_labels = [c["label"] for c in checks if not c["passed"]]
        summary = f"未通过防过拟合门禁（{len(failed_labels)}/5 项阻断：{'、'.join(failed_labels)}），禁止晋级实盘"
    else:
        status = "INSUFFICIENT_DATA"
        summary = "样本或交易笔数不足以完成 5 项防过拟合检验（Fail-Closed 阻断，请拉长历史数据或检查信号）"

    return {
        "passed": all_passed,
        "status": status,
        "dsl_hash": dsl_hash,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "policy": asdict(pol),
        "checks": checks,
        "blocking_reasons": blocking_reasons,
        "passed_checks": sum(1 for c in checks if c["passed"]),
        "total_checks": len(checks),
        "summary": summary,
    }


# ══════════════════════════════════════════════════════════════════════
# Candle Slicing & Slice Metrics Helpers
# ══════════════════════════════════════════════════════════════════════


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
        if len(sub) >= _MIN_SLICE_BARS:
            sliced[sym] = sub
    return sliced


def _slice_candles_by_index(candles_map: dict[str, pd.DataFrame], i0: int, i1: int) -> dict[str, pd.DataFrame]:
    sliced: dict[str, pd.DataFrame] = {}
    for sym, df in candles_map.items():
        if df is None or df.empty:
            continue
        sub = df.iloc[max(0, i0):max(0, i1)].copy()
        if len(sub) >= _MIN_SLICE_BARS:
            sliced[sym] = sub
    return sliced


def _patch_stoploss_and_take_profit(dsl: dict[str, Any], stoploss_pct: float, take_profit_pct: float) -> dict[str, Any]:
    out = copy.deepcopy(dsl)
    risk = dict(out.get("risk") or {})
    risk["stoploss"] = -abs(stoploss_pct) / 100.0
    out["risk"] = risk
    out["minimal_roi"] = {"0": round(abs(take_profit_pct) / 100.0, 4)}
    return out


_METRIC_KEYS = ("total_return", "sharpe_ratio", "max_drawdown", "win_rate", "total_trades")


def _unavailable_metrics(reason: str) -> dict[str, Any]:
    """A slice that could not be measured is not a zero result."""
    return {
        "available": False,
        "reason": reason,
        "total_return": None,
        "sharpe_ratio": None,
        "max_drawdown": None,
        "win_rate": None,
        "total_trades": None,
    }


def _measured_metrics(m: dict[str, Any]) -> dict[str, Any]:
    if any(m.get(key) is None for key in _METRIC_KEYS):
        return _unavailable_metrics("metrics_incomplete")
    trades = int(m["total_trades"])
    # With no closed trade the return and the drawdown are real (nothing happened), but a
    # Sharpe ratio and a win rate over zero trades are undefined rather than zero.
    no_trades = trades == 0
    return {
        "available": True,
        "reason": "no_trades" if no_trades else None,
        "total_return": round(float(m["total_return"]), 2),
        "sharpe_ratio": None if no_trades else round(float(m["sharpe_ratio"]), 2),
        "max_drawdown": round(float(m["max_drawdown"]), 2),
        "win_rate": None if no_trades else round(float(m["win_rate"]), 1),
        "total_trades": trades,
    }


def _derive_walk_forward(
    is_metrics: dict[str, Any], oos_metrics: dict[str, Any]
) -> tuple[float | None, str | None, str, str]:
    """Return (wfe, wfe_reason, verdict, verdict_label).

    A walk-forward efficiency is the ratio of two Sharpe ratios; when the in-sample Sharpe is
    at or below 0.2 that ratio is noise, so no efficiency is reported instead of a sentinel.
    """
    is_sh = is_metrics["sharpe_ratio"]
    oos_sh = oos_metrics["sharpe_ratio"]
    if is_sh is None or oos_sh is None:
        wfe: float | None = None
        wfe_reason: str | None = "sharpe_unavailable"
    elif is_sh > 0.2:
        wfe = round(oos_sh / is_sh, 2)
        wfe_reason = None
    else:
        wfe = None
        wfe_reason = "in_sample_sharpe_too_low"

    if not is_metrics["available"] or not oos_metrics["available"]:
        return (
            wfe,
            wfe_reason,
            "DATA_UNAVAILABLE",
            "样本内或样本外区间未能完成回测（数据不足或回测失败），无法评估稳健性",
        )
    if (oos_metrics["total_trades"] or 0) < 2:
        return wfe, wfe_reason, "INSUFFICIENT_OOS_TRADES", "样本外交易笔数偏少，建议拉长回测区间"
    if wfe is None:
        return (
            wfe,
            wfe_reason,
            "INSUFFICIENT_IS_EDGE",
            "样本内夏普过低或无成交，样本外衰减无法评估",
        )
    if oos_sh >= 0.5 and wfe >= 0.5 and oos_metrics["total_return"] > 0:
        return wfe, wfe_reason, "ROBUST", "通过样本外稳健性检验（无明显过拟合）"
    if oos_metrics["total_return"] > 0 or wfe >= 0.3:
        return wfe, wfe_reason, "CAUTION", "样本外存在一定衰减，建议小仓位模拟验证"
    return wfe, wfe_reason, "OVERFIT_RISK", "高过拟合风险：样本外表现转负，不建议直接实盘"


def _derive_plateau(cells: list[dict[str, Any]]) -> tuple[float | None, int]:
    """Positive-return share of the cells that were actually evaluated."""
    evaluated = [c for c in cells if c.get("available")]
    if not evaluated:
        return None, 0
    positive = sum(1 for c in evaluated if (c["total_return"] or 0.0) > 0)
    return round(positive / len(evaluated) * 100.0, 1), len(evaluated)


# ══════════════════════════════════════════════════════════════════════
# Pillar 1: Rolling Walk-Forward Runner
# ══════════════════════════════════════════════════════════════════════


def _run_rolling_walk_forward(
    candles_map: dict[str, pd.DataFrame],
    run_slice_fn,
    *,
    requested_folds: int = 4,
    purge_bars: int = 1,
) -> dict[str, Any]:
    """Chronological k-fold sliding walk-forward with disjoint OOS segments and purge gap."""
    req_k = max(2, min(8, int(requested_folds)))
    n_bars = min((len(df) for df in candles_map.values()), default=0)
    max_feasible = (n_bars // _MIN_SLICE_BARS) - 2
    eff_k = min(req_k, max_feasible)

    if eff_k < 2:
        return {
            "available": False,
            "reason": "insufficient_bars_for_rolling_wf",
            "folds_requested": req_k,
            "folds_evaluated": 0,
            "folds_with_oos_trades": 0,
            "oos_positive_folds": 0,
            "oos_positive_fold_ratio": None,
            "mean_oos_sharpe": None,
            "median_oos_sharpe": None,
            "mean_wfe": None,
            "total_oos_trades": 0,
            "combined_oos_return_pct": None,
            "purge_bars": purge_bars,
            "folds": [],
        }

    seg_len = n_bars // (eff_k + 2)
    eff_purge = purge_bars if (seg_len * 2 - purge_bars) >= _MIN_SLICE_BARS else 0
    folds: list[dict[str, Any]] = []

    for k in range(eff_k):
        is_start = k * seg_len
        is_end = (k + 2) * seg_len - eff_purge
        oos_start = (k + 2) * seg_len
        oos_end = (k + 3) * seg_len if k < eff_k - 1 else n_bars

        is_sub = _slice_candles_by_index(candles_map, is_start, is_end)
        oos_sub = _slice_candles_by_index(candles_map, oos_start, oos_end)
        is_m, _ = run_slice_fn(is_sub)
        oos_m, _ = run_slice_fn(oos_sub)
        wfe, wfe_reason, fold_verdict, _ = _derive_walk_forward(is_m, oos_m)
        folds.append({
            "fold_index": k + 1,
            "is_bars": is_end - is_start,
            "oos_bars": oos_end - oos_start,
            "in_sample": is_m,
            "out_of_sample": oos_m,
            "wfe": wfe,
            "wfe_reason": wfe_reason,
            "verdict": fold_verdict,
        })

    evaluated = [f for f in folds if f["in_sample"]["available"] and f["out_of_sample"]["available"]]
    if not evaluated:
        return {
            "available": False,
            "reason": "no_folds_evaluated",
            "folds_requested": req_k,
            "folds_evaluated": 0,
            "folds_with_oos_trades": 0,
            "oos_positive_folds": 0,
            "oos_positive_fold_ratio": None,
            "mean_oos_sharpe": None,
            "median_oos_sharpe": None,
            "mean_wfe": None,
            "total_oos_trades": 0,
            "combined_oos_return_pct": None,
            "purge_bars": eff_purge,
            "folds": folds,
        }

    oos_pos = sum(1 for f in evaluated if (f["out_of_sample"]["total_return"] or 0.0) > 0.0)
    oos_with_trades = sum(1 for f in evaluated if (f["out_of_sample"]["total_trades"] or 0) > 0)
    oos_sharpes = [
        float(f["out_of_sample"]["sharpe_ratio"])
        for f in evaluated
        if f["out_of_sample"]["sharpe_ratio"] is not None
    ]
    wfes = [float(f["wfe"]) for f in evaluated if f["wfe"] is not None]
    total_oos_trades = sum(int(f["out_of_sample"]["total_trades"] or 0) for f in evaluated)
    compounded = math.prod(1.0 + float(f["out_of_sample"]["total_return"] or 0.0) / 100.0 for f in evaluated)

    return {
        "available": True,
        "reason": None,
        "folds_requested": req_k,
        "folds_evaluated": len(evaluated),
        "folds_with_oos_trades": oos_with_trades,
        "oos_positive_folds": oos_pos,
        "oos_positive_fold_ratio": round(oos_pos / len(evaluated), 4),
        "mean_oos_sharpe": round(float(np.mean(oos_sharpes)), 3) if oos_sharpes else None,
        "median_oos_sharpe": round(float(np.median(oos_sharpes)), 3) if oos_sharpes else None,
        "mean_wfe": round(float(np.mean(wfes)), 3) if wfes else None,
        "total_oos_trades": total_oos_trades,
        "combined_oos_return_pct": round((compounded - 1.0) * 100.0, 2),
        "purge_bars": eff_purge,
        "folds": folds,
    }


# ══════════════════════════════════════════════════════════════════════
# Main Entrypoint
# ══════════════════════════════════════════════════════════════════════


def run_robustness_suite(
    db: Session | None,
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
    wf_folds: int = 4,
    monte_carlo_runs: int = 500,
    cscv_subsets: int = 8,
    n_trials: int | None = None,
    gate_policy: OverfittingGatePolicy | None = None,
    candles_limit: int = 360,
    preloaded_candles: dict[str, pd.DataFrame] | None = None,
    preloaded_data_source_mode: str | None = None,
) -> dict[str, Any]:
    """Run full 5-pillar anti-overfitting validation suite and return gate verdict."""
    svc = UniverseBacktestService()
    tf = str(timeframe or dsl.get("timeframe") or "1d")
    target_syms = symbols or [str(s) for s in (dsl.get("symbols") or ["BTC/USDT"])]
    dsl_hash = compute_dsl_hash(dsl)

    if preloaded_candles is not None:
        candles_map = _slice_candles(preloaded_candles, 0.0, 1.0)
        ds_mode = preloaded_data_source_mode or "preloaded"
    else:
        raw_candles, ds_mode = svc.resolve_universe_candles(
            db=db,
            dsl=dsl,
            timeframe=tf,
            explicit_symbols=target_syms,
            allow_offline_benchmark=allow_offline_benchmark,
            candles_limit=candles_limit,
        )
        candles_map = _slice_candles(raw_candles, 0.0, 1.0)

    if not candles_map:
        return {
            "ok": False,
            "error": "No historical candles available for robustness validation",
            "data_source_mode": ds_mode,
            "dsl_hash": dsl_hash,
        }

    split = max(0.5, min(float(is_ratio or 0.7), 0.85))
    if preloaded_candles is None and compute_client.is_enabled:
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
            monte_carlo_runs=monte_carlo_runs,
        )
        if remote_result is not None:
            remote_result.setdefault("dsl_hash", dsl_hash)
            if "overfitting_gate" not in remote_result:
                remote_result["overfitting_gate"] = evaluate_overfitting_gate(
                    dsl_hash=dsl_hash,
                    rolling_wf=remote_result.get("rolling_walk_forward"),
                    monte_carlo=remote_result.get("monte_carlo"),
                    deflated_sharpe=remote_result.get("deflated_sharpe"),
                    pbo=remote_result.get("pbo"),
                    plateau_positive_pct=remote_result.get("plateau_positive_pct"),
                    policy=gate_policy,
                )
            return remote_result

    stake = round((initial_capital * 0.99) / max(1, max_open_trades), 2)
    is_candles = _slice_candles(candles_map, 0.0, split)
    oos_candles = _slice_candles(candles_map, split, 1.0)

    def _run_slice_outcome(
        sub: dict[str, pd.DataFrame], cfg_dsl: dict[str, Any]
    ) -> tuple[dict[str, Any], UniverseBacktestOutcome | None]:
        if not sub:
            return _unavailable_metrics("no_candles_in_window"), None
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
        if not res.success:
            return _unavailable_metrics("backtest_failed"), None
        return _measured_metrics(res.metrics or {}), res

    # Keep IS (call #1) and OOS (call #2) first to preserve exact ordering contract.
    is_metrics, _ = _run_slice_outcome(is_candles, dsl)
    oos_metrics, _ = _run_slice_outcome(oos_candles, dsl)

    wfe, wfe_reason, verdict, verdict_label = _derive_walk_forward(is_metrics, oos_metrics)

    # Full-sample run feeds Monte Carlo trade bootstrap, DSR returns, and base PBO column.
    full_metrics, full_outcome = _run_slice_outcome(candles_map, dsl)
    full_returns = _equity_curve_to_returns(full_outcome.equity_curve if full_outcome else None)
    full_trade_returns = _extract_portfolio_trade_returns(
        full_outcome.trades if full_outcome else None,
        initial_capital=initial_capital,
        max_open_trades=max_open_trades,
    )

    # Pillar 1b: Rolling k-fold Walk-Forward
    rolling_wf = _run_rolling_walk_forward(
        candles_map,
        lambda sub: _run_slice_outcome(sub, dsl),
        requested_folds=wf_folds,
    )

    # Pillar 5 (also feeds Pillar 3 trials & Pillar 4 CSCV matrix): 2D Parameter Grid
    sl_axis = stoploss_grid or [2.0, 4.0, 6.0, 10.0]
    tp_axis = take_profit_grid or [4.0, 8.0, 12.0, 20.0]
    grid_cells: list[dict[str, Any]] = []
    variant_returns: list[np.ndarray] = []
    trial_sharpes_non_ann: list[float] = []

    if len(full_returns) >= 20:
        variant_returns.append(full_returns)
        std_full = float(np.std(full_returns, ddof=1))
        if std_full > 1e-12:
            trial_sharpes_non_ann.append(float(np.mean(full_returns)) / std_full)

    for sl_val in sl_axis:
        for tp_val in tp_axis:
            patched = _patch_stoploss_and_take_profit(dsl, sl_val, tp_val)
            m, cell_outcome = _run_slice_outcome(candles_map, patched)
            grid_cells.append({"stoploss_pct": sl_val, "take_profit_pct": tp_val, **m})
            if cell_outcome is not None:
                cell_rets = _equity_curve_to_returns(cell_outcome.equity_curve)
                if len(cell_rets) >= 20:
                    variant_returns.append(cell_rets)
                    cell_std = float(np.std(cell_rets, ddof=1))
                    if cell_std > 1e-12:
                        trial_sharpes_non_ann.append(float(np.mean(cell_rets)) / cell_std)

    plateau_ratio, plateau_evaluated = _derive_plateau(grid_cells)

    # Pillar 2: Trade-Bootstrap Monte Carlo
    monte_carlo = compute_monte_carlo_bootstrap(
        full_trade_returns,
        n_runs=monte_carlo_runs,
    )

    # Pillar 3: Deflated Sharpe Ratio
    univ_cfg = dsl.get("universe") if isinstance(dsl.get("universe"), dict) else {}
    mkt_kind = str(univ_cfg.get("market_id") or "")
    ppy = _periods_per_year(tf, mkt_kind)
    effective_trials = max(
        int(n_trials or 0),
        max(1, plateau_evaluated),
        len(trial_sharpes_non_ann),
    )
    deflated_sharpe = compute_deflated_sharpe_ratio(
        full_returns,
        n_trials=effective_trials,
        periods_per_year=ppy,
        trial_sharpes_non_ann=trial_sharpes_non_ann,
        total_trades=full_metrics.get("total_trades"),
    )

    # Pillar 4: Probability of Backtest Overfitting (CSCV)
    pbo = compute_pbo_cscv(
        variant_returns,
        requested_subsets=cscv_subsets,
    )

    # Unified Fail-Closed Overfitting Gate
    overfitting_gate = evaluate_overfitting_gate(
        dsl_hash=dsl_hash,
        rolling_wf=rolling_wf,
        monte_carlo=monte_carlo,
        deflated_sharpe=deflated_sharpe,
        pbo=pbo,
        plateau_positive_pct=plateau_ratio,
        policy=gate_policy,
    )

    return {
        "ok": True,
        "dsl_hash": dsl_hash,
        "data_source_mode": ds_mode,
        "timeframe": tf,
        "symbols": list(candles_map.keys()),
        "split_ratio": split,
        "full_sample": full_metrics,
        "in_sample": is_metrics,
        "out_of_sample": oos_metrics,
        "walk_forward_efficiency": wfe,
        "walk_forward_efficiency_reason": wfe_reason,
        "plateau_positive_pct": plateau_ratio,
        "plateau_cells_evaluated": plateau_evaluated,
        "plateau_cells_total": len(grid_cells),
        "verdict": verdict,
        "verdict_label": verdict_label,
        "rolling_walk_forward": rolling_wf,
        "monte_carlo": monte_carlo,
        "deflated_sharpe": deflated_sharpe,
        "pbo": pbo,
        "overfitting_gate": overfitting_gate,
        "param_grid": {
            "x_label": "止盈目标 (%)",
            "y_label": "硬止损 (%)",
            "x_values": tp_axis,
            "y_values": sl_axis,
            "cells": grid_cells,
        },
    }


def compute_nautilus_artifact_hash(strategy_code: str, config: dict[str, Any] | None = None) -> str:
    """Canonical SHA-256 hash binding a native Python Nautilus strategy + config."""
    norm_code = (strategy_code or "").replace("\r\n", "\n").strip()
    canonical_cfg = json.dumps(config or {}, sort_keys=True, separators=(",", ":"), default=str)
    h = hashlib.sha256()
    h.update(norm_code.encode("utf-8"))
    h.update(b"\n--\n")
    h.update(canonical_cfg.encode("utf-8"))
    return h.hexdigest()


def compute_cost_capacity_stress(
    trade_returns: list[float],
    *,
    base_round_trip_cost_bps: float = 30.0,
    multipliers: list[float] | None = None,
    order_notional_usd: float | None = None,
    top_book_depth_usd: float | None = None,
    max_depth_utilization: float = 0.20,
    min_trades: int = 5,
) -> dict[str, Any]:
    """Stress-test net strategy returns under 1x/2x/3x friction + order-book capacity cap."""
    clean = [max(-0.999, min(float(r), 10.0)) for r in trade_returns if _is_finite_number(r)]
    n_trades = len(clean)
    mults = sorted({float(m) for m in (multipliers or [1.0, 2.0, 3.0]) if _is_finite_number(m) and float(m) >= 1.0})
    if not mults:
        mults = [1.0, 2.0, 3.0]

    depth_checked = (
        _is_finite_number(order_notional_usd)
        and _is_finite_number(top_book_depth_usd)
        and float(top_book_depth_usd) > 0.0
    )
    depth_utilization: float | None = (
        round(float(order_notional_usd) / float(top_book_depth_usd), 4) if depth_checked else None
    )
    capacity_ok = (depth_utilization <= max_depth_utilization) if depth_utilization is not None else True

    if n_trades < min_trades:
        return {
            "available": False,
            "reason": "insufficient_trades",
            "trade_count": n_trades,
            "base_round_trip_cost_bps": float(base_round_trip_cost_bps),
            "scenarios": [],
            "stress_2x_return_pct": None,
            "stress_2x_positive": False,
            "depth_checked": depth_checked,
            "depth_utilization": depth_utilization,
            "max_depth_utilization": max_depth_utilization,
            "capacity_ok": capacity_ok,
            "passed": False,
        }

    arr = np.asarray(clean, dtype=float)
    base_cost = max(0.0, float(base_round_trip_cost_bps)) / 10_000.0
    scenarios: list[dict[str, Any]] = []
    stress_2x_ret: float | None = None

    for m in mults:
        extra_cost = (m - 1.0) * base_cost
        adj = np.clip(arr - extra_cost, -0.999, 10.0)
        compounded = float(np.prod(1.0 + adj) - 1.0) * 100.0
        std = float(np.std(adj, ddof=1)) if len(adj) > 1 else 0.0
        trade_sr = float(np.mean(adj)) / std if std > 1e-12 else 0.0
        scenarios.append({
            "multiplier": m,
            "total_cost_bps": round(m * float(base_round_trip_cost_bps), 1),
            "net_return_pct": round(compounded, 2),
            "trade_sharpe": round(trade_sr, 3),
            "positive": compounded > 0.0,
        })
        if abs(m - 2.0) < 1e-6:
            stress_2x_ret = round(compounded, 2)

    if stress_2x_ret is None and scenarios:
        # Fallback to highest stress scenario <= 2.5x if 2.0 wasn't explicitly listed
        cand = [s for s in scenarios if s["multiplier"] >= 2.0]
        stress_2x_ret = cand[0]["net_return_pct"] if cand else scenarios[-1]["net_return_pct"]

    stress_2x_positive = stress_2x_ret is not None and stress_2x_ret > 0.0
    return {
        "available": True,
        "reason": None,
        "trade_count": n_trades,
        "base_round_trip_cost_bps": float(base_round_trip_cost_bps),
        "scenarios": scenarios,
        "stress_2x_return_pct": stress_2x_ret,
        "stress_2x_positive": stress_2x_positive,
        "depth_checked": depth_checked,
        "depth_utilization": depth_utilization,
        "max_depth_utilization": max_depth_utilization,
        "capacity_ok": capacity_ok,
        "passed": bool(stress_2x_positive and capacity_ok),
    }


def evaluate_nautilus_backtest_gate(
    *,
    strategy_code: str,
    config: dict[str, Any] | None = None,
    equity_curve: list[dict[str, Any]],
    trades: list[dict[str, Any]],
    timeframe: str = "1h",
    market_id: str = "crypto",
    initial_capital: float = 10000.0,
    max_open_trades: int = 1,
    data_source_mode: str = "nautilus_catalog",
    variant_equity_curves: list[list[dict[str, Any]]] | None = None,
    plateau_positive_pct: float | None = None,
    wf_folds: int = 4,
    monte_carlo_runs: int = 500,
    cscv_subsets: int = 8,
    n_trials: int | None = None,
    base_round_trip_cost_bps: float = 30.0,
    order_notional_usd: float | None = None,
    top_book_depth_usd: float | None = None,
    max_depth_utilization: float = 0.20,
    policy: OverfittingGatePolicy | None = None,
) -> dict[str, Any]:
    """Run the 5-pillar Overfitting Gate + Cost/Capacity Stress over Nautilus BacktestNode output.

    Binds the verdict to ``compute_nautilus_artifact_hash(strategy_code, config)`` so any code or
    config mutation invalidates prior clearance in ``OverfittingGateRepository``.
    """
    artifact_hash = compute_nautilus_artifact_hash(strategy_code, config)
    full_returns = _equity_curve_to_returns(equity_curve)
    trade_returns = _extract_portfolio_trade_returns(
        trades,
        initial_capital=initial_capital,
        max_open_trades=max_open_trades,
    )
    ppy = _periods_per_year(timeframe, market_id)
    ann_factor = math.sqrt(max(ppy, 1.0))

    # 1. Chronological rolling k-fold WF directly on Nautilus per-bar equity returns
    req_k = max(2, min(8, int(wf_folds)))
    n_rets = len(full_returns)
    max_feasible = (n_rets // _MIN_SLICE_BARS) - 2
    eff_k = min(req_k, max_feasible)
    if eff_k < 2:
        rolling_wf: dict[str, Any] = {
            "available": False,
            "reason": "insufficient_bars_for_rolling_wf",
            "folds_requested": req_k,
            "folds_evaluated": 0,
            "folds_with_oos_trades": 0,
            "oos_positive_folds": 0,
            "oos_positive_fold_ratio": None,
            "mean_oos_sharpe": None,
            "median_oos_sharpe": None,
            "mean_wfe": None,
            "total_oos_trades": 0,
            "combined_oos_return_pct": None,
            "purge_bars": 1,
            "folds": [],
        }
    else:
        seg_len = n_rets // (eff_k + 2)
        purge = 1 if (seg_len * 2 - 1) >= _MIN_SLICE_BARS else 0
        folds: list[dict[str, Any]] = []
        oos_sharpes: list[float] = []
        wfes: list[float] = []
        oos_pos = 0
        oos_rets_all: list[float] = []

        for k in range(eff_k):
            is_slice = full_returns[k * seg_len : (k + 2) * seg_len - purge]
            oos_end = (k + 3) * seg_len if k < eff_k - 1 else n_rets
            oos_slice = full_returns[(k + 2) * seg_len : oos_end]

            is_std = float(np.std(is_slice, ddof=1)) if len(is_slice) > 1 else 0.0
            oos_std = float(np.std(oos_slice, ddof=1)) if len(oos_slice) > 1 else 0.0
            is_sh = (float(np.mean(is_slice)) / is_std * ann_factor) if is_std > 1e-12 else None
            oos_sh = (float(np.mean(oos_slice)) / oos_std * ann_factor) if oos_std > 1e-12 else None
            oos_ret_pct = round(float(np.prod(1.0 + oos_slice) - 1.0) * 100.0, 2)
            is_ret_pct = round(float(np.prod(1.0 + is_slice) - 1.0) * 100.0, 2)

            if is_sh is not None and oos_sh is not None and is_sh > 0.2:
                wfe_k: float | None = round(oos_sh / is_sh, 3)
            else:
                wfe_k = None
            if oos_sh is not None:
                oos_sharpes.append(oos_sh)
            if wfe_k is not None:
                wfes.append(wfe_k)
            if oos_ret_pct > 0.0:
                oos_pos += 1
            oos_rets_all.append(oos_ret_pct)
            folds.append({
                "fold_index": k + 1,
                "is_bars": len(is_slice),
                "oos_bars": len(oos_slice),
                "is_return_pct": is_ret_pct,
                "oos_return_pct": oos_ret_pct,
                "is_sharpe": round(is_sh, 2) if is_sh is not None else None,
                "oos_sharpe": round(oos_sh, 2) if oos_sh is not None else None,
                "wfe": wfe_k,
            })

        # Estimate OOS trades proportionally from closed trades across the OOS span (eff_k / (eff_k + 2))
        est_oos_trades = int(round(len(trade_returns) * (eff_k / float(eff_k + 2))))
        compounded = math.prod(1.0 + r / 100.0 for r in oos_rets_all)
        rolling_wf = {
            "available": True,
            "reason": None,
            "folds_requested": req_k,
            "folds_evaluated": len(folds),
            "folds_with_oos_trades": len(folds) if est_oos_trades > 0 else 0,
            "oos_positive_folds": oos_pos,
            "oos_positive_fold_ratio": round(oos_pos / len(folds), 4),
            "mean_oos_sharpe": round(float(np.mean(oos_sharpes)), 3) if oos_sharpes else None,
            "median_oos_sharpe": round(float(np.median(oos_sharpes)), 3) if oos_sharpes else None,
            "mean_wfe": round(float(np.mean(wfes)), 3) if wfes else None,
            "total_oos_trades": est_oos_trades,
            "combined_oos_return_pct": round((compounded - 1.0) * 100.0, 2),
            "purge_bars": purge,
            "folds": folds,
        }

    # 2. Trade-Bootstrap Monte Carlo
    monte_carlo = compute_monte_carlo_bootstrap(trade_returns, n_runs=monte_carlo_runs)

    # 3 & 4. Variant returns for DSR trials + PBO CSCV + plateau
    variant_returns: list[np.ndarray] = []
    trial_sharpes_non_ann: list[float] = []
    if len(full_returns) >= 20:
        variant_returns.append(full_returns)
        std_full = float(np.std(full_returns, ddof=1))
        if std_full > 1e-12:
            trial_sharpes_non_ann.append(float(np.mean(full_returns)) / std_full)

    positive_variants = 0
    evaluated_variants = 0
    for curve in (variant_equity_curves or []):
        vr = _equity_curve_to_returns(curve)
        if len(vr) >= 20:
            variant_returns.append(vr)
            evaluated_variants += 1
            if float(np.prod(1.0 + vr) - 1.0) > 0.0:
                positive_variants += 1
            vstd = float(np.std(vr, ddof=1))
            if vstd > 1e-12:
                trial_sharpes_non_ann.append(float(np.mean(vr)) / vstd)

    eff_plateau = plateau_positive_pct
    if eff_plateau is None and evaluated_variants > 0:
        eff_plateau = round(positive_variants / evaluated_variants * 100.0, 1)

    eff_trials = max(int(n_trials or 0), max(1, len(variant_returns)))
    deflated_sharpe = compute_deflated_sharpe_ratio(
        full_returns,
        n_trials=eff_trials,
        periods_per_year=ppy,
        trial_sharpes_non_ann=trial_sharpes_non_ann,
        total_trades=len(trade_returns),
    )
    pbo = compute_pbo_cscv(variant_returns, requested_subsets=cscv_subsets)

    # 5. Cost & Liquidity Capacity Stress
    cost_stress = compute_cost_capacity_stress(
        trade_returns,
        base_round_trip_cost_bps=base_round_trip_cost_bps,
        order_notional_usd=order_notional_usd,
        top_book_depth_usd=top_book_depth_usd,
        max_depth_utilization=max_depth_utilization,
    )

    # Core 5-pillar gate + mandatory 6th check (cost & capacity stress)
    gate = evaluate_overfitting_gate(
        dsl_hash=artifact_hash,
        rolling_wf=rolling_wf,
        monte_carlo=monte_carlo,
        deflated_sharpe=deflated_sharpe,
        pbo=pbo,
        plateau_positive_pct=eff_plateau,
        policy=policy,
    )

    stress_reasons: list[str] = []
    if not cost_stress["available"]:
        stress_reasons.append("cost_stress_unavailable")
    else:
        if not cost_stress["stress_2x_positive"]:
            stress_reasons.append("cost_stress_2x_negative")
        if not cost_stress["capacity_ok"]:
            stress_reasons.append("liquidity_depth_cap_exceeded")

    stress_check = {
        "key": "cost_capacity_stress",
        "label": "2x 滑点费用与盘口容量压力测试",
        "passed": bool(cost_stress["passed"]),
        "status": (
            "passed"
            if cost_stress["passed"]
            else ("insufficient_data" if not cost_stress["available"] else "failed")
        ),
        "value": {
            "stress_2x_return_pct": cost_stress["stress_2x_return_pct"],
            "depth_utilization": cost_stress["depth_utilization"],
        },
        "threshold": {
            "min_2x_return_pct": 0.0,
            "max_depth_utilization": max_depth_utilization,
        },
        "reason": None if cost_stress["passed"] else ",".join(stress_reasons),
    }
    gate["checks"].append(stress_check)
    gate["blocking_reasons"].extend(stress_reasons)
    gate["total_checks"] = len(gate["checks"])
    gate["passed_checks"] = sum(1 for c in gate["checks"] if c["passed"])
    gate["passed"] = all(c["passed"] for c in gate["checks"])
    if gate["passed"]:
        gate["status"] = "PASSED"
        gate["summary"] = "通过全部 6 项防过拟合与滑点容量门禁，允许 Nautilus 实盘部署"
    elif any(c["status"] == "failed" for c in gate["checks"]):
        gate["status"] = "FAILED"
        failed_labels = [c["label"] for c in gate["checks"] if not c["passed"]]
        gate["summary"] = f"未通过 Nautilus 防过拟合/容量门禁（{len(failed_labels)}/{gate['total_checks']} 项阻断：{'、'.join(failed_labels)}）"
    else:
        gate["status"] = "INSUFFICIENT_DATA"

    verdict = "ROBUST" if gate["passed"] else ("DATA_UNAVAILABLE" if gate["status"] == "INSUFFICIENT_DATA" else "OVERFIT_RISK")
    return {
        "ok": True,
        "engine": "nautilus_trader",
        "dsl_hash": artifact_hash,
        "artifact_hash": artifact_hash,
        "data_source_mode": data_source_mode,
        "timeframe": timeframe,
        "market_id": market_id,
        "plateau_positive_pct": eff_plateau,
        "plateau_cells_evaluated": evaluated_variants,
        "verdict": verdict,
        "rolling_walk_forward": rolling_wf,
        "monte_carlo": monte_carlo,
        "deflated_sharpe": deflated_sharpe,
        "pbo": pbo,
        "cost_capacity_stress": cost_stress,
        "overfitting_gate": gate,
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
