"""On-chain feature computation (Layer C) — holder concentration, exchange flow, whale activity.

Every feature returns None when the snapshots it needs were never measured upstream: a feature
that could not be computed must not be averaged in as a calm 0.0.
"""
from __future__ import annotations

import math

from app.services.manipulation.measurement import all_measured

ONCHAIN_FEATURE_KEYS: tuple[str, ...] = (
    "holder_concentration_score",
    "holder_concentration_delta",
    "exchange_inflow_zscore",
    "whale_activity_score",
    "new_holder_velocity",
)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def holder_concentration_score(snapshots: list[dict]) -> float | None:
    """High top-10 holder concentration = few wallets control supply.
    >60% top_10 = high score, <30% = low score."""
    if not snapshots or not all_measured(snapshots[-1:], "top_10_holder_pct"):
        return None
    pct = snapshots[-1].get("top_10_holder_pct", 0)
    # Linear scale: 30% -> 0, 60% -> 50, 90% -> 100
    score = max(0, (pct - 30)) * (100 / 60)
    return _clamp(score)


def holder_concentration_delta(snapshots: list[dict], window: int = 10) -> float | None:
    """Rate of change of top-10 concentration over window.
    Increasing concentration = accumulation pattern."""
    if len(snapshots) < window or not all_measured(snapshots[-window:], "top_10_holder_pct"):
        return None
    recent = snapshots[-window:]
    start_pct = recent[0].get("top_10_holder_pct", 0)
    end_pct = recent[-1].get("top_10_holder_pct", 0)
    if start_pct == 0:
        # No baseline to grow from, so a change cannot be expressed as a percentage of zero.
        return 0.0 if end_pct == 0 else None
    delta_pct = ((end_pct - start_pct) / start_pct) * 100
    # Scale: 0% change -> 0, 20%+ change -> 100
    score = max(0, delta_pct) * 5
    return _clamp(score)


def exchange_inflow_zscore(snapshots: list[dict], window: int = 20) -> float | None:
    """Sudden exchange inflow spike vs history — pre-dump signal.
    Whales depositing tokens to exchanges to prepare for selling."""
    if len(snapshots) < window + 1 or not all_measured(snapshots[-(window + 1):], "exchange_inflow_24h"):
        return None
    inflows = [float(s.get("exchange_inflow_24h", 0)) for s in snapshots[-(window + 1):]]
    baseline, latest = inflows[:-1], inflows[-1]
    mean = sum(baseline) / len(baseline)
    std = math.sqrt(sum((v - mean) ** 2 for v in baseline) / len(baseline))
    if std == 0:
        # A flat history has no σ to scale by; score the relative move instead, so a real spike
        # against a constant baseline is not read as "no change".
        if mean <= 0:
            return None
        return _clamp(min(abs(latest / mean - 1.0) * 20, 100))
    z = (latest - mean) / std
    return _clamp(min(abs(z) * 20, 100))


def whale_activity_score(snapshots: list[dict], window: int = 10) -> float | None:
    """Elevated whale transfer count relative to history."""
    if len(snapshots) < window or not all_measured(snapshots[-window:], "whale_transfer_count"):
        return None
    recent = snapshots[-window:]
    counts = [s.get("whale_transfer_count", 0) for s in recent]
    avg = sum(counts) / len(counts)
    # Scale: 0 transfers -> 0, 15+ average -> 100
    return _clamp(min(avg * 6.67, 100))


def new_holder_velocity(snapshots: list[dict], window: int = 10) -> float | None:
    """Rapid new holder increase — signals retail FOMO.
    Compares recent window average to earlier baseline."""
    if len(snapshots) < window * 2 or not all_measured(snapshots[-(window * 2):], "new_holders_24h"):
        return None
    baseline = snapshots[-(window * 2):-window]
    recent = snapshots[-window:]
    baseline_avg = sum(s.get("new_holders_24h", 0) for s in baseline) / len(baseline)
    recent_avg = sum(s.get("new_holders_24h", 0) for s in recent) / len(recent)
    if baseline_avg == 0:
        # A velocity ratio needs a non-zero baseline.
        return 0.0 if recent_avg == 0 else None
    ratio = recent_avg / baseline_avg
    # Scale: 1x = 0 (no change), 3x+ = 100
    score = max(0, (ratio - 1)) * 50
    return _clamp(score)


def compute_onchain_features(snapshots: list[dict]) -> dict[str, float]:
    """Compute the Layer C features that could be measured from this snapshot history."""
    computed = {
        "holder_concentration_score": holder_concentration_score(snapshots),
        "holder_concentration_delta": holder_concentration_delta(snapshots),
        "exchange_inflow_zscore": exchange_inflow_zscore(snapshots),
        "whale_activity_score": whale_activity_score(snapshots),
        "new_holder_velocity": new_holder_velocity(snapshots),
    }
    return {k: v for k, v in computed.items() if v is not None}
