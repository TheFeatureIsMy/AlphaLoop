# Tests for sentiment router, service, and FinBERT adapter (keyword fallback).
from __future__ import annotations

import pytest


class TestFinBERTAdapter:
    def test_positive_keywords(self):
        from app.services.sentiment_finbert import FinBERTAdapter
        adapter = FinBERTAdapter()
        result = adapter.analyze_text("profit growth bullish upgrade")
        assert result["label"] == "positive"
        assert result["score"] > 0
        assert result["model"] == "keyword_fallback"

    def test_negative_keywords(self):
        from app.services.sentiment_finbert import FinBERTAdapter
        adapter = FinBERTAdapter()
        result = adapter.analyze_text("loss decline bearish risk")
        assert result["label"] == "negative"
        assert result["score"] < 0
        assert result["model"] == "keyword_fallback"

    def test_neutral_no_keywords(self):
        from app.services.sentiment_finbert import FinBERTAdapter
        adapter = FinBERTAdapter()
        result = adapter.analyze_text("the weather is fine today")
        assert result["label"] == "neutral"
        assert result["score"] == 0.0

    def test_mixed_keywords_yield_neutral(self):
        from app.services.sentiment_finbert import FinBERTAdapter
        adapter = FinBERTAdapter()
        result = adapter.analyze_text("profit loss")
        assert result["label"] == "neutral"

    def test_model_loaded_is_bool(self):
        from app.services.sentiment_finbert import FinBERTAdapter
        adapter = FinBERTAdapter()
        assert isinstance(adapter.model_loaded, bool)


class TestAnalyzeSentiment:
    def test_returns_expected_keys(self):
        from app.services.sentiment_service import analyze_sentiment
        result = analyze_sentiment("profit growth bullish")
        assert set(result.keys()) == {
            "text", "sentiment", "score",
            "positive_prob", "negative_prob",
        }
        assert result["sentiment"] == "positive"

    def test_negative_text(self):
        from app.services.sentiment_service import analyze_sentiment
        result = analyze_sentiment("loss decline bearish risk")
        assert result["sentiment"] == "negative"

    def test_neutral_text(self):
        from app.services.sentiment_service import analyze_sentiment
        result = analyze_sentiment("hello world")
        assert result["sentiment"] == "neutral"

    def test_text_truncation(self):
        from app.services.sentiment_service import analyze_sentiment
        long_text = "profit " * 500
        result = analyze_sentiment(long_text)
        assert len(result["text"]) <= 200


class TestGetMarketSentiment:
    def test_returns_unavailable_when_no_live_data(self, monkeypatch):
        from app.services.sentiment_service import get_market_sentiment

        monkeypatch.setattr("app.services.market_data.market_data_service.get_ohlcv_sync", lambda *a, **k: [])
        monkeypatch.setattr("app.services.sentiment_service._fetch_fng_history", lambda days: [])
        result = get_market_sentiment("BTC/USDT", days=5)
        assert result["symbol"] == "BTC/USDT"
        assert result["state"] == "data_source_unavailable"
        assert result["trend"] == []
        assert result["average_score"] is None
        assert result["simulated"] is False

    def test_returns_trend_data_from_live_bars(self, monkeypatch):
        from app.services.sentiment_service import get_market_sentiment

        fake_bars = [
            {"close": 100.0 + i * 2.0, "volume": 1000 + i * 10}
            for i in range(10)
        ]
        monkeypatch.setattr("app.services.market_data.market_data_service.get_ohlcv_sync", lambda *a, **k: fake_bars)
        monkeypatch.setattr("app.services.sentiment_service._fetch_fng_history", lambda days: [])
        result = get_market_sentiment("BTC/USDT", days=5)
        assert result["state"] == "healthy"
        assert result["simulated"] is False
        assert len(result["trend"]) == 5
        expected = round(sum(d["score"] for d in result["trend"]) / 5, 3)
        assert result["average_score"] == expected
        for item in result["trend"]:
            assert 0 <= item["score"] <= 1


