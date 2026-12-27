"""Tests for prompt-aware multi-market symbol resolution and equity kline routing."""
from __future__ import annotations

import pytest

from app.services.research.report_builder import _gtimg_code, _is_equity
from app.services.research.symbol_resolver import resolve_symbol_and_market, resolve_symbol_sync


def test_resolve_chinese_stock_names_and_codes():
    assert resolve_symbol_sync("评估下宁德时代", "all") == ("300750.SZ", "a_share")
    assert resolve_symbol_sync("看看贵州茅台走势", "crypto") == ("600519.SH", "a_share")
    assert resolve_symbol_sync("分析 300750 风险", "all") == ("300750.SZ", "a_share")
    assert resolve_symbol_sync("00700.HK 估值如何", "all") == ("00700.HK", "hk_stock")
    assert resolve_symbol_sync("NVDA 还能突破吗", "all") == ("NVDA", "us_stock")
    assert resolve_symbol_sync("ETH 短期走势", "all") == ("ETH/USDT", "crypto")


@pytest.mark.asyncio
async def test_resolve_symbol_overrides_mismatched_default_symbol():
    sym, mkt = await resolve_symbol_and_market(
        "评估下宁德时代",
        explicit_symbol="BTC/USDT",
        explicit_market="crypto",
    )
    assert sym == "300750.SZ"
    assert mkt == "a_share"


@pytest.mark.asyncio
async def test_resolve_symbol_preserves_explicit_request_when_no_prompt():
    sym, mkt = await resolve_symbol_and_market(None, "ETH/USDT", "crypto")
    assert sym == "ETH/USDT"
    assert mkt == "crypto"


def test_equity_detection_and_gtimg_mapping():
    assert _is_equity("300750.SZ") is True
    assert _is_equity("00700.HK") is True
    assert _is_equity("NVDA") is True
    assert _is_equity("BTC/USDT") is False
    assert _gtimg_code("300750.SZ") == "sz300750"
    assert _gtimg_code("600519.SH") == "sh600519"
    assert _gtimg_code("00700.HK") == "hk00700"
    assert _gtimg_code("NVDA") == "usNVDA"


@pytest.mark.asyncio
async def test_resolve_sector_and_macro_free_form_queries():
    sym1, mkt1 = await resolve_symbol_and_market(
        "近期针对美股半导体 你有什么看法",
        explicit_symbol="AUTO",
        explicit_market="all",
    )
    assert sym1 == "SOXX"
    assert mkt1 == "us_stock"

    sym2, mkt2 = await resolve_symbol_and_market(
        "A股半导体近期资金流向",
        explicit_symbol="AUTO",
        explicit_market="all",
    )
    assert sym2 == "588000.SH"
    assert mkt2 == "a_share"

    sym3, mkt3 = await resolve_symbol_and_market(
        "美联储降息对全球资产配置和风险偏好有何影响",
        explicit_symbol="BTC/USDT",
        explicit_market="all",
    )
    assert sym3 == "MACRO"
    assert mkt3 == "macro"


def test_dsl_validator_accepts_multimarket_symbols():
    from app.services.dsl_validator import DSLValidator
    from app.services.research.strategy_drafter import _build_fallback_dsl

    validator = DSLValidator()
    for sym in ("BTC/USDT", "300750.SZ", "600519.SH", "00700.HK", "NVDA", "SOXX"):
        rep = validator.validate(_build_fallback_dsl(sym, "long"))
        assert rep.valid is True, f"Expected {sym} to validate, got {rep.errors}"

    for bad_sym in ("BTCUSDT", "ETHUSDT", "/USDT", "BTC/"):
        rep = validator.validate(_build_fallback_dsl(bad_sym, "long"))
        assert rep.valid is False
        assert any(e.code == "DSL_SYMBOL_NOT_ALLOWED" for e in rep.errors)


def test_normalize_ai_dsl_repairs_llm_omissions():
    from app.services.dsl_validator import DSLValidator
    from app.services.research.strategy_drafter import normalize_ai_dsl

    validator = DSLValidator()
    # Simulated real LLM output with missing max_open_trades, missing position_pct, and incomplete indicator_cross
    raw_llm = {
        "schema_version": "2.5",
        "symbols": ["300750.SZ"],
        "entry": {
            "logic": "AND",
            "rules": [{"rule_type": "indicator_threshold", "left_operand": "rsi", "operator": "<", "threshold": 30}],
        },
        "exit": {
            "logic": "OR",
            "rules": [{"type": "indicator_cross", "indicator": "close", "operator": "crosses_below", "cross_with": "ema25"}],
        },
        "risk": {"stoploss": 0.05},
    }
    normalized = normalize_ai_dsl(raw_llm, "300750.SZ", "1d")
    report = validator.validate(normalized)
    assert report.valid is True, f"Expected normalized DSL to validate, got {report.errors}"
    assert normalized["risk"]["max_open_trades"] == 3
    assert normalized["risk"]["stoploss"] == -0.05
    assert normalized["exit"]["rules"][0]["cross_indicator"] == "ema"
    assert normalized["exit"]["rules"][0]["cross_params"] == {"period": 25}
    assert normalized["exit"]["rules"][0]["direction"] == "crosses_below"


