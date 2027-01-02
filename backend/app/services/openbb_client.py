"""AGPL-3.0 Process-Isolated OpenBB Data Microservice HTTP Client (P2 #7).

License boundary:
    AlphaLoop's main ``backend/`` NEVER imports ``openbb``. All communication with
    OpenBB goes strictly over HTTP to an isolated sidecar container
    (``docker-compose.openbb.yml``) configured via ``OPENBB_API_URL``.

Provides standardized, fail-honest financial data endpoints missing from crypto-only
adapters: equity fundamentals, macro event calendar, options IV, and financial news.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class OpenBBClient:
    """Stateless HTTP client for an isolated OpenBB Platform API container."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_token: str | None = None,
        mcp_url: str | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self._base_url_override = base_url
        self._token_override = api_token
        self._mcp_url_override = mcp_url
        self._timeout_s = timeout_s

    @property
    def base_url(self) -> str:
        raw = self._base_url_override if self._base_url_override is not None else os.getenv("OPENBB_API_URL", "")
        return (raw or "").strip().rstrip("/")

    @property
    def mcp_url(self) -> str:
        raw = self._mcp_url_override if self._mcp_url_override is not None else os.getenv("OPENBB_MCP_URL", "")
        return (raw or "").strip().rstrip("/")

    @property
    def api_token(self) -> str:
        raw = self._token_override if self._token_override is not None else os.getenv("OPENBB_API_TOKEN", "")
        return (raw or "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url)

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.is_configured:
            return {
                "available": False,
                "source": "openbb_http",
                "error": "OPENBB_API_URL is not configured (run docker compose -f docker-compose.openbb.yml up -d)",
                "results": [],
            }
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                resp = await client.get(f"{self.base_url}{path}", params=params or {}, headers=self._headers())
                resp.raise_for_status()
                body = resp.json()
            results = body.get("results") if isinstance(body, dict) else body
            if results is None:
                results = []
            return {
                "available": True,
                "source": "openbb_http",
                "error": None,
                "results": results if isinstance(results, list) else [results],
            }
        except Exception as exc:
            logger.warning("OpenBB HTTP request %s failed: %s", path, exc)
            return {
                "available": False,
                "source": "openbb_http",
                "error": f"OpenBB service unreachable: {str(exc)[:180]}",
                "results": [],
            }

    async def health(self) -> dict[str, Any]:
        if not self.is_configured:
            return {
                "configured": False,
                "healthy": False,
                "license_isolation": "process_isolated_http_agpl3",
                "mcp_configured": bool(self.mcp_url),
                "detail": "OPENBB_API_URL 未配置（可选独立 AGPL 容器）",
            }
        try:
            async with httpx.AsyncClient(timeout=min(5.0, self._timeout_s)) as client:
                resp = await client.get(f"{self.base_url}/api/v1/system/health", headers=self._headers())
                ok = resp.status_code < 400
            return {
                "configured": True,
                "healthy": ok,
                "license_isolation": "process_isolated_http_agpl3",
                "mcp_configured": bool(self.mcp_url),
                "detail": "OpenBB 独立数据服务在线" if ok else f"OpenBB HTTP {resp.status_code}",
            }
        except Exception as exc:
            return {
                "configured": True,
                "healthy": False,
                "license_isolation": "process_isolated_http_agpl3",
                "mcp_configured": bool(self.mcp_url),
                "detail": f"OpenBB 离线: {str(exc)[:140]}",
            }

    async def get_fundamentals(self, symbol: str, *, provider: str = "yfinance") -> dict[str, Any]:
        """Fetch equity fundamental ratios & metrics."""
        ticker = symbol.strip().upper().split(".")[0]
        res = await self._get(
            "/api/v1/equity/fundamental/metrics",
            params={"symbol": ticker, "provider": provider},
        )
        res["symbol"] = ticker
        return res

    async def get_macro_calendar(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        provider: str = "fmp",
    ) -> dict[str, Any]:
        """Fetch upcoming macro economic events (FOMC, CPI, NFP, GDP)."""
        params: dict[str, Any] = {"provider": provider}
        if start_date:
            params["start_date"] = start_date
        if end_date:
            params["end_date"] = end_date
        return await self._get("/api/v1/economy/calendar", params=params)

    async def get_options_iv(self, symbol: str, *, provider: str = "cboe") -> dict[str, Any]:
        """Fetch options chain & summarize implied volatility skew."""
        ticker = symbol.strip().upper().split(".")[0]
        res = await self._get(
            "/api/v1/derivatives/options/chains",
            params={"symbol": ticker, "provider": provider},
        )
        res["symbol"] = ticker
        ivs = [
            float(r["implied_volatility"])
            for r in res["results"]
            if isinstance(r, dict) and isinstance(r.get("implied_volatility"), (int, float))
        ]
        res["iv_summary"] = {
            "contracts": len(res["results"]),
            "mean_iv": round(sum(ivs) / len(ivs), 4) if ivs else None,
            "min_iv": round(min(ivs), 4) if ivs else None,
            "max_iv": round(max(ivs), 4) if ivs else None,
        }
        return res

    async def get_news(self, symbol: str, *, limit: int = 10, provider: str = "benzinga") -> dict[str, Any]:
        """Fetch standardized financial news for an equity or market symbol."""
        ticker = symbol.strip().upper().split(".")[0]
        res = await self._get(
            "/api/v1/news/company",
            params={"symbol": ticker, "limit": max(1, min(int(limit), 50)), "provider": provider},
        )
        res["symbol"] = ticker
        return res


openbb_client = OpenBBClient()
