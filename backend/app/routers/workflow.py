"""Workflow BFF — Daily Trading Loop §3"""
import logging
from datetime import date

from fastapi import APIRouter, Depends

from app.security.deps import get_current_tenant_id, parse_tenant_int
from app.services.bff.workflow_aggregator import WorkflowAggregator

router = APIRouter(prefix="/api/workflow", tags=["workflow-bff"])
logger = logging.getLogger(__name__)

_aggregator = WorkflowAggregator()


@router.get("/daily")
async def get_daily_workflow(tenant_raw: str | None = Depends(get_current_tenant_id)):
    return await _aggregator.get_daily_workflow(tenant_id=parse_tenant_int(tenant_raw))


@router.get("/daily/{target_date}")
async def get_daily_workflow_by_date(target_date: date, tenant_raw: str | None = Depends(get_current_tenant_id)):
    return await _aggregator.get_daily_workflow(target_date, tenant_id=parse_tenant_int(tenant_raw))


@router.post("/daily/refresh")
async def refresh_daily_workflow(tenant_raw: str | None = Depends(get_current_tenant_id)):
    return await _aggregator.get_daily_workflow(
        tenant_id=parse_tenant_int(tenant_raw), force=True
    )


@router.post("/steps/{step}/action")
def execute_step_action(step: str, body: dict):
    action_type = body.get("type", "")
    logger.info("workflow step action: step=%s action=%s", step, action_type)
    return {
        "step": step,
        "action": action_type,
        "result": "acknowledged",
        "message": f"Action {action_type} on step {step} acknowledged",
    }
