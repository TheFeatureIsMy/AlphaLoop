"""WebSocket authentication and tenant context helper."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

from fastapi import WebSocket

from app.config import settings
from app.services.auth import decode_token

_SESSION_ACTIVE_CACHE: dict[str, tuple[float, bool]] = {}
_SESSION_ACTIVE_TTL_S: float = 15.0


def invalidate_device_session_cache(sid: str | None = None) -> None:
    if sid is None:
        _SESSION_ACTIVE_CACHE.clear()
    else:
        _SESSION_ACTIVE_CACHE.pop(sid, None)


def is_device_session_active(sid: str | None) -> bool:
    """Return False if a bound DeviceSession is missing, revoked, or expired (15s TTL cache)."""
    if not sid:
        return True
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    now_m = time.monotonic()
    if not in_pytest:
        cached = _SESSION_ACTIVE_CACHE.get(sid)
        if cached and (now_m - cached[0]) < _SESSION_ACTIVE_TTL_S:
            return cached[1]
    from app.database import SessionLocal
    from app.models.tenant import DeviceSession

    session_db = SessionLocal()
    try:
        session = session_db.get(DeviceSession, sid)
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        active = not (
            session is None
            or session.revoked_at is not None
            or (session.expires_at is not None and session.expires_at < now_naive)
        )
        if not in_pytest:
            if len(_SESSION_ACTIVE_CACHE) > 2000:
                _SESSION_ACTIVE_CACHE.clear()
            _SESSION_ACTIVE_CACHE[sid] = (now_m, active)
        return active
    finally:
        session_db.close()


def _extract_ws_credentials(websocket: WebSocket) -> tuple[str | None, tuple[str, ...]]:
    ticket = websocket.query_params.get("ticket")
    if ticket:
        return ticket.strip(), ("ws_ticket",)
    auth_header = websocket.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip(), ("access",)
    return None, ()


async def authenticate_websocket(websocket: WebSocket) -> dict | None:
    """Verify WebSocket handshake credentials when auth_required is enabled.

    Accepts either a short-lived ``?ticket=<ws_ticket>`` query param or an
    ``Authorization: Bearer <access_token>`` header. Closes with 1008 on failure.
    """
    if not settings.auth_required:
        return {"user_id": None, "tenant_id": None, "role": None}

    token, allowed_types = _extract_ws_credentials(websocket)
    payload = decode_token(token) if token else None
    if (
        not payload
        or payload.get("type") not in allowed_types
        or "sub" not in payload
        or not is_device_session_active(payload.get("sid"))
    ):
        await websocket.close(code=1008, reason="Authentication required")
        return None

    tenant_id: int | None = None
    if payload.get("tid") is not None:
        try:
            tenant_id = int(payload["tid"])
        except (TypeError, ValueError):
            tenant_id = None

    return {
        "user_id": payload["sub"],
        "tenant_id": tenant_id,
        "role": payload.get("role"),
    }
