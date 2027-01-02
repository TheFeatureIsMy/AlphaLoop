"""TradingAgents Adapter — Multi-Agent Bull/Bear Debate + Risk Veto (Sidecar or Local).

Hard invariant: every output passes through ``strip_forbidden_sizing_fields`` so
TradingAgents can NEVER carry quantity, notional, or leverage into the order path.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.opinion_sizing_service import strip_forbidden_sizing_fields

VALID_RATINGS = {"Buy", "Overweight", "Hold", "Underweight", "Sell"}


@dataclass
class TradingAgentsConfig:
    llm_provider: str = "openai"
    deep_think_llm: str = "gpt-5.4"
    quick_think_llm: str = "gpt-5.4-mini"
    max_debate_rounds: int = 1
    max_risk_rounds: int = 1
    output_language: str = "English"
    sidecar_url: str = ""
    sidecar_token: str = ""
    sidecar_timeout_s: float = 90.0

    def to_tradingagents_config(self) -> dict[str, Any]:
        return {
            "llm_provider": self.llm_provider,
            "deep_think_llm": self.deep_think_llm,
            "quick_think_llm": self.quick_think_llm,
            "max_debate_rounds": self.max_debate_rounds,
            "max_risk_discuss_rounds": self.max_risk_rounds,
            "checkpoint_enabled": True,
            "output_language": self.output_language,
        }


def extract_rating(final_decision: str | None) -> str | None:
    if not final_decision:
        return None
    match = re.search(r"\*\*Rating\*\*\s*:\s*(Buy|Overweight|Hold|Underweight|Sell)", final_decision)
    if match:
        return match.group(1)
    for rating in VALID_RATINGS:
        if re.search(rf"\b{rating}\b", final_decision):
            return rating
    return None


def extract_event_probability(text: str | None) -> float | None:
    """Extract calibrated YES event probability (0.01..0.99) from debate decision text."""
    if not text:
        return None
    pct = re.search(r"(?:\*\*Probability\*\*|Probability|Prob|概率)\s*[:：]\s*(\d+(?:\.\d+)?)\s*%", text, re.I)
    if pct:
        val = float(pct.group(1)) / 100.0
        if 0.0 < val < 1.0:
            return round(val, 4)
    dec = re.search(r"(?:\*\*Probability\*\*|Probability|Prob|概率)\s*[:：]\s*(0\.\d+)", text, re.I)
    if dec:
        val = float(dec.group(1))
        if 0.0 < val < 1.0:
            return round(val, 4)
    return None


def _extract_risk_veto(state: dict[str, Any]) -> tuple[bool, str]:
    if state.get("risk_veto") is True:
        return True, str(state.get("risk_veto_reason") or "risk_agent_veto")
    risk_debate = state.get("risk_debate_state") or state.get("risk_debate") or {}
    if isinstance(risk_debate, dict):
        judge = str(risk_debate.get("judge_decision") or "")
        if re.search(r"\b(VETO|REJECT|DO NOT TRADE)\b", judge, re.I):
            return True, judge[:200]
    return False, ""


def normalize_tradingagents_state(state: dict[str, Any]) -> dict[str, Any]:
    """Normalize & sanitize TradingAgents state — strips all forbidden sizing fields."""
    clean_state, stripped = strip_forbidden_sizing_fields(state if isinstance(state, dict) else {})
    final_decision = str(clean_state.get("final_trade_decision") or clean_state.get("final_decision") or "")
    risk_veto, risk_veto_reason = _extract_risk_veto(clean_state)

    raw_conf = clean_state.get("confidence")
    confidence = float(raw_conf) if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool) else 0.6
    confidence = max(0.0, min(1.0, confidence))

    est_prob = clean_state.get("estimated_prob")
    if est_prob is None:
        est_prob = extract_event_probability(final_decision)

    return {
        "rating": clean_state.get("rating") or extract_rating(final_decision),
        "confidence": round(confidence, 4),
        "estimated_prob": est_prob,
        "risk_veto": risk_veto,
        "risk_veto_reason": risk_veto_reason,
        "final_decision": final_decision,
        "market_report": clean_state.get("market_report"),
        "sentiment_report": clean_state.get("sentiment_report"),
        "news_report": clean_state.get("news_report"),
        "fundamentals_report": clean_state.get("fundamentals_report"),
        "investment_debate": clean_state.get("investment_debate_state") or clean_state.get("investment_debate") or {},
        "risk_debate": clean_state.get("risk_debate_state") or clean_state.get("risk_debate") or {},
        "stripped_forbidden_fields": stripped,
    }


def _run_via_sidecar(
    *,
    sidecar_url: str,
    token: str,
    timeout_s: float,
    symbol: str,
    analysis_date: str,
    asset_type: str,
    selected_analysts: list[str],
    config: TradingAgentsConfig,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = {
        "symbol": symbol,
        "analysis_date": analysis_date,
        "asset_type": asset_type,
        "selected_analysts": selected_analysts,
        "config": config.to_tradingagents_config(),
    }
    with httpx.Client(timeout=timeout_s) as client:
        resp = client.post(f"{sidecar_url.rstrip('/')}/v1/analyze", json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    normalized = normalize_tradingagents_state(data)
    normalized["execution_backend"] = "tradingagents_sidecar"
    return normalized


def run_tradingagents_analysis(
    symbol: str,
    analysis_date: str,
    asset_type: str,
    selected_analysts: list[str],
    config: TradingAgentsConfig,
) -> dict[str, Any]:
    """Run multi-agent debate via isolated TradingAgents sidecar (preferred) or local library."""
    sidecar_url = (config.sidecar_url or os.getenv("TRADINGAGENTS_SIDECAR_URL", "")).strip()
    if sidecar_url:
        token = (config.sidecar_token or os.getenv("TRADINGAGENTS_SIDECAR_TOKEN", "")).strip()
        return _run_via_sidecar(
            sidecar_url=sidecar_url,
            token=token,
            timeout_s=config.sidecar_timeout_s,
            symbol=symbol,
            analysis_date=analysis_date,
            asset_type=asset_type,
            selected_analysts=selected_analysts,
            config=config,
        )

    from tradingagents.default_config import DEFAULT_CONFIG
    from tradingagents.graph.trading_graph import TradingAgentsGraph

    runtime_config = DEFAULT_CONFIG.copy()
    runtime_config.update(config.to_tradingagents_config())

    graph = TradingAgentsGraph(
        selected_analysts=selected_analysts,
        debug=False,
        config=runtime_config,
    )
    state, decision = graph.propagate(symbol, analysis_date, asset_type=asset_type)
    normalized = normalize_tradingagents_state(state)
    clean_dec, stripped_dec = strip_forbidden_sizing_fields(decision)
    normalized["processed_decision"] = clean_dec
    if stripped_dec:
        normalized["stripped_forbidden_fields"] = list(
            dict.fromkeys(normalized.get("stripped_forbidden_fields", []) + stripped_dec)
        )
    normalized["execution_backend"] = "tradingagents_local"
    return normalized
