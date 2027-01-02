import time

import pytest
from app.domain.dsl import AccountRiskPolicy
from app.services.account_risk_firewall import (
    MAX_STATE_AGE_S,
    AccountRiskFirewall,
    AccountRiskState,
)
from app.services.runtime_redis_store import RuntimeRedisStore

# Loss limits are fractions of account equity, so every fixture states an
# absolute equity and absolute realized PnL in account currency.
EQUITY = 10_000.0

@pytest.fixture(autouse=True)
def _reset_manual_block():
    AccountRiskFirewall.deactivate_manual_block()
    yield
    AccountRiskFirewall.deactivate_manual_block()


@pytest.fixture
def policy():
    return AccountRiskPolicy(
        max_daily_loss=0.03, max_weekly_loss=0.08,
        max_consecutive_losses=4, kill_switch_enabled=True,
    )

@pytest.fixture
def store():
    return RuntimeRedisStore(redis_url=None)

@pytest.fixture
def firewall(policy, store):
    return AccountRiskFirewall(policy=policy, redis_store=store)


async def _seed(firewall, account_id="acc1", tenant_id=None, **overrides):
    """Publish a fully-known realized state (defaults: flat day, 10k equity)."""
    payload = {
        "daily_pnl": 0.0,
        "weekly_pnl": 0.0,
        "consecutive_losses": 0,
        "equity": EQUITY,
    }
    payload.update(overrides)
    await firewall.publish_realized_state(account_id, tenant_id=tenant_id, **payload)


@pytest.mark.asyncio
async def test_unrecorded_account_is_unverified_not_blocked(firewall):
    """Nothing recorded → no loss budget exists here → allow, but report it unverified.

    Before: an unknown account was treated as daily_pnl=0.0 and allowed, so the API
    advertised a healthy full daily budget that nothing enforced. Refusing instead
    would block every order on accounts that have no realized-PnL publisher at all
    (broker accounts), so the guard inputs stay unknown and every surface shows the
    limits as unmeasurable.
    """
    state = await firewall.check("acc1")
    assert state.allowed is True
    assert state.reason_code == "account_risk_unverified"
    # Unknown stays unknown — never reported as 0.0 / 0.
    assert state.daily_pnl is None
    assert state.weekly_pnl is None
    assert state.consecutive_losses is None
    assert state.equity is None


@pytest.mark.asyncio
async def test_lock_only_record_does_not_become_a_stale_snapshot(firewall):
    """Toggling the kill switch writes a record with no realized figures.

    That record is an operator lock, not a measurement, so it must not be read as a
    snapshot whose publisher went blind — which would block the account forever once
    the switch is lifted.
    """
    await firewall.activate_kill_switch("acc1")
    assert (await firewall.check("acc1")).reason_code == "kill_switch_active"

    await firewall.deactivate_kill_switch("acc1")
    state = await firewall.check("acc1")
    assert state.allowed is True
    assert state.reason_code == "account_risk_unverified"


@pytest.mark.asyncio
async def test_snapshot_without_a_realized_figure_is_still_enforced(firewall):
    """A published snapshot missing one input is unverifiable, so it fails closed."""
    await firewall.publish_realized_state(
        "acc1", daily_pnl=0.0, weekly_pnl=0.0, consecutive_losses=0, equity=0.0,
    )
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "account_equity_unavailable"


@pytest.mark.asyncio
async def test_known_flat_account_allowed(firewall):
    await _seed(firewall)
    state = await firewall.check("acc1")
    assert state.allowed is True
    assert state.reason_code == "account_risk_allowed"
    assert state.equity == EQUITY


@pytest.mark.asyncio
async def test_daily_loss_exceeded(firewall):
    # 310 / 10_000 = 3.1% >= the 3% policy fraction.
    await firewall.record_trade_result("acc1", pnl=-150.0, is_loss=True, equity=EQUITY)
    await firewall.record_trade_result("acc1", pnl=-160.0, is_loss=True, equity=EQUITY)
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "daily_loss_limit_reached"


