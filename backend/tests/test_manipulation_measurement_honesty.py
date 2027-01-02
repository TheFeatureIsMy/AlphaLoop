"""Honesty tests for the manipulation radar: an input nobody measured must never be scored."""
from __future__ import annotations

import asyncio

import pytest

from app.services.manipulation.classifier import ManipulationPatternClassifier
from app.services.manipulation.cross_market_adapter import MockCrossMarketAdapter
from app.services.manipulation.cross_market_features import (
    CROSS_MARKET_FEATURE_KEYS,
    compute_cross_market_features,
)
from app.services.manipulation.features import PRICE_FEATURE_KEYS, compute_all_features
from app.services.manipulation.live_adapters import LiveOnchainAdapter, LiveSocialAdapter
from app.services.manipulation.onchain_adapter import MockOnchainAdapter
from app.services.manipulation.onchain_features import ONCHAIN_FEATURE_KEYS, compute_onchain_features
from app.services.manipulation.orderbook_adapter import MockOrderbookAdapter
from app.services.manipulation.orderbook_features import ORDERBOOK_FEATURE_KEYS, compute_orderbook_features
from app.services.manipulation.radar_service import build_evidence_layers
from app.services.manipulation.scoring import compute_manipulation_scores
from app.services.manipulation.social_adapter import MockSocialAdapter
from app.services.manipulation.social_features import SOCIAL_FEATURE_KEYS, compute_social_features

_SOCIAL_FIELDS = (
    "twitter_mentions_1h",
    "twitter_mentions_24h",
    "mention_velocity",
    "kol_mention_count",
    "kol_avg_followers",
    "telegram_message_velocity",
    "reddit_posts_24h",
    "sentiment_score",
    "fear_greed_index",
    "google_trend_zscore",
)


class _StubFeed:
    def __init__(self, payload: dict):
        self._payload = payload

    async def fetch_onchain_metrics(self, creds, cfg, symbol):
        return self._payload

    async def fetch_symbol_sentiment_feed(self, creds, cfg, symbol):
        return self._payload


def _flat_candles(n: int) -> list[dict[str, float]]:
    """A calm but fully measurable series: small real bodies, tight range, constant volume."""
    return [
        {"open": 100.0, "high": 100.12, "low": 99.88, "close": 100.1, "volume": 1000.0}
        for _ in range(n)
    ]


def test_unmeasured_social_inputs_are_not_scored():
    snapshots = [s.to_dict() for s in MockSocialAdapter().get_history("DOGE/USDT", limit=48)]
    for snap in snapshots:
        snap["unmeasured"] = ["mention_velocity", "kol_mention_count", "kol_avg_followers"]

    features = compute_social_features(snapshots)

    assert "sentiment_extreme_score" in features
    for key in ("social_mention_velocity", "kol_pump_score", "retail_fomo_score", "social_price_divergence"):
        assert key not in features


def test_flat_social_baseline_without_acceleration_scores_zero():
    snapshots = [
        {
            "mention_velocity": 1.0,
            "kol_mention_count": 0,
            "kol_avg_followers": 0,
            "telegram_message_velocity": 1.0,
            "sentiment_score": 0.0,
            "fear_greed_index": 50,
            "google_trend_zscore": 0.0,
            "unmeasured": [],
        }
        for _ in range(30)
    ]

    assert compute_social_features(snapshots)["social_mention_velocity"] == 0.0


def test_flat_onchain_baseline_still_scores_a_real_inflow_spike():
    snapshots = [
        {
            "top_10_holder_pct": 40.0,
            "exchange_inflow_24h": 100.0,
            "whale_transfer_count": 1,
            "new_holders_24h": 10,
            "unmeasured": [],
        }
        for _ in range(25)
    ]
    snapshots[-1]["exchange_inflow_24h"] = 400.0

    assert compute_onchain_features(snapshots)["exchange_inflow_zscore"] > 0.0


def test_unmeasured_onchain_inputs_are_not_scored():
    snapshots = [s.to_dict() for s in MockOnchainAdapter().get_history("PEPE/USDT", limit=30)]
    for snap in snapshots:
        snap["unmeasured"] = ["top_10_holder_pct", "whale_transfer_count"]

    features = compute_onchain_features(snapshots)

    assert "exchange_inflow_zscore" in features
    for key in ("holder_concentration_score", "holder_concentration_delta", "whale_activity_score"):
        assert key not in features


def test_holder_concentration_is_not_diluted_by_unmeasured_components():
    result = compute_manipulation_scores(
        {}, symbol="PEPE/USDT", onchain_features={"holder_concentration_score": 80.0},
    )

    assert result.holder_concentration_score == 80.0


