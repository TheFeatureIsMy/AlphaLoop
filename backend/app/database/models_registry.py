"""Central registry for all SQLAlchemy ORM models.

Shared by the API server and the standalone worker process so ``worker_main``
does not need to import ``app.main`` (and all HTTP routers) just to register
ORM metadata.
"""
from __future__ import annotations


def register_all_models() -> None:
    """Import every ORM model module so ``Base.metadata`` is complete."""
    import app.models.user  # noqa: F401
    import app.models.tenant  # noqa: F401
    import app.models.strategy  # noqa: F401
    import app.models.agent_signal  # noqa: F401
    import app.models.ai  # noqa: F401
    import app.models.ai_provider  # noqa: F401
    import app.models.research  # noqa: F401
    import app.models.research_v2  # noqa: F401
    import app.models.research_extensions  # noqa: F401
    import app.models.dryrun  # noqa: F401
    import app.models.provider_config  # noqa: F401
    import app.models.scanner  # noqa: F401
    import app.models.system_settings  # noqa: F401
    import app.models.telemetry  # noqa: F401
    import app.models.v3_execution  # noqa: F401

    import app.domain.activity_log  # noqa: F401
    import app.domain.archive  # noqa: F401
    import app.domain.circuit_breaker  # noqa: F401
    import app.domain.command  # noqa: F401
    import app.domain.execution  # noqa: F401
    import app.domain.feature  # noqa: F401
    import app.domain.growth  # noqa: F401
    import app.domain.inference  # noqa: F401
    import app.domain.ledger  # noqa: F401
    import app.domain.live_readiness  # noqa: F401
    import app.domain.manipulation  # noqa: F401
    import app.domain.mcp  # noqa: F401
    import app.domain.mtf_guard  # noqa: F401
    import app.domain.order  # noqa: F401
    import app.domain.outbox  # noqa: F401
    import app.domain.paper_signal  # noqa: F401
    import app.domain.provider  # noqa: F401
    import app.domain.reconciliation  # noqa: F401
    import app.domain.risk  # noqa: F401
    import app.domain.runtime  # noqa: F401
    import app.domain.shadow_strategy  # noqa: F401
    import app.domain.signal  # noqa: F401
    import app.domain.snapshot  # noqa: F401
    import app.domain.stop_protection  # noqa: F401
    import app.domain.strategy  # noqa: F401
    import app.domain.strategy_group  # noqa: F401
    import app.domain.trade_intent  # noqa: F401
    import app.domain.volatility_lock  # noqa: F401
    import app.domain.workflow  # noqa: F401
