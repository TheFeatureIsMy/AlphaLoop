"""Manipulation scoring engine — aggregates features into sub-scores."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.services.manipulation.features import PRICE_FEATURE_KEYS


@dataclass
class ManipulationResult:
    symbol: str
    timeframe: str
    manipulation_score: float = 0.0
    stop_hunt_score: float = 0.0
    pump_dump_score: float = 0.0
    liquidity_trap_score: float = 0.0
    holder_concentration_score: float = 0.0
    funding_squeeze_score: float = 0.0
    risk_level: str = "low"
    features: dict[str, float] = field(default_factory=dict)
    reasoning: str = ""
    data_quality: dict[str, bool] = field(default_factory=dict)

    def to_scores_dict(self) -> dict[str, float]:
        return {
            "manipulation_score": self.manipulation_score,
            "stop_hunt_score": self.stop_hunt_score,
            "pump_dump_score": self.pump_dump_score,
            "liquidity_trap_score": self.liquidity_trap_score,
            "holder_concentration_score": self.holder_concentration_score,
            "funding_squeeze_score": self.funding_squeeze_score,
        }


def _weighted_avg(values: list[tuple[float, float]]) -> float:
    total_weight = sum(w for _, w in values)
    if total_weight == 0:
        return 0.0
    return sum(v * w for v, w in values) / total_weight


def _risk_level(score: float) -> str:
    if score >= 80:
        return "extreme"
    if score >= 60:
        return "high"
    if score >= 40:
        return "medium"
    return "low"


def _measured_avg(
    features: dict[str, float], weights: tuple[tuple[str, float], ...]
) -> tuple[float, bool]:
    """Weighted average over the features that were measured, and whether any of them was."""
    parts = [(features[key], weight) for key, weight in weights if key in features]
    if not parts:
        return 0.0, False
    return _weighted_avg(parts), True


def compute_manipulation_scores(
    features: dict[str, float],
    symbol: str = "",
    timeframe: str = "1h",
    cross_market_features: dict[str, float] | None = None,
    orderbook_features: dict[str, float] | None = None,
    onchain_features: dict[str, float] | None = None,
    social_features: dict[str, float] | None = None,
) -> ManipulationResult:
    stop_hunt, stop_hunt_known = _measured_avg(features, (
        ("wick_ratio_up", 0.3),
        ("wick_ratio_down", 0.3),
        ("volume_zscore", 0.2),
        ("pinbar_score", 0.2),
    ))

    pump_dump, pump_dump_known = _measured_avg(features, (
        ("pump_then_dump", 0.5),
        ("volume_price_divergence", 0.3),
        ("volume_zscore", 0.2),
    ))

    liquidity_trap, liquidity_trap_known = _measured_avg(features, (
        ("price_range_spike", 0.4),
        ("volume_zscore", 0.3),
        ("dump_then_recover", 0.3),
    ))

    cm = cross_market_features or {}
    ob = orderbook_features or {}
    oc = onchain_features or {}
    sc = social_features or {}

    squeeze_known = "cross_market_squeeze_score" in cm
    funding_squeeze = cm.get("cross_market_squeeze_score", 0.0) if squeeze_known else 0.0
    # Only the components that were actually measured take part: an unmeasured component must not
    # dilute the average towards a calm reading.
    holder_parts = [
        (oc[key], weight)
        for key, weight in (
            ("holder_concentration_score", 0.50),
            ("holder_concentration_delta", 0.20),
            ("exchange_inflow_zscore", 0.20),
            ("whale_activity_score", 0.10),
        )
        if key in oc
    ]
    holder_known = bool(holder_parts)
    holder_conc = _weighted_avg(holder_parts) if holder_known else 0.0
    spoof_known = "spoof_score" in ob

    price_weight = 0.22 if squeeze_known else 0.30
    trap_weight = 0.18 if squeeze_known else 0.25
    components: list[tuple[float, float]] = []
    if stop_hunt_known:
        components.append((stop_hunt, price_weight))
    if pump_dump_known:
        components.append((pump_dump, price_weight))
    if liquidity_trap_known:
        components.append((liquidity_trap, trap_weight))
    if squeeze_known:
        components.append((funding_squeeze, 0.25))
    if holder_known:
        components.append((holder_conc, 0.15))
    # A measured spoof score of 0 is a real reading and takes no part, exactly as before.
    if spoof_known and ob["spoof_score"] > 0:
        components.append((ob["spoof_score"], 0.10))

    assessed = bool(components)
    overall = _weighted_avg(components)
    risk = _risk_level(overall) if assessed else "unassessed"

    reasons = []
    if stop_hunt_known and stop_hunt > 60:
        reasons.append(f"stop_hunt elevated ({stop_hunt:.0f})")
    if pump_dump_known and pump_dump > 60:
        reasons.append(f"pump_dump pattern detected ({pump_dump:.0f})")
    if liquidity_trap_known and liquidity_trap > 60:
        reasons.append(f"liquidity trap signals ({liquidity_trap:.0f})")
    if squeeze_known and funding_squeeze > 50:
        reasons.append(f"cross-market squeeze detected ({funding_squeeze:.0f})")
    if holder_known and holder_conc > 50:
        reasons.append(f"on-chain holder concentration elevated ({holder_conc:.0f})")
    if spoof_known and ob["spoof_score"] > 50:
        reasons.append(f"orderbook spoofing elevated ({ob['spoof_score']:.0f})")
    if not reasons:
        reasons.append(
            "no significant manipulation signals" if assessed
            else "no manipulation layer could be measured"
        )

    return ManipulationResult(
        symbol=symbol,
        timeframe=timeframe,
        manipulation_score=round(overall, 1),
        stop_hunt_score=round(stop_hunt, 1),
        pump_dump_score=round(pump_dump, 1),
        liquidity_trap_score=round(liquidity_trap, 1),
        holder_concentration_score=round(holder_conc, 1),
        funding_squeeze_score=round(funding_squeeze, 1),
        risk_level=risk,
        features=features,
        reasoning="; ".join(reasons),
        data_quality={
            "layer_a": any(key in features for key in PRICE_FEATURE_KEYS),
            "layer_b": bool(ob),
            "layer_c": bool(oc),
            "layer_d": bool(sc),
            "layer_e": bool(cm),
            # Component-level measurement flags; `component_flags` marks rows that carry them, so a
            # row persisted before they existed keeps its old reading instead of looking unmeasured.
            "component_flags": True,
            "stop_hunt": stop_hunt_known,
            "pump_dump": pump_dump_known,
            "liquidity_trap": liquidity_trap_known,
            "holder_concentration": holder_known,
            "funding_squeeze": squeeze_known,
            "spoofing": spoof_known,
            "assessed": assessed,
        },
    )
