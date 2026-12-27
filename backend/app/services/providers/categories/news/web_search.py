"""Commercial Deep Web Search providers (Tavily / Bocha 中文搜索 / Brave Search).

Optional high-power web search engines for AlphaLoop's autonomous `field_researcher`
and `catalyst_tracer` agents. When enabled in Settings -> Providers, `web_investigate_search`
automatically elevates to them while retaining zero-key EastMoney + Google News + Jina Reader fallback.
"""
from __future__ import annotations

import time

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import (
    HealthCheckResult,
    ProviderCategory,
    ProviderStatus,
    RateLimitInfo,
)
from app.services.system_trust import client_ssl_context


class WebSearchConfig(BaseModel):
    timeout_s: float = Field(default=8.0)


class TavilySearchProvider:
    """Tavily AI Deep Web Search (recommended for global English/Chinese financial research)."""

    category = ProviderCategory.NEWS
    provider_name = "tavily_search"
    is_multi_instance = False
    config_schema = WebSearchConfig

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        api_key = str((credentials or {}).get("api_key") or "").strip()
        if not api_key:
            return HealthCheckResult(success=False, status=ProviderStatus.ERROR, error="api_key required")
        cfg = self.config_schema.model_validate(config or {})
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.post(
                    "https://api.tavily.com/search",
                    json={"api_key": api_key, "query": "CATL earnings", "max_results": 1},
                ) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    if resp.status == 200:
                        return HealthCheckResult(success=True, status=ProviderStatus.ACTIVE, latency_ms=latency)
                    txt = await resp.text()
                    st = ProviderStatus.INACTIVE if resp.status in (401, 403) else ProviderStatus.ERROR
                    return HealthCheckResult(success=False, status=st, latency_ms=latency, error=f"HTTP {resp.status}: {txt[:120]}")
        except Exception as exc:
            return HealthCheckResult(success=False, status=ProviderStatus.ERROR, error=str(exc)[:200])

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)


class BochaSearchProvider:
    """Bocha AI Web Search (博查中文全网搜索，适配国内公司官网、招投标、建厂与研报新闻)."""

    category = ProviderCategory.NEWS
    provider_name = "bocha_search"
    is_multi_instance = False
    config_schema = WebSearchConfig

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        api_key = str((credentials or {}).get("api_key") or "").strip()
        if not api_key:
            return HealthCheckResult(success=False, status=ProviderStatus.ERROR, error="api_key required")
        cfg = self.config_schema.model_validate(config or {})
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.post(
                    "https://api.bochaai.com/v1/web-search",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"query": "宁德时代 财报", "freshness": "oneMonth", "summary": True, "count": 1},
                ) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    body = await resp.json(content_type=None)
                    if resp.status == 200 and isinstance(body, dict) and int(body.get("code") or 200) == 200:
                        return HealthCheckResult(success=True, status=ProviderStatus.ACTIVE, latency_ms=latency)
                    err_msg = body.get("msg") if isinstance(body, dict) else str(body)[:120]
                    st = ProviderStatus.INACTIVE if resp.status in (401, 403) else ProviderStatus.ERROR
                    return HealthCheckResult(success=False, status=st, latency_ms=latency, error=f"HTTP {resp.status}: {str(err_msg)[:120]}")
        except Exception as exc:
            return HealthCheckResult(success=False, status=ProviderStatus.ERROR, error=str(exc)[:200])

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)


class BraveSearchProvider:
    """Brave Web Search API (global open-web index for IR sites, filings, and crypto news)."""

    category = ProviderCategory.NEWS
    provider_name = "brave_search"
    is_multi_instance = False
    config_schema = WebSearchConfig

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        api_key = str((credentials or {}).get("api_key") or "").strip()
        if not api_key:
            return HealthCheckResult(success=False, status=ProviderStatus.ERROR, error="api_key required")
        cfg = self.config_schema.model_validate(config or {})
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    headers={"X-Subscription-Token": api_key, "Accept": "application/json"},
                    params={"q": "NVIDIA earnings", "count": 1},
                ) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    if resp.status == 200:
                        return HealthCheckResult(success=True, status=ProviderStatus.ACTIVE, latency_ms=latency)
                    txt = await resp.text()
                    st = ProviderStatus.INACTIVE if resp.status in (401, 403) else ProviderStatus.ERROR
                    return HealthCheckResult(success=False, status=st, latency_ms=latency, error=f"HTTP {resp.status}: {txt[:120]}")
        except Exception as exc:
            return HealthCheckResult(success=False, status=ProviderStatus.ERROR, error=str(exc)[:200])

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)
