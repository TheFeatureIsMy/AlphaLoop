"""Bark (iOS APNs) notification provider.

Sends real-time iOS lock-screen push notifications via Bark (https://github.com/Finb/Bark),
supporting both official https://api.day.app/<device_key> and self-hosted Bark servers.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.parse
import urllib.request
from typing import Any

import aiohttp
from pydantic import BaseModel, Field

from app.services.providers.base import (
    HealthCheckResult,
    ProviderCategory,
    ProviderStatus,
    RateLimitInfo,
)
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)


class BarkConfig(BaseModel):
    group: str = Field(default="AlphaLoop")
    sound: str = Field(default="minuet")
    level: str = Field(default="timeSensitive")  # active | timeSensitive | passive | critical
    timeout_s: float = Field(default=8.0)


def parse_bark_endpoint(raw_url: str) -> tuple[str, str]:
    """Normalize https://api.day.app/<device_key> into (push_url, device_key)."""
    cleaned = (raw_url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("bark_url must be a valid http(s):// URL")

    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        raise ValueError("bark_url must include your Bark device key")

    if parts[-1] == "push":
        return cleaned, ""

    device_key = parts[-1]
    prefix_parts = parts[:-1]
    base_path = ("/" + "/".join(prefix_parts)) if prefix_parts else ""
    push_url = f"{parsed.scheme}://{parsed.netloc}{base_path}/push"
    return push_url, device_key


def build_bark_payload(
    *,
    device_key: str,
    title: str,
    body: str,
    url: str | None = None,
    group: str = "AlphaLoop",
    sound: str = "minuet",
    level: str = "timeSensitive",
    icon: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "title": title[:120],
        "body": body[:1000],
        "group": group or "AlphaLoop",
        "sound": sound or "minuet",
        "level": level or "timeSensitive",
        "isArchive": 1,
    }
    if device_key:
        payload["device_key"] = device_key
    if url:
        payload["url"] = url
    if icon:
        payload["icon"] = icon
    return payload


def send_bark_sync(
    bark_url: str,
    *,
    title: str,
    body: str,
    url: str | None = None,
    group: str = "AlphaLoop",
    sound: str = "minuet",
    level: str = "timeSensitive",
    timeout_s: float = 8.0,
) -> tuple[bool, int | None, str | None]:
    """Synchronous Bark push helper safe for worker threads / sync MTM hooks."""
    if not (bark_url or "").strip():
        return False, None, "bark_url missing"
    start = time.monotonic()
    try:
        push_url, device_key = parse_bark_endpoint(bark_url)
        payload = build_bark_payload(
            device_key=device_key,
            title=title,
            body=body,
            url=url,
            group=group,
            sound=sound,
            level=level,
        )
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            push_url,
            data=data,
            headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "AlphaLoop/2.5"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s, context=client_ssl_context()) as resp:
            latency = int((time.monotonic() - start) * 1000)
            raw = resp.read().decode("utf-8", errors="replace")
            if 200 <= getattr(resp, "status", 200) < 300:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and parsed.get("code") not in (None, 200):
                        return False, latency, str(parsed.get("message") or raw[:120])
                except Exception:
                    pass
                return True, latency, None
            return False, latency, f"HTTP {resp.status}: {raw[:120]}"
    except Exception as exc:
        return False, None, str(exc)[:200]


class BarkProvider:
    """iOS Bark push notification adapter (real APNs delivery via Bark server)."""

    category = ProviderCategory.NOTIFICATION
    provider_name = "bark"
    is_multi_instance = False
    config_schema = BarkConfig

    async def send_message(
        self,
        credentials: dict,
        config: dict,
        *,
        title: str,
        markdown_text: str,
        url: str | None = None,
        group: str | None = None,
        sound: str | None = None,
        level: str | None = None,
    ) -> tuple[bool, int | None, str | None]:
        bark_url = str(credentials.get("bark_url") or config.get("bark_url") or "").strip()
        if not bark_url:
            return False, None, "bark_url credential is required"
        cfg = self.config_schema.model_validate(config or {})
        try:
            push_url, device_key = parse_bark_endpoint(bark_url)
        except ValueError as exc:
            return False, None, str(exc)

        payload = build_bark_payload(
            device_key=device_key,
            title=title,
            body=markdown_text,
            url=url,
            group=group or cfg.group,
            sound=sound or cfg.sound,
            level=level or cfg.level,
        )
        start = time.monotonic()
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        try:
            async with aiohttp.ClientSession(
                timeout=timeout,
                connector=aiohttp.TCPConnector(ssl=client_ssl_context()),
            ) as session:
                async with session.post(
                    push_url,
                    json=payload,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                ) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    text = await resp.text()
                    if 200 <= resp.status < 300:
                        try:
                            parsed = json.loads(text)
                            if isinstance(parsed, dict) and parsed.get("code") not in (None, 200):
                                return False, latency, str(parsed.get("message") or text[:120])
                        except Exception:
                            pass
                        return True, latency, None
                    return False, latency, f"HTTP {resp.status}: {text[:120]}"
        except Exception as exc:
            return False, None, str(exc)[:200]

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        ok, latency, err = await self.send_message(
            credentials,
            config,
            title="AlphaLoop Bark 连接成功",
            markdown_text="iPhone 实时交易、止盈止损、强平与告警推送通道已就绪。",
            url="alphaloop://strategies",
            level="active",
        )
        if ok:
            return HealthCheckResult(
                success=True,
                status=ProviderStatus.ACTIVE,
                latency_ms=latency,
                rate_limit=None,
            )
        return HealthCheckResult(
            success=False,
            status=ProviderStatus.ERROR,
            latency_ms=latency,
            error=err or "Bark push failed",
        )

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        out = dict(config or {})
        if "bark_url" in out:
            out["bark_url"] = "***"
        return out
