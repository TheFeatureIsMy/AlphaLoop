"""Command Bus rows have no RLS policy, so the API must scope them itself."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.config import settings
from app.domain.command import CommandBusCommand
from app.domain.enums import CommandType
from app.models.tenant import Membership, Tenant
from app.models.user import User
from app.services.auth import create_access_token


def _seed_tenant(session, slug: str):
    tenant = Tenant(name=slug, slug=slug)
    session.add(tenant)
    session.flush()
    user = User(
        username=f"{slug}-user",
        email=f"{slug}@example.com",
        hashed_password="x",
        is_active=True,
        is_superuser=False,
    )
    session.add(user)
    session.flush()
    session.add(Membership(user_id=user.id, tenant_id=tenant.id, role="owner"))
    session.commit()
    token = create_access_token(
        {"sub": str(user.id), "tid": str(tenant.id), "role": "owner"}
    )
    return tenant, {"Authorization": f"Bearer {token}"}


def _command(tenant_id: int, *, command_type: str, key: str) -> CommandBusCommand:
    return CommandBusCommand(
        tenant_id=tenant_id,
        command_type=command_type,
        aggregate_type="agent_profile",
        payload={"agent_id": 1, "symbol": "BTC/USDT"},
        status="pending",
        idempotency_key=key,
        requested_by="test",
    )


def test_agent_task_queue_only_returns_the_callers_tenant(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    mine, headers = _seed_tenant(session, "tasks-mine")
    theirs, _ = _seed_tenant(session, "tasks-theirs")
    session.add(_command(mine.id, command_type=CommandType.RUN_AGENT_TASK.value, key="k-mine"))
    session.add(_command(theirs.id, command_type=CommandType.RUN_AGENT_TASK.value, key="k-theirs"))
    session.commit()

    resp = client.get("/api/agents/tasks", headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["total"] == 1


def test_agent_task_cancel_refuses_another_tenants_task(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    _mine, headers = _seed_tenant(session, "cancel-mine")
    theirs, _ = _seed_tenant(session, "cancel-theirs")
    other = _command(theirs.id, command_type=CommandType.RUN_AGENT_TASK.value, key="k-cancel")
    session.add(other)
    session.commit()

    resp = client.post(f"/api/agents/tasks/{other.id}/cancel", headers=headers)

    assert resp.status_code == 404, resp.text
    session.refresh(other)
    assert other.cancel_requested is False


def test_reconciliation_bus_only_returns_the_callers_commands(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    mine, headers = _seed_tenant(session, "bus-mine")
    theirs, _ = _seed_tenant(session, "bus-theirs")
    session.add(_command(mine.id, command_type=CommandType.START_BACKTEST.value, key="k-bus-mine"))
    session.add(_command(theirs.id, command_type=CommandType.START_BACKTEST.value, key="k-bus-theirs"))
    session.commit()

    resp = client.get("/api/reconciliation/bus", headers=headers)

    assert resp.status_code == 200, resp.text
    commands = resp.json()["recent_commands"]
    assert len(commands) == 1
    assert commands[0]["command_type"] == CommandType.START_BACKTEST.value


def test_dryrun_status_refuses_another_tenants_command(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    _mine, headers = _seed_tenant(session, "dryrun-mine")
    theirs, _ = _seed_tenant(session, "dryrun-theirs")
    other = _command(theirs.id, command_type=CommandType.START_DRYRUN.value, key="k-dryrun")
    session.add(other)
    session.commit()

    resp = client.get(f"/api/v2/dryrun/status/{other.id}", headers=headers)

    assert resp.status_code == 404, resp.text


def test_raw_command_bus_api_requires_platform_admin(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    mine, headers = _seed_tenant(session, "raw-bus")
    cmd = _command(mine.id, command_type=CommandType.START_BACKTEST.value, key="k-raw")
    session.add(cmd)
    session.commit()

    assert client.get(f"/api/v2/commands/{cmd.id}", headers=headers).status_code == 403
    assert client.post(f"/api/v2/commands/{cmd.id}/cancel", headers=headers).status_code == 403
    assert client.post(
        "/api/v2/commands",
        json={
            "command_type": CommandType.START_BACKTEST.value,
            "aggregate_type": "strategy_version",
            "payload": {"tenant_id": mine.id + 999},
            "idempotency_key": "k-raw-enqueue",
            "requested_by": "test",
        },
        headers=headers,
    ).status_code == 403
