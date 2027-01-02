"""Unit tests for Phase 1 Live Adapters (Layers B-E), M4 classification & honest degradation."""
from __future__ import annotations

import asyncio

from app.services.manipulation.classifier import ManipulationPatternClassifier
from app.services.manipulation.cross_market_features import compute_cross_market_features
from app.services.manipulation.live_adapters import (
    LiveCrossMarketAdapter,
    LiveOnchainAdapter,
    LiveSocialAdapter,
    _analyze_orderbook_levels,
    compute_holder_concentration_metrics,
)
from app.services.manipulation.scoring import compute_manipulation_scores


def test_orderbook_level_diff_detects_spoofing_and_liquidity_void():
    prev_bids = [[100.0, 5.0], [99.8, 50.0], [99.5, 4.0]]  # 50x wall at 99.8
    prev_asks = [[100.2, 5.0], [100.5, 4.0], [103.0, 3.0]]  # gap between 100.5 and 103.0 -> ~2.5% void
    snap1, b_walls, a_walls = _analyze_orderbook_levels(prev_bids, prev_asks)
    assert 99.8 in b_walls
    assert snap1.liquidity_void_depth > 2.0

    # Wall at 99.8 vanishes without price dropping through it
    cur_bids = [[100.0, 5.0], [99.8, 1.0], [99.5, 4.0]]
    snap2, _, _ = _analyze_orderbook_levels(cur_bids, prev_asks, b_walls, a_walls)
    assert snap2.spoof_pattern_count >= 1
    assert snap2.cancel_rate_5m > 0.0
    assert snap2.data_quality > 0


def test_orderbook_without_a_previous_book_marks_cancellations_unmeasured():
    bids = [[100.0, 5.0], [99.8, 50.0], [99.5, 4.0]]
    asks = [[100.2, 5.0], [100.5, 4.0], [103.0, 3.0]]

    snap, _, _ = _analyze_orderbook_levels(bids, asks)

    assert "cancel_rate_5m" in snap.unmeasured
    assert "spoof_pattern_count" in snap.unmeasured
    assert "liquidity_void_depth" not in snap.unmeasured
    assert snap.data_quality == round(1 - len(snap.unmeasured) / 8, 2)


def test_orderbook_without_depth_marks_ratio_and_walls_unmeasured():
    bids = [[100.0, 0.0], [99.5, 0.0]]
    asks = [[100.2, 0.0], [100.5, 0.0]]

    snap, _, _ = _analyze_orderbook_levels(bids, asks)

    assert "bid_depth_ratio" in snap.unmeasured
    assert "large_order_count" in snap.unmeasured
    assert "bid_ask_spread" not in snap.unmeasured


def test_empty_orderbook_reports_nothing():
    snap, bid_walls, ask_walls = _analyze_orderbook_levels([], [])

    assert snap.data_quality == 0.0
    assert len(snap.unmeasured) == 8
    assert bid_walls == {} and ask_walls == {}


def test_bubblemaps_style_concentration_metrics():
    holders = [
        {"address": "0x1", "percent": "0.35"},
        {"address": "0x2", "percent": "0.25"},
        {"address": "0x3", "percent": "0.15"},
        {"address": "0x4", "percent": "0.05"},
    ]
    conc = compute_holder_concentration_metrics(holders)
    assert conc["top_10_holder_pct"] == 80.0
    assert conc["gini_coefficient"] > 0.25
    assert conc["hhi"] > 0.20


