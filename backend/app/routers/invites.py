"""Tenant invite links (email delivery is optional/out of band).

Supports both:
- ``join_tenant``: invite a teammate into the inviter's existing tenant with a scoped role.
- ``new_tenant``: invite a friend/client to register their own completely isolated SaaS tenant
  (their own API keys, strategies, and positions; zero shared data with inviter).
- Optional ``email``: leave empty to generate a one-time shareable registration link where the
  recipient enters their own email when signing up.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.tenant import Membership, Tenant, TenantInvite
from app.models.user import User, UserSettings
from app.routers.auth import _slug_for, get_current_user
from app.routers.members import _require_manager, _tenant_id
from app.security.deps import get_current_tenant_id
from app.services.auth import get_password_hash
from app.services.tenant_audit import record_tenant_audit
from app.services.tenant_limits import enforce_member_limit

router = APIRouter(prefix="/auth/invites", tags=["invites"])

Role = Literal["owner", "admin", "trader", "viewer"]
InviteMode = Literal["join_tenant", "new_tenant"]


class InviteCreate(BaseModel):
    email: str = Field(default="", max_length=320)
    role: Role = "viewer"
    invite_mode: InviteMode = "join_tenant"
    expires_days: int = Field(default=7, ge=1, le=30)


class InviteAccept(BaseModel):
    token: str
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    email: str | None = Field(default=None, max_length=320)


class InviteResponse(BaseModel):
    id: str
    email: str
    role: str
    invite_mode: str = "join_tenant"
    expires_at: datetime
    accepted: bool


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _set_pg_tenant_rls(db: Session, tenant_id: int) -> None:
    """Explicitly set transaction-local app.tenant_id so RLS inserts on tenant_audit_logs succeed."""
    try:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(
                text("SELECT set_config('app.tenant_id', :tid, true)"),
                {"tid": str(tenant_id)},
            )
    except Exception:
        pass


@router.post("", status_code=201)
def create_invite(
    body: InviteCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = _tenant_id(tenant_raw)
    _require_manager(db, tenant_id, user)
    _set_pg_tenant_rls(db, tenant_id)

    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    clean_email = (body.email or "").strip().lower()
    effective_role = "owner" if body.invite_mode == "new_tenant" else body.role

    token = secrets.token_urlsafe(32)
    invite = TenantInvite(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        email=clean_email,
        role=effective_role,
        invite_mode=body.invite_mode,
        token_hash=_hash(token),
        created_by=user.id,
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=body.expires_days),
    )
    db.add(invite)
    record_tenant_audit(
        db,
        tenant_id,
        "invite.create",
        actor_user_id=user.id,
        detail={"email": clean_email or "(open_link)", "role": effective_role, "invite_mode": body.invite_mode},
    )
    db.commit()

    from app.config import settings
    from app.services.email_service import EmailService

    # Prefer configured public_base_url, or fall back to browser Origin header if public_base_url is still localhost
    base_url = (settings.public_base_url or "").strip().rstrip("/")
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin and (not base_url or "localhost" in base_url or "127.0.0.1" in base_url):
        base_url = origin
    link = f"{base_url}/?invite_token={token}" if base_url else f"/?invite_token={token}"

    email_sent = False
    if clean_email:
        email_sent = EmailService().send_invite(
            to=clean_email,
            link=link,
            tenant_name=tenant.name if tenant else "AlphaLoop",
        )
    return {
        "id": invite.id,
        "email": invite.email,
        "role": invite.role,
        "invite_mode": invite.invite_mode or "join_tenant",
        "expires_at": invite.expires_at,
        "token": token,
        "accept_path": "/auth/invites/accept",
        "invite_link": link,
        "email_sent": email_sent,
    }


@router.get("", response_model=list[InviteResponse])
def list_invites(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tenant_id = _tenant_id(tenant_raw)
    _require_manager(db, tenant_id, user)
    _set_pg_tenant_rls(db, tenant_id)
    rows = (
        db.query(TenantInvite)
        .filter(TenantInvite.tenant_id == tenant_id)
        .order_by(TenantInvite.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        InviteResponse(
            id=row.id,
            email=row.email or "",
            role=row.role,
            invite_mode=getattr(row, "invite_mode", None) or "join_tenant",
            expires_at=row.expires_at,
            accepted=row.accepted_at is not None,
        )
        for row in rows
    ]


@router.get("/preview")
def preview_invite(
    token: str = Query(..., min_length=8),
    db: Session = Depends(get_db),
):
    """Public metadata lookup so InviteAcceptPage can display workspace/mode & email requirement."""
    invite = db.query(TenantInvite).filter(TenantInvite.token_hash == _hash(token)).first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if invite is None:
        raise HTTPException(status_code=404, detail="邀请链接不存在或已失效")
    if invite.accepted_at is not None:
        raise HTTPException(status_code=400, detail="该邀请链接已被使用，请让管理员重新生成")
    if invite.expires_at < now:
        raise HTTPException(status_code=400, detail="该邀请链接已过期，请让管理员重新生成")

    tenant = db.get(Tenant, invite.tenant_id)
    mode = getattr(invite, "invite_mode", None) or "join_tenant"
    return {
        "valid": True,
        "email": invite.email or "",
        "requires_email": not bool((invite.email or "").strip()),
        "role": invite.role,
        "invite_mode": mode,
        "tenant_name": tenant.name if tenant else "AlphaLoop",
        "expires_at": invite.expires_at,
    }


@router.post("/accept", status_code=201)
def accept_invite(body: InviteAccept, db: Session = Depends(get_db)):
    invite = db.query(TenantInvite).filter(
        TenantInvite.token_hash == _hash(body.token)
    ).first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if invite is None or invite.accepted_at is not None or invite.expires_at < now:
        raise HTTPException(status_code=400, detail="Invite is invalid or expired")

    # Set PostgreSQL RLS context to inviter's tenant before writing audit log
    _set_pg_tenant_rls(db, invite.tenant_id)

    clean_username = body.username.strip()
    clean_email = (invite.email or "").strip().lower() or (body.email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=422, detail="请提供有效的注册邮箱")

    if db.query(User).filter(
        (User.username == clean_username) | (User.email == clean_email)
    ).first():
        raise HTTPException(status_code=409, detail="用户名或邮箱已被注册")

    inviter_tenant = db.get(Tenant, invite.tenant_id)
    if inviter_tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    mode = getattr(invite, "invite_mode", None) or "join_tenant"

    if mode == "new_tenant":
        # Create a brand-new completely isolated SaaS tenant for the invited user
        user = User(
            username=clean_username,
            email=clean_email,
            hashed_password=get_password_hash(body.password),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.flush()

        new_tenant = Tenant(name=clean_username, slug=_slug_for(clean_username))
        db.add(new_tenant)
        db.flush()
        db.add(Membership(user_id=user.id, tenant_id=new_tenant.id, role="owner"))
        db.add(UserSettings(user_id=user.id))
        invite.accepted_at = now
        if not invite.email:
            invite.email = clean_email
        record_tenant_audit(
            db,
            invite.tenant_id,
            "invite.accept",
            actor_user_id=user.id,
            detail={"email": clean_email, "role": "owner", "invite_mode": "new_tenant", "created_tenant_id": new_tenant.id},
        )
        db.commit()
        return {
            "status": "accepted",
            "user_id": user.id,
            "tenant_id": new_tenant.id,
            "invite_mode": "new_tenant",
            "username": user.username,
        }

    # join_tenant: add user to inviter's existing workspace
    current = db.query(Membership).filter(
        Membership.tenant_id == invite.tenant_id
    ).count()
    enforce_member_limit(db, inviter_tenant, current)

    user = User(
        username=clean_username,
        email=clean_email,
        hashed_password=get_password_hash(body.password),
        is_active=True,
        is_superuser=False,
    )
    db.add(user)
    db.flush()
    db.add(Membership(user_id=user.id, tenant_id=invite.tenant_id, role=invite.role))
    db.add(UserSettings(user_id=user.id))
    invite.accepted_at = now
    if not invite.email:
        invite.email = clean_email
    record_tenant_audit(
        db,
        invite.tenant_id,
        "invite.accept",
        actor_user_id=user.id,
        detail={"email": clean_email, "role": invite.role, "invite_mode": "join_tenant"},
    )
    db.commit()
    return {
        "status": "accepted",
        "user_id": user.id,
        "tenant_id": invite.tenant_id,
        "invite_mode": "join_tenant",
        "username": user.username,
    }
