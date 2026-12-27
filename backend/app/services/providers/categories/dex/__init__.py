"""DEX provider registrations (Hyperliquid Info + Wallet State API; GMX/dYdX stubs)."""
from __future__ import annotations

import time
from typing import Any, Literal

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import (
    HealthCheckResult,
    ProviderCategory,
    ProviderStatus,
    ProviderStubBase,
    RateLimitInfo,
)
from app.services.providers.registry import registry
from app.services.system_trust import client_ssl_context

HYPERLIQUID_MAINNET_URL = "https://api.hyperliquid.xyz"
HYPERLIQUID_TESTNET_URL = "https://api.hyperliquid-testnet.xyz"


class HyperliquidConfig(BaseModel):
    network: Literal["mainnet", "testnet"] = Field(default="mainnet")
    base_url: str = Field(default="")
    wallet_address: str = Field(default="", description="Main 0x wallet address for read-only account state & signing")
    timeout_s: float = Field(default=8.0)


def _resolve_hl_base(cfg: HyperliquidConfig) -> str:
    custom = (cfg.base_url or "").strip().rstrip("/")
    if custom:
        return custom
    return HYPERLIQUID_TESTNET_URL if cfg.network == "testnet" else HYPERLIQUID_MAINNET_URL


class HyperliquidProvider:
    """Hyperliquid perpetual DEX adapter.

    - Public /info meta requires zero credentials.
    - When `wallet_address` (0x...) is provided, probes live `clearinghouseState`
      (read-only account equity & positions, never touches withdrawal keys).
    - Trade-only API Agent wallet private key is kept encrypted and never logged.
    """

    category = ProviderCategory.DEX
    provider_name = "hyperliquid"
    is_multi_instance = False
    config_schema = HyperliquidConfig

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        cfg = self.config_schema.model_validate(config or {})
        url = f"{_resolve_hl_base(cfg)}/info"
        wallet = (cfg.wallet_address or "").strip()
        payload: dict[str, Any] = (
            {"type": "clearinghouseState", "user": wallet}
            if wallet.startswith("0x") and len(wallet) == 42
            else {"type": "meta"}
        )
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.post(url, json=payload) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    if resp.status == 200:
                        return HealthCheckResult(
                            success=True,
                            status=ProviderStatus.ACTIVE,
                            latency_ms=latency,
                            rate_limit=None,
                        )
                    txt = await resp.text()
                    return HealthCheckResult(
                        success=False,
                        status=ProviderStatus.ERROR,
                        latency_ms=latency,
                        error=f"HTTP {resp.status}: {txt[:120]}",
                    )
        except Exception as exc:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error=str(exc)[:200],
            )

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)


registry.register(HyperliquidProvider)

for _name in ("gmx", "dydx"):
    class _Stub(ProviderStubBase):
        category = ProviderCategory.DEX
        provider_name = _name
        is_multi_instance = False
    _Stub.__name__ = f"{_name.title()}Provider"
    registry.register(_Stub)
