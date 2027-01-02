"""Tests for Dashboard BFF — OverviewAggregatorService."""
import pytest
from httpx import AsyncClient, ASGITransport

# Fix SQLite ↔ JSONB compatibility (pre-existing project issue)
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
if not hasattr(SQLiteTypeCompiler, "visit_JSONB"):
    SQLiteTypeCompiler.visit_JSONB = lambda self, type_, **kw: self.visit_JSON(type_, **kw)

from app.main import app


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestDashboardBFF:
    @pytest.mark.anyio
    async def test_returns_200(self, client):
        r = await client.get("/api/overview/dashboard")
        assert r.status_code == 200

    @pytest.mark.anyio
    async def test_has_all_sections(self, client):
        data = (await client.get("/api/overview/dashboard")).json()
        for key in ("state", "reason_codes", "available_actions",
                    "account", "runtime", "risk", "system",
                    "recent_decisions", "alerts"):
            assert key in data, f"Missing key: {key}"

    @pytest.mark.anyio
    async def test_account_has_sharpe(self, client):
        data = (await client.get("/api/overview/dashboard")).json()
        assert "sharpe_ratio" in data["account"]

    @pytest.mark.anyio
    async def test_alerts_have_time(self, client):
        data = (await client.get("/api/overview/dashboard")).json()
        if data["alerts"]:
            assert "time" in data["alerts"][0]

    @pytest.mark.anyio
    async def test_state_is_valid(self, client):
        data = (await client.get("/api/overview/dashboard")).json()
        assert data["state"] in ("healthy", "warning", "blocked", "locked", "unknown")

    @pytest.mark.anyio
    async def test_reason_codes_is_list(self, client):
        data = (await client.get("/api/overview/dashboard")).json()
        assert isinstance(data["reason_codes"], list)


# ── C1: PnL / drawdown / Sharpe must be computed, never hardcoded zeros ────


def _curve(*pairs):
    return [{"date": d, "total_equity_usd": v} for d, v in pairs]


def _daily_points(values, start: str = "2026-01-01"):
    from datetime import date as _date, timedelta as _timedelta

    base = _date.fromisoformat(start)
    return [((base + _timedelta(days=i)).isoformat(), v) for i, v in enumerate(values)]


