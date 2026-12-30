"""Tests for P0 infrastructure hardening:
- WebSocket cross-process Redis Pub/Sub bridge & tenant isolation
- SQLAlchemy PostgreSQL connection pool hardening & should_init_db gate
- Worker process startup decoupling from app.main HTTP routers
- Atomic Redis Lua leader lease renewal & release
"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import settings
from app.database import _build_engine, should_init_db
from app.database.base import Base
from app.database.models_registry import register_all_models
from app.routers.websocket import WS_PUBSUB_CHANNEL, ConnectionManager
from app.runtime_loops import BackgroundLoops, _RELEASE_LEADER_LUA, _RENEW_LEADER_LUA


class TestWebSocketRedisBridge:
    def test_broadcast_publishes_to_redis_and_delivers_locally(self):
        mgr = ConnectionManager(redis_url="redis://fake-redis:6379/0")
        fake_pub = MagicMock()
        fake_pub.publish = AsyncMock()
        mgr._redis_pub = fake_pub

        ws = MagicMock()
        ws.accept = AsyncMock()
        ws.send_text = AsyncMock()

        async def _run():
            await mgr.connect(ws, tenant_id=7)
            await mgr.subscribe(ws, ["trades"])
            await mgr.broadcast("trades", {"symbol": "BTC/USDT", "pnl": 42.5}, tenant_id=7)

        asyncio.run(_run())

        ws.send_text.assert_awaited_once()
        fake_pub.publish.assert_awaited_once()
        pub_channel, pub_raw = fake_pub.publish.call_args.args
        assert pub_channel == WS_PUBSUB_CHANNEL
        envelope = json.loads(pub_raw)
        assert envelope["origin"] == mgr._instance_id
        assert envelope["channel"] == "trades"
        assert envelope["tenant_id"] == 7
        assert envelope["data"]["symbol"] == "BTC/USDT"

    def test_handle_pubsub_delivers_remote_respects_tenant_and_dedups_self(self):
        mgr = ConnectionManager(redis_url="")
        ws_t1 = MagicMock(accept=AsyncMock(), send_text=AsyncMock())
        ws_t2 = MagicMock(accept=AsyncMock(), send_text=AsyncMock())

        async def _run():
            await mgr.connect(ws_t1, tenant_id=1)
            await mgr.connect(ws_t2, tenant_id=2)
            await mgr.subscribe(ws_t1, ["alerts"])
            await mgr.subscribe(ws_t2, ["alerts"])

            # Remote worker message for tenant 1 -> delivered ONLY to tenant 1
            remote_msg = json.dumps({
                "origin": "worker-instance-xyz",
                "channel": "alerts",
                "data": {"level": "warning", "msg": "margin high"},
                "tenant_id": 1,
            })
            assert await mgr.handle_pubsub_payload(remote_msg) is True

            # Self-origin message -> ignored to prevent duplicate delivery
            self_msg = json.dumps({
                "origin": mgr._instance_id,
                "channel": "alerts",
                "data": {"level": "info"},
                "tenant_id": 1,
            })
            assert await mgr.handle_pubsub_payload(self_msg) is False

            # Malformed message -> safely ignored
            assert await mgr.handle_pubsub_payload("not-json{") is False

        asyncio.run(_run())

        ws_t1.send_text.assert_awaited_once()
        ws_t2.send_text.assert_not_awaited()
        delivered = json.loads(ws_t1.send_text.call_args.args[0])
        assert delivered == {"channel": "alerts", "data": {"level": "warning", "msg": "margin high"}}

    def test_bridge_noop_without_redis_url(self):
        mgr = ConnectionManager(redis_url="")

        async def _run():
            await mgr.start_redis_bridge()
            assert mgr._sub_task is None
            await mgr.stop_redis_bridge()

        asyncio.run(_run())


class TestDatabasePoolAndWorkerSlimming:
    def test_postgres_engine_enables_pool_pre_ping_and_bounds(self):
        eng = _build_engine("postgresql://alphaloop:alphaloop@127.0.0.1:5432/alphaloop")
        try:
            assert eng.pool._pre_ping is True
            assert eng.pool._recycle == settings.db_pool_recycle_s
            assert eng.pool.size() == settings.db_pool_size
            assert eng.pool._max_overflow == settings.db_max_overflow
        finally:
            eng.dispose()

    def test_should_init_db_matrix(self, monkeypatch):
        # SQLite always initializes even in production
        monkeypatch.setattr(settings, "database_url", "sqlite://")
        monkeypatch.setattr(settings, "app_env", "production")
        monkeypatch.setattr(settings, "run_migrations_on_start", False)
        assert should_init_db() is True

        # Production Postgres skips create_all when RUN_MIGRATIONS_ON_START=false
        monkeypatch.setattr(settings, "database_url", "postgresql://u:p@db:5432/alphaloop")
        assert should_init_db() is False

        # Production Postgres runs create_all if explicitly opted in
        monkeypatch.setattr(settings, "run_migrations_on_start", True)
        assert should_init_db() is True

        # Development Postgres runs create_all by default
        monkeypatch.setattr(settings, "app_env", "development")
        monkeypatch.setattr(settings, "run_migrations_on_start", False)
        assert should_init_db() is True

    def test_worker_main_imports_cleanly(self):
        import importlib

        mod = importlib.import_module("app.worker_main")
        assert callable(getattr(mod, "main", None))
        assert callable(getattr(mod, "_run", None))

    def test_worker_main_does_not_import_app_main(self):
        worker_file = Path(__file__).resolve().parents[1] / "app" / "worker_main.py"
        tree = ast.parse(worker_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "app.main", "worker_main must not import app.main"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "app.main", "worker_main must not import from app.main"

    def test_register_all_models_populates_core_tables(self):
        register_all_models()
        tables = set(Base.metadata.tables.keys())
        for expected in (
            "users",
            "tenants",
            "strategies_v2",
            "execution_ledger_events",
            "freqtrade_runs",
            "provider_configs",
        ):
            assert expected in tables


class TestAtomicRedisLeaderElection:
    def test_renew_and_release_use_atomic_lua_scripts(self, monkeypatch):
        monkeypatch.setattr(settings, "redis_url", "redis://fake:6379/0")
        loops = BackgroundLoops()
        fake_redis = MagicMock()
        fake_redis.set.return_value = False
        fake_redis.eval.return_value = 1
        loops._redis = fake_redis

        assert loops._acquire_or_renew_leader() is True
        fake_redis.eval.assert_called_once_with(
            _RENEW_LEADER_LUA, 1, "alphaloop:worker:singleton_leader", loops._instance_id, "60"
        )

        loops._is_leader = True
        fake_redis.eval.reset_mock()
        loops._release_leader()
        fake_redis.eval.assert_called_once_with(
            _RELEASE_LEADER_LUA, 1, "alphaloop:worker:singleton_leader", loops._instance_id
        )
