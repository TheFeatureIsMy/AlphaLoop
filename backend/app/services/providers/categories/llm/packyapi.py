"""PackyAPI unified LLM gateway adapter (OpenAI-compatible / New-API powered)."""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.services.providers.base import ProviderCategory
from app.services.providers.categories.llm._openai_compat import OpenAICompatibleProviderBase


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
