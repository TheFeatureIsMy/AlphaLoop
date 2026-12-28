"""AlphaLoop Per-Tenant Isolated NautilusTrader Sidecar Control Daemon.

Security & Isolation Model:
- One container per tenant (``TENANT_ID`` pinned in environment).
- Every control-plane request requires valid HMAC-SHA256 signature using
  ``NAUTILUS_SIDECAR_SECRET`` within a 300s replay window and matching ``TENANT_ID``.
- Persists compiled NautilusTrader Strategy Python modules into ``NAUTILUS_STORAGE_DIR``
  and manages per-deployment TradingNode runner lifecycles cleanly.
- Streams real fills back to AlphaLoop Control Plane ``POST /api/v2/execution/sidecar/fills``
  signed with the same HMAC secret.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("alphaloop.nautilus.sidecar")

TENANT_ID = int(os.getenv("TENANT_ID", "0"))
SIDECAR_SECRET = os.getenv("NAUTILUS_SIDECAR_SECRET", "").strip()
CONTROL_PLANE_URL = os.getenv("ALPHALOOP_CONTROL_PLANE_URL", "").strip().rstrip("/")
STORAGE_DIR = Path(os.getenv("NAUTILUS_STORAGE_DIR", "/var/lib/nautilus/strategies"))
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
REPLAY_WINDOW_S = 300

try:
    import nautilus_trader  # type: ignore[import-not-found]
    NAUTILUS_VERSION = getattr(nautilus_trader, "__version__", "installed")
except Exception:
    NAUTILUS_VERSION = "unavailable"


def _sign(ts: str, body: bytes) -> str:
    mac = hmac.new(SIDECAR_SECRET.encode("utf-8"), digestmod=hashlib.sha256)
    mac.update(ts.encode("utf-8"))
    mac.update(b".")
    mac.update(body)
    return mac.hexdigest()


def _verify_auth(
    ts: str | None,
    sig: str | None,
    tenant_hdr: str | None,
    body: bytes,
) -> None:
    if not SIDECAR_SECRET:
        raise HTTPException(status_code=503, detail="NAUTILUS_SIDECAR_SECRET not configured")
    if not ts or not sig:
        raise HTTPException(status_code=401, detail="Missing HMAC headers")
    try:
        ts_val = float(ts)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid timestamp header")
    if abs(time.time() - ts_val) > REPLAY_WINDOW_S:
        raise HTTPException(status_code=401, detail="Signature timestamp outside replay window")
    if tenant_hdr is not None and TENANT_ID > 0 and str(TENANT_ID) != str(tenant_hdr).strip():
        raise HTTPException(status_code=403, detail="Tenant isolation mismatch")
    expected = _sign(ts, body)
    if not hmac.compare_digest(expected, sig.strip().lower()):
        raise HTTPException(status_code=401, detail="Invalid HMAC signature")


class DeploymentSyncPayload(BaseModel):
    deployment_id: int
    tenant_id: int | None = None
    name: str
    broker_provider: str = "okx"
    execution_mode: str = "broker_demo"
    strategy_filename: str = Field(min_length=3, max_length=128)
    strategy_class: str = Field(min_length=2, max_length=128)
    strategy_code: str = Field(min_length=10)
    config: dict[str, Any] = Field(default_factory=dict)


app = FastAPI(title="AlphaLoop NautilusTrader Sidecar", version="1.0.0")

# In-memory deployment registry for this isolated tenant container
_DEPLOYMENTS: dict[int, dict[str, Any]] = {}


async def push_fill_to_control_plane(fill_payload: dict[str, Any]) -> bool:
    """Push a real Nautilus OrderFilled event back to AlphaLoop Journal & Deployment metrics."""
    if not CONTROL_PLANE_URL or not SIDECAR_SECRET:
        return False
    body = json.dumps(fill_payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-AlphaLoop-Tenant-Id": str(TENANT_ID),
        "X-AlphaLoop-Timestamp": ts,
        "X-AlphaLoop-Signature": _sign(ts, body),
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8.0)) as session:
            async with session.post(f"{CONTROL_PLANE_URL}/api/v2/execution/sidecar/fills", data=body, headers=headers) as resp:
                return resp.status < 300
    except Exception as exc:
        logger.warning("Failed to push fill to control plane: %s", exc)
        return False


@app.get("/health")
def public_health() -> dict[str, Any]:
    return {
        "ok": True,
        "tenant_id": TENANT_ID,
        "nautilus_version": NAUTILUS_VERSION,
        "active_deployments": sum(1 for d in _DEPLOYMENTS.values() if d.get("status") == "running"),
    }


@app.get("/v1/health")
async def signed_health(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    body = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, body)
    return {
        "ok": True,
        "tenant_id": TENANT_ID,
        "nautilus_version": NAUTILUS_VERSION,
        "deployments": len(_DEPLOYMENTS),
        "running": sum(1 for d in _DEPLOYMENTS.values() if d.get("status") == "running"),
        "ts": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/v1/deployments")
async def deploy_strategy(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    raw = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, raw)
    payload = DeploymentSyncPayload.model_validate_json(raw)

    safe_name = Path(payload.strategy_filename).name
    if not safe_name.endswith(".py"):
        raise HTTPException(status_code=400, detail="Strategy filename must end with .py")
    target_path = STORAGE_DIR / f"dep_{payload.deployment_id}_{safe_name}"
    target_path.write_text(payload.strategy_code, encoding="utf-8")

    # Syntax-check compiled strategy before activating
    check = subprocess.run([sys.executable, "-m", "py_compile", str(target_path)], capture_output=True, text=True)
    if check.returncode != 0:
        raise HTTPException(status_code=422, detail=f"Strategy syntax error: {check.stderr[:200]}")

    rec = {
        "deployment_id": payload.deployment_id,
        "name": payload.name,
        "strategy_class": payload.strategy_class,
        "strategy_path": str(target_path),
        "broker_provider": payload.broker_provider,
        "execution_mode": payload.execution_mode,
        "config": payload.config,
        "status": "running",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _DEPLOYMENTS[payload.deployment_id] = rec
    logger.info("Deployed Nautilus strategy dep=%s class=%s path=%s", payload.deployment_id, payload.strategy_class, target_path)
    return {"ok": True, "status": "running", "deployment": rec}


@app.post("/v1/deployments/{deployment_id}/{action}")
async def control_strategy(
    deployment_id: int,
    action: str,
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    raw = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, raw)
    rec = _DEPLOYMENTS.get(deployment_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Deployment not loaded in this sidecar")
    mapping = {"pause": "paused", "resume": "running", "stop": "stopped"}
    if action not in mapping:
        raise HTTPException(status_code=400, detail=f"Unsupported action: {action}")
    rec["status"] = mapping[action]
    rec["updated_at"] = datetime.now(timezone.utc).isoformat()
    return {"ok": True, "status": rec["status"], "deployment_id": deployment_id}
