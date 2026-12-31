"""Failure Clustering BFF — Clusters + Labels + Regime Matrix"""
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.common import AvailableAction
from app.schemas.failure_clustering_bff import (
    FailureClusterResponse,
    FailureClusteringResponse,
    RegimeFailureCell,
)
from app.security.deps import get_current_tenant_id, parse_tenant_int

router = APIRouter(prefix="/api/growth", tags=["failure-clustering-bff"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers — convert DB records to BFF response models
# ---------------------------------------------------------------------------

def _severity_from_loss(total_loss: float, count: int) -> str:
    """Derive severity from total loss magnitude."""
    if total_loss is None:
        return "medium"
    abs_loss = abs(float(total_loss))
    if abs_loss > 1000 or count >= 20:
        return "critical"
    if abs_loss > 500 or count >= 10:
        return "high"
    if abs_loss > 100 or count >= 4:
        return "medium"
    return "low"


def _db_records_to_cluster_responses(records) -> list[FailureClusterResponse]:
    """Convert FailureClusterRecord ORM rows to BFF schema objects."""
    results = []
    for r in records:
        common = r.common_features or {}
        trade_ids = r.representative_trade_ids
        # representative_trade_ids may be stored as a list or a dict
        if isinstance(trade_ids, dict):
            trade_ids = list(trade_ids.values())
        elif not isinstance(trade_ids, list):
            trade_ids = []

        total = float(r.total_loss) if r.total_loss is not None else 0.0
        avg = float(r.avg_loss) if r.avg_loss is not None else 0.0

        results.append(FailureClusterResponse(
            cluster_id=str(r.id),
            cluster_name=r.label,
            label=r.label,
            trade_count=r.sample_size,
            total_loss=round(total, 2),
            avg_loss_pct=round(avg, 2),
            example_trade_ids=[str(tid) for tid in trade_ids],
            suggested_fix=common.get("suggested_fix", ""),
            severity=_severity_from_loss(total, r.sample_size),
        ))
    return results


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/failure-summary", response_model=FailureClusteringResponse)
async def get_failure_summary(
    strategy_id: str | None = Query(None),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    # First, try loading persisted clusters from DB
    try:
        from app.services.failure_clustering import load_clusters

        records = (
            load_clusters(db, strategy_id=strategy_id, tenant_id=tid)
            if tid is not None
            else load_clusters(db, strategy_id=strategy_id)
        )
        if records:
            clusters = _db_records_to_cluster_responses(records)
            total_trades = sum(c.trade_count for c in clusters)
            total_loss = sum(c.total_loss for c in clusters)

            reason_codes = []
            for c in clusters:
                if c.severity == "critical":
                    reason_codes.append(f"{c.cluster_name}_critical")
            if any(c.trade_count > 10 for c in clusters):
                reason_codes.append("high_cluster_concentration")

            state = "critical" if any(c.severity == "critical" for c in clusters) else (
                "warning" if clusters else "healthy"
            )
            labels = sorted({c.cluster_name for c in clusters})

            regime_matrix: list[RegimeFailureCell] = []
            try:
                from app.services.failure_clustering import FailureClusteringService

                rm = await FailureClusteringService().get_regime_matrix(
                    db=db, strategy_id=strategy_id, tenant_id=tid,
                )
                regime_matrix = [
                    RegimeFailureCell(**cell) for cell in (rm.get("regime_matrix") or [])
                ]
            except Exception:
                pass

            return FailureClusteringResponse(
                state=state,
                reason_codes=reason_codes,
                available_actions=[
                    AvailableAction(type="refresh_clusters", enabled=True, label="刷新聚类分析"),
                    AvailableAction(type="export_report", enabled=True, label="导出报告"),
                    AvailableAction(type="apply_suggested_fixes", enabled=True, label="应用建议修复", confirm_required=True),
                ],
                total_loss_trades=total_trades,
                total_loss_amount=round(total_loss, 2),
                clusters=clusters,
                regime_matrix=regime_matrix,
                common_reject_reasons=[],
                labels=labels,
            ).model_dump()
    except Exception as e:
        logger.warning("[failure-summary] DB load failed, trying live clustering fallback: %s", e)

    # Second, compute live clustering from ExecutionTrade + PaperSignalPosition on the tenant-scoped DB session
    try:
        from app.services.failure_clustering import FailureClusteringService

        svc = FailureClusteringService()
        return await svc.get_summary(db=db, strategy_id=strategy_id, tenant_id=tid)
    except Exception as e:
        logger.exception("[failure-summary] FailureClusteringService unavailable: %s", e)
        return FailureClusteringResponse(
            state="data_source_unavailable",
            reason_codes=["data_source_unavailable", type(e).__name__],
            available_actions=[],
            total_loss_trades=0,
            total_loss_amount=0,
            clusters=[],
            regime_matrix=[],
            common_reject_reasons=[],
            labels=[],
        ).model_dump()


@router.get("/failure-clusters")
async def get_failure_clusters(
    strategy_id: str | None = Query(None),
    strategy_uuid: str | None = Query(None, description="Alias for strategy_id; accepts UUID string"),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    effective_strategy_id = strategy_id or strategy_uuid
    tid = parse_tenant_int(tenant_raw)
    # Try DB first
    try:
        from app.services.failure_clustering import load_clusters

        records = (
            load_clusters(db, strategy_id=effective_strategy_id, tenant_id=tid)
            if tid is not None
            else load_clusters(db, strategy_id=effective_strategy_id)
        )
        if records:
            clusters = _db_records_to_cluster_responses(records)
            return {
                "state": "healthy",
                "reason_codes": [],
                "clusters": [c.model_dump() for c in clusters],
            }
    except Exception as e:
        logger.warning("[failure-clusters] DB load failed: %s", e)

    # Fallback to live clustering service
    try:
        from app.services.failure_clustering import FailureClusteringService

        svc = FailureClusteringService()
        return await svc.get_clusters(db=db, strategy_id=effective_strategy_id, tenant_id=tid)
    except Exception as e:
        logger.exception("[failure-clusters] FailureClusteringService unavailable: %s", e)
        return {
            "state": "data_source_unavailable",
            "reason_codes": ["data_source_unavailable", type(e).__name__],
            "clusters": [],
        }


@router.get("/labels")
async def get_failure_labels(
    strategy_id: str | None = Query(None),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    # Try DB first — collect unique labels from active clusters
    try:
        from app.services.failure_clustering import load_clusters

        records = (
            load_clusters(db, strategy_id=strategy_id, tenant_id=tid)
            if tid is not None
            else load_clusters(db, strategy_id=strategy_id)
        )
        if records:
            labels = sorted({r.label for r in records})
            return {
                "state": "healthy",
                "reason_codes": [],
                "labels": labels,
            }
    except Exception as e:
        logger.warning("[failure-labels] DB load failed: %s", e)

    try:
        from app.services.failure_clustering import FailureClusteringService

        svc = FailureClusteringService()
        return await svc.get_labels(db=db, strategy_id=strategy_id, tenant_id=tid)
    except Exception as e:
        logger.exception("[failure-labels] FailureClusteringService unavailable: %s", e)
        return {
            "state": "data_source_unavailable",
            "reason_codes": ["data_source_unavailable", type(e).__name__],
            "labels": [],
        }


@router.get("/regime-matrix")
async def get_regime_matrix(
    strategy_id: str | None = Query(None),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    try:
        from app.services.failure_clustering import FailureClusteringService

        svc = FailureClusteringService()
        return await svc.get_regime_matrix(db=db, strategy_id=strategy_id, tenant_id=tid)
    except Exception as e:
        logger.exception("[regime-matrix] FailureClusteringService unavailable: %s", e)
        return {
            "state": "data_source_unavailable",
            "reason_codes": ["data_source_unavailable", type(e).__name__],
            "regime_matrix": [],
        }


@router.post("/failure-clusters/save")
async def save_failure_clusters(
    body: dict,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Run live clustering on provided trades/labels (or live ledger), then persist
    the resulting clusters to the DB with tenant & strategy linkage.
    """
    from app.services.failure_clustering import FailureClusteringService, cluster_failures, save_clusters

    tid = parse_tenant_int(tenant_raw)
    strategy_id = body.get("strategy_id")
    trades = body.get("trades", [])
    labels = body.get("labels", {})
    precomputed = body.get("clusters")

    if precomputed and isinstance(precomputed, list):
        # Enrich precomputed client clusters with dominant strategy_id from live clustering if missing
        clusters = list(precomputed)
        if not strategy_id and any(isinstance(c, dict) and not c.get("strategy_id") for c in clusters):
            try:
                live = await FailureClusteringService().get_clusters(
                    db=db, strategy_id=strategy_id, tenant_id=tid,
                )
                sid_by_name = {
                    c.get("cluster_name"): c.get("strategy_id")
                    for c in (live.get("clusters") or [])
                    if c.get("strategy_id")
                }
                for c in clusters:
                    if isinstance(c, dict) and not c.get("strategy_id"):
                        cname = c.get("cluster_name") or c.get("label")
                        if cname in sid_by_name:
                            c["strategy_id"] = sid_by_name[cname]
            except Exception:
                pass
    else:
        if not trades:
            # Auto-load live losing trades via FailureClusteringService so one-click UI save works
            try:
                summary = await FailureClusteringService().get_clusters(
                    db=db, strategy_id=strategy_id, tenant_id=tid,
                )
                clusters = summary.get("clusters") or []
                if not clusters:
                    return {"status": "no_trades", "clusters_saved": 0}
            except Exception:
                return {"status": "no_trades", "clusters_saved": 0}
        else:
            clusters = cluster_failures(trades, labels)
            if not clusters:
                return {"status": "no_failures", "clusters_saved": 0}

    try:
        rows = save_clusters(db, clusters, strategy_id=strategy_id, tenant_id=tid)
        db.commit()
        return {
            "status": "saved",
            "clusters_saved": len(rows),
            "cluster_names": [r.label for r in rows],
        }
    except Exception as e:
        db.rollback()
        logger.exception("[save-failure-clusters] DB write failed")
        return {"status": "error", "error": str(e), "clusters_saved": 0}
