"""Tests for SignalService."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.services.signal_service import SignalService
from app.domain.signal import Signal, SignalIdentity, SignalPayload, SignalLifecycleEvent


class TestCreateSignal:
    def test_creates_signal_with_lifecycle_event(self, session: Session):
        svc = SignalService(session)
        data = {
            "source_type": "ai_research",
            "symbol": "BTC/USDT",
            "direction": "long",
            "confidence": 0.85,
            "risk_level": "medium",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "reasoning": "Strong RSI divergence",
        }
        signal = svc.create_signal(data)
        session.commit()
        assert signal is not None
        assert signal.status == "pending"
        # Verify lifecycle event was created
        events = session.query(SignalLifecycleEvent).filter(
            SignalLifecycleEvent.signal_id == signal.id
        ).all()
        assert len(events) >= 1

    def test_creates_payload_when_provided(self, session: Session):
        svc = SignalService(session)
        data = {
            "source_type": "manual",
            "symbol": "ETH/USDT",
            "direction": "short",
            "confidence": 0.7,
            "risk_level": "high",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=12),
            "reasoning": "Bearish engulfing",
            "structured_output": {"pattern": "bearish_engulfing"},
        }
        signal = svc.create_signal(data)
        session.commit()
        payload = session.query(SignalPayload).filter(
            SignalPayload.signal_id == signal.id
        ).first()
        assert payload is not None


class TestTransitionStatus:
    def test_valid_transition(self, session: Session):
        svc = SignalService(session)
        signal = svc.create_signal({
            "source_type": "ai_research", "symbol": "BTC/USDT",
            "direction": "long", "confidence": 0.8, "risk_level": "low",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "reasoning": "test",
        })
        session.commit()
        updated = svc.transition_status(signal.id, "active")
        session.commit()
        assert updated.status == "active"

    def test_invalid_transition_raises(self, session: Session):
        svc = SignalService(session)
        signal = svc.create_signal({
            "source_type": "manual", "symbol": "BTC/USDT",
            "direction": "long", "confidence": 0.5, "risk_level": "medium",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "reasoning": "test",
        })
        session.commit()
        with pytest.raises(ValueError):
            svc.transition_status(signal.id, "executed")  # Can't go pending->executed


class TestConflictCheck:
    def test_finds_opposing_signals(self, session: Session):
        svc = SignalService(session)
        # Create a long signal
        signal = svc.create_signal({
            "source_type": "ai_research", "symbol": "BTC/USDT",
            "direction": "long", "confidence": 0.8, "risk_level": "low",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "reasoning": "bullish",
        })
        session.commit()
        # Activate it
        svc.transition_status(signal.id, "active")
        session.commit()
        # Check for conflict with short direction
        result = svc.conflict_check("BTC/USDT", "short")
        assert result["has_conflict"] is True


class TestAggregate:
    def test_aggregates_by_symbol(self, session: Session):
        svc = SignalService(session)
        for sym in ["BTC/USDT", "BTC/USDT", "ETH/USDT"]:
            s = svc.create_signal({
                "source_type": "ai_research", "symbol": sym,
                "direction": "long", "confidence": 0.7, "risk_level": "low",
                "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
                "reasoning": "test",
            })
            svc.transition_status(s.id, "active")
        session.commit()
        result = svc.aggregate(group_by="symbol")
        assert result["total_count"] >= 3


# ── D5: levels / identity must be exposed, and never fabricated ──────────────


class TestSignalLevels:
    def _create(self, session: Session, **overrides):
        svc = SignalService(session)
        data = {
            "source_type": "ai_research",
            "symbol": "BTC/USDT",
            "direction": "long",
            "confidence": 0.8,
            "risk_level": "medium",
            "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
            "reasoning": "levels",
        }
        data.update(overrides)
        sig = svc.create_signal(data)
        session.commit()
        return svc, sig

    def test_summary_exposes_levels_and_identity(self, session: Session):
        svc, sig = self._create(
            session,
            timeframe="4h",
            source_name="AI Research Desk",
            structured_output={"entry_price": 100.0, "stop_loss": 95.0, "take_profit": 120.0},
        )
        summary = svc.to_summary(sig)
        assert summary["entry_price"] == 100.0
        assert summary["stop_loss"] == 95.0
        assert summary["take_profit"] == 120.0
        assert summary["timeframe"] == "4h"
        assert summary["source_name"] == "AI Research Desk"
        assert summary["market"]

    def test_entry_price_prefers_entry_then_falls_back_to_price(self, session: Session):
        svc, sig = self._create(
            session, structured_output={"entry_price": 100.0, "price": 999.0}
        )
        assert svc.to_summary(sig)["entry_price"] == 100.0

        svc2, sig2 = self._create(
            session, symbol="ETH/USDT", structured_output={"price": 999.0}
        )
        assert svc2.to_summary(sig2)["entry_price"] == 999.0

    def test_unusable_levels_are_never_reported_as_numbers(self, session: Session):
        svc, sig = self._create(
            session,
            structured_output={
                "entry_price": "50000",  # string is not a price
                "stop_loss": "tight",    # manipulation radar writes a category here
                "take_profit": 0,        # zero is not a price
            },
        )
        summary = svc.to_summary(sig)
        assert summary["entry_price"] is None
        assert summary["stop_loss"] is None
        assert summary["take_profit"] is None

    @pytest.mark.parametrize(
        "value",
        ["50000", "tight", None, 0, -1.0, float("nan"), float("inf"), True, {"a": 1}, [1]],
    )
    def test_positive_price_rejects_everything_but_a_real_price(self, value):
        from app.services.signal_service import positive_price

        assert positive_price(value) is None

    def test_positive_price_accepts_finite_positive_numbers(self):
        from app.services.signal_service import positive_price

        assert positive_price(1) == 1.0
        assert positive_price(0.5) == 0.5

    def test_to_summaries_reads_payloads_in_one_query(self, session: Session):
        from sqlalchemy import event

        svc = SignalService(session)
        signals = []
        for i in range(5):
            signals.append(
                svc.create_signal({
                    "source_type": "ai_research",
                    "symbol": f"COIN{i}/USDT",
                    "direction": "long",
                    "confidence": 0.8,
                    "risk_level": "medium",
                    "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
                    "reasoning": "levels",
                    "structured_output": {"entry_price": 100.0 + i},
                })
            )
        session.commit()

        statements: list[str] = []
        bind = session.get_bind()

        def _record(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(bind, "before_cursor_execute", _record)
        try:
            summaries = svc.to_summaries(signals)
        finally:
            event.remove(bind, "before_cursor_execute", _record)

        assert [s["entry_price"] for s in summaries] == [100.0 + i for i in range(5)]
        payload_reads = [s for s in statements if "signal_payloads" in s]
        assert len(payload_reads) == 1  # batched, not one query per signal

    def test_detail_does_not_invent_a_thesis_field(self, session: Session):
        svc, sig = self._create(session, structured_output={"entry_price": 100.0})
        detail = svc.get_signal_detail(sig.id)
        assert "thesis" not in detail
        assert detail["entry_price"] == 100.0
