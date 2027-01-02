"""Isolated TradingAgents Multi-Agent Debate Sidecar.

Keeps heavy LangGraph / TradingAgents dependencies strictly outside AlphaLoop's main backend.
Exposes ``GET /health`` and ``POST /v1/analyze`` matching ``tradingagents_adapter.py``.
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

SIDECAR_TOKEN = os.getenv("TRADINGAGENTS_SIDECAR_TOKEN", "").strip()

try:
    from tradingagents.default_config import DEFAULT_CONFIG  # type: ignore[import-not-found]
    from tradingagents.graph.trading_graph import TradingAgentsGraph  # type: ignore[import-not-found]
    TA_AVAILABLE = True
except Exception:
    TA_AVAILABLE = False

app = FastAPI(title="AlphaLoop TradingAgents Debate Sidecar", version="1.0.0")


class AnalyzeRequest(BaseModel):
    symbol: str
    analysis_date: str
    asset_type: str = "crypto"
    selected_analysts: list[str] = Field(default_factory=lambda: ["market", "news", "sentiment"])
    config: dict[str, Any] = Field(default_factory=dict)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": TA_AVAILABLE, "tradingagents_installed": TA_AVAILABLE}


@app.post("/v1/analyze")
def analyze(body: AnalyzeRequest, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if SIDECAR_TOKEN and authorization != f"Bearer {SIDECAR_TOKEN}":
        raise HTTPException(status_code=401, detail="Invalid bearer token")
    if not TA_AVAILABLE:
        raise HTTPException(status_code=503, detail="tradingagents package is not installed in this container")

    runtime_cfg = DEFAULT_CONFIG.copy()
    runtime_cfg.update(body.config or {})
    graph = TradingAgentsGraph(selected_analysts=body.selected_analysts, debug=False, config=runtime_cfg)
    state, decision = graph.propagate(body.symbol, body.analysis_date, asset_type=body.asset_type)
    out = dict(state or {})
    out["processed_decision"] = decision
    return out
