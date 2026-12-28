"""Platform telemetry capture, feature classification, and presence tracking service."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from app.database import SessionLocal
from app.models.telemetry import PlatformTelemetryEvent
from app.models.tenant import DeviceSession
from app.security.secret_redactor import redact_secrets

logger = logging.getLogger(__name__)

FEATURE_LABELS: dict[str, str] = {
    "ai_research": "AI 多智体投研",
    "ai_strategy": "AI 策略共创",
    "backtest": "策略回测与稳健性",
    "strategies": "策略工坊与画布",
    "execution": "实盘下单与托管",
    "risk": "风控与急停开关",
    "journal": "交易复盘与净值",
    "alerts": "自定义价格告警",
    "signals": "信号池与模拟盘",
    "radar": "反操纵雷达",
    "market_data": "全市场行情与扫描",
    "agents_rag": "Agent / MCP / RAG",
    "settings": "接入配置与系统设置",
    "auth": "登录与租户邀请",
    "frontend": "前端页面异常",
    "other": "其他接口",
}

_SKIP_PREFIXES = (
    "/health",
    "/api/health",
    "/readiness",
    "/api/readiness",
    "/api/admin/platform",
    "/api/telemetry",
    "/api/system/release-status",
    "/docs",
    "/openapi.json",
    "/favicon.ico",
)

# In-memory throttles so high-frequency polling never amplifies DB writes
_SESSION_TOUCH_CACHE: dict[str, float] = {}
_GET_SAMPLE_CACHE: dict[tuple[int | None, str], float] = {}
_SESSION_TOUCH_TTL_S = 60.0
_GET_SAMPLE_TTL_S = 30.0


def classify_feature(path: str) -> str:
    p = (path or "").lower()
    if p.startswith("/api/ai-research") or p.startswith("/api/research"):
        return "ai_research"
    if p.startswith("/api/canvas"):
        return "ai_strategy"
    if p.startswith("/api/v2/backtest") or p.startswith("/api/backtest") or p.startswith("/api/v2/strategy-groups"):
        return "backtest"
    if p.startswith("/api/v2/strategies") or p.startswith("/api/strategies") or p.startswith("/api/shadow"):
        return "strategies"
    if p.startswith("/api/v2/brokers") or p.startswith("/api/v2/execution") or p.startswith("/api/execution") or p.startswith("/api/trading"):
        return "execution"
    if p.startswith("/api/risk") or p.startswith("/api/v2/risk") or p.startswith("/api/v2/emergency"):
        return "risk"
    if p.startswith("/api/v2/journal"):
        return "journal"
    if p.startswith("/api/v2/alerts"):
        return "alerts"
    if p.startswith("/api/v2/signals") or p.startswith("/api/signals"):
        return "signals"
    if p.startswith("/api/v2/manipulation") or p.startswith("/api/manipulation"):
        return "radar"
    if p.startswith("/api/v2/scanner") or p.startswith("/api/v2/hotspots") or p.startswith("/api/overview") or p.startswith("/api/structure") or p.startswith("/api/market"):
        return "market_data"
    if p.startswith("/api/agents") or p.startswith("/api/rag") or p.startswith("/api/v2/mcp"):
        return "agents_rag"
    if p.startswith("/api/admin") or p.startswith("/api/system"):
        return "settings"
    if p.startswith("/auth"):
        return "auth"
    return "other"


def touch_device_session(sid: str | None, ip_address: str | None = None) -> None:
    """Throttled update of DeviceSession.last_seen_at for real-time online presence."""
    if not sid:
        return
    now_mono = time.monotonic()
    prev = _SESSION_TOUCH_CACHE.get(sid)
    if prev is not None and (now_mono - prev) < _SESSION_TOUCH_TTL_S:
        return
    _SESSION_TOUCH_CACHE[sid] = now_mono
    if len(_SESSION_TOUCH_CACHE) > 2000:
        _SESSION_TOUCH_CACHE.clear()

    db = SessionLocal()
    try:
        sess = db.get(DeviceSession, sid)
        if sess is not None and sess.revoked_at is None:
            sess.last_seen_at = datetime.now(timezone.utc).replace(tzinfo=None)
            if ip_address and not sess.ip_address:
                sess.ip_address = ip_address[:64]
            db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def should_record_api_event(method: str, path: str, status_code: int, user_id: int | None) -> bool:
    if method == "OPTIONS":
        return False
    for prefix in _SKIP_PREFIXES:
        if path.startswith(prefix):
            return False
    # Always capture 100% of API errors (4xx / 5xx)
    if status_code >= 400:
        return True
    # Only record feature usage for authenticated users (skip unauthenticated noise)
    if user_id is None:
        return False
    # Always record mutating actions (POST/PUT/PATCH/DELETE)
    if method != "GET":
        return True
    # Deduplicate polling GET hits per (user_id, feature_key) to once every 30s
    feature = classify_feature(path)
    key = (user_id, feature)
    now_mono = time.monotonic()
    prev = _GET_SAMPLE_CACHE.get(key)
    if prev is not None and (now_mono - prev) < _GET_SAMPLE_TTL_S:
        return False
    _GET_SAMPLE_CACHE[key] = now_mono
    if len(_GET_SAMPLE_CACHE) > 4000:
        _GET_SAMPLE_CACHE.clear()
    return True


def record_telemetry_event(
    *,
    event_kind: str,
    user_id: int | None = None,
    username: str | None = None,
    tenant_id: int | None = None,
    feature_key: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status_code: int | None = None,
    latency_ms: int | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    client_route: str | None = None,
    user_agent: str | None = None,
    ip_address: str | None = None,
    db=None,
) -> None:
    """Safely persist a redacted telemetry event without ever interrupting request handling."""
    own_session = db is None
    sess = SessionLocal() if own_session else db
    try:
        clean_err = redact_secrets(error_message)[:800] if error_message else None
        ev = PlatformTelemetryEvent(
            created_at=datetime.now(timezone.utc),
            event_kind=event_kind[:24],
            user_id=user_id,
            username=(username or None)[:64] if username else None,
            tenant_id=tenant_id,
            feature_key=(feature_key or classify_feature(path or ""))[:48],
            method=(method or None)[:12] if method else None,
            path=(path or None)[:256] if path else None,
            status_code=status_code,
            latency_ms=latency_ms,
            error_code=(error_code or None)[:64] if error_code else None,
            error_message=clean_err,
            client_route=(client_route or None)[:256] if client_route else None,
            user_agent=(user_agent or None)[:256] if user_agent else None,
            ip_address=(ip_address or None)[:64] if ip_address else None,
        )
        sess.add(ev)
        sess.commit()
    except Exception:
        sess.rollback()
    finally:
        if own_session:
            sess.close()