@pytest.mark.asyncio
async def test_currency_loss_below_fraction_limit_is_allowed(firewall):
    """Unit-correctness: -250 USDT on 10k equity is 2.5%, under the 3% limit.

    Before, the absolute currency PnL was compared against the *fraction*
    (-250 <= -0.03), so any real currency loss blocked the account.
    """
    await _seed(firewall, daily_pnl=-250.0, weekly_pnl=-250.0)
    state = await firewall.check("acc1")
    assert state.allowed is True
    assert state.reason_code == "account_risk_allowed"


@pytest.mark.asyncio
async def test_same_loss_blocks_on_smaller_equity(firewall):
    """The identical currency loss is 5% of a 5k account → blocked."""
    await _seed(firewall, daily_pnl=-250.0, weekly_pnl=-250.0, equity=5_000.0)
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "daily_loss_limit_reached"


@pytest.mark.asyncio
async def test_weekly_loss_exceeded(firewall):
    # 850 / 10_000 = 8.5% >= the 8% weekly fraction, with no daily loss today.
    await _seed(firewall, daily_pnl=0.0, weekly_pnl=-850.0)
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "weekly_loss_limit_reached"


@pytest.mark.asyncio
async def test_consecutive_losses(firewall):
    for _ in range(4):
        await firewall.record_trade_result("acc1", pnl=-50.0, is_loss=True, equity=EQUITY)
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "consecutive_loss_limit_reached"


@pytest.mark.asyncio
async def test_consecutive_reset_on_win(firewall):
    for _ in range(3):
        await firewall.record_trade_result("acc1", pnl=-50.0, is_loss=True, equity=EQUITY)
    await firewall.record_trade_result("acc1", pnl=100.0, is_loss=False, equity=EQUITY)
    state = await firewall.check("acc1")
    assert state.allowed is True


@pytest.mark.asyncio
async def test_kill_switch(firewall):
    await firewall.activate_kill_switch("acc1")
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "kill_switch_active"


@pytest.mark.asyncio
async def test_deactivate_kill_switch_keeps_loss_record(firewall):
    """Lifting the switch must not refill the loss budget.

    Before: the deactivate path called `reset_daily`, which zeroed `daily_pnl` and
    `consecutive_losses`, so a blocked account looked healthy again.
    """
    await firewall.record_trade_result("acc1", pnl=-310.0, is_loss=True, equity=EQUITY)
    await firewall.activate_kill_switch("acc1")
    await firewall.deactivate_kill_switch("acc1")
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "daily_loss_limit_reached"
    assert state.daily_pnl == -310.0
    assert state.consecutive_losses == 1


@pytest.mark.asyncio
async def test_daily_reset(firewall):
    await firewall.record_trade_result("acc1", pnl=-310.0, is_loss=True, equity=EQUITY)
    state = await firewall.check("acc1")
    assert state.allowed is False
    await firewall.reset_daily("acc1")
    state = await firewall.check("acc1")
    # Equity survives the daily reset, so the account can be evaluated again.
    assert state.allowed is True
    assert state.equity == EQUITY


@pytest.mark.asyncio
async def test_missing_equity_fails_closed_even_with_pnl(firewall):
    await _seed(firewall, daily_pnl=-10.0, weekly_pnl=-10.0, equity=0.0)
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "account_equity_unavailable"


@pytest.mark.asyncio
async def test_publish_realized_state_is_absolute_not_incremental(firewall):
    """Re-publishing the same snapshot must not double count."""
    await _seed(firewall, daily_pnl=-100.0, weekly_pnl=-100.0)
    await _seed(firewall, daily_pnl=-100.0, weekly_pnl=-100.0)
    state = await firewall.check("acc1")
    assert state.daily_pnl == -100.0
    assert state.weekly_pnl == -100.0


# ── a snapshot the publisher stopped refreshing is not today's budget ───────


