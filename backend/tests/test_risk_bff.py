"""Tests for Risk BFF routes -- block/unblock, rules, circuit-breaker resolve"""
import pytest
from fastapi.testclient import TestClient
from app.main import app as fastapi_app


def test_block_new_entries_real(client, session):
    from app.models.system_settings import SystemSetting
    from app.services.account_risk_firewall import AccountRiskFirewall

    try:
        resp = client.post("/api/risk/block-new-entries", json={"reason": "manual"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "blocked"
        assert any(l["lock"] == "manual_block" for l in body["active_locks"])

        row = (
            session.query(SystemSetting)
            .filter_by(key=AccountRiskFirewall.MANUAL_BLOCK_KEY)
            .first()
        )
        assert row is not None
        assert row.value["active"] is True
    finally:
        client.post("/api/risk/unblock")


def test_unblock_real(client):
    client.post("/api/risk/block-new-entries", json={"reason": "manual"})
    resp = client.post("/api/risk/unblock")
    assert resp.status_code == 200
    assert resp.json()["status"] == "unblocked"
    assert resp.json()["active_locks"] == []


def test_get_risk_rules():
    client = TestClient(fastapi_app, raise_server_exceptions=False)
    resp = client.get("/api/risk/rules")
    assert resp.status_code == 200
    body = resp.json()
    assert "daily_loss_limit" in body
    assert "kill_switch" in body
    assert "active" in body["kill_switch"]


def test_put_rules_recomputes_policy_hash(client, session):
    import json

    from app.domain.risk import RiskPolicyVersion
    from app.utils import hash_string

    resp = client.put("/api/risk/rules", json={"daily_loss_limit": 3.5})
    assert resp.status_code == 200

    session.expire_all()
    row = (
        session.query(RiskPolicyVersion)
        .order_by(RiskPolicyVersion.created_at.desc())
        .first()
    )
    assert row is not None
    assert row.policy_hash == hash_string(json.dumps(row.policy_json, sort_keys=True))


def test_resolve_circuit_breaker(monkeypatch):
    client = TestClient(fastapi_app, raise_server_exceptions=False)

    class FakeRepo:
        def get(self, event_id):
            class E:
                event_type = "daily_loss_lock"
                resolved = False
            return E()

        def mark_resolved(self, event_id):
            pass

    monkeypatch.setattr(
        "app.services.circuit_breaker_repository.CircuitBreakerRepository",
        lambda *a, **k: FakeRepo(),
    )
    resp = client.post("/api/risk/circuit-breakers/evt-1/resolve")
    assert resp.status_code == 200
    assert resp.json()["resolved_event_id"] == "evt-1"


def test_resolve_kill_switch_rejected(monkeypatch):
    client = TestClient(fastapi_app, raise_server_exceptions=False)

    class FakeRepo:
        def get(self, event_id):
            class E:
                event_type = "kill_switch"
                resolved = False
            return E()

    monkeypatch.setattr(
        "app.services.circuit_breaker_repository.CircuitBreakerRepository",
        lambda *a, **k: FakeRepo(),
    )
    resp = client.post("/api/risk/circuit-breakers/evt-2/resolve")
    assert resp.status_code == 409


# ── C2: guard gauges must be driven by loss consumed, never |PnL| ──────────
#
# The firewall's limits are fractions of account equity, so state is seeded
# with an absolute equity and absolute realized PnL in account currency.

EQUITY = 10_000.0


def _seed_state(account_id: str, tenant_id=None, **state):
    """Publish *state* into the process-wide runtime risk store."""
    import asyncio

    from app.services.account_risk_firewall import AccountRiskFirewall

    payload = {
        "daily_pnl": 0.0,
        "weekly_pnl": 0.0,
        "consecutive_losses": 0,
        "equity": EQUITY,
        "kill_switch": False,
    }
    payload.update(state)
    firewall = AccountRiskFirewall()
    asyncio.run(firewall.publish_realized_state(
        account_id,
        daily_pnl=payload["daily_pnl"],
        weekly_pnl=payload["weekly_pnl"],
        consecutive_losses=payload["consecutive_losses"],
        equity=payload["equity"],
        tenant_id=tenant_id,
    ))
    if payload["kill_switch"]:
        asyncio.run(firewall.activate_kill_switch(account_id, tenant_id=tenant_id))


def _aggregator_with_state(account_id: str, tenant_id=None, **state):
    """Build a RiskAggregator whose runtime risk state already holds *state*."""
    from app.services.account_risk_firewall import AccountRiskFirewall
    from app.services.bff.risk_aggregator import RiskAggregator

    AccountRiskFirewall.reset_shared_store()
    _seed_state(account_id, tenant_id=tenant_id, **state)
    return RiskAggregator()


def _guard(data: dict, key: str) -> dict:
    return next(g for g in data["guards"] if g["key"] == key)


def test_profitable_day_reports_zero_loss_consumed():
    """A winning day must not look like an exhausted loss budget.

    Before: `abs(risk_state.daily_pnl)` was used as consumed budget, so a +4%
    day against the default 5% daily limit rendered as 80% consumed / 20%
    remaining / status "warning".
    """
    import asyncio

    # +400 / +900 on a 10k account = a profitable day and week.
    agg = _aggregator_with_state("default", daily_pnl=400.0, weekly_pnl=900.0)
    data = asyncio.run(agg.overview())

    daily = _guard(data, "daily_loss")
    assert daily["current_value"] == 0.0
    assert daily["remaining_pct"] == 1.0
    assert daily["status"] == "healthy"

    weekly = _guard(data, "weekly_loss")
    assert weekly["current_value"] == 0.0
    assert weekly["remaining_pct"] == 1.0
    assert weekly["status"] == "healthy"


def test_losing_day_consumes_budget_as_positive_loss():
    """A -2.5% day against a 5% limit consumes exactly half the budget."""
    import asyncio

    # -250 on a 10k account = 2.5% of equity consumed.
    agg = _aggregator_with_state("default", daily_pnl=-250.0)
    data = asyncio.run(agg.overview())

    daily = _guard(data, "daily_loss")
    assert daily["current_value"] == 0.025
    assert abs(daily["remaining_pct"] - 0.5) < 1e-6
    assert daily["status"] == "healthy"


def test_loss_beyond_limit_reports_zero_remaining():
    import asyncio

    # -800 on a 10k account = 8% >= the 5% default daily limit.
    agg = _aggregator_with_state("default", daily_pnl=-800.0)
    data = asyncio.run(agg.overview())

    daily = _guard(data, "daily_loss")
    assert daily["remaining_pct"] == 0.0
    assert daily["status"] == "warning"
    assert data["state"] == "reject_order"
    assert "daily_loss_limit_reached" in data["reason_codes"]


# ── C4: displayed guard limits must equal the limits actually enforced ──────


def _seed_tenant_policy(session, tenant_id: int, policy_json: dict):
    from app.domain.risk import RiskPolicy, RiskPolicyVersion

    policy = RiskPolicy(
        name=f"policy-{tenant_id}", policy_type="global", status="active", tenant_id=tenant_id
    )
    session.add(policy)
    session.flush()
    session.add(
        RiskPolicyVersion(
            risk_policy_id=policy.id,
            version_no=1,
            status="active",
            policy_json=policy_json,
            policy_hash="seed",
            created_by="pytest",
            tenant_id=tenant_id,
        )
    )
    session.commit()


def test_guard_limits_come_from_tenant_rules_not_dsl_defaults(session):
    """Before: guards always showed the DSL defaults 3% / 8% / 4 while
    `GET /api/risk/rules` (and the firewall now) used the tenant's 5% / 10% / 3."""
    import asyncio

    _seed_tenant_policy(
        session,
        7,
        {
            "max_daily_loss_pct": 0.05,
            "max_weekly_loss_pct": 0.10,
            "max_consecutive_losses": 3,
        },
    )
    agg = _aggregator_with_state("tenant:7")
    data = asyncio.run(agg.overview(account_id="tenant:7", db=session, tenant_id=7))

    assert _guard(data, "daily_loss")["limit_value"] == 0.05
    assert _guard(data, "weekly_loss")["limit_value"] == 0.10
    assert _guard(data, "consecutive_loss")["limit_value"] == 3.0


def test_enforced_daily_limit_matches_displayed_guard(session):
    """The displayed limit and the blocking threshold must be the same number."""
    import asyncio

    _seed_tenant_policy(session, 8, {"max_daily_loss_pct": 0.02})
    # -210 on a 10k account = 2.1% >= the tenant's 2% limit.
    agg = _aggregator_with_state("tenant:8", daily_pnl=-210.0)
    data = asyncio.run(agg.overview(account_id="tenant:8", db=session, tenant_id=8))

    daily = _guard(data, "daily_loss")
    assert daily["limit_value"] == 0.02
    assert daily["remaining_pct"] == 0.0
    assert data["state"] == "reject_order"
    assert "daily_loss_limit_reached" in data["reason_codes"]

    # The same loss is still allowed under the default 5% limit.
    agg_default = _aggregator_with_state("default", daily_pnl=-210.0)
    assert asyncio.run(agg_default.overview())["state"] == "normal"


# ── C3: risk overview must read the tenant's account, not the global one ────


def test_overview_reads_tenant_scoped_account_state(session):
    """Before: the aggregator always called `firewall.check("default")`, so a
    tenant already past its daily loss limit rendered as `normal`."""
    import asyncio

    _seed_tenant_policy(session, 9, {"max_daily_loss_pct": 0.02})
    agg = RiskAggregator_with_states(
        {"default": {"daily_pnl": 0.0}, "tenant:9": {"daily_pnl": -600.0}}
    )
    data = asyncio.run(agg.overview(account_id="tenant:9", db=session, tenant_id=9))

    assert data["state"] == "reject_order"
    assert "daily_loss_limit_reached" in data["reason_codes"]


def RiskAggregator_with_states(states: dict):
    """RiskAggregator whose runtime risk state is pre-seeded for several accounts."""
    from app.services.account_risk_firewall import AccountRiskFirewall
    from app.services.bff.risk_aggregator import RiskAggregator

    AccountRiskFirewall.reset_shared_store()
    for account_id, state in states.items():
        _seed_state(account_id, **state)
    return RiskAggregator()


# ── D3: unavailable guards must never render as a healthy full budget ───────


def test_unrecorded_state_reports_unavailable_guards():
    """No recorded realized PnL / equity → the budget cannot be verified.

    Before: the guards rendered as 0 consumed / 100% remaining / "healthy" and
    the account was allowed, i.e. a full daily budget that nothing enforced.
    Entries stay allowed (nothing publishes this account's realized state), but
    every guard must say it is unmeasurable rather than healthy, and the view
    must not call an unmeasured defence line "normal".
    """
    import asyncio

    from app.services.account_risk_firewall import AccountRiskFirewall
    from app.services.bff.risk_aggregator import RiskAggregator

    AccountRiskFirewall.reset_shared_store()
    data = asyncio.run(RiskAggregator().overview())

    assert data["state"] == "unknown"
    assert data["reason_codes"] == ["account_risk_unverified"]
    # Enforcement is unchanged: the firewall still allows entries.
    assert data["account_state"] == "allow"
    assert _action_enabled(data, "block_new_entries") is True
    for key in ("daily_loss", "weekly_loss", "consecutive_loss"):
        guard = _guard(data, key)
        assert guard["status"] == "unavailable"
        assert guard["current_value"] is None
        assert guard["remaining_pct"] is None
        assert guard["reason_codes"] == ["account_risk_unverified"]


def test_currency_loss_under_fraction_limit_is_not_blocked():
    """Unit-correctness: -250 USDT on a 10k account is 2.5%, under the 5% limit.

    Before, the absolute currency PnL was compared against the policy fraction,
    so any real currency loss tripped the guard.
    """
    import asyncio

    agg = _aggregator_with_state("default", daily_pnl=-250.0, weekly_pnl=-250.0)
    data = asyncio.run(agg.overview())

    assert data["state"] == "normal"
    assert data["reason_codes"] == []


# ── D4: a real emergency stop must be reported as locked ───────────────────


def test_manual_block_reports_emergency_locked():
    """POST /api/v2/emergency/stop engages the persistent manual block."""
    import asyncio

    from app.services.account_risk_firewall import AccountRiskFirewall

    agg = _aggregator_with_state("default")
    assert asyncio.run(agg.overview())["emergency_locked"] is False

    AccountRiskFirewall.activate_manual_block("emergency_stop")
    try:
        data = asyncio.run(agg.overview())
        assert data["emergency_locked"] is True
        assert data["state"] == "reject_order"
        assert "manual_block_active" in data["reason_codes"]
        assert any(lock["lock"] == "manual_block" for lock in data["active_locks"])
    finally:
        AccountRiskFirewall.deactivate_manual_block()


def test_kill_switch_reports_emergency_locked():
    import asyncio

    agg = _aggregator_with_state("default", kill_switch=True)
    data = asyncio.run(agg.overview())
    assert data["emergency_locked"] is True
    assert "kill_switch_active" in data["reason_codes"]


# ── unblock may only be advertised when it can actually restore entries ─────


def _action_enabled(data: dict, action_type: str) -> bool:
    return next(a["enabled"] for a in data["available_actions"] if a["type"] == action_type)


def test_unblock_not_offered_when_a_guard_refuses_entries():
    """POST /api/risk/unblock only clears the manual block, so a guard that
    failed closed (or a breached limit) must not advertise it."""
    import asyncio

    from app.services.account_risk_firewall import AccountRiskFirewall

    # A breached daily limit stays breached after an unblock call.
    agg = _aggregator_with_state("default", daily_pnl=-800.0)
    data = asyncio.run(agg.overview())
    assert "daily_loss_limit_reached" in data["reason_codes"]
    assert _action_enabled(data, "unblock") is False

    # A snapshot whose publisher went stale refuses entries for a reason unblock cannot fix.
    agg = _aggregator_with_state("default")
    asyncio.run(AccountRiskFirewall()._save_state("default", {
        "daily_pnl": 0.0,
        "weekly_pnl": 0.0,
        "consecutive_losses": 0,
        "equity": EQUITY,
        "as_of": 0.0,
    }))
    data = asyncio.run(agg.overview())
    assert "risk_state_stale" in data["reason_codes"]
    assert _action_enabled(data, "unblock") is False

    # The recorded kill switch is not cleared by /api/risk/unblock either.
    agg = _aggregator_with_state("default", kill_switch=True)
    data = asyncio.run(agg.overview())
    assert _action_enabled(data, "unblock") is False


def test_unblock_offered_for_manual_block():
    import asyncio

    from app.services.account_risk_firewall import AccountRiskFirewall

    agg = _aggregator_with_state("default")
    AccountRiskFirewall.activate_manual_block("manual")
    try:
        data = asyncio.run(agg.overview())
        assert "manual_block_active" in data["reason_codes"]
        assert _action_enabled(data, "unblock") is True
        assert _action_enabled(data, "block_new_entries") is False
    finally:
        AccountRiskFirewall.deactivate_manual_block()


def test_risk_overview_endpoint_passes_tenant_scoped_account_id(client, monkeypatch):
    from app.security.deps import get_current_tenant_id

    captured: dict = {}

    async def _fake_overview(self, account_id="default", db=None, tenant_id=None):
        captured.update(account_id=account_id, tenant_id=tenant_id)
        return {
            "state": "normal",
            "reason_codes": [],
            "available_actions": [],
            "account_state": "allow",
            "emergency_locked": False,
            "guards": [],
            "active_locks": [],
        }

    monkeypatch.setattr(
        "app.services.bff.risk_aggregator.RiskAggregator.overview", _fake_overview
    )
    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "42"

    resp = client.get("/api/risk/overview")
    assert resp.status_code == 200
    assert captured["account_id"] == "tenant:42"
    assert captured["tenant_id"] == 42


def test_risk_overview_endpoint_keeps_default_account_without_tenant(client, monkeypatch):
    from app.security.deps import get_current_tenant_id

    captured: dict = {}

    async def _fake_overview(self, account_id="default", db=None, tenant_id=None):
        captured.update(account_id=account_id, tenant_id=tenant_id)
        return {
            "state": "normal",
            "reason_codes": [],
            "available_actions": [],
            "account_state": "allow",
            "emergency_locked": False,
            "guards": [],
            "active_locks": [],
        }

    monkeypatch.setattr(
        "app.services.bff.risk_aggregator.RiskAggregator.overview", _fake_overview
    )
    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: None

    resp = client.get("/api/risk/overview")
    assert resp.status_code == 200
    assert captured["account_id"] == "default"
    assert captured["tenant_id"] is None


# ── M3: entry_price=0 must not degrade the stop-protection endpoint ─────────


def test_stop_protection_survives_zero_entry_price(monkeypatch):
    """Before: `abs(ft_stop - exchange_stop) / p.entry_price * 100` raised
    ZeroDivisionError and the whole endpoint fell back to data_source_unavailable."""
    from app.services.stop_protection_service import (
        PositionStopState,
        StopLevels,
        StopProtectionResult,
        StopProtectionService,
    )

    result = StopProtectionResult(
        state="healthy",
        reason_codes=[],
        positions=[
            PositionStopState(
                position_id="p1",
                symbol="BTC/USDT",
                side="long",
                entry_price=0.0,
                current_price=100.0,
                stops=StopLevels(exchange_protective_stop=95.0),
            )
        ],
        volatility_locks=[],
    )

    async def _fake_get_all(self):
        return result

    class FakeFT:
        def __init__(self, *a, **k):
            pass

        async def get_status(self):
            return [{"pair": "BTC/USDT", "stop_loss_abs": 90.0}]

        @staticmethod
        def is_success(_payload):
            return True

    monkeypatch.setattr(StopProtectionService, "get_all", _fake_get_all)
    monkeypatch.setattr("app.services.freqtrade_client.FreqtradeClient", FakeFT)

    client = TestClient(fastapi_app, raise_server_exceptions=False)
    resp = client.get("/api/risk/stop-protection")
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] != "data_source_unavailable"
    assert "ZeroDivisionError" not in body["reason_codes"]
    assert len(body["positions"]) == 1
    assert "entry_price_unavailable" in body["positions"][0]["reason_codes"]


# ── an unreadable trade DB is not "no open positions" ───────────────────────


class _EmptyTradeDB:
    def is_available(self):
        return True

    def get_open_trades(self):
        return []


class _UnavailableTradeDB:
    def is_available(self):
        return False

    def get_open_trades(self):
        raise AssertionError("an unavailable DB must not be queried")


def _stop_service_with(db):
    from app.services.stop_protection_service import StopProtectionService

    svc = StopProtectionService()
    svc._ft_db = db
    return svc


def test_stop_protection_reports_unavailable_when_trade_db_is_unreadable():
    """Before: `_query` returns [] for an unavailable DB, so the service reported
    `healthy` with zero positions — stop protection that was never verified."""
    import asyncio

    result = asyncio.run(_stop_service_with(_UnavailableTradeDB()).get_all())

    assert result.state == "data_source_unavailable"
    assert "freqtrade_db_unavailable" in result.reason_codes
    assert result.positions == []


def test_stop_protection_is_healthy_with_no_open_positions():
    import asyncio

    result = asyncio.run(_stop_service_with(_EmptyTradeDB()).get_all())

    assert result.state == "healthy"
    assert result.reason_codes == []
    assert result.positions == []


# ── a snapshot the publisher stopped refreshing must not be displayed as today ──


def test_stale_snapshot_renders_every_guard_unavailable_with_one_reason():
    """Before: an aged snapshot still rendered its recorded loss as today's
    consumed budget, so the page advertised a limit nothing was checking."""
    import asyncio
    import time

    from app.services.account_risk_firewall import MAX_STATE_AGE_S, AccountRiskFirewall
    from app.services.bff.risk_aggregator import RiskAggregator

    AccountRiskFirewall.reset_shared_store()
    _seed_state("default", daily_pnl=-900.0, weekly_pnl=-900.0)

    firewall = AccountRiskFirewall()
    state = asyncio.run(firewall._load_state("default"))
    state["as_of"] = time.time() - (MAX_STATE_AGE_S + 60)
    asyncio.run(firewall._save_state("default", state))

    data = asyncio.run(RiskAggregator().overview())

    assert data["state"] == "reject_order"
    assert data["reason_codes"] == ["risk_state_stale"]
    assert data["state_age_s"] > MAX_STATE_AGE_S
    for key in ("daily_loss", "weekly_loss", "consecutive_loss"):
        guard = _guard(data, key)
        assert guard["status"] == "unavailable"
        assert guard["current_value"] is None
        assert guard["remaining_pct"] is None
        assert guard["reason_codes"] == ["risk_state_stale"]
    assert _action_enabled(data, "unblock") is False



# ── a threshold the firewall cannot enforce must never be stored or shown as in force ──


def test_put_rules_rejects_thresholds_the_firewall_cannot_enforce(client):
    """A threshold of 0 or less is substituted by the DSL default at enforcement time,
    so storing one would leave the page displaying a limit that is never in force."""
    for payload in (
        {"daily_loss_limit": 0},
        {"daily_loss_limit": -1},
        {"weekly_loss_limit": 0},
        {"max_drawdown": 0},
        {"correlation_threshold": 0},
        {"consecutive_losses_limit": 0},
    ):
        resp = client.put("/api/risk/rules", json=payload)
        assert resp.status_code == 422, payload


def test_get_rules_reports_the_limits_the_firewall_enforces(client, session):
    from app.domain.dsl import AccountRiskPolicy

    _seed_tenant_policy(
        session,
        None,
        {"max_daily_loss_pct": 0.0, "max_weekly_loss_pct": -0.1, "max_consecutive_losses": 0},
    )

    body = client.get("/api/risk/rules").json()
    assert body["daily_loss_limit"] == 0.0
    assert body["consecutive_losses_limit"] == 0

    defaults = AccountRiskPolicy()
    assert body["enforced"]["daily_loss_limit"] == pytest.approx(defaults.max_daily_loss * 100)
    assert body["enforced"]["weekly_loss_limit"] == pytest.approx(defaults.max_weekly_loss * 100)
    assert body["enforced"]["consecutive_losses_limit"] == 1


def test_get_rules_enforced_equals_stored_when_the_thresholds_are_usable(client, session):
    _seed_tenant_policy(
        session,
        None,
        {"max_daily_loss_pct": 0.05, "max_weekly_loss_pct": 0.10, "max_consecutive_losses": 3},
    )

    body = client.get("/api/risk/rules").json()
    assert body["enforced"] == {
        "daily_loss_limit": 5.0,
        "weekly_loss_limit": 10.0,
        "consecutive_losses_limit": 3,
    }


def test_put_rules_rejects_a_correlation_threshold_that_can_never_be_crossed(client):
    """|ρ| never exceeds 1, so a threshold above 1 would flag nothing at all."""
    for payload in ({"correlation_threshold": 1.5}, {"correlation_threshold": 2}):
        resp = client.put("/api/risk/rules", json=payload)
        assert resp.status_code == 422, payload


def test_put_rules_rejects_a_percentage_that_would_read_back_as_a_fraction(client):
    """A percentage is stored as a fraction, and a fraction above 1 reads back as a
    percentage — a saved 150% limit would be displayed and enforced as 1.5%."""
    for payload in (
        {"daily_loss_limit": 150},
        {"weekly_loss_limit": 100.5},
        {"max_drawdown": 101},
    ):
        resp = client.put("/api/risk/rules", json=payload)
        assert resp.status_code == 422, payload


def test_put_rules_round_trips_a_full_100_percent_limit(client):
    resp = client.put("/api/risk/rules", json={"daily_loss_limit": 100})
    assert resp.status_code == 200
    assert resp.json()["daily_loss_limit"] == 100.0
