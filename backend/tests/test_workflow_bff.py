"""Daily workflow BFF — tenant scoping and honest unknown handling"""
import asyncio
from datetime import date

import pytest

from app.main import app as fastapi_app
from app.services.account_risk_firewall import AccountRiskState


class _StubStore:
    def __init__(self, preset: dict | None = None):
        self.preset = dict(preset or {})
        self.written: dict[str, dict] = {}

    async def _get(self, key):
        if key in self.preset:
            return self.preset[key]
        return self.written.get(key)

    async def _set(self, key, value, ttl=None):
        self.written[key] = value

    async def ping(self):
        return True


class _RecordingFirewall:
    def __init__(self):
        self.calls: list[tuple[str, int | None]] = []

    async def check(self, account_id, tenant_id=None):
        self.calls.append((account_id, tenant_id))
        return AccountRiskState(
            allowed=True, decision="allow", reason_code="account_risk_allowed"
        )


class _UnavailableFreqtrade:
    async def version(self):
        raise RuntimeError("freqtrade down")


class _BlockingFirewall:
    def __init__(self, reason_code: str):
        self.reason_code = reason_code

    async def check(self, account_id, tenant_id=None):
        return AccountRiskState(
            allowed=False, decision="reject_order", reason_code=self.reason_code
        )


class _UnverifiedFirewall:
    async def check(self, account_id, tenant_id=None):
        return AccountRiskState(
            allowed=True, decision="allow", reason_code="account_risk_unverified"
        )


class _HealthyFreqtrade:
    async def version(self):
        return {"version": "2026.1"}


def _aggregator(preset: dict | None = None):
    from app.services.bff.workflow_aggregator import WorkflowAggregator

    agg = WorkflowAggregator()
    agg._store = _StubStore(preset)
    agg._firewall = _RecordingFirewall()
    agg._ft = _UnavailableFreqtrade()
    return agg


def _step(data: dict, name: str) -> dict:
    return next(s for s in data["steps"] if s["step"] == name)


def test_firewall_is_read_with_the_requesting_tenant():
    agg = _aggregator()
    asyncio.run(agg.get_daily_workflow(tenant_id=7))

    assert agg._firewall.calls, "mission control and risk gate must read the firewall"
    assert {tenant_id for _, tenant_id in agg._firewall.calls} == {7}


def test_cached_payload_is_keyed_by_tenant():
    agg = _aggregator()
    asyncio.run(agg.get_daily_workflow(tenant_id=7))
    assert list(agg._store.written) == [
        f"alphaloop:workflow:daily:{date.today().isoformat()}:tenant:7"
    ]

    # A second tenant must not be served the first tenant's cached payload.
    agg._firewall = _RecordingFirewall()
    asyncio.run(agg.get_daily_workflow(tenant_id=8))
    assert {tenant_id for _, tenant_id in agg._firewall.calls} == {8}
    assert any(key.endswith(":tenant:8") for key in agg._store.written)


def test_unmeasured_signal_count_is_not_reported_as_zero():
    agg = _aggregator()
    step = _step(asyncio.run(agg.get_daily_workflow(tenant_id=7)), "opportunity")
    assert step["count"] is None
    assert step["status"] == "not_started"
    assert step["summary"] != "暂无新信号"

    agg = _aggregator({"alphaloop:workflow:signal_count": {"count": 3}})
    step = _step(asyncio.run(agg.get_daily_workflow(tenant_id=7)), "opportunity")
    assert step["count"] == 3
    assert step["status"] == "attention"


def test_unimplemented_step_states_why_it_is_empty():
    agg = _aggregator()
    step = _step(asyncio.run(agg.get_daily_workflow(tenant_id=7)), "mtf_defense")
    assert step["status"] == "not_started"
    assert step["summary"]


