"""Orderbook feature computation (Layer B) — spoofing, depth imbalance, liquidity voids.

Every feature returns None when the snapshots could not support it: an unsatisfied window, no
snapshot at all, or an input the producer marked unmeasured. None means "not measurable", never
"calm", so `compute_orderbook_features` drops the key instead of publishing a 0.0 reading.
"""
from __future__ import annotations

import math

from app.services.manipulation.measurement import latest_measured, measured_values

ORDERBOOK_FEATURE_KEYS: tuple[str, ...] = (
    "spoof_score",
    "depth_imbalance_score",
    "liquidity_void_score",
    "large_order_pressure",
    "spread_volatility",
)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def spoof_score(snapshots: list[dict], window: int = 20) -> float | None:
    """Detect spoofing: high cancel rate + large orders appearing/disappearing."""
    cancels = measured_values(snapshots, "cancel_rate_5m")
    spoofs = measured_values(snapshots, "spoof_pattern_count")
    if len(cancels) < window or len(spoofs) < window:
        return None
    avg_cancel = sum(cancels[-window:]) / window
    avg_spoof = sum(spoofs[-window:]) / window
    score = avg_cancel * 60 + min(avg_spoof * 10, 40)
    return _clamp(score)


def depth_imbalance_score(snapshots: list[dict]) -> float | None:
    """Detect orderbook imbalance — one side much heavier than other."""
    latest = latest_measured(snapshots, "bid_depth_ratio")
    if latest is None:
        return None
    ratio = float(latest["bid_depth_ratio"])
    imbalance = abs(ratio - 0.5) * 2  # 0 = balanced, 1 = fully one-sided
    return _clamp(imbalance * 100)


def liquidity_void_score(snapshots: list[dict]) -> float | None:
    """Detect gaps in orderbook — areas with no liquidity that price can jump through."""
    voids = measured_values(snapshots, "liquidity_void_depth")
    if not voids:
        return None
    recent = voids[-5:]
    return _clamp(min(sum(recent) / len(recent) * 30, 100))


def large_order_pressure(snapshots: list[dict], window: int = 10) -> float | None:
    """Detect unusual large order activity — potential manipulation setup."""
    counts = measured_values(snapshots, "large_order_count")
    if len(counts) < window:
        return None
    avg_large = sum(counts[-window:]) / window
    return _clamp(min(avg_large * 15, 100))


def spread_volatility(snapshots: list[dict], window: int = 20) -> float | None:
    """Rapid spread changes indicate orderbook manipulation."""
    spreads = measured_values(snapshots, "bid_ask_spread")
    if len(spreads) < window:
        return None
    recent = spreads[-window:]
    mean = sum(recent) / len(recent)
    if mean == 0:
        # A coefficient of variation needs a positive baseline; no spread was ever published.
        return None
    variance = sum((s - mean) ** 2 for s in recent) / len(recent)
    cv = math.sqrt(variance) / mean  # coefficient of variation
    return _clamp(min(cv * 50, 100))


def compute_orderbook_features(snapshots: list[dict]) -> dict[str, float]:
    """Measured Layer B features; a feature whose inputs were never published is omitted."""
    computed = {
        "spoof_score": spoof_score(snapshots),
        "depth_imbalance_score": depth_imbalance_score(snapshots),
        "liquidity_void_score": liquidity_void_score(snapshots),
        "large_order_pressure": large_order_pressure(snapshots),
        "spread_volatility": spread_volatility(snapshots),
    }
    return {key: value for key, value in computed.items() if value is not None}
