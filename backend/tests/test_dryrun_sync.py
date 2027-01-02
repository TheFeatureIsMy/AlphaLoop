"""DryRunSyncService — venue event time and idempotent re-sync.

Sync time says when this process looked, not when the trade happened, so daily and
weekly loss windows must be measured against the venue's own timestamps. Re-stamping
an already-synced trade with its venue time must not append a second copy.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ledger import ExecutionLedgerEvent
from app.services.dryrun_sync import DryRunSyncService


class _Client:
    def __init__(self, status, trades):
        self._status = status
        self._trades = trades

    async def get_status(self):
        return self._status

    async def get_trades(self):
        return self._trades


def _service(session: Session, status, trades=None) -> DryRunSyncService:
    svc = DryRunSyncService(session)
    svc._client = _Client(status, trades if trades is not None else {"trades": []})
    return svc


def _events(session: Session, source_event_id: str) -> list[ExecutionLedgerEvent]:
    return list(
        session.scalars(
            select(ExecutionLedgerEvent).where(
                ExecutionLedgerEvent.source_event_id == source_event_id,
            )
        ).all()
    )


def _trade(**overrides) -> dict:
    base = {
        "trade_id": 11,
        "pair": "BTC/USDT",
        "is_open": True,
        "open_rate": 100.0,
        "amount": 1.0,
        "open_date": "2026-12-30T08:15:00Z",
    }
    base.update(overrides)
    return base


def _utc(value: datetime) -> datetime:
    """Naive UTC wall clock: PostgreSQL returns ``timestamptz`` aware, SQLite returns it naive."""
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def test_open_trade_uses_the_venue_open_date_as_event_time(session: Session):
    result = asyncio.run(_service(session, [_trade()]).sync_trades(dryrun_run_id=1))

    assert result.new_events == 1
    (event,) = _events(session, "dryrun-1-trade-11")
    assert event.event_type == "FREQTRADE_TRADE_OPENED"
    assert _utc(event.event_time) == datetime(2026, 12, 30, 8, 15)


def test_closed_trade_uses_the_venue_close_date_as_event_time(session: Session):
    trade = _trade(
        is_open=False,
        close_rate=110.0,
        profit_abs=10.0,
        close_date="2026-12-31T21:05:00",
    )

    result = asyncio.run(_service(session, [trade]).sync_trades(dryrun_run_id=1))

    assert result.new_events == 1
    (event,) = _events(session, "dryrun-1-trade-11")
    assert event.event_type == "FREQTRADE_TRADE_CLOSED"
    assert _utc(event.event_time) == datetime(2026, 12, 31, 21, 5)


def test_venue_time_with_an_offset_is_normalised_to_utc(session: Session):
    trade = _trade(open_date="2026-12-30T10:15:00+02:00")

    asyncio.run(_service(session, [trade]).sync_trades(dryrun_run_id=1))

    (event,) = _events(session, "dryrun-1-trade-11")
    assert _utc(event.event_time) == datetime(2026, 12, 30, 8, 15)


def test_missing_venue_time_falls_back_to_sync_time(session: Session):
    trade = _trade(open_date=None)
    before = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)

    asyncio.run(_service(session, [trade]).sync_trades(dryrun_run_id=1))

    (event,) = _events(session, "dryrun-1-trade-11")
    assert before <= _utc(event.event_time) <= datetime.now(timezone.utc).replace(tzinfo=None)


def test_unparseable_venue_time_falls_back_to_sync_time(session: Session):
    trade = _trade(open_date="not-a-timestamp")
    before = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)

    asyncio.run(_service(session, [trade]).sync_trades(dryrun_run_id=1))

    (event,) = _events(session, "dryrun-1-trade-11")
    assert before <= _utc(event.event_time) <= datetime.now(timezone.utc).replace(tzinfo=None)


def test_resync_with_a_different_venue_time_does_not_duplicate_the_event(session: Session):
    svc = _service(session, [_trade()])
    first = asyncio.run(svc.sync_trades(dryrun_run_id=1))

    # The venue re-stamps the trade; the second sync must not double-count its PnL.
    svc._client = _Client([_trade(open_date="2026-12-30T09:00:00Z")], {"trades": []})
    second = asyncio.run(svc.sync_trades(dryrun_run_id=1))

    assert first.new_events == 1
    assert second.new_events == 0
    events = _events(session, "dryrun-1-trade-11")
    assert len(events) == 1
    assert _utc(events[0].event_time) == datetime(2026, 12, 30, 8, 15)


def test_resync_with_the_same_venue_time_is_idempotent(session: Session):
    svc = _service(session, [_trade()])
    asyncio.run(svc.sync_trades(dryrun_run_id=1))

    second = asyncio.run(svc.sync_trades(dryrun_run_id=1))

    assert second.new_events == 0
    assert len(_events(session, "dryrun-1-trade-11")) == 1


def test_closed_trades_from_the_trades_endpoint_use_the_venue_close_date(session: Session):
    closed = _trade(
        is_open=False,
        close_rate=110.0,
        profit_abs=10.0,
        close_date="2026-12-31T21:05:00",
    )

    result = asyncio.run(
        _service(session, [], {"trades": [closed]}).sync_trades(dryrun_run_id=2)
    )

    assert result.new_events == 1
    (event,) = _events(session, "dryrun-2-closed-11")
    assert _utc(event.event_time) == datetime(2026, 12, 31, 21, 5)


def test_event_carries_the_run_it_belongs_to(session: Session):
    """The materializer, the loss windows and the circuit breaker all select on these
    columns; an event without them is invisible to every one of them."""
    run_id = uuid.uuid4()
    ft_run_id = uuid.uuid4()

    result = asyncio.run(_service(session, [_trade()]).sync_trades(
        dryrun_run_id=ft_run_id,
        strategy_run_id=run_id,
        freqtrade_run_id=ft_run_id,
    ))

    assert result.new_events == 1
    (event,) = _events(session, f"dryrun-{ft_run_id}-trade-11")
    assert event.strategy_run_id == run_id
    assert event.freqtrade_run_id == ft_run_id


def test_orphaned_event_is_correlated_on_the_next_sync(session: Session):
    """An event written before the correlation existed stays unreadable forever unless the
    next sync fills in the run its own source_event_id already names."""
    asyncio.run(_service(session, [_trade()]).sync_trades(dryrun_run_id=7))
    (event,) = _events(session, "dryrun-7-trade-11")
    assert event.strategy_run_id is None

    run_id = uuid.uuid4()
    ft_run_id = uuid.uuid4()
    result = asyncio.run(_service(session, [_trade()]).sync_trades(
        dryrun_run_id=7,
        strategy_run_id=run_id,
        freqtrade_run_id=ft_run_id,
    ))

    assert result.new_events == 0  # the same venue trade, not a second copy
    (event,) = _events(session, "dryrun-7-trade-11")
    assert event.strategy_run_id == run_id
    assert event.freqtrade_run_id == ft_run_id


def test_synced_trade_reaches_the_materialized_book(session: Session):
    """The seam the unit tests used to skip: sync writes the event, the materializer reads it."""
    from app.domain.execution import FreqtradeRun, StrategyRun
    from app.domain.order import ExecutionTrade
    from app.services.order_materializer import OrderMaterializerService

    run = StrategyRun(strategy_version_id=uuid.uuid4(), mode="dry_run", status="running")
    session.add(run)
    session.flush()
    ft_run = FreqtradeRun(
        strategy_run_id=run.id,
        config_path="/tmp/c.json",
        rules_path="/tmp/r.json",
        rule_package_hash="abc",
        status="running",
    )
    session.add(ft_run)
    session.flush()

    asyncio.run(_service(session, [_trade()]).sync_trades(
        dryrun_run_id=ft_run.id,
        strategy_run_id=run.id,
        freqtrade_run_id=ft_run.id,
    ))
    session.commit()

    OrderMaterializerService(session).materialize_for_run(run.id)
    session.commit()

    trades = list(session.scalars(select(ExecutionTrade)).all())
    assert len(trades) == 1
    assert trades[0].source_trade_id == "ft-11"
    assert trades[0].status == "open"


def test_materialized_trade_keeps_the_venue_open_and_close_times(session: Session):
    """A row stamped with the sync clock would file yesterday's close in today's review."""
    from app.domain.execution import FreqtradeRun, StrategyRun
    from app.domain.order import ExecutionTrade
    from app.services.order_materializer import OrderMaterializerService

    run = StrategyRun(strategy_version_id=uuid.uuid4(), mode="dry_run", status="running")
    session.add(run)
    session.flush()
    ft_run = FreqtradeRun(
        strategy_run_id=run.id,
        config_path="/tmp/c.json",
        rules_path="/tmp/r.json",
        rule_package_hash="abc",
        status="running",
    )
    session.add(ft_run)
    session.flush()

    closed = _trade(
        is_open=False,
        close_rate=110.0,
        profit_abs=10.0,
        open_date="2026-12-29T08:15:00Z",
        close_date="2026-12-30T21:05:00Z",
    )
    asyncio.run(_service(session, [], {"trades": [closed]}).sync_trades(
        dryrun_run_id=ft_run.id,
        strategy_run_id=run.id,
        freqtrade_run_id=ft_run.id,
    ))
    session.commit()

    OrderMaterializerService(session).materialize_for_run(run.id)
    session.commit()

    trade = session.scalar(select(ExecutionTrade))
    assert _utc(trade.opened_at) == datetime(2026, 12, 29, 8, 15)
    assert _utc(trade.closed_at) == datetime(2026, 12, 30, 21, 5)
