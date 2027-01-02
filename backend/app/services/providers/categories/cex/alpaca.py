"""Alpaca US Equities & ETF Broker Adapter (Paper Trading + Live Trading REST v2)."""
from __future__ import annotations

import time
from typing import Any, Literal

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import (
    HealthCheckResult,
    ProviderCategory,
    ProviderStatus,
    RateLimitInfo,
    published_number,
)
from app.services.providers.runtime import RateLimitParser
from app.services.system_trust import client_ssl_context

ALPACA_PAPER_BASE = "https://paper-api.alpaca.markets"
ALPACA_LIVE_BASE = "https://api.alpaca.markets"


class AlpacaConfig(BaseModel):
    mode: Literal["paper", "live"] = Field(default="paper")
    base_url: str = Field(default="")
    timeout_s: float = Field(default=10.0)


def _resolve_base(cfg: AlpacaConfig) -> str:
    custom = (cfg.base_url or "").strip().rstrip("/")
    if custom:
        return custom
    return ALPACA_LIVE_BASE if cfg.mode == "live" else ALPACA_PAPER_BASE


def _auth_headers(credentials: dict | None) -> dict[str, str]:
    api_key = str((credentials or {}).get("api_key") or "").strip()
    api_secret = str((credentials or {}).get("api_secret") or "").strip()
    return {
        "APCA-API-KEY-ID": api_key,
        "APCA-API-SECRET-KEY": api_secret,
    }


def _normalize_alpaca_symbol(symbol: str) -> str:
    clean = (symbol or "").strip().upper()
    if clean.endswith(".US"):
        clean = clean[:-3]
    return clean


