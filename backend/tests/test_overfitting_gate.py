"""Comprehensive unit & integration tests for the 5-pillar Overfitting Gate.

Covers:
  1. Pure statistical accuracy (normal CDF/PPF, DSR/PSR, PBO via CSCV, Trade-Bootstrap MC)
  2. Fail-closed gate evaluator (all 5 pillars + insufficient_data handling)
  3. End-to-end run_robustness_suite (strict JSON finiteness, all pillars populated)
  4. Persistence & hash-binding invariants (newer failure overrides pass, DSL edit invalidates,
     expiry, offline_benchmark rejection)
  5. HTTP API enforcement (POST /api/v2/backtest/robustness, GET gate-status,
     live managed deployment blocking vs passing)
"""
from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from app.domain.strategy import OverfittingGateEvaluation, StrategyV2, StrategyVersion
from app.repositories.overfitting_gate_repository import OverfittingGateRepository
from app.services.backtest_robustness_service import (
    OverfittingGatePolicy,
    _norm_cdf,
    _norm_ppf,
    compute_deflated_sharpe_ratio,
    compute_monte_carlo_bootstrap,
    compute_pbo_cscv,
    evaluate_overfitting_gate,
    run_robustness_suite,
)
from app.services.dsl_hasher import compute_dsl_hash


# ══════════════════════════════════════════════════════════════════════
# 1. Pure Statistical Primitives & Pillars
# ══════════════════════════════════════════════════════════════════════


def test_norm_cdf_and_ppf_accuracy():
    assert _norm_cdf(0.0) == pytest.approx(0.5, abs=1e-9)
    assert _norm_ppf(0.5) == pytest.approx(0.0, abs=1e-9)
    assert _norm_ppf(0.95) == pytest.approx(1.64485362695, abs=1e-6)
    assert _norm_ppf(0.975) == pytest.approx(1.95996398454, abs=1e-6)
    assert _norm_ppf(0.995) == pytest.approx(2.57582930355, abs=1e-6)
    for p in (0.001, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 0.999):
        assert _norm_cdf(_norm_ppf(p)) == pytest.approx(p, abs=1e-7)


def test_dsr_monotonic_in_trials_and_normal_se():
    rng = np.random.default_rng(7)
    # 500 bars with genuine positive drift -> clear positive Sharpe
    rets = rng.normal(loc=0.0025, scale=0.01, size=500)
    r1 = compute_deflated_sharpe_ratio(rets, n_trials=1, periods_per_year=365.0)
    r10 = compute_deflated_sharpe_ratio(rets, n_trials=10, periods_per_year=365.0)
    r50 = compute_deflated_sharpe_ratio(rets, n_trials=50, periods_per_year=365.0)

    assert r1["available"] is True
    assert r1["dsr"] == pytest.approx(r1["psr"], abs=1e-4)
    assert r1["dsr"] > r10["dsr"] > r50["dsr"]
    assert r10["expected_max_sharpe"] > 0.0

    # Verify Lo (2002) / Bailey & Lopez de Prado (2014) SE for near-normal returns:
    # se ~ sqrt((1 - skew*sr + (kurt-1)/4 * sr^2) / (T - 1))
    sr = r1["observed_sharpe"]
    skew = r1["skewness"]
    kurt = r1["kurtosis_pearson"]
    expected_se = math.sqrt((1.0 - skew * sr + ((kurt - 1.0) / 4.0) * sr * sr) / (500 - 1))
    assert r1["sharpe_se"] == pytest.approx(expected_se, abs=1e-3)


def test_dsr_rejects_pure_noise_under_multiple_testing():
    rng = np.random.default_rng(123)
    noise = rng.normal(loc=0.0, scale=0.01, size=300)
    res = compute_deflated_sharpe_ratio(noise, n_trials=16, periods_per_year=365.0)
    assert res["available"] is True
    assert res["dsr"] < 0.55


def test_dsr_honest_when_insufficient_or_flat():
    assert compute_deflated_sharpe_ratio(np.zeros(100), n_trials=4)["available"] is False
    assert compute_deflated_sharpe_ratio(np.ones(10), n_trials=4)["reason"] == "insufficient_observations"
    rng = np.random.default_rng(1)
    r_few = compute_deflated_sharpe_ratio(rng.normal(0.01, 0.01, 100), n_trials=4, total_trades=2)
    assert r_few["available"] is False
    assert r_few["reason"] == "insufficient_trades"


