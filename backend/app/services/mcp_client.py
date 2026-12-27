"""External MCP Streamable HTTP / JSON-RPC 2.0 Client for AlphaLoop Research Agents.

Allows tenants to mount external MCP servers (e.g. Tavily MCP, Firecrawl MCP,
Financial Data MCP) and invoke their tools live inside Stage 1a with `[E#]` citations.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import socket
import time
import urllib.parse
from typing import Any

import aiohttp

from app.config import settings
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)


def validate_external_mcp_url(url: str) -> str:
    """Validate URL scheme and block SSRF targets (loopback / metadata / RFC1918 in prod)."""
    cleaned = (url or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("MCP 服务器地址必须是有效的 http:// 或 https:// URL")
    host = parsed.hostname.lower()
    if settings.app_env == "production":
        if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1", "169.254.169.254", "metadata.google.internal"):
            raise ValueError("生产环境禁止连接本机或云元数据内网地址")
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            for info in infos:
                ip = ipaddress.ip_address(info[4][0])
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                    raise ValueError(f"生产环境禁止连接内网/保留 IP ({ip})")
        except ValueError:
            raise
        except Exception:
            pass
    return cleaned


def _parse_mcp_response_body(content_type: str, raw_text: str) -> dict[str, Any]:
    """Parse standard JSON-RPC 2.0 response or Streamable HTTP SSE `data: {...}` frames."""
    ct = (content_type or "").lower()
    txt = (raw_text or "").strip()
    if not txt:
        return {}
    if "text/event-stream" in ct or txt.startswith("event:") or txt.startswith("data:"):
        last_obj: dict[str, Any] = {}
        for line in txt.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload and payload != "[DONE]":
                    try:
                        obj = json.loads(payload)
                        if isinstance(obj, dict):
                            last_obj = obj
                    except Exception:
                        continue
        return last_obj
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else {"result": parsed}
    except Exception:
        return {"error": {"message": f"Non-JSON response: {txt[:200]}"}}


class ExternalMcpClient:
    """Async JSON-RPC 2.0 MCP client supporting Streamable HTTP & classic HTTP POST endpoints."""

    def __init__(self, *, timeout_s: float = 10.0) -> None:
        self._timeout_s = timeout_s

    @staticmethod
    def build_headers(
        *,
        credentials: dict[str, Any] | None = None,
        custom_headers: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "AlphaLoop-MCP-Client/2.5",
        }
        if isinstance(custom_headers, dict):
            for k, v in custom_headers.items():
                if k and v is not None:
                    headers[str(k)] = str(v)
        creds = credentials or {}
        if creds.get("auth_header"):
            headers["Authorization"] = str(creds["auth_header"]).strip()
        elif creds.get("api_key"):
            key = str(creds["api_key"]).strip()
            headers["Authorization"] = key if key.lower().startswith(("bearer ", "basic ", "token ")) else f"Bearer {key}"
        return headers

    async def _rpc(
        self,
        session: aiohttp.ClientSession,
        url: str,
        headers: dict[str, str],
        method: str,
        params: dict[str, Any] | None = None,
        req_id: int = 1,
    ) -> tuple[int, dict[str, Any], dict[str, str]]:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            body["params"] = params
        async with session.post(url, headers=headers, json=body) as resp:
            raw = await resp.text()
            parsed = _parse_mcp_response_body(resp.headers.get("Content-Type", ""), raw)
            return resp.status, parsed, dict(resp.headers)

    async def discover_tools(
        self,
        base_url: str,
        *,
        credentials: dict[str, Any] | None = None,
        custom_headers: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run MCP initialize + tools/list and return discovered tool metadata."""
        url = validate_external_mcp_url(base_url)
        headers = self.build_headers(credentials=credentials, custom_headers=custom_headers)
        timeout = aiohttp.ClientTimeout(total=self._timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                st_init, init_res, resp_hdrs = await self._rpc(
                    session,
                    url,
                    headers,
                    "initialize",
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "alphaloop-research", "version": "2.5.0"},
                    },
                    req_id=1,
                )
                session_id = resp_hdrs.get("Mcp-Session-Id") or resp_hdrs.get("mcp-session-id")
                if session_id:
                    headers["Mcp-Session-Id"] = session_id

                st_list, list_res, _ = await self._rpc(session, url, headers, "tools/list", {}, req_id=2)
                latency_ms = int((time.monotonic() - start) * 1000)
                if st_list != 200:
                    err_msg = (list_res.get("error") or {}).get("message") if isinstance(list_res.get("error"), dict) else f"HTTP {st_list}"
                    return {"ok": False, "latency_ms": latency_ms, "tools": [], "error": str(err_msg)[:240]}
                if "error" in list_res and "result" not in list_res:
                    return {"ok": False, "latency_ms": latency_ms, "tools": [], "error": str(list_res["error"])[:240]}

                raw_tools = ((list_res.get("result") or {}).get("tools")) or []
                clean_tools = [
                    {
                        "name": str(t.get("name") or "").strip(),
                        "description": str(t.get("description") or "")[:240],
                        "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {},
                    }
                    for t in raw_tools[:30]
                    if isinstance(t, dict) and t.get("name")
                ]
                return {
                    "ok": True,
                    "latency_ms": latency_ms,
                    "server_info": (init_res.get("result") or {}).get("serverInfo") if st_init == 200 else {},
                    "tools": clean_tools,
                    "error": None,
                }
        except Exception as exc:
            return {
                "ok": False,
                "latency_ms": int((time.monotonic() - start) * 1000),
                "tools": [],
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            }

    async def call_tool(
        self,
        base_url: str,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        credentials: dict[str, Any] | None = None,
        custom_headers: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Invoke a single tool on an external MCP server via JSON-RPC 2.0 `tools/call`."""
        url = validate_external_mcp_url(base_url)
        headers = self.build_headers(credentials=credentials, custom_headers=custom_headers)
        timeout = aiohttp.ClientTimeout(total=self._timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                st, res, _ = await self._rpc(
                    session,
                    url,
                    headers,
                    "tools/call",
                    {"name": tool_name, "arguments": arguments},
                    req_id=3,
                )
                latency_ms = int((time.monotonic() - start) * 1000)
                if st != 200 or ("error" in res and "result" not in res):
                    err = res.get("error") or f"HTTP {st}"
                    return {"ok": False, "latency_ms": latency_ms, "text": "", "error": str(err)[:240]}
                result = res.get("result") or {}
                contents = result.get("content") or []
                texts: list[str] = []
                if isinstance(contents, list):
                    for block in contents:
                        if isinstance(block, dict) and block.get("text"):
                            texts.append(str(block["text"]))
                elif isinstance(result, str):
                    texts.append(result)
                text_out = "\n".join(texts).strip() or json.dumps(result, ensure_ascii=False)[:1400]
                return {
                    "ok": not bool(result.get("isError")),
                    "latency_ms": latency_ms,
                    "text": text_out[:2400],
                    "error": None if not result.get("isError") else text_out[:240],
                }
        except Exception as exc:
            return {
                "ok": False,
                "latency_ms": int((time.monotonic() - start) * 1000),
                "text": "",
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            }
