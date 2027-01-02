"""Tests for the attribution router.

Regression coverage for the summary endpoint returning hardcoded constants
(``base_value: 0.05``, ``strategy_type: "ma_cross"``,
``decision_path: {"decision": "hold", "final_score": 0}``) next to the real
feature importances read from a stored ``AttributionReport``.  Those fields are
not persisted on the model, so they must be omitted rather than invented.
"""
from __future__ import annotations


def _seed_report(session, strategy_id: int):
    from app.models.strategy import AttributionReport

    report = AttributionReport(
        trade_id=1,
        strategy_id=strategy_id,
        feature_contributions={"rsi_14": 0.35, "macd_signal": -0.12},
        top_loss_factors=["factor_a", "factor_b", "factor_c", "factor_d"],
        market_context={},
        summary="seeded",
    )
    session.add(report)
    session.commit()
    return report


def test_summary_omits_invented_constants_next_to_real_data(client, session):
    _seed_report(session, 77)

    resp = client.get("/attribution/summary/77")
    assert resp.status_code == 200
    body = resp.json()

    assert body["strategy_id"] == 77
    assert body["data_source"] == "attribution_report"
    assert body["feature_importance"]["features"] == ["rsi_14", "macd_signal"]
    assert body["feature_importance"]["importances"] == [0.35, -0.12]
    assert body["top_factors"] == ["factor_a", "factor_b", "factor_c"]

    # `AttributionReport` persists neither of these — never fabricate them.
    assert "base_value" not in body["feature_importance"]
    assert "strategy_type" not in body["feature_importance"]
    assert "decision_path" not in body


def test_summary_handles_report_without_contributions(client, session):
    from app.models.strategy import AttributionReport

    session.add(
        AttributionReport(
            trade_id=2,
            strategy_id=78,
            feature_contributions=None,
            top_loss_factors=None,
            market_context={},
        )
    )
    session.commit()

    resp = client.get("/attribution/summary/78")
    assert resp.status_code == 200
    body = resp.json()
    assert body["feature_importance"] == {"features": [], "importances": []}
    assert body["top_factors"] == []
    assert "decision_path" not in body


def test_summary_without_report_is_unavailable_instead_of_invented(client):
    resp = client.get("/attribution/summary/4242")
    assert resp.status_code == 200
    body = resp.json()
    assert body["data_source"] == "unavailable"
    assert body["available"] is False
    assert body["feature_importance"] == {"features": [], "importances": []}
    assert body["top_factors"] == []
    # A decision path and importances would have to come from a fixed demo vector.
    assert "decision_path" not in body


# ── D1: attribution rows must be scoped to the caller's tenant ──────────────


def _seed_tenant_report(session, *, tenant_id, strategy_id, summary, features):
    from app.models.strategy import AttributionReport

    report = AttributionReport(
        tenant_id=tenant_id,
        trade_id=1,
        strategy_id=strategy_id,
        feature_contributions=features,
        top_loss_factors=[f"{summary}_factor"],
        market_context={},
        summary=summary,
    )
    session.add(report)
    session.commit()
    return report


def test_tenant_cannot_read_another_tenants_reports(client, session):
    """Before: the queries had no tenant filter, so any caller could read any
    tenant's attribution reports."""
    from app.main import app as fastapi_app
    from app.security.deps import get_current_tenant_id

    _seed_tenant_report(
        session, tenant_id=1, strategy_id=77, summary="tenant-1",
        features={"tenant1_feature": 0.5},
    )
    _seed_tenant_report(
        session, tenant_id=2, strategy_id=77, summary="tenant-2",
        features={"tenant2_feature": -0.25},
    )

    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "1"
    try:
        listed = client.get("/attribution/reports?strategy_id=77").json()
        assert [r["summary"] for r in listed] == ["tenant-1"]

        summary = client.get("/attribution/summary/77").json()
        assert summary["data_source"] == "attribution_report"
        assert summary["feature_importance"]["features"] == ["tenant1_feature"]

        # Tenant 2's row is invisible to tenant 1.
        assert all(r["summary"] != "tenant-2" for r in listed)
    finally:
        fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)


def test_tenantless_caller_sees_no_tenant_rows(client, session):
    from app.main import app as fastapi_app
    from app.security.deps import get_current_tenant_id

    _seed_tenant_report(
        session, tenant_id=3, strategy_id=79, summary="tenant-3",
        features={"tenant3_feature": 0.1},
    )

    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: None
    try:
        listed = client.get("/attribution/reports?strategy_id=79").json()
        assert listed == []

        summary = client.get("/attribution/summary/79").json()
        assert summary.get("data_source") != "attribution_report"
    finally:
        fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)


def test_created_report_is_stamped_with_callers_tenant(client, session):
    from app.main import app as fastapi_app
    from app.models.strategy import AttributionReport
    from app.security.deps import get_current_tenant_id

    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "5"
    try:
        resp = client.post(
            "/attribution/reports",
            json={"trade_id": 9, "strategy_id": 80, "summary": "created"},
        )
        assert resp.status_code == 201
    finally:
        fastapi_app.dependency_overrides.pop(get_current_tenant_id, None)

    row = (
        session.query(AttributionReport)
        .filter(AttributionReport.strategy_id == 80)
        .one()
    )
    assert row.tenant_id == 5