def test_monte_carlo_counts_first_trade_drawdown_and_separates_edge_from_loss():
    # All losing trades: initial equity 1.0 drops immediately on trade 1
    losers = [-0.05] * 10
    mc_loss = compute_monte_carlo_bootstrap(losers, n_runs=200, seed=42)
    assert mc_loss["available"] is True
    assert mc_loss["prob_positive_pct"] == 0.0
    # 10 sequential -5% losses -> equity = 0.95^10 = 0.5987 -> max DD ~ 40.13%
    assert mc_loss["max_drawdown_p95_pct"] == pytest.approx((1.0 - 0.95**10) * 100.0, abs=0.2)
    assert mc_loss["prob_ruin_pct"] == 100.0

    # Strong positive edge
    winners = [0.03, 0.02, -0.01, 0.025, 0.015, 0.02, -0.005, 0.03, 0.018, 0.022]
    mc_win = compute_monte_carlo_bootstrap(winners, n_runs=300, seed=42)
    assert mc_win["available"] is True
    assert mc_win["prob_positive_pct"] > 95.0
    assert mc_win["max_drawdown_p95_pct"] < 15.0

    # Insufficient trades -> honest unavailable
    mc_few = compute_monte_carlo_bootstrap([0.02, 0.03], n_runs=200)
    assert mc_few["available"] is False
    assert mc_few["reason"] == "insufficient_trades"


def test_pbo_cscv_separates_genuine_skill_from_regime_overfit():
    rng = np.random.default_rng(99)
    n_bars = 240

    # Case A: Genuine persistent alpha in variant 0 vs noise variants 1..9
    skillful = [rng.normal(0.006, 0.01, size=n_bars)] + [
        rng.normal(0.0, 0.01, size=n_bars) for _ in range(9)
    ]
    res_skill = compute_pbo_cscv(skillful, requested_subsets=8)
    assert res_skill["available"] is True
    assert res_skill["subsets"] == 8
    assert res_skill["combinations"] == 70
    assert res_skill["pbo"] <= 0.15

    # Case B: Adversarial curve-fit variants — each variant is overfit to a single
    # historical block (+0.025 drift) and bleeds (-0.004) in every other block.
    # Whichever variant wins IS is guaranteed to underperform OOS -> PBO >> 0.5.
    s = 8
    block_len = 30
    overfit_variants: list[np.ndarray] = []
    for v in range(8):
        blocks = []
        for b in range(s):
            mu = 0.025 if b == v else -0.004
            blocks.append(rng.normal(mu, 0.003, size=block_len))
        overfit_variants.append(np.concatenate(blocks))

    res_overfit = compute_pbo_cscv(overfit_variants, requested_subsets=8)
    assert res_overfit["available"] is True
    assert res_overfit["pbo"] >= 0.85

    # Case C: Too few variants or bars -> honest unavailable
    assert compute_pbo_cscv([rng.normal(0, 0.01, 200)] * 2)["reason"] == "insufficient_variants"
    assert compute_pbo_cscv([rng.normal(0, 0.01, 30)] * 6)["reason"] == "insufficient_bars_for_cscv"


# ══════════════════════════════════════════════════════════════════════
# 2. Unified Fail-Closed Gate Evaluator
# ══════════════════════════════════════════════════════════════════════


def _passing_pillars() -> dict:
    return dict(
        dsl_hash="deadbeef",
        rolling_wf={
            "available": True,
            "folds_evaluated": 4,
            "total_oos_trades": 20,
            "oos_positive_fold_ratio": 0.75,
            "mean_oos_sharpe": 1.1,
            "mean_wfe": 0.72,
        },
        monte_carlo={
            "available": True,
            "prob_positive_pct": 88.0,
            "max_drawdown_p95_pct": 14.5,
            "return_p5_pct": 1.2,
        },
        deflated_sharpe={"available": True, "dsr": 0.82, "psr": 0.96},
        pbo={"available": True, "pbo": 0.20, "pbo_pct": 20.0},
        plateau_positive_pct=75.0,
    )


