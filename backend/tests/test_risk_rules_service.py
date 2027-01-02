"""Tests for RiskRulesService"""
from app.services.risk_rules_service import RiskRulesService
from app.domain.risk import RiskPolicy, RiskPolicyVersion


def test_get_effective_returns_all_fields():
    svc = RiskRulesService()
    rules = svc.get_effective()  # no DB → fallback to defaults
    assert rules.daily_loss_limit > 0
    assert rules.weekly_loss_limit > 0
    assert rules.consecutive_losses_limit > 0
    assert rules.max_drawdown > 0
    assert rules.correlation_threshold > 0
    assert rules.kill_switch_threshold > 0
    assert isinstance(rules.kill_switch_active, bool)


def test_get_effective_returns_dataclass():
    svc = RiskRulesService()
    rules = svc.get_effective()  # no DB → fallback to defaults
    assert hasattr(rules, "daily_loss_limit")
    assert hasattr(rules, "weekly_loss_limit")
    assert hasattr(rules, "consecutive_losses_limit")
    assert hasattr(rules, "max_drawdown")
    assert hasattr(rules, "correlation_threshold")
    assert hasattr(rules, "kill_switch_threshold")
    assert hasattr(rules, "kill_switch_active")


def test_get_effective_reads_active_policy_from_db(session):
    """Seed an active RiskPolicyVersion and verify the service reads its values."""
    # Arrange: create a RiskPolicy + active version with known thresholds
    rp = RiskPolicy(name="test-policy", policy_type="conservative", status="active")
    session.add(rp)
    session.flush()

    rpv = RiskPolicyVersion(
        risk_policy_id=rp.id,
        version_no=1,
        policy_json={
            "max_daily_loss_pct": 0.02,        # 2%
            "max_weekly_loss_pct": 0.05,        # 5%
            "max_consecutive_losses": 5,
            "max_drawdown_pct": 0.10,           # 10%
            "correlation_threshold": 0.85,
            "kill_switch_threshold": 0.15,      # 15%
            "kill_switch_active": True,
        },
        policy_hash="abc123",
        status="active",
        created_by="test",
    )
    session.add(rpv)
    session.commit()

    # Act
    svc = RiskRulesService()
    rules = svc.get_effective(session)

    # Assert: decimal fractions are converted to percentages
    assert rules.daily_loss_limit == 2.0
    assert rules.weekly_loss_limit == 5.0
    assert rules.consecutive_losses_limit == 5
    assert rules.max_drawdown == 10.0
    assert rules.correlation_threshold == 0.85
    assert rules.kill_switch_threshold == 15.0
    assert rules.kill_switch_active is True


def test_to_pct_treats_stored_one_as_one_hundred_percent():
    """`policy_json` stores decimal fractions, so a stored 1.0 means 100%, not 1%.

    The previous `0 < value < 1` bound fell through for exactly 1.0 and returned
    it unchanged, so `GET /api/risk/rules` displayed a 100% daily loss limit as
    "1.0%" while the firewall enforced 1.0.
    """
    assert RiskRulesService._to_pct(1.0) == 100.0
    assert RiskRulesService._to_pct(0.05) == 5.0
    # Values above 1.0 are already percentages and pass through untouched.
    assert RiskRulesService._to_pct(5.0) == 5.0
    assert RiskRulesService._to_pct(0) == 0.0
    assert RiskRulesService._to_pct(-0.02) == -0.02


def test_get_effective_reads_stored_full_fraction_as_100_percent(session):
    """End-to-end: a stored 1.0 fraction must surface as 100.0, not 1.0."""
    rp = RiskPolicy(name="full-fraction-policy", policy_type="conservative", status="active")
    session.add(rp)
    session.flush()

    session.add(
        RiskPolicyVersion(
            risk_policy_id=rp.id,
            version_no=1,
            policy_json={"max_daily_loss_pct": 1.0, "max_weekly_loss_pct": 1.0},
            policy_hash="abc123",
            status="active",
            created_by="test",
        )
    )
    session.commit()

    rules = RiskRulesService().get_effective(session)
    assert rules.daily_loss_limit == 100.0
    assert rules.weekly_loss_limit == 100.0


def test_get_effective_falls_back_to_defaults_when_no_active_policy(session):
    """When only a draft (not active) policy exists, fall back to defaults."""
    rp = RiskPolicy(name="draft-policy", policy_type="conservative", status="draft")
    session.add(rp)
    session.flush()

    rpv = RiskPolicyVersion(
        risk_policy_id=rp.id,
        version_no=1,
        policy_json={"max_daily_loss_pct": 0.01},
        policy_hash="abc",
        status="draft",
        created_by="test",
    )
    session.add(rpv)
    session.commit()

    svc = RiskRulesService()
    rules = svc.get_effective(session)

    # Should use defaults, not the draft values
    assert rules.daily_loss_limit == 5.0
    assert rules.weekly_loss_limit == 10.0
    assert rules.consecutive_losses_limit == 3
    assert rules.kill_switch_active is False


def test_get_effective_treats_an_unusable_stored_value_as_absent(session):
    """A policy blob is data: an explicit null or a non-numeric entry must fall back to the
    default instead of raising and taking every risk surface down with it."""
    rp = RiskPolicy(name="unusable-policy", policy_type="conservative", status="active")
    session.add(rp)
    session.flush()

    session.add(
        RiskPolicyVersion(
            risk_policy_id=rp.id,
            version_no=1,
            policy_json={
                "max_daily_loss_pct": None,
                "max_weekly_loss_pct": "n/a",
                "max_consecutive_losses": None,
                "max_drawdown_pct": None,
                "correlation_threshold": None,
                "kill_switch_threshold": None,
            },
            policy_hash="abc",
            status="active",
            created_by="test",
        )
    )
    session.commit()

    rules = RiskRulesService().get_effective(session)
    assert rules.daily_loss_limit == 5.0
    assert rules.weekly_loss_limit == 10.0
    assert rules.consecutive_losses_limit == 3
    assert rules.max_drawdown == 15.0
    assert rules.correlation_threshold == 0.9
    assert rules.kill_switch_threshold == 20.0