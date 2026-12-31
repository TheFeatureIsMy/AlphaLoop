"""Regression tests for portfolio drawdown regimes, sign conventions, and account-mode separation."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import SignalIdentity
from app.models.system_settings import SystemSetting
from app.models.tenant import Tenant
from app.models.v3_execution import PortfolioEquitySnapshot
from app.services.portfolio_journal_service import PortfolioJournalService
from app.services.providers.categories.cex.paper import PaperBrokerService
from app.services.system_settings import SystemSettingsService


def _day(offset: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=offset)).strftime("%Y-%m-%d")


def _make_tenant(session) -> Tenant:
    slug = f"dd-{uuid.uuid4().hex[:10]}"
    t = Tenant(slug=slug, name=slug)
    session.add(t)
    session.flush()
    return t


def _seed_snapshot(
    session,
    tenant_id: int,
    date_str: str,
    *,
    total: float,
    paper: float,
    broker: float = 0.0,
    drawdown_pct: float = 0.0,
) -> PortfolioEquitySnapshot:
    row = PortfolioEquitySnapshot(
        tenant_id=tenant_id,
        snapshot_date=date_str,
        total_equity_usd=total,
        paper_equity_usd=paper,
        broker_equity_usd=broker,
        daily_pnl_usd=0.0,
        daily_return_pct=0.0,
        drawdown_pct=drawdown_pct,
        breakdown_json={},
    )
    session.add(row)
    session.flush()
    return row


def _add_closed_paper(session, tenant_id: int, pnl_usdt: float) -> PaperSignalPosition:
    sig = SignalIdentity()
    session.add(sig)
    session.flush()
    pos = PaperSignalPosition(
        tenant_id=tenant_id,
        signal_id=sig.id,
        symbol="BTC/USDT",
        source_type="paper",
        side="long",
        entry_price=50_000.0,
        current_price=50_000.0,
        exit_price=50_000.0 * (1 + pnl_usdt / 10_000.0),
        exit_reason="take_profit" if pnl_usdt > 0 else "stop_loss",
        size_usdt=10_000.0,
        status="closed",
        pnl_pct=round(pnl_usdt / 100.0, 4),
        pnl_usdt=pnl_usdt,
        closed_at=datetime.now(timezone.utc),
    )
    session.add(pos)
    session.flush()
    return pos


def _run_overview(session, tenant_id: int, account_mode: str, broker_accounts: list[dict] | None = None):
    svc = PortfolioJournalService()
    broker_ov = {"accounts": broker_accounts or [], "positions": []}
    with (
        patch(
            "app.services.portfolio_journal_service.BrokerExecutionService.get_overview",
            new=AsyncMock(return_value=broker_ov),
        ),
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=[])),
    ):
        return asyncio.run(svc.get_overview(session, tenant_id=tenant_id, account_mode=account_mode))


def test_reset_100k_to_1k_excludes_old_peak_and_reports_positive_drawdown(session):
    t = _make_tenant(session)
    today = _day(0)
    for offset, eq in [(-5, 98_000.0), (-4, 101_000.0), (-3, 99_500.0), (-2, 100_000.0), (-1, 100_000.0)]:
        _seed_snapshot(session, t.id, _day(offset), total=eq, paper=eq, drawdown_pct=0.0)
    # Pre-reset snapshot for today (stale 100k peak row) must be refreshed, not double-counted
    _seed_snapshot(session, t.id, today, total=100_000.0, paper=100_000.0, drawdown_pct=0.0)
    session.commit()

    reset = asyncio.run(
        PaperBrokerService().reset_account(
            session, tenant_id=t.id, starting_equity=1000.0, clear_positions=True, updated_by="pytest"
        )
    )
    assert reset["equity"] == 1000.0

    _add_closed_paper(session, t.id, -100.0)
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    s = ov["summary"]
    curve = ov["equity_curve"]

    assert s["paper_equity_usd"] == 900.0
    assert s["total_equity_usd"] == 900.0
    assert 9.5 <= s["drawdown_pct"] <= 10.01
    assert s["max_drawdown_pct"] >= s["drawdown_pct"]
    assert s["daily_pnl_usd"] == -100.0

    assert len(curve) >= 1
    assert all(p["total_equity_usd"] <= 1000.0 for p in curve)
    assert all(p["drawdown_pct"] >= 0.0 for p in curve)
    assert all(p["drawdown_pct"] < 20.0 for p in curve)
    assert abs(curve[-1]["drawdown_pct"] - s["drawdown_pct"]) < 1e-6

    # DB column keeps signed value for alert_engine_service abs() compatibility
    snap = session.query(PortfolioEquitySnapshot).filter_by(tenant_id=t.id, snapshot_date=today).one()
    assert -10.01 <= snap.drawdown_pct <= -9.5


def test_legacy_starting_equity_fallback_excludes_pre_setting_snapshots(session):
    t = _make_tenant(session)
    for offset in (-4, -3, -2, -1):
        _seed_snapshot(session, t.id, _day(offset), total=100_000.0, paper=100_000.0)
    session.commit()

    # Simulate a capital change that happened before regime markers existed:
    # only paper_account.starting_equity exists, written just now.
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=1000.0)
    session.commit()
    key = f"paper_account.starting_equity.tenant.{t.id}"
    assert session.query(SystemSetting).filter_by(key=key).first() is not None
    assert PaperBrokerService.get_equity_regime(session, tenant_id=t.id) is not None
    assert "paper_account.regime.tenant." not in {
        r.key for r in session.query(SystemSetting).filter(SystemSetting.key.like("paper_account.regime%")).all()
        if r.key.endswith(f".{t.id}")
    }

    _add_closed_paper(session, t.id, -80.0)
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    s = ov["summary"]
    assert s["paper_equity_usd"] == 920.0
    assert 7.95 <= s["drawdown_pct"] <= 8.05
    assert s["daily_pnl_usd"] == -80.0
    assert all(p["total_equity_usd"] < 2000.0 for p in ov["equity_curve"])


def test_account_mode_separates_paper_and_broker_drawdown_and_curve(session):
    t = _make_tenant(session)
    start_dt = datetime.now(timezone.utc) - timedelta(days=3)
    SystemSettingsService().upsert(
        session,
        f"paper_account.regime.tenant.{t.id}",
        {
            "started_at": start_dt.isoformat(),
            "start_date": start_dt.strftime("%Y-%m-%d"),
            "base_equity": 1000.0,
            "starting_equity": 1000.0,
        },
        "trading",
        updated_by="pytest",
    )
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=1000.0)
    session.flush()

    _seed_snapshot(session, t.id, _day(-2), total=20_000.0, paper=1050.0, broker=20_000.0)
    _seed_snapshot(session, t.id, _day(-1), total=21_000.0, paper=1020.0, broker=21_000.0)
    _add_closed_paper(session, t.id, -50.0)  # paper equity = 950
    session.commit()

    brokers = [{"provider": "okx", "equity": 20_000.0, "currency": "USD"}]
    paper_ov = _run_overview(session, t.id, "paper", broker_accounts=brokers)
    live_ov = _run_overview(session, t.id, "live", broker_accounts=brokers)

    ps = paper_ov["summary"]
    assert ps["total_equity_usd"] == 950.0
    assert ps["paper_equity_usd"] == 950.0
    # Paper peak = 1050 -> current drawdown = (1050 - 950) / 1050 = 9.5238%
    assert abs(ps["drawdown_pct"] - 9.524) < 0.01
    assert ps["max_drawdown_pct"] >= ps["drawdown_pct"]
    assert all(p["total_equity_usd"] <= 1050.0 for p in paper_ov["equity_curve"])
    assert any(p["date"] == start_dt.strftime("%Y-%m-%d") and p["total_equity_usd"] == 1000.0 for p in paper_ov["equity_curve"])

    ls = live_ov["summary"]
    assert ls["total_equity_usd"] == 20_000.0
    # Broker peak = 21000 -> current drawdown = (21000 - 20000) / 21000 = 4.7619%
    assert abs(ls["drawdown_pct"] - 4.762) < 0.01
    assert all(p["total_equity_usd"] in (20_000.0, 21_000.0) for p in live_ov["equity_curve"])
    assert all(p["drawdown_pct"] >= 0.0 for p in live_ov["equity_curve"])


def test_clear_positions_false_preserves_realized_and_seeds_regime_at_post_reset_equity(session):
    t = _make_tenant(session)
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=1000.0)
    _add_closed_paper(session, t.id, 200.0)
    session.commit()

    reset = asyncio.run(
        PaperBrokerService().reset_account(
            session, tenant_id=t.id, starting_equity=5000.0, clear_positions=False, updated_by="pytest"
        )
    )
    assert reset["closed_count"] == 1
    assert reset["starting_equity"] == 5000.0
    assert reset["equity"] == 5200.0
    assert reset["cleared_count"] == 0

    regime = PaperBrokerService.get_equity_regime(session, tenant_id=t.id)
    assert regime is not None and regime["base_equity"] == 5200.0

    _add_closed_paper(session, t.id, -52.0)
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    s = ov["summary"]
    assert s["paper_equity_usd"] == 5148.0
    assert abs(s["drawdown_pct"] - 1.0) < 0.01


def test_snapshot_endpoint_returns_non_negative_drawdown(client):
    with (
        patch(
            "app.services.portfolio_journal_service.BrokerExecutionService.get_overview",
            new=AsyncMock(return_value={"accounts": [], "positions": []}),
        ),
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=[])),
    ):
        r = client.post("/api/v2/journal/snapshot", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["drawdown_pct"] >= 0.0

        ov = client.get("/api/v2/journal/overview?account_mode=paper")
        assert ov.status_code == 200
        summ = ov.json()["summary"]
        assert summ["drawdown_pct"] >= 0.0
        assert summ["max_drawdown_pct"] >= summ["drawdown_pct"]
