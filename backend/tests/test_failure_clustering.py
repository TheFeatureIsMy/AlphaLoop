import pytest
from app.services.failure_clustering import cluster_failures, generate_optimization_suggestions

def test_single_cluster():
    trades = [
        {"trade_id": "t1", "profit_pct": -2.0, "profit_abs": -20.0},
        {"trade_id": "t2", "profit_pct": -1.5, "profit_abs": -15.0},
    ]
    labels = {
        "t1": ["entered_before_reclaim_confirmation"],
        "t2": ["entered_before_reclaim_confirmation"],
    }
    clusters = cluster_failures(trades, labels)
    assert len(clusters) == 1
    assert clusters[0].cluster_name == "entered_before_reclaim_confirmation"
    assert clusters[0].trade_count == 2
    # C1: total_loss must be the DOLLAR sum (-35.0), never the percent sum (-3.5).
    assert clusters[0].total_loss == pytest.approx(-35.0, abs=1e-6)

def test_multiple_clusters():
    trades = [
        {"trade_id": "t1", "profit_pct": -2.0, "profit_abs": -20.0},
        {"trade_id": "t2", "profit_pct": -1.0, "profit_abs": -10.0},
        {"trade_id": "t3", "profit_pct": -3.0, "profit_abs": -30.0},
    ]
    labels = {
        "t1": ["entered_before_reclaim_confirmation"],
        "t2": ["stop_too_close_to_liquidity_pool"],
        "t3": ["entered_before_reclaim_confirmation"],
    }
    clusters = cluster_failures(trades, labels)
    assert len(clusters) == 2

def test_no_losses():
    trades = [{"trade_id": "t1", "profit_pct": 5.0, "profit_abs": 50.0}]
    labels = {"t1": ["good_structure_entry"]}
    clusters = cluster_failures(trades, labels)
    assert len(clusters) == 0

def test_sorted_worst_first():
    trades = [
        {"trade_id": "t1", "profit_pct": -1.0, "profit_abs": -10.0},
        {"trade_id": "t2", "profit_pct": -5.0, "profit_abs": -50.0},
    ]
    labels = {
        "t1": ["label_a"],
        "t2": ["label_b"],
    }
    clusters = cluster_failures(trades, labels)
    assert clusters[0].total_loss < clusters[1].total_loss

def test_suggestions():
    trades = [{"trade_id": "t1", "profit_pct": -2.0, "profit_abs": -20.0}]
    labels = {"t1": ["entered_before_reclaim_confirmation"]}
    clusters = cluster_failures(trades, labels)
    suggestions = generate_optimization_suggestions(clusters)
    assert len(suggestions) == 1
    assert "reclaim" in suggestions[0].lower()


# ── C1: total_loss is a DOLLAR field, never a percent field ──────────

def test_c1_percent_is_never_substituted_into_dollar_total_loss():
    """Before the fix a trade without profit_abs fell back to profit_pct, so a
    -2.0% loss on a $10,000 notional was booked as a -$2.00 dollar loss."""
    trades = [{"trade_id": "t1", "profit_pct": -2.0, "profit_abs": -200.0}]
    labels = {"t1": ["label_a"]}
    clusters = cluster_failures(trades, labels)
    assert len(clusters) == 1
    assert clusters[0].total_loss == pytest.approx(-200.0, abs=1e-6)
    # avg_loss_pct keeps the percent unit.
    assert clusters[0].avg_loss_pct == pytest.approx(-2.0, abs=1e-6)


def test_c1_missing_profit_abs_is_not_clustered():
    """A trade with only a percentage has no dollar loss to report -> skipped."""
    trades = [{"trade_id": "t1", "profit_pct": -2.0}]
    labels = {"t1": ["label_a"]}
    assert cluster_failures(trades, labels) == []


def test_c1_non_numeric_profit_abs_is_not_clustered():
    trades = [
        {"trade_id": "t1", "profit_pct": -2.0, "profit_abs": "n/a"},
        {"trade_id": "t2", "profit_pct": -2.0, "profit_abs": None},
    ]
    labels = {"t1": ["label_a"], "t2": ["label_a"]}
    assert cluster_failures(trades, labels) == []


def test_c1_dollar_profit_is_not_a_failure_even_with_negative_pct():
    """Before: `if profit_abs >= 0 and profit_pct >= 0` let a +$10 / -1.5% trade
    (fee drag on a tiny notional) into the failure clusters."""
    trades = [{"trade_id": "t1", "profit_pct": -1.5, "profit_abs": 10.0}]
    labels = {"t1": ["label_a"]}
    assert cluster_failures(trades, labels) == []


def test_c1_winning_trades_never_inflate_total_loss():
    trades = [
        {"trade_id": "t1", "profit_pct": -2.0, "profit_abs": -20.0},
        {"trade_id": "t2", "profit_pct": 3.0, "profit_abs": 30.0},
    ]
    labels = {"t1": ["label_a"], "t2": ["label_a"]}
    clusters = cluster_failures(trades, labels)
    assert len(clusters) == 1
    assert clusters[0].trade_count == 1
    assert clusters[0].total_loss == pytest.approx(-20.0, abs=1e-6)
