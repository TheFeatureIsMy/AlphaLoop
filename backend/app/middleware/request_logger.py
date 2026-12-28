"""Request logging, live user presence heartbeat, and operational telemetry middleware."""
from __future__ import annotations

import logging
import time
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.services.platform_telemetry import (
    record_telemetry_event,
    should_record_api_event,
    touch_device_session,
)

logger = logging.getLogger(__name__)


def _client_ip(request: Request) -> str | None:
    fwd = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return request.client.host[:64] if request.client and request.client.host else None


def _parse_int(val) -> int | None:
    try:
        return int(val) if val is not None else None
    except (TypeError, ValueError):
        return None


class RequestLoggerMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start_time = time.time()

        response = await call_next(request)

        duration = time.time() - start_time
        latency_ms = int(duration * 1000)

        logger.info(
            "%s %s %d %.3fs",
            request.method,
            request.url.path,
            response.status_code,
            duration,
        )
        response.headers["X-Process-Time"] = f"{duration:.3f}"

        try:
            user_id = _parse_int(getattr(request.state, "user_id", None))
            tenant_id = _parse_int(getattr(request.state, "tenant_id", None))
            sid = getattr(request.state, "sid", None)
            ip = _client_ip(request)
            if sid:
                touch_device_session(str(sid), ip_address=ip)

            if should_record_api_event(request.method, request.url.path, response.status_code, user_id):
                record_telemetry_event(
                    event_kind="api_error" if response.status_code >= 400 else "api_request",
                    user_id=user_id,
                    tenant_id=tenant_id,
                    method=request.method,
                    path=request.url.path,
                    status_code=response.status_code,
                    latency_ms=latency_ms,
                    error_code=f"HTTP_{response.status_code}" if response.status_code >= 400 else None,
                    error_message=getattr(request.state, "error_summary", None),
                    client_route=request.headers.get("x-client-route"),
                    user_agent=request.headers.get("user-agent"),
                    ip_address=ip,
                )
        except Exception:
            pass

        return response
