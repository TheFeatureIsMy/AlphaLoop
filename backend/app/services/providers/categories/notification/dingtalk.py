"""DingTalk (钉钉) custom group robot notification adapter with optional HMAC-SHA256 signing."""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any

import aiohttp
from pydantic import BaseModel, Field

from app.config import settings
from app.services.providers.base import (
    HealthCheckResult, ProviderCategory, ProviderStatus, RateLimitInfo,
)
from app.services.system_trust import client_ssl_context


def sign_dingtalk_url(webhook_url: str, secret: str | None = None, ts_ms: int | None = None) -> str:
    """Append DingTalk timestamp & HMAC-SHA256 signature query parameters when secret is set."""
    if not secret:
        return webhook_url
    timestamp = str(ts_ms if ts_ms is not None else int(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(
        secret.encode("utf-8"),
        string_to_sign.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code).decode("utf-8"))
    sep = "&" if "?" in webhook_url else "?"
    return f"{webhook_url}{sep}timestamp={timestamp}&sign={sign}"


def build_dingtalk_payload(
    *,
    title: str,
    markdown_text: str,
    msg_type: str = "markdown",
    action_url: str | None = None,
    action_title: str = "打开 AlphaLoop 查看",
    buttons: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Build a DingTalk custom robot payload (text, markdown, or clickable ActionCard)."""
    if msg_type == "text":
        suffix = f"\n{action_url.strip()}" if action_url and action_url.strip() else ""
        return {"msgtype": "text", "text": {"content": f"{title}\n{markdown_text}{suffix}"}}

    valid_btns = [
        {"title": str(b["title"]).strip()[:40], "actionURL": str(b["actionURL"]).strip()}
        for b in (buttons or [])
        if isinstance(b, dict) and str(b.get("title") or "").strip() and str(b.get("actionURL") or "").strip()
    ]
    full_md = f"### {title}\n\n{markdown_text}"

    if len(valid_btns) >= 2:
        return {
            "msgtype": "actionCard",
            "actionCard": {
                "title": title,
                "text": full_md,
                "btnOrientation": "1",
                "btns": valid_btns[:4],
            },
        }
    if len(valid_btns) == 1:
        return {
            "msgtype": "actionCard",
            "actionCard": {
                "title": title,
                "text": full_md,
                "singleTitle": valid_btns[0]["title"],
                "singleURL": valid_btns[0]["actionURL"],
            },
        }
    if action_url and action_url.strip():
        return {
            "msgtype": "actionCard",
            "actionCard": {
                "title": title,
                "text": full_md,
                "singleTitle": (action_title or "打开 AlphaLoop 查看").strip()[:40],
                "singleURL": action_url.strip(),
            },
        }
    return {
        "msgtype": "markdown",
        "markdown": {"title": title, "text": full_md},
    }


class DingTalkConfig(BaseModel):
    msg_type: str = Field(default="markdown")
    timeout_s: float = Field(default=6.0)


class DingTalkProvider:
    """DingTalk group robot notification adapter."""

    category = ProviderCategory.NOTIFICATION
    provider_name = "dingtalk"
    is_multi_instance = False
    config_schema = DingTalkConfig

    async def send_message(
        self,
        credentials: dict,
        config: dict,
        *,
        title: str,
        markdown_text: str,
        action_url: str | None = None,
        action_title: str = "打开 AlphaLoop 查看",
        buttons: list[dict[str, str]] | None = None,
    ) -> tuple[bool, int | None, str | None]:
        webhook_url = str(credentials.get("webhook_url") or "").strip()
        if not webhook_url:
            return False, None, "webhook_url required"
        secret = str(credentials.get("secret") or "").strip() or None
        cfg = self.config_schema.model_validate(config or {})
        signed_url = sign_dingtalk_url(webhook_url, secret)
        payload = build_dingtalk_payload(
            title=title,
            markdown_text=markdown_text,
            msg_type=cfg.msg_type,
            action_url=action_url,
            action_title=action_title,
            buttons=buttons,
        )
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.post(signed_url, json=payload) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    body = await resp.json(content_type=None)
                    if resp.status == 200 and isinstance(body, dict) and body.get("errcode") == 0:
                        return True, latency, None
                    err = body.get("errmsg") if isinstance(body, dict) else f"HTTP {resp.status}"
                    return False, latency, str(err)[:200]
        except Exception as exc:
            return False, None, str(exc)[:200]

    async def test_connection_lightweight(self, credentials: dict, config: dict) -> HealthCheckResult:
        """Zero-spam background health validation (never sends a real DingTalk message on timer ticks)."""
        webhook_url = str((credentials or {}).get("webhook_url") or "").strip()
        if not webhook_url or not webhook_url.startswith(("http://", "https://")):
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error="webhook_url required",
                rate_limit=None,
            )
        return HealthCheckResult(
            success=True,
            status=ProviderStatus.ACTIVE,
            latency_ms=None,
            error=None,
            rate_limit=None,
        )

    async def test_connection(self, credentials: dict, config: dict) -> HealthCheckResult:
        base_url = (settings.public_base_url or "").strip().rstrip("/")
        test_url = base_url if base_url.startswith(("http://", "https://")) else None
        ok, latency, err = await self.send_message(
            credentials,
            config,
            title="AlphaLoop 钉钉通知测试",
            markdown_text="AlphaLoop 量化终端已成功连通钉钉机器人告警通道，点击下方按钮可直达终端。",
            action_url=test_url,
            action_title="打开 AlphaLoop 终端",
        )
        return HealthCheckResult(
            success=ok,
            status=ProviderStatus.ACTIVE if ok else ProviderStatus.ERROR,
            latency_ms=latency,
            error=err,
            rate_limit=None,
        )

    async def fetch_rate_limit(self, credentials: dict, config: dict) -> RateLimitInfo | None:
        return None

    def mask_config(self, config: dict) -> dict:
        return dict(config)