def test_overfitting_gate_passes_only_when_all_five_pillars_pass():
    base = _passing_pillars()
    ok = evaluate_overfitting_gate(**base)
    assert ok["passed"] is True
    assert ok["status"] == "PASSED"
    assert ok["blocking_reasons"] == []
    assert ok["passed_checks"] == 5

    # Fail each pillar individually
    for mutator, expected_code in [
        (lambda d: d["rolling_wf"].update({"mean_oos_sharpe": 0.1}), "wf_oos_sharpe_low"),
        (lambda d: d["rolling_wf"].update({"mean_wfe": 0.2}), "wf_wfe_low"),
        (lambda d: d["monte_carlo"].update({"prob_positive_pct": 45.0}), "mc_prob_positive_low"),
        (lambda d: d["monte_carlo"].update({"max_drawdown_p95_pct": 42.0}), "mc_tail_drawdown_high"),
        (lambda d: d["deflated_sharpe"].update({"dsr": 0.30}), "dsr_below_threshold"),
        (lambda d: d["pbo"].update({"pbo": 0.65}), "pbo_above_threshold"),
        (lambda d: d.update({"plateau_positive_pct": 25.0}), "plateau_below_threshold"),
    ]:
        data = _passing_pillars()
        mutator(data)
        res = evaluate_overfitting_gate(**data)
        assert res["passed"] is False
        assert res["status"] == "FAILED"
        assert expected_code in res["blocking_reasons"]


def test_overfitting_gate_fails_closed_on_insufficient_data():
    res = evaluate_overfitting_gate(
        dsl_hash="abc",
        rolling_wf={"available": False, "reason": "insufficient_bars_for_rolling_wf"},
        monte_carlo={"available": False, "reason": "insufficient_trades"},
        deflated_sharpe={"available": False, "reason": "insufficient_observations"},
        pbo={"available": False, "reason": "insufficient_variants"},
        plateau_positive_pct=None,
    )
    assert res["passed"] is False
    assert res["status"] == "INSUFFICIENT_DATA"
    assert len(res["blocking_reasons"]) == 5


# ══════════════════════════════════════════════════════════════════════
# 3. End-to-End run_robustness_suite (Strict JSON Finiteness)
# ══════════════════════════════════════════════════════════════════════


def test_run_robustness_suite_produces_all_five_pillars_and_finite_json():
    n = 360
    dates = pd.date_range("2025-01-01", periods=n, freq="1D", tz="UTC")
    base = 100.0 + np.linspace(0, 60, n) + 8.0 * np.sin(np.linspace(0, 28, n))
    df = pd.DataFrame({
        "timestamp": dates,
        "open": base - 0.5,
        "high": base + 1.8,
        "low": base - 1.8,
        "close": base,
        "volume": np.full(n, 50_000.0),
    })
    dsl = {
        "timeframe": "1d",
        "symbols": ["BTC/USDT"],
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 45}],
        },
        "exit": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 60}],
        },
        "filters": [],
        "risk": {"stoploss": -0.05},
    }

    res = run_robustness_suite(
        None,
        dsl=dsl,
        symbols=["BTC/USDT"],
        timeframe="1d",
        stoploss_grid=[3.0, 6.0],
        take_profit_grid=[6.0, 12.0],
        wf_folds=4,
        monte_carlo_runs=200,
        cscv_subsets=8,
        preloaded_candles={"BTC/USDT": df},
        preloaded_data_source_mode="exchange_live",
    )
    assert res["ok"] is True
    assert res["dsl_hash"] == compute_dsl_hash(dsl)
    assert res["rolling_walk_forward"]["available"] is True
    assert res["rolling_walk_forward"]["folds_evaluated"] == 4
    assert res["monte_carlo"]["available"] is True
    assert res["deflated_sharpe"]["available"] is True
    assert res["pbo"]["available"] is True
    assert res["overfitting_gate"]["total_checks"] == 5

    # Must contain zero NaN/Inf values
    serialized = json.dumps(res, allow_nan=False)
    assert "overfitting_gate" in serialized


