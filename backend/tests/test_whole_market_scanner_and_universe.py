"""Tests for whole-market scanner funnel, DSL Universe validation, and multi-asset backtest engine."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.domain.strategy import StrategyV2
from app.models.scanner import MarketUniverseSnapshot
from app.models.strategy import BacktestRun
from app.models.tenant import Membership, Tenant
from app.models.user import User
from app.services.auth import create_access_token
from app.services.dsl_validator import DSLValidator
from app.services.market_scanner_service import MarketScannerService, score_universe
from app.services.market_snapshot_service import (
    L0FilterConfig,
    MarketSnapshotService,
    apply_l0_filters,
    build_offline_benchmark_universe,
    normalize_ccxt_tickers,
)
from app.services.universe_backtest_service import (
    UniverseBacktestService,
    generate_synthetic_universe_ohlcv,
)


def _auth_headers(session, *, role: str = "owner"):
    suffix = uuid.uuid4().hex[:8]
    user = User(
        username=f"scanner-{suffix}",
        email=f"scanner-{suffix}@example.com",
        hashed_password="x",
        is_active=True,
        is_superuser=True,
    )
    tenant = Tenant(name=f"ts-{suffix}", slug=f"ts-{suffix}")
    session.add_all([user, tenant])
    session.flush()
    session.add(Membership(user_id=user.id, tenant_id=tenant.id, role=role))
    session.commit()
    token = create_access_token({"sub": str(user.id), "tid": str(tenant.id), "role": role})
    return user, tenant, {"Authorization": f"Bearer {token}"}


def test_normalize_and_l0_filters():
    raw = {
        "BTC/USDT:USDT": {
            "last": 95000.0,
            "bid": 94995.0,
            "ask": 95005.0,
            "quoteVolume": 2_000_000_000.0,
            "percentage": 2.4,
            "high": 96000.0,
            "low": 93000.0,
        },
        "USDC/USDT": {
            "last": 1.0,
            "bid": 0.9999,
            "ask": 1.0001,
            "quoteVolume": 500_000_000.0,
            "percentage": 0.01,
        },
        "BTCUP/USDT": {
            "last": 12.0,
            "bid": 11.9,
            "ask": 12.1,
            "quoteVolume": 50_000_000.0,
            "percentage": 18.0,
        },
        "ILLIQ/USDT": {
            "last": 0.25,
            "bid": 0.24,
            "ask": 0.26,
            "quoteVolume": 500_000.0,
            "percentage": 15.0,
        },
        "ETH/BTC": {
            "last": 0.035,
            "bid": 0.0349,
            "ask": 0.0351,
            "quoteVolume": 100_000_000.0,
            "percentage": 1.2,
        },
    }
    items = normalize_ccxt_tickers(raw, funding_rates={"BTCUSDT": -0.0004})
    cfg = L0FilterConfig(quote_asset="USDT", min_24h_volume=10_000_000.0, max_spread_bps=30.0)
    eligible = apply_l0_filters(items, cfg)
    assert [i["symbol"] for i in eligible] == ["BTC/USDT"]
    assert eligible[0]["funding_rate"] == -0.0004


def test_normalize_flags_unpublished_change_and_volume():
    """A ticker that published neither `percentage` nor `open` has no 24h change: the 0.0
    placeholder must be flagged, never presented as a measured flat day."""
    raw = {
        "BTC/USDT": {"last": 95_000.0, "quoteVolume": 2_000_000_000.0, "percentage": 2.4},
        # Nothing published at all for change or turnover.
        "ETH/USDT": {"last": 3_300.0},
        # No percentage, but an open price gives a real change.
        "SOL/USDT": {"last": 220.0, "open": 200.0, "baseVolume": 1_000_000.0},
    }
    items = {i["symbol"]: i for i in normalize_ccxt_tickers(raw)}

    assert items["BTC/USDT"]["change_24h_known"] is True
    assert items["BTC/USDT"]["quote_volume_24h_known"] is True

    assert items["ETH/USDT"]["change_24h_pct"] == 0.0
    assert items["ETH/USDT"]["change_24h_known"] is False
    assert items["ETH/USDT"]["quote_volume_24h"] == 0.0
    assert items["ETH/USDT"]["quote_volume_24h_known"] is False

    assert items["SOL/USDT"]["change_24h_pct"] == 10.0
    assert items["SOL/USDT"]["change_24h_known"] is True
    assert items["SOL/USDT"]["quote_volume_24h"] == 220_000_000.0
    assert items["SOL/USDT"]["quote_volume_24h_known"] is True


def test_normalize_keeps_a_published_flat_day_known():
    raw = {"BTC/USDT": {"last": 95_000.0, "percentage": 0.0, "quoteVolume": 1_000.0}}
    item = normalize_ccxt_tickers(raw)[0]
    assert item["change_24h_pct"] == 0.0
    assert item["change_24h_known"] is True


def test_normalize_flags_a_missing_order_book_as_an_unmeasured_spread():
    """A ticker with no two-sided book falls back to bid == ask == last: the 0.0 bps spread is a
    placeholder for the maths, never a measured perfectly-tight book."""
    raw = {
        "BTC/USDT": {"last": 95_000.0, "bid": 94_995.0, "ask": 95_005.0, "quoteVolume": 1_000.0},
        "ETH/USDT": {"last": 3_300.0, "quoteVolume": 1_000.0},
        "SOL/USDT": {"last": 220.0, "bid": 0.0, "ask": 220.0, "quoteVolume": 1_000.0},
        "XRP/USDT": {"last": 1.0, "bid": 1.0, "ask": 1.0, "quoteVolume": 1_000.0},
    }
    items = {i["symbol"]: i for i in normalize_ccxt_tickers(raw)}

    assert items["BTC/USDT"]["spread_bps"] == 1.05
    assert items["BTC/USDT"]["spread_bps_known"] is True

    assert items["ETH/USDT"]["bid"] == items["ETH/USDT"]["ask"] == 3_300.0
    assert items["ETH/USDT"]["spread_bps"] == 0.0
    assert items["ETH/USDT"]["spread_bps_known"] is False

    assert items["SOL/USDT"]["spread_bps"] == 0.0
    assert items["SOL/USDT"]["spread_bps_known"] is False

    assert items["XRP/USDT"]["spread_bps"] == 0.0
    assert items["XRP/USDT"]["spread_bps_known"] is True


def test_l0_still_passes_an_item_whose_spread_is_unmeasured():
    items = normalize_ccxt_tickers({"ETH/USDT": {"last": 3_300.0, "quoteVolume": 50_000_000.0}})
    assert items[0]["spread_bps_known"] is False
    eligible = apply_l0_filters(
        items, L0FilterConfig(min_24h_volume=10_000_000.0, max_spread_bps=30.0)
    )
    assert [i["symbol"] for i in eligible] == ["ETH/USDT"]


def test_binance_perp_without_a_spot_book_is_flagged_unmeasured(monkeypatch):
    import app.services.apex_monster_engine as apex

    monkeypatch.setattr(apex, "fetch_binance_crypto_perp_symbols_sync", lambda: {"BTCUSDT"})

    def _fake_json(url, timeout=8.0):
        if url.endswith("/fapi/v1/premiumIndex"):
            return []
        if url.endswith("/fapi/v1/ticker/24hr"):
            return [
                {
                    "symbol": "BTCUSDT",
                    "lastPrice": "95000.0",
                    "highPrice": "96000.0",
                    "lowPrice": "93000.0",
                    "priceChangePercent": "2.4",
                    "quoteVolume": "1000.0",
                }
            ]
        return None  # both spot mirrors unavailable

    svc = MarketSnapshotService()
    monkeypatch.setattr(svc, "_rest_get_json", _fake_json)
    items = {i["symbol"]: i for i in svc._fetch_binance_rest_tickers()}

    assert items["BTC/USDT"]["bid"] == items["BTC/USDT"]["ask"] == 95_000.0
    assert items["BTC/USDT"]["spread_bps"] == 0.0
    assert items["BTC/USDT"]["spread_bps_known"] is False


def test_okx_swap_without_a_quote_is_flagged_unmeasured(monkeypatch):
    payload = {
        "code": "0",
        "data": [
            {"instId": "SOL-USDT-SWAP", "last": "150.0", "open24h": "140.0", "volCcy24h": "2000000"},
            {
                "instId": "BTC-USDT-SWAP",
                "last": "95000.0",
                "open24h": "94000.0",
                "bidPx": "94995.0",
                "askPx": "95005.0",
                "volCcy24h": "100",
            },
        ],
    }
    svc = MarketSnapshotService()
    monkeypatch.setattr(svc, "_rest_get_json", lambda url, timeout=8.0: payload)
    items = {i["symbol"]: i for i in svc._fetch_okx_swap_rest_tickers()}

    assert items["SOL/USDT"]["bid"] == items["SOL/USDT"]["ask"] == 150.0
    assert items["SOL/USDT"]["spread_bps"] == 0.0
    assert items["SOL/USDT"]["spread_bps_known"] is False
    assert items["BTC/USDT"]["spread_bps"] == 1.05
    assert items["BTC/USDT"]["spread_bps_known"] is True


def test_scanner_candidate_reflects_the_real_spread_flag():
    cand = MarketScannerService._serialize_candidate({"symbol": "BTC/USDT", "spread_bps": 0.0})
    assert cand["spread_bps"] == 0.0
    assert cand["spread_bps_known"] is False

    flagged = MarketScannerService._serialize_candidate(
        {"symbol": "BTC/USDT", "spread_bps": 0.0, "spread_bps_known": True}
    )
    assert flagged["spread_bps_known"] is True


def test_scanner_scan_and_hits_carry_the_spread_flag(session):
    _, tenant, _ = _auth_headers(session)
    items = normalize_ccxt_tickers(
        {
            "BTC/USDT": {
                "last": 95_000.0,
                "bid": 94_995.0,
                "ask": 95_005.0,
                "quoteVolume": 2_000_000_000.0,
                "percentage": 2.4,
            },
            "ETH/USDT": {"last": 3_300.0, "quoteVolume": 1_500_000_000.0, "percentage": 1.0},
        }
    )
    out = MarketScannerService().run_scan(
        session,
        tenant_id=tenant.id,
        preset_id="volume_surge",
        top_k=2,
        cooldown_minutes=0,
        override_items=items,
    )

    cands = {c["symbol"]: c for c in out["candidates"]}
    assert cands["BTC/USDT"]["spread_bps_known"] is True
    assert cands["ETH/USDT"]["spread_bps"] == 0.0
    assert cands["ETH/USDT"]["spread_bps_known"] is False

    hits = {h["symbol"]: h for h in out["hits"]}
    assert hits["BTC/USDT"]["spread_bps_known"] is True
    assert hits["ETH/USDT"]["spread_bps_known"] is False


def test_l1_scoring_and_l2_cooldown_and_signal_promotion(session):
    _, tenant, _ = _auth_headers(session)
    bench = build_offline_benchmark_universe()
    eligible = apply_l0_filters(bench, L0FilterConfig(min_24h_volume=10_000_000.0))

    # All 5 presets should rank without error
    for preset in ("volume_surge", "funding_squeeze", "rs_leaders", "oversold_reversal", "composite"):
        ranked = score_universe(eligible, preset_id=preset)
        assert len(ranked) == len(eligible)
        assert ranked[0]["score"] >= ranked[-1]["score"]

    svc = MarketScannerService()
    first = svc.run_scan(
        session,
        tenant_id=tenant.id,
        preset_id="volume_surge",
        top_k=5,
        cooldown_minutes=30,
        override_items=bench,
    )
    assert first["funnel"]["hits_emitted"] == 5
    assert first["funnel"]["cooldown_skipped"] == 0

    # Immediate rescan within cooldown window skips duplicates
    second = svc.run_scan(
        session,
        tenant_id=tenant.id,
        preset_id="volume_surge",
        top_k=5,
        cooldown_minutes=30,
        override_items=bench,
    )
    assert second["funnel"]["hits_emitted"] == 0
    assert second["funnel"]["cooldown_skipped"] == 5

    # Promote first hit to Signal + Paper position
    hit_id = uuid.UUID(first["hits"][0]["id"])
    promoted = svc.promote_hit(session, hit_id, tenant_id=tenant.id, open_paper=True)
    assert promoted["signal_id"]
    assert promoted["paper_position_id"]


def test_dsl_validator_accepts_and_checks_universe_spec():
    validator = DSLValidator()
    dsl = {
        "schema_version": "2.5",
        "timeframe": "1h",
        "symbols": ["BTC/USDT"],
        "universe": {
            "mode": "dynamic_screener",
            "market_id": "crypto",
            "exchange": "binance",
            "filters": {"quote_asset": "USDT", "min_24h_volume": 15_000_000},
            "rank_by": "volume_surge",
            "top_k": 8,
            "rebalance_interval": "4h",
            "max_open_trades": 5,
        },
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 45}],
        },
        "exit": {
            "logic": "OR",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 75}],
        },
        "position_sizing": {"type": "fixed_pct", "position_pct": 0.15},
        "risk": {"stoploss": -0.04, "max_open_trades": 5},
    }
    report = validator.validate(dsl)
    assert report.valid, [e.message for e in report.errors]
    assert report.parsed.universe.top_k == 8

    bad = dict(dsl, universe={"mode": "dynamic_screener", "rebalance_interval": "99h", "top_k": 0})
    bad_report = validator.validate(bad)
    assert not bad_report.valid


def test_universe_backtest_walk_forward_and_scanner_replay():
    syms = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "SUI/USDT", "TAO/USDT", "AVAX/USDT", "LINK/USDT", "PEPE/USDT"]
    candles = generate_synthetic_universe_ohlcv(syms, bars=180, timeframe="1h", seed=7)
    dsl = {
        "schema_version": "2.5",
        "timeframe": "1h",
        "symbols": ["BTC/USDT"],
        "universe": {
            "mode": "dynamic_screener",
            "rank_by": "volume_surge",
            "top_k": 4,
            "rebalance_interval": "4h",
            "max_open_trades": 3,
        },
        "entry": {
            "logic": "AND",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 48}],
        },
        "exit": {
            "logic": "OR",
            "rules": [{"type": "indicator_threshold", "indicator": "rsi", "params": {"period": 14}, "operator": ">", "value": 74}],
        },
        "position_sizing": {"type": "fixed_stake", "stake_amount": 1500},
        "risk": {"stoploss": -0.04, "minimal_roi": {"0": 0.08}, "max_open_trades": 3},
    }

    svc = UniverseBacktestService()
    wf = svc.run(
        dsl=dsl,
        mode="dynamic_screener",
        candles_by_symbol=candles,
        initial_capital=10_000.0,
        stake_amount=1_500.0,
        max_open_trades=3,
        data_source_mode="offline_benchmark",
    )
    assert wf.success
    assert len(wf.universe_windows) >= 10
    assert len(wf.equity_curve) == 160
    assert wf.metrics["universe_size"] == 8
    assert wf.metrics["total_trades"] > 0
    assert len(wf.symbol_breakdown) > 0

    replay = svc.run(
        dsl=dsl,
        mode="scanner_replay",
        candles_by_symbol=candles,
        initial_capital=10_000.0,
        stake_amount=1_500.0,
        max_open_trades=2,
        data_source_mode="offline_benchmark",
    )
    assert replay.success
    assert replay.scanner_events_summary["signals_triggered"] >= replay.scanner_events_summary["executed_trades"]


def test_scanner_api_end_to_end(client: TestClient, session):
    _, _, headers = _auth_headers(session)

    # 1. Presets
    presets_resp = client.get("/api/v2/scanner/presets", headers=headers)
    assert presets_resp.status_code == 200
    assert len(presets_resp.json()["presets"]) == 5

    # 2. Scan with explicit offline benchmark
    scan_resp = client.post(
        "/api/v2/scanner/scan",
        headers=headers,
        json={
            "preset_id": "rs_leaders",
            "top_k": 6,
            "cooldown_minutes": 0,
            "allow_offline_benchmark": True,
        },
    )
    assert scan_resp.status_code == 200
    body = scan_resp.json()
    assert body["funnel"]["l1_shortlisted"] == 6
    hit_id = body["hits"][0]["id"]

    # 3. Snapshot + Hits + Promote
    snap_resp = client.get("/api/v2/scanner/snapshot?allow_offline_benchmark=true", headers=headers)
    assert snap_resp.status_code == 200
    assert snap_resp.json()["l0_eligible_pairs"] > 5

    hits_resp = client.get("/api/v2/scanner/hits", headers=headers)
    assert hits_resp.status_code == 200
    assert any(h["id"] == hit_id for h in hits_resp.json()["items"])

    promote_resp = client.post(
        f"/api/v2/scanner/hits/{hit_id}/promote",
        headers=headers,
        json={"open_paper": True},
    )
    assert promote_resp.status_code == 200
    assert promote_resp.json()["paper_position_id"] is not None

    # 4. Profiles CRUD
    prof_resp = client.post(
        "/api/v2/scanner/profiles",
        headers=headers,
        json={"name": "Spot Surge Watcher", "preset_id": "volume_surge", "top_k": 10},
    )
    assert prof_resp.status_code == 201
    prof_id = prof_resp.json()["id"]
    list_prof = client.get("/api/v2/scanner/profiles", headers=headers)
    assert any(p["id"] == prof_id for p in list_prof.json()["items"])
    del_prof = client.delete(f"/api/v2/scanner/profiles/{prof_id}", headers=headers)
    assert del_prof.status_code == 200

    # 5. Universe Backtest persistence
    strat = StrategyV2(name="Multi-Asset Surge", strategy_type="rule_dsl", source_type="manual")
    session.add(strat)
    session.commit()

    bt_resp = client.post(
        "/api/v2/scanner/universe-backtest",
        headers=headers,
        json={
            "mode": "dynamic_screener",
            "rank_by": "volume_surge",
            "top_k": 5,
            "max_open_trades": 3,
            "allow_offline_benchmark": True,
            "persist": True,
        },
    )
    assert bt_resp.status_code == 200
    bt_data = bt_resp.json()
    assert bt_data["backtest_run_id"] is not None
    assert len(bt_data["symbol_breakdown"]) > 0
    row = session.get(BacktestRun, bt_data["backtest_run_id"])
    assert row is not None
    assert row.status == "completed"

    # 6. Multi-market (hk_stock / a_share / us_stock / all) support
    hk_resp = client.post(
        "/api/v2/scanner/scan",
        headers=headers,
        json={
            "preset_id": "volume_surge",
            "market_id": "hk_stock",
            "top_k": 5,
            "cooldown_minutes": 0,
            "allow_offline_benchmark": True,
        },
    )
    assert hk_resp.status_code == 200
    assert any(h["symbol"].endswith(".HK") for h in hk_resp.json()["hits"])

    all_resp = client.post(
        "/api/v2/scanner/scan",
        headers=headers,
        json={
            "preset_id": "composite",
            "market_id": "all",
            "top_k": 25,
            "cooldown_minutes": 0,
            "allow_offline_benchmark": True,
        },
    )
    assert all_resp.status_code == 200
    all_body = all_resp.json()
    mkts = {h["market_id"] for h in all_body["hits"]}
    assert {"crypto", "a_share", "us_stock", "hk_stock"}.issubset(mkts)
    assert all_body["breadth"]["total"] > 10
    assert len(all_body["sector_heatmap"]) >= 4

    # 7. Sector catalog + sector-filtered scan + sector universe backtest
    sec_list = client.get("/api/v2/scanner/sectors?market_id=a_share", headers=headers)
    assert sec_list.status_code == 200
    assert any(s["id"] == "a_nev_battery" for s in sec_list.json()["sectors"])

    sec_scan = client.post(
        "/api/v2/scanner/scan",
        headers=headers,
        json={
            "preset_id": "volume_surge",
            "market_id": "a_share",
            "sector_id": "a_ai_semi",
            "top_k": 8,
            "cooldown_minutes": 0,
            "allow_offline_benchmark": True,
        },
    )
    assert sec_scan.status_code == 200
    sec_hits = sec_scan.json()["candidates"]
    assert len(sec_hits) >= 2
    assert all(c["sector_id"] == "a_ai_semi" for c in sec_hits)

    sec_bt = client.post(
        "/api/v2/scanner/universe-backtest",
        headers=headers,
        json={
            "mode": "dynamic_screener",
            "market_id": "a_share",
            "sector_id": "a_ai_semi",
            "rank_by": "volume_surge",
            "top_k": 3,
            "max_open_trades": 2,
            "allow_offline_benchmark": True,
            "persist": False,
        },
    )
    assert sec_bt.status_code == 200
    sec_bt_data = sec_bt.json()
    assert sec_bt_data["sector_id"] == "a_ai_semi"
    assert len(sec_bt_data["universe_symbols"]) >= 2
    assert any(sb["sector_id"] == "a_ai_semi" for sb in sec_bt_data["sector_breakdown"])


def test_sector_prompt_resolution():
    import asyncio
    from app.services.research.symbol_resolver import resolve_symbol_and_market

    sym, mkt = asyncio.run(
        resolve_symbol_and_market("分析沪深A股新能源与锂电行业轮动与龙头对比", explicit_symbol="", explicit_market="a_share")
    )
    assert sym == "SECTOR:a_nev_battery"
    assert mkt == "a_share"

    # Explicit @mention still resolves to single stock even if industry word appears
    sym2, mkt2 = asyncio.run(
        resolve_symbol_and_market("@NVDA 在AI半导体行业中的龙头优势", explicit_symbol="", explicit_market="us_stock")
    )
    assert sym2 == "NVDA"
    assert mkt2 == "us_stock"


# ── Annualization and rebalance cadence must follow the real bar calendar ────


def test_periods_per_year_matches_the_bar_calendar():
    """Weekly/monthly bars and equity sessions used to fall back to the crypto
    bars-per-day table, inflating annualized statistics by 13x-27x."""
    from app.services.universe_backtest_service import _periods_per_year

    assert _periods_per_year("1h") == 24 * 365
    assert _periods_per_year("4h") == 6 * 365
    assert _periods_per_year("1d") == 365
    assert _periods_per_year("1w") == 52
    assert _periods_per_year("1M") == 12
    # A-share 1h bars: a 4-hour session, 252 trading days.
    assert _periods_per_year("1h", "a_share") == 4 * 252
    assert _periods_per_year("1d", "a_share") == 252
    assert _periods_per_year("30m", "us_stock") == 13 * 252


def test_rebalance_bars_follows_the_declared_interval():
    from app.services.universe_backtest_service import _rebalance_bars

    # Unchanged for the combinations that were already correct.
    assert _rebalance_bars("1d", "1w") == 5
    assert _rebalance_bars("1d", "1M") == 21
    assert _rebalance_bars("1w", "1w") == 1
    assert _rebalance_bars("1w", "1M") == 4
    assert _rebalance_bars("1h", "4h") == 4
    assert _rebalance_bars("1h", "1d") == 24
    assert _rebalance_bars("5m", "15m") == 3

    # Weekly/monthly intervals used to collapse to "every bar".
    assert _rebalance_bars("1h", "1w") == 168
    assert _rebalance_bars("4h", "1w") == 42
    assert _rebalance_bars("15m", "1M") == 2880
    # An interval shorter than the bar cannot rebalance faster than the bar itself.
    assert _rebalance_bars("1w", "1d") == 1


def _measured_item(symbol: str, **overrides):
    item = {
        "market_id": "crypto",
        "exchange": "binance",
        "symbol": symbol,
        "base_asset": symbol.split("/", 1)[0],
        "quote_asset": "USDT",
        "price": 100.0,
        "bid": 99.9,
        "ask": 100.1,
        "spread_bps": 20.0,
        "spread_bps_known": True,
        "change_24h_pct": 2.5,
        "change_24h_known": True,
        "range_24h_pct": 4.0,
        "quote_volume_24h": 50_000_000.0,
        "quote_volume_24h_known": True,
        "funding_rate": None,
        "volume_ratio": 1.8,
        "ts": 1,
    }
    item.update(overrides)
    return item


def test_persisted_snapshot_never_stores_an_unmeasured_row(session):
    """The table has no column for "unknown", so a row the upstream could not measure must not be
    stored: its placeholder 0.0 would be replayed later as a flat day or a tight book."""
    svc = MarketSnapshotService()
    written = svc.persist_snapshot(
        session,
        [
            _measured_item("BTC/USDT"),
            _measured_item("ETH/USDT", change_24h_pct=0.0, change_24h_known=False),
            _measured_item("SOL/USDT", spread_bps=0.0, spread_bps_known=False),
            _measured_item("XRP/USDT", quote_volume_24h=0.0, quote_volume_24h_known=False),
            _measured_item("DOGE/USDT", price=0.0),
        ],
    )
    session.commit()

    assert written == 1
    assert [r.symbol for r in session.query(MarketUniverseSnapshot).all()] == ["BTC/USDT"]


def test_db_snapshot_replay_invents_neither_a_book_nor_a_range(session):
    svc = MarketSnapshotService()
    svc.persist_snapshot(session, [_measured_item("BTC/USDT")])
    session.commit()

    rows = svc.load_latest_db_snapshot(session, market_id="crypto", exchange="binance")
    assert len(rows) == 1
    row = rows[0]

    assert row["price"] == 100.0
    assert row["change_24h_pct"] == 2.5
    assert row["quote_volume_24h"] == 50_000_000.0
    assert row["spread_bps"] == 20.0
    assert row["spread_bps_known"] is True
    assert row["quote_volume_24h_known"] is True

    # No book and no high/low were ever stored for this row.
    assert row["bid"] is None
    assert row["ask"] is None
    assert row["bid_ask_known"] is False
    assert row["range_24h_pct"] is None
    assert row["range_24h_pct_known"] is False

    # A minimum-range gate cannot be satisfied by a range nobody measured.
    cfg = L0FilterConfig(quote_asset="USDT", min_24h_volume=1.0, min_24h_range_pct=1.0)
    assert apply_l0_filters(rows, cfg) == []
    # Without a range gate the row is still eligible.
    cfg = L0FilterConfig(quote_asset="USDT", min_24h_volume=1.0)
    assert [i["symbol"] for i in apply_l0_filters(rows, cfg)] == ["BTC/USDT"]


def test_legacy_zero_volume_row_is_replayed_as_unknown(session):
    """Rows captured before unmeasured rows were filtered out may hold placeholder zeros."""
    session.add(
        MarketUniverseSnapshot(
            market_id="crypto",
            exchange="binance",
            symbol="ETH/USDT",
            quote_asset="USDT",
            price=3_300.0,
            change_24h_pct=0.0,
            quote_volume_24h=0.0,
            spread_bps=0.0,
            funding_rate=None,
            volume_ratio=1.0,
            captured_at=datetime.now(timezone.utc),
        )
    )
    session.commit()

    row = MarketSnapshotService().load_latest_db_snapshot(
        session, market_id="crypto", exchange="binance"
    )[0]
    assert row["quote_volume_24h_known"] is False
    assert row["spread_bps_known"] is False
