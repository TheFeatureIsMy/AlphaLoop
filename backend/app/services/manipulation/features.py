"""OHLCV-derived manipulation features — Layer A pure computation.

Every feature returns None when the candles could not support the statistic: an unsatisfied
window, or a denominator the series does not define. None means "not measurable", never "calm",
so `compute_all_features` drops the key instead of publishing a 0.0 reading.
"""
from __future__ import annotations

import math
from typing import Any

PRICE_FEATURE_KEYS: tuple[str, ...] = (
    "wick_ratio_up",
    "wick_ratio_down",
    "volume_zscore",
    "price_range_spike",
    "pump_then_dump",
    "dump_then_recover",
    "pinbar_score",
    "volume_price_divergence",
    "consolidation_score",
    "breakout_velocity",
    "distribution_signature",
)


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def wick_ratio_up(candles: list[dict[str, Any]], window: int = 5) -> float | None:
    if len(candles) < window:
        return None
    ratios = []
    for c in candles[-window:]:
        high, close, open_ = c["high"], c["close"], c["open"]
        body_size = abs(close - open_)
        upper_wick = high - max(close, open_)
        if body_size == 0:
            # A wick over a zero body has no finite ratio; only a candle with no wick at all is a 0.
            if upper_wick == 0:
                ratios.append(0.0)
            continue
        ratios.append(upper_wick / body_size)
    if not ratios:
        return None
    return _clamp(min(sum(ratios) / len(ratios) * 20, 100))


def wick_ratio_down(candles: list[dict[str, Any]], window: int = 5) -> float | None:
    if len(candles) < window:
        return None
    ratios = []
    for c in candles[-window:]:
        low, close, open_ = c["low"], c["close"], c["open"]
        body_size = abs(close - open_)
        lower_wick = min(close, open_) - low
        if body_size == 0:
            if lower_wick == 0:
                ratios.append(0.0)
            continue
        ratios.append(lower_wick / body_size)
    if not ratios:
        return None
    return _clamp(min(sum(ratios) / len(ratios) * 20, 100))


def volume_zscore(candles: list[dict[str, Any]], window: int = 20) -> float | None:
    if len(candles) < window + 1:
        return None
    volumes = [c["volume"] for c in candles[-(window + 1):]]
    hist = volumes[:-1]
    latest = volumes[-1]
    mean = sum(hist) / len(hist)
    var = sum((v - mean) ** 2 for v in hist) / len(hist)
    std = math.sqrt(var) if var > 0 else 0.0
    if std == 0:
        # A flat history has no σ to scale by: no deviation is a real 0, a deviation against a
        # zero baseline cannot be scaled at all.
        if latest == mean:
            return 0.0
        if mean <= 0:
            return None
        return _clamp(min(abs(latest / mean - 1.0) * 20, 100))
    z = (latest - mean) / std
    return _clamp(min(abs(z) * 20, 100))


def price_range_spike(candles: list[dict[str, Any]], window: int = 20) -> float | None:
    if len(candles) < window + 1:
        return None
    ranges = []
    for c in candles[-(window + 1):]:
        close = c["close"]
        if close <= 0:
            # A range cannot be expressed as a fraction of a non-positive close.
            return None
        ranges.append((c["high"] - c["low"]) / close)
    hist = ranges[:-1]
    latest = ranges[-1]
    mean = sum(hist) / len(hist)
    if mean == 0:
        # Every historical bar was flat: a flat latest bar is a real 0, any range is unbounded.
        return 0.0 if latest == 0 else None
    ratio = latest / mean
    return _clamp(min((ratio - 1) * 30, 100))


