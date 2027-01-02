"""Regression tests for Quant Trader full-platform P0/P1 audit fixes."""
from __future__ import annotations

import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from app.schemas.emergency import EmergencyResumeRequest
from app.services.account_risk_firewall import AccountRiskFirewall, AccountRiskPolicy
from app.services.paper_signal_service import PaperSignalService
from app.services.strategy_group_backtest_service import _signal_position_series


@pytest.mark.asyncio
async def test_risk_firewall_profit_does_not_trigger_loss_lockout():
    """Positive daily/weekly PnL exceeding loss threshold must NOT trigger loss circuit breaker."""
    policy = AccountRiskPolicy(max_daily_loss=0.05, max_weekly_loss=0.15, max_consecutive_losses=3)
    fw = AccountRiskFirewall(policy=policy)
    AccountRiskFirewall.deactivate_manual_block()

    # Limits are fractions of equity: +800 / +2_200 on a 10k account.
    # `as_of` is required: an undated snapshot cannot be proven to describe the current session,
    # so the firewall refuses it as `risk_state_stale` before any budget is compared.
    with patch.object(
        fw,
        "_load_state",
        new=AsyncMock(return_value={
            "daily_pnl": 800.0, "weekly_pnl": 2200.0, "consecutive_losses": 0,
            "equity": 10_000.0, "kill_switch": False, "as_of": time.time(),
        }),
    ):
        state = await fw.check("acct-profit")
        assert state.allowed is True
        assert state.reason_code == "account_risk_allowed"

    # Negative daily PnL exceeding threshold MUST reject (6% of equity >= 5%).
    with patch.object(
        fw,
        "_load_state",
        new=AsyncMock(return_value={
            "daily_pnl": -600.0, "weekly_pnl": -600.0, "consecutive_losses": 1,
            "equity": 10_000.0, "kill_switch": False, "as_of": time.time(),
        }),
    ):
        state = await fw.check("acct-loss")
        assert state.allowed is False
        assert state.reason_code == "daily_loss_limit_reached"


def test_emergency_resume_allows_optional_strategy_run_id():
    """Tenant-wide emergency resume sends only {reason} without strategy_run_id."""
    req = EmergencyResumeRequest(reason="operator_cleared")
    assert req.strategy_run_id is None
    assert req.reason == "operator_cleared"

    uid = uuid.uuid4()
    req_single = EmergencyResumeRequest(strategy_run_id=uid, reason="single")
    assert req_single.strategy_run_id == uid


def test_strategy_group_signal_series_evaluates_real_dsl():
    """_signal_position_series must execute real DSL rules instead of silently falling back to SMA20>SMA60."""
    n = 90
    # Monotonically falling series: SMA20 < SMA60 always (fallback would stay 0.0),
    # while RSI < 40 rule triggers entry on real DSL evaluation.
    close = np.linspace(200.0, 100.0, n)
    df = pd.DataFrame(
        {
            "open": close + 0.5,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": np.full(n, 1000.0),
        }
    )
    dsl = {
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": "<", "value": 40}],
        },
        "exit": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 80}],
        },
        "filters": [],
    }
    pos = _signal_position_series(df, dsl)
    # Must hold position (1.0) because RSI drops well below 40, proving DSL ran instead of SMA20>SMA60 fallback
    assert pos.iloc[-1] == 1.0
    assert pos.sum() > 20


def test_paper_signal_service_supports_absolute_sl_tp_and_refuses_missing_price():
    """PaperSignalService must respect numeric absolute SL/TP and reject missing quote instead of $100 fallback."""
    db = MagicMock()
    # Two chained filters (signal/status + tenant scope) — no existing open position.
    db.query.return_value.filter.return_value.filter.return_value.first.return_value = None
    svc = PaperSignalService(db)

    sig = MagicMock()
    sig.id = uuid.uuid4()
    sig.symbol = "BTC/USDT"
    sig.source_type = "manual_combat"
    sig.source_id = None
    sig.direction = "long"

    payload = MagicMock()
    payload.trigger_condition = {"stop_loss": 62000.0, "take_profit": 71000.0}
    payload.structured_output = {}

    pos = svc.open_from_signal(sig, payload, entry_price=65000.0, size_usdt=1000.0)
    assert pos.entry_price == 65000.0
    assert pos.stop_loss == 62000.0
    assert pos.take_profit == 71000.0

    # When live quote fails and no entry_price is supplied, must raise ValueError (never fake $100.0)
    with patch.object(svc, "_fetch_live_price", return_value=None):
        with pytest.raises(ValueError, match="Unable to fetch real-time quote"):
            svc.open_from_signal(sig, payload, entry_price=None)


def test_futu_sync_external_mcp_uses_real_model_columns():
    """_sync_futu_external_mcp must import ProviderSecretCodec and set valid ExternalMcpServer columns."""
    from app.routers.admin.providers import _sync_futu_external_mcp

    db = MagicMock()
    db.query.return_value.filter.return_value.filter.return_value.first.return_value = None
    res = _sync_futu_external_mcp(
        db,
        tenant_id=1,
        access_token="futu-test-access-token",
        tools_list=[{"name": "get_quote", "description": "quote"}],
    )
    assert res["tools_count"] == 1
    added_obj = db.add.call_args[0][0]
    assert added_obj.name == "futu-official-mcp"
    assert added_obj.status == "active"
    assert added_obj.credentials_encrypted is not None
    assert "fundamental_deep" in added_obj.auto_attach_tracks
    assert "tactical_momentum" in added_obj.auto_attach_tracks
