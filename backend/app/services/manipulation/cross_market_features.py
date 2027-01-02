"""Cross-market feature computation (Layer E) — basis, funding, OI, liquidation signals.

Every feature returns None when the snapshots could not support it: an unsatisfied window, or an
input the producer never published for that row. None means "not measurable", never "calm", so
`compute_cross_market_features` drops the key instead of publishing a 0.0 reading.
"""
from __future__ import annotations

import math

from app.services.manipulation.measurement import latest_measured, measured_values

CROSS_MARKET_FEATURE_KEYS: tuple[str, ...] = (
    "funding_rate_zscore",
    "basis_zscore",
    "oi_surge_score",
    "liquidation_imbalance",
    "long_short_extreme",
    "cross_market_squeeze_score",
)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _zscore(values: list[float], latest: float) -> float | None:
    if len(values) < 5:
        return None
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    std = math.sqrt(variance) if variance > 0 else 0.0
    if std < 1e-12:
        # A flat history has no σ to scale by: no deviation is a real 0, any deviation is scaled
        # against the baseline level instead of its (zero) spread.
        if abs(latest - mean) < 1e-12:
            return 0.0
        return (latest - mean) / max(abs(mean), 1e-6)
    return (latest - mean) / std


def _zscore_feature(snapshots: list[dict], key: str, window: int) -> float | None:
    series = measured_values(snapshots, key)
    if len(series) < window + 1:
        return None
    window_series = series[-(window + 1):]
    z = _zscore(window_series[:-1], window_series[-1])
    if z is None:
        return None
    return _clamp(min(abs(z) * 20, 100))


def funding_rate_zscore(snapshots: list[dict], window: int = 30) -> float | None:
    """How extreme is the current funding rate vs recent history."""
    return _zscore_feature(snapshots, "funding_rate", window)


def basis_zscore(snapshots: list[dict], window: int = 30) -> float | None:
    """How extreme is the spot-perp basis vs recent history."""
    return _zscore_feature(snapshots, "basis_pct", window)


def oi_surge_score(snapshots: list[dict], window: int = 10) -> float | None:
    """Rapid OI increase — indicates new positions flooding in (leverage buildup)."""
    series = measured_values(snapshots, "open_interest")
    if len(series) < window + 1:
        return None
    baseline, latest = series[-(window + 1)], series[-1]
    if baseline == 0:
        # A percentage change needs a non-zero baseline; a zero baseline means OI was not published.
        return None
    change = (latest - baseline) / baseline
    return _clamp(max(0, change * 200))


def liquidation_imbalance(snapshots: list[dict]) -> float | None:
    """Asymmetry between long and short liquidations — signals a squeeze."""
    latest = latest_measured(snapshots, "liquidation_24h_long", "liquidation_24h_short")
    if latest is None:
        return None
    long_liq = float(latest["liquidation_24h_long"])
    short_liq = float(latest["liquidation_24h_short"])
    total = long_liq + short_liq
    if total == 0:
        # No liquidation volume on either side: the asymmetry of nothing is undefined, not balanced.
        return None
    imbalance = abs(long_liq - short_liq) / total
    return _clamp(imbalance * 100)


def long_short_extreme(snapshots: list[dict]) -> float | None:
    """How extreme is the long/short ratio — crowded trades are vulnerable."""
    latest = latest_measured(snapshots, "long_short_ratio")
    if latest is None:
        return None
    deviation = abs(float(latest["long_short_ratio"]) - 1.0)
    return _clamp(deviation * 100)


def cross_market_squeeze_score(snapshots: list[dict]) -> float | None:
    """Composite: extreme funding + OI surge + liquidation imbalance = squeeze setup.
    This is the primary M5 detection signal.

    Only the parts that were measured take part; their weights are renormalized so an unmeasured
    part cannot pull the composite towards a calm reading.
    """
    if len(snapshots) < 10:
        return None
    parts = [
        (value, weight)
        for value, weight in (
            (funding_rate_zscore(snapshots), 0.30),
            (basis_zscore(snapshots), 0.25),
            (oi_surge_score(snapshots), 0.25),
            (liquidation_imbalance(snapshots), 0.20),
        )
        if value is not None
    ]
    if not parts:
        return None
    total_weight = sum(weight for _, weight in parts)
    return _clamp(sum(value * weight for value, weight in parts) / total_weight)


def compute_cross_market_features(snapshots: list[dict]) -> dict[str, float]:
    """Measured Layer E features; a feature whose inputs were never published is omitted."""
    computed = {
        "funding_rate_zscore": funding_rate_zscore(snapshots),
        "basis_zscore": basis_zscore(snapshots),
        "oi_surge_score": oi_surge_score(snapshots),
        "liquidation_imbalance": liquidation_imbalance(snapshots),
        "long_short_extreme": long_short_extreme(snapshots),
        "cross_market_squeeze_score": cross_market_squeeze_score(snapshots),
    }
    return {key: value for key, value in computed.items() if value is not None}
