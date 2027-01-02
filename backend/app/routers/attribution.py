from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.strategy import AttributionReport, SlippageAttribution
from app.schemas.api import (
    AttributionReportCreate,
    AttributionReportResponse,
    SlippageAttributionCreate,
    SlippageAttributionResponse,
)
from app.security.deps import get_current_tenant_id, parse_tenant_int
from app.services.slippage import calculate_slippage
from app.services.shap_service import (
    calculate_feature_importance,
    calculate_decision_path,
    get_attribution_summary,
)
from pydantic import BaseModel
from typing import List,  Optional
router = APIRouter(prefix="/attribution", tags=["attribution"])


def _tenant_scoped(query, tenant_id: int | None, model):
    """Restrict attribution rows to the caller's tenant.

    `tenant_id` is nullable, so an unscoped query let one tenant read another
    tenant's attribution data.  A caller without a tenant only ever sees the
    legacy global (``tenant_id IS NULL``) rows — never a tenant's rows.
    """
    if tenant_id is None:
        return query.filter(model.tenant_id.is_(None))
    return query.filter(model.tenant_id == tenant_id)


class FeatureImportanceRequest(BaseModel):
    features: List[str]
    values: List[float]
    strategy_type: str = "ma_cross"
class DecisionPathRequest(BaseModel):
    features: List[str]
    values: List[float]
    thresholds: Optional[List[float]] = None
@router.get("/summary/{strategy_id}")
def attribution_summary(
    strategy_id: int,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    reports = _tenant_scoped(
        db.query(AttributionReport).filter(AttributionReport.strategy_id == strategy_id),
        parse_tenant_int(tenant_raw),
        AttributionReport,
    ).order_by(AttributionReport.created_at.desc()).limit(1).all()
    if reports:
        r = reports[0]
        # Only fields the stored report actually carries.  `base_value`,
        # `strategy_type` and `decision_path` are not persisted on
        # AttributionReport, so they are omitted rather than invented next to the
        # real feature importances.
        return {
            "strategy_id": strategy_id,
            "data_source": "attribution_report",
            "feature_importance": {
                "features": list(r.feature_contributions.keys()) if r.feature_contributions else [],
                "importances": list(r.feature_contributions.values()) if r.feature_contributions else [],
            },
            "top_factors": r.top_loss_factors[:3] if r.top_loss_factors else [],
        }
    return get_attribution_summary(strategy_id)
@router.post("/feature-importance")
def feature_importance(body: FeatureImportanceRequest):
    return calculate_feature_importance(body.features, body.values, body.strategy_type)
@router.post("/decision-path")
def decision_path(body: DecisionPathRequest):
    return calculate_decision_path(body.features, body.values, body.thresholds)


@router.post("/reports", response_model=AttributionReportResponse, status_code=201)
def create_attribution_report(
    body: AttributionReportCreate,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    report = AttributionReport(**body.model_dump(), tenant_id=parse_tenant_int(tenant_raw))
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.get("/reports", response_model=list[AttributionReportResponse])
def list_attribution_reports(
    strategy_id: Optional[int] = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    query = _tenant_scoped(db.query(AttributionReport), parse_tenant_int(tenant_raw), AttributionReport)
    if strategy_id is not None:
        query = query.filter(AttributionReport.strategy_id == strategy_id)
    return query.order_by(AttributionReport.created_at.desc()).limit(100).all()


@router.post("/slippage", response_model=SlippageAttributionResponse, status_code=201)
def create_slippage_attribution(
    body: SlippageAttributionCreate,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    calculated = calculate_slippage(
        body.signal_price,
        body.filled_price,
        body.spread_cost,
        body.market_impact,
        body.latency_cost,
    )
    item = SlippageAttribution(
        **body.model_dump(), **calculated, tenant_id=parse_tenant_int(tenant_raw)
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("/slippage", response_model=list[SlippageAttributionResponse])
def list_slippage_attribution(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    return (
        _tenant_scoped(
            db.query(SlippageAttribution), parse_tenant_int(tenant_raw), SlippageAttribution
        )
        .order_by(SlippageAttribution.created_at.desc())
        .limit(100)
        .all()
    )
