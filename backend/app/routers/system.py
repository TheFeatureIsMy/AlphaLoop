import logging
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.security.deps import get_current_tenant_id, get_optional_user, parse_tenant_int
from app.services.freqtrade_client import freqtrade_client
from app.schemas.api import SystemStatusResponse

router = APIRouter(prefix="/api/system", tags=["system"])
logger = logging.getLogger(__name__)


def _execution_counts() -> tuple[int, int]:
    """Return (active_strategy_runs, open_orders) from the database."""
    from sqlalchemy import func, select

    from app.database import SessionLocal
    from app.domain.execution import StrategyRun
    from app.domain.order import ExecutionOrder

    db = SessionLocal()
    try:
        active = db.scalar(
            select(func.count()).select_from(StrategyRun).where(
                StrategyRun.status.in_(["running", "starting"])
            )
        ) or 0
        open_orders = db.scalar(
            select(func.count()).select_from(ExecutionOrder).where(
                ExecutionOrder.status == "open"
            )
        ) or 0
        return int(active), int(open_orders)
    except Exception:
        logger.exception("failed to read execution counts")
        return 0, 0
    finally:
        db.close()


@router.get("/status", response_model=SystemStatusResponse)
async def get_system_status():
    try:
        ft_status = await freqtrade_client.get_status()
        api_ok = freqtrade_client.is_success(ft_status)
        open_pos = len(ft_status) if isinstance(ft_status, list) else 0
        detail = None if api_ok else str(ft_status.get("error") if isinstance(ft_status, dict) else "Unknown Freqtrade error")
    except Exception as exc:
        api_ok = False
        open_pos = 0
        detail = str(exc)

    active_strategies, pending_orders = _execution_counts()
    return SystemStatusResponse(
        uptime="unknown" if not api_ok else "connected",
        active_strategies=active_strategies,
        open_positions=open_pos,
        pending_orders=pending_orders,
        last_data_update=datetime.now(timezone.utc),
        api_status="connected" if api_ok else "disconnected",
        data_source={
            "source": "freqtrade" if api_ok else "unavailable",
            "simulated": False,
            "available": api_ok,
            "detail": detail,
        },
    )


@router.get("/command-queue")
def get_command_queue(
    scope: str = Query(default="tenant", pattern="^(tenant|platform)$"),
    tenant_raw: str | None = Depends(get_current_tenant_id),
    user: User | None = Depends(get_optional_user),
):
    """Command Bus queue depth, tenant-scoped unless a superuser asks for platform."""
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.database import SessionLocal
    from app.domain.command import CommandBusCommand

    try:
        tenant_id = int(tenant_raw) if tenant_raw is not None else None
    except (TypeError, ValueError):
        tenant_id = None
    platform = scope == "platform" and user is not None and user.is_superuser
    queue_scope = "platform" if platform else "tenant"
    filters = []
    if not platform and tenant_id is not None:
        filters.append(CommandBusCommand.tenant_id == tenant_id)

    db = SessionLocal()
    try:
        count_query = select(CommandBusCommand.status, func.count()).group_by(
            CommandBusCommand.status
        )
        if filters:
            count_query = count_query.where(*filters)
        rows = db.execute(count_query).all()
        counts = {status: int(count) for status, count in rows}
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        oldest_query = select(func.min(CommandBusCommand.created_at)).where(
            CommandBusCommand.status.in_(["pending", "retry_waiting"])
        )
        if filters:
            oldest_query = oldest_query.where(*filters)
        oldest = db.scalar(oldest_query)
        if oldest is not None and oldest.tzinfo is not None:
            oldest = oldest.astimezone(timezone.utc).replace(tzinfo=None)
        stuck_query = select(func.count()).select_from(CommandBusCommand).where(
            CommandBusCommand.status == "running",
            CommandBusCommand.locked_at.isnot(None),
            CommandBusCommand.locked_at < now - timedelta(minutes=10),
        )
        if filters:
            stuck_query = stuck_query.where(*filters)
        stuck = db.scalar(stuck_query) or 0
        return {
            "scope": queue_scope,
            "tenant_id": tenant_id,
            "counts": counts,
            "oldest_pending_at": oldest.isoformat() if oldest else None,
            "oldest_pending_age_s": int((now - oldest).total_seconds()) if oldest else None,
            "running": counts.get("running", 0),
            "stuck_running": int(stuck),
            "state": "degraded" if stuck else "healthy",
            "reason_codes": ["stuck_commands"] if stuck else [],
        }
    except Exception:
        logger.exception("failed to read command queue stats")
        return {
            "scope": queue_scope,
            "tenant_id": tenant_id,
            "counts": {},
            "oldest_pending_at": None,
            "oldest_pending_age_s": None,
            "running": 0,
            "stuck_running": 0,
            "state": "data_source_unavailable",
            "reason_codes": ["data_source_unavailable"],
        }
    finally:
        db.close()


