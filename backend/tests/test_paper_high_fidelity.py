"""Unit & integration tests for the high-fidelity internal Paper Ledger simulation engine."""
from __future__ import annotations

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