def test_run_robustness_suite_can_pass_all_five_pillars_on_genuine_edge():
    """Verify thresholds are realistic: a genuine, parameter-stable mean-reversion edge
    on a clean cyclical market passes all 5 pillars (WF, MC, DSR, PBO, Plateau).
    """
    n = 600
    dates = pd.date_range("2024-01-01", periods=n, freq="1D", tz="UTC")
    t = np.arange(n, dtype=float)
    # Consistent upward drift + clean 18-bar oscillation so RSI dips reliably rebound across all folds
    base = 100.0 * np.exp(0.0022 * t) + 14.0 * np.sin(2.0 * np.pi * t / 18.0)
    df = pd.DataFrame({
        "timestamp": dates,
        "open": base - 0.3,
        "high": base + 1.2,
        "low": base - 1.2,
        "close": base,
        "volume": np.full(n, 80_000.0),
    })
    dsl = {
        "timeframe": "1d",
        "symbols": ["BTC/USDT"],
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 7}, "operator": "<", "value": 42}],
        },
        "exit": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 7}, "operator": ">", "value": 65}],
        },
        "filters": [],
        "risk": {"stoploss": -0.06},
        "minimal_roi": {"0": 0.14},
    }

    res = run_robustness_suite(
        None,
        dsl=dsl,
        symbols=["BTC/USDT"],
        timeframe="1d",
        stoploss_grid=[3.0, 6.0, 10.0],
        take_profit_grid=[4.0, 10.0, 18.0],
        wf_folds=4,
        monte_carlo_runs=300,
        cscv_subsets=8,
        preloaded_candles={"BTC/USDT": df},
        preloaded_data_source_mode="exchange_live",
    )
    assert res["ok"] is True
    gate = res["overfitting_gate"]
    assert gate["passed"] is True, f"Expected genuine edge to pass gate, got: {gate['blocking_reasons']} / {gate['checks']}"
    assert gate["status"] == "PASSED"
    assert gate["passed_checks"] == 5


# ══════════════════════════════════════════════════════════════════════
# 4. Persistence & Hash-Binding Invariants
# ══════════════════════════════════════════════════════════════════════


def test_repository_hash_binding_override_and_expiry(session):
    repo = OverfittingGateRepository(session)
    dsl_v1 = {"schema_version": "2.5", "timeframe": "1d", "risk": {"stoploss": -0.05}}
    dsl_v2 = {"schema_version": "2.5", "timeframe": "1d", "risk": {"stoploss": -0.08}}
    h1 = compute_dsl_hash(dsl_v1)
    h2 = compute_dsl_hash(dsl_v2)
    assert h1 != h2

    # 1. Missing -> blocked
    assert repo.check_gate_clearance(dsl_hash=h1).reason == "overfitting_gate_missing"

    # 2. Record passing evaluation for h1 -> cleared for h1, NOT for h2
    ev1 = repo.record_evaluation(
        report={
            "dsl_hash": h1,
            "verdict": "ROBUST",
            "data_source_mode": "exchange_live",
            "timeframe": "1d",
            "overfitting_gate": {"passed": True, "status": "PASSED", "dsl_hash": h1, "blocking_reasons": []},
        }
    )
    session.commit()
    assert repo.check_gate_clearance(dsl_hash=h1).cleared is True
    assert repo.check_gate_clearance(dsl_hash=h2).cleared is False

    # 3. Newer failing evaluation overrides older pass
    ev2 = repo.record_evaluation(
        report={
            "dsl_hash": h1,
            "verdict": "OVERFIT_RISK",
            "data_source_mode": "exchange_live",
            "timeframe": "1d",
            "overfitting_gate": {
                "passed": False,
                "status": "FAILED",
                "dsl_hash": h1,
                "blocking_reasons": ["pbo_above_threshold"],
            },
        }
    )
    ev2.evaluated_at = ev1.evaluated_at + timedelta(seconds=5)
    session.commit()
    c_fail = repo.check_gate_clearance(dsl_hash=h1)
    assert c_fail.cleared is False
    assert "pbo_above_threshold" in c_fail.reason

    # 4. Expired passing evaluation is rejected
    ev3 = repo.record_evaluation(
        report={
            "dsl_hash": h2,
            "verdict": "ROBUST",
            "data_source_mode": "exchange_live",
            "timeframe": "1d",
            "overfitting_gate": {"passed": True, "status": "PASSED", "dsl_hash": h2, "blocking_reasons": []},
        }
    )
    ev3.evaluated_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=120)
    session.commit()
    c_exp = repo.check_gate_clearance(dsl_hash=h2, max_age_days=90)
    assert c_exp.cleared is False
    assert c_exp.reason == "overfitting_gate_expired"


