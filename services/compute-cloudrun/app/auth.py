"""Bearer authentication and payload size guards for Cloud Run compute endpoints."""
from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

MAX_BODY_BYTES = int(os.environ.get("COMPUTE_MAX_BODY_BYTES", str(8 * 1024 * 1024)))


def _configured_secret() -> str:
    return os.environ.get("COMPUTE_CLOUDRUN_SECRET", "").strip()


def require_compute_auth(authorization: str | None = Header(default=None)) -> None:
    """Verify constant-time Bearer token against ``COMPUTE_CLOUDRUN_SECRET``.

    Fails closed when ``COMPUTE_CLOUDRUN_SECRET`` is unset so an unconfigured
    public Cloud Run deployment never exposes unauthenticated compute.
    """
    expected = _configured_secret()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Compute service authentication is not configured",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token",
        )
    supplied = authorization[7:].strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Bearer token",
        )


class MaxBodySizeMiddleware(BaseHTTPMiddleware):
    """Reject oversized JSON payloads before parsing to prevent OOM abuse."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES) -> None:
        super().__init__(app)
        self._max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > self._max_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={"detail": f"Payload exceeds {self._max_bytes} bytes limit"},
                    )
            except ValueError:
                pass
        return await call_next(request)
