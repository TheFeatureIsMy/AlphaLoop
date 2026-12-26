"""PackyAPI unified LLM gateway adapter (OpenAI-compatible / New-API powered)."""
from __future__ import annotations

import time

from pydantic import BaseModel, Field

from app.services.providers.base import HealthCheckResult, ProviderCategory, ProviderStatus
from app.services.providers.categories.llm._openai_compat import (
    OpenAICompatibleProviderBase,
    _normalize_compat_base_url,
    openai_compatible_chat,
)


class PackyAPIConfig(BaseModel):
    base_url: str = Field(default="https://www.packyapi.com/v1")
    model: str = Field(default="claude-sonnet-4-20250514")
    group: str = Field(default="default")
    timeout_s: float = Field(default=30.0)


class PackyAPIProvider(OpenAICompatibleProviderBase):
    category = ProviderCategory.LLM
    provider_name = "packyapi"
    is_multi_instance = True
    requires_api_key = True
    config_schema = PackyAPIConfig

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        """Verify BOTH /models reachability AND a real tiny /chat/completions call.

        Avoids false-green status when /models succeeds (200) while actual billing/group
        routing for the configured model fails (e.g. 402 packy_insufficient_balance).
        """
        models_res = await super().test_connection(credentials, config)
        if not models_res.success:
            return models_res

        cfg = self.config_schema.model_validate(config or {})
        api_key = str(credentials.get("api_key") or "").strip()
        clean_base = _normalize_compat_base_url(self.provider_name, cfg.base_url)
        start = time.monotonic()
        try:
            await openai_compatible_chat(
                provider_label="PACKYAPI",
                base_url=clean_base,
                model=cfg.model,
                timeout_s=min(float(cfg.timeout_s or 15.0), 20.0),
                messages=[{"role": "user", "content": "Reply OK"}],
                api_key=api_key,
                temperature=0.0,
                max_tokens=16,
            )
            return HealthCheckResult(
                success=True,
                status=ProviderStatus.ACTIVE,
                latency_ms=int((time.monotonic() - start) * 1000),
                rate_limit=models_res.rate_limit,
            )
        except Exception as exc:
            err_msg = str(exc)
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=int((time.monotonic() - start) * 1000),
                error=err_msg[:300],
                rate_limit=models_res.rate_limit,
            )
