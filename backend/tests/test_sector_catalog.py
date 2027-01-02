"""Breadth/heatmap contract tests for `app/services/sector_catalog.py`.

The client decodes `unchanged` / `advance_ratio_pct`; the previous backend emitted
`flat` / `adv_ratio_pct` (silently dropped by the decoder) and reported `0.0`
ratios for an empty universe, which reads as "no advancers / no volume" instead
of "unknown".
"""
from __future__ import annotations

from app.services.sector_catalog import compute_breadth_and_heatmap


def _item(symbol: str, change_pct: float, volume: float = 1_000.0) -> dict:
    return {
        "symbol": symbol,
        "market_id": "crypto",
        "price": 100.0,
        "change_24h_pct": change_pct,
        "quote_volume_24h": volume,
        "volume_ratio": 1.0,
    }


def test_breadth_emits_canonical_keys_without_legacy_aliases():
    items = [
        _item("BTC/USDT", 2.0),
        _item("ETH/USDT", 1.0),
        _item("SOL/USDT", -3.0),
        _item("XRP/USDT", 0.0),  # inside the ±0.05 dead-band → unchanged
    ]
    breadth, _ = compute_breadth_and_heatmap(items)

    assert breadth["total"] == 4
    assert breadth["advancers"] == 2
    assert breadth["decliners"] == 1
    assert breadth["unchanged"] == 1
    assert breadth["advance_ratio_pct"] == 50.0
    assert breadth["avg_change_pct"] == 0.0
    assert breadth["total_volume_24h"] == 4_000.0

    # Canonical names only — no duplicate aliases for the client to guess between.
    assert "flat" not in breadth
    assert "adv_ratio_pct" not in breadth


def test_empty_universe_reports_null_metrics_not_zero():
    breadth, heatmap = compute_breadth_and_heatmap([])

    assert breadth["total"] == 0
    assert breadth["advancers"] == 0
    assert breadth["decliners"] == 0
    assert breadth["unchanged"] == 0
    # Unknown must never be reported as 0.0.
    assert breadth["advance_ratio_pct"] is None
    assert breadth["avg_change_pct"] is None
    assert breadth["total_volume_24h"] is None
    assert breadth["top_sector"] is None
    assert heatmap == []


def test_breadth_advance_ratio_matches_counts_for_partial_universe():
    items = [_item("BTC/USDT", 5.0), _item("ETH/USDT", -5.0), _item("SOL/USDT", -1.0)]
    breadth, heatmap = compute_breadth_and_heatmap(items)

    assert breadth["advancers"] == 1
    assert breadth["decliners"] == 2
    assert breadth["unchanged"] == 0
    assert breadth["advance_ratio_pct"] == 33.3
    # Heatmap keeps real per-sector numbers (only the empty universe is nulled).
    assert heatmap
    assert all(isinstance(h["avg_change_pct"], float) for h in heatmap)
    assert all(isinstance(h["total_volume_24h"], float) for h in heatmap)


def test_unpublished_change_is_unknown_not_unchanged():
    """A placeholder 0.0 must not be counted as a flat ticker or averaged into the mean."""
    items = [
        _item("BTC/USDT", 2.0),
        {**_item("ETH/USDT", 0.0), "change_24h_known": False},
        {**_item("SOL/USDT", 0.0), "change_24h_known": False, "quote_volume_24h_known": False},
    ]
    breadth, heatmap = compute_breadth_and_heatmap(items)

    assert breadth["total"] == 3
    assert breadth["advancers"] == 1
    assert breadth["decliners"] == 0
    assert breadth["unchanged"] == 0
    assert breadth["unknown"] == 2
    assert breadth["avg_change_pct"] == 2.0
    assert breadth["total_volume_24h"] == 2_000.0
    assert breadth["volume_unknown"] == 1
    assert sum(h["unknown"] for h in heatmap) == 2
    assert sum(h["volume_unknown"] for h in heatmap) == 1


def test_sector_with_only_unpublished_changes_flags_its_placeholder_average():
    items = [{**_item("PEPE/USDT", 0.0), "change_24h_known": False}]
    breadth, heatmap = compute_breadth_and_heatmap(items)

    assert breadth["avg_change_pct"] is None
    assert breadth["unchanged"] == 0
    assert breadth["unknown"] == 1
    # Numeric for strict clients and for the heatmap sort, flagged as a placeholder.
    assert heatmap[0]["avg_change_pct"] == 0.0
    assert heatmap[0]["avg_change_known"] is False
    assert heatmap[0]["leaders"][0]["change_24h_known"] is False


def test_advance_ratio_excludes_unpublished_changes():
    """A ticker that never published a 24h change is not a non-advancer."""
    items = [
        _item("BTC/USDT", 2.0),
        {**_item("ETH/USDT", 0.0), "change_24h_known": False},
        {**_item("SOL/USDT", 0.0), "change_24h_known": False},
    ]
    breadth, _ = compute_breadth_and_heatmap(items)

    assert breadth["advancers"] == 1
    assert breadth["unknown"] == 2
    assert breadth["advance_ratio_pct"] == 100.0


def test_all_unpublished_changes_report_no_advance_ratio():
    items = [{**_item("BTC/USDT", 0.0), "change_24h_known": False}]
    breadth, _ = compute_breadth_and_heatmap(items)

    assert breadth["advance_ratio_pct"] is None


def test_sector_volume_ratio_averages_only_measured_members():
    items = [
        {**_item("BTC/USDT", 2.0), "volume_ratio": 3.0},
        {**_item("ETH/USDT", 0.0), "change_24h_known": False, "volume_ratio": 1.0},
    ]
    _, heatmap = compute_breadth_and_heatmap(items)

    l1 = next(h for h in heatmap if h["sector_id"] == "crypto_l1")
    assert l1["avg_volume_ratio"] == 3.0
    assert l1["avg_volume_ratio_known"] is True
    assert l1["volume_ratio_unknown"] == 1


def test_sector_without_measured_volume_ratio_flags_placeholder():
    items = [{**_item("PEPE/USDT", 0.0), "change_24h_known": False, "volume_ratio": 1.0}]
    _, heatmap = compute_breadth_and_heatmap(items)

    assert heatmap[0]["avg_volume_ratio"] == 0.0
    assert heatmap[0]["avg_volume_ratio_known"] is False
    assert heatmap[0]["volume_ratio_unknown"] == 1