class TestPerformanceMetrics:
    def test_today_pnl_pct_measures_against_previous_close(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        curve = _curve(("2026-12-28", 100.0), ("2026-12-29", 110.0), ("2026-12-30", 121.0))
        # "today" = latest point; base = last point strictly before it.
        assert Svc._period_return_pct(
            curve, "2026-12-30", inclusive=False, max_baseline_gap_days=1
        ) == 10.0

    def test_week_pnl_pct_measures_against_cutoff_inclusively(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        curve = _curve(("2026-12-28", 100.0), ("2026-12-29", 110.0), ("2026-12-30", 121.0))
        assert Svc._period_return_pct(
            curve, "2026-12-28", inclusive=True, max_baseline_gap_days=2
        ) == 21.0

    def test_period_return_pct_is_sign_correct(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        curve = _curve(("2026-12-29", 100.0), ("2026-12-30", 90.0))
        assert Svc._period_return_pct(
            curve, "2026-12-30", inclusive=False, max_baseline_gap_days=1
        ) == -10.0

    def test_period_return_pct_is_none_when_no_baseline_exists(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        # No point far enough back → an unknown return must not be invented as a flat 0.00%.
        assert Svc._period_return_pct(
            _curve(("2026-12-30", 100.0)), "2026-12-30", inclusive=False, max_baseline_gap_days=1
        ) is None
        assert Svc._period_return_pct([], "2026-12-30", inclusive=False, max_baseline_gap_days=1) is None
        # Non-positive baseline would divide by zero / invert the sign.
        assert Svc._period_return_pct(
            _curve(("2026-12-29", 0.0), ("2026-12-30", 50.0)),
            "2026-12-30", inclusive=False, max_baseline_gap_days=1,
        ) is None

    def test_period_return_pct_is_none_when_baseline_is_too_stale(self):
        """Snapshots are only written when the journal is read, so a gap must not be
        reported as a one-day or one-week move."""
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        # The nearest earlier point is 10 days back: not "today".
        stale_today = _curve(("2026-12-20", 100.0), ("2026-12-30", 110.0))
        assert Svc._period_return_pct(
            stale_today, "2026-12-30", inclusive=False, max_baseline_gap_days=1
        ) is None
        # The nearest point at or before the 7-day cutoff is 9 days older than it: not "week".
        stale_week = _curve(("2026-12-14", 100.0), ("2026-12-30", 110.0))
        assert Svc._period_return_pct(
            stale_week, "2026-12-23", inclusive=True, max_baseline_gap_days=2
        ) is None

    def test_sharpe_ratio_is_none_with_too_few_samples(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        assert Svc._sharpe_ratio(_daily_points([100.0, 101.0, 102.0])) is None
        assert Svc._sharpe_ratio([]) is None

    def test_sharpe_ratio_is_none_when_returns_are_flat(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        assert Svc._sharpe_ratio(_daily_points([100.0] * 60)) is None

    def test_sharpe_ratio_computed_with_enough_samples(self):
        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        values = [100.0 * (1.001 ** i) * (1.0 + (0.002 if i % 2 else -0.002))
                  for i in range(60)]
        sharpe = Svc._sharpe_ratio(_daily_points(values))
        assert sharpe is not None
        assert isinstance(sharpe, float)

    def test_sharpe_ratio_skips_multi_day_gaps(self):
        """Snapshots are only written when the journal is read, so a pair of rows several
        days apart is a multi-day return; annualizing it as one day inflates the ratio."""
        from datetime import date as _date, timedelta as _timedelta

        from app.services.overview_aggregator import OverviewAggregatorService as Svc

        values = [100.0 * (1.001 ** i) * (1.0 + (0.002 if i % 2 else -0.002))
                  for i in range(40)]
        dense = _daily_points(values)
        base_sharpe = Svc._sharpe_ratio(dense)
        assert base_sharpe is not None

        # A jump across a 10-day gap adds no daily return at all.
        last_date, last_val = dense[-1]
        gapped = dense + [
            ((_date.fromisoformat(last_date) + _timedelta(days=10)).isoformat(), last_val * 3.0)
        ]
        assert Svc._sharpe_ratio(gapped) == base_sharpe

        # A series whose every pair is 5 days apart has no daily returns at all.
        start = _date(2026, 1, 1)
        sparse = [
            ((start + _timedelta(days=5 * i)).isoformat(), 100.0 * (1.001 ** i))
            for i in range(60)
        ]
        assert Svc._sharpe_ratio(sparse) is None

    def test_fetch_performance_derives_metrics_from_journal(self, session, monkeypatch):
        """Before: `_fetch_account` returned literal 0.0 for all four metrics."""
        import asyncio

        from app.services import portfolio_journal_service as pjs
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_get_overview(self, db, *, tenant_id, account_mode="all",
                                     include_correlation=True, persist_snapshot=True):
            return {
                "summary": {"max_drawdown_pct": 12.5},
                "equity_curve": [
                    {"date": "2026-12-22", "total_equity_usd": 100.0},
                    {"date": "2026-12-23", "total_equity_usd": 100.0},
                    {"date": "2026-12-29", "total_equity_usd": 100.0},
                    {"date": "2026-12-30", "total_equity_usd": 110.0},
                ],
            }

        monkeypatch.setattr(pjs.PortfolioJournalService, "get_overview", _fake_get_overview)
        perf = asyncio.run(
            OverviewAggregatorService()._fetch_performance(db=session, tenant_id=None)
        )

        assert perf["today_pnl_pct"] == 10.0
        # 7 days before 2026-12-30 is 2026-12-23 (inclusive) → base 100.0.
        assert perf["week_pnl_pct"] == 10.0
        assert perf["max_drawdown_pct"] == 12.5
        assert perf["today_pnl_known"] is True
        assert perf["week_pnl_known"] is True
        assert perf["max_drawdown_known"] is True
        # Only 3 daily returns → Sharpe is undefined, not 0.0.
        assert perf["sharpe_ratio"] is None

    def test_fetch_performance_flags_unknown_returns(self, session, monkeypatch):
        """A single equity point has no baseline, so today's return is unknown — not 0.00%."""
        import asyncio

        from app.services import portfolio_journal_service as pjs
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_get_overview(self, db, *, tenant_id, account_mode="all",
                                     include_correlation=True, persist_snapshot=True):
            return {
                "summary": {"max_drawdown_pct": None},
                "equity_curve": [{"date": "2026-12-30", "total_equity_usd": 100.0}],
            }

        monkeypatch.setattr(pjs.PortfolioJournalService, "get_overview", _fake_get_overview)
        perf = asyncio.run(
            OverviewAggregatorService()._fetch_performance(db=session, tenant_id=None)
        )
        assert perf["today_pnl_known"] is False
        assert perf["week_pnl_known"] is False
        assert perf["max_drawdown_known"] is False

    def test_fetch_performance_flags_returns_across_a_snapshot_gap(self, session, monkeypatch):
        """A journal that was not read for days must not turn a multi-day move into today's PnL."""
        import asyncio

        from app.services import portfolio_journal_service as pjs
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_get_overview(self, db, *, tenant_id, account_mode="all",
                                     include_correlation=True, persist_snapshot=True):
            return {
                "summary": {"max_drawdown_pct": 0.0},
                "equity_curve": [
                    {"date": "2026-12-10", "total_equity_usd": 100.0},
                    {"date": "2026-12-30", "total_equity_usd": 110.0},
                ],
            }

        monkeypatch.setattr(pjs.PortfolioJournalService, "get_overview", _fake_get_overview)
        perf = asyncio.run(
            OverviewAggregatorService()._fetch_performance(db=session, tenant_id=None)
        )
        assert perf["today_pnl_known"] is False
        assert perf["week_pnl_known"] is False
        # The placeholder stays numeric for strict clients, and the drawdown was published.
        assert perf["today_pnl_pct"] == 0.0
        assert perf["week_pnl_pct"] == 0.0
        assert perf["max_drawdown_known"] is True

    def test_fetch_performance_falls_back_to_safe_defaults(self, session, monkeypatch):
        import asyncio

        from app.services import portfolio_journal_service as pjs
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _boom(self, db, *, tenant_id, account_mode="all", include_correlation=True,
                        persist_snapshot=True):
            raise RuntimeError("journal unavailable")

        monkeypatch.setattr(pjs.PortfolioJournalService, "get_overview", _boom)
        perf = asyncio.run(
            OverviewAggregatorService()._fetch_performance(db=session, tenant_id=None)
        )
        assert perf == {
            "today_pnl_pct": 0.0,
            "week_pnl_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe_ratio": None,
            "today_pnl_known": False,
            "week_pnl_known": False,
            "max_drawdown_known": False,
        }

    def test_fetch_performance_never_writes_a_snapshot(self, session, monkeypatch):
        """A dashboard GET must not take the database write lock to refresh the daily snapshot."""
        import asyncio

        from app.services import portfolio_journal_service as pjs
        from app.services.overview_aggregator import OverviewAggregatorService

        seen: dict = {}

        async def _fake_get_overview(self, db, *, tenant_id, account_mode="all",
                                     include_correlation=True, persist_snapshot=True):
            seen["persist_snapshot"] = persist_snapshot
            return {
                "summary": {"max_drawdown_pct": 0.0},
                "equity_curve": [
                    {"date": "2026-12-29", "total_equity_usd": 100.0},
                    {"date": "2026-12-30", "total_equity_usd": 100.0},
                ],
            }

        monkeypatch.setattr(pjs.PortfolioJournalService, "get_overview", _fake_get_overview)
        asyncio.run(OverviewAggregatorService()._fetch_performance(db=session, tenant_id=None))
        assert seen["persist_snapshot"] is False


# ── M1: an unavailable risk budget must be flagged unknown, never 0 or 100 ───


class TestUnknownRiskBudget:
    def test_fetch_risk_flags_unknown_when_no_payload(self):
        """Before: defaulted to 100.0, i.e. a fabricated full budget."""
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=987654))
        assert risk["daily_loss_remaining_known"] is False
        assert risk["weekly_loss_remaining_known"] is False

    def test_fetch_risk_projects_firewall_guards(self, monkeypatch):
        """The dashboard block is a projection of the firewall view `/api/risk/overview` renders.

        It used to read a ``global_risk_state`` runtime record that nothing in the codebase
        writes, so whatever it displayed was fabricated rather than measured.
        """
        import asyncio

        from app.services.bff.risk_aggregator import RiskAggregator
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_overview(self, account_id="default", db=None, tenant_id=None):
            return {
                "state": "normal",
                "reason_codes": [],
                "emergency_locked": False,
                "guards": [
                    {"key": "daily_loss", "remaining_pct": 0.425},
                    {"key": "weekly_loss", "remaining_pct": 0.8},
                ],
            }

        monkeypatch.setattr(RiskAggregator, "overview", _fake_overview)
        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=1))

        # Guard budgets are fractions of the limit; this block is a 0-100 percentage.
        assert risk["daily_loss_remaining_pct"] == pytest.approx(42.5)
        assert risk["weekly_loss_remaining_pct"] == pytest.approx(80.0)
        assert risk["daily_loss_remaining_known"] is True
        assert risk["weekly_loss_remaining_known"] is True
        assert risk["global_state"] == "normal"
        assert risk["reason_codes"] == []
        assert risk["emergency_locked"] is False
        assert risk["emergency_locked_known"] is True

    def test_fetch_risk_flags_unmeasurable_guard(self, monkeypatch):
        """An unverifiable guard is flagged unknown — never a fabricated 0 or 100."""
        import asyncio

        from app.services.bff.risk_aggregator import RiskAggregator
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_overview(self, account_id="default", db=None, tenant_id=None):
            return {
                "state": "reject_order",
                "reason_codes": ["account_equity_unavailable"],
                "emergency_locked": False,
                "guards": [
                    {"key": "daily_loss", "remaining_pct": None},
                    {"key": "weekly_loss", "remaining_pct": None},
                ],
            }

        monkeypatch.setattr(RiskAggregator, "overview", _fake_overview)
        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=1))

        assert risk["daily_loss_remaining_known"] is False
        assert risk["weekly_loss_remaining_known"] is False
        assert risk["global_state"] == "blocked"
        assert risk["reason_codes"] == ["account_equity_unavailable"]

    def test_derive_state_refuses_healthy_for_unverified_risk(self):
        """A risk block that was never read is not "all clear"."""
        from app.services.overview_aggregator import OverviewAggregatorService

        state, reasons = OverviewAggregatorService._derive_state(
            {"global_state": "unknown", "reason_codes": []},
            {"freqtrade_state": "connected"},
        )
        assert state == "warning"
        assert reasons == ["risk_state_unknown"]

    def test_derive_state_carries_firewall_reason(self):
        from app.services.overview_aggregator import OverviewAggregatorService

        state, reasons = OverviewAggregatorService._derive_state(
            {"global_state": "blocked", "reason_codes": ["daily_loss_limit_reached"]},
            {"freqtrade_state": "connected"},
        )
        assert state == "blocked"
        assert reasons == ["daily_loss_limit_reached"]

    def test_default_risk_reports_unknown_budget(self):
        from app.services.overview_aggregator import OverviewAggregatorService

        risk = OverviewAggregatorService._default_risk()
        assert risk["daily_loss_remaining_known"] is False
        assert risk["weekly_loss_remaining_known"] is False

    def test_empty_dashboard_reports_unknown_budget(self):
        """Before: 0.0, which reads as a fully exhausted daily-loss budget."""
        from app.routers.overview import _empty_dashboard

        body = _empty_dashboard("RuntimeError")
        assert body["risk"]["daily_loss_remaining_known"] is False
        assert body["risk"]["weekly_loss_remaining_known"] is False
        assert body["account"]["sharpe_ratio"] is None

    def test_empty_dashboard_keeps_risk_fields_decodable(self):
        """The shared Swift models decode these as non-optional numbers and bools, so the wire
        must never carry null — an unknown reading is expressed by the `*_known` flags instead."""
        from app.routers.overview import _empty_dashboard

        risk = _empty_dashboard("RuntimeError")["risk"]
        assert isinstance(risk["daily_loss_remaining_pct"], float)
        assert isinstance(risk["weekly_loss_remaining_pct"], float)
        assert isinstance(risk["emergency_locked"], bool)

    @pytest.mark.anyio
    async def test_dashboard_unavailable_path_flags_unknown_budget(self, client, monkeypatch):
        async def _boom(self, db=None, tenant_id=None):
            raise RuntimeError("aggregator exploded")

        monkeypatch.setattr(
            "app.services.overview_aggregator.OverviewAggregatorService.aggregate", _boom
        )
        r = await client.get("/api/overview/dashboard")
        assert r.status_code == 200
        data = r.json()
        assert data["state"] == "data_source_unavailable"
        assert data["risk"]["daily_loss_remaining_known"] is False
        assert data["risk"]["weekly_loss_remaining_known"] is False
        assert data["account"]["sharpe_ratio"] is None



