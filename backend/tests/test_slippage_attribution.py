"""Tenant isolation and value validation for `/attribution/slippage`.

Before: `slippage_attribution` had no tenant column, so `GET /attribution/slippage`
returned the platform's last 100 execution-quality rows to any caller, and a
non-positive or non-finite price was stored as a fabricated 0% slippage.
"""
from __future__ import annotations

import pytest


def _seed(session, *, tenant_id, trade_id, signal_price=100.0, filled_price=100.1):
    from app.models.strategy import SlippageAttribution

    row = SlippageAttribution(
        tenant_id=tenant_id,
        trade_id=trade_id,
        signal_price=signal_price,
        filled_price=filled_price,
        execution_slippage=filled_price - signal_price,
        spread_cost=0.0,
        market_impact=0.0,
        latency_cost=0.0,
        slippage_pct=(filled_price - signal_price) / signal_price * 100,
        diagnosis="seeded",
    )
    session.add(row)
    session.commit()
    return row


@pytest.fixture
def as_tenant():
    from app.main import app as fastapi_app
    from app.security.deps import get_current_tenant_id

    def _apply(tenant_id: str | None):
        fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: tenant_id

    yield _apply
    fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)


def test_tenant_cannot_read_another_tenants_slippage(client, session, as_tenant):
    _seed(session, tenant_id=1, trade_id=11)
    _seed(session, tenant_id=2, trade_id=22)

    as_tenant("1")
    listed = client.get("/attribution/slippage").json()
    assert [row["trade_id"] for row in listed] == [11]


def test_tenantless_caller_sees_only_legacy_rows(client, session, as_tenant):
    _seed(session, tenant_id=3, trade_id=33)
    _seed(session, tenant_id=None, trade_id=44)

    as_tenant(None)
    listed = client.get("/attribution/slippage").json()
    assert [row["trade_id"] for row in listed] == [44]


def test_created_slippage_is_stamped_with_callers_tenant(client, session, as_tenant):
    from app.models.strategy import SlippageAttribution

    as_tenant("5")
    resp = client.post(
        "/attribution/slippage",
        json={"trade_id": 9, "signal_price": 100.0, "filled_price": 100.25},
    )
    assert resp.status_code == 201, resp.text
    # The response shape is unchanged: no tenant id is published to the client.
    assert "tenant_id" not in resp.json()

    row = session.query(SlippageAttribution).filter(SlippageAttribution.trade_id == 9).one()
    assert row.tenant_id == 5


@pytest.mark.parametrize(
    "payload",
    [
        {"trade_id": 1, "signal_price": 0.0, "filled_price": 100.0},
        {"trade_id": 1, "signal_price": -1.0, "filled_price": 100.0},
        {"trade_id": 1, "signal_price": 100.0, "filled_price": 0.0},
    ],
)
def test_undefined_prices_are_rejected(client, payload):
    """A percentage of a non-positive price is undefined; it must not be stored
    as a 0% slippage."""
    resp = client.post("/attribution/slippage", json=payload)
    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_prices_never_reach_the_table(client, session, literal):
    """A NaN or infinite price poisons every derived number in the row.

    Sent as a raw body because `httpx` refuses to encode non-finite floats, while
    the server's JSON parser accepts the literals a hand-written client can send.
    """
    from app.models.strategy import SlippageAttribution

    body = '{"trade_id": 1, "signal_price": %s, "filled_price": 100.0}' % literal
    resp = client.post(
        "/attribution/slippage", content=body, headers={"content-type": "application/json"}
    )
    assert resp.status_code == 422, resp.text
    assert session.query(SlippageAttribution).filter(SlippageAttribution.trade_id == 1).count() == 0


def test_stored_slippage_is_exact_not_rounded(client):
    resp = client.post(
        "/attribution/slippage",
        json={"trade_id": 2, "signal_price": 50000.50, "filled_price": 50000.51},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["execution_slippage"] == 0.01


def test_fine_tick_slippage_is_not_stored_as_zero(client):
    resp = client.post(
        "/attribution/slippage",
        json={"trade_id": 3, "signal_price": 0.000001234, "filled_price": 0.000001235},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["execution_slippage"] != 0
    assert body["slippage_pct"] != 0
