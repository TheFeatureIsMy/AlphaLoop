"""MCP (Model Context Protocol) API — status, audit logs, token management, and JSON-RPC 2.0 tool server."""
import time
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id, parse_tenant_int
from app.schemas.mcp import (
    McpAuditLogView,
    McpStatusView,
    McpTokenRotateRequest,
    McpTokenRotateResponse,
)
from app.services.binance_agent import BinanceAgentClient
from app.services.copilot_mcp_tools import (
    control_mcp_tools_list,
    execute_control_mcp_tool,
    is_control_mcp_tool,
)
from app.services.mcp_service import McpService
from app.services.mcp_tool_catalog import build_two_plane_mcp_catalog
from app.services.openbb_client import openbb_client
from app.services.research.tool_registry import ResearchToolRegistry, mcp_tools_list

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _all_mcp_tools() -> list[dict[str, Any]]:
    return mcp_tools_list() + control_mcp_tools_list()


class McpJsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: str | int | None = 1
    method: str
    params: dict[str, Any] | None = None


@router.get("/tools")
def list_mcp_tools():
    """List all AlphaLoop research, radar, factor, RAG, and Control Plane tools exposed over MCP."""
    return {"tools": _all_mcp_tools()}


@router.get("/tool-catalog")
async def get_two_plane_mcp_tool_catalog():
    """Return the split Data Plane (OpenBB MCP) vs Control Plane (AlphaLoop native) MCP catalog."""
    return await build_two_plane_mcp_catalog()


@router.get("/openbb/fundamentals")
async def openbb_fundamentals(symbol: str = Query(..., min_length=1, max_length=24)):
    return await openbb_client.get_fundamentals(symbol)


@router.get("/openbb/macro-calendar")
async def openbb_macro_calendar(
    start_date: str | None = None,
    end_date: str | None = None,
):
    return await openbb_client.get_macro_calendar(start_date=start_date, end_date=end_date)


@router.get("/openbb/options-iv")
async def openbb_options_iv(symbol: str = Query(..., min_length=1, max_length=24)):
    return await openbb_client.get_options_iv(symbol)


@router.get("/openbb/news")
async def openbb_news(
    symbol: str = Query(..., min_length=1, max_length=24),
    limit: int = Query(default=10, ge=1, le=50),
):
    return await openbb_client.get_news(symbol, limit=limit)