# ── An unverified firewall is not a "normal" one ─────────────────────────────


class TestUnverifiedFirewallDisplayState:
    """A firewall that could not measure a guard enforces none of them, so a display
    state of "normal" would claim a clear defence line nobody verified."""

    @staticmethod
    def _fake_overview(guards):
        async def _overview(self, account_id="default", db=None, tenant_id=None):
            return {
                "state": "normal",
                "reason_codes": [],
                "emergency_locked": False,
                "guards": guards,
            }

        return _overview

    def test_unavailable_guards_are_not_a_normal_defence_line(self, monkeypatch):
        import asyncio

        from app.services.bff.risk_aggregator import RiskAggregator
        from app.services.overview_aggregator import OverviewAggregatorService

        monkeypatch.setattr(
            RiskAggregator,
            "overview",
            self._fake_overview(
                [
                    {
                        "key": "daily_loss",
                        "remaining_pct": None,
                        "status": "unavailable",
                        "reason_codes": ["account_risk_unverified"],
                    },
                    {
                        "key": "weekly_loss",
                        "remaining_pct": None,
                        "status": "unavailable",
                        "reason_codes": ["account_risk_unverified"],
                    },
                ]
            ),
        )
        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=1))

        assert risk["global_state"] == "unknown"
        assert "account_risk_unverified" in risk["reason_codes"]

    def test_measured_guards_stay_normal(self, monkeypatch):
        import asyncio

        from app.services.bff.risk_aggregator import RiskAggregator
        from app.services.overview_aggregator import OverviewAggregatorService

        monkeypatch.setattr(
            RiskAggregator,
            "overview",
            self._fake_overview(
                [
                    {"key": "daily_loss", "remaining_pct": 0.5, "status": "healthy", "reason_codes": []},
                    {"key": "weekly_loss", "remaining_pct": 0.9, "status": "healthy", "reason_codes": []},
                ]
            ),
        )
        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=1))

        assert risk["global_state"] == "normal"
        assert risk["reason_codes"] == []

    def test_global_status_reports_unknown_risk_state(self, monkeypatch):
        import asyncio

        from app.services.bff.risk_aggregator import RiskAggregator
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_system(self, db=None, tenant_id=None):
            return {
                "reason_codes": [],
                "freqtrade_state": "connected",
                "fast_track_latency_ms": 1,
                "redis_rtt_ms": 1,
                "exchange_state": "healthy",
            }

        monkeypatch.setattr(OverviewAggregatorService, "_fetch_system", _fake_system)
        monkeypatch.setattr(
            RiskAggregator,
            "overview",
            self._fake_overview(
                [
                    {
                        "key": "daily_loss",
                        "remaining_pct": None,
                        "status": "unavailable",
                        "reason_codes": ["account_risk_unverified"],
                    }
                ]
            ),
        )
        status = asyncio.run(OverviewAggregatorService().global_status(tenant_id=4325))

        assert status["risk_state"] == "unknown"
        assert "account_risk_unverified" in status["reason_codes"]


