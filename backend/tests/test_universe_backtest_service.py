"""Attribution honesty tests for `app/services/universe_backtest_service.py`."""
from __future__ import annotations

from app.services.universe_backtest_service import _contribution_pct


def test_contribution_sign_follows_the_component_pnl():
    """A losing component must never read as a positive contribution."""
    assert _contribution_pct(-60.0, -100.0) == -60.0
    assert _contribution_pct(40.0, -100.0) == 40.0
    assert _contribution_pct(-30.0, 100.0) == -30.0
    assert _contribution_pct(120.0, 100.0) == 120.0


def test_contribution_is_zero_when_there_is_no_net_result():
    assert _contribution_pct(25.0, 0.0) == 0.0
    assert _contribution_pct(-25.0, 1e-9) == 0.0
