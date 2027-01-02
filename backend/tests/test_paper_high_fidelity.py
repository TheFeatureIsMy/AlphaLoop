"""Unit & integration tests for the high-fidelity internal Paper Ledger simulation engine."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import SignalIdentity
from app.services.paper_signal_service import (
    PAPER_MAKER_FEE_RATE,
    PAPER_SLIPPAGE_RATE,
    PAPER_TAKER_FEE_RATE,
    PaperSignalService,
    _extract_post_entry_extrema,
    apply_execution_slippage,
    calc_liquidation_price,
)
from app.services.providers.categories.cex.paper import PaperBrokerService


def _make_position(
    session,
    *,
    symbol: str = "BTC/USDT",
    side: str = "long",
    entry_price: float = 100.0,
    stop_loss: float | None = 90.0,
    take_profit: float | None = 120.0,
    size_usdt: float = 1000.0,
    status: str = "open",
    source_type: str = "unified_paper:isolated:5x",
    tenant_id: int | None = 1,
    opened_at: datetime | None = None,
) -> PaperSignalPosition:
    ident = SignalIdentity()
    session.add(ident)
    session.flush()
    pos = PaperSignalPosition(
        tenant_id=tenant_id,
        signal_id=ident.id,
        symbol=symbol,
        source_type=source_type,
        side=side,
        entry_price=entry_price,
        current_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        size_usdt=size_usdt,
        status=status,
        opened_at=opened_at or datetime.now(timezone.utc),
    )
    session.add(pos)
    session.flush()
    return pos


@pytest.mark.asyncio
async def test_market_entry_slippage_and_round_trip_fees(session):
    broker = PaperBrokerService()
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 100.0}),
    ):
        opened = await broker.place_paper_order(
            session,
            tenant_id=1,
            symbol="SOL/USDT",
            side="buy",
            qty=10.0,
            order_type="market",
            stop_loss=92.0,
            take_profit=120.0,
        )
    expected_fill = apply_execution_slippage(100.0, "long", is_entry=True, is_maker=False)
    assert opened["fill_price"] == expected_fill
    assert opened["fill_price"] > 100.0

    # Immediate unrealized PnL reflects entry slippage + taker fee (strictly negative at entry quote)
    pos = session.query(PaperSignalPosition).filter_by(symbol="SOL/USDT").one()
    assert pos.pnl_usdt < 0.0

    # Close at +10% raw price (110.0) via market sell -> suffers exit slippage + taker exit fee
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 110.0}),
    ):
        closed = await broker.place_paper_order(
            session,
            tenant_id=1,
            symbol="SOL/USDT",
            side="sell",
            qty=10.0,
            order_type="market",
            reduce_only=True,
        )
    assert closed["fill_price"] == apply_execution_slippage(110.0, "long", is_entry=False, is_maker=False)
    assert closed["fill_price"] < 110.0
    # Gross ~ +$100, net after 2x5bps slippage + 2x5bps taker fees should be ~ $97.9
    assert 96.5 < closed["realized_pnl"] < 99.0


def test_intrabar_1m_wick_triggers_stop_loss_and_take_profit(session):
    svc = PaperSignalService(session)

    # 1. Long position: last price bounced back to 98, but 1m bar_low wicked to 89.5 (below SL 90)
    pos_sl = _make_position(session, symbol="ETH/USDT", side="long", entry_price=100.0, stop_loss=90.0, take_profit=120.0)
    svc.mark_to_market(pos_sl, 98.0, bar_high=101.0, bar_low=89.5)
    assert pos_sl.status == "closed"
    assert pos_sl.exit_reason == "stop_loss"
    assert pos_sl.exit_price == apply_execution_slippage(90.0, "long", is_entry=False, is_maker=False)
    assert pos_sl.pnl_usdt < -100.0  # -10% gross plus entry/exit fees & SL slippage

    # 2. Long position: last price pulled back to 112, but 1m bar_high touched TP 120.5 -> maker TP fill at 120.0
    pos_tp = _make_position(session, symbol="LINK/USDT", side="long", entry_price=100.0, stop_loss=90.0, take_profit=120.0)
    svc.mark_to_market(pos_tp, 112.0, bar_high=120.5, bar_low=101.0)
    assert pos_tp.status == "closed"
    assert pos_tp.exit_reason == "take_profit"
    assert pos_tp.exit_price == 120.0  # exact maker TP fill (0 exit slippage)
    # Gross +$200 minus 5bps entry ($0.50) minus 2bps maker exit ($0.24) = $199.26
    expected_tp_pnl = round(200.0 - 1000.0 * PAPER_TAKER_FEE_RATE - 1200.0 * PAPER_MAKER_FEE_RATE, 2)
    assert pos_tp.pnl_usdt == pytest.approx(expected_tp_pnl, abs=0.02)

    # 3. Worst-case priority: if BOTH SL and TP were touched inside the same volatile 1m bar, SL wins!
    pos_both = _make_position(session, symbol="DOGE/USDT", side="long", entry_price=100.0, stop_loss=90.0, take_profit=120.0)
    svc.mark_to_market(pos_both, 105.0, bar_high=125.0, bar_low=88.0)
    assert pos_both.status == "closed"
    assert pos_both.exit_reason == "stop_loss"


def test_intrabar_1m_wick_fills_pending_limit_order(session):
    svc = PaperSignalService(session)
    pending = _make_position(
        session,
        symbol="ARB/USDT",
        side="long",
        entry_price=95.0,
        stop_loss=88.0,
        take_profit=110.0,
        status="pending",
    )
    # Last price is 97.0 (above limit 95.0), but 1m bar_low dipped to 94.8 -> fills!
    filled = svc.evaluate_pending_order(pending, 97.0, bar_high=98.0, bar_low=94.8)
    assert filled is True
    assert pending.status == "open"
    assert pending.pnl_usdt > 0  # filled at 95, now 97


def test_isolated_liquidation_enforced_and_caps_loss_to_margin(session):
    svc = PaperSignalService(session)
    # 5x isolated LONG at 100, notional $1000 -> margin $200, liquidation price = 100 * (1 - 0.9/5) = 82.0
    pos = _make_position(
        session,
        symbol="PEPE/USDT",
        side="long",
        entry_price=100.0,
        stop_loss=None,  # no stop loss set
        take_profit=150.0,
        size_usdt=1000.0,
        source_type="unified_paper:isolated:5x",
    )
    liq_px = calc_liquidation_price("long", 100.0, 5.0)
    assert liq_px == pytest.approx(82.0)

    # Flash wick hits 81.5 while close recovers to 88 -> liquidated!
    svc.mark_to_market(pos, 88.0, bar_high=95.0, bar_low=81.5, leverage=5.0)
    assert pos.status == "closed"
    assert pos.exit_reason == "liquidation"
    assert pos.exit_price == pytest.approx(82.0)
    # Isolated margin loss capped at -$200 (-20% of notional = -100% of margin)
    assert pos.pnl_usdt == pytest.approx(-200.0, abs=0.01)


def test_perpetual_funding_rate_accrual_long_pays_and_short_receives(session):
    svc = PaperSignalService(session)
    t_open = datetime(2026, 12, 1, 7, 30, tzinfo=timezone.utc)  # just before 08:00 UTC boundary
    t_now = datetime(2026, 12, 1, 16, 10, tzinfo=timezone.utc)  # crossed 08:00 & 16:00 UTC (2 buckets)

    pos_long = _make_position(
        session,
        symbol="BTC/USDT",
        side="long",
        entry_price=100.0,
        size_usdt=10_000.0,
        opened_at=t_open,
    )
    pos_short = _make_position(
        session,
        symbol="ETH/USDT",
        side="short",
        entry_price=100.0,
        stop_loss=120.0,
        take_profit=80.0,
        size_usdt=10_000.0,
        opened_at=t_open,
    )

    # Positive funding rate +0.05% (0.0005) per 8h -> over 2 buckets = 0.10% = $10 on $10,000 notional
    funding_map = svc._accrue_funding_for_open_positions(
        [pos_long, pos_short],
        {"BTC/USDT": 100.0, "ETH/USDT": 100.0},
        tenant_id=1,
        funding_rates={"BTCUSDT": 0.0005, "ETHUSDT": 0.0005},
        now_utc=t_now,
    )
    assert funding_map[str(pos_long.id)] == pytest.approx(-10.0, abs=0.01)
    assert funding_map[str(pos_short.id)] == pytest.approx(+10.0, abs=0.01)

    # Re-running in the SAME 8h bucket must be idempotent (never double-charge!)
    funding_map_2 = svc._accrue_funding_for_open_positions(
        [pos_long, pos_short],
        {"BTC/USDT": 100.0, "ETH/USDT": 100.0},
        tenant_id=1,
        funding_rates={"BTCUSDT": 0.0005, "ETHUSDT": 0.0005},
        now_utc=t_now + timedelta(minutes=30),
    )
    assert funding_map_2[str(pos_long.id)] == pytest.approx(-10.0, abs=0.01)
    assert funding_map_2[str(pos_short.id)] == pytest.approx(+10.0, abs=0.01)

    # Mark-to-market incorporates funding into position PnL
    svc.mark_to_market(pos_long, 100.0, funding_usdt=funding_map[str(pos_long.id)])
    svc.mark_to_market(pos_short, 100.0, funding_usdt=funding_map[str(pos_short.id)])
    # Entry fee on $10k at 5bps = $5. Long = -$5 - $10 = -$15; Short = -$5 + $10 = +$5
    assert pos_long.pnl_usdt == pytest.approx(-15.0, abs=0.02)
    assert pos_short.pnl_usdt == pytest.approx(+5.0, abs=0.02)


def test_post_entry_extrema_ignores_pre_entry_wicks():
    entry_dt = datetime(2026, 12, 1, 12, 0, 30, tzinfo=timezone.utc)
    entry_ms = int(entry_dt.timestamp() * 1000)
    # Bar 1 started 30s BEFORE entry (12:00:00), Bar 2 started 30s AFTER entry (12:01:00)
    bars = [
        (entry_ms - 30_000, 50.0, 150.0),  # pre-entry extreme wick -> MUST BE IGNORED
        (entry_ms + 30_000, 99.0, 101.0),  # post-entry bar -> used
    ]
    low, high = _extract_post_entry_extrema(bars, entry_dt)
    assert low == 99.0
    assert high == 101.0


# ══════════════════════════════════════════════════════════════════════
# A1 / A2 / A3 / A4 / A5 / C2 — tenant scoping, ladder tranches, qty, funding
# ══════════════════════════════════════════════════════════════════════

def _make_closed_row(
    session,
    *,
    tenant_id: int | None = 1,
    symbol: str = "BTC/USDT",
    source_type: str = "unified_paper:isolated:5x",
    exit_reason: str = "stop_loss",
    pnl_usdt: float = 0.0,
    pnl_pct: float = 0.0,
    status: str = "closed",
    size_usdt: float = 1000.0,
    entry_price: float = 100.0,
) -> PaperSignalPosition:
    ident = SignalIdentity()
    session.add(ident)
    session.flush()
    pos = PaperSignalPosition(
        tenant_id=tenant_id,
        signal_id=ident.id,
        symbol=symbol,
        source_type=source_type,
        side="long",
        entry_price=entry_price,
        current_price=entry_price,
        size_usdt=size_usdt,
        status=status,
        exit_price=entry_price,
        exit_reason=exit_reason if status == "closed" else None,
        pnl_usdt=pnl_usdt,
        pnl_pct=pnl_pct,
        opened_at=datetime.now(timezone.utc),
        closed_at=datetime.now(timezone.utc) if status == "closed" else None,
    )
    session.add(pos)
    session.flush()
    return pos


# ── A1: summary and positions list must use the SAME tenant filter ────

def test_a1_null_tenant_row_never_leaks_into_a_tenant_ledger(session):
    """Before: list_positions/source_stats used `tenant_id == X OR tenant_id IS NULL`
    while PaperBrokerService.get_account_summary used strict equality, so the two
    views of the same book disagreed by every NULL-tenant row."""
    _make_closed_row(session, tenant_id=None, pnl_usdt=500.0, pnl_pct=50.0)
    _make_closed_row(session, tenant_id=1, pnl_usdt=-20.0, pnl_pct=-2.0)

    svc = PaperSignalService(session)
    listed = svc.list_positions(tenant_id=1)
    assert len(listed) == 1
    assert listed[0]["pnl_usdt"] == pytest.approx(-20.0)

    stats = svc.source_stats(tenant_id=1)
    assert stats["total_positions"] == 1
    assert stats["sources"][0]["total_pnl_usdt"] == pytest.approx(-20.0)

    summary = asyncio.run(PaperBrokerService().get_account_summary(session, tenant_id=1))
    assert summary["realized_pnl"] == pytest.approx(-20.0)
    assert summary["closed_count"] == 1


def test_a1_null_tenant_scope_is_strict_too(session):
    _make_closed_row(session, tenant_id=None, pnl_usdt=500.0)
    _make_closed_row(session, tenant_id=1, pnl_usdt=-20.0)

    svc = PaperSignalService(session)
    assert len(svc.list_positions(tenant_id=None)) == 1
    assert svc.source_stats(tenant_id=None)["total_positions"] == 1


# ── A2: open/close must be tenant-scoped ──────────────────────────────

def test_a2_close_position_rejects_another_tenants_position(session):
    pos = _make_position(session, tenant_id=1, symbol="ETH/USDT")
    svc = PaperSignalService(session)

    with pytest.raises(ValueError):
        svc.close_position(pos.signal_id, tenant_id=2, exit_price=110.0)
    session.refresh(pos)
    assert pos.status == "open"

    # The owning tenant can still close it.
    closed = svc.close_position(pos.signal_id, tenant_id=1, exit_price=110.0)
    assert closed.status == "closed"


def test_a2_open_from_signal_dedup_is_tenant_scoped(session):
    from app.services.signal_service import SignalService

    sig = SignalService(session).create_signal({
        "source_type": "manual",
        "symbol": "SOL/USDT",
        "direction": "long",
        "confidence": 0.8,
        "risk_level": "medium",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
        "reasoning": "tenant dedup",
    })
    svc = PaperSignalService(session)
    a = svc.open_from_signal(sig, tenant_id=1, entry_price=100.0, size_usdt=1000.0)
    b = svc.open_from_signal(sig, tenant_id=2, entry_price=100.0, size_usdt=1000.0)
    # Before: the dedup query had no tenant filter, so tenant 2 got tenant 1's row.
    assert a.id != b.id
    assert a.tenant_id == 1
    assert b.tenant_id == 2


def test_a2_close_paper_endpoint_is_tenant_scoped(client, session):
    from app.main import app as fastapi_app
    from app.security.deps import get_current_tenant_id

    pos = _make_position(session, tenant_id=1, symbol="AVAX/USDT")
    session.commit()

    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "2"
    resp = client.post(
        f"/api/v2/signals/{pos.signal_id}/close-paper",
        json={"exit_price": 110.0, "reason": "manual_close"},
    )
    # Before: the endpoint had no tenant dependency, so ANY caller could close it.
    assert resp.status_code == 404
    session.expire_all()
    assert session.get(PaperSignalPosition, pos.id).status == "open"
    assert session.get(PaperSignalPosition, pos.id).tenant_id == 1

    fastapi_app.dependency_overrides[get_current_tenant_id] = lambda: "1"
    resp_ok = client.post(
        f"/api/v2/signals/{pos.signal_id}/close-paper",
        json={"exit_price": 110.0, "reason": "manual_close"},
    )
    assert resp_ok.status_code == 200


# ── A3: ladder partial closes are not trades ──────────────────────────

def test_a3_ladder_partials_do_not_inflate_trade_count_or_win_rate(session):
    """4 profitable ladder tranches + 1 losing final close.

    Before: closed_count=5 and win_rate_pct=80.0 — a single position that ended
    at a loss was reported as an 80% win rate.
    """
    for _ in range(4):
        _make_closed_row(
            session,
            tenant_id=1,
            source_type="unified_paper:isolated:5x:partial",
            exit_reason="ladder_partial_tp",
            pnl_usdt=25.0,
            pnl_pct=2.5,
        )
    _make_closed_row(
        session,
        tenant_id=1,
        source_type="unified_paper:isolated:5x",
        exit_reason="stop_loss",
        pnl_usdt=-40.0,
        pnl_pct=-4.0,
    )

    summary = asyncio.run(PaperBrokerService().get_account_summary(session, tenant_id=1))
    assert summary["closed_count"] == 1
    assert summary["win_rate_pct"] == pytest.approx(0.0)
    # Realized cash still includes every tranche: 4*25 - 40 = 60.
    assert summary["realized_pnl"] == pytest.approx(60.0)


def test_a3_ladder_partials_excluded_from_source_stats(session):
    for _ in range(4):
        _make_closed_row(
            session,
            tenant_id=1,
            source_type="unified_paper:isolated:5x:partial",
            exit_reason="ladder_partial_tp",
            pnl_usdt=25.0,
            pnl_pct=2.5,
        )
    _make_closed_row(
        session,
        tenant_id=1,
        source_type="unified_paper:isolated:5x",
        exit_reason="stop_loss",
        pnl_usdt=-40.0,
        pnl_pct=-4.0,
    )

    stats = PaperSignalService(session).source_stats(tenant_id=1)
    assert stats["total_positions"] == 1
    by_src = {s["source_type"]: s for s in stats["sources"]}
    partial = by_src["unified_paper:isolated:5x:partial"]
    assert partial["closed"] == 0
    assert partial["wins"] == 0
    assert partial["realized_pnl_usdt"] == pytest.approx(100.0)
    final = by_src["unified_paper:isolated:5x"]
    assert final["closed"] == 1
    assert final["wins"] == 0
    assert final["realized_pnl_usdt"] == pytest.approx(-40.0)


# ── A4: response qty must match the booked notional ──────────────────

def test_a4_sub_minimum_order_reports_the_booked_quantity(session):
    broker = PaperBrokerService()
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 50000.0}),
    ):
        opened = asyncio.run(
            broker.place_paper_order(
                session,
                tenant_id=1,
                symbol="BTC/USDT",
                side="buy",
                qty=0.0001,  # $5 notional -> floored to the $10 dust minimum
                order_type="market",
            )
        )
    # Before: qty echoed the requested 0.0001 while notional_usd was 10.0, so
    # qty * fill_price ($5.00) disagreed with notional_usd ($10.00) by 2x.
    assert opened["notional_usd"] == pytest.approx(10.0)
    assert opened["requested_qty"] == pytest.approx(0.0001)
    assert opened["qty"] != pytest.approx(0.0001)
    assert opened["qty"] * opened["fill_price"] == pytest.approx(opened["notional_usd"], abs=0.01)

    pos = session.query(PaperSignalPosition).filter_by(symbol="BTC/USDT").one()
    assert pos.size_usdt == pytest.approx(10.0)


def test_a4_normal_order_quantity_is_unchanged(session):
    broker = PaperBrokerService()
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 100.0}),
    ):
        opened = asyncio.run(
            broker.place_paper_order(
                session,
                tenant_id=1,
                symbol="SOL/USDT",
                side="buy",
                qty=10.0,
                order_type="market",
            )
        )
    assert opened["qty"] == pytest.approx(10.0, rel=1e-6)
    assert opened["requested_qty"] == pytest.approx(10.0)
    assert opened["qty"] * opened["fill_price"] == pytest.approx(opened["notional_usd"], abs=0.01)


# ── A5: liquidation must settle accrued funding ──────────────────────

def test_a5_liquidation_includes_accrued_funding(session):
    svc = PaperSignalService(session)
    pos = _make_position(
        session,
        symbol="PEPE/USDT",
        side="long",
        entry_price=100.0,
        stop_loss=None,
        take_profit=150.0,
        size_usdt=1000.0,
        source_type="unified_paper:isolated:10x",
    )
    liq_px = calc_liquidation_price("long", 100.0, 10.0)
    assert liq_px == pytest.approx(91.0)

    # Short-side funding received: +$12 accrued on this position.
    svc.mark_to_market(pos, 95.0, bar_high=96.0, bar_low=90.0, leverage=10.0, funding_usdt=12.0)

    assert pos.status == "closed"
    assert pos.exit_reason == "liquidation"
    # Before: pnl_usdt was hardcoded to -isolated_margin (-100.0) and the +$12
    # funding was silently discarded.
    assert pos.pnl_usdt == pytest.approx(-100.0 + 12.0, abs=0.01)
    assert pos.pnl_pct == pytest.approx((-88.0 / 1000.0) * 100.0, abs=1e-4)


def test_a5_liquidation_without_funding_is_unchanged(session):
    svc = PaperSignalService(session)
    pos = _make_position(
        session,
        symbol="DOGE/USDT",
        side="long",
        entry_price=100.0,
        stop_loss=None,
        take_profit=150.0,
        size_usdt=1000.0,
        source_type="unified_paper:isolated:5x",
    )
    svc.mark_to_market(pos, 88.0, bar_high=95.0, bar_low=81.5, leverage=5.0)
    assert pos.exit_reason == "liquidation"
    assert pos.pnl_usdt == pytest.approx(-200.0, abs=0.01)


# ── C2: source_stats must not mix populations ─────────────────────────

def test_c2_source_stats_uses_one_population_for_counts_and_sums(session):
    _make_closed_row(session, tenant_id=1, source_type="src_a", pnl_usdt=30.0, pnl_pct=3.0)
    _make_closed_row(session, tenant_id=1, source_type="src_a", pnl_usdt=-10.0, pnl_pct=-1.0)
    _make_closed_row(session, tenant_id=1, source_type="src_a", status="open", pnl_usdt=5.0, pnl_pct=0.5)
    _make_closed_row(session, tenant_id=1, source_type="src_a", status="pending", pnl_usdt=0.0)
    _make_closed_row(session, tenant_id=1, source_type="src_a", status="cancelled", pnl_usdt=0.0)

    stats = PaperSignalService(session).source_stats(tenant_id=1)
    s = stats["sources"][0]

    # Pending / cancelled rows are excluded from every population.
    assert stats["total_positions"] == 3
    assert s["total"] == 3
    assert s["open"] == 1
    assert s["closed"] == 2
    assert s["wins"] == 1
    assert s["win_rate_pct"] == pytest.approx(50.0)
    # Realized / unrealized are now separate and honest.
    assert s["realized_pnl_usdt"] == pytest.approx(20.0)
    assert s["unrealized_pnl_usdt"] == pytest.approx(5.0)
    assert s["total_pnl_usdt"] == pytest.approx(25.0)
    # avg_pnl_pct is over CLOSED rows only.
    assert s["avg_pnl_pct"] == pytest.approx(1.0)


# ── Mark age: a row whose live quote could not be fetched must not read as live ────

def test_to_dict_reports_the_age_of_the_mark_behind_current_price(session):
    svc = PaperSignalService(session)
    pos = _make_position(session, entry_price=100.0)
    pos.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    session.flush()

    payload = svc.to_dict(pos)
    assert payload["price_age_s"] >= 600
    assert payload["price_as_of"] is not None
    # Additive only: the keys clients already decode keep their values.
    assert payload["current_price"] == 100.0
    assert payload["entry_price"] == 100.0


def test_mark_to_market_refreshes_the_mark_age_when_the_price_is_unchanged(session):
    svc = PaperSignalService(session)
    pos = _make_position(session, entry_price=100.0)
    pos.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    session.flush()

    svc.mark_to_market(pos, 100.0)
    assert svc.to_dict(pos)["price_age_s"] < 60


# ── Entry fee fidelity: a maker fill must not be re-charged as taker ────

def test_maker_filled_position_keeps_its_maker_entry_fee_on_later_marks(session):
    svc = PaperSignalService(session)
    pos = _make_position(
        session,
        symbol="ARB/USDT",
        side="long",
        entry_price=95.0,
        stop_loss=88.0,
        take_profit=110.0,
        status="pending",
    )
    assert svc.evaluate_pending_order(pos, 97.0, bar_high=98.0, bar_low=94.8) is True

    # A later mark at the fill price charges the maker fee the fill actually paid,
    # not the taker default the re-mark used to fall back to.
    svc.mark_to_market(pos, 95.0)
    assert pos.pnl_usdt == pytest.approx(-1000.0 * PAPER_MAKER_FEE_RATE, abs=0.01)


def test_maker_filled_position_keeps_its_maker_entry_fee_at_close(session):
    svc = PaperSignalService(session)
    pos = _make_position(
        session,
        symbol="ARB/USDT",
        side="long",
        entry_price=95.0,
        stop_loss=88.0,
        take_profit=110.0,
        status="pending",
    )
    assert svc.evaluate_pending_order(pos, 97.0, bar_high=98.0, bar_low=94.8) is True

    svc.mark_to_market(pos, 108.0, bar_high=110.5, bar_low=101.0)
    assert pos.status == "closed"
    assert pos.exit_reason == "take_profit"
    assert pos.exit_price == 110.0

    gross = (110.0 - 95.0) / 95.0 * 1000.0
    expected = round(
        gross - 1000.0 * PAPER_MAKER_FEE_RATE - 1000.0 * (110.0 / 95.0) * PAPER_MAKER_FEE_RATE, 2
    )
    assert pos.pnl_usdt == pytest.approx(expected, abs=0.02)
    taker_entry_variant = expected - 1000.0 * (PAPER_TAKER_FEE_RATE - PAPER_MAKER_FEE_RATE)
    assert abs(pos.pnl_usdt - taker_entry_variant) > 0.1


def test_preloaded_entry_fee_rates_are_used_by_mark_to_market(session):
    svc = PaperSignalService(session)
    pos = _make_position(session, symbol="OP/USDT", entry_price=100.0, stop_loss=None, take_profit=None)

    svc.mark_to_market(pos, 100.0, entry_fee_rates={str(pos.id): PAPER_MAKER_FEE_RATE})

    assert pos.pnl_usdt == pytest.approx(-1000.0 * PAPER_MAKER_FEE_RATE, abs=0.01)


def test_paper_broker_close_charges_the_recorded_maker_entry_fee(session):
    broker = PaperBrokerService()
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 100.0}),
    ):
        opened = asyncio.run(
            broker.place_paper_order(
                session,
                tenant_id=1,
                symbol="ARB/USDT",
                side="buy",
                qty=10.0,
                order_type="limit",
                limit_price=95.0,
            )
        )
    assert opened["status"] == "pending"

    pos = session.query(PaperSignalPosition).filter_by(symbol="ARB/USDT").one()
    assert PaperSignalService(session).evaluate_pending_order(pos, 97.0, bar_high=98.0, bar_low=94.8) is True

    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 110.0}),
    ):
        closed = asyncio.run(
            broker.place_paper_order(
                session,
                tenant_id=1,
                symbol="ARB/USDT",
                side="sell",
                qty=10.0,
                order_type="market",
                reduce_only=True,
            )
        )

    size = 950.0
    exit_px = apply_execution_slippage(110.0, "long", is_entry=False, is_maker=False)
    gross = (exit_px - 95.0) / 95.0 * size
    expected = round(
        gross - size * PAPER_MAKER_FEE_RATE - size * (exit_px / 95.0) * PAPER_TAKER_FEE_RATE, 2
    )
    assert closed["realized_pnl"] == pytest.approx(expected, abs=0.02)


def test_market_entry_still_charges_the_taker_rate_on_later_marks(session):
    broker = PaperBrokerService()
    with patch(
        "app.services.providers.categories.cex.paper.market_data_bus.get_quote",
        new=AsyncMock(return_value={"price": 100.0}),
    ):
        asyncio.run(
            broker.place_paper_order(
                session,
                tenant_id=1,
                symbol="SOL/USDT",
                side="buy",
                qty=10.0,
                order_type="market",
                stop_loss=50.0,
                take_profit=200.0,
            )
        )

    pos = session.query(PaperSignalPosition).filter_by(symbol="SOL/USDT").one()
    entry_px = pos.entry_price
    PaperSignalService(session).mark_to_market(pos, entry_px)

    assert pos.pnl_usdt == pytest.approx(-pos.size_usdt * PAPER_TAKER_FEE_RATE, abs=0.01)
