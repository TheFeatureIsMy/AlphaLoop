"""Orders and positions surfaces must never present an unreadable source as empty.

Before: an unavailable Freqtrade trade database rendered as `[]` with
`available: True`, positions were derived from open orders (so a pending sell order
rendered as a short position), and slippage was a hardcoded 0.0.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.config import settings
from app.domain.order import ExecutionOrder, ExecutionPosition
from app.models.tenant import Membership, Tenant
from app.models.user import User
from app.services.auth import create_access_token


class _StubFreqtradeDB:
    def __init__(self, status: dict, trades=None, open_trades=None):
        self._status = status
        self._trades = trades or []
        self._open_trades = open_trades or []

    def source_status(self):
        return self._status

    def get_trades(self, limit: int = 50):
        return list(self._trades)

    def get_open_trades(self):
        return list(self._open_trades)


_UNAVAILABLE = {
    "source": "unavailable",
    "simulated": False,
    "available": False,
    "detail": "Freqtrade trade database is unavailable or has no trades table.",
}
_AVAILABLE = {"source": "freqtrade_db", "simulated": False, "available": True, "detail": None}


def _seed_tenant(session):
    tenant = Tenant(name="orders-t", slug="orders-t")
    session.add(tenant)
    session.flush()
    user = User(
        username="ordersuser", email="ou@example.com", hashed_password="x",
        is_active=True, is_superuser=False,
    )
    session.add(user)
    session.flush()
    session.add(Membership(user_id=user.id, tenant_id=tenant.id, role="owner"))
    session.commit()
    token = create_access_token(
        {"sub": str(user.id), "tid": str(tenant.id), "role": "owner"}
    )
    return tenant, {"Authorization": f"Bearer {token}"}


def _order(tenant_id: int, **overrides) -> ExecutionOrder:
    fields = dict(
        latest_ledger_event_id=uuid.uuid4(),
        tenant_id=tenant_id,
        source_system="alphaloop",
        source_order_id="intent-1",
        exchange="binance",
        symbol="BTC/USDT",
        side="sell",
        order_type="market",
        amount=1.0,
        status="pending",
        opened_at=datetime.now(timezone.utc),
    )
    fields.update(overrides)
    return ExecutionOrder(**fields)


def _position(tenant_id: int, **overrides) -> ExecutionPosition:
    fields = dict(
        latest_ledger_event_id=uuid.uuid4(),
        tenant_id=tenant_id,
        exchange="binance",
        symbol="ETH/USDT",
        position_side="long",
        amount=2.0,
        entry_price=150.0,
        status="open",
        opened_at=datetime.now(timezone.utc),
    )
    fields.update(overrides)
    return ExecutionPosition(**fields)


# ── Unreadable source is not an empty one ───────────────────────────────────


def test_orders_returns_503_when_the_source_is_unavailable(client: TestClient, monkeypatch):
    monkeypatch.setattr("app.routers.orders.freqtrade_db", _StubFreqtradeDB(_UNAVAILABLE))

    resp = client.get("/api/orders")

    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["state"] == "data_source_unavailable"
    assert "freqtrade_db_unavailable" in detail["reason_codes"]


def test_positions_returns_503_when_the_source_is_unavailable(client: TestClient, monkeypatch):
    monkeypatch.setattr("app.routers.orders.freqtrade_db", _StubFreqtradeDB(_UNAVAILABLE))

    resp = client.get("/api/positions")

    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["state"] == "data_source_unavailable"
    assert "freqtrade_db_unavailable" in detail["reason_codes"]


def test_orders_flags_unmeasured_slippage(client: TestClient, monkeypatch):
    trade = {
        "id": 1,
        "symbol": "BTC/USDT",
        "side": "SELL",
        "order_type": "market",
        "quantity": 1.0,
        "price": 100.0,
        "filled_price": 101.0,
        "fee": 0.1,
        "slippage": 0,
        "timestamp": datetime.now(timezone.utc),
        "status": "filled",
        "profit": 5.0,
        "pnl_pct": 1.0,
        "strategy_id": 1,
    }
    monkeypatch.setattr(
        "app.routers.orders.freqtrade_db", _StubFreqtradeDB(_AVAILABLE, trades=[trade])
    )

    resp = client.get("/api/orders")

    assert resp.status_code == 200
    (row,) = resp.json()
    assert "slippage_unmeasured" in row["data_source"]["detail"]


def test_positions_flags_unmeasured_unrealized_pnl(client: TestClient, monkeypatch):
    open_trade = {
        "id": 1,
        "symbol": "BTC/USDT",
        "avg_price": 100.0,
        "quantity": 2.0,
        "stop_loss_price": 95.0,
        "side": "short",
        "status": "open",
        "opened_at": datetime.now(timezone.utc),
        "strategy_id": 1,
        "user_id": 1,
    }
    monkeypatch.setattr(
        "app.routers.orders.freqtrade_db",
        _StubFreqtradeDB(_AVAILABLE, open_trades=[open_trade]),
    )

    resp = client.get("/api/positions")

    assert resp.status_code == 200
    (row,) = resp.json()
    assert row["side"] == "short"
    assert "unrealized_pnl_unmeasured" in row["data_source"]["detail"]


# ── Tenant ledger ───────────────────────────────────────────────────────────


def test_tenant_positions_come_from_positions_not_from_open_orders(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    tenant, headers = _seed_tenant(session)
    session.add(_order(tenant.id, side="sell", status="pending"))
    session.add(_position(tenant.id))
    session.add(_position(tenant.id, symbol="SOL/USDT", status="closed"))
    session.commit()

    resp = client.get("/api/positions", headers=headers)

    assert resp.status_code == 200, resp.text
    rows = resp.json()
    # A pending sell order is not a short position, and a closed position is not open.
    assert [r["symbol"] for r in rows] == ["ETH/USDT"]
    assert rows[0]["side"] == "long"
    assert rows[0]["quantity"] == 2.0
    assert rows[0]["avg_price"] == 150.0
    assert rows[0]["data_source"]["source"] == "tenant_execution_positions"


def test_tenant_position_without_a_side_is_unknown_not_short(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    tenant, headers = _seed_tenant(session)
    session.add(_position(tenant.id, position_side=None))
    session.commit()

    resp = client.get("/api/positions", headers=headers)

    assert resp.status_code == 200, resp.text
    (row,) = resp.json()
    assert row["side"] == "unknown"
    assert "side_unmeasured" in row["data_source"]["detail"]


def test_tenant_position_flags_unmeasured_quantity_and_entry_price(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    tenant, headers = _seed_tenant(session)
    session.add(_position(tenant.id, amount=None, entry_price=None))
    session.commit()

    resp = client.get("/api/positions", headers=headers)

    assert resp.status_code == 200, resp.text
    (row,) = resp.json()
    detail = row["data_source"]["detail"]
    assert "quantity_unmeasured" in detail
    assert "entry_price_unmeasured" in detail
    assert "unrealized_pnl_unmeasured" in detail


def test_tenant_orders_flag_unmeasured_slippage_and_quantity(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    tenant, headers = _seed_tenant(session)
    session.add(_order(tenant.id, amount=None))
    session.commit()

    resp = client.get("/api/orders", headers=headers)

    assert resp.status_code == 200, resp.text
    (row,) = resp.json()
    assert row["quantity"] == 0.0
    detail = row["data_source"]["detail"]
    assert "slippage_unmeasured" in detail
    assert "quantity_unmeasured" in detail


def test_tenant_orders_only_return_their_own_rows(
    client: TestClient, session, monkeypatch
):
    monkeypatch.setattr(settings, "auth_required", True)
    tenant, headers = _seed_tenant(session)
    other = Tenant(name="orders-other", slug="orders-other")
    session.add(other)
    session.flush()
    session.add(_order(tenant.id, source_order_id="mine"))
    session.add(_order(other.id, source_order_id="theirs"))
    session.commit()

    resp = client.get("/api/orders", headers=headers)

    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) == 1
    assert rows[0]["data_source"]["source"] == "tenant_execution_orders"