def test_live_onchain_marks_unmeasured_metrics_and_keeps_real_zeros(monkeypatch):
    async def fake_fetch_json(url, *, params=None, headers=None, timeout_s=10.0):
        if "gopluslabs" in url:
            return 200, {
                "result": {
                    "0x6982508145454ce325ddbe47a25d4ec3d2311933": {
                        "holders": [{"percent": "0.35"}, {"percent": "0.25"}],
                        "holder_count": "4242",
                    }
                }
            }
        if "dexscreener" in url:
            return 200, {"pairs": [{"volume": {"h24": 1234.5}}]}
        return 404, None

    monkeypatch.setattr("app.services.manipulation.live_adapters.fetch_json", fake_fetch_json)
    feed = _StubFeed({"exchange_inflow_24h": 0, "whale_transfer_count": 3})
    adapter = LiveOnchainAdapter(provider_feeds=[(feed, {}, {})])

    snap = asyncio.run(adapter._fetch_snapshot_async("PEPE/USDT"))

    assert snap.top_10_holder_pct == 60.0
    assert snap.exchange_inflow_24h == 0.0
    assert "exchange_inflow_24h" not in snap.unmeasured
    assert snap.whale_transfer_count == 3
    # holder_count is not a contract-interaction count, so the metric stays unmeasured.
    assert "contract_interactions" in snap.unmeasured
    assert snap.contract_interactions == 0
    assert "new_holders_24h" in snap.unmeasured
    assert "exchange_outflow_24h" in snap.unmeasured
    assert snap.data_quality == round(1 - len(snap.unmeasured) / 9, 2)


def test_live_social_uses_provider_polarity_and_marks_the_rest_unmeasured(monkeypatch):
    async def fake_fetch_json(url, *, params=None, headers=None, timeout_s=10.0):
        if "alternative.me" in url:
            return 200, {"data": [{"value": "72"}]}
        return 404, None

    monkeypatch.setattr("app.services.manipulation.live_adapters.fetch_json", fake_fetch_json)
    feed = _StubFeed({"provider": "stub", "score": 0.4, "texts": ["synthetic summary"]})
    adapter = LiveSocialAdapter(provider_feeds=[(feed, {}, {})])

    snap = asyncio.run(adapter._fetch_snapshot_async("BTC/USDT"))

    assert snap.sentiment_score == 0.4
    assert snap.fear_greed_index == 72
    assert snap.twitter_mentions_1h == 0
    assert snap.twitter_mentions_24h == 0
    assert snap.mention_velocity == 0.0
    for key in (
        "twitter_mentions_1h",
        "twitter_mentions_24h",
        "mention_velocity",
        "kol_mention_count",
        "kol_avg_followers",
        "telegram_message_velocity",
        "reddit_posts_24h",
        "google_trend_zscore",
    ):
        assert key in snap.unmeasured
    assert "sentiment_score" not in snap.unmeasured
    assert "fear_greed_index" not in snap.unmeasured
    assert snap.data_quality == 0.2


def test_live_social_reports_nothing_when_no_source_published_sentiment(monkeypatch):
    async def offline(*args, **kwargs):
        return 0, None

    monkeypatch.setattr("app.services.manipulation.live_adapters.fetch_json", offline)
    feed = _StubFeed({"provider": "stub", "items": []})
    adapter = LiveSocialAdapter(provider_feeds=[(feed, {}, {})])

    snap = asyncio.run(adapter._fetch_snapshot_async("BTC/USDT"))

    assert snap.data_quality == 0.0
    assert set(snap.unmeasured) == set(_SOCIAL_FIELDS)


def test_evidence_quality_is_measured_coverage():
    orderbook = {"spoof_score": 40.0, "depth_imbalance_score": 20.0}
    result = compute_manipulation_scores(orderbook, symbol="BTC/USDT", orderbook_features=orderbook)

    layers = build_evidence_layers(result)

    assert layers["B_orderbook"]["available"] is True
    assert layers["B_orderbook"]["quality"] == 0.4
    assert layers["C_onchain"]["available"] is False
    assert layers["C_onchain"]["quality"] == 0.0


def test_classifier_evidence_omits_unmeasured_features():
    matches = ManipulationPatternClassifier().classify({"kol_pump_score": 80.0})

    m3 = next(m for m in matches if m.manipulation_type == "M3")
    assert m3.evidence == {"kol_pump_score": 80.0}


