"""Canvas AI generation — multi-turn natural language → StrategyRuleDSL via Agent Copilot Orchestrator.

Zero fake fallbacks:
- Context-aware prompt intent validation (rejects meaningless standalone noise like "测试",
  while allowing concise follow-up replies when multi-turn history or previous_dsl exists).
- Mounts tenant Agent Platform roles (`quant`, `radar_risk`), market Skills (`a-share-t1`,
  `us-hk-equity`, `crypto-perp`, custom tenant skills), and optional live `ResearchToolRegistry`
  `[E#]` grounding.
- Fails closed (HTTP 503 / 502) if no LLM is configured or the upstream LLM call fails.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id, parse_tenant_int
from app.services.llm_service import create_llm_service_from_env
from app.services.research.strategy_copilot_orchestrator import (
    CopilotRequest,
    CopilotTurn,
    run_strategy_copilot,
    validate_strategy_prompt as _validate_strategy_prompt,
)

router = APIRouter(prefix="/api/canvas", tags=["canvas-ai"])


class CanvasChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class CanvasAIGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    symbol: str = "AUTO"
    market: str | None = Field(default=None, max_length=32)
    previous_dsl: dict[str, Any] | None = None
    history: list[CanvasChatTurn] = Field(default_factory=list, max_length=24)
    use_agent_orchestration: bool = True
    provider_name: str | None = Field(default=None, max_length=64)
    model_override: str | None = Field(default=None, max_length=128)


@router.post("/ai-generate")
async def ai_generate(
    body: CanvasAIGenerateRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Generate or refine a StrategyRuleDSL using multi-turn Agent Copilot orchestration."""
    tenant_id = parse_tenant_int(tenant_raw)
    llm = create_llm_service_from_env(tenant_id=tenant_id)
    req = CopilotRequest(
        prompt=body.prompt,
        symbol=body.symbol,
        market=body.market,
        previous_dsl=body.previous_dsl,
        history=[CopilotTurn(role=t.role, content=t.content) for t in body.history],
        use_agent_orchestration=body.use_agent_orchestration,
        provider_name=body.provider_name,
        model_override=body.model_override,
    )
    return await run_strategy_copilot(
        req=req,
        llm=llm,
        db=db,
        tenant_id=tenant_id,
    )
