"""WxPusher (个人微信服务号推送) notification adapter.

Official docs: https://wxpusher.zjiecode.com/docs/#/
- Endpoint: POST https://wxpusher.zjiecode.com/api/send/message
- Auth: appToken in JSON body + at least one of uids (List[str]) or topicIds (List[int]).
- contentType: 1 = plain text, 2 = HTML, 3 = Markdown (default).
- Response: outer code == 1000 AND every item in data[] has code == 1000.
"""
from __future__ import annotations

import time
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

_WXPUSHER_SEND_URL = "https://wxpusher.zjiecode.com/api/send/message"
_WXPUSHER_QRCODE_URL = "https://wxpusher.zjiecode.com/api/fun/create/qrcode"


class WxPusherConfig(BaseModel):
    topic_ids: str = Field(default="", description="Optional comma-separated topic IDs for group broadcast")
    content_type: int = Field(default=3, ge=1, le=3, description="1=text, 2=HTML, 3=Markdown")
    detail_url: str = Field(default="", description="Optional URL opened when tapping the WeChat card")
    timeout_s: float = Field(default=8.0)


def _parse_topic_ids(raw: str | list | None) -> list[int]:
    if not raw:
        return []
    items = raw if isinstance(raw, list) else str(raw).split(",")
    out: list[int] = []
    for item in items:
        s = str(item).strip()
        if s.isdigit():
            out.append(int(s))
    return out


class WxPusherProvider:
    """WxPusher personal WeChat service-account push adapter."""

    category = ProviderCategory.NOTIFICATION
    provider_name = "wxpusher"
    is_multi_instance = False
    config_schema = WxPusherConfig

    async def send_message(
        self,
        credentials: dict,
        config: dict,
        *,
        title: str,
        markdown_text: str,
        url: str | None = None,
    ) -> tuple[bool, int | None, str | None]:
        app_token = str((credentials or {}).get("app_token") or "").strip()
        uid = str((credentials or {}).get("uid") or "").strip()
        cfg = self.config_schema.model_validate(config or {})
        uids = [u.strip() for u in uid.split(",") if u.strip()]
        topic_ids = _parse_topic_ids(cfg.topic_ids)

        if not app_token:
            return False, None, "WxPusher 缺少 app_token（请填 AT_ 开头的 AppToken）"
        if not uids and not topic_ids:
            return False, None, "WxPusher 至少需要填写一个接收者 uid（UID_...）或主题 topic_ids"

        content = f"### {title}\n\n{markdown_text}" if cfg.content_type == 3 else f"{title}\n\n{markdown_text}"
        payload: dict[str, Any] = {
            "appToken": app_token,
            "summary": (title or "AlphaLoop 通知").strip()[:100],
            "content": content[:39000],
            "contentType": cfg.content_type,
        }
        if uids:
            payload["uids"] = uids
        if topic_ids:
            payload["topicIds"] = topic_ids
        jump_url = (url or cfg.detail_url or "").strip()
        if jump_url:
            payload["url"] = jump_url[:1000]

        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        start = time.monotonic()
        try:
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                async with session.post(_WXPUSHER_SEND_URL, json=payload) as resp:
                    latency = int((time.monotonic() - start) * 1000)
                    body = await resp.json(content_type=None)
                    if resp.status == 200 and isinstance(body, dict) and body.get("code") == 1000:
                        items = body.get("data")
                        if isinstance(items, list) and items:
                            failed = [
                                f"{it.get('uid') or it.get('topicId')}: {it.get('status') or it.get('code')}"
                                for it in items
                                if isinstance(it, dict) and int(it.get("code") or 1000) != 1000
                            ]
                            if failed and len(failed) == len(items):
                                return False, latency, f"WxPusher 接收端拒收: {'; '.join(failed)[:180]}"
                        return True, latency, None
                    err = body.get("msg") if isinstance(body, dict) else f"HTTP {resp.status}"
                    code = body.get("code") if isinstance(body, dict) else resp.status
                    return False, latency, f"WxPusher({code}): {str(err)[:180]}"
        except Exception as exc:
            return False, None, str(exc)[:200]

    async def create_bind_qrcode(
        self,
        credentials: dict,
        config: dict,
        *,
        extra: str,
        valid_time_s: int = 1800,
    ) -> dict[str, Any]:
        """POST /api/fun/create/qrcode — generate parametric QR code to bind a user's UID."""
        app_token = str((credentials or {}).get("app_token") or "").strip()
        if not app_token:
            raise ValueError("app_token required")
        cfg = self.config_schema.model_validate(config or {})
        timeout = aiohttp.ClientTimeout(total=cfg.timeout_s)
        connector = aiohttp.TCPConnector(ssl=client_ssl_context())
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.post(
                _WXPUSHER_QRCODE_URL,
                json={"appToken": app_token, "extra": str(extra)[:64], "validTime": int(valid_time_s)},
            ) as resp:
                body = await resp.json(content_type=None)
                if resp.status == 200 and isinstance(body, dict) and body.get("code") == 1000:
                    return dict(body.get("data") or {})
                raise RuntimeError(f"WxPusher QR error: {str(body)[:180]}")

    async def test_connection_lightweight(self, credentials: dict, config: dict) -> HealthCheckResult:
        """Zero-spam background health validation (never sends a real WeChat push on timer ticks)."""
        app_token = str((credentials or {}).get("app_token") or "").strip()
        uid = str((credentials or {}).get("uid") or "").strip()
        cfg = self.config_schema.model_validate(config or {})
        has_target = bool(uid or _parse_topic_ids(cfg.topic_ids))
        if not app_token or not has_target:
            return HealthCheckResult(
                success=False,
                status=ProviderStatus.ERROR,
                latency_ms=None,
                error="app_token and (uid or topic_ids) required",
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
        ok, latency, err = await self.send_message(
            credentials,
            config,
            title="AlphaLoop 微信推送测试",
            markdown_text="AlphaLoop 量化终端个人微信（WxPusher）通知通道验证成功，信号与挂单指令已就绪。",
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