# ── D4: emergency_locked must reflect genuine locks, never "not_live" ─────────


class TestEmergencyLocked:
    def test_fetch_risk_reports_manual_block_as_locked(self):
        """POST /api/v2/emergency/stop engages the persistent manual block; the
        dashboard used to report emergency_locked=False after a real stop."""
        import asyncio

        from app.services.account_risk_firewall import AccountRiskFirewall
        from app.services.overview_aggregator import OverviewAggregatorService

        AccountRiskFirewall.activate_manual_block("emergency_stop_test", tenant_id=4321)
        try:
            risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=4321))
        finally:
            AccountRiskFirewall.deactivate_manual_block(tenant_id=4321)

        assert risk["emergency_locked"] is True
        assert risk["global_state"] == "blocked"
        assert "manual_block_active" in risk["reason_codes"]

    def test_fetch_risk_reports_kill_switch_as_locked(self):
        import asyncio

        from app.services.account_risk_firewall import AccountRiskFirewall
        from app.services.overview_aggregator import OverviewAggregatorService

        firewall = AccountRiskFirewall()
        asyncio.run(firewall.activate_kill_switch("tenant:4322", tenant_id=4322))
        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=4322))

        assert risk["emergency_locked"] is True
        assert risk["global_state"] == "blocked"
        assert "kill_switch_active" in risk["reason_codes"]

    def test_fetch_risk_reports_not_locked_without_any_lock(self):
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        risk = asyncio.run(OverviewAggregatorService()._fetch_risk(tenant_id=4323))
        assert risk["emergency_locked"] is False

    def test_global_status_reports_emergency_locked_for_manual_block(self, monkeypatch):
        import asyncio

        from app.services.account_risk_firewall import AccountRiskFirewall
        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_system(self, db=None, tenant_id=None):
            return {"reason_codes": [], "freqtrade_state": "connected", "fast_track_latency_ms": 1,
                    "redis_rtt_ms": 1, "exchange_state": "healthy"}

        monkeypatch.setattr(OverviewAggregatorService, "_fetch_system", _fake_system)
        AccountRiskFirewall.activate_manual_block("emergency_stop_test", tenant_id=4324)
        try:
            status = asyncio.run(OverviewAggregatorService().global_status(tenant_id=4324))
        finally:
            AccountRiskFirewall.deactivate_manual_block(tenant_id=4324)

        assert status["emergency_locked"] is True
        assert status["system_state"] == "EMERGENCY_LOCKED"
        assert "manual_block_active" in status["reason_codes"]

    def test_empty_dashboard_reports_unknown_lock_state(self):
        from app.routers.overview import _empty_dashboard

        body = _empty_dashboard("RuntimeError")
        # A bool placeholder for every client; the flag carries the "cannot be determined" truth.
        assert body["risk"]["emergency_locked"] is False
        assert body["risk"]["emergency_locked_known"] is False

    @pytest.mark.anyio
    async def test_dashboard_unavailable_path_reports_real_lock_state(self, client, monkeypatch):
        from app.services.account_risk_firewall import AccountRiskFirewall

        async def _boom(self, db=None, tenant_id=None):
            raise RuntimeError("aggregator exploded")

        monkeypatch.setattr(
            "app.services.overview_aggregator.OverviewAggregatorService.aggregate", _boom
        )
        AccountRiskFirewall.activate_manual_block("emergency_stop_test")
        try:
            r = await client.get("/api/overview/dashboard")
        finally:
            AccountRiskFirewall.deactivate_manual_block()

        assert r.status_code == 200
        assert r.json()["risk"]["emergency_locked"] is True


