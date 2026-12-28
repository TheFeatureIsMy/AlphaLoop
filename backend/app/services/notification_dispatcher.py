"""Unified tenant notification dispatcher across DingTalk, WeCom, WxPusher, Discord, Telegram & Webhook."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
from sqlalchemy.orm import Session

from app.config import settings
from app.services.providers.base import ProviderCategory
from app.services.providers.config_service import ProviderConfigService
from app.services.providers.registry import registry
from app.services.system_trust import client_ssl_context
from app.services.telegram_notifier import send_telegram_notification

logger = logging.getLogger(__name__)


def build_app_url(path: str = "") -> str | None:
    """Build an absolute deep-link URL to the AlphaLoop web terminal when public_base_url is configured."""
    base = (settings.public_base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return None
    if not path:
        return base
    suffix = path if path.startswith("/") else f"/{path}"
    return f"{base}{suffix}"


async def dispatch_notification(
    db: Session,
    tenant_id: int | None,
    *,
    title: str,
    message: str,
    level: str = "info",
    channels: list[str] | None = None,
    action_url: str | None = None,
    action_title: str | None = None,
    buttons: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Send an alert across enabled notification providers configured for the tenant.

    When ``channels`` is a non-empty list of provider names (e.g. ``["wecom", "telegram"]``),
    only matching enabled providers are dispatched to.
    Optional ``action_url`` / ``buttons`` upgrade DingTalk custom webhooks to clickable ActionCards
    and attach deep links to WxPusher / custom webhooks without breaking existing channel configs.
    """
    cfg_svc = ProviderConfigService()
    rows = cfg_svc.list(
        db,
        category=ProviderCategory.NOTIFICATION.value,
        enabled_only=True,
        tenant_id=tenant_id,
    )
    allowed = {c.strip().lower() for c in channels if c and c.strip()} if channels else None
    if allowed:
        rows = [r for r in rows if str(r.provider_name).lower() in allowed]
    results: list[dict[str, Any]] = []
    for row in rows:
        try:
            creds = cfg_svc.decrypt_credentials(row) or {}
        except Exception:
            creds = {}
        cfg = row.config or {}

        if row.provider_name == "dingtalk":
            adapter = registry.get(ProviderCategory.NOTIFICATION, "dingtalk")
            send_fn = getattr(adapter, "send_message", None)
            if send_fn is not None:
                ok, latency, err = await send_fn(
                    creds,
                    cfg,
                    title=title,
                    markdown_text=message,
                    action_url=action_url,
                    action_title=action_title or "打开 AlphaLoop 查看",
                    buttons=buttons,
                )
                results.append({"provider": "dingtalk", "ok": ok, "latency_ms": latency, "error": err})
            continue

        if row.provider_name == "wxpusher":
            adapter = registry.get(ProviderCategory.NOTIFICATION, "wxpusher")
            send_fn = getattr(adapter, "send_message", None)
            if send_fn is not None:
                fallback_url = action_url or (buttons[0]["actionURL"] if buttons else None)
                ok, latency, err = await send_fn(
                    creds,
                    cfg,
                    title=title,
                    markdown_text=message,
                    url=fallback_url,
                )
                results.append({"provider": "wxpusher", "ok": ok, "latency_ms": latency, "error": err})
            continue

        if row.provider_name == "wecom":
            adapter = registry.get(ProviderCategory.NOTIFICATION, "wecom")
            send_fn = getattr(adapter, "send_message", None)
            if send_fn is not None:
                ok, latency, err = await send_fn(creds, cfg, title=title, markdown_text=message)
                results.append({"provider": "wecom", "ok": ok, "latency_ms": latency, "error": err})
            continue

        if row.provider_name == "telegram":
            res = await send_telegram_notification(
                {"severity": level, "event_type": title, "description": message, "action_taken": ""},
                dry_run=bool(cfg.get("dry_run", False)),
                bot_token=creds.get("bot_token"),
                chat_id=creds.get("chat_id"),
            )
            results.append({"provider": "telegram", "ok": res.get("status") == "sent", "detail": res.get("status")})
            continue

        if row.provider_name == "discord":
            webhook = str(creds.get("webhook_url") or "").strip()
            if webhook:
                try:
                    async with aiohttp.ClientSession(
                        timeout=aiohttp.ClientTimeout(total=6),
                        connector=aiohttp.TCPConnector(ssl=client_ssl_context()),
                    ) as session:
                        async with session.post(webhook, json={"content": f"**{title}**\n{message}"}) as resp:
                            results.append({"provider": "discord", "ok": 200 <= resp.status < 300})
                except Exception as exc:
                    results.append({"provider": "discord", "ok": False, "error": str(exc)[:120]})
            continue

        if row.provider_name == "webhook":
            url = str(cfg.get("url") or "").strip()
            if url:
                headers = {"Content-Type": "application/json"}
                if creds.get("auth_header"):
                    headers["Authorization"] = str(creds["auth_header"])
                payload: dict[str, Any] = {"title": title, "message": message, "level": level}
                if action_url:
                    payload["action_url"] = action_url
                if buttons:
                    payload["buttons"] = buttons
                try:
                    async with aiohttp.ClientSession(
                        timeout=aiohttp.ClientTimeout(total=float(cfg.get("timeout_s") or 5)),
                        connector=aiohttp.TCPConnector(ssl=client_ssl_context()),
                    ) as session:
                        async with session.post(url, json=payload, headers=headers) as resp:
                            results.append({"provider": "webhook", "ok": 200 <= resp.status < 300})
                except Exception as exc:
                    results.append({"provider": "webhook", "ok": False, "error": str(exc)[:120]})
    return results
