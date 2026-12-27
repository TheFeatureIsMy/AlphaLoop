"""AI Research router — v1 legacy endpoints + v2 structured research pipeline.

v2 endpoints produce ResearchReport → SignalCandidate → StrategyDraft
with full ProviderTrace and human confirmation flow.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.security.deps import get_current_tenant_id
from app.models.research import AIResearchRun
from app.models.research_v2 import (
    ResearchReport as ResearchReportModel,
    SignalCandidate as SignalCandidateModel,
    StrategyDraft as StrategyDraftModel,
)
from app.schemas.research import AIResearchRunCreate, AIResearchRunResponse
from app.schemas.research_v2 import (
    ConfirmDraftResponse,
    GenerateDraftRequest,
    ResearchReportResponse,
    ResearchRunCreateV2,
    ResolveTargetRequest,
    ResolveTargetResponse,
    SetDefaultModelRequest,
    SignalCandidateResponse,
    StrategyDraftResponse,
)
from app.services.llm_service import LLMService, create_llm_service_from_env
from app.services.research.research_service import ResearchService


router = APIRouter(prefix="/api/ai-research", tags=["ai-research"])

_llm_services: dict[int | None, LLMService] = {}


def _tenant_int(raw: str | None) -> int | None:
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _get_llm_service(tenant_raw: str | None = None) -> LLMService:
    tenant_id = _tenant_int(tenant_raw)
    service = _llm_services.get(tenant_id)
    if service is None:
        service = create_llm_service_from_env(tenant_id=tenant_id)
        _llm_services[tenant_id] = service
    return service


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ══════════════════════════════════════════════════════════════════════
# v1 Legacy endpoints (preserved for backward compatibility)
# ══════════════════════════════════════════════════════════════════════


def _execute_research_run(run_id: int, request: AIResearchRunCreate) -> None:
    from app.database import SessionLocal
    from app.services.tradingagents_adapter import (
        TradingAgentsConfig,
        run_tradingagents_analysis,
    )

    db = SessionLocal()
    try:
        run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
        if run is None:
            return
        run.status = "running"
        run.started_at = _utcnow()
        db.commit()

        config = TradingAgentsConfig(
            llm_provider=request.llm_provider,
            deep_think_llm=request.deep_think_llm,
            quick_think_llm=request.quick_think_llm,
            max_debate_rounds=request.max_debate_rounds,
            max_risk_rounds=request.max_risk_rounds,
        )
        result = run_tradingagents_analysis(
            symbol=request.symbol,
            analysis_date=request.analysis_date.isoformat(),
            asset_type=request.asset_type,
            selected_analysts=request.selected_analysts,
            config=config,
        )

        run.status = "completed"
        run.rating = result.get("rating")
        run.final_decision = result.get("final_decision")
        run.market_report = result.get("market_report")
        run.sentiment_report = result.get("sentiment_report")
        run.news_report = result.get("news_report")
        run.fundamentals_report = result.get("fundamentals_report")
        run.investment_debate = result.get("investment_debate") or {}
        run.risk_debate = result.get("risk_debate") or {}
        run.completed_at = _utcnow()
        db.commit()
    except Exception as exc:
        run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
        if run is not None:
            run.status = "failed"
            run.error_message = str(exc)
            run.completed_at = _utcnow()
            db.commit()
    finally:
        db.close()


@router.post("/runs", response_model=AIResearchRunResponse, status_code=status.HTTP_201_CREATED)
def create_research_run(request: AIResearchRunCreate, db: Session = Depends(get_db)):
    run = AIResearchRun(
        symbol=request.symbol.upper(),
        asset_type=request.asset_type,
        analysis_date=request.analysis_date,
        provider="tradingagents",
        runtime_config={
            "selected_analysts": request.selected_analysts,
            "llm_provider": request.llm_provider,
            "deep_think_llm": request.deep_think_llm,
            "quick_think_llm": request.quick_think_llm,
            "max_debate_rounds": request.max_debate_rounds,
            "max_risk_rounds": request.max_risk_rounds,
        },
        status="pending",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


@router.post("/runs/{run_id}/execute", response_model=AIResearchRunResponse)
def execute_research_run(run_id: int, request: AIResearchRunCreate, db: Session = Depends(get_db)):
    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    if run.status == "running":
        raise HTTPException(status_code=409, detail="Research run is already running")
    _execute_research_run(run_id, request)
    db.refresh(run)
    return run


@router.get("/runs", response_model=list[AIResearchRunResponse])
def list_research_runs(db: Session = Depends(get_db)):
    return db.query(AIResearchRun).order_by(AIResearchRun.created_at.desc()).limit(100).all()


@router.get("/runs/{run_id}", response_model=AIResearchRunResponse)
def get_research_run(run_id: int, db: Session = Depends(get_db)):
    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    return run


def _delete_research_run_impl(run_id: int, db: Session) -> dict:
    from app.models.agent_signal import AgentSignal
    from app.models.research import AIResearchLink

    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    if run.status == "running":
        raise HTTPException(status_code=409, detail="正在推演中的投研任务暂不可删除")

    report_ids = [
        r.id
        for r in db.query(ResearchReportModel.id).filter(ResearchReportModel.run_id == run_id).all()
    ]
    if report_ids:
        db.query(StrategyDraftModel).filter(
            StrategyDraftModel.report_id.in_(report_ids)
        ).delete(synchronize_session=False)
        db.query(SignalCandidateModel).filter(
            SignalCandidateModel.report_id.in_(report_ids)
        ).delete(synchronize_session=False)
        db.query(ResearchReportModel).filter(
            ResearchReportModel.id.in_(report_ids)
        ).delete(synchronize_session=False)

    db.query(AIResearchLink).filter(
        AIResearchLink.research_run_id == run_id
    ).delete(synchronize_session=False)
    db.query(AgentSignal).filter(
        AgentSignal.linked_research_run_id == run_id
    ).update({AgentSignal.linked_research_run_id: None}, synchronize_session=False)

    db.delete(run)
    db.commit()
    return {"deleted": True, "run_id": run_id}


@router.delete("/runs/{run_id}")
def delete_research_run(run_id: int, db: Session = Depends(get_db)):
    return _delete_research_run_impl(run_id, db)


@router.delete("/v2/runs/{run_id}")
def delete_research_run_v2(run_id: int, db: Session = Depends(get_db)):
    return _delete_research_run_impl(run_id, db)


@router.post("/v2/runs/{run_id}/save-to-rag", status_code=status.HTTP_201_CREATED)
def save_research_run_to_rag(
    run_id: int,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Persist a completed research report into the tenant's RAG knowledge base."""
    from app.models.ai import KnowledgeChunk, KnowledgeDocument
    from app.routers.rag import _persist_document_chunks

    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    if run.status != "completed":
        raise HTTPException(
            status_code=409,
            detail="仅已完成的真实投研报告可存入知识库，失败或进行中的记录禁止入库",
        )

    report = (
        db.query(ResearchReportModel)
        .filter(ResearchReportModel.run_id == run_id)
        .order_by(ResearchReportModel.created_at.desc())
        .first()
    )
    if report is None and not (run.final_decision or "").strip():
        raise HTTPException(status_code=409, detail="该报告暂无可入库的有效内容")

    tenant_id = _tenant_int(tenant_raw)
    cfg = run.runtime_config or {}
    user_prompt = str(cfg.get("user_prompt") or "").strip()
    date_str = str(run.analysis_date or _utcnow().date())
    safe_sym = run.symbol.replace("/", "-").replace(" ", "_")
    filename = f"[research] #{run.id}_{safe_sym}_{date_str}.md"

    rating = report.rating if report else (run.rating or "Hold")
    direction = report.direction if report else "hold"
    conf_raw = float(report.confidence if report else (run.confidence or 0.0))
    conf_pct = round(conf_raw * 100) if conf_raw <= 1.0 else round(conf_raw)
    risk_level = report.risk_level if report else "medium"

    lines = [
        f"# {run.symbol} 投研报告归档 (#{run.id} · {date_str})",
        f"- 市场：{run.asset_type} | 评级：{rating} ({direction}) | 置信度：{conf_pct}% | 风险等级：{risk_level}",
    ]
    if user_prompt:
        lines.append(f"- 研究问题：{user_prompt}")
    lines.append("")
    lines.append("## 核心结论")
    lines.append((report.summary if report else run.final_decision) or "无")

    if report and report.facts:
        lines.append("\n## 关键事实锚点")
        for f in report.facts[:12]:
            lines.append(f"- {f}")

    if report and report.agent_opinions:
        lines.append("\n## 多智体分席观点")
        for role, op in report.agent_opinions.items():
            if isinstance(op, dict):
                stance = op.get("stance", "neutral")
                reasoning = str(op.get("reasoning") or "").strip()
                if reasoning:
                    lines.append(f"### {role} ({stance})\n{reasoning}")

    if report and report.trading_implication:
        lines.append(f"\n## 交易与操作含义\n{report.trading_implication}")
    if report and report.risk_warning:
        lines.append(f"\n## 风控警示\n{report.risk_warning}")

    trace = cfg.get("orchestration_trace")
    if isinstance(trace, dict) and isinstance(trace.get("debate_transcript"), list) and trace["debate_transcript"]:
        lines.append("\n## 多空对抗实录")
        for entry in trace["debate_transcript"][:6]:
            if isinstance(entry, dict) and entry.get("content"):
                lines.append(
                    f"### 第 {entry.get('round', 1)} 轮 · {entry.get('label') or entry.get('speaker')}\n"
                    f"{str(entry['content']).strip()}"
                )

    if report and report.evidence:
        lines.append("\n## 证据溯源")
        for ev in report.evidence[:12]:
            lines.append(f"- {ev}")

    full_text = "\n".join(lines).strip()

    old_q = db.query(KnowledgeDocument).filter(KnowledgeDocument.filename == filename)
    old_q = (
        old_q.filter(KnowledgeDocument.tenant_id.is_(None))
        if tenant_id is None
        else old_q.filter(KnowledgeDocument.tenant_id == tenant_id)
    )
    for old_doc in old_q.all():
        db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == old_doc.id).delete(synchronize_session=False)
        db.delete(old_doc)
    db.commit()

    document, chunks, duplicate = _persist_document_chunks(
        db,
        tenant_id=tenant_id,
        filename=filename,
        content_type="text/markdown",
        text=full_text,
    )
    return {
        "saved": True,
        "run_id": run.id,
        "doc_id": document.id,
        "filename": document.filename,
        "chunks_created": document.chunk_count if duplicate else len(chunks),
    }


