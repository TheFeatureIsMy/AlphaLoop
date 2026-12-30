"""Worker-only process: runs background loops without serving HTTP."""
from __future__ import annotations

import asyncio
import logging
import signal

from app.config import settings
from app.logging import setup_logging
from app.runtime_loops import BackgroundLoops
from app.security.secret_redactor import install_log_secret_redaction


async def _run() -> None:
    install_log_secret_redaction()
    setup_logging(level=settings.log_level, fmt=settings.log_format)
    logger = logging.getLogger("app.worker")
    problems = settings.security_problems()
    if problems and settings.is_production:
        raise RuntimeError("Unsafe security configuration: " + "; ".join(problems))

    from app.services.system_trust import ensure_system_trust

    ensure_system_trust()

    # Register ORM models directly without importing app.main (avoids loading
    # 60+ HTTP routers and FastAPI middleware into the memory-bounded worker).
    from app.database import init_db, should_init_db
    from app.database.models_registry import register_all_models

    register_all_models()
    if should_init_db():
        init_db()

    from app.services.workshop_preset_seed import sync_workshop_presets_on_startup

    sync_workshop_presets_on_startup()

    from app.services.account_risk_firewall import AccountRiskFirewall

    AccountRiskFirewall.load_persisted_block()
    from app.services.providers.categories import register_all

    register_all()
    from app.services.providers.key_migration import reencrypt_legacy_provider_credentials

    reencrypt_legacy_provider_credentials()
    loops = BackgroundLoops()
    await loops.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    logger.info("worker loops started")
    try:
        await stop.wait()
    finally:
        await loops.stop()
        from app.routers.websocket import manager as ws_manager

        await ws_manager.stop_redis_bridge()
        logger.info("worker loops stopped")


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
