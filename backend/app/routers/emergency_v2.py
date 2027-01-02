"""v2 Emergency Stop / Resume API — single real endpoint for emergency control."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.emergency import EmergencyStopRequest, EmergencyStopResponse, EmergencyResumeRequest
from app.security.deps import get_current_tenant_id, parse_tenant_int, require_trader_role

router = APIRouter(prefix="/api/v2/emergency", tags=["emergency-v2"])


@router.post("/stop", response_model=EmergencyStopResponse)
async def emergency_stop(
    body: EmergencyStopRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Trigger emergency stop for one or all active strategy runs of this tenant."""
    from app.services.account_risk_firewall import AccountRiskFirewall
    from app.services.emergency_stop_service import EmergencyStopService
    from app.services.execution_drivers import NautilusSidecarDriver

    tid = parse_tenant_int(tenant_raw)
    svc = EmergencyStopService(db)
    result = svc.stop(
        strategy_run_id=body.strategy_run_id,
        reason=body.reason,
        tenant_id=tid,
    )
    # Global/tenant-wide emergency stop also engages the persistent manual entry block
    # and propagates kill-switch directly into NautilusTrader Sidecar v2.
    nautilus_note = ""
    if body.strategy_run_id is None:
        AccountRiskFirewall.activate_manual_block(
            reason=body.reason or "emergency_stop",
            db=db,
            updated_by="emergency_stop",
            tenant_id=tid,
        )
        nautilus_res = await NautilusSidecarDriver().emergency_stop(
            reason=body.reason or "emergency_stop",
            tenant_id=tid,
        )
        if nautilus_res.get("configured"):
            nautilus_note = (
                " | Nautilus halted"
                if nautilus_res.get("reached")
                else f" | Nautilus stop UNREACHABLE: {nautilus_res.get('error', 'unknown')}"
            )
    db.commit()
    return EmergencyStopResponse(
        stopped_runs=result["stopped_runs"],
        ledger_event_ids=result.get("ledger_event_ids", []),
        message=f"Stopped {result['stopped_count']} run(s). Reason: {result['reason']}{nautilus_note}",
    )


@router.post("/resume")
async def emergency_resume(
    body: EmergencyResumeRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Resume from emergency stop (single strategy run or tenant-wide unlock)."""
    from app.services.account_risk_firewall import AccountRiskFirewall
    from app.services.emergency_stop_service import EmergencyStopService
    from app.services.execution_drivers import NautilusSidecarDriver

    tid = parse_tenant_int(tenant_raw)
    svc = EmergencyStopService(db)
    if body.strategy_run_id is None:
        AccountRiskFirewall.deactivate_manual_block(
            db=db,
            updated_by="emergency_resume",
            tenant_id=tid,
        )
        nautilus_res = await NautilusSidecarDriver().emergency_resume(
            reason=body.reason or "manual_resume",
            tenant_id=tid,
        )
        # Also clear kill_switch_active if set on the tenant's active risk policy
        try:
            import json
            from app.domain.risk import RiskPolicyVersion
            from app.services.dsl_hasher import hash_string

            q = db.query(RiskPolicyVersion).filter(RiskPolicyVersion.status == "active")
            q = q.filter(RiskPolicyVersion.tenant_id.is_(None)) if tid is None else q.filter(RiskPolicyVersion.tenant_id == tid)
            active_ver = q.order_by(RiskPolicyVersion.created_at.desc()).first()
            if active_ver is not None and isinstance(active_ver.policy_json, dict) and active_ver.policy_json.get("kill_switch_active"):
                pj = dict(active_ver.policy_json)
                pj["kill_switch_active"] = False
                active_ver.policy_json = pj
                active_ver.policy_hash = hash_string(json.dumps(pj, sort_keys=True))
        except Exception:
            pass
        db.commit()
        return {
            "status": "resumed",
            "strategy_run_id": None,
            "reason": body.reason or "manual_resume",
            "message": "Manual block and emergency stop cleared",
        }
    try:
        result = svc.resume(
            body.strategy_run_id,
            reason=body.reason,
            tenant_id=tid,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return result