# ── M2: unread runtime counts must be flagged unknown, never reported as zero ─


class TestRuntimeCounts:
    def test_default_runtime_flags_unknown_counts(self):
        from app.services.overview_aggregator import OverviewAggregatorService

        runtime = OverviewAggregatorService._default_runtime()
        assert runtime["counts_known"] is False

    def test_empty_dashboard_flags_unknown_counts(self):
        from app.routers.overview import _empty_dashboard

        assert _empty_dashboard("RuntimeError")["runtime"]["counts_known"] is False

    def test_empty_global_status_flags_unknown_position_count(self):
        from app.routers.overview import _empty_global_status

        status = _empty_global_status("RuntimeError")
        assert status["open_positions"] == 0
        assert status["open_positions_known"] is False

    def test_global_status_reports_the_real_position_count(self, monkeypatch):
        """Before: `open_positions` was a hardcoded 0, so the dock could never show that
        positions were open and the status bar always claimed an empty book."""
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_system(self, db=None, tenant_id=None):
            return {"reason_codes": [], "freqtrade_state": "connected", "fast_track_latency_ms": 1,
                    "redis_rtt_ms": 1, "exchange_state": "healthy"}

        async def _fake_runtime(self, db=None, tenant_id=None):
            return {"running_strategies": 2, "open_positions": 3,
                    "pending_orders": 1, "reconciling_count": 0, "counts_known": True}

        monkeypatch.setattr(OverviewAggregatorService, "_fetch_system", _fake_system)
        monkeypatch.setattr(OverviewAggregatorService, "_fetch_runtime", _fake_runtime)

        status = asyncio.run(OverviewAggregatorService().global_status(tenant_id=5501))
        assert status["open_positions"] == 3
        assert status["open_positions_known"] is True

    def test_global_status_flags_unknown_position_count(self, monkeypatch):
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        async def _fake_system(self, db=None, tenant_id=None):
            return {"reason_codes": [], "freqtrade_state": "connected", "fast_track_latency_ms": 1,
                    "redis_rtt_ms": 1, "exchange_state": "healthy"}

        async def _boom_runtime(self, db=None, tenant_id=None):
            return OverviewAggregatorService._default_runtime()

        monkeypatch.setattr(OverviewAggregatorService, "_fetch_system", _fake_system)
        monkeypatch.setattr(OverviewAggregatorService, "_fetch_runtime", _boom_runtime)

        status = asyncio.run(OverviewAggregatorService().global_status(tenant_id=5502))
        assert status["open_positions"] == 0
        assert status["open_positions_known"] is False