def test_cross_market_adapter_builds_a_union_time_grid_without_fabrication(monkeypatch):
    base = 1_700_000_000_000
    hour = 3_600_000
    requested: list[str] = []

    async def fake_fetch_json(url: str, *, params=None, headers=None, timeout_s=10.0):
        requested.append(url)
        if "ticker/price" in url:
            return 200, {"price": "60000.0"}
        if "premiumIndex" in url:
            return 200, {"markPrice": "60300.0", "lastFundingRate": "0.0025"}
        if "fundingRate" in url:
            hist = [
                {"fundingRate": "0.0001", "fundingTime": base + i * 8 * hour, "markPrice": "60000.0"}
                for i in range(39)
            ]
            hist.append({"fundingRate": "0.005", "fundingTime": base + 39 * 8 * hour, "markPrice": "60100.0"})
            return 200, hist
        if "openInterestHist" in url:
            return 200, [
                {"sumOpenInterestValue": str(1_000_000 + i * 20_000), "timestamp": base + i * hour}
                for i in range(35)
            ]
        if "globalLongShortAccountRatio" in url:
            hist = [{"longShortRatio": "1.1", "timestamp": base + i * hour} for i in range(34)]
            hist.append({"longShortRatio": "2.4", "timestamp": base + 34 * hour})
            return 200, hist
        return 404, None

    monkeypatch.setattr("app.services.manipulation.live_adapters.fetch_json", fake_fetch_json)
    adapter = LiveCrossMarketAdapter()
    hist = asyncio.run(adapter._fetch_history_async("BTC/USDT", limit=35))

    # Taker buy/sell volume is not a liquidation feed, so it must not be fetched or relabelled.
    assert not any("takerlongshortRatio" in url for url in requested)

    stamps = [s.timestamp for s in hist]
    assert stamps == sorted(stamps)
    assert len(set(stamps)) == len(stamps)

    # Now is the only instant both legs are published, so it is the only real basis.
    latest = hist[-1]
    assert latest.spot_price == 60000.0
    assert latest.perpetual_price == 60300.0
    assert latest.basis == 300.0
    assert latest.basis_pct == 0.5
    assert "basis_pct" not in latest.unmeasured
    for snap in hist[:-1]:
        assert "basis_pct" in snap.unmeasured
        assert "spot_price" in snap.unmeasured

    # Nothing was published for liquidations, top-trader positioning, predicted funding or 24h OI change.
    for snap in hist:
        for key in (
            "liquidation_24h_long",
            "liquidation_24h_short",
            "top_trader_long_short",
            "predicted_funding_rate",
            "oi_change_24h_pct",
        ):
            assert key in snap.unmeasured
        assert snap.data_quality == round(1 - len(snap.unmeasured) / 12, 2)

    funding_only = [
        s for s in hist if "funding_rate" not in s.unmeasured and "open_interest" in s.unmeasured
    ]
    assert funding_only
    assert funding_only[-1].funding_rate == 0.005
    assert funding_only[-1].perpetual_price == 60100.0

    cm_features = compute_cross_market_features([s.to_dict() for s in hist])
    assert cm_features["funding_rate_zscore"] > 50
    assert cm_features["oi_surge_score"] > 0
    assert cm_features["long_short_extreme"] == 100.0
    assert "basis_zscore" not in cm_features
    assert "liquidation_imbalance" not in cm_features
    assert cm_features["cross_market_squeeze_score"] > 30


def test_onchain_and_social_fail_honestly_when_sources_unavailable(monkeypatch):
    async def offline(*args, **kwargs):
        return 0, None

    monkeypatch.setattr("app.services.manipulation.live_adapters.fetch_json", offline)
    oc = LiveOnchainAdapter(provider_feeds=[])
    oc_snap = asyncio.run(oc._fetch_snapshot_async("SOL/USDT"))
    assert oc_snap.data_quality == 0.0

    soc = LiveSocialAdapter(provider_feeds=[])
    soc_snap = asyncio.run(soc._fetch_snapshot_async("SOL/USDT"))
    assert soc_snap.data_quality == 0.0


def test_m4_classification_and_scoring_uses_onchain_layer():
    features = {
        "wick_ratio_up": 10.0,
        "wick_ratio_down": 10.0,
        "volume_zscore": 30.0,
        "pinbar_score": 10.0,
        "pump_then_dump": 10.0,
        "volume_price_divergence": 10.0,
        "price_range_spike": 10.0,
        "dump_then_recover": 10.0,
        "holder_concentration_score": 82.0,
        "holder_concentration_delta": 45.0,
        "exchange_inflow_zscore": 70.0,
        "whale_activity_score": 65.0,
    }
    matches = ManipulationPatternClassifier().classify(features)
    m_types = {m.manipulation_type for m in matches}
    assert "M4" in m_types

    res = compute_manipulation_scores(
        features,
        symbol="PEPE/USDT",
        onchain_features={
            "holder_concentration_score": 82.0,
            "holder_concentration_delta": 45.0,
            "exchange_inflow_zscore": 70.0,
            "whale_activity_score": 65.0,
        },
    )
    assert res.holder_concentration_score > 65.0
    assert res.data_quality["layer_c"] is True


def test_ml_stage_predictor_trains_lightgbm_and_predicts():
    from app.services.manipulation.model_interface import MLStagePredictor

    predictor = MLStagePredictor()
    assert not predictor.is_trained
    # Fallback before training
    fb = predictor.predict({"consolidation_score": 75.0, "breakout_velocity": 70.0})
    assert fb.manipulation_type == "M2"

    features = []
    types = []
    stages = []
    for i in range(15):
        features.append({"consolidation_score": 75.0 + i * 0.5, "breakout_velocity": 65.0, "holder_concentration_score": 10.0})
        types.append("M2")
        stages.append("markup")
    for i in range(15):
        features.append({"consolidation_score": 15.0, "breakout_velocity": 10.0, "holder_concentration_score": 82.0 + i * 0.4})
        types.append("M4")
        stages.append("accumulate")

    assert predictor.fit(features, types, stages) is True
    assert predictor.is_trained
    pred = predictor.predict({"consolidation_score": 12.0, "breakout_velocity": 12.0, "holder_concentration_score": 86.0})
    assert pred.manipulation_type == "M4"
    assert pred.stage_prediction == "accumulate"
    assert pred.confidence > 0.5