@router.get("/dependencies")
def get_dependencies():
    from app.services.dependency_checker import check_all_dependencies

    return check_all_dependencies()


@router.get("/fast-track-health")
def get_fast_track_health():
    """Fast-track latency / data-freshness health for the Structure page."""
    import time

    latency_ms = 0
    redis_ok = False
    try:
        import redis
        from app.config import settings

        r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        t0 = time.perf_counter()
        r.ping()
        latency_ms = int((time.perf_counter() - t0) * 1000)
        redis_ok = True
    except Exception:
        redis_ok = False

    return {
        "latency_ms": latency_ms,
        "data_age_seconds": 0.0,
        "redis_ok": redis_ok,
        "verdict_trustworthy": redis_ok,
    }


# ── Unified Service Status ───────────────────────────────────────────


def _check_redis() -> dict:
    try:
        import redis
        from app.config import settings
        r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        r.ping()
        info = r.info()
        return {
            "status": "connected",
            "version": info.get("redis_version", "unknown"),
            "used_memory_mb": round(info.get("used_memory", 0) / 1024 / 1024, 1),
            "connected_clients": info.get("connected_clients", 0),
        }
    except Exception as e:
        return {"status": "disconnected", "error": str(e)}


def _check_database() -> dict:
    try:
        from app.database import check_db
        ok = check_db()
        return {"status": "connected" if ok else "disconnected"}
    except Exception as e:
        return {"status": "disconnected", "error": str(e)}


async def _check_freqtrade() -> dict:
    try:
        ft_status = await freqtrade_client.get_status()
        ok = freqtrade_client.is_success(ft_status)
        open_pos = len(ft_status) if isinstance(ft_status, list) else 0
        return {"status": "connected" if ok else "disconnected", "open_positions": open_pos}
    except Exception as e:
        return {"status": "disconnected", "error": str(e)}


