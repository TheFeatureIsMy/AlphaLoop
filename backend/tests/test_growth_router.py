"""Growth router endpoints — signal-source validity and SHAP feature availability."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import SignalIdentity


def _position(session, *, source_type: str, status: str, pnl_pct: float) -> PaperSignalPosition:
    identity = SignalIdentity(id=uuid.uuid4())
    session.add(identity)
    session.flush()
    position = PaperSignalPosition(
        signal_id=identity.id,
        symbol="BTC/USDT",
        source_type=source_type,
        side="long",
        entry_price=100.0,
        current_price=100.0,
        status=status,
        pnl_pct=pnl_pct,
        pnl_usdt=pnl_pct * 10.0,
        exit_reason="manual_close" if status == "closed" else None,
        closed_at=datetime.now(timezone.utc) if status == "closed" else None,
    )
    session.add(position)
    session.commit()
    return position


class TestSignalValidity:
    def test_reports_hit_rate_per_source(self, client, session):
        _position(session, source_type="ai_research", status="closed", pnl_pct=2.0)
        _position(session, source_type="ai_research", status="closed", pnl_pct=-1.0)
        _position(session, source_type="manual", status="closed", pnl_pct=5.0)

        resp = client.get("/api/growth/signal-validity")
        assert resp.status_code == 200
        body = resp.json()
        assert body["state"] == "healthy"
        by_name = {s["name"]: s for s in body["sources"]}
        assert by_name["ai_research"]["total"] == 2
        assert by_name["ai_research"]["accuracy"] == 0.5
        assert by_name["manual"]["total"] == 1
        assert by_name["manual"]["accuracy"] == 1.0

    def test_open_positions_are_not_judged(self, client, session):
        _position(session, source_type="scanner", status="open", pnl_pct=3.0)

        resp = client.get("/api/growth/signal-validity")
        assert resp.status_code == 200
        assert resp.json() == {"sources": [], "state": "healthy"}


class TestShapFeatures:
    def test_never_claims_a_healthy_empty_result(self, client):
        resp = client.get("/api/growth/shap-features")
        assert resp.status_code == 200
        body = resp.json()
        assert body["features"] == []
        assert body["state"] == "data_source_unavailable"
        assert "data_source_unavailable" in body["reason_codes"]