async def _age_snapshot(firewall, account_id="acc1", seconds=MAX_STATE_AGE_S + 60):
    """Rewind the stored snapshot's measurement time, as a stopped publisher would."""
    state = await firewall._load_state(account_id)
    state["as_of"] = time.time() - seconds
    await firewall._save_state(account_id, state)


@pytest.mark.asyncio
async def test_stale_snapshot_is_not_enforced_as_today(firewall):
    """Before: the snapshot had a 24h TTL and no timestamp, so a publisher that
    stopped left yesterday's realized loss enforced (and displayed) as today's."""
    await _seed(firewall, daily_pnl=-900.0, weekly_pnl=-900.0)
    await _age_snapshot(firewall)

    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "risk_state_stale"
    assert state.daily_pnl is None
    assert state.weekly_pnl is None
    assert state.consecutive_losses is None
    assert state.equity is None
    assert state.state_age_s is not None and state.state_age_s > MAX_STATE_AGE_S


@pytest.mark.asyncio
async def test_undated_snapshot_is_treated_as_stale(firewall):
    """A record written before snapshots were dated cannot be proven current."""
    await firewall._save_state("acc1", {
        "daily_pnl": 0.0, "weekly_pnl": 0.0,
        "consecutive_losses": 0, "equity": EQUITY,
    })
    state = await firewall.check("acc1")
    assert state.reason_code == "risk_state_stale"
    assert state.state_age_s is None


@pytest.mark.asyncio
async def test_kill_switch_survives_a_stale_snapshot(firewall):
    """Staleness invalidates the measurements, never the emergency lock."""
    await _seed(firewall)
    await firewall.activate_kill_switch("acc1")
    await _age_snapshot(firewall)

    state = await firewall.check("acc1")
    assert state.reason_code == "kill_switch_active"
    assert await firewall.emergency_locked("acc1") is True


@pytest.mark.asyncio
async def test_fresh_snapshot_reports_its_age(firewall):
    await _seed(firewall)
    state = await firewall.check("acc1")
    assert state.allowed is True
    assert state.state_age_s is not None and state.state_age_s < 5.0


@pytest.mark.asyncio
async def test_state_is_tenant_scoped(firewall):
    """A tenant's realized PnL must never leak into another tenant's budget."""
    await _seed(firewall, "default", tenant_id=1, daily_pnl=-900.0, weekly_pnl=-900.0)
    blocked = await firewall.check("default", tenant_id=1)
    assert blocked.allowed is False
    assert blocked.reason_code == "daily_loss_limit_reached"

    other = await firewall.check("default", tenant_id=2)
    assert other.allowed is True
    assert other.reason_code == "account_risk_unverified"
    assert other.daily_pnl is None


@pytest.mark.asyncio
async def test_emergency_locked_covers_manual_block_and_kill_switch(firewall):
    assert await firewall.emergency_locked("acc1") is False
    AccountRiskFirewall.activate_manual_block("operator")
    assert await firewall.emergency_locked("acc1") is True
    AccountRiskFirewall.deactivate_manual_block()
    await firewall.activate_kill_switch("acc1")
    assert await firewall.emergency_locked("acc1") is True


@pytest.mark.asyncio
async def test_manual_block_rejects_orders(firewall):
    AccountRiskFirewall.activate_manual_block("operator")
    state = await firewall.check("acc1")
    assert state.allowed is False
    assert state.reason_code == "manual_block_active"


@pytest.mark.asyncio
async def test_manual_block_isolated_by_tenant(firewall):
    AccountRiskFirewall.activate_manual_block("tenant1_lock", tenant_id=1)
    s1 = await firewall.check("acc1", tenant_id=1)
    s2 = await firewall.check("acc2", tenant_id=2)
    assert s1.allowed is False
    assert s1.reason_code == "manual_block_active"
    # Tenant 2 has no lock, and no publisher has ever recorded its realized state.
    assert s2.allowed is True
    assert s2.reason_code == "account_risk_unverified"

    await _seed(firewall, "acc2", tenant_id=2)
    assert (await firewall.check("acc2", tenant_id=2)).allowed is True

    AccountRiskFirewall.deactivate_manual_block(tenant_id=1)
    await _seed(firewall, "acc1", tenant_id=1)
    assert (await firewall.check("acc1", tenant_id=1)).allowed is True