@router.post("/rpc")
async def mcp_json_rpc(
    body: McpJsonRpcRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Standard MCP JSON-RPC 2.0 endpoint (initialize, tools/list, tools/call)."""
    tenant_id = parse_tenant_int(tenant_raw)
    mcp_svc = McpService(db)
    method = body.method
    params = body.params or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": body.id,
            "result": {
                "protocolVersion": "2025-03-26",
                "serverInfo": {"name": "alphaloop-quant-mcp", "version": "3.1.0"},
                "capabilities": {"tools": {"listChanged": False}},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": body.id,
            "result": {"tools": _all_mcp_tools()},
        }

    if method == "tools/call":
        tool_name = str(params.get("name") or "").strip()
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        start = time.monotonic()
        if is_control_mcp_tool(tool_name):
            out = await execute_control_mcp_tool(tool_name, arguments, db=db, tenant_id=tenant_id)
        else:
            reg = ResearchToolRegistry(db, tenant_id=tenant_id)
            out = await reg.execute(tool_name, arguments, agent="mcp_client")
        latency_ms = int((time.monotonic() - start) * 1000)
        is_err = "error" in out and "data" not in out and not out.get("ok") and out.get("status") != "pending_confirmation"
        mcp_svc.log_access(
            tool_name=tool_name or "unknown",
            caller_token_hash=f"tenant:{tenant_id or 0}",
            request_payload=arguments,
            response_status=400 if is_err else 200,
            response_summary=str(out.get("summary") or out.get("error") or "")[:240],
            latency_ms=latency_ms,
        )
        db.commit()
        import json

        return {
            "jsonrpc": "2.0",
            "id": body.id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                "isError": is_err,
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": body.id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


@router.get("/binance/quote")
async def binance_agent_quote():
    """Official Binance MCP quote. No local API key is attached."""
    return await BinanceAgentClient().btc_quote()


@router.get("/status", response_model=McpStatusView)
def get_mcp_status(db: Session = Depends(get_db)):
    svc = McpService(db)
    return svc.get_status()


@router.get("/audit-logs", response_model=list[McpAuditLogView])
def list_audit_logs(
    tool_name: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    svc = McpService(db)
    return svc.list_audit_logs(limit=limit, offset=offset, tool_name=tool_name)


@router.post("/rotate-token", response_model=McpTokenRotateResponse)
def rotate_token(body: McpTokenRotateRequest, db: Session = Depends(get_db)):
    svc = McpService(db)
    result = svc.rotate_token(reason=body.reason)
    db.commit()
    return result


# ══════════════════════════════════════════════════════════════════════
# External MCP Client Server Registry (mounted into Research Agents)
# ══════════════════════════════════════════════════════════════════════


class ExternalMcpServerUpsert(BaseModel):
    name: str
    label: str
    base_url: str
    api_key: str | None = None
    auth_header: str | None = None
    custom_headers: dict[str, str] = {}
    enabled: bool = True
    auto_attach_tracks: list[str] = []


def _serialize_ext_mcp(srv: Any) -> dict[str, Any]:
    return {
        "id": srv.id,
        "name": srv.name,
        "label": srv.label,
        "base_url": srv.base_url,
        "transport": srv.transport,
        "has_credentials": bool(srv.credentials_encrypted),
        "custom_headers": srv.custom_headers or {},
        "discovered_tools": srv.discovered_tools or [],
        "enabled": bool(srv.enabled),
        "auto_attach_tracks": srv.auto_attach_tracks or [],
        "status": srv.status,
        "last_error": srv.last_error,
        "last_checked_at": srv.last_checked_at.isoformat() if srv.last_checked_at else None,
        "created_at": srv.created_at.isoformat() if srv.created_at else None,
    }


@router.get("/servers")
def list_external_mcp_servers(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    from app.models.research_extensions import ExternalMcpServer

    tid = parse_tenant_int(tenant_raw)
    q = db.query(ExternalMcpServer)
    if tid is not None:
        q = q.filter((ExternalMcpServer.tenant_id == tid) | (ExternalMcpServer.tenant_id.is_(None)))
    rows = q.order_by(ExternalMcpServer.id.asc()).all()
    return {"servers": [_serialize_ext_mcp(r) for r in rows]}


@router.post("/servers")
def create_external_mcp_server(
    body: ExternalMcpServerUpsert,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    from fastapi import HTTPException
    from app.models.research_extensions import ExternalMcpServer
    from app.services.mcp_client import validate_external_mcp_url
    from app.services.providers.crypto import ProviderSecretCodec

    tid = parse_tenant_int(tenant_raw)
    clean_name = body.name.strip().lower().replace(" ", "-")
    if not clean_name or len(clean_name) > 64:
        raise HTTPException(422, "MCP 标识名称不能为空且不超过 64 字符")
    try:
        clean_url = validate_external_mcp_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    q = db.query(ExternalMcpServer).filter(ExternalMcpServer.name == clean_name)
    q = q.filter(ExternalMcpServer.tenant_id == tid) if tid is not None else q.filter(ExternalMcpServer.tenant_id.is_(None))
    if q.first() is not None:
        raise HTTPException(409, f"已存在同名 MCP 服务器 '{clean_name}'")

    creds: dict[str, str] = {}
    if body.api_key and body.api_key.strip():
        creds["api_key"] = body.api_key.strip()
    if body.auth_header and body.auth_header.strip():
        creds["auth_header"] = body.auth_header.strip()
    enc = ProviderSecretCodec().encrypt_dict(creds, tenant_id=tid) if creds else None

    srv = ExternalMcpServer(
        tenant_id=tid,
        name=clean_name,
        label=body.label.strip() or clean_name,
        base_url=clean_url,
        transport="http_jsonrpc",
        credentials_encrypted=enc,
        custom_headers=body.custom_headers or {},
        enabled=bool(body.enabled),
        auto_attach_tracks=body.auto_attach_tracks or [],
        status="untested",
    )
    db.add(srv)
    db.commit()
    db.refresh(srv)
    return _serialize_ext_mcp(srv)


@router.put("/servers/{server_id}")
def update_external_mcp_server(
    server_id: int,
    body: ExternalMcpServerUpsert,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    from fastapi import HTTPException
    from app.models.research_extensions import ExternalMcpServer
    from app.services.mcp_client import validate_external_mcp_url
    from app.services.providers.crypto import ProviderSecretCodec

    tid = parse_tenant_int(tenant_raw)
    srv = db.get(ExternalMcpServer, server_id)
    if srv is None or (tid is not None and srv.tenant_id not in (tid, None)):
        raise HTTPException(404, "外部 MCP 服务器不存在")
    try:
        srv.base_url = validate_external_mcp_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    srv.label = body.label.strip() or srv.name
    srv.custom_headers = body.custom_headers or {}
    srv.enabled = bool(body.enabled)
    srv.auto_attach_tracks = body.auto_attach_tracks or []
    if (body.api_key and body.api_key.strip()) or (body.auth_header and body.auth_header.strip()):
        creds: dict[str, str] = {}
        if body.api_key and body.api_key.strip():
            creds["api_key"] = body.api_key.strip()
        if body.auth_header and body.auth_header.strip():
            creds["auth_header"] = body.auth_header.strip()
        srv.credentials_encrypted = ProviderSecretCodec().encrypt_dict(creds, tenant_id=tid)
    db.commit()
    db.refresh(srv)
    return _serialize_ext_mcp(srv)


@router.delete("/servers/{server_id}")
def delete_external_mcp_server(
    server_id: int,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    from fastapi import HTTPException
    from app.models.research_extensions import ExternalMcpServer

    tid = parse_tenant_int(tenant_raw)
    srv = db.get(ExternalMcpServer, server_id)
    if srv is None or (tid is not None and srv.tenant_id not in (tid, None)):
        raise HTTPException(404, "外部 MCP 服务器不存在")
    db.delete(srv)
    db.commit()
    return {"deleted": True, "id": server_id}


@router.post("/servers/{server_id}/test")
async def test_external_mcp_server(
    server_id: int,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Connect to external MCP server, run initialize + tools/list, and cache discovered tools."""
    from datetime import datetime, timezone
    from fastapi import HTTPException
    from app.models.research_extensions import ExternalMcpServer
    from app.services.mcp_client import ExternalMcpClient
    from app.services.providers.crypto import ProviderSecretCodec

    tid = parse_tenant_int(tenant_raw)
    srv = db.get(ExternalMcpServer, server_id)
    if srv is None or (tid is not None and srv.tenant_id not in (tid, None)):
        raise HTTPException(404, "外部 MCP 服务器不存在")

    creds = ProviderSecretCodec().decrypt_dict(srv.credentials_encrypted, tenant_id=srv.tenant_id) if srv.credentials_encrypted else None
    result = await ExternalMcpClient(timeout_s=10.0).discover_tools(
        srv.base_url,
        credentials=creds,
        custom_headers=srv.custom_headers or {},
    )
    srv.last_checked_at = datetime.now(timezone.utc)
    if result.get("ok"):
        srv.status = "active"
        srv.last_error = None
        srv.discovered_tools = result.get("tools") or []
    else:
        srv.status = "error"
        srv.last_error = str(result.get("error") or "连接失败")[:240]
    db.commit()
    db.refresh(srv)
    return {
        "ok": bool(result.get("ok")),
        "latency_ms": result.get("latency_ms"),
        "tools_count": len(srv.discovered_tools or []),
        "error": srv.last_error,
        "server": _serialize_ext_mcp(srv),
    }