class TestGetSentimentSummary:
    def test_returns_unavailable_when_offline(self, monkeypatch):
        from app.services.sentiment_service import get_sentiment_summary

        monkeypatch.setattr("app.services.market_data.market_data_service.get_ohlcv_sync", lambda *a, **k: [])
        monkeypatch.setattr("app.services.sentiment_service._fetch_fng_history", lambda days: [])
        result = get_sentiment_summary()
        assert result["state"] == "data_source_unavailable"
        assert result["market_overview"] == []
        assert result["fear_greed_index"] is None
        assert result["simulated"] is False

    def test_returns_four_symbols_and_fear_greed_from_live(self, monkeypatch):
        from app.services.sentiment_service import get_sentiment_summary

        fake_bars = [{"close": 100.0 + i, "volume": 500} for i in range(10)]
        monkeypatch.setattr("app.services.market_data.market_data_service.get_ohlcv_sync", lambda *a, **k: fake_bars)
        monkeypatch.setattr("app.services.sentiment_service._fetch_fng_history", lambda days: [{"value": "68"}])
        result = get_sentiment_summary()
        assert result["state"] == "healthy"
        assert result["simulated"] is False
        assert len(result["market_overview"]) == 4
        assert result["fear_greed_index"] == 68
        assert result["fear_greed_label"] == "贪婪"


class TestSentimentRouter:
    def test_analyze_endpoint(self, client):
        resp = client.post("/sentiment/analyze", json={"text": "profit growth bullish"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["sentiment"] == "positive"

    def test_market_sentiment_endpoint(self, client):
        resp = client.get("/sentiment/market/BTCUSDT?days=3")
        assert resp.status_code == 200
        data = resp.json()
        assert data["symbol"] == "BTCUSDT"
        assert data["period_days"] == 3
        assert data["simulated"] is False
        assert data["state"] in ("healthy", "data_source_unavailable")

    def test_market_sentiment_invalid_days(self, client):
        resp = client.get("/sentiment/market/BTCUSDT?days=0")
        assert resp.status_code == 422

    def test_market_sentiment_days_too_large(self, client):
        resp = client.get("/sentiment/market/BTCUSDT?days=99")
        assert resp.status_code == 422

    def test_summary_endpoint_empty_db(self, client):
        resp = client.get("/sentiment/summary")
        assert resp.status_code == 200
        data = resp.json()
        assert "market_overview" in data
        assert "fear_greed_index" in data
        assert data["simulated"] is False
        assert data["data_source"]["simulated"] is False

    def test_create_and_list_records(self, client):
        resp = client.post("/sentiment/records", json={
            "symbol": "BTC/USDT",
            "source": "news",
            "score": 0.85,
        })
        assert resp.status_code == 201
        created = resp.json()
        assert created["symbol"] == "BTC/USDT"
        assert created["score"] == 0.85
        assert "id" in created

        resp2 = client.get("/sentiment/records")
        assert resp2.status_code == 200
        records = resp2.json()
        assert len(records) >= 1
        assert records[0]["symbol"] == "BTC/USDT"

    def test_list_records_by_symbol(self, client):
        client.post("/sentiment/records", json={
            "symbol": "ETH/USDT", "source": "social", "score": 0.3,
        })
        client.post("/sentiment/records", json={
            "symbol": "BTC/USDT", "source": "social", "score": 0.7,
        })
        resp = client.get("/sentiment/records?symbol=ETH%2FUSDT")
        assert resp.status_code == 200
        records = resp.json()
        assert len(records) == 1
        assert records[0]["symbol"] == "ETH/USDT"

    def test_summary_with_db_records(self, client):
        for score in [0.8, 0.75, 0.7]:
            client.post("/sentiment/records", json={
                "symbol": "BTC/USDT", "source": "news", "score": score,
            })
        resp = client.get("/sentiment/summary")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["market_overview"]) >= 1
        btc = next(s for s in data["market_overview"] if s["symbol"] == "BTC/USDT")
        assert btc["sentiment"] == "positive"
        assert data["data_source"]["simulated"] is False
