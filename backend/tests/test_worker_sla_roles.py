"""Tests for Worker SLA tier split & per-role Redis leader election."""
from __future__ import annotations

from unittest.mock import MagicMock

from app.config import settings
from app.runtime_loops import (
    BackgroundLoops,
    leader_key_for_role,
    resolve_worker_role,
)


def test_resolve_worker_role_defaults_unknown_to_all():
    assert resolve_worker_role("all") == "all"
    assert resolve_worker_role("REALTIME") == "realtime"
    assert resolve_worker_role("background") == "background"
    assert resolve_worker_role("exec") == "exec"
    assert resolve_worker_role("data") == "data"
    assert resolve_worker_role("compute") == "compute"
    assert resolve_worker_role("invalid-role") == "all"


def test_split_roles_use_distinct_redis_leader_keys(monkeypatch):
    monkeypatch.setattr(settings, "redis_url", "redis://fake:6379/0")
    assert leader_key_for_role("all") == "alphaloop:worker:singleton_leader"
    assert leader_key_for_role("realtime") == "alphaloop:worker:singleton_leader:realtime"
    assert leader_key_for_role("background") == "alphaloop:worker:singleton_leader:background"
    assert leader_key_for_role("exec") != leader_key_for_role("data")
    assert leader_key_for_role("data") != leader_key_for_role("compute")

    # Simulate a shared Redis dict where realtime and background workers
    # acquire independent leases simultaneously without blocking each other.
    store: dict[str, str] = {}

    def _make_fake_redis():
        r = MagicMock()
        r.set.side_effect = lambda k, v, nx=False, ex=None: (
            (store.__setitem__(k, v) or True) if (not nx or k not in store) else False
        )
        r.get.side_effect = lambda k: store.get(k)
        r.delete.side_effect = lambda k: store.pop(k, None)
        return r

    rt = BackgroundLoops(role="realtime")
    bg = BackgroundLoops(role="background")
    rt._redis = _make_fake_redis()
    bg._redis = _make_fake_redis()

    assert rt._acquire_or_renew_leader() is True
    assert bg._acquire_or_renew_leader() is True
    assert set(store.keys()) == {
        "alphaloop:worker:singleton_leader:realtime",
        "alphaloop:worker:singleton_leader:background",
    }