def test_resolve_joined_crypto_pair_and_crypto_hint_never_misroutes_to_us_stock():
    # Regression for real bug: "MAGMAUSDT 代币" previously fell through to EastMoney("代币") -> TKNQ us_stock
    assert resolve_symbol_sync("MAGMAUSDT 代币", "all") == ("MAGMA/USDT", "crypto")
    assert resolve_symbol_sync("帮我分析 magma 加密货币代币", "all") == ("MAGMA/USDT", "crypto")


@pytest.mark.asyncio
async def test_resolve_target_candidates_disambiguates_dex_tokens_and_short_typos(monkeypatch):
    from app.services.research import symbol_resolver as sr

    async def _fake_crypto(base_token: str):
        if base_token == "MAGMA":
            return [
                {
                    "symbol": "MAGMA/USDT",
                    "display_name": "Magma Finance (MAGMA)",
                    "market": "crypto",
                    "asset_subtype": "crypto_dex",
                    "exchange_or_chain": "SUI · cetus",
                    "price_text": "$0.0842 · 流动性 $1.20M",
                    "confidence": 0.86,
                    "asset_meta": {"chain_id": "sui", "pair_address": "0xabc"},
                }
            ]
        return []

    async def _fake_em(query: str, market_filter: str = "all"):
        if query == "MA":
            return [
                {
                    "symbol": "MA",
                    "display_name": "万事达 (MA)",
                    "market": "us_stock",
                    "asset_subtype": "us_stock",
                    "exchange_or_chain": "美股市场",
                    "price_text": "美股",
                    "confidence": 0.90,
                    "asset_meta": {"name": "万事达", "code": "MA"},
                }
            ]
        return []

    monkeypatch.setattr(sr, "_search_crypto_cex_and_dex", _fake_crypto)
    monkeypatch.setattr(sr, "_search_eastmoney_candidates", _fake_em)

    # 1. DEX-only crypto token asks user to confirm chain & pool instead of silently failing CEX/equity klines
    res_magma = await sr.resolve_target_candidates("MAGMAUSDT 代币", market_hint="all")
    assert res_magma["status"] == "ambiguous"
    assert res_magma["detected_market"] == "crypto"
    assert len(res_magma["candidates"]) == 1
    assert res_magma["candidates"][0]["asset_subtype"] == "crypto_dex"
    assert res_magma["candidates"][0]["asset_meta"]["chain_id"] == "sui"

    # 2. Short 2-char accidental input ("MA") triggers confirmation instead of launching blindly
    res_ma = await sr.resolve_target_candidates("MA", market_hint="all")
    assert res_ma["status"] == "ambiguous"
    assert res_ma["candidates"][0]["symbol"] == "MA"


def test_market_specific_tool_and_skill_routing():
    from app.services.research.multi_agent_orchestrator import _route_specialist_tools_for_market
    from app.services.research.spec_loader import select_skills_for_market

    # DEX crypto token gets crypto DEX/perp tool + crypto-dex-token skill, skips failing CEX kline/factor tools
    dex_tools = _route_specialist_tools_for_market(
        "quant",
        ["get_price_and_technicals", "get_factor_lab_scores"],
        market="crypto",
        asset_subtype="crypto_dex",
        mode="target_trading",
        is_non_ticker=False,
    )
    assert "get_crypto_derivatives_and_dex" in dex_tools
    assert "get_price_and_technicals" not in dex_tools
    assert "get_equity_fundamentals_and_flow" not in dex_tools

    dex_skills = [s.name for s in select_skills_for_market("crypto", asset_subtype="crypto_dex")]
    assert "crypto-dex-token" in dex_skills
    assert "a-share-t1" not in dex_skills

    # A-share stock gets equity fundamentals tool + a-share-t1 skill, NOT crypto DEX tool
    a_tools = _route_specialist_tools_for_market(
        "quant",
        ["get_price_and_technicals", "get_factor_lab_scores"],
        market="a_share",
        asset_subtype="a_share",
        mode="target_trading",
        is_non_ticker=False,
    )
    assert "get_equity_fundamentals_and_flow" in a_tools
    assert "get_crypto_derivatives_and_dex" not in a_tools
    a_skills = [s.name for s in select_skills_for_market("a_share", asset_subtype="a_share")]
    assert "a-share-t1" in a_skills
    assert "crypto-dex-token" not in a_skills
