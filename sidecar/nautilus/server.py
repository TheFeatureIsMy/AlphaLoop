"""AlphaLoop NautilusTrader Sidecar v2 Control Daemon.

Security & Supervision Model:
- Every ``/v1/*`` request requires valid HMAC-SHA256 signature using
  ``NAUTILUS_SIDECAR_SECRET`` within a 300s replay window.
- Supervises isolated ``TradingNode`` and ``BacktestNode`` subprocesses via
  ``NautilusRuntimeManager`` (first-class native Python ``Strategy`` classes).
- Streams real fills back to AlphaLoop Control Plane ``POST /api/v2/execution/sidecar/fills``
  signed with the same HMAC secret.
- Exposes ``POST /v1/emergency/stop`` with a persistent disk kill-switch sentinel.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from runtime_manager import (
    SUPPORTED_VENUES,
    NautilusRuntimeManager,
    RuntimeHaltedError,
    StrategyValidationError,
)

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("alphaloop.nautilus.sidecar")

TENANT_ID = int(os.getenv("TENANT_ID", "0"))
SIDECAR_SECRET = os.getenv("NAUTILUS_SIDECAR_SECRET", "").strip()
CONTROL_PLANE_URL = os.getenv("ALPHALOOP_CONTROL_PLANE_URL", "").strip().rstrip("/")
STORAGE_DIR = Path(os.getenv("NAUTILUS_STORAGE_DIR", "/var/lib/nautilus/strategies"))
SPAWN_PROCESSES = os.getenv("NAUTILUS_SPAWN_PROCESSES", "true").strip().lower() not in ("0", "false", "no")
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
    broker_provider: str = "binance"
    execution_mode: str = "paper"
    strategy_source: str = "nautilus_native"
    strategy_filename: str = Field(min_length=3, max_length=128)
    strategy_class: str = Field(min_length=2, max_length=128)
    strategy_code: str = Field(min_length=10)
    config: dict[str, Any] = Field(default_factory=dict)


class BacktestJobPayload(BaseModel):
    strategy_filename: str = Field(min_length=3, max_length=128)
    strategy_class: str = Field(min_length=2, max_length=128)
    strategy_code: str = Field(min_length=10)
    config: dict[str, Any] = Field(default_factory=dict)
    cost_multipliers: list[float] = Field(default_factory=lambda: [1.0, 2.0, 3.0])


class EmergencyPayload(BaseModel):
    reason: str = "emergency_stop"


runtime = NautilusRuntimeManager(
    storage_dir=STORAGE_DIR,
    tenant_id=TENANT_ID,
    sidecar_secret=SIDECAR_SECRET,
    control_plane_url=CONTROL_PLANE_URL,
    spawn_processes=SPAWN_PROCESSES,
)

app = FastAPI(title="AlphaLoop NautilusTrader Sidecar v2", version="2.0.0")


@app.get("/health")
def public_health() -> dict[str, Any]:
    return {
        "ok": True,
        "tenant_id": TENANT_ID,
        "nautilus_version": NAUTILUS_VERSION,
        "halted": runtime.is_halted,
        "halt_reason": runtime.halt_reason,
        "active_deployments": runtime.count_running(),
        "supported_venues": list(SUPPORTED_VENUES),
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
    deps = runtime.list_deployments()
    return {
        "ok": True,
        "tenant_id": TENANT_ID,
        "nautilus_version": NAUTILUS_VERSION,
        "halted": runtime.is_halted,
        "halt_reason": runtime.halt_reason,
        "deployments": len(deps),
        "running": runtime.count_running(),
        "supported_venues": list(SUPPORTED_VENUES),
        "ts": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/v1/deployments")
async def list_deployments(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    body = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, body)
    deps = runtime.list_deployments()
    return {"ok": True, "halted": runtime.is_halted, "deployments": deps, "total": len(deps)}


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
    try:
        rec = await runtime.deploy(
            deployment_id=payload.deployment_id,
            name=payload.name,
            broker_provider=payload.broker_provider,
            execution_mode=payload.execution_mode,
            strategy_source=payload.strategy_source,
            strategy_filename=payload.strategy_filename,
            strategy_class=payload.strategy_class,
            strategy_code=payload.strategy_code,
            config=payload.config,
        )
    except RuntimeHaltedError as exc:
        raise HTTPException(status_code=423, detail=str(exc))
    except StrategyValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "status": rec["status"], "deployment": rec}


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
    try:
        rec = await runtime.control(deployment_id, action)
    except KeyError:
        raise HTTPException(status_code=404, detail="Deployment not loaded in this sidecar")
    except RuntimeHaltedError as exc:
        raise HTTPException(status_code=423, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "status": rec["status"], "deployment_id": deployment_id, "deployment": rec}


@app.post("/v1/backtests")
async def run_backtest_job(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    raw = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, raw)
    payload = BacktestJobPayload.model_validate_json(raw)
    try:
        res = await runtime.run_backtest(
            strategy_filename=payload.strategy_filename,
            strategy_class=payload.strategy_class,
            strategy_code=payload.strategy_code,
            config=payload.config,
            cost_multipliers=payload.cost_multipliers,
        )
    except StrategyValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return res


@app.post("/v1/emergency/stop")
async def emergency_stop(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    raw = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, raw)
    payload = EmergencyPayload.model_validate_json(raw) if raw.strip() else EmergencyPayload()
    return await runtime.emergency_stop(reason=payload.reason)


@app.post("/v1/emergency/resume")
async def emergency_resume(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
) -> dict[str, Any]:
    raw = await request.body()
    _verify_auth(x_alphaloop_timestamp, x_alphaloop_signature, x_alphaloop_tenant_id, raw)
    payload = EmergencyPayload.model_validate_json(raw) if raw.strip() else EmergencyPayload(reason="manual_resume")
    return await runtime.emergency_resume(reason=payload.reason)