def pump_then_dump(candles: list[dict[str, Any]], window: int = 5) -> float | None:
    if len(candles) < window * 2:
        return None
    recent = candles[-(window * 2):]
    first_half = recent[:window]
    second_half = recent[window:]
    up_moves = sum(max(0, c["close"] - c["open"]) for c in first_half)
    down_moves = sum(max(0, c["open"] - c["close"]) for c in second_half)
    avg_close = sum(c["close"] for c in recent) / len(recent)
    if avg_close <= 0:
        return None
    up_pct = up_moves / avg_close * 100
    down_pct = down_moves / avg_close * 100
    if up_pct > 2 and down_pct > 2:
        score = min((up_pct + down_pct) * 5, 100)
        return _clamp(score)
    return 0.0


def dump_then_recover(candles: list[dict[str, Any]], window: int = 5) -> float | None:
    if len(candles) < window * 2:
        return None
    recent = candles[-(window * 2):]
    first_half = recent[:window]
    second_half = recent[window:]
    down_moves = sum(max(0, c["open"] - c["close"]) for c in first_half)
    up_moves = sum(max(0, c["close"] - c["open"]) for c in second_half)
    avg_close = sum(c["close"] for c in recent) / len(recent)
    if avg_close <= 0:
        return None
    down_pct = down_moves / avg_close * 100
    up_pct = up_moves / avg_close * 100
    if down_pct > 2 and up_pct > 2:
        score = min((down_pct + up_pct) * 5, 100)
        return _clamp(score)
    return 0.0


def pinbar_score(candles: list[dict[str, Any]], window: int = 5) -> float | None:
    if len(candles) < window:
        return None
    recent = candles[-window:]
    scores = []
    for c in recent:
        high, low, close, open_ = c["high"], c["low"], c["close"], c["open"]
        total_range = high - low
        if total_range == 0:
            scores.append(0.0)
            continue
        body = abs(close - open_)
        body_ratio = body / total_range
        upper_wick = high - max(close, open_)
        lower_wick = min(close, open_) - low
        max_wick = max(upper_wick, lower_wick)
        min_wick = min(upper_wick, lower_wick)
        if body_ratio < 0.3 and max_wick > min_wick * 1.5:
            wick_ratio = max_wick / total_range
            scores.append(wick_ratio * 100)
        else:
            scores.append(0.0)
    return _clamp(sum(scores) / len(scores))


def volume_price_divergence(candles: list[dict[str, Any]], window: int = 10) -> float | None:
    if len(candles) < window:
        return None
    recent = candles[-window:]
    vol_changes = []
    price_changes = []
    for i in range(1, len(recent)):
        prev, curr = recent[i - 1], recent[i]
        # A percentage change needs a non-zero baseline; such a pair is skipped, not read as 0.
        if prev["volume"] > 0:
            vol_changes.append((curr["volume"] - prev["volume"]) / prev["volume"])
        if prev["close"] > 0:
            price_changes.append((curr["close"] - prev["close"]) / prev["close"])
    if not vol_changes or not price_changes:
        return None
    avg_vol_change = sum(vol_changes) / len(vol_changes)
    avg_price_change = sum(price_changes) / len(price_changes)
    if avg_vol_change > 0.1 and abs(avg_price_change) < 0.01:
        return _clamp(avg_vol_change * 100)
    if avg_vol_change > 0.1 and avg_price_change < -0.01:
        return _clamp((avg_vol_change + abs(avg_price_change)) * 80)
    return 0.0


def consolidation_score(candles: list[dict[str, Any]], window: int = 20) -> float | None:
    """Price compression indicator — building position (accumulation) signal.
    High score = price range narrowing + volume declining."""
    if len(candles) < window:
        return None
    half = window // 2
    if half == 0:
        return None
    recent = candles[-window:]
    ranges = []
    for c in recent:
        if c["close"] <= 0:
            return None
        ranges.append((c["high"] - c["low"]) / c["close"])
    volumes = [c["volume"] for c in recent]

    first_half_range = sum(ranges[:half]) / half
    second_half_range = sum(ranges[half:]) / half
    if first_half_range == 0 and second_half_range != 0:
        # Contraction against a zero baseline is unbounded, not zero.
        return None
    range_contraction = (
        (first_half_range - second_half_range) / first_half_range if first_half_range > 0 else 0.0
    )

    first_half_vol = sum(volumes[:half]) / half
    second_half_vol = sum(volumes[half:]) / half
    if first_half_vol == 0:
        # No volume baseline to compare the second half against.
        return None
    vol_decline = (first_half_vol - second_half_vol) / first_half_vol

    score = (max(0, range_contraction) * 60 + max(0, vol_decline) * 40)
    return _clamp(score)