class AlpacaProvider:
    """Alpaca Trading API v2 adapter supporting commission-free US Paper & Live trading."""

    category = ProviderCategory.CEX
    provider_name = "alpaca"
    is_multi_instance = False
    config_schema = AlpacaConfig

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        headers = _auth_headers(credentials)
        if not headers["APCA-API-KEY-ID"] or not headers["APCA-API-SECRET-KEY"]:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                error="api_key and api_secret required",
                latency_ms=None,
                rate_limit=None,
            )
        cfg = self.config_schema.model_validate(config or {})
        url = f"{_resolve_base(cfg)}/v2/account"
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.get(url, headers=headers) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    rl = RateLimitParser.parse(dict(resp.headers))
                    if resp.status == 200:
                        return HealthCheckResult(
                            success=True,
                            status=ProviderStatus.ACTIVE,
                            latency_ms=latency,
                            rate_limit=rl,
                        )
                    body = await resp.text()
                    st = ProviderStatus.INACTIVE if resp.status in (401, 403) else ProviderStatus.ERROR
                    return HealthCheckResult(
                        success=False,
                        status=st,
                        latency_ms=latency,
                        error=f"HTTP {resp.status}: {body[:120]}",
                        rate_limit=rl,
                    )
        except Exception as exc:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error=str(exc)[:200],
            )

    async def _request_json(
        self,
        method: str,
        path: str,
        credentials: dict | None,
        config: dict | None,
        payload: dict | None = None,
    ) -> Any:
        headers = _auth_headers(credentials)
        if not headers["APCA-API-KEY-ID"] or not headers["APCA-API-SECRET-KEY"]:
            raise ValueError("Alpaca credentials missing")
        cfg = self.config_schema.model_validate(config or {})
        url = f"{_resolve_base(cfg)}{path}"
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.request(method, url, headers=headers, json=payload) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    msg = data.get("message") if isinstance(data, dict) else str(data)
                    raise RuntimeError(f"Alpaca HTTP {resp.status}: {msg}")
                return data

    async def get_account(self, credentials: dict, config: dict) -> dict[str, Any]:
        cfg = self.config_schema.model_validate(config or {})
        raw = await self._request_json("GET", "/v2/account", credentials, config)
        return {
            "provider": self.provider_name,
            "mode": cfg.mode,
            "account_id": str(raw.get("account_number") or raw.get("id") or ""),
            "currency": str(raw.get("currency") or "USD"),
            "equity": float(raw.get("equity") or 0),
            "cash": float(raw.get("cash") or 0),
            "buying_power": float(raw.get("buying_power") or 0),
            "status": str(raw.get("status") or "ACTIVE"),
        }

    async def list_positions(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        rows = await self._request_json("GET", "/v2/positions", credentials, config)
        if not isinstance(rows, list):
            return []
        return [
            {
                "provider": self.provider_name,
                "symbol": str(r.get("symbol") or ""),
                "side": "long" if str(r.get("side") or "long").lower() == "long" else "short",
                "qty": float(r.get("qty") or 0),
                "avg_entry_price": float(r.get("avg_entry_price") or 0),
                "current_price": published_number(r.get("current_price")),
                "unrealized_pnl": published_number(r.get("unrealized_pl")),
                "market_value": published_number(r.get("market_value")),
            }
            for r in rows
            if isinstance(r, dict)
        ]

    async def list_orders(self, credentials: dict, config: dict) -> list[dict[str, Any]]:
        rows = await self._request_json("GET", "/v2/orders?status=all&limit=30", credentials, config)
        if not isinstance(rows, list):
            return []
        return [
            {
                "provider": self.provider_name,
                "order_id": str(r.get("id") or ""),
                "symbol": str(r.get("symbol") or ""),
                "side": str(r.get("side") or "").lower(),
                "order_type": str(r.get("type") or "market").lower(),
                "qty": float(r.get("qty") or 0),
                "filled_qty": float(r.get("filled_qty") or 0),
                "limit_price": float(r["limit_price"]) if r.get("limit_price") else None,
                "status": str(r.get("status") or "").lower(),
                "submitted_at": str(r.get("submitted_at") or ""),
            }
            for r in rows
            if isinstance(r, dict)
        ]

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
        side_l = side.lower()
        tif_l = time_in_force.lower()
        if tif_l not in ("day", "gtc", "ioc", "fok"):
            tif_l = "day"

        body: dict[str, Any] = {
            "symbol": _normalize_alpaca_symbol(symbol),
            "qty": str(qty),
            "side": side_l,
            "type": order_type.lower(),
            "time_in_force": tif_l,
        }
        if order_type.lower() == "limit" and limit_price is not None:
            body["limit_price"] = str(round(float(limit_price), 4))

        bracket_attached = False
        order_class = "simple"
        if stop_loss is not None or take_profit is not None:
            if stop_loss is not None and take_profit is not None:
                if side_l == "buy" and stop_loss >= take_profit:
                    raise ValueError("做多订单止损价 (stop_loss) 必须低于止盈价 (take_profit)")
                if side_l == "sell" and stop_loss <= take_profit:
                    raise ValueError("做空订单止损价 (stop_loss) 必须高于止盈价 (take_profit)")
                order_class = "bracket"
            else:
                order_class = "oto"
            # Alpaca bracket/oto orders only allow day or gtc time_in_force
            if body["time_in_force"] not in ("day", "gtc"):
                body["time_in_force"] = "gtc"
            body["order_class"] = order_class
            if stop_loss is not None and stop_loss > 0:
                body["stop_loss"] = {"stop_price": str(round(float(stop_loss), 4))}
            if take_profit is not None and take_profit > 0:
                body["take_profit"] = {"limit_price": str(round(float(take_profit), 4))}
            bracket_attached = True

        raw = await self._request_json("POST", "/v2/orders", credentials, config, payload=body)
        return {
            "provider": self.provider_name,
            "order_id": str(raw.get("id") or ""),
            "symbol": str(raw.get("symbol") or body["symbol"]),
            "side": str(raw.get("side") or body["side"]),
            "order_type": str(raw.get("type") or body["type"]),
            "order_class": str(raw.get("order_class") or order_class),
            "qty": float(raw.get("qty") or qty),
            "stop_loss": float(stop_loss) if (bracket_attached and stop_loss) else None,
            "take_profit": float(take_profit) if (bracket_attached and take_profit) else None,
            "bracket_attached": bracket_attached,
            "bracket_mode": "exchange_native" if bracket_attached else "none",
            "status": str(raw.get("status") or "accepted"),
        }

    async def cancel_order(self, credentials: dict, config: dict, order_id: str) -> dict[str, Any]:
        headers = _auth_headers(credentials)
        cfg = self.config_schema.model_validate(config or {})
        url = f"{_resolve_base(cfg)}/v2/orders/{order_id}"
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.delete(url, headers=headers) as resp:
                if resp.status in (200, 204):
                    return {"provider": self.provider_name, "order_id": order_id, "cancelled": True}
                body = await resp.text()
                raise RuntimeError(f"Alpaca cancel failed HTTP {resp.status}: {body[:120]}")

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)
