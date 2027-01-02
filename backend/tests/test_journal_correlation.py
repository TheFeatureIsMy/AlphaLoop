"""The open-position correlation matrix must say whether it was measured.

An empty pair list used to read as "no correlated positions" even when no matrix had been
computed (fewer than two positions, missing candles, a flat price series), and the
threshold fell back to a hardcoded 0.75 that contradicted the rules service default.
"""
from __future__ import annotations

import asyncio

from app.domain.paper_signal import PaperSignalPosition
from app.domain.risk import RiskPolicy, RiskPolicyVersion
from app.domain.signal import SignalIdentity
from app.services import portfolio_journal_service as pjs
from app.services.portfolio_journal_service import PortfolioJournalService
from app.services.risk_rules_service import RiskRulesService

DEFAULT_THRESHOLD = RiskRulesService.DEFAULT_CORRELATION_THRESHOLD


def _add_open_position(session, symbol: str) -> PaperSignalPosition:
    sig = SignalIdentity()
    session.add(sig)
    session.flush()
    pos = PaperSignalPosition(
        tenant_id=None,
        signal_id=sig.id,
        symbol=symbol,
        source_type="paper",
        side="long",
        entry_price=100.0,
        current_price=100.0,
        size_usdt=1000.0,
        status="open",
    )
    session.add(pos)
    session.flush()
    return pos


def _patch_candles(monkeypatch, series_by_symbol: dict[str, list[float]]) -> None:
    async def _fake_get_candles(sym, *args, **kwargs):
        closes = series_by_symbol.get(str(sym).upper())
        if closes is None:
            raise RuntimeError("no candles")
        return [{"close": c} for c in closes]

    monkeypatch.setattr(pjs.market_data_bus, "get_candles", _fake_get_candles)


def _seed_threshold(session, value) -> None:
    policy = RiskPolicy(name="corr-policy", policy_type="global", status="active")
    session.add(policy)
    session.flush()
    session.add(
        RiskPolicyVersion(
            risk_policy_id=policy.id,
            version_no=1,
            policy_json={"correlation_threshold": value},
            policy_hash="corr",
            status="active",
            created_by="test",
        )
    )
    session.commit()


def _compute(session):
    return asyncio.run(
        PortfolioJournalService().compute_open_correlation_matrix(
            session, tenant_id=None, include_brokers=False
        )
    )


def _wavy(seed: int, n: int = 30) -> list[float]:
    return [100.0 * (1.0 + 0.01 * (((i + seed) % 3) - 1)) for i in range(n)]


def test_fewer_than_two_positions_is_not_measured(session):
    _add_open_position(session, "BTC/USDT")

    corr = _compute(session)

    assert corr["state"] == "insufficient_positions"
    assert corr["measured"] is False
    assert corr["matrix"] == []
    assert corr["high_correlation_pairs"] == []
    assert corr["threshold"] == DEFAULT_THRESHOLD


def test_missing_candles_are_not_measured(session, monkeypatch):
    _add_open_position(session, "BTC/USDT")
    _add_open_position(session, "ETH/USDT")
    _patch_candles(monkeypatch, {})

    corr = _compute(session)

    assert corr["state"] == "data_source_unavailable"
    assert corr["measured"] is False
    assert corr["matrix"] == []


def test_a_flat_series_is_dropped_instead_of_reading_as_uncorrelated(session, monkeypatch):
    """Pearson correlation is undefined for a constant series; reporting 0.0 would
    fabricate "no relationship" for a pair nobody could measure."""
    _add_open_position(session, "BTC/USDT")
    _add_open_position(session, "ETH/USDT")
    _patch_candles(monkeypatch, {"BTC/USDT": _wavy(0), "ETH/USDT": [100.0] * 30})

    corr = _compute(session)

    assert corr["state"] == "data_source_unavailable"
    assert corr["measured"] is False
    assert corr["matrix"] == []


def test_a_computed_matrix_is_measured_and_flags_identical_series(session, monkeypatch):
    _add_open_position(session, "BTC/USDT")
    _add_open_position(session, "ETH/USDT")
    _patch_candles(monkeypatch, {"BTC/USDT": _wavy(0), "ETH/USDT": _wavy(0)})

    corr = _compute(session)

    assert corr["state"] == "ok"
    assert corr["measured"] is True
    assert corr["symbols"] == ["BTC/USDT", "ETH/USDT"]
    assert corr["matrix"][0][0] == 1.0
    assert corr["matrix"][0][1] == 1.0
    assert len(corr["high_correlation_pairs"]) == 1
    assert corr["high_correlation_pairs"][0]["correlation"] == 1.0


def test_an_out_of_range_stored_threshold_falls_back_to_the_service_default(session):
    for stored in (0, 1.5, -0.3, None):
        session.query(RiskPolicyVersion).delete()
        session.query(RiskPolicy).delete()
        session.commit()
        _seed_threshold(session, stored)

        assert (
            PortfolioJournalService._effective_correlation_threshold(session, tenant_id=None)
            == DEFAULT_THRESHOLD
        ), stored


def test_a_usable_stored_threshold_is_used(session):
    _seed_threshold(session, 0.85)

    assert PortfolioJournalService._effective_correlation_threshold(session, tenant_id=None) == 0.85


def test_a_skipped_matrix_reports_the_tenant_threshold_not_a_fabricated_one(session):
    overview = asyncio.run(
        PortfolioJournalService().get_overview(
            session, tenant_id=None, account_mode="paper", include_correlation=False
        )
    )

    corr = overview["correlation"]
    assert corr["state"] == "not_requested"
    assert corr["measured"] is False
    assert corr["threshold"] == DEFAULT_THRESHOLD