def test_feature_key_tuples_match_fully_measured_mock_output():
    assert set(compute_all_features(_flat_candles(30))) == set(PRICE_FEATURE_KEYS)
    assert set(
        compute_orderbook_features([s.to_dict() for s in MockOrderbookAdapter().get_history("BTC/USDT", limit=60)])
    ) == set(ORDERBOOK_FEATURE_KEYS)
    assert set(
        compute_cross_market_features([s.to_dict() for s in MockCrossMarketAdapter().get_history("BTC/USDT", limit=35)])
    ) == set(CROSS_MARKET_FEATURE_KEYS)
    assert set(
        compute_onchain_features([s.to_dict() for s in MockOnchainAdapter().get_history("PEPE/USDT", limit=30)])
    ) == set(ONCHAIN_FEATURE_KEYS)
    assert set(
        compute_social_features([s.to_dict() for s in MockSocialAdapter().get_history("DOGE/USDT", limit=48)])
    ) == set(SOCIAL_FEATURE_KEYS)


def test_unsatisfied_price_windows_are_not_scored():
    assert compute_all_features(_flat_candles(4)) == {}


def test_price_sub_scores_are_not_diluted_by_unmeasured_features():
    result = compute_manipulation_scores({"wick_ratio_up": 90.0, "wick_ratio_down": 90.0})

    assert result.stop_hunt_score == 90.0
    assert result.data_quality["stop_hunt"] is True
    assert result.data_quality["pump_dump"] is False
    assert result.data_quality["liquidity_trap"] is False
    assert result.data_quality["layer_a"] is True


def test_a_scan_nobody_could_measure_is_unassessed_not_low_risk():
    result = compute_manipulation_scores({})

    assert result.risk_level == "unassessed"
    assert result.manipulation_score == 0.0
    assert result.data_quality["assessed"] is False
    assert "no manipulation layer could be measured" in result.reasoning


def test_unmeasured_orderbook_inputs_are_not_scored():
    snapshots = [s.to_dict() for s in MockOrderbookAdapter().get_history("BTC/USDT", limit=60)]
    for snap in snapshots:
        snap["unmeasured"] = ["cancel_rate_5m", "spoof_pattern_count", "large_order_count"]

    features = compute_orderbook_features(snapshots)

    assert "spoof_score" not in features
    assert "large_order_pressure" not in features
    assert "depth_imbalance_score" in features
    assert "liquidity_void_score" in features


def test_unmeasured_cross_market_inputs_are_not_scored():
    snapshots = [s.to_dict() for s in MockCrossMarketAdapter().get_history("BTC/USDT", limit=35)]
    for snap in snapshots:
        snap["unmeasured"] = ["basis_pct", "liquidation_24h_long", "liquidation_24h_short"]

    features = compute_cross_market_features(snapshots)

    assert "basis_zscore" not in features
    assert "liquidation_imbalance" not in features
    assert "funding_rate_zscore" in features
    assert "oi_surge_score" in features
    # The composite renormalizes over the measured parts instead of averaging in zeros.
    assert features["cross_market_squeeze_score"] == pytest.approx(
        (features["funding_rate_zscore"] * 0.30 + features["oi_surge_score"] * 0.25) / 0.55
    )


def test_evidence_layer_is_unavailable_when_no_component_was_measured():
    result = compute_manipulation_scores({}, symbol="BTC/USDT")

    layers = build_evidence_layers(result)

    for layer in layers.values():
        assert layer["available"] is False
        assert layer["score"] == 0.0
        assert layer["quality"] == 0.0


def test_evidence_layer_features_carry_measured_values_only():
    orderbook = {"spoof_score": 40.0, "depth_imbalance_score": 20.0}
    result = compute_manipulation_scores(
        {"wick_ratio_up": 90.0, "wick_ratio_down": 90.0, **orderbook},
        symbol="BTC/USDT",
        orderbook_features=orderbook,
    )

    layers = build_evidence_layers(result)

    assert layers["A_price"]["features"] == {
        "wick_ratio_up": {"value": 90.0},
        "wick_ratio_down": {"value": 90.0},
    }
    assert layers["B_orderbook"]["features"] == {
        "spoof_score": {"value": 40.0},
        "depth_imbalance_score": {"value": 20.0},
    }
    # Nothing was measured for the remaining layers, so they carry no features at all.
    for key in ("C_onchain", "D_social", "E_cross_market"):
        assert layers[key]["features"] == {}


def test_lifecycle_does_not_read_an_unmeasured_feature_as_calm():
    from app.services.manipulation.lifecycle import ManipulationLifecycleTracker

    tracker = ManipulationLifecycleTracker()

    assert tracker.evaluate_transition("accumulate", {}) == "accumulate"
    assert tracker.evaluate_transition("markup", {}) == "markup"
    assert tracker.evaluate_transition("collapse", {}) == "collapse"
    assert tracker.evaluate_transition("accumulate", {"consolidation_score": 10.0}) == "false_alarm"
    assert tracker.evaluate_transition("collapse", {"volume_zscore": 5.0, "price_range_spike": 5.0}) == "completed"