def test_blocking_summary_is_readable_and_reasons_stay_raw():
    agg = _aggregator()
    agg._firewall = _BlockingFirewall("account_equity_unavailable")
    gate = _step(asyncio.run(agg.get_daily_workflow(tenant_id=7)), "risk_gate")
    assert gate["blocking_reasons"] == ["account_equity_unavailable"]
    assert "账户权益未同步" in gate["summary"]
    assert "account_equity_unavailable" not in gate["summary"]

    # An unmapped code must never be guessed at.
    agg = _aggregator()
    agg._firewall = _BlockingFirewall("brand_new_code")
    gate = _step(asyncio.run(agg.get_daily_workflow(tenant_id=7)), "risk_gate")
    assert "brand_new_code" in gate["summary"]


def test_allowed_but_unverified_risk_is_never_reported_as_passed():
    agg = _aggregator()
    agg._firewall = _UnverifiedFirewall()
    agg._ft = _HealthyFreqtrade()
    data = asyncio.run(agg.get_daily_workflow(tenant_id=7))

    gate = _step(data, "risk_gate")
    assert gate["status"] == "attention"
    assert gate["risk_verified"] is False
    # Entries are allowed, so nothing blocks — but the gate did not verify anything either.
    assert gate["blocking_reasons"] == []
    assert "风控允许交易" not in gate["summary"]

    mission = _step(data, "mission_control")
    assert mission["status"] == "attention"
    assert mission["risk_verified"] is False
    assert "系统健康" not in mission["summary"]


def test_verified_risk_gate_passes():
    agg = _aggregator()
    agg._ft = _HealthyFreqtrade()
    data = asyncio.run(agg.get_daily_workflow(tenant_id=7))

    gate = _step(data, "risk_gate")
    assert gate["status"] == "passed"
    assert gate["risk_verified"] is True
    assert gate["summary"] == "风控允许交易"


def test_refresh_re_evaluates_instead_of_serving_the_cache():
    agg = _aggregator()
    asyncio.run(agg.get_daily_workflow(tenant_id=7))
    after_first = len(agg._firewall.calls)

    asyncio.run(agg.get_daily_workflow(tenant_id=7))
    assert len(agg._firewall.calls) == after_first, "a plain read may be served from cache"

    asyncio.run(agg.get_daily_workflow(tenant_id=7, force=True))
    assert len(agg._firewall.calls) > after_first, "refresh must re-read the firewall"


def _patch_aggregator(monkeypatch):
    from app.routers import workflow as workflow_router

    captured: dict = {}

    async def _fake(target_date=None, tenant_id=None, force=False):
        captured["tenant_id"] = tenant_id
        captured["force"] = force
        return {"workflow_id": "daily", "steps": []}

    monkeypatch.setattr(workflow_router._aggregator, "get_daily_workflow", _fake)
    return captured


def test_daily_workflow_endpoint_passes_tenant(client, monkeypatch):
    from app.security.deps import get_current_tenant_id

    captured = _patch_aggregator(monkeypatch)
    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "42"
    try:
        resp = client.get("/api/workflow/daily")
    finally:
        fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)

    assert resp.status_code == 200
    assert captured["tenant_id"] == 42


def test_refresh_endpoint_forces_re_evaluation(client, monkeypatch):
    from app.security.deps import get_current_tenant_id

    captured = _patch_aggregator(monkeypatch)
    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "42"
    try:
        client.get("/api/workflow/daily")
        assert captured["force"] is False
        client.post("/api/workflow/daily/refresh")
        assert captured["force"] is True
    finally:
        fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)


@pytest.mark.parametrize("method,path", [("get", "/api/workflow/daily"), ("post", "/api/workflow/daily/refresh")])
def test_daily_workflow_endpoint_without_tenant(method, path, client, monkeypatch):
    from app.security.deps import get_current_tenant_id

    captured = _patch_aggregator(monkeypatch)
    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: None
    try:
        resp = getattr(client, method)(path)
    finally:
        fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)

    assert resp.status_code == 200
    assert captured["tenant_id"] is None