def test_manual_block_persists_and_reloads(session):
    from app.models.system_settings import SystemSetting

    AccountRiskFirewall.activate_manual_block("operator", db=session, updated_by="test")
    row = session.query(SystemSetting).filter_by(key=AccountRiskFirewall.MANUAL_BLOCK_KEY).first()
    assert row is not None
    assert row.value["active"] is True
    assert row.value["reason"] == "operator"

    # Simulate a process restart: memory cleared, DB still has the lock.
    AccountRiskFirewall.deactivate_manual_block()
    assert AccountRiskFirewall.current_locks() == []
    locks = AccountRiskFirewall.load_persisted_block(session)
    assert locks and locks[0]["lock"] == "manual_block"
    assert locks[0]["reason"] == "operator"

    AccountRiskFirewall.deactivate_manual_block(db=session)
    assert AccountRiskFirewall.load_persisted_block(session) == []


# ── D7: the limits displayed by the risk surfaces are the limits enforced ────


class TestTenantPolicyUnification:
    """`GET /api/risk/rules` reports `RiskRulesService` thresholds in percent, so the
    firewall must be driven by the same source the page displays.

    Before: the surfaces showed the tenant's configured 5% daily / 10% weekly / 3 losses
    while every enforcement path blocked at the DSL default 3% / 8% / 4.
    """

    def test_policy_from_rules_converts_percent_to_fraction(self):
        from app.services.account_risk_firewall import policy_from_rules
        from app.services.risk_rules_service import RiskRules

        policy = policy_from_rules(
            RiskRules(
                daily_loss_limit=5.0,
                weekly_loss_limit=10.0,
                consecutive_losses_limit=3,
                max_drawdown=15.0,
                correlation_threshold=0.9,
                kill_switch_threshold=20.0,
                kill_switch_active=False,
            )
        )
        assert policy.max_daily_loss == pytest.approx(0.05)
        assert policy.max_weekly_loss == pytest.approx(0.10)
        assert policy.max_consecutive_losses == 3

    def test_policy_from_rules_falls_back_for_unusable_thresholds(self):
        from app.services.account_risk_firewall import policy_from_rules

        defaults = AccountRiskPolicy()
        policy = policy_from_rules(object())
        assert policy.max_daily_loss == defaults.max_daily_loss
        assert policy.max_weekly_loss == defaults.max_weekly_loss
        assert policy.max_consecutive_losses == defaults.max_consecutive_losses

    def test_policy_from_rules_honours_out_of_bounds_configuration(self):
        """A configured threshold outside the DSL bounds must still be enforced as
        configured — silently clamping would make displayed != enforced again."""
        from app.services.account_risk_firewall import policy_from_rules
        from app.services.risk_rules_service import RiskRules

        # 25% daily exceeds AccountRiskPolicy's `le=0.1` bound.
        policy = policy_from_rules(
            RiskRules(
                daily_loss_limit=25.0,
                weekly_loss_limit=10.0,
                consecutive_losses_limit=3,
                max_drawdown=15.0,
                correlation_threshold=0.9,
                kill_switch_threshold=20.0,
                kill_switch_active=False,
            )
        )
        assert policy.max_daily_loss == pytest.approx(0.25)

    def test_resolve_tenant_policy_returns_none_when_unreadable(self, monkeypatch):
        from app.services import account_risk_firewall as arf
        from app.services.risk_rules_service import RiskRulesService

        def _boom(self, db=None, tenant_id=None):
            raise RuntimeError("rules table unavailable")

        monkeypatch.setattr(RiskRulesService, "get_effective", _boom)
        assert arf.resolve_tenant_policy(4242) is None

    @pytest.mark.asyncio
    async def test_check_enforces_tenant_configured_limits(self, store, monkeypatch):
        """A tenant that configured 5% daily must not be blocked at the 3% DSL default."""
        from app.services import account_risk_firewall as arf
        from app.services.risk_rules_service import RiskRules

        configured = RiskRules(
            daily_loss_limit=5.0,
            weekly_loss_limit=10.0,
            consecutive_losses_limit=3,
            max_drawdown=15.0,
            correlation_threshold=0.9,
            kill_switch_threshold=20.0,
            kill_switch_active=False,
        )
        monkeypatch.setattr(
            arf, "resolve_tenant_policy", lambda tenant_id: arf.policy_from_rules(configured)
        )

        fw = AccountRiskFirewall(redis_store=store)
        # 4% of equity lost: above the 3% DSL default, below the configured 5%.
        await _seed(fw, "acc1", tenant_id=7, daily_pnl=-400.0, weekly_pnl=-400.0)
        state = await fw.check("acc1", tenant_id=7)
        assert state.allowed is True
        assert state.reason_code == "account_risk_allowed"

        # 5% of equity lost reaches the configured limit.
        await _seed(fw, "acc1", tenant_id=7, daily_pnl=-500.0, weekly_pnl=-500.0)
        state = await fw.check("acc1", tenant_id=7)
        assert state.allowed is False
        assert state.reason_code == "daily_loss_limit_reached"

    @pytest.mark.asyncio
    async def test_check_enforces_tenant_configured_consecutive_losses(self, store, monkeypatch):
        from app.services import account_risk_firewall as arf
        from app.services.risk_rules_service import RiskRules

        configured = RiskRules(
            daily_loss_limit=5.0,
            weekly_loss_limit=10.0,
            consecutive_losses_limit=2,
            max_drawdown=15.0,
            correlation_threshold=0.9,
            kill_switch_threshold=20.0,
            kill_switch_active=False,
        )
        monkeypatch.setattr(
            arf, "resolve_tenant_policy", lambda tenant_id: arf.policy_from_rules(configured)
        )

        fw = AccountRiskFirewall(redis_store=store)
        await _seed(fw, "acc1", tenant_id=8, consecutive_losses=2)
        state = await fw.check("acc1", tenant_id=8)
        assert state.allowed is False
        assert state.reason_code == "consecutive_loss_limit_reached"

    @pytest.mark.asyncio
    async def test_check_refuses_when_policy_is_unreadable(self, store, monkeypatch):
        """An unreadable limit is not a limit: refuse rather than enforce the DSL default."""
        from app.services import account_risk_firewall as arf

        monkeypatch.setattr(arf, "resolve_tenant_policy", lambda tenant_id: None)

        fw = AccountRiskFirewall(redis_store=store)
        await _seed(fw, "acc1", tenant_id=9)
        state = await fw.check("acc1", tenant_id=9)
        assert state.allowed is False
        assert state.reason_code == arf.REASON_POLICY_UNAVAILABLE

    @pytest.mark.asyncio
    async def test_explicit_policy_is_not_overridden(self, firewall, monkeypatch):
        """An explicit policy is the caller's own contract (aggregators, tests)."""
        from app.services import account_risk_firewall as arf

        def _never(tenant_id):
            raise AssertionError("explicit policy must not trigger tenant resolution")

        monkeypatch.setattr(arf, "resolve_tenant_policy", _never)
        await _seed(firewall, "acc1", tenant_id=10)
        state = await firewall.check("acc1", tenant_id=10)
        assert state.allowed is True

    @pytest.mark.asyncio
    async def test_tenantless_check_keeps_the_dsl_default(self, store):
        """Without a tenant there are no configured rules to resolve."""
        fw = AccountRiskFirewall(redis_store=store)
        await _seed(fw, "acc1")
        state = await fw.check("acc1")
        assert state.allowed is True
        assert fw.policy.max_daily_loss == AccountRiskPolicy().max_daily_loss
