"""Superadmin Platform Observatory & Frontend Crash/Error Beacon Router.

Privacy & Security:
- ``/api/admin/platform/*`` requires ``require_superuser`` (regular tenants get 403).
- Never exposes API keys, secrets, prompt contents, or private account balances.
- Only aggregates operational metadata: online presence, feature usage counts,
  provider category counts, and redacted API/frontend error logs.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import distinct, func
from sqlalchemy.orm import Session

from app.database import WorkerSessionLocal, get_db
from app.models.provider_config import ProviderConfig
from app.models.telemetry import PlatformTelemetryEvent
from app.models.tenant import DeviceSession, Membership, Tenant
from app.models.user import User
from app.security.deps import (
    get_current_tenant_id,
    get_optional_user,
    parse_tenant_int,
    require_superuser,
)
from app.security.secret_redactor import redact_secrets
from app.services.platform_telemetry import FEATURE_LABELS, record_telemetry_event

router = APIRouter(tags=["platform-observatory"])

ONLINE_WINDOW_MINUTES = 5


class ClientErrorReport(BaseModel):
    error_code: str = Field(default="JS_ERROR", max_length=64)
    error_message: str = Field(min_length=1, max_length=1500)
    client_route: str = Field(default="", max_length=256)
    component_stack: str | None = Field(default=None, max_length=1200)
    feature_key: str | None = Field(default="frontend", max_length=48)


class UserFeedbackCreate(BaseModel):
    category: Literal["idea", "bug", "ux"] = "idea"
    title: str = Field(default="", max_length=120)
    content: str = Field(min_length=2, max_length=1500)
    client_route: str = Field(default="", max_length=256)


def _to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _client_ip(request: Request) -> str | None:
    fwd = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return request.client.host[:64] if request.client and request.client.host else None


@router.post("/api/telemetry/client-error", status_code=202)
def report_client_error(
    body: ClientErrorReport,
    request: Request,
    user: User | None = Depends(get_optional_user),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    db: Session = Depends(get_db),
):
    """Lightweight beacon for frontend JS crashes, ErrorBoundary catches, and unhandled rejections."""
    tenant_id = parse_tenant_int(tenant_raw)
    combined = body.error_message.strip()
    if body.component_stack:
        combined = f"{combined} | {body.component_stack.strip()[:300]}"
    record_telemetry_event(
        event_kind="frontend_error",
        user_id=user.id if user else None,
        username=user.username if user else None,
        tenant_id=tenant_id,
        feature_key=body.feature_key or "frontend",
        method="CLIENT",
        path=body.client_route or "/",
        status_code=0,
        error_code=body.error_code,
        error_message=redact_secrets(combined),
        client_route=body.client_route or "/",
        user_agent=request.headers.get("user-agent"),
        ip_address=_client_ip(request),
        db=db,
    )
    return {"accepted": True}


@router.post("/api/telemetry/feedback", status_code=201)
def submit_user_feedback(
    body: UserFeedbackCreate,
    request: Request,
    user: User | None = Depends(get_optional_user),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    db: Session = Depends(get_db),
):
    """Simple in-app suggestion & bug feedback box visible in the superadmin observatory."""
    tenant_id = parse_tenant_int(tenant_raw)
    title_clean = body.title.strip()
    content_clean = body.content.strip()
    combined = f"【{title_clean}】{content_clean}" if title_clean else content_clean
    record_telemetry_event(
        event_kind="user_feedback",
        user_id=user.id if user else None,
        username=user.username if user else "anonymous",
        tenant_id=tenant_id,
        feature_key="feedback",
        method="FEEDBACK",
        path=body.client_route or "/",
        status_code=0,  # 0 = open, 200 = resolved
        error_code=body.category,
        error_message=redact_secrets(combined),
        client_route=body.client_route or "/",
        user_agent=request.headers.get("user-agent"),
        ip_address=_client_ip(request),
        db=db,
    )
    return {"ok": True, "category": body.category}


def _aggregate_tenant_provider_counts() -> dict[int, dict[str, int]]:
    """Count configured providers by category per tenant (uses worker engine to bypass RLS safely)."""
    counts: dict[int, dict[str, int]] = defaultdict(lambda: {"llm": 0, "cex": 0, "notification": 0, "total": 0})
    wdb = WorkerSessionLocal()
    try:
        rows = wdb.query(
            ProviderConfig.tenant_id,
            ProviderConfig.category,
            ProviderConfig.credential_status,
            ProviderConfig.provider_name,
            ProviderConfig.enabled,
        ).all()
        for tid, cat, cred_st, pname, enabled in rows:
            if tid is None or not enabled:
                continue
            if cred_st != "configured" and pname not in ("futu", "qmt_bridge", "ollama"):
                continue
            bucket = counts[int(tid)]
            bucket["total"] += 1
            if cat in ("llm", "cex", "notification"):
                bucket[cat] += 1
    except Exception:
        pass
    finally:
        wdb.close()
    return counts


@router.get("/api/admin/platform/overview")
def get_platform_overview(
    hours: int = Query(default=24, ge=1, le=168),
    error_kind: Literal["all", "server_5xx", "client_4xx", "frontend"] = Query(default="all"),
    user_id: int | None = Query(default=None),
    _admin: User | None = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    """Superadmin-only platform observatory: users, live presence, feature usage, and error stream."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=hours)
    online_cutoff = now - timedelta(minutes=ONLINE_WINDOW_MINUTES)

    all_users = db.query(User).order_by(User.id.asc()).all()
    user_map = {u.id: u for u in all_users}
    tenants = {t.id: t for t in db.query(Tenant).all()}
    memberships = db.query(Membership).order_by(Membership.id.asc()).all()
    primary_membership: dict[int, Membership] = {}
    for m in memberships:
        primary_membership.setdefault(m.user_id, m)

    # Device sessions for live online presence & IP/device info
    sessions = db.query(DeviceSession).filter(DeviceSession.revoked_at.is_(None)).all()
    sessions_by_user: dict[int, list[DeviceSession]] = defaultdict(list)
    for s in sessions:
        sessions_by_user[s.user_id].append(s)

    provider_counts = _aggregate_tenant_provider_counts()

    # Window aggregates are computed in SQL: a capped sample would silently understate a busy window.
    kind = PlatformTelemetryEvent.event_kind
    in_window = PlatformTelemetryEvent.created_at >= since
    error_kinds = ("api_error", "frontend_error")

    def _count(*conditions) -> int:
        return int(db.query(func.count(PlatformTelemetryEvent.id)).filter(in_window, *conditions).scalar() or 0)

    def _by_user(*conditions) -> dict[int, int]:
        rows = (
            db.query(PlatformTelemetryEvent.user_id, func.count(PlatformTelemetryEvent.id))
            .filter(in_window, *conditions)
            .group_by(PlatformTelemetryEvent.user_id)
            .all()
        )
        return {int(uid): int(cnt) for uid, cnt in rows if uid is not None}

    total_requests = _count(kind == "api_request")
    total_errors = _count(kind.in_(error_kinds))
    frontend_errors = _count(kind == "frontend_error")
    server_5xx = _count(kind == "api_error", PlatformTelemetryEvent.status_code >= 500)
    req_by_user = _by_user(kind == "api_request")
    err_by_user = _by_user(kind.in_(error_kinds))

    fkey_col = func.coalesce(PlatformTelemetryEvent.feature_key, "other")
    features_by_user: dict[int, Counter[str]] = defaultdict(Counter)
    for uid, fk, cnt in (
        db.query(PlatformTelemetryEvent.user_id, fkey_col, func.count(PlatformTelemetryEvent.id))
        .filter(in_window, kind == "api_request", fkey_col.notin_(("other", "frontend")))
        .group_by(PlatformTelemetryEvent.user_id, fkey_col)
        .all()
    ):
        if uid is not None:
            features_by_user[int(uid)][fk] = int(cnt)

    # Presence and last IP come from the most recent activity sample.
    last_event_by_user: dict[int, datetime] = {}
    last_ip_by_user: dict[int, str] = {}
    for uid, ip, created in (
        db.query(PlatformTelemetryEvent.user_id, PlatformTelemetryEvent.ip_address, PlatformTelemetryEvent.created_at)
        .filter(in_window, PlatformTelemetryEvent.user_id.isnot(None), kind != "user_feedback")
        .order_by(PlatformTelemetryEvent.created_at.desc())
        .limit(3000)
        .all()
    ):
        ev_time = _to_utc(created)
        if ev_time is None:
            continue
        if uid not in last_event_by_user or ev_time > last_event_by_user[uid]:
            last_event_by_user[uid] = ev_time
        if ip and uid not in last_ip_by_user:
            last_ip_by_user[uid] = ip

    error_filters = [kind.in_(error_kinds)]
    if user_id is not None:
        error_filters.append(PlatformTelemetryEvent.user_id == user_id)
    if error_kind == "server_5xx":
        error_filters += [kind == "api_error", PlatformTelemetryEvent.status_code >= 500]
    elif error_kind == "client_4xx":
        error_filters += [
            kind == "api_error",
            PlatformTelemetryEvent.status_code >= 400,
            PlatformTelemetryEvent.status_code < 500,
        ]
    elif error_kind == "frontend":
        error_filters.append(kind == "frontend_error")

    filtered_errors: list[dict[str, Any]] = []
    for ev in (
        db.query(PlatformTelemetryEvent)
        .filter(in_window, *error_filters)
        .order_by(PlatformTelemetryEvent.created_at.desc())
        .limit(100)
        .all()
    ):
        uid = ev.user_id
        fkey = ev.feature_key or "other"
        u_obj = user_map.get(uid) if uid is not None else None
        filtered_errors.append(
            {
                "id": ev.id,
                "created_at": (_to_utc(ev.created_at) or now).isoformat(),
                "event_kind": ev.event_kind,
                "user_id": uid,
                "username": ev.username or (u_obj.username if u_obj else "anonymous"),
                "tenant_id": ev.tenant_id,
                "feature_key": fkey,
                "feature_label": FEATURE_LABELS.get(fkey, fkey),
                "method": ev.method or "",
                "path": ev.path or "",
                "status_code": ev.status_code,
                "latency_ms": ev.latency_ms,
                "error_code": ev.error_code or "",
                "error_message": ev.error_message or "",
                "client_route": ev.client_route or "",
                "ip_address": ev.ip_address or "",
            }
        )

    users_out: list[dict[str, Any]] = []
    online_count = 0
    active_window_count = 0
    for u in all_users:
        mem = primary_membership.get(u.id)
        tid = mem.tenant_id if mem else None
        tenant = tenants.get(tid) if tid is not None else None
        u_sessions = sessions_by_user.get(u.id, [])
        latest_sess = max(
            u_sessions,
            key=lambda s: _to_utc(s.last_seen_at) or _to_utc(s.created_at) or datetime.min.replace(tzinfo=timezone.utc),
            default=None,
        )
        sess_seen = _to_utc(latest_sess.last_seen_at) if latest_sess else None
        ev_seen = last_event_by_user.get(u.id)
        last_seen = max([t for t in (sess_seen, ev_seen) if t is not None], default=None)
        is_online = bool(last_seen and last_seen >= online_cutoff)
        if is_online:
            online_count += 1
        if last_seen and last_seen >= since:
            active_window_count += 1

        top_feats = [
            {"key": k, "label": FEATURE_LABELS.get(k, k), "count": c}
            for k, c in features_by_user[u.id].most_common(4)
        ]
        p_counts = provider_counts.get(tid, {"llm": 0, "cex": 0, "notification": 0, "total": 0}) if tid is not None else {"llm": 0, "cex": 0, "notification": 0, "total": 0}
        users_out.append(
            {
                "user_id": u.id,
                "username": u.username,
                "email": u.email,
                "is_active": bool(u.is_active),
                "is_superuser": bool(u.is_superuser),
                "tenant_id": tid,
                "tenant_name": tenant.name if tenant else "—",
                "role": mem.role if mem else "—",
                "plan": tenant.plan if tenant else "free",
                "created_at": _to_utc(u.created_at).isoformat() if u.created_at else None,
                "last_seen_at": last_seen.isoformat() if last_seen else None,
                "online": is_online,
                "active_sessions": len(u_sessions),
                "last_ip": (latest_sess.ip_address if latest_sess and latest_sess.ip_address else None) or last_ip_by_user.get(u.id) or "",
                "last_device": (latest_sess.device_name or latest_sess.user_agent or "")[:120] if latest_sess else "",
                "provider_counts": p_counts,
                "requests_window": req_by_user.get(u.id, 0),
                "errors_window": err_by_user.get(u.id, 0),
                "top_features": top_feats,
            }
        )

    # Sort users: online first, then most recently active
    users_out.sort(key=lambda r: (1 if r["online"] else 0, r["last_seen_at"] or ""), reverse=True)

    usage_rows = (
        db.query(
            fkey_col,
            func.count(PlatformTelemetryEvent.id),
            func.count(distinct(PlatformTelemetryEvent.user_id)),
            func.avg(PlatformTelemetryEvent.latency_ms),
        )
        .filter(in_window, kind == "api_request")
        .group_by(fkey_col)
        .all()
    )
    error_counts = {
        fk: int(cnt)
        for fk, cnt in (
            db.query(fkey_col, func.count(PlatformTelemetryEvent.id))
            .filter(in_window, kind.in_(error_kinds))
            .group_by(fkey_col)
            .all()
        )
    }

    feature_usage = []
    seen_fkeys: set[str] = set()
    for fk, ev_count, uniq_users, avg_lat in usage_rows:
        seen_fkeys.add(fk)
        feature_usage.append(
            {
                "feature_key": fk,
                "label": FEATURE_LABELS.get(fk, fk),
                "events": int(ev_count),
                "unique_users": int(uniq_users),
                "errors": error_counts.get(fk, 0),
                "avg_latency_ms": int(avg_lat) if avg_lat is not None else None,
            }
        )
    for fk, cnt in error_counts.items():
        if fk in seen_fkeys:
            continue
        feature_usage.append(
            {
                "feature_key": fk,
                "label": FEATURE_LABELS.get(fk, fk),
                "events": 0,
                "unique_users": 0,
                "errors": cnt,
                "avg_latency_ms": None,
            }
        )
    feature_usage.sort(key=lambda x: (x["events"] + x["errors"]), reverse=True)

    # Load recent user feedback items (last 60, across all time so ideas don't vanish after 24h)
    fb_rows = (
        db.query(PlatformTelemetryEvent)
        .filter(PlatformTelemetryEvent.event_kind == "user_feedback")
        .order_by(PlatformTelemetryEvent.created_at.desc())
        .limit(60)
        .all()
    )
    feedback_items = []
    open_feedback_count = 0
    for fb in fb_rows:
        resolved_flag = (fb.status_code or 0) == 200
        if not resolved_flag:
            open_feedback_count += 1
        u_obj = user_map.get(fb.user_id) if fb.user_id is not None else None
        feedback_items.append(
            {
                "id": fb.id,
                "created_at": (_to_utc(fb.created_at) or now).isoformat(),
                "category": fb.error_code or "idea",
                "username": fb.username or (u_obj.username if u_obj else "anonymous"),
                "user_id": fb.user_id,
                "tenant_id": fb.tenant_id,
                "content": fb.error_message or "",
                "client_route": fb.client_route or "/",
                "resolved": resolved_flag,
            }
        )

    return {
        "window_hours": hours,
        "summary": {
            "total_users": len(all_users),
            "online_users": online_count,
            "active_users_window": active_window_count,
            "total_tenants": len(tenants),
            "requests_window": total_requests,
            "errors_window": total_errors,
            "server_5xx_window": server_5xx,
            "frontend_errors_window": frontend_errors,
            "open_feedback_count": open_feedback_count,
        },
        "users": users_out,
        "feature_usage": feature_usage,
        "recent_errors": filtered_errors,
        "feedback_items": feedback_items,
        "checked_at": now.isoformat(),
    }


@router.post("/api/admin/platform/feedback/{feedback_id}/resolve")
def toggle_feedback_resolved(
    feedback_id: int,
    resolved: bool = Query(default=True),
    _admin: User | None = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    from fastapi import HTTPException

    row = db.get(PlatformTelemetryEvent, feedback_id)
    if row is None or row.event_kind != "user_feedback":
        raise HTTPException(status_code=404, detail="Feedback not found")
    row.status_code = 200 if resolved else 0
    db.commit()
    return {"id": row.id, "resolved": resolved}


@router.delete("/api/admin/platform/errors")
def clear_platform_errors(
    older_than_days: int = Query(default=0, ge=0, le=90),
    _admin: User | None = Depends(require_superuser),
    db: Session = Depends(get_db),
):
    """Clear resolved/old error telemetry rows (0 = clear all error rows)."""
    q = db.query(PlatformTelemetryEvent).filter(
        PlatformTelemetryEvent.event_kind.in_(["api_error", "frontend_error"])
    )
    if older_than_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
        q = q.filter(PlatformTelemetryEvent.created_at < cutoff)
    deleted = q.delete(synchronize_session=False)
    db.commit()
    return {"deleted": int(deleted)}
