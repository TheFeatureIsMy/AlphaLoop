"""Growth Engine router — trade review, strategy suggestions, candidate confirmation.

Read-only over execution data. Generates reports and strategy candidates
but never modifies running strategies or triggers execution directly.
"""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id
from app.schemas.growth import (
    ConfirmCandidateResponse,
    DailyReviewRequest,
    GenerateCandidateRequest,
    GrowthReportResponse,
    RunReviewRequest,
    StrategyCandidateResponse,
)
from app.services.growth import GrowthService
from app.services.paper_signal_service import PaperSignalService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/growth", tags=["growth-engine"])


def _svc(db: Session = Depends(get_db)) -> GrowthService:
    return GrowthService(db)


def _tenant_int(raw: str | None) -> int | None:
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


# ── Run Review ────────────────────────────────────────────────────────

@router.post("/reports/run-review", response_model=GrowthReportResponse, status_code=status.HTTP_201_CREATED)
def create_run_review(body: RunReviewRequest, svc: GrowthService = Depends(_svc)):
    try:
        report = svc.create_run_review(body.strategy_run_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return report


# ── Daily Review ──────────────────────────────────────────────────────

@router.post("/reports/daily-review", response_model=GrowthReportResponse, status_code=status.HTTP_201_CREATED)
def create_daily_review(body: DailyReviewRequest, svc: GrowthService = Depends(_svc)):
    report = svc.create_daily_review(body.days)
    return report


# ── Strategy Performance ─────────────────────────────────────────────

@router.get("/reports/strategy/{strategy_version_id}", response_model=GrowthReportResponse)
def strategy_performance(strategy_version_id: uuid.UUID, svc: GrowthService = Depends(_svc)):
    try:
        report = svc.strategy_performance(strategy_version_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return report


# ── List / Get Reports ────────────────────────────────────────────────

@router.get("/reports", response_model=list[GrowthReportResponse])
def list_reports(
    report_type: str | None = None,
    offset: int = 0,
    limit: int = 50,
    svc: GrowthService = Depends(_svc),
):
    return svc.list_reports(report_type=report_type, offset=offset, limit=limit)


@router.get("/reports/{report_id}", response_model=GrowthReportResponse)
def get_report(report_id: uuid.UUID, svc: GrowthService = Depends(_svc)):
    report = svc.get_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


# ── Generate Candidate ────────────────────────────────────────────────

@router.post("/candidates/generate/{report_id}", response_model=StrategyCandidateResponse, status_code=status.HTTP_201_CREATED)
def generate_candidate(report_id: uuid.UUID, svc: GrowthService = Depends(_svc)):
    try:
        candidate = svc.generate_candidate(report_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return candidate


# ── Confirm Candidate ─────────────────────────────────────────────────

@router.post("/candidates/{candidate_id}/confirm", response_model=ConfirmCandidateResponse)
def confirm_candidate(candidate_id: uuid.UUID, svc: GrowthService = Depends(_svc)):
    try:
        strategy, version = svc.confirm_candidate(candidate_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return ConfirmCandidateResponse(
        strategy_id=strategy.id,
        version_id=version.id,
        version_no=version.version_no,
        status=version.status,
    )


@router.post("/candidates/{candidate_id}/advance")
def advance_candidate(
    candidate_id: uuid.UUID,
    svc: GrowthService = Depends(_svc),
    db: Session = Depends(get_db),
):
    """Advance the candidate one stage of the PRD §10.3 safety pipeline:
    draft→validated→backtesting→paper_running→pending_review.
    Final approval stays on /confirm (manual)."""
    from app.services.growth.optimization_workflow import StrategyOptimizationWorkflow

    candidate = svc.get_candidate(candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    workflow = StrategyOptimizationWorkflow(db)
    result = workflow.advance(candidate)
    db.commit()

    response = {
        "state": "blocked" if result.get("blocked") else "healthy",
        "reason_codes": result.get("reason_codes", []),
        "available_actions": [],
        "candidate_id": str(candidate_id),
        "stage": result.get("stage"),
        "command_id": result.get("command_id"),
    }
    if "errors" in result:
        response["errors"] = result["errors"]
    if "message" in result:
        response["message"] = result["message"]
    if not result.get("blocked"):
        response["available_actions"] = [
            {"type": "advance", "enabled": True, "label": "推进下一阶段"},
        ]
    return response


# ── List / Get Candidates ─────────────────────────────────────────────

@router.get("/candidates", response_model=list[StrategyCandidateResponse])
def list_candidates(
    report_id: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 50,
    svc: GrowthService = Depends(_svc),
):
    return svc.list_candidates(report_id=report_id, offset=offset, limit=limit)


@router.get("/candidates/{candidate_id}", response_model=StrategyCandidateResponse)
def get_candidate(candidate_id: uuid.UUID, svc: GrowthService = Depends(_svc)):
    candidate = svc.get_candidate(candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return candidate


# ── Signal Validity ──────────────────────────────────────────────────

@router.get("/signal-validity")
def get_signal_validity(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Hit rate per signal source over the tenant's closed paper positions.

    A source only appears once it has a closed position: a hit rate over zero judged
    signals is undefined, not 0%.
    """
    try:
        stats = PaperSignalService(db).source_stats(tenant_id=_tenant_int(tenant_raw))
    except Exception as e:
        logger.exception("[signal-validity] source stats failed: %s", e)
        return {"sources": [], "state": "data_source_unavailable", "reason_codes": ["data_source_unavailable", type(e).__name__]}

    sources = [
        {
            "name": s["source_type"] or "Unknown",
            "accuracy": round(s["wins"] / s["closed"], 4),
            "total": s["closed"],
        }
        for s in stats["sources"]
        if s["closed"] > 0
    ]
    sources.sort(key=lambda x: x["accuracy"], reverse=True)
    return {"sources": sources, "state": "healthy"}


@router.get("/shap-features")
def get_shap_features(db: Session = Depends(get_db)):
    """SHAP feature importance for trade decisions."""
    try:
        from app.services.shap_service import shap_service
        if not shap_service.available:
            return {"state": "data_source_unavailable", "features": [], "reason_codes": ["data_source_unavailable", "shap_not_installed"]}
        if shap_service._model is None:
            return {"state": "data_source_unavailable", "features": [], "reason_codes": ["data_source_unavailable", "shap_model_not_trained"]}
        # No global-importance aggregate exists yet; a per-decision explanation is not a substitute.
        return {"state": "data_source_unavailable", "features": [], "reason_codes": ["data_source_unavailable", "shap_global_importance_unavailable"]}
    except Exception as e:
        logger.exception("[shap-features] SHAP service unavailable: %s", e)
        return {"state": "data_source_unavailable", "features": [], "reason_codes": ["data_source_unavailable", type(e).__name__]}
