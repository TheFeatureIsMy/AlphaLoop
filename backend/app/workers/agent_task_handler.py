"""RunAgentTaskHandler — executes configured TradingAgents v3 agent tasks via Command Bus.

Replaces legacy broken tradingagents LangGraph adapter and local CLI sandboxes with
AlphaLoop's native TradingAgents v3 engine (multi-step MCP Tool-Calling + Bull/Bear
debate + CIO Judge + ResearchReport persistence + optional Signal / RAG publishing).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.domain.command import CommandBusCommand
from app.models.agent_signal import AgentProfile
from app.models.research import AIResearchRun
from app.services.llm_service import LLMService
from app.services.research.research_service import ResearchService
from app.services.research.symbol_resolver import resolve_symbol_sync
from app.workers.handlers import CommandHandler

logger = logging.getLogger(__name__)


def _run_coro(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class RunAgentTaskHandler(CommandHandler):
    def execute(self, command: CommandBusCommand, session: Session) -> dict[str, Any]:
        payload = dict(command.payload or {})
        agent_id = payload.get("agent_id")
        raw_symbol = str(payload.get("symbol") or "BTC/USDT").strip()
        raw_market = str(payload.get("asset_type") or "all").strip()
        resolved_sym, resolved_mkt = resolve_symbol_sync(raw_symbol, raw_market)
        if not resolved_sym:
            resolved_sym = raw_symbol.upper() or "BTC/USDT"
        if not resolved_mkt or resolved_mkt == "all":
            resolved_mkt = raw_market if raw_market and raw_market != "all" else "crypto"

        analysis_date_raw = str(payload.get("analysis_date") or datetime.now(timezone.utc).date().isoformat())
        try:
            parsed_date = date.fromisoformat(analysis_date_raw[:10])
        except ValueError:
            parsed_date = datetime.now(timezone.utc).date()

        agent_name = str(payload.get("agent_name") or f"Agent #{agent_id or 'auto'}")
        user_prompt = str(
            payload.get("prompt")
            or f"由编排台 [{agent_name}] 发起对 {resolved_sym} 的结构化多智体投研巡检与风险评估"
        )
        llm_provider = payload.get("llm_provider") or None
        if llm_provider == "ollama":
            # Never force local ollama on cloud deployments; let LLMService pick active tenant LLM
            llm_provider = None
        output_target = str(payload.get("output_target") or "inbox").strip().lower()
        tenant_id = command.tenant_id if command.tenant_id is not None else payload.get("tenant_id")
        if tenant_id is not None:
            try:
                tenant_id = int(tenant_id)
            except (TypeError, ValueError):
                tenant_id = None

        run = AIResearchRun(
            symbol=resolved_sym.upper(),
            asset_type=resolved_mkt,
            analysis_date=parsed_date,
            provider="tradingagents_v3",
            runtime_config={
                "version": "v2",
                "source": "agent_platform",
                "agent_id": agent_id,
                "agent_name": agent_name,
                "user_prompt": user_prompt,
                "timeframe": str(payload.get("timeframe") or "1d"),
                "llm_provider": llm_provider,
                "selected_analysts": payload.get("selected_analysts") or ["market", "social", "news", "fundamentals"],
                "max_debate_rounds": int(payload.get("max_debate_rounds") or 1),
                "max_risk_rounds": int(payload.get("max_risk_rounds") or 1),
            },
            status="pending",
        )
        session.add(run)
        session.flush()

        llm_svc = LLMService(tenant_id=tenant_id)
        research_svc = ResearchService(session, llm_svc)

        report = _run_coro(
            research_svc.execute_research(
                run=run,
                symbol=run.symbol,
                market=run.asset_type,
                timeframe=str(payload.get("timeframe") or "1d"),
                analysis_date=parsed_date.isoformat(),
                selected_analysts=payload.get("selected_analysts") or ["market", "social", "news", "fundamentals"],
                user_prompt=user_prompt,
                llm_provider=llm_provider,
                max_debate_rounds=int(payload.get("max_debate_rounds") or 1),
                max_risk_rounds=int(payload.get("max_risk_rounds") or 1),
            )
        )

        published_signal_id = None
        saved_rag_doc_id = None

        if output_target == "signals":
            try:
                from app.routers.ai_research import publish_research_signal

                sig = publish_research_signal(run.id, session)
                published_signal_id = getattr(sig, "id", None)
            except Exception as exc:
                logger.warning("Agent task %s signal publish skipped: %s", command.id, exc)
        elif output_target == "growth":
            try:
                from app.routers.ai_research import save_research_run_to_rag

                rag_res = save_research_run_to_rag(
                    run.id,
                    db=session,
                    tenant_raw=str(tenant_id) if tenant_id is not None else None,
                )
                saved_rag_doc_id = rag_res.get("doc_id")
            except Exception as exc:
                logger.warning("Agent task %s RAG archival skipped: %s", command.id, exc)

        if agent_id is not None:
            profile = session.get(AgentProfile, int(agent_id))
            if profile is not None:
                profile.last_heartbeat_at = datetime.now(timezone.utc)

        result_summary = {
            "agent_id": agent_id,
            "agent_name": agent_name,
            "research_run_id": run.id,
            "symbol": run.symbol,
            "market": run.asset_type,
            "rating": report.rating,
            "direction": report.direction,
            "confidence": report.confidence,
            "summary": (report.summary or "")[:360],
            "output_target": output_target,
            "published_signal_id": published_signal_id,
            "saved_rag_doc_id": saved_rag_doc_id,
        }
        command.payload = {**payload, "result": result_summary}
        session.flush()
        return result_summary