def breakout_velocity(candles: list[dict[str, Any]], window: int = 5) -> float | None:
    """Breakout speed indicator — markup phase signal.
    High score = rapid price acceleration with volume surge."""
    if len(candles) < window + 5:
        return None
    recent = candles[-window:]
    prior = candles[-(window + 5):-window]

    if recent[0]["open"] <= 0:
        return None
    price_change = (recent[-1]["close"] - recent[0]["open"]) / recent[0]["open"]

    prior_changes = []
    for c in prior:
        if c["open"] <= 0:
            return None
        prior_changes.append(abs(c["close"] - c["open"]) / c["open"])
    prior_avg_change = sum(prior_changes) / len(prior_changes)

    if prior_avg_change == 0:
        # A motionless prior window cannot scale a move: no move is a real 0, any move is unbounded.
        if price_change != 0:
            return None
        acceleration = 0.0
    else:
        acceleration = abs(price_change) / prior_avg_change

    recent_vol = sum(c["volume"] for c in recent) / len(recent)
    prior_vol = sum(c["volume"] for c in prior) / len(prior)
    if prior_vol == 0:
        # No volume baseline to confirm the breakout against.
        return None
    vol_ratio = recent_vol / prior_vol

    score = min(acceleration * 15, 70) + min((vol_ratio - 1) * 30, 30)
    return _clamp(max(0, score))


def distribution_signature(candles: list[dict[str, Any]], window: int = 10) -> float | None:
    """Distribution phase indicator — high volume but price stagnation or decline.
    High score = volume up but price flat/dropping (smart money exiting)."""
    if len(candles) < window:
        return None
    recent = candles[-window:]

    volumes = [c["volume"] for c in recent]
    vol_mean = sum(volumes) / len(volumes)
    overall_mean = sum(c["volume"] for c in candles) / len(candles)
    if overall_mean <= 0:
        return None
    vol_elevated = vol_mean / overall_mean

    if recent[0]["open"] <= 0:
        return None
    price_change = (recent[-1]["close"] - recent[0]["open"]) / recent[0]["open"]

    highs = [c["high"] for c in recent]
    max_high = max(highs)
    if max_high <= 0:
        return None
    attempts_near_high = sum(1 for h in highs if h > max_high * 0.98)

    score = 0
    if vol_elevated > 1.3 and price_change < 0.02:
        score += min((vol_elevated - 1) * 40, 50)
    if price_change < -0.01:
        score += min(abs(price_change) * 500, 25)
    if attempts_near_high >= 3:
        score += 25

    return _clamp(score)


def compute_all_features(candles: list[dict[str, Any]]) -> dict[str, float]:
    """Measured Layer A features; a feature whose statistic was undefined is omitted, not zeroed."""
    computed = {
        # existing 8 features
        "wick_ratio_up": wick_ratio_up(candles),
        "wick_ratio_down": wick_ratio_down(candles),
        "volume_zscore": volume_zscore(candles),
        "price_range_spike": price_range_spike(candles),
        "pump_then_dump": pump_then_dump(candles),
        "dump_then_recover": dump_then_recover(candles),
        "pinbar_score": pinbar_score(candles),
        "volume_price_divergence": volume_price_divergence(candles),
        # new lifecycle features
        "consolidation_score": consolidation_score(candles),
        "breakout_velocity": breakout_velocity(candles),
        "distribution_signature": distribution_signature(candles),
    }
    return {key: value for key, value in computed.items() if value is not None}
