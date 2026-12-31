"""Unified tenant notification dispatcher across Bark (iOS), DingTalk, WeCom, WxPusher, Discord, Telegram & Webhook."""
from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Any

import aiohttp
from sqlalchemy.orm import Session

from app.config import settings
from app.services.providers.base import ProviderCategory
from app.services.providers.categories.notification.bark import send_bark_sync
from app.services.providers.config_service import ProviderConfigService
from app.services.providers.registry import registry
from app.services.system_trust import client_ssl_context
from app.services.telegram_notifier import send_telegram_notification

logger = logging.getLogger(__name__)


def resolve_bark_url_for_tenant(db: Session | None, tenant_id: int | None) -> tuple[str, dict[str, Any]]:
    """Resolve active Bark URL from tenant provider_configs first, falling back to settings.bark_url."""
    if db is not None:
        try:
            cfg_svc = ProviderConfigService()
            rows = cfg_svc.list(
                db,
                category=ProviderCategory.NOTIFICATION.value,
                enabled_only=True,
                tenant_id=tenant_id,
            )
            for row in rows:
                if row.provider_name == "bark":
                    creds = cfg_svc.decrypt_credentials(row) or {}
                    url = str(creds.get("bark_url") or (row.config or {}).get("bark_url") or "").strip()
                    if url:
                        return url, dict(row.config or {})
        except Exception as exc:
            logger.debug("Tenant Bark config lookup skipped: %s", exc)
    env_url = (settings.bark_url or os.environ.get("BARK_URL") or "").strip()
    return env_url, {"group": "AlphaLoop", "sound": "minuet", "level": "timeSensitive"}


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
    bark_sent = False
    for row in rows:
        try:
            creds = cfg_svc.decrypt_credentials(row) or {}
        except Exception:
            creds = {}
        cfg = row.config or {}

        if row.provider_name == "bark":
            adapter = registry.get(ProviderCategory.NOTIFICATION, "bark")
            send_fn = getattr(adapter, "send_message", None)
            if send_fn is not None:
                bark_link = action_url or (buttons[0]["actionURL"] if buttons else "alphaloop://strategies")
                ok, latency, err = await send_fn(
                    creds,
                    cfg,
                    title=title,
                    markdown_text=message,
                    url=bark_link,
                    level="critical" if level == "critical" else "timeSensitive",
                )
                bark_sent = True
                results.append({"provider": "bark", "ok": ok, "latency_ms": latency, "error": err})
            continue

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

    # System-level Bark fallback (env BARK_URL) when no tenant-specific Bark row is configured
    env_bark_url = (settings.bark_url or os.environ.get("BARK_URL") or "").strip()
    bark_allowed = allowed is None or "bark" in allowed
    if not bark_sent and bark_allowed and env_bark_url and not os.environ.get("PYTEST_CURRENT_TEST"):
        adapter = registry.get(ProviderCategory.NOTIFICATION, "bark")
        send_fn = getattr(adapter, "send_message", None)
        if send_fn is not None:
            bark_link = action_url or (buttons[0]["actionURL"] if buttons else "alphaloop://strategies")
            ok, latency, err = await send_fn(
                {"bark_url": env_bark_url},
                {"group": "AlphaLoop", "sound": "minuet", "level": "timeSensitive"},
                title=title,
                markdown_text=message,
                url=bark_link,
                level="critical" if level == "critical" else "timeSensitive",
            )
            results.append({"provider": "bark", "ok": ok, "latency_ms": latency, "error": err})
    return results


async def notify_trade_event(
    db: Session | None,
    tenant_id: int | None,
    *,
    title: str,
    body: str,
    deep_link: str = "alphaloop://strategies",
    group: str = "AlphaLoop-Trade",
    sound: str = "minuet",
    level: str = "timeSensitive",
    ws_channel: str = "signal_new",
    ws_payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Push real-time strategy trade / SL / TP / liquidation / risk event to iPhone (Bark + WS)."""
    results: list[dict[str, Any]] = []
    # 1. Broadcast to connected iOS/Web WebSocket clients (cross-process via Redis Pub/Sub)
    try:
        from app.routers.websocket import manager as ws_manager

        payload = {"title": title, "message": body, "deep_link": deep_link, **(ws_payload or {})}
        await ws_manager.broadcast(ws_channel, payload, tenant_id=tenant_id)
    except Exception as exc:
        logger.debug("WS broadcast for trade event skipped: %s", exc)

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return results

    # 2. Push to iPhone lock screen via Bark (tenant config or system BARK_URL)
    bark_url, bark_cfg = resolve_bark_url_for_tenant(db, tenant_id)
    if bark_url:
        adapter = registry.get(ProviderCategory.NOTIFICATION, "bark")
        send_fn = getattr(adapter, "send_message", None)
        if send_fn is not None:
            try:
                ok, latency, err = await send_fn(
                    {"bark_url": bark_url},
                    bark_cfg,
                    title=title,
                    markdown_text=body,
                    url=deep_link,
                    group=group or bark_cfg.get("group") or "AlphaLoop-Trade",
                    sound=sound or bark_cfg.get("sound") or "minuet",
                    level=level or bark_cfg.get("level") or "timeSensitive",
                )
                results.append({"provider": "bark", "ok": ok, "latency_ms": latency, "error": err})
            except Exception as exc:
                logger.warning("Bark trade push failed: %s", exc)
    return results


def notify_trade_event_sync(
    db: Session | None,
    tenant_id: int | None,
    *,
    title: str,
    body: str,
    deep_link: str = "alphaloop://strategies",
    group: str = "AlphaLoop-Trade",
    sound: str = "minuet",
    level: str = "timeSensitive",
    ws_channel: str = "signal_new",
    ws_payload: dict[str, Any] | None = None,
) -> None:
    """Fire-and-forget sync wrapper for PaperSignalService MTM triggers (SL/TP/Trailing/Liquidation)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return

    bark_url, bark_cfg = resolve_bark_url_for_tenant(db, tenant_id)

    # Try broadcasting on active event loop if inside async context
    try:
        loop = asyncio.get_running_loop()
        from app.routers.websocket import manager as ws_manager

        payload = {"title": title, "message": body, "deep_link": deep_link, **(ws_payload or {})}
        loop.create_task(ws_manager.broadcast(ws_channel, payload, tenant_id=tenant_id))
    except RuntimeError:
        pass
    except Exception as exc:
        logger.debug("Sync WS broadcast skipped: %s", exc)

    if not bark_url:
        return

    def _worker() -> None:
        ok, _, err = send_bark_sync(
            bark_url,
            title=title,
            body=body,
            url=deep_link,
            group=group or str(bark_cfg.get("group") or "AlphaLoop-Trade"),
            sound=sound or str(bark_cfg.get("sound") or "minuet"),
            level=level or str(bark_cfg.get("level") or "timeSensitive"),
        )
        if not ok:
            logger.debug("Sync Bark trade push failed: %s", err)

    threading.Thread(target=_worker, name="bark-trade-push", daemon=True).start()
