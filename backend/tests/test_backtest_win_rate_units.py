"""Persisted win_rate unit resolution.

Rows written before the percent convention hold wins/closed (0-1). A reader must never print
such a row a hundred times too small, and must never rescale a genuine sub-1% reading into a
fake 80%. The run's own trade list decides; an undecidable value is flagged, never guessed.
"""
from __future__ import annotations

import pytest

from app.models.strategy import BacktestRun, resolve_stored_win_rate_pct
from app.schemas.backtest_v2 import BacktestRunResponse


def _trades(profits: list[float]) -> list[dict]:
    return [{"profit": p} for p in profits]


def _run(**overrides) -> BacktestRun:
    base = dict(
        strategy_id=1,
        status="completed",
        start_date="2025-01-01",
        end_date="2025-12-31",
        initial_capital=10000,
        total_trades=100,
        result={},
    )
    base.update(overrides)
    return BacktestRun(**base)


# ── Pure resolver ─────────────────────────────────────────────────────


def test_value_above_one_is_already_percent():
    assert resolve_stored_win_rate_pct(62.0, {"trades": _trades([1, -1])}, 2) == (62.0, "measured")


def test_zero_is_never_ambiguous():
    assert resolve_stored_win_rate_pct(0.0, None, 0) == (0.0, "measured")


def test_missing_value_stays_unknown():
    assert resolve_stored_win_rate_pct(None, {"trades": _trades([1])}, 1) == (None, "unknown")


def test_legacy_fraction_is_rescaled_from_its_own_trades():
    value, state = resolve_stored_win_rate_pct(
        0.62, {"trades": _trades([1] * 62 + [-1] * 38)}, 100
    )
    assert state == "legacy_rescaled"
    assert value == pytest.approx(62.0)


def test_genuine_sub_one_percent_is_left_alone():
    value, state = resolve_stored_win_rate_pct(
        0.5, {"trades": _trades([1] + [-1] * 199)}, 200
    )
    assert state == "measured"
    assert value == pytest.approx(0.5)


def test_row_without_trades_is_ambiguous_not_guessed():
    assert resolve_stored_win_rate_pct(0.62, {"metrics": {}}, 100) == (0.62, "ambiguous")


def test_trades_that_match_neither_reading_are_ambiguous():
    assert resolve_stored_win_rate_pct(
        0.62, {"trades": _trades([1] * 10 + [-1] * 90)}, 100
    ) == (0.62, "ambiguous")


def test_declared_trade_count_must_agree_with_the_trade_list():
    assert resolve_stored_win_rate_pct(
        0.62, {"trades": _trades([1] * 62 + [-1] * 38)}, 99
    ) == (0.62, "ambiguous")


def test_non_numeric_profit_is_ambiguous():
    assert resolve_stored_win_rate_pct(0.62, {"trades": [{"profit": None}]}, 1) == (
        0.62,
        "ambiguous",
    )


# ── Model boundary ────────────────────────────────────────────────────


def test_model_read_rescales_without_writing_the_column(session):
    run = _run(result={"trades": _trades([1] * 62 + [-1] * 38)})
    run.win_rate = 0.62
    session.add(run)
    session.flush()

    assert run.win_rate == pytest.approx(62.0)
    assert run.win_rate_unit_ambiguous is False
    assert run._win_rate == pytest.approx(0.62)


def test_model_flags_an_undecidable_row(session):
    run = _run()
    run.win_rate = 0.62
    session.add(run)
    session.flush()

    assert run.win_rate == pytest.approx(0.62)
    assert run.win_rate_unit_ambiguous is True


def test_model_leaves_a_normal_percent_alone(session):
    run = _run(result={"trades": _trades([1] * 62 + [-1] * 38)})
    run.win_rate = 62.0
    session.add(run)
    session.flush()

    assert run.win_rate == pytest.approx(62.0)
    assert run.win_rate_unit_ambiguous is False


def test_setter_clears_a_stale_resolution(session):
    run = _run()
    run.win_rate = 0.62
    session.add(run)
    session.flush()
    assert run.win_rate_unit_ambiguous is True

    run.win_rate = 62.0
    assert run.win_rate == pytest.approx(62.0)
    assert run.win_rate_unit_ambiguous is False


def test_response_carries_the_flag_additively(session):
    run = _run()
    run.win_rate = 0.62
    session.add(run)
    session.flush()

    payload = BacktestRunResponse.model_validate(run)
    assert payload.win_rate == pytest.approx(0.62)
    assert payload.win_rate_unit_ambiguous is True


# ── Shadow comparison endpoint ────────────────────────────────────────


def test_shadow_comparison_flags_an_undecidable_side(session, monkeypatch):
    import uuid

    from app.routers import shadow_strategy as shadow_router

    run = _run()
    run.win_rate = 0.62
    session.add(run)
    session.flush()

    monkeypatch.setattr(
        shadow_router._validation,
        "get_comparison",
        lambda db, draft_id: {
            "draft_id": str(draft_id),
            "baseline": {"id": run.id, "win_rate": 0.62},
            "shadow": None,
            "deltas": None,
        },
    )

    payload = shadow_router.compare_shadow_strategy(uuid.uuid4(), session)
    assert payload["baseline"]["win_rate_unit_ambiguous"] is True
    assert "shadow" in payload and payload["shadow"] is None
