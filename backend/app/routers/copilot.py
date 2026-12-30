"""AI Copilot Control Plane Router — Unified AI entry for Lite & Pro AlphaLoop."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.security.deps import get_current_tenant_id, get_optional_user, parse_tenant_int
from app.services.antigravity_auth_service import AntigravityAuthService
from app.services.copilot_control_service import CopilotControlService, CopilotEngine, PermissionMode

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

_svc = CopilotControlService()
_agy_auth = AntigravityAuthService()


class CopilotHistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class CopilotChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    permission_mode: PermissionMode = "balanced"
    account_mode: Literal["paper", "broker_demo", "live"] = "paper"
    engine: CopilotEngine = "auto"
    active_route: str | None = Field(default=None, max_length=128)
    history: list[CopilotHistoryItem] = Field(default_factory=list, max_length=24)


@router.get("/state")
async def get_copilot_state(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Return live running strategies, paper PnL, risk summary, and pending confirmations."""
    tenant_id = parse_tenant_int(tenant_raw)
    return await _svc.get_state(db, tenant_id)


@router.post("/chat")
async def copilot_chat(
    body: CopilotChatRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    user: User | None = Depends(get_optional_user),
):
    """Execute or stage AI-driven App control commands under the chosen permission_mode."""
    tenant_id = parse_tenant_int(tenant_raw)
    actor_id = user.id if user is not None else None
    return await _svc.handle_chat(
        message=body.message,
        permission_mode=body.permission_mode,
        account_mode=body.account_mode,
        db=db,
        tenant_id=tenant_id,
        actor_user_id=actor_id,
        engine=body.engine,
        active_route=body.active_route,
    )


@router.post("/actions/{action_id}/confirm")
async def confirm_copilot_action(
    action_id: str,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    user: User | None = Depends(get_optional_user),
):
    """Confirm and execute a pending Action Diff Card."""
    tenant_id = parse_tenant_int(tenant_raw)
    actor_id = user.id if user is not None else None
    res = await _svc.confirm_action(
        action_id=action_id,
        db=db,
        tenant_id=tenant_id,
        actor_user_id=actor_id,
    )
    if res is None:
        raise HTTPException(status_code=404, detail="Pending action not found or expired")
    return res


@router.post("/actions/{action_id}/reject")
def reject_copilot_action(
    action_id: str,
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Cancel a pending Action Diff Card."""
    tenant_id = parse_tenant_int(tenant_raw)
    ok = _svc.reject_action(action_id=action_id, tenant_id=tenant_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Pending action not found or expired")
    return {"action_id": action_id, "status": "rejected"}


# ══════════════════════════════════════════════════════════════════════
# Per-Tenant Headless Antigravity CLI (`agy`) OAuth Authentication
# ══════════════════════════════════════════════════════════════════════


class AntigravityCodeSubmitRequest(BaseModel):
    session_id: str = Field(..., min_length=4, max_length=128)
    code: str = Field(..., min_length=4, max_length=2048)


class AntigravityCancelRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)


@router.get("/cli/antigravity/status")
def get_antigravity_cli_status(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Return per-tenant Antigravity CLI installation, login, and DB persistence status."""
    tenant_id = parse_tenant_int(tenant_raw)
    return _agy_auth.get_status(db, tenant_id)


@router.post("/cli/antigravity/login/start")
def start_antigravity_cli_login(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    user: User | None = Depends(get_optional_user),
):
    """Start headless `agy login --no-browser` for the current tenant and return OAuth URL."""
    tenant_id = parse_tenant_int(tenant_raw)
    actor_id = user.id if user is not None else None
    try:
        return _agy_auth.start_login(db, tenant_id, actor_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/cli/antigravity/login/submit")
def submit_antigravity_cli_code(
    body: AntigravityCodeSubmitRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    user: User | None = Depends(get_optional_user),
):
    """Submit the Google OAuth authorization code (or callback URL) for a tenant's pending session."""
    tenant_id = parse_tenant_int(tenant_raw)
    actor_id = user.id if user is not None else None
    try:
        return _agy_auth.submit_code(
            session_id=body.session_id,
            code=body.code,
            db=db,
            tenant_id=tenant_id,
            actor_user_id=actor_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/cli/antigravity/login/cancel")
def cancel_antigravity_cli_login(
    body: AntigravityCancelRequest | None = None,
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Cancel an in-flight Antigravity CLI login subprocess for the current tenant."""
    tenant_id = parse_tenant_int(tenant_raw)
    cancelled = _agy_auth.cancel_login(
        session_id=body.session_id if body else None,
        tenant_id=tenant_id,
    )
    return {"cancelled": cancelled}


@router.post("/cli/antigravity/logout")
def logout_antigravity_cli(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    user: User | None = Depends(get_optional_user),
):
    """Revoke and wipe the current tenant's isolated Antigravity CLI credentials."""
    tenant_id = parse_tenant_int(tenant_raw)
    actor_id = user.id if user is not None else None
    return _agy_auth.logout(db, tenant_id, actor_id)
