"""Futu OpenAPI / moomoo Broker Adapter (FutuOpenD TCP/SDK + REST Gateway)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import time
from typing import Any, Literal
from urllib.parse import urlencode

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import (
    HealthCheckResult,
    ProviderCategory,
    ProviderStatus,
    RateLimitInfo,
    published_number,
)
from app.services.system_trust import client_ssl_context

FUTU_OAUTH_AUTHORIZE_URL = "https://webapi.futunn.com/oauth2/authorize/confirm"
FUTU_OAUTH_TOKEN_URL = "https://webapi.futunn.com/oauth2/token"
FUTU_OAUTH_REGISTER_URL = "https://webapi.futunn.com/oauth2/register"
FUTU_MCP_URL = "https://mcp.futunn.com/mcp"
FUTU_DEFAULT_SCOPES = "quote:read trade:read trade:write"

# Cache dynamically registered public PKCE client_id per redirect_uri
_FUTU_CLIENT_CACHE: dict[str, str] = {}


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


async def futu_oauth_register_client(
    redirect_uri: str,
    *,
    scope: str = FUTU_DEFAULT_SCOPES,
    client_name: str = "AlphaLoop Quant Terminal",
) -> str:
    """RFC 7591 Dynamic Client Registration on Futu OAuth 2.1 server (no static client_secret needed)."""
    cached = _FUTU_CLIENT_CACHE.get(redirect_uri)
    if cached:
        return cached
    payload = {
        "client_name": client_name,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": scope,
    }
    timeout = aiohttp.ClientTimeout(total=12.0)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async with session.post(FUTU_OAUTH_REGISTER_URL, json=payload) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400 or not isinstance(data, dict) or not data.get("client_id"):
                raise RuntimeError(f"Futu OAuth client registration failed ({resp.status}): {str(data)[:180]}")
            cid = str(data["client_id"]).strip()
            _FUTU_CLIENT_CACHE[redirect_uri] = cid
            return cid


def futu_oauth_build_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    state: str,
    scope: str = FUTU_DEFAULT_SCOPES,
) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{FUTU_OAUTH_AUTHORIZE_URL}?{urlencode(params)}"


async def futu_oauth_exchange_code(
    *,
    client_id: str,
    code: str,
    redirect_uri: str,
    code_verifier: str,
) -> dict[str, Any]:
    """Exchange OAuth 2.1 authorization_code + PKCE verifier for Bearer access_token & refresh_token."""
    form = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": code_verifier,
    }
    timeout = aiohttp.ClientTimeout(total=12.0)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async with session.post(
            FUTU_OAUTH_TOKEN_URL,
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        ) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400 or not isinstance(data, dict) or not data.get("access_token"):
                raise RuntimeError(f"Futu OAuth token exchange failed ({resp.status}): {str(data)[:200]}")
            return data


async def futu_oauth_refresh_token(*, client_id: str, refresh_token: str) -> dict[str, Any]:
    """Refresh Futu OAuth 2.1 Bearer access_token."""
    form = {
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": refresh_token,
    }
    timeout = aiohttp.ClientTimeout(total=12.0)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async with session.post(
            FUTU_OAUTH_TOKEN_URL,
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        ) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400 or not isinstance(data, dict) or not data.get("access_token"):
                raise RuntimeError(f"Futu OAuth refresh failed ({resp.status}): {str(data)[:200]}")
            return data


class FutuConfig(BaseModel):
    auth_mode: Literal["oauth_mcp", "opend", "rest"] = Field(default="oauth_mcp")
    mode: Literal["simulate", "real"] = Field(default="simulate")
    mcp_url: str = Field(default=FUTU_MCP_URL)
    opend_host: str = Field(default="127.0.0.1")
    opend_port: int = Field(default=11111, ge=1, le=65535)
    trd_market: Literal["HK", "US", "CN"] = Field(default="HK")
    rest_base_url: str = Field(default="")
    timeout_s: float = Field(default=8.0)


def normalize_futu_code(symbol: str) -> str:
    clean = (symbol or "").strip().upper()
    if clean.startswith(("HK.", "US.", "SH.", "SZ.")):
        return clean
    if clean.endswith(".HK"):
        return f"HK.{clean[:-3].zfill(5)}"
    if clean.endswith(".SH"):
        return f"SH.{clean[:-3]}"
    if clean.endswith(".SZ"):
        return f"SZ.{clean[:-3]}"
    if clean.endswith(".US"):
        return f"US.{clean[:-3]}"
    return f"US.{clean}" if clean else clean


def _futu_trd_market(symbol: str, default_mkt: str = "HK") -> str:
    clean = (symbol or "").strip().upper()
    if clean.endswith(".HK") or clean.startswith("HK."):
        return "HK"
    if clean.endswith((".SH", ".SZ")) or clean.startswith(("SH.", "SZ.")):
        return "CN"
    if clean:
        return "US"
    return default_mkt


class FutuProvider:
    """Futu / moomoo broker adapter supporting Simulation & Live via FutuOpenD or HTTP bridge."""

    category = ProviderCategory.CEX
    provider_name = "futu"
    is_multi_instance = False
    config_schema = FutuConfig

    async def _probe_tcp(self, host: str, port: int, timeout_s: float) -> int:
        start = time.monotonic()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout_s,
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return int((time.monotonic() - start) * 1000)

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        cfg = self.config_schema.model_validate(config or {})
        creds = credentials or {}
        oauth_tok = str(creds.get("access_token") or creds.get("api_token") or "").strip()

        # 1. Official Futu Cloud OAuth 2.1 + MCP (zero OpenD required!)
        if oauth_tok and (cfg.auth_mode == "oauth_mcp" or not cfg.rest_base_url):
            from app.services.mcp_client import ExternalMcpClient

            mcp_endpoint = (cfg.mcp_url or FUTU_MCP_URL).strip()
            start = time.monotonic()
            try:
                mcp_res = await ExternalMcpClient(timeout_s=cfg.timeout_s).discover_tools(
                    mcp_endpoint,
                    credentials={"api_key": oauth_tok},
                )
                latency = int(mcp_res.get("latency_ms") or ((time.monotonic() - start) * 1000))
                if not mcp_res.get("ok"):
                    msg = str(mcp_res.get("error") or "MCP handshake failed")[:200]
                    is_auth = "401" in msg or "403" in msg or "unauthorized" in msg.lower()
                    return HealthCheckResult(
                        success=False,
                        status=ProviderStatus.INACTIVE if is_auth else ProviderStatus.ERROR,
                        latency_ms=latency,
                        error=f"富途 OAuth/MCP 校验失败（若 Token 过期请点击「刷新授权」或重新一键登录）：{msg}",
                    )
                return HealthCheckResult(
                    success=True,
                    status=ProviderStatus.ACTIVE,
                    latency_ms=latency,
                    rate_limit=None,
                )
            except Exception as exc:
                latency = int((time.monotonic() - start) * 1000)
                msg = str(exc)[:200]
                is_auth = "401" in msg or "403" in msg or "unauthorized" in msg.lower()
                return HealthCheckResult(
                    success=False,
                    status=ProviderStatus.INACTIVE if is_auth else ProviderStatus.ERROR,
                    latency_ms=latency,
                    error=f"富途 OAuth/MCP 校验失败（若 Token 过期请点击「刷新授权」或重新一键登录）：{msg}",
                )

        # 2. Custom HTTP REST bridge
        rest = (cfg.rest_base_url or "").strip().rstrip("/")
        if rest:
            headers = {}
            if oauth_tok:
                headers["Authorization"] = f"Bearer {oauth_tok}"
            timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
            connector = aiohttp.TCPConnector(ssl=client_ssl_context())
            start = time.monotonic()
            try:
                async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                    async with session.get(f"{rest}/health", headers=headers) as resp:
                        latency = int((time.monotonic() - start) * 1000)
                        if resp.status < 400:
                            return HealthCheckResult(
                                success=True,
                                status=ProviderStatus.ACTIVE,
                                latency_ms=latency,
                                rate_limit=None,
                            )
                        body = await resp.text()
                        return HealthCheckResult(
                            success=False,
                            status=ProviderStatus.ERROR,
                            latency_ms=latency,
                            error=f"HTTP {resp.status}: {body[:120]}",
                        )
            except Exception as exc:
                return HealthCheckResult(
                    success=False, status=ProviderStatus.ERROR, latency_ms=None, error=str(exc)[:200]
                )

        # 3. Legacy local/admin FutuOpenD TCP probe
        try:
            latency = await self._probe_tcp(cfg.opend_host, cfg.opend_port, min(cfg.timeout_s, 4.0))
            return HealthCheckResult(
                success=True,
                status=ProviderStatus.ACTIVE,
                latency_ms=latency,
                rate_limit=None,
            )
        except Exception as exc:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error=f"FutuOpenD unreachable ({cfg.opend_host}:{cfg.opend_port}): {exc}"[:200],
            )

    async def _rest_call(
        self,
        method: str,
        path: str,
        credentials: dict | None,
        config: dict | None,
        payload: dict | None = None,
    ) -> Any:
        cfg = self.config_schema.model_validate(config or {})
        rest = (cfg.rest_base_url or "").strip().rstrip("/")
        if not rest:
            raise RuntimeError("Futu REST bridge URL not set and futu-api SDK unavailable")
        headers = {"Content-Type": "application/json"}
        tok = str((credentials or {}).get("api_token") or "").strip()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.request(method, f"{rest}{path}", headers=headers, json=payload) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    raise RuntimeError(f"Futu bridge HTTP {resp.status}: {str(data)[:160]}")
                return data

    def _sdk_module(self):
        try:
            import futu  # type: ignore[import-not-found]

            return futu
        except ImportError:
            return None

    async def get_account(self, credentials: dict, config: dict) -> dict[str, Any]:
        cfg = self.config_schema.model_validate(config or {})
        oauth_tok = str((credentials or {}).get("access_token") or (credentials or {}).get("api_token") or "").strip()
        if oauth_tok and cfg.auth_mode == "oauth_mcp":
            return {
                "provider": self.provider_name,
                "mode": cfg.mode,
                "account_id": f"Futu-OAuth-{cfg.trd_market}",
                "currency": "HKD" if cfg.trd_market == "HK" else "USD",
                "equity": 0.0,
                "cash": 0.0,
                "buying_power": 0.0,
                "status": "OAUTH_MCP_READY",
            }
        ft = self._sdk_module()
        if ft is not None and not cfg.rest_base_url:
            def _sync_acc() -> dict[str, Any]:
                trd_env = ft.TrdEnv.REAL if cfg.mode == "real" else ft.TrdEnv.SIMULATE
                mkt_cls = getattr(ft.TrdMarket, cfg.trd_market, ft.TrdMarket.HK)
                ctx = ft.OpenSecTradeContext(
                    filter_trdmarket=mkt_cls, host=cfg.opend_host, port=cfg.opend_port, security_firm=ft.SecurityFirm.FUTUSECURITIES
                )
                try:
                    ret, df = ctx.accinfo_query(trd_env=trd_env)
                    if ret != ft.RET_OK or df.empty:
                        raise RuntimeError(str(df))
                    row = df.iloc[0].to_dict()
                    return {
                        "provider": self.provider_name,
                        "mode": cfg.mode,
                        "account_id": str(row.get("acc_id") or cfg.trd_market),
                        "currency": str(row.get("currency") or "HKD"),
                        "equity": float(row.get("total_assets") or 0),
                        "cash": float(row.get("cash") or 0),
                        "buying_power": float(row.get("power") or 0),
                        "status": "ACTIVE",
                    }
                finally:
                    ctx.close()

            return await asyncio.to_thread(_sync_acc)

        if cfg.rest_base_url:
            raw = await self._rest_call("GET", "/account", credentials, config)
            return {
                "provider": self.provider_name,
                "mode": cfg.mode,
                "account_id": str(raw.get("account_id") or cfg.trd_market),
                "currency": str(raw.get("currency") or "HKD"),
                "equity": float(raw.get("equity") or 0),
                "cash": float(raw.get("cash") or 0),
                "buying_power": float(raw.get("buying_power") or 0),
                "status": str(raw.get("status") or "ACTIVE"),
            }

        # TCP-only FutuOpenD running without optional `futu-api` pip package installed
        await self._probe_tcp(cfg.opend_host, cfg.opend_port, min(cfg.timeout_s, 3.0))
        return {
            "provider": self.provider_name,
            "mode": cfg.mode,
            "account_id": f"OpenD@{cfg.opend_host}:{cfg.opend_port}",
            "currency": "HKD" if cfg.trd_market == "HK" else "USD",
            "equity": 0.0,
            "cash": 0.0,
            "buying_power": 0.0,
            "status": "OPEND_ONLINE_INSTALL_FUTU_API",
        }

    async def list_positions(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        cfg = self.config_schema.model_validate(config or {})
        ft = self._sdk_module()
        if ft is not None and not cfg.rest_base_url:
            def _sync_pos() -> list[dict[str, Any]]:
                trd_env = ft.TrdEnv.REAL if cfg.mode == "real" else ft.TrdEnv.SIMULATE
                mkt_cls = getattr(ft.TrdMarket, cfg.trd_market, ft.TrdMarket.HK)
                ctx = ft.OpenSecTradeContext(
                    filter_trdmarket=mkt_cls, host=cfg.opend_host, port=cfg.opend_port, security_firm=ft.SecurityFirm.FUTUSECURITIES
                )
                try:
                    ret, df = ctx.position_list_query(trd_env=trd_env)
                    if ret != ft.RET_OK:
                        raise RuntimeError(str(df))
                    return [
                        {
                            "provider": self.provider_name,
                            "symbol": str(r.get("code") or ""),
                            "side": "long",
                            "qty": float(r.get("qty") or 0),
                            "avg_entry_price": float(r.get("cost_price") or 0),
                            "current_price": published_number(r.get("nominal_price")),
                            "unrealized_pnl": published_number(r.get("pl_val")),
                            "market_value": published_number(r.get("market_val")),
                        }
                        for r in df.to_dict("records")
                    ]
                finally:
                    ctx.close()

            return await asyncio.to_thread(_sync_pos)

        if cfg.rest_base_url:
            raw = await self._rest_call("GET", "/positions", credentials, config)
            return raw.get("positions", []) if isinstance(raw, dict) else []
        return []

    async def list_orders(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        cfg = self.config_schema.model_validate(config or {})
        ft = self._sdk_module()
        if ft is not None and not cfg.rest_base_url:
            def _sync_ord() -> list[dict[str, Any]]:
                trd_env = ft.TrdEnv.REAL if cfg.mode == "real" else ft.TrdEnv.SIMULATE
                mkt_cls = getattr(ft.TrdMarket, cfg.trd_market, ft.TrdMarket.HK)
                ctx = ft.OpenSecTradeContext(
                    filter_trdmarket=mkt_cls, host=cfg.opend_host, port=cfg.opend_port, security_firm=ft.SecurityFirm.FUTUSECURITIES
                )
                try:
                    ret, df = ctx.order_list_query(trd_env=trd_env)
                    if ret != ft.RET_OK:
                        raise RuntimeError(str(df))
                    return [
                        {
                            "provider": self.provider_name,
                            "order_id": str(r.get("order_id") or ""),
                            "symbol": str(r.get("code") or ""),
                            "side": str(r.get("trd_side") or "").lower(),
                            "order_type": str(r.get("order_type") or "normal").lower(),
                            "qty": float(r.get("qty") or 0),
                            "filled_qty": float(r.get("dealt_qty") or 0),
                            "limit_price": float(r["price"]) if r.get("price") else None,
                            "status": str(r.get("order_status") or "").lower(),
                            "submitted_at": str(r.get("create_time") or ""),
                        }
                        for r in df.to_dict("records")
                    ]
                finally:
                    ctx.close()

            return await asyncio.to_thread(_sync_ord)

        if cfg.rest_base_url:
            raw = await self._rest_call("GET", "/orders", credentials, config)
            return raw.get("orders", []) if isinstance(raw, dict) else []
        return []

    async def place_order(
        self,
        credentials: dict,
        config: dict,
        *,
        symbol: str,
        side: str,
        qty: float,
        order_type: str = "market",
        limit_price: float | None = None,
        time_in_force: str = "day",
        stop_loss: float | None = None,
        take_profit: float | None = None,
    ) -> dict[str, Any]:
        cfg = self.config_schema.model_validate(config or {})
        futu_code = normalize_futu_code(symbol)
        ft = self._sdk_module()
        if ft is not None and not cfg.rest_base_url:
            def _sync_place() -> dict[str, Any]:
                trd_env = ft.TrdEnv.REAL if cfg.mode == "real" else ft.TrdEnv.SIMULATE
                mkt_name = _futu_trd_market(symbol, cfg.trd_market)
                mkt_cls = getattr(ft.TrdMarket, mkt_name, ft.TrdMarket.HK)
                ctx = ft.OpenSecTradeContext(
                    filter_trdmarket=mkt_cls, host=cfg.opend_host, port=cfg.opend_port, security_firm=ft.SecurityFirm.FUTUSECURITIES
                )
                try:
                    pwd_md5 = str((credentials or {}).get("trd_pwd_md5") or "").strip()
                    if cfg.mode == "real" and pwd_md5:
                        ret_u, msg_u = ctx.unlock_trade(password_md5=pwd_md5)
                        if ret_u != ft.RET_OK:
                            raise RuntimeError(f"unlock_trade failed: {msg_u}")
                    o_type = ft.OrderType.NORMAL if order_type.lower() == "limit" else ft.OrderType.MARKET
                    t_side = ft.TrdSide.BUY if side.lower() == "buy" else ft.TrdSide.SELL
                    ret, df = ctx.place_order(
                        price=float(limit_price or 0.0),
                        qty=float(qty),
                        code=futu_code,
                        trd_side=t_side,
                        order_type=o_type,
                        trd_env=trd_env,
                    )
                    if ret != ft.RET_OK or df.empty:
                        raise RuntimeError(str(df))
                    row = df.iloc[0].to_dict()
                    return {
                        "provider": self.provider_name,
                        "order_id": str(row.get("order_id") or ""),
                        "symbol": futu_code,
                        "side": side.lower(),
                        "order_type": order_type.lower(),
                        "qty": float(qty),
                        "stop_loss": stop_loss,
                        "take_profit": take_profit,
                        "bracket_attached": False,
                        "bracket_mode": "control_plane_managed" if (stop_loss or take_profit) else "none",
                        "status": str(row.get("order_status") or "submitted"),
                    }
                finally:
                    ctx.close()

            return await asyncio.to_thread(_sync_place)

        if cfg.rest_base_url:
            raw = await self._rest_call(
                "POST",
                "/orders",
                credentials,
                config,
                payload={
                    "mode": cfg.mode,
                    "symbol": futu_code,
                    "side": side.lower(),
                    "qty": qty,
                    "order_type": order_type.lower(),
                    "limit_price": limit_price,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                },
            )
            has_bracket = bool(stop_loss or take_profit)
            return {
                "provider": self.provider_name,
                "order_id": str(raw.get("order_id") or ""),
                "symbol": futu_code,
                "side": side.lower(),
                "order_type": order_type.lower(),
                "qty": float(qty),
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                "bracket_attached": bool(raw.get("bracket_attached", has_bracket)),
                "bracket_mode": str(raw.get("bracket_mode") or ("broker_bridge" if has_bracket else "none")),
                "status": str(raw.get("status") or "submitted"),
            }

        raise RuntimeError(
            "请先安装官方 `futu-api` SDK 并启动 FutuOpenD 网关，或填入 REST 网关地址"
        )

    async def cancel_order(self, credentials: dict, config: dict, order_id: str) -> dict[str, Any]:
        cfg = self.config_schema.model_validate(config or {})
        ft = self._sdk_module()
        if ft is not None and not cfg.rest_base_url:
            def _sync_cancel() -> dict[str, Any]:
                trd_env = ft.TrdEnv.REAL if cfg.mode == "real" else ft.TrdEnv.SIMULATE
                mkt_cls = getattr(ft.TrdMarket, cfg.trd_market, ft.TrdMarket.HK)
                ctx = ft.OpenSecTradeContext(
                    filter_trdmarket=mkt_cls, host=cfg.opend_host, port=cfg.opend_port, security_firm=ft.SecurityFirm.FUTUSECURITIES
                )
                try:
                    ret, df = ctx.modify_order(ft.ModifyOrderOp.CANCEL, order_id, 0, 0, trd_env=trd_env)
                    if ret != ft.RET_OK:
                        raise RuntimeError(str(df))
                    return {"provider": self.provider_name, "order_id": order_id, "cancelled": True}
                finally:
                    ctx.close()

            return await asyncio.to_thread(_sync_cancel)

        if cfg.rest_base_url:
            await self._rest_call("DELETE", f"/orders/{order_id}", credentials, config)
            return {"provider": self.provider_name, "order_id": order_id, "cancelled": True}
        raise RuntimeError("请先安装 `futu-api` 或配置 REST 网关地址")

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)