# ── M3: paper engines and paper positions are real counts, not an implied zero ──


class TestRuntimeCountsIncludePaper:
    """Before: only live ``StrategyRun`` and ``ExecutionOrder`` rows were counted, so a tenant's
    own running dry-runs and open paper positions rendered as "0 运行 · 0 持仓"."""

    @staticmethod
    def _seed(session, *, exchange: str, paper_open: int) -> int:
        from app.domain.paper_signal import PaperSignalPosition
        from app.domain.signal import SignalIdentity
        from app.models.dryrun import DryRunRun
        from app.models.tenant import Tenant

        tenant = Tenant(slug="runtime-paper", name="Runtime Paper")
        sig = SignalIdentity()
        session.add_all([tenant, sig])
        session.flush()
        session.add(
            DryRunRun(
                tenant_id=tenant.id, strategy_id=1, status="running", exchange=exchange,
            )
        )
        for _ in range(paper_open):
            session.add(
                PaperSignalPosition(
                    tenant_id=tenant.id, signal_id=sig.id, symbol="BTC/USDT",
                    source_type="paper", side="long", entry_price=100.0,
                    current_price=100.0, size_usdt=100.0, status="open",
                )
            )
        session.commit()
        return tenant.id

    def test_native_paper_run_counts_engine_and_positions(self, session):
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        tenant_id = self._seed(session, exchange="paper_native", paper_open=2)
        runtime = asyncio.run(
            OverviewAggregatorService()._fetch_runtime(db=session, tenant_id=tenant_id)
        )
        assert runtime["counts_known"] is True
        assert runtime["running_strategies"] == 1
        assert runtime["running_paper"] == 1
        assert runtime["running_live"] == 0
        assert runtime["open_positions"] == 2
        assert runtime["open_paper"] == 2
        assert runtime["open_live"] == 0
        assert runtime["open_positions_partial"] is False

    def test_container_run_marks_position_count_partial(self, session):
        """Its trades live inside Freqtrade, which no table mirrors: the count is a lower bound."""
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        tenant_id = self._seed(session, exchange="binance", paper_open=0)
        runtime = asyncio.run(
            OverviewAggregatorService()._fetch_runtime(db=session, tenant_id=tenant_id)
        )
        assert runtime["running_paper"] == 1
        assert runtime["open_positions"] == 0
        assert runtime["open_positions_partial"] is True

    def test_another_tenants_rows_are_not_counted(self, session):
        import asyncio

        from app.services.overview_aggregator import OverviewAggregatorService

        self._seed(session, exchange="paper_native", paper_open=1)
        runtime = asyncio.run(
            OverviewAggregatorService()._fetch_runtime(db=session, tenant_id=987654)
        )
        assert runtime["running_strategies"] == 0
        assert runtime["open_positions"] == 0
        assert runtime["open_positions_partial"] is False

    def test_default_runtime_keeps_the_new_keys(self):
        from app.services.overview_aggregator import OverviewAggregatorService

        runtime = OverviewAggregatorService._default_runtime()
        assert runtime["running_live"] == 0
        assert runtime["running_paper"] == 0
        assert runtime["open_live"] == 0
        assert runtime["open_paper"] == 0
        assert runtime["open_positions_partial"] is False