@router.get("/services")
async def get_service_status(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Unified V3 service health overview reflecting real core infra & tenant-configured providers."""
    from app.services.execution_drivers import NautilusSidecarDriver
    from app.services.providers.config_service import ProviderConfigService

    tenant_id = parse_tenant_int(tenant_raw)
    cfg_svc = ProviderConfigService()

    # Aggregate real configured providers for this tenant (replaces legacy env-var spam)
    llm_rows = cfg_svc.list(db, category="llm", enabled_only=True, tenant_id=tenant_id)
    configured_llms = [
        r for r in llm_rows
        if r.credential_status == "configured" or r.status in ("active", "healthy")
    ]
    healthy_llms = [r for r in configured_llms if r.status in ("active", "healthy", "unknown", None)]
    if healthy_llms:
        names = "、".join(r.provider_name for r in healthy_llms[:3])
        llm_status = {
            "status": "connected",
            "tier": "core",
            "detail": f"已联机 {len(healthy_llms)} 个模型通道（{names}）",
        }
    elif configured_llms:
        names = "、".join(r.provider_name for r in configured_llms[:3])
        llm_status = {
            "status": "degraded",
            "tier": "core",
            "detail": f"模型通道探针异常（{names}），请检查 API Key 或余额",
        }
    else:
        llm_status = {
            "status": "standby",
            "tier": "optional",
            "detail": "尚未绑定大模型（前往「设置 → 接入配置」绑定）",
        }

    broker_rows = cfg_svc.list(db, category="cex", enabled_only=True, tenant_id=tenant_id)
    configured_brokers = [
        r for r in broker_rows
        if r.provider_name in ("okx", "alpaca", "futu", "longport", "qmt_bridge")
        and (r.credential_status == "configured" or r.provider_name in ("futu", "qmt_bridge"))
    ]
    if configured_brokers:
        b_names = "、".join(r.provider_name.upper() for r in configured_brokers[:4])
        broker_status = {
            "status": "connected",
            "tier": "core",
            "detail": f"直连已就绪（{b_names}）+ Paper 统一模拟账本",
        }
    else:
        broker_status = {
            "status": "connected",
            "tier": "core",
            "detail": "Paper 统一模拟账本就绪（可按需绑定 OKX / Alpaca / 富途）",
        }

    notif_rows = cfg_svc.list(db, category="notification", enabled_only=True, tenant_id=tenant_id)
    configured_notifs = [
        r for r in notif_rows
        if r.credential_status == "configured" or bool((r.config or {}).get("webhook_url"))
    ]
    if configured_notifs:
        n_names = "、".join(r.provider_name for r in configured_notifs[:4])
        notif_status = {
            "status": "connected",
            "tier": "optional",
            "detail": f"已接入 {len(configured_notifs)} 个推送通道（{n_names}）",
        }
    else:
        notif_status = {
            "status": "standby",
            "tier": "optional",
            "detail": "当前使用站内信（可选配钉钉 / 企微 / WxPusher / Telegram）",
        }

    nautilus_health = await NautilusSidecarDriver().health(tenant_id=tenant_id)
    nautilus_status = {
        "status": "connected" if nautilus_health.get("healthy") else (
            "disconnected" if nautilus_health.get("configured") else "standby"
        ),
        "tier": "optional",
        "detail": str(nautilus_health.get("detail") or "可选专业事件驱动实盘容器引擎（按需挂载）"),
    }

    db_res = _check_database()
    db_res["tier"] = "core"
    redis_res = _check_redis()
    redis_res["tier"] = "core"

    worker_hb: dict[str, Any] = {}
    try:
        from app.services.market_data_bus import market_data_bus

        loops_hb = market_data_bus._read_cache("alphaloop:worker:loops_heartbeat")
        dsl_hb = market_data_bus._read_cache("alphaloop:worker:dsl_runner_heartbeat")
        if isinstance(loops_hb, dict):
            worker_hb["loops"] = loops_hb
        if isinstance(dsl_hb, dict):
            worker_hb["dsl_runner"] = dsl_hb
    except Exception:
        pass

    services = {
        "backend": {
            "status": "connected",
            "tier": "core",
            "detail": "FastAPI 多租户控制面与风控网关运行中",
        },
        "database": db_res,
        "redis": redis_res,
        "execution_engine": {
            "status": "connected",
            "tier": "core",
            "detail": "AlphaLoop Native OMS（LiveDSLRunner + 交易所原生 Bracket 止盈止损）",
            **({"worker_heartbeat": worker_hb} if worker_hb else {}),
        },
        "broker_channels": broker_status,
        "llm_gateway": llm_status,
        "notification_channels": notif_status,
        "nautilus_sidecar": nautilus_status,
    }

    core_services = [v for v in services.values() if v.get("tier") == "core"]
    all_core_ok = all(
        v.get("status") in ("connected", "configured", "ok", "available")
        for v in core_services
    )
    any_core_error = any(
        v.get("status") in ("disconnected", "error", "degraded")
        for v in core_services
    )

    return {
        "state": "healthy" if all_core_ok else ("degraded" if any_core_error else "warning"),
        "services": services,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


_PROCESS_STARTED_AT = datetime.now(timezone.utc)


def _extract_image_tag(image_ref: str | None) -> str:
    if not image_ref:
        return "local"
    if ":" in image_ref:
        return image_ref.rsplit(":", 1)[-1]
    return image_ref


@router.get("/release-status")
def get_release_status():
    """Return running backend release metadata plus live/last deploy progress from deploy-release.sh."""
    import json
    from pathlib import Path

    now = datetime.now(timezone.utc)
    uptime_s = max(0, int((now - _PROCESS_STARTED_AT).total_seconds()))
    env_image = os.environ.get("APP_RELEASE_IMAGE") or "local"
    status_path = Path(
        os.environ.get("RELEASE_STATUS_FILE") or "/var/lib/alphaloop/deploy/release-status.json"
    )

    deploy_doc: dict | None = None
    if status_path.is_file():
        try:
            parsed = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                deploy_doc = parsed
        except Exception:
            deploy_doc = None

    active_image = (deploy_doc or {}).get("active_image") or env_image
    history = (deploy_doc or {}).get("history") if isinstance((deploy_doc or {}).get("history"), list) else []

    return {
        "app_version": "2.5.0",
        "backend_image": active_image,
        "backend_tag": _extract_image_tag(active_image),
        "started_at": _PROCESS_STARTED_AT.isoformat(),
        "uptime_seconds": uptime_s,
        "state": (deploy_doc or {}).get("state", "healthy"),
        "phase": (deploy_doc or {}).get("phase", "running"),
        "progress_pct": int((deploy_doc or {}).get("progress_pct", 100)),
        "message": (deploy_doc or {}).get("message", "当前服务运行正常"),
        "target_image": (deploy_doc or {}).get("target_image") or active_image,
        "previous_image": (deploy_doc or {}).get("previous_image"),
        "deploy_started_at": (deploy_doc or {}).get("started_at"),
        "deploy_updated_at": (deploy_doc or {}).get("updated_at"),
        "deploy_finished_at": (deploy_doc or {}).get("finished_at"),
        "history": history[:8],
        "checked_at": now.isoformat(),
    }
