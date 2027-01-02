"""Strict LLM Opinion/Probability <-> Deterministic Sizing Decoupling Layer.

Hard architectural invariant (2027-01-02):
    NO LLM output may carry quantity, notional, stake, share count, or leverage
    into the order path. Every opinion payload is recursively stripped of sizing
    keys before entering deterministic mathematical sizing and risk firewall checks.

Supports two trading paradigms:
  1. Directional markets (Crypto / US Equities / FX):
     Sanitized ResearchOpinion (Rating + Confidence + Risk Veto)
       -> conviction * confidence * volatility-target scaling
       -> R-multiple compute_position_size() + AccountRiskFirewall check.
  2. Prediction markets (Polymarket CLOB):
     Sanitized EventProbabilityOpinion (calibrated p_est + Confidence + Risk Veto)
       -> net edge vs CLOB bid/ask + fee
       -> fractional-Kelly * confidence, capped by max event exposure & book depth
       -> AccountRiskFirewall check.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.position_sizer import PositionSizeResult, compute_position_size

logger = logging.getLogger(__name__)

FORBIDDEN_LLM_SIZING_KEYS: frozenset[str] = frozenset(
    {
        "qty",
        "quantity",
        "size",
        "position_size",
        "notional",
        "notional_usd",
        "amount",
        "stake",
        "stake_amount",
        "usd",
        "dollar_amount",
        "leverage",
        "contracts",
        "shares",
        "order_value",
        "allocation_usd",
        "order_qty",
        "target_qty",
        "max_qty",
        "budget",
        "capital_usd",
    }
)

_RATING_CONVICTION: dict[str, tuple[str | None, float]] = {
    "buy": ("buy", 1.0),
    "strong_buy": ("buy", 1.0),
    "overweight": ("buy", 0.5),
    "hold": (None, 0.0),
    "neutral": (None, 0.0),
    "underweight": ("sell", 0.5),
    "sell": ("sell", 1.0),
    "strong_sell": ("sell", 1.0),
}

_CANONICAL_RATING: dict[str, str] = {
    "buy": "Buy",
    "strong_buy": "Buy",
    "overweight": "Overweight",
    "hold": "Hold",
    "neutral": "Hold",
    "underweight": "Underweight",
    "sell": "Sell",
    "strong_sell": "Sell",
}


def strip_forbidden_sizing_fields(payload: Any, _prefix: str = "") -> tuple[Any, list[str]]:
    """Recursively strip all forbidden order-sizing keys from any LLM-produced structure."""
    stripped: list[str] = []
    if isinstance(payload, dict):
        clean: dict[str, Any] = {}
        for k, v in payload.items():
            key_str = str(k)
            key_norm = key_str.strip().lower()
            full_path = f"{_prefix}.{key_str}" if _prefix else key_str
            if key_norm in FORBIDDEN_LLM_SIZING_KEYS:
                stripped.append(full_path)
                continue
            sub_clean, sub_stripped = strip_forbidden_sizing_fields(v, full_path)
            clean[key_str] = sub_clean
            stripped.extend(sub_stripped)
        return clean, stripped
    if isinstance(payload, list):
        clean_list: list[Any] = []
        for idx, item in enumerate(payload):
            sub_clean, sub_stripped = strip_forbidden_sizing_fields(item, f"{_prefix}[{idx}]")
            clean_list.append(sub_clean)
            stripped.extend(sub_stripped)
        return clean_list, stripped
    return payload, stripped


def _clamp_unit(value: Any, default: float = 0.5) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return max(0.0, min(1.0, v))


@dataclass(frozen=True)
class ResearchOpinion:
    symbol: str
    rating: str  # Buy | Overweight | Hold | Underweight | Sell
    confidence: float  # [0.0, 1.0]
    thesis: str = ""
    bull_case: str = ""
    bear_case: str = ""
    risk_veto: bool = False
    risk_veto_reason: str = ""
    stripped_forbidden_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class EventProbabilityOpinion:
    market_id: str
    question: str
    outcome: str  # YES | NO
    estimated_prob: float  # calibrated probability of YES outcome in [0.01, 0.99]
    confidence: float  # [0.0, 1.0]
    thesis: str = ""
    risk_veto: bool = False
    risk_veto_reason: str = ""
    sources: tuple[str, ...] = ()
    stripped_forbidden_fields: tuple[str, ...] = ()


@dataclass
class OpinionSizedDecision:
    allowed: bool
    reason_code: str
    opinion: ResearchOpinion
    side: str | None
    conviction_weight: float
    vol_scalar: float
    effective_risk_pct: float
    recommended_qty: float
    notional_value: float
    position_size: PositionSizeResult | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason_code": self.reason_code,
            "symbol": self.opinion.symbol,
            "rating": self.opinion.rating,
            "confidence": round(self.opinion.confidence, 4),
            "risk_veto": self.opinion.risk_veto,
            "risk_veto_reason": self.opinion.risk_veto_reason,
            "stripped_forbidden_fields": list(self.opinion.stripped_forbidden_fields),
            "side": self.side,
            "conviction_weight": round(self.conviction_weight, 4),
            "vol_scalar": round(self.vol_scalar, 4),
            "effective_risk_pct": round(self.effective_risk_pct, 4),
            "recommended_qty": self.recommended_qty,
            "notional_value": round(self.notional_value, 2),
            "position_size": self.position_size.to_dict() if self.position_size is not None else None,
            "warnings": list(self.warnings),
        }


@dataclass
class PolymarketEdgeSizeResult:
    allowed: bool
    reason_code: str
    market_id: str
    chosen_outcome: str | None  # "YES" | "NO" | None
    estimated_prob_yes: float
    side_prob: float | None
    market_ask: float | None
    effective_entry_price: float | None
    net_edge_bps: float
    full_kelly_pct: float
    applied_kelly_pct: float
    recommended_notional_usd: float
    recommended_shares: float
    depth_utilization_pct: float | None
    stripped_forbidden_fields: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason_code": self.reason_code,
            "market_id": self.market_id,
            "chosen_outcome": self.chosen_outcome,
            "estimated_prob_yes": round(self.estimated_prob_yes, 4),
            "side_prob": round(self.side_prob, 4) if self.side_prob is not None else None,
            "market_ask": round(self.market_ask, 4) if self.market_ask is not None else None,
            "effective_entry_price": round(self.effective_entry_price, 4) if self.effective_entry_price is not None else None,
            "net_edge_bps": round(self.net_edge_bps, 1),
            "full_kelly_pct": round(self.full_kelly_pct, 2),
            "applied_kelly_pct": round(self.applied_kelly_pct, 2),
            "recommended_notional_usd": round(self.recommended_notional_usd, 2),
            "recommended_shares": self.recommended_shares,
            "depth_utilization_pct": round(self.depth_utilization_pct, 2) if self.depth_utilization_pct is not None else None,
            "stripped_forbidden_fields": list(self.stripped_forbidden_fields),
            "warnings": list(self.warnings),
        }


def sanitize_llm_opinion(raw: dict[str, Any], *, default_symbol: str = "") -> ResearchOpinion:
    """Sanitize a raw LLM/TradingAgents dictionary into a strictly sizing-free ResearchOpinion."""
    clean, stripped = strip_forbidden_sizing_fields(raw if isinstance(raw, dict) else {})
    if stripped:
        logger.warning("Stripped forbidden LLM sizing fields from research opinion: %s", stripped)

    raw_rating = str(clean.get("rating") or "Hold").strip().lower().replace(" ", "_")
    canonical_rating = _CANONICAL_RATING.get(raw_rating, "Hold")
    symbol = str(clean.get("symbol") or default_symbol).strip().upper()
    confidence = _clamp_unit(clean.get("confidence"), default=0.5)
    risk_veto = bool(clean.get("risk_veto", False))

    return ResearchOpinion(
        symbol=symbol,
        rating=canonical_rating,
        confidence=confidence,
        thesis=str(clean.get("thesis") or clean.get("final_decision") or "")[:2000],
        bull_case=str(clean.get("bull_case") or "")[:1000],
        bear_case=str(clean.get("bear_case") or "")[:1000],
        risk_veto=risk_veto,
        risk_veto_reason=str(clean.get("risk_veto_reason") or "")[:300],
        stripped_forbidden_fields=tuple(stripped),
    )


def sanitize_event_probability_opinion(raw: dict[str, Any], *, default_market_id: str = "") -> EventProbabilityOpinion:
    """Sanitize a raw LLM/Agent dictionary into a strictly sizing-free EventProbabilityOpinion."""
    clean, stripped = strip_forbidden_sizing_fields(raw if isinstance(raw, dict) else {})
    if stripped:
        logger.warning("Stripped forbidden LLM sizing fields from Polymarket opinion: %s", stripped)

    raw_prob = clean.get("estimated_prob", clean.get("probability", 0.5))
    try:
        p = float(raw_prob)
        if p > 1.0 and p <= 100.0:
            p = p / 100.0
    except (TypeError, ValueError):
        p = 0.5
    if not math.isfinite(p):
        p = 0.5
    p = max(0.01, min(0.99, p))

    outcome = str(clean.get("outcome") or "YES").strip().upper()
    if outcome not in ("YES", "NO"):
        outcome = "YES"

    raw_sources = clean.get("sources")
    sources = tuple(str(s) for s in raw_sources[:10]) if isinstance(raw_sources, list) else ()

    return EventProbabilityOpinion(
        market_id=str(clean.get("market_id") or default_market_id).strip(),
        question=str(clean.get("question") or "")[:500],
        outcome=outcome,
        estimated_prob=p,
        confidence=_clamp_unit(clean.get("confidence"), default=0.5),
        thesis=str(clean.get("thesis") or "")[:2000],
        risk_veto=bool(clean.get("risk_veto", False)),
        risk_veto_reason=str(clean.get("risk_veto_reason") or "")[:300],
        sources=sources,
        stripped_forbidden_fields=tuple(stripped),
    )


def size_from_research_opinion(
    raw_opinion: dict[str, Any],
    *,
    symbol: str,
    entry_price: float,
    stop_loss: float,
    account_equity: float,
    take_profit: float | None = None,
    base_risk_pct: float = 1.0,
    max_risk_pct: float = 2.0,
    max_position_pct: float = 35.0,
    leverage: float = 1.0,
    realized_annual_vol: float | None = None,
    target_annual_vol: float = 0.25,
    tenant_id: int | None = None,
    check_firewall: bool = True,
) -> OpinionSizedDecision:
    """Deterministically size a Crypto/FX/Equity position from a sanitized LLM ResearchOpinion."""
    opinion = sanitize_llm_opinion(raw_opinion, default_symbol=symbol)
    warnings: list[str] = []
    if opinion.stripped_forbidden_fields:
        warnings.append(f"Ignored forbidden LLM sizing fields: {', '.join(opinion.stripped_forbidden_fields)}")

    if check_firewall and bool(AccountRiskFirewall.current_locks(tenant_id=tenant_id)):
        return OpinionSizedDecision(
            allowed=False,
            reason_code="risk_firewall_manual_block",
            opinion=opinion,
            side=None,
            conviction_weight=0.0,
            vol_scalar=1.0,
            effective_risk_pct=0.0,
            recommended_qty=0.0,
            notional_value=0.0,
            warnings=warnings,
        )

    if opinion.risk_veto:
        return OpinionSizedDecision(
            allowed=False,
            reason_code="risk_agent_veto",
            opinion=opinion,
            side=None,
            conviction_weight=0.0,
            vol_scalar=1.0,
            effective_risk_pct=0.0,
            recommended_qty=0.0,
            notional_value=0.0,
            warnings=warnings,
        )

    side, conviction = _RATING_CONVICTION.get(opinion.rating.lower(), (None, 0.0))
    if side is None or conviction <= 0.0 or opinion.confidence <= 0.0:
        return OpinionSizedDecision(
            allowed=False,
            reason_code="neutral_or_zero_confidence",
            opinion=opinion,
            side=None,
            conviction_weight=conviction,
            vol_scalar=1.0,
            effective_risk_pct=0.0,
            recommended_qty=0.0,
            notional_value=0.0,
            warnings=warnings,
        )

    if realized_annual_vol is not None and realized_annual_vol > 1e-6 and target_annual_vol > 0:
        vol_scalar = min(1.5, max(0.25, float(target_annual_vol) / float(realized_annual_vol)))
    else:
        vol_scalar = 1.0

    effective_risk_pct = min(
        float(max_risk_pct),
        max(0.01, float(base_risk_pct) * conviction * opinion.confidence * vol_scalar),
    )

    pos = compute_position_size(
        symbol=opinion.symbol or symbol,
        side=side,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        account_equity=account_equity,
        risk_pct=effective_risk_pct,
        leverage=leverage,
        max_position_pct=max_position_pct,
    )
    warnings.extend(pos.warnings)
    return OpinionSizedDecision(
        allowed=pos.recommended_qty > 0.0,
        reason_code="sized_deterministically" if pos.recommended_qty > 0.0 else "below_minimum_lot",
        opinion=opinion,
        side=side,
        conviction_weight=conviction,
        vol_scalar=vol_scalar,
        effective_risk_pct=effective_risk_pct,
        recommended_qty=pos.recommended_qty,
        notional_value=pos.notional_value,
        position_size=pos,
        warnings=warnings,
    )


def size_polymarket_event_opinion(
    raw_opinion: dict[str, Any],
    *,
    market_id: str,
    yes_bid: float,
    yes_ask: float,
    account_equity: float,
    yes_depth_usd: float,
    no_depth_usd: float | None = None,
    fee_bps: float = 20.0,
    kelly_fraction: float = 0.25,
    min_edge_bps: float = 300.0,
    max_event_exposure_pct: float = 5.0,
    max_book_depth_share: float = 0.20,
    tenant_id: int | None = None,
    check_firewall: bool = True,
) -> PolymarketEdgeSizeResult:
    """Deterministically size a Polymarket CLOB binary order using fractional-Kelly & depth cap."""
    opinion = sanitize_event_probability_opinion(raw_opinion, default_market_id=market_id)
    stripped = list(opinion.stripped_forbidden_fields)
    warnings: list[str] = []
    if stripped:
        warnings.append(f"Ignored forbidden LLM sizing fields: {', '.join(stripped)}")

    if account_equity <= 0:
        raise ValueError("account_equity must be > 0")
    if not (0.0 < yes_bid <= yes_ask < 1.0):
        raise ValueError("yes_bid and yes_ask must satisfy 0 < yes_bid <= yes_ask < 1")

    def _blocked(reason: str, *, edge_bps: float = 0.0) -> PolymarketEdgeSizeResult:
        return PolymarketEdgeSizeResult(
            allowed=False,
            reason_code=reason,
            market_id=opinion.market_id or market_id,
            chosen_outcome=None,
            estimated_prob_yes=opinion.estimated_prob,
            side_prob=None,
            market_ask=None,
            effective_entry_price=None,
            net_edge_bps=edge_bps,
            full_kelly_pct=0.0,
            applied_kelly_pct=0.0,
            recommended_notional_usd=0.0,
            recommended_shares=0.0,
            depth_utilization_pct=None,
            stripped_forbidden_fields=stripped,
            warnings=warnings,
        )

    if check_firewall and bool(AccountRiskFirewall.current_locks(tenant_id=tenant_id)):
        return _blocked("risk_firewall_manual_block")
    if opinion.risk_veto:
        return _blocked("risk_agent_veto")
    if opinion.confidence <= 0.0:
        return _blocked("zero_confidence")

    fee_mult = 1.0 + max(0.0, float(fee_bps)) / 10_000.0
    p_yes = opinion.estimated_prob
    p_no = 1.0 - p_yes

    q_yes_eff = min(0.999, float(yes_ask) * fee_mult)
    no_ask = max(0.001, 1.0 - float(yes_bid))
    q_no_eff = min(0.999, no_ask * fee_mult)

    edge_yes = p_yes - q_yes_eff
    edge_no = p_no - q_no_eff

    if edge_yes >= edge_no:
        chosen = "YES"
        p_side, ask_px, q_eff, net_edge = p_yes, float(yes_ask), q_yes_eff, edge_yes
        avail_depth = max(0.0, float(yes_depth_usd))
    else:
        chosen = "NO"
        p_side, ask_px, q_eff, net_edge = p_no, no_ask, q_no_eff, edge_no
        avail_depth = max(0.0, float(no_depth_usd if no_depth_usd is not None else yes_depth_usd))

    edge_bps = net_edge * 10_000.0
    if edge_bps < float(min_edge_bps):
        return _blocked("insufficient_net_edge", edge_bps=edge_bps)

    if avail_depth <= 0.0:
        return _blocked("zero_book_depth", edge_bps=edge_bps)

    full_kelly = max(0.0, net_edge / max(1.0 - q_eff, 1e-6))
    k_frac = max(0.0, min(1.0, float(kelly_fraction)))
    raw_alloc = k_frac * opinion.confidence * full_kelly
    cap_alloc = max(0.0, min(1.0, float(max_event_exposure_pct) / 100.0))
    applied_alloc = min(raw_alloc, cap_alloc)
    if raw_alloc > cap_alloc:
        warnings.append(f"Capped allocation at max_event_exposure_pct={max_event_exposure_pct:.1f}%")

    notional_by_kelly = account_equity * applied_alloc
    depth_cap_usd = avail_depth * max(0.0, min(1.0, float(max_book_depth_share)))
    notional_usd = min(notional_by_kelly, depth_cap_usd)
    if notional_by_kelly > depth_cap_usd:
        warnings.append(f"Capped by CLOB book depth ({max_book_depth_share * 100:.0f}% of ${avail_depth:,.2f})")

    shares = math.floor((notional_usd / q_eff) * 100.0) / 100.0
    actual_notional = shares * q_eff
    depth_util_pct = (actual_notional / avail_depth) * 100.0 if avail_depth > 0 else None

    return PolymarketEdgeSizeResult(
        allowed=shares > 0.0,
        reason_code="sized_deterministically" if shares > 0.0 else "below_minimum_shares",
        market_id=opinion.market_id or market_id,
        chosen_outcome=chosen,
        estimated_prob_yes=p_yes,
        side_prob=p_side,
        market_ask=ask_px,
        effective_entry_price=q_eff,
        net_edge_bps=edge_bps,
        full_kelly_pct=full_kelly * 100.0,
        applied_kelly_pct=applied_alloc * 100.0,
        recommended_notional_usd=actual_notional,
        recommended_shares=shares,
        depth_utilization_pct=depth_util_pct,
        stripped_forbidden_fields=stripped,
        warnings=warnings,
    )
