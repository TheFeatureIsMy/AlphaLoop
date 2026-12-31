"""Champion F and APEX become workshop strategies only after a deployment exists."""
from app.domain.strategy import StrategyV2, StrategyVersion
from app.models.tenant import Tenant
from app.models.v3_execution import StrategyDeployment
from app.services.strategy_presets import (
    CRYPTO_APEX_512_MONSTER_4H_DSL,
    CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL,
)
from app.services.workshop_preset_seed import ensure_deployed_workshop_strategies


def test_seed_links_deployments_and_clears_fixed_symbols(session):
    tenant = Tenant(name="Desk", slug="desk", status="active", plan="free")
    session.add(tenant)
    session.flush()

    apex = StrategyDeployment(
        tenant_id=tenant.id,
        name="APEX paper",
        symbols=["MAGMA/USDT", "AKE/USDT"],
        timeframe="4h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        dsl_snapshot={
            **CRYPTO_APEX_512_MONSTER_4H_DSL,
            "symbols": ["MAGMA/USDT", "AKE/USDT"],
        },
    )
    champion = StrategyDeployment(
        tenant_id=tenant.id,
        name="Champion F paper",
        symbols=["BTC/USDT", "ETH/USDT"],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        dsl_snapshot={
            **CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL,
            "symbols": ["BTC/USDT", "ETH/USDT"],
        },
    )
    session.add_all([apex, champion])
    session.commit()

    rows = ensure_deployed_workshop_strategies(session)
    session.commit()

    assert {row["key"] for row in rows} == {
        "crypto_apex_512_monster_4h",
        "crypto_whole_market_alpha_1h",
    }
    assert all(row["action"] == "created" for row in rows)

    strategies = session.query(StrategyV2).filter(StrategyV2.tenant_id == tenant.id).all()
    assert {s.name for s in strategies} == {
        CRYPTO_APEX_512_MONSTER_4H_DSL["metadata"]["name"],
        CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL["metadata"]["name"],
    }
    versions = session.query(StrategyVersion).all()
    assert len(versions) == 2
    assert all(v.rule_dsl.get("symbols") == [] for v in versions)

    session.refresh(apex)
    session.refresh(champion)
    assert apex.symbols == []
    assert apex.dsl_snapshot["symbols"] == []
    assert apex.strategy_id
    assert champion.symbols == []
    assert champion.dsl_snapshot["symbols"] == []
    assert champion.strategy_id

    again = ensure_deployed_workshop_strategies(session)
    assert all(row["action"] == "exists" for row in again)
    assert session.query(StrategyV2).filter(StrategyV2.tenant_id == tenant.id).count() == 2


def test_seed_does_nothing_without_a_matching_deployment(session):
    tenant = Tenant(name="Empty", slug="empty", status="active", plan="free")
    session.add(tenant)
    session.commit()
    assert ensure_deployed_workshop_strategies(session) == []
    assert session.query(StrategyV2).count() == 0


def test_seed_preserves_distinct_sibling_strategy_links_and_ignores_archived(session):
    from app.services.strategy_presets import CRYPTO_ADAPTIVE_DNA_V3_1H_DSL

    tenant = Tenant(name="Multi", slug="multi", status="active", plan="free")
    session.add(tenant)
    session.flush()

    archived = StrategyV2(
        name=CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["metadata"]["name"],
        strategy_type="rule_dsl",
        source_type="research",
        status="archived",
        tenant_id=tenant.id,
    )
    s_v4 = StrategyV2(
        name="Adaptive DNA v4 · 凯利冲锋7引擎 (1h · 5槽 · 2.5x)",
        strategy_type="rule_dsl",
        source_type="research",
        status="draft",
        tenant_id=tenant.id,
    )
    s_v5 = StrategyV2(
        name="Adaptive DNA v5 · 复利极限8引擎自进化 (1h · 6槽 · 2x)",
        strategy_type="rule_dsl",
        source_type="research",
        status="draft",
        tenant_id=tenant.id,
    )
    session.add_all([archived, s_v4, s_v5])
    session.flush()

    d_v4 = StrategyDeployment(
        tenant_id=tenant.id,
        name=s_v4.name,
        strategy_id=str(s_v4.id),
        symbols=[],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        dsl_snapshot=dict(CRYPTO_ADAPTIVE_DNA_V3_1H_DSL),
    )
    d_v5 = StrategyDeployment(
        tenant_id=tenant.id,
        name=s_v5.name,
        strategy_id=str(s_v5.id),
        symbols=[],
        timeframe="1h",
        broker_provider="paper",
        execution_mode="paper",
        status="active",
        dsl_snapshot=dict(CRYPTO_ADAPTIVE_DNA_V3_1H_DSL),
    )
    session.add_all([d_v4, d_v5])
    session.commit()

    ensure_deployed_workshop_strategies(session)
    session.commit()
    session.refresh(d_v4)
    session.refresh(d_v5)

    assert d_v4.strategy_id == str(s_v4.id)
    assert d_v5.strategy_id == str(s_v5.id)
