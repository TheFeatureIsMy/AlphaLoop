"""Regression tests for portfolio drawdown regimes, sign conventions, and account-mode separation."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import SignalIdentity, SignalPayload
from app.models.system_settings import SystemSetting
from app.models.tenant import Tenant
from app.models.v3_execution import PortfolioEquitySnapshot, TradeJournalEntry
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


# ── C5: the unified ("all") view must not silently drop the paper account ───


def test_all_mode_total_equity_is_broker_plus_paper(session):
    """Before: `total_equity_usd` was the persisted broker-preferred value, so a
    funded broker account hid the paper account entirely (20,000 vs 21,050)."""
    t = _make_tenant(session)
    _seed_snapshot(session, t.id, _day(-2), total=20_000.0, paper=1_050.0, broker=20_000.0)
    _seed_snapshot(session, t.id, _day(-1), total=21_000.0, paper=1_020.0, broker=21_000.0)
    session.commit()

    brokers = [{"provider": "okx", "equity": 20_000.0, "currency": "USD"}]
    ov = _run_overview(session, t.id, "all", broker_accounts=brokers)

    by_date = {row["date"]: row for row in ov["equity_curve"]}
    assert by_date[_day(-2)]["total_equity_usd"] == 21_050.0
    assert by_date[_day(-1)]["total_equity_usd"] == 22_020.0

    # Every point keeps exposing both components so clients can still split them.
    for row in ov["equity_curve"]:
        assert row["total_equity_usd"] == round(
            float(row["broker_equity_usd"] or 0.0) + float(row["paper_equity_usd"] or 0.0), 2
        )

    summary = ov["summary"]
    assert summary["total_equity_usd"] == round(
        float(summary["broker_equity_usd"] or 0.0) + float(summary["paper_equity_usd"] or 0.0), 2
    )

    # The persisted column keeps its legacy meaning so history stays comparable.
    legacy = session.query(PortfolioEquitySnapshot).filter_by(
        tenant_id=t.id, snapshot_date=_day(-2)
    ).one()
    assert legacy.total_equity_usd == 20_000.0


# ── H1: totals / win rate must aggregate ALL closed trades ──────────────────


def test_totals_and_win_rate_cover_all_closed_trades(session):
    """Before: `total_pnl` / `win_rate_pct` were derived from the `.limit(150)`
    display list, so 160 closed trades reported only 150."""
    t = _make_tenant(session)
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=1_000_000.0)
    for _ in range(100):
        _add_closed_paper(session, t.id, 10.0)
    for _ in range(60):
        _add_closed_paper(session, t.id, -5.0)
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    summary = ov["summary"]

    assert summary["closed_trades"] == 160
    assert summary["total_realized_pnl_usd"] == 700.0
    assert summary["win_rate_pct"] == 62.5
    # The display list is still capped for payload size.
    assert len(ov["trades"]) <= 100


# ── H2: R-multiple must use the initial stop, not the ratcheted one ─────────


def _add_closed_paper_with_stop(
    session,
    tenant_id: int,
    *,
    entry: float,
    stop_loss: float,
    pnl_pct: float,
    signal_stop=None,
) -> PaperSignalPosition:
    sig = SignalIdentity()
    session.add(sig)
    session.flush()
    if signal_stop is not None:
        session.add(SignalPayload(signal_id=sig.id, trigger_condition={"stop_loss": signal_stop}))
    pos = PaperSignalPosition(
        tenant_id=tenant_id,
        signal_id=sig.id,
        symbol="BTC/USDT",
        source_type="paper",
        side="long",
        entry_price=entry,
        current_price=entry,
        exit_price=round(entry * (1 + pnl_pct / 100.0), 6),
        exit_reason="trailing_stop",
        size_usdt=10_000.0,
        status="closed",
        stop_loss=stop_loss,
        pnl_pct=pnl_pct,
        pnl_usdt=round(10_000.0 * pnl_pct / 100.0, 2),
        closed_at=datetime.now(timezone.utc),
    )
    session.add(pos)
    session.flush()
    return pos


def test_r_multiple_uses_initial_stop_from_signal_payload(session):
    """Before: risk came from the trailing-ratcheted `stop_loss` (51,000 above a
    50,000 entry), so a 2% "risk" was invented and R was doubled to 4.0."""
    t = _make_tenant(session)
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=100_000.0)
    _add_closed_paper_with_stop(
        session, t.id,
        entry=50_000.0, stop_loss=51_000.0, pnl_pct=8.0, signal_stop=48_000.0,
    )
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    # Initial risk = |50,000 - 48,000| / 50,000 = 4% → 8% / 4% = 2.0R
    assert ov["trades"][0]["r_multiple"] == 2.0


def test_r_multiple_replays_percentage_stop_from_signal_payload(session):
    t = _make_tenant(session)
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=100_000.0)
    _add_closed_paper_with_stop(
        session, t.id,
        entry=50_000.0, stop_loss=51_000.0, pnl_pct=6.0, signal_stop="3%",
    )
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    # "3%" replays to 48,500 → risk 3% → 6% / 3% = 2.0R
    assert ov["trades"][0]["r_multiple"] == 2.0


def test_r_multiple_is_none_when_initial_stop_is_unrecoverable(session):
    """No signal payload and the stored stop already sits above entry: the initial
    risk cannot be recovered, so no R-multiple is invented."""
    t = _make_tenant(session)
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=100_000.0)
    _add_closed_paper_with_stop(
        session, t.id, entry=50_000.0, stop_loss=51_000.0, pnl_pct=8.0,
    )
    session.commit()

    ov = _run_overview(session, t.id, "paper")
    assert ov["trades"][0]["r_multiple"] is None



# ── D2: aggregates must cover EVERY closed row, not just the display window ──────

def _add_journal(session, tenant_id: int, ref: str, pnl_usd: float, closed_at: datetime) -> None:
    session.add(
        TradeJournalEntry(
            tenant_id=tenant_id,
            trade_ref=ref,
            account_mode="live",
            symbol="BTC/USDT",
            side="long",
            entry_price=50_000.0,
            exit_price=50_000.0 + pnl_usd,
            pnl_usd=pnl_usd,
            pnl_pct=round(pnl_usd / 500.0, 4),
            closed_at=closed_at,
        )
    )


def test_calendar_and_source_aggregates_cover_more_than_200_journal_rows(session):
    """260 journal rows: `calendar_pnl` / `source_expectancy` / summary totals must
    reflect all 260, while the displayed trade list stays capped."""
    t = _make_tenant(session)
    closed_at = datetime.now(timezone.utc)
    rows = 260
    pnls = [10.0 if i % 2 == 0 else -5.0 for i in range(rows)]
    for i, pnl in enumerate(pnls):
        _add_journal(session, t.id, f"broker:okx:{i}", pnl, closed_at)
    session.commit()

    expected_total = round(sum(pnls), 2)  # 130 * 10 - 130 * 5 = 650.0
    expected_wins = sum(1 for p in pnls if p > 0)  # 130
    assert expected_total == 650.0 and expected_wins == 130

    ov = _run_overview(session, t.id, "live")

    cal = ov["calendar_pnl"]
    assert len(cal) == 1
    assert cal[0]["trades"] == rows
    assert cal[0]["wins"] == expected_wins
    assert cal[0]["pnl_usd"] == expected_total

    src = {s["source"]: s for s in ov["source_expectancy"]}
    assert set(src) == {"live"}
    assert src["live"]["trades"] == rows
    assert src["live"]["win_rate_pct"] == 50.0
    assert src["live"]["total_pnl_usd"] == expected_total
    assert src["live"]["expectancy_usd"] == round(expected_total / rows, 2)

    summary = ov["summary"]
    assert summary["closed_trades"] == rows
    assert summary["win_rate_pct"] == 50.0
    assert summary["total_realized_pnl_usd"] == expected_total

    # Display list stays capped — the fix must not uncap the payload.
    assert len(ov["trades"]) == 100


# ── Honesty flags: an unmeasured figure must not read as a measured zero ─────


def test_live_summary_flags_an_unmeasured_broker_as_unknown(session):
    """No broker account and no ledger row: the stored 0.0 is a placeholder, so every
    live figure is flagged unknown while the numbers stay numeric for strict clients."""
    t = _make_tenant(session)
    session.commit()

    s = _run_overview(session, t.id, "live")["summary"]

    assert s["broker_equity_known"] is False
    assert s["total_equity_known"] is False
    assert s["daily_pnl_known"] is False
    assert s["drawdown_known"] is False
    assert s["total_realized_pnl_known"] is False
    assert s["broker_equity_usd"] == 0.0


def test_live_summary_with_a_measured_broker_and_a_baseline_is_known(session):
    t = _make_tenant(session)
    _seed_snapshot(session, t.id, _day(-1), total=20_000.0, paper=1_000.0, broker=20_000.0)
    session.commit()

    brokers = [{"provider": "okx", "equity": 21_000.0, "currency": "USD"}]
    s = _run_overview(session, t.id, "live", broker_accounts=brokers)["summary"]

    assert s["broker_equity_known"] is True
    assert s["total_equity_known"] is True
    assert s["daily_pnl_known"] is True
    assert s["drawdown_known"] is True
    assert s["total_realized_pnl_known"] is True


def test_live_daily_pnl_without_a_baseline_is_unknown(session):
    """A measured balance with a single snapshot has no prior day to compare against."""
    t = _make_tenant(session)
    session.commit()

    brokers = [{"provider": "okx", "equity": 21_000.0, "currency": "USD"}]
    s = _run_overview(session, t.id, "live", broker_accounts=brokers)["summary"]

    assert s["broker_equity_known"] is True
    assert s["total_equity_known"] is True
    assert s["daily_pnl_known"] is False
    assert s["drawdown_known"] is False


def test_paper_summary_stays_known(session):
    t = _make_tenant(session)
    PaperBrokerService.set_starting_equity(session, tenant_id=t.id, starting_equity=1_000.0)
    _add_closed_paper(session, t.id, -50.0)
    session.commit()

    s = _run_overview(session, t.id, "paper")["summary"]

    assert s["total_equity_known"] is True
    assert s["daily_pnl_known"] is True
    assert s["drawdown_known"] is True
    assert s["total_realized_pnl_known"] is True


# ── A failed broker read must not publish a partial balance as a measurement ──


def _run_overview_with_broker_failure(session, tenant_id: int, account_mode: str, *, errors=None):
    svc = PortfolioJournalService()
    if errors is None:
        overview = AsyncMock(side_effect=RuntimeError("broker timeout"))
    else:
        overview = AsyncMock(
            return_value={
                "accounts": [{"provider": "okx", "equity": 20_000.0, "currency": "USD"}],
                "positions": [],
                "errors": errors,
            }
        )
    with (
        patch(
            "app.services.portfolio_journal_service.BrokerExecutionService.get_overview",
            new=overview,
        ),
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=[])),
    ):
        return asyncio.run(svc.get_overview(session, tenant_id=tenant_id, account_mode=account_mode))


def test_all_mode_flags_a_failed_broker_read_as_unknown(session):
    """A broker outage used to persist broker 0.0 and publish paper-only equity as the
    unified total, with a cliff in the curve and a fabricated daily loss."""
    t = _make_tenant(session)
    _seed_snapshot(session, t.id, _day(-2), total=20_000.0, paper=1_050.0, broker=20_000.0)
    _seed_snapshot(session, t.id, _day(-1), total=21_000.0, paper=1_020.0, broker=21_000.0)
    session.commit()

    ov = _run_overview_with_broker_failure(session, t.id, "all")
    s = ov["summary"]

    assert s["total_equity_known"] is False
    assert s["broker_equity_known"] is False
    assert s["daily_pnl_known"] is False
    assert s["drawdown_known"] is False
    assert s["total_realized_pnl_known"] is False
    # The marker stays internal; clients keep receiving numeric provider balances only.
    assert "_broker_unmeasured" not in s["breakdown"]
    assert all(row["date"] != _day(0) for row in ov["equity_curve"])


def test_all_mode_flags_a_partial_broker_read_as_unknown(session):
    """One provider answering while another fails still leaves the sum short."""
    t = _make_tenant(session)
    _seed_snapshot(session, t.id, _day(-1), total=21_000.0, paper=1_020.0, broker=21_000.0)
    session.commit()

    s = _run_overview_with_broker_failure(
        session, t.id, "all", errors=[{"provider": "futu", "error": "timeout"}]
    )["summary"]

    assert s["broker_equity_known"] is False
    assert s["total_equity_known"] is False
    assert s["daily_pnl_known"] is False


def test_all_mode_with_a_measured_broker_stays_known(session):
    t = _make_tenant(session)
    _seed_snapshot(session, t.id, _day(-1), total=21_000.0, paper=1_020.0, broker=21_000.0)
    session.commit()

    brokers = [{"provider": "okx", "equity": 21_000.0, "currency": "USD"}]
    s = _run_overview(session, t.id, "all", broker_accounts=brokers)["summary"]

    assert s["broker_equity_known"] is True
    assert s["total_equity_known"] is True
    assert s["daily_pnl_known"] is True


def _run_read_only_overview(session, tenant_id: int, account_mode: str = "paper"):
    """Read the journal the way a GET that never commits must: without a snapshot write."""
    svc = PortfolioJournalService()
    with (
        patch(
            "app.services.portfolio_journal_service.BrokerExecutionService.get_overview",
            new=AsyncMock(return_value={"accounts": [], "positions": []}),
        ),
        patch("app.services.market_data_bus.market_data_bus.get_candles", new=AsyncMock(return_value=[])),
    ):
        return asyncio.run(
            svc.get_overview(
                session,
                tenant_id=tenant_id,
                account_mode=account_mode,
                persist_snapshot=False,
            )
        )


def _staged_snapshots(session) -> list:
    return [
        obj
        for obj in list(session.new) + list(session.dirty)
        if isinstance(obj, PortfolioEquitySnapshot)
    ]


def test_read_only_overview_stages_no_snapshot_write(session):
    """A read-only caller must not INSERT the daily snapshot.

    The dashboard GET never commits, so the write it used to attempt only held the
    database write lock for the rest of the request and was then rolled back.
    """
    t = _make_tenant(session)
    _seed_snapshot(session, t.id, _day(-1), total=100_000.0, paper=100_000.0)
    session.commit()
    _add_closed_paper(session, t.id, -100.0)
    session.commit()

    ov = _run_read_only_overview(session, t.id, "paper")

    assert _staged_snapshots(session) == []
    assert session.query(PortfolioEquitySnapshot).filter_by(tenant_id=t.id).count() == 1

    # The measurement is still published: today's point is fresh, not missing.
    curve = ov["equity_curve"]
    assert curve[-1]["date"] == _day(0)
    assert curve[-1]["total_equity_usd"] == 99_900.0
    assert ov["summary"]["paper_equity_usd"] == 99_900.0
    assert ov["summary"]["daily_pnl_usd"] == -100.0


def test_read_only_overview_does_not_clobber_a_stored_today_row(session):
    """A stale stored row stays untouched in the database while the response carries the
    freshly measured value exactly once."""
    t = _make_tenant(session)
    today = _day(0)
    _seed_snapshot(session, t.id, _day(-1), total=100_000.0, paper=100_000.0)
    stale = _seed_snapshot(session, t.id, today, total=100_000.0, paper=100_000.0)
    session.commit()
    _add_closed_paper(session, t.id, -100.0)
    session.commit()

    ov = _run_read_only_overview(session, t.id, "paper")

    assert _staged_snapshots(session) == []
    session.expire(stale)
    assert float(stale.paper_equity_usd) == 100_000.0

    curve = ov["equity_curve"]
    assert [row["date"] for row in curve].count(today) == 1
    assert curve[-1]["date"] == today
    assert curve[-1]["total_equity_usd"] == 99_900.0


def test_capture_without_persist_returns_an_unstaged_row(session):
    """`persist=False` returns the measurement without touching the session."""
    t = _make_tenant(session)
    session.commit()

    svc = PortfolioJournalService()
    with patch(
        "app.services.portfolio_journal_service.BrokerExecutionService.get_overview",
        new=AsyncMock(return_value={"accounts": [], "positions": []}),
    ):
        transient = asyncio.run(svc.capture_daily_snapshot(session, tenant_id=t.id, persist=False))
        persisted = asyncio.run(svc.capture_daily_snapshot(session, tenant_id=t.id))

    assert transient.id is None
    # `_in_paper_regime` reads these timestamps, so an unstaged row must carry them too.
    assert transient.created_at is not None and transient.updated_at is not None
    assert transient not in session.new
    assert (
        session.query(PortfolioEquitySnapshot)
        .filter_by(tenant_id=t.id, snapshot_date=_day(0))
        .count()
        == 1
    )
    assert persisted.snapshot_date == _day(0)