# ══════════════════════════════════════════════════════════════════════
# 5. HTTP API & Live Deployment Hard Gate Enforcement
# ══════════════════════════════════════════════════════════════════════


def test_http_robustness_persists_gate_and_live_deployment_enforces_it(client, session):
    dsl = {
        "schema_version": "2.5",
        "timeframe": "1d",
        "symbols": ["BTC/USDT"],
        "entry": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 45}]},
        "exit": {"logic": "AND", "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 60}]},
        "filters": [],
        "risk": {"stoploss": -0.05},
    }
    dsl_hash = compute_dsl_hash(dsl)

    # 1. Live deployment BEFORE passing gate -> blocked with 422
    blocked = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "OKX Live Test",
            "symbols": ["BTC/USDT"],
            "timeframe": "1d",
            "broker_provider": "okx",
            "execution_mode": "live",
            "dsl": dsl,
        },
    )
    assert blocked.status_code == 422
    detail = blocked.json()["detail"]
    assert "overfitting_gate_failed" in detail["reason_codes"]

    # 2. Run /api/v2/backtest/robustness (mocked passing report) -> persists gate
    fake_report = {
        "ok": True,
        "dsl_hash": dsl_hash,
        "data_source_mode": "exchange_live",
        "timeframe": "1d",
        "symbols": ["BTC/USDT"],
        "split_ratio": 0.7,
        "in_sample": {"available": True, "reason": None, "total_return": 12.0, "sharpe_ratio": 1.5, "max_drawdown": 4.0, "win_rate": 60.0, "total_trades": 15},
        "out_of_sample": {"available": True, "reason": None, "total_return": 6.0, "sharpe_ratio": 1.1, "max_drawdown": 3.5, "win_rate": 58.0, "total_trades": 8},
        "walk_forward_efficiency": 0.73,
        "walk_forward_efficiency_reason": None,
        "plateau_positive_pct": 81.2,
        "plateau_cells_evaluated": 16,
        "plateau_cells_total": 16,
        "verdict": "ROBUST",
        "verdict_label": "通过样本外稳健性检验",
        "rolling_walk_forward": {"available": True, "folds_evaluated": 4, "oos_positive_fold_ratio": 0.75, "mean_oos_sharpe": 1.0, "mean_wfe": 0.7, "total_oos_trades": 16},
        "monte_carlo": {"available": True, "prob_positive_pct": 85.0, "max_drawdown_p95_pct": 12.0, "return_p5_pct": 1.5},
        "deflated_sharpe": {"available": True, "dsr": 0.81, "psr": 0.95, "n_trials": 16},
        "pbo": {"available": True, "pbo": 0.22, "pbo_pct": 22.0},
        "overfitting_gate": {
            "passed": True,
            "status": "PASSED",
            "dsl_hash": dsl_hash,
            "blocking_reasons": [],
            "passed_checks": 5,
            "total_checks": 5,
            "checks": [],
            "summary": "passed",
        },
        "param_grid": {"x_label": "TP", "y_label": "SL", "x_values": [], "y_values": [], "cells": []},
    }
    with patch("app.routers.v3_platform.run_robustness_suite", return_value=fake_report):
        r = client.post("/api/v2/backtest/robustness", json={"dsl": dsl, "persist_gate": True})
    assert r.status_code == 200
    assert r.json()["gate_evaluation_id"]

    # 3. GET gate-status confirms clearance
    gs = client.get("/api/v2/backtest/robustness/gate-status", params={"dsl_hash": dsl_hash})
    assert gs.status_code == 200
    assert gs.json()["cleared"] is True
    assert gs.json()["evaluation"]["status"] == "PASSED"

    # 4. Now live deployment succeeds (201)
    ok_dep = client.post(
        "/api/v2/execution/deployments",
        json={
            "name": "OKX Live Test",
            "symbols": ["BTC/USDT"],
            "timeframe": "1d",
            "broker_provider": "okx",
            "execution_mode": "live",
            "dsl": dsl,
        },
    )
    assert ok_dep.status_code == 201
    client.delete(f"/api/v2/execution/deployments/{ok_dep.json()['id']}")