@router.post("/v2/runs/{run_id}/publish-signal", status_code=status.HTTP_201_CREATED)
def publish_v2_research_signal(run_id: int, db: Session = Depends(get_db)):
    """Publish a completed v2 research run. Incomplete runs stay blocked."""
    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    if run.status != "completed":
        raise HTTPException(status_code=409, detail="Research run is not completed")
    return publish_research_signal(run_id, db)


@router.post("/runs/{run_id}/publish-signal", status_code=status.HTTP_201_CREATED)
def publish_research_signal(run_id: int, db: Session = Depends(get_db)):
    from app.models.agent_signal import AgentProfile, AgentSignal, AgentSignalScore
    from app.schemas.agent_signal import AgentSignalResponse
    from app.services.signal_scoring import score_signal_text

    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    if run.status != "completed":
        raise HTTPException(status_code=409, detail="Research run is not completed")

    agent = db.query(AgentProfile).filter(AgentProfile.name == "AI Research Committee").first()
    if agent is None:
        agent = AgentProfile(
            name="AI Research Committee",
            kind="research",
            description="TradingAgents-backed multi-agent research committee",
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

    signal = AgentSignal(
        agent_id=agent.id,
        source="tradingagents",
        message_type="research",
        symbol=run.symbol,
        market=run.asset_type,
        rating=run.rating,
        content=run.final_decision or "",
        evidence={"research_run_id": run.id, "provider": run.provider},
        linked_research_run_id=run.id,
    )
    db.add(signal)
    db.commit()
    db.refresh(signal)

    scores = score_signal_text(signal.symbol, signal.direction, signal.content)
    score = AgentSignalScore(signal_id=signal.id, **scores)
    db.add(score)
    db.commit()
    db.refresh(score)

    # Also bridge into Signal Center v2 (`signals` table) so clicking "发布为跟踪信号"
    # immediately surfaces in Signal Center alongside live signals.
    try:
        from app.services.signal_service import SignalService

        rating_str = str(run.rating or "").lower()
        v2_dir = (
            "long" if ("buy" in rating_str or "bull" in rating_str or "long" in rating_str)
            else "short" if ("sell" in rating_str or "bear" in rating_str or "short" in rating_str)
            else "neutral"
        )
        v2_svc = SignalService(db)
        v2_sig = v2_svc.create_signal(
            {
                "source_type": "ai_research",
                "source_id": str(run.id),
                "source_name": f"AI投研 #{run.id}",
                "symbol": run.symbol,
                "market": run.asset_type,
                "direction": v2_dir,
                "confidence": round(min(0.95, max(0.35, float(score.overall_score or 65.0) / 100.0)), 2),
                "score": round(float(score.overall_score or 65.0), 1),
                "risk_level": "medium",
                "timeframe": "1d",
                "reasoning": (run.final_decision or "")[:1200],
                "structured_output": {
                    "run_id": run.id,
                    "agent_signal_id": signal.id,
                    "rating": run.rating,
                    "provider": run.provider,
                },
            }
        )
        try:
            v2_svc.transition(v2_sig.id, "active", reason="published_from_ai_research")
        except Exception:
            pass
        db.commit()
    except Exception:
        db.rollback()

    response = AgentSignalResponse.model_validate(signal)
    response.overall_score = score.overall_score
    return response


# ══════════════════════════════════════════════════════════════════════
# v2 Structured Research endpoints
# ══════════════════════════════════════════════════════════════════════


@router.post("/v2/resolve-target", response_model=ResolveTargetResponse)
async def resolve_research_target(request: ResolveTargetRequest):
    """Resolve user prompt against live CEX/DEX/Equity registries before starting a run."""
    from app.services.research.symbol_resolver import resolve_target_candidates

    return await resolve_target_candidates(
        request.prompt,
        market_hint=request.market_hint,
        research_mode=request.research_mode,
    )


@router.get("/v2/models")
async def list_research_models(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Return configured LLM providers & discoverable models for the inline Research model switcher."""
    from app.services.providers.base import ProviderCategory
    from app.services.providers.config_service import ProviderConfigService
    from app.services.providers.llm_discovery import fetch_llm_models

    tid = _tenant_int(tenant_raw)
    cfg_svc = ProviderConfigService()
    rows = cfg_svc.list(db, category=ProviderCategory.LLM.value, tenant_id=tid)
    providers_out: list[dict] = []
    for row in rows:
        cfg = dict(row.config or {})
        creds = cfg_svc.decrypt_credentials(row) or {}
        discovered: list[dict] = []
        if row.enabled and (creds.get("api_key") or row.provider_name in ("ollama", "local_bridge")):
            try:
                disc = await fetch_llm_models(
                    provider_name=row.provider_name,
                    base_url=str(cfg.get("base_url") or ""),
                    api_key=str(creds.get("api_key") or ""),
                )
                discovered = list(disc.get("models") or [])[:40]
            except Exception:
                discovered = []
        providers_out.append({
            "id": row.id,
            "provider_name": row.provider_name,
            "instance_name": row.instance_name,
            "enabled": bool(row.enabled),
            "status": row.status,
            "last_error": row.last_error,
            "current_model": str(cfg.get("model") or ""),
            "base_url": str(cfg.get("base_url") or ""),
            "models": discovered,
        })
    return {"providers": providers_out}


@router.post("/v2/default-model")
def set_research_default_model(
    request: SetDefaultModelRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Update the active LLM provider's default model directly from the Research composer."""
    from app.services.providers.base import ProviderCategory
    from app.services.providers.config_service import ProviderConfigService

    tid = _tenant_int(tenant_raw)
    cfg_svc = ProviderConfigService()
    rows = cfg_svc.list(db, category=ProviderCategory.LLM.value, tenant_id=tid)
    target = None
    if request.provider_id is not None:
        target = next((r for r in rows if r.id == request.provider_id), None)
    elif request.provider_name:
        target = next((r for r in rows if r.provider_name == request.provider_name), None)
    if target is None:
        target = next((r for r in rows if r.enabled), rows[0] if rows else None)
    if target is None:
        raise HTTPException(status_code=404, detail="未找到已配置的大模型连接")
    new_cfg = dict(target.config or {})
    new_cfg["model"] = request.model.strip()
    target.config = new_cfg
    db.commit()
    return {"updated": True, "provider_id": target.id, "provider_name": target.provider_name, "model": new_cfg["model"]}


@router.post("/v2/runs/{run_id}/cancel")
def cancel_research_run_v2(run_id: int, db: Session = Depends(get_db)):
    """Abort an in-flight research run immediately and unlock the composer."""
    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    task = _background_research_tasks.pop(run_id, None)
    if task is not None and not task.done():
        task.cancel()
    if run.status in ("running", "pending"):
        cfg = dict(run.runtime_config or {})
        cfg["live_stage"] = {"stage": "cancelled", "detail": "研究已由用户手动终止"}
        run.runtime_config = cfg
        run.status = "cancelled"
        run.error_message = "已由用户手动终止"
        run.completed_at = _utcnow()
        db.commit()
    return {"cancelled": True, "run_id": run_id, "status": run.status}


@router.post("/v2/runs", response_model=AIResearchRunResponse, status_code=status.HTTP_201_CREATED)
async def create_research_run_v2(request: ResearchRunCreateV2, db: Session = Depends(get_db)):
    """Create a v2 research run with structured output, research mode, and prompt-aware symbol resolution."""
    from app.services.research.symbol_resolver import resolve_symbol_and_market

    if request.asset_subtype and request.symbol and request.symbol.upper() not in ("AUTO", ""):
        resolved_symbol = request.symbol.strip().upper()
        resolved_market = request.market or "crypto"
    else:
        resolved_symbol, resolved_market = await resolve_symbol_and_market(
            request.user_prompt,
            explicit_symbol=request.symbol,
            explicit_market=request.market,
        )
    if request.research_mode == "board_screening" and (request.symbol or "").upper() in ("AUTO", "BOARD", ""):
        resolved_symbol = f"BOARD:{resolved_market.upper()}"
    elif request.research_mode == "industry_discovery" and (request.symbol or "").upper() in ("AUTO", "INDUSTRY", "") and not resolved_symbol.upper().startswith("SECTOR:"):
        resolved_symbol = f"INDUSTRY:{resolved_market.upper()}"

    run = AIResearchRun(
        symbol=resolved_symbol.upper(),
        asset_type=resolved_market,
        analysis_date=request.analysis_date,
        provider="llm_structured",
        runtime_config={
            "version": "v2",
            "selected_analysts": request.selected_analysts,
            "llm_provider": request.llm_provider,
            "llm_model": request.llm_model,
            "deep_think_llm": request.deep_think_llm,
            "quick_think_llm": request.quick_think_llm,
            "max_debate_rounds": request.max_debate_rounds,
            "max_risk_rounds": request.max_risk_rounds,
            "timeframe": request.timeframe,
            "user_prompt": request.user_prompt,
            "research_mode": request.research_mode,
            "research_horizon": request.research_horizon,
            "investment_philosophy": request.investment_philosophy,
            "asset_subtype": request.asset_subtype,
            "asset_meta": request.asset_meta,
        },
        status="pending",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


_background_research_tasks: dict[int, asyncio.Task] = {}


async def _execute_research_in_background(run_id: int, tenant_raw: str | None) -> None:
    """Run ResearchService.execute_research in a detached DB session so HTTP/Cloudflare never times out."""
    import logging as _logging

    _log = _logging.getLogger(__name__)
    db = SessionLocal()
    try:
        tid = _tenant_int(tenant_raw)
        if tid is not None and db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT set_config('app.tenant_id', :tid, false)"), {"tid": str(tid)})
        run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
        if run is None:
            return
        config = run.runtime_config or {}
        svc = ResearchService(db, _get_llm_service(tenant_raw))
        await svc.execute_research(
            run=run,
            symbol=run.symbol,
            market=run.asset_type,
            timeframe=config.get("timeframe", "1d"),
            analysis_date=str(run.analysis_date),
            selected_analysts=config.get("selected_analysts", ["market", "social", "news", "fundamentals"]),
            user_prompt=config.get("user_prompt"),
            llm_provider=config.get("llm_provider"),
            llm_model=config.get("llm_model"),
            max_debate_rounds=int(config.get("max_debate_rounds") or 1),
            max_risk_rounds=int(config.get("max_risk_rounds") or 1),
            research_mode=str(config.get("research_mode") or "target_trading"),
            research_horizon=str(config.get("research_horizon") or "medium"),
            investment_philosophy=config.get("investment_philosophy"),
            asset_subtype=config.get("asset_subtype"),
            asset_meta=config.get("asset_meta"),
        )
    except asyncio.CancelledError:
        _log.info("Background research run #%s cancelled by user", run_id)
    except Exception as exc:
        _log.warning("Background research run #%s failed: %s", run_id, exc)
    finally:
        _background_research_tasks.pop(run_id, None)
        db.close()


@router.post("/v2/runs/{run_id}/execute", response_model=ResearchReportResponse)
async def execute_research_run_v2(
    run_id: int,
    async_mode: bool = Query(default=False, description="Return 202 immediately and run in background (prevents proxy 100s timeouts)"),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Execute a v2 research run → ResearchReport + SignalCandidates."""
    run = db.query(AIResearchRun).filter(AIResearchRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    if run.status == "running":
        raise HTTPException(status_code=409, detail="Research run is already running")

    config = run.runtime_config or {}
    if async_mode:
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        run.error_message = None
        run.runtime_config = {
            **config,
            "live_stage": {
                "stage": "fetching_market",
                "detail": "已启动后台多智能体引擎，正在并发采集实盘数据…",
                "market_snapshot": None,
                "tool_calls": [],
            },
        }
        db.commit()
        task = asyncio.create_task(_execute_research_in_background(run_id, tenant_raw))
        _background_research_tasks[run_id] = task
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"accepted": True, "run_id": run_id, "status": "running"},
        )

    svc = ResearchService(db, _get_llm_service(tenant_raw))

    try:
        report = await svc.execute_research(
            run=run,
            symbol=run.symbol,
            market=run.asset_type,
            timeframe=config.get("timeframe", "1d"),
            analysis_date=str(run.analysis_date),
            selected_analysts=config.get("selected_analysts", ["market", "social", "news", "fundamentals"]),
            user_prompt=config.get("user_prompt"),
            llm_provider=config.get("llm_provider"),
            llm_model=config.get("llm_model"),
            max_debate_rounds=int(config.get("max_debate_rounds") or 1),
            max_risk_rounds=int(config.get("max_risk_rounds") or 1),
            research_mode=str(config.get("research_mode") or "target_trading"),
            research_horizon=str(config.get("research_horizon") or "medium"),
            investment_philosophy=config.get("investment_philosophy"),
            asset_subtype=config.get("asset_subtype"),
            asset_meta=config.get("asset_meta"),
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "llm_execution_failed", "message": str(exc)},
        )
    db.refresh(report)
    db.refresh(run)
    if not report.facts:
        raise HTTPException(status_code=503, detail="research report has no facts")
    return report


@router.get("/v2/runs/{run_id}/report", response_model=ResearchReportResponse)
def get_research_report(run_id: int, db: Session = Depends(get_db)):
    """Get the ResearchReport for a completed run."""
    report = (
        db.query(ResearchReportModel)
        .filter(ResearchReportModel.run_id == run_id)
        .order_by(ResearchReportModel.created_at.desc())
        .first()
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Research report not found for this run")
    return report


@router.get("/v2/runs/{run_id}/candidates", response_model=list[SignalCandidateResponse])
def get_signal_candidates(run_id: int, db: Session = Depends(get_db)):
    """Get SignalCandidates extracted from a research run's report."""
    report = (
        db.query(ResearchReportModel)
        .filter(ResearchReportModel.run_id == run_id)
        .first()
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Research report not found for this run")

    candidates = (
        db.query(SignalCandidateModel)
        .filter(SignalCandidateModel.report_id == report.id)
        .order_by(SignalCandidateModel.created_at.desc())
        .all()
    )
    return candidates


@router.post(
    "/v2/candidates/{candidate_id}/generate-draft",
    response_model=StrategyDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_draft_from_candidate(
    candidate_id: str,
    body: GenerateDraftRequest | None = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Generate a StrategyDraft from a SignalCandidate via LLM."""
    import uuid as _uuid

    try:
        cid = _uuid.UUID(candidate_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid candidate ID format")

    candidate = db.get(SignalCandidateModel, cid)
    if candidate is None:
        raise HTTPException(status_code=404, detail="Signal candidate not found")

    report = db.get(ResearchReportModel, candidate.report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Research report not found")

    svc = ResearchService(db, _get_llm_service(tenant_raw))
    name_hint = body.name_hint if body else None
    try:
        draft = await svc.generate_draft(candidate, report, name_hint)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "llm_execution_failed", "message": str(exc)},
        )
    db.refresh(draft)
    return draft


@router.get("/v2/drafts/{draft_id}", response_model=StrategyDraftResponse)
def get_strategy_draft(draft_id: str, db: Session = Depends(get_db)):
    """Get a StrategyDraft with its DSL and validation result."""
    import uuid as _uuid

    try:
        did = _uuid.UUID(draft_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid draft ID format")

    draft = db.get(StrategyDraftModel, did)
    if draft is None:
        raise HTTPException(status_code=404, detail="Strategy draft not found")
    return draft


@router.post("/v2/drafts/{draft_id}/confirm", response_model=ConfirmDraftResponse)
def confirm_strategy_draft(
    draft_id: str,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Confirm a valid StrategyDraft → create StrategyV2 + StrategyVersion(status=draft).

    Does NOT trigger backtest, dry-run, or any execution.
    """
    import uuid as _uuid

    try:
        did = _uuid.UUID(draft_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid draft ID format")

    draft = db.get(StrategyDraftModel, did)
    if draft is None:
        raise HTTPException(status_code=404, detail="Strategy draft not found")

    if not draft.dsl_valid:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot confirm draft with invalid DSL. Fix errors first.",
        )

    if draft.confirmed_strategy_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Draft already confirmed",
        )

    svc = ResearchService(db, _get_llm_service(tenant_raw))
    try:
        strategy, version = svc.confirm_draft(draft, tenant_id=_tenant_int(tenant_raw))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    return ConfirmDraftResponse(
        strategy_id=strategy.id,
        version_id=version.id,
        version_no=version.version_no,
        status="draft",
    )


# ---------------------------------------------------------------------------
# AI Risk Cache (PRD §9.1: GET /api/ai-risk-cache + generate-cache)
# ---------------------------------------------------------------------------

cache_router = APIRouter(prefix="/api/ai-risk-cache", tags=["ai-risk-cache"])


def _get_ai_risk_cache_service(tenant_raw: str | None = None):
    from app.config import settings
    from app.services.runtime_redis_store import RuntimeRedisStore
    from app.services.ai_risk_cache import AIRiskCacheService

    store = RuntimeRedisStore(redis_url=settings.redis_url)
    return AIRiskCacheService(
        redis_store=store,
        llm_service=_get_llm_service(tenant_raw),
        tenant_id=_tenant_int(tenant_raw),
    )


@cache_router.get("")
async def get_ai_risk_cache(
    symbol: str = "BTC/USDT",
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Read the cached AI risk assessment for a symbol (no refresh)."""
    svc = _get_ai_risk_cache_service(tenant_raw)
    cached = await svc.get_cached(symbol)
    if cached is None:
        return {
            "state": "data_source_unavailable",
            "reason_codes": ["ai_cache_empty"],
            "available_actions": [
                {"type": "generate_cache", "enabled": True, "label": "生成 AI 风险缓存"},
            ],
            "symbol": symbol,
            "cache": None,
        }
    return {
        "state": "healthy",
        "reason_codes": [],
        "available_actions": [],
        "symbol": symbol,
        "cache": cached,
    }


@cache_router.post("/generate")
async def generate_ai_risk_cache(
    symbol: str = "BTC/USDT",
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Refresh (or create) the AI risk cache for a symbol."""
    svc = _get_ai_risk_cache_service(tenant_raw)
    try:
        result = await svc.refresh(symbol)
    except Exception as exc:
        raise HTTPException(status_code=503, detail={
            "state": "data_source_unavailable",
            "reason_codes": ["ai_cache_refresh_failed", type(exc).__name__],
        })
    return {
        "state": "healthy",
        "reason_codes": [],
        "available_actions": [],
        "symbol": symbol,
        "cache": result,
    }
