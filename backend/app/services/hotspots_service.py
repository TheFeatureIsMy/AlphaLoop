"""Unified Breaking News Hotspots & X (Twitter) Live Feed Service."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.services.manipulation.radar_service import _collect_provider_feeds
from app.services.providers.http_client import base_asset, fetch_json, news_instant, normalize_news_timestamp
from app.services.sentiment_finbert import FinBERTAdapter

logger = logging.getLogger(__name__)

_CACHE: dict[tuple[int | None, str], tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_S = 60.0
_UNDATED = datetime.min.replace(tzinfo=timezone.utc)


def _hotspots_redis():
    import os
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    try:
        import redis
        from app.config import settings
        return redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=0.5, socket_timeout=0.5)
    except Exception:
        return None

_TICKER_SET = {
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "PEPE", "SHIB",
    "AVAX", "SUI", "ARB", "OP", "UNI", "LINK", "AAVE", "ENA",
    "ONDO", "LDO", "WLD", "TON", "ADA", "DOT", "NEAR", "APT",
    "NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "META", "GOOGL", "AMD",
    "SMH", "SPY", "QQQ", "TSM", "AVGO", "MSTR", "COIN", "BABA",
}

_CATALYST_WORDS = (
    "etf", "sec", "hack", "exploit", "listing", "binance", "coinbase",
    "upgrade", "mainnet", "airdrop", "burn", "unlock", "liquidation",
    "surge", "dump", "whale", "fed", "rate", "halving", "breaking",
    "earnings", "guidance", "buyback", "tariff", "cpi", "fomc",
    "涨停", "算力", "芯片", "回购", "预增", "分红", "降息", "美联储", "突破",
)


def extract_tickers(text: str) -> list[str]:
    """Extract mentioned crypto tickers such as '$SOL' or standalone uppercase symbols."""
    upper = text.upper()
    found: list[str] = []
    for sym in re.findall(r"\$([A-Z]{2,8})\b", upper):
        if sym not in found:
            found.append(sym)
    for token in re.findall(r"\b([A-Z]{2,6})\b", upper):
        if token in _TICKER_SET and token not in found:
            found.append(token)
    return found[:5]


def compute_heat_score(title: str, source: str, votes: dict | None = None) -> float:
    """Estimate normalized catalyst heat score (0..100)."""
    lower = title.lower()
    score = 42.0
    if source.startswith("x_"):
        score += 14.0
    elif source == "cryptopanic":
        score += 10.0
    hits = sum(1 for kw in _CATALYST_WORDS if kw in lower)
    score += min(30.0, hits * 8.5)
    if isinstance(votes, dict):
        pos = int(votes.get("positive") or 0) + int(votes.get("important") or 0) * 2
        neg = int(votes.get("negative") or 0)
        score += min(20.0, (pos + neg) * 1.5)
    return round(min(100.0, max(10.0, score)), 1)


class HotspotsService:
    """Aggregates breaking crypto news and X/Twitter feeds with FinBERT scoring."""

    def __init__(self) -> None:
        self._finbert = FinBERTAdapter()

    async def get_feed(
        self,
        db: Session | None,
        tenant_id: int | None,
        *,
        symbol: str | None = None,
        source: str | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        cache_key = (tenant_id, (symbol or "").upper())
        now = time.monotonic()
        cached = _CACHE.get(cache_key)
        if cached and (now - cached[0]) < _CACHE_TTL_S and not source:
            payload = dict(cached[1])
            payload["items"] = payload["items"][:limit]
            return payload
        redis_key = f"alphaloop:hotspots:feed:{tenant_id or 0}:{(symbol or 'ALL').upper()}"
        r = _hotspots_redis() if not source else None
        if r is not None:
            try:
                import json
                raw_redis = r.get(redis_key)
                if raw_redis:
                    payload = json.loads(raw_redis)
                    _CACHE[cache_key] = (now, payload)
                    out_cached = dict(payload)
                    out_cached["items"] = (out_cached.get("items") or [])[:limit]
                    return out_cached
            except Exception:
                pass

        raw_items: list[dict[str, Any]] = []
        active_sources: list[str] = []
        query_sym = symbol or "BTC/USDT"

        # 1) Query tenant-configured News + Social providers (including X / LunarCrush / CryptoPanic)
        if db is not None:
            feeds = _collect_provider_feeds(db, tenant_id, ("news", "social"))
            tasks = []
            for adapter, creds, cfg in feeds:
                fn = getattr(adapter, "fetch_symbol_sentiment_feed", None)
                if fn is not None:
                    tasks.append(fn(creds, cfg, query_sym))
            if tasks:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for res in results:
                    if isinstance(res, dict):
                        prov = str(res.get("provider") or "")
                        if prov and prov not in active_sources:
                            active_sources.append(prov)
                        for it in res.get("items") or []:
                            if isinstance(it, dict) and it.get("title"):
                                raw_items.append(it)

        # 2) Zero-config public fallback feeds (CryptoPanic rising + CryptoCompare general news)
        if not raw_items:
            raw_items, public_sources = await self._fetch_public_hotspots(symbol)
            for s in public_sources:
                if s not in active_sources:
                    active_sources.append(s)

        # Normalize, score with FinBERT, extract tickers, deduplicate
        seen_titles: set[str] = set()
        scored: list[dict[str, Any]] = []
        asset_filter = base_asset(symbol) if symbol else None

        for it in raw_items:
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            norm = title[:80].lower()
            if norm in seen_titles:
                continue
            seen_titles.add(norm)

            src = str(it.get("source") or "news")
            if source and source != "all" and not src.startswith(source):
                continue

            tickers = extract_tickers(title)
            if asset_filter and tickers and asset_filter not in tickers and not source:
                # Keep global BTC/macro items only if matching or symbol unspecified
                pass

            sent = self._finbert.analyze_text(title)
            heat = compute_heat_score(title, src, it.get("votes"))
            scored.append({
                # A stable digest: `hash()` is salted per process, so the previous id changed on
                # every restart and could not be used as a key by any client.
                "id": hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16],
                "source": src,
                "author": str(it.get("author") or src),
                "title": title,
                "url": str(it.get("url") or ""),
                # An item that published no timestamp has no publish time; stamping it "now"
                # would present a stale item as breaking news.
                "published_at": str(it.get("published_at") or ""),
                "tickers": tickers or ([asset_filter] if asset_filter else []),
                "sentiment_score": round(float(sent.get("score") or 0.0), 4),
                "sentiment_label": str(sent.get("label") or "neutral"),
                # Which engine produced the score, so a surface can say when it is a keyword
                # heuristic rather than a model reading.
                "sentiment_model": str(sent.get("model") or "unknown"),
                "sentiment_confidence": round(float(sent.get("confidence") or 0.0), 4),
                "heat_score": heat,
            })

        scored.sort(key=lambda x: x["heat_score"], reverse=True)
        out = {
            "items": scored[:limit],
            "total": len(scored),
            "active_sources": active_sources,
            "state": "healthy" if scored else "data_source_unavailable",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        if not source:
            _CACHE[cache_key] = (now, out)
            if r is not None:
                try:
                    import json
                    r.setex(redis_key, int(_CACHE_TTL_S), json.dumps(out))
                except Exception:
                    pass
        return out

    async def _fetch_public_hotspots(self, symbol: str | None) -> tuple[list[dict[str, Any]], list[str]]:
        from app.services.providers.categories.news.cls_cn import CLSNewsProvider

        cp_params: dict[str, Any] = {"filter": "rising", "public": "true"}
        if symbol:
            cp_params["currencies"] = base_asset(symbol)
        cc_params: dict[str, Any] = {"lang": "EN"}
        if symbol:
            cc_params["categories"] = base_asset(symbol)

        (cp_st, cp_data), (cc_st, cc_data), cls_res = await asyncio.gather(
            fetch_json("https://cryptopanic.com/api/v1/posts/", params=cp_params, timeout_s=3.5),
            fetch_json("https://min-api.cryptocompare.com/data/v2/news/", params=cc_params, timeout_s=3.5),
            CLSNewsProvider().fetch_symbol_sentiment_feed({}, {"timeout_s": 3.5}, symbol or ""),
            return_exceptions=True,
        ) if not isinstance(symbol, str) or "/" not in symbol else (
            *(await asyncio.gather(
                fetch_json("https://cryptopanic.com/api/v1/posts/", params=cp_params, timeout_s=3.5),
                fetch_json("https://min-api.cryptocompare.com/data/v2/news/", params=cc_params, timeout_s=3.5),
            )),
            None,
        )

        items: list[dict[str, Any]] = []
        sources: list[str] = []
        if isinstance(cls_res, dict) and cls_res.get("items"):
            sources.append("cls_cn")
            items.extend(cls_res["items"][:10])
        if cp_st == 200 and isinstance(cp_data, dict):
            posts = cp_data.get("results") or []
            if posts:
                sources.append("cryptopanic")
            for p in posts[:15]:
                if isinstance(p, dict) and p.get("title"):
                    items.append({
                        "source": "cryptopanic",
                        "author": ((p.get("source") or {}).get("title") or "CryptoPanic"),
                        "title": str(p.get("title") or ""),
                        "url": str(p.get("url") or ""),
                        "published_at": normalize_news_timestamp(p.get("published_at")),
                        "votes": p.get("votes") or {},
                    })

        if cc_st == 200 and isinstance(cc_data, dict):
            rows = cc_data.get("Data") or []
            if rows:
                sources.append("cryptocompare_news")
            for it in rows[:15]:
                if isinstance(it, dict) and it.get("title"):
                    items.append({
                        "source": "cryptocompare_news",
                        "author": str(it.get("source") or "CryptoCompare"),
                        "title": str(it.get("title") or ""),
                        "url": str(it.get("url") or ""),
                        "published_at": normalize_news_timestamp(it.get("published_on")),
                    })

        return items, sources

    async def get_ai_digest(
        self,
        db: Session | None,
        tenant_id: int | None,
        *,
        symbol: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Build a chronological news timeline and an AI Agent curated executive digest."""
        feed = await self.get_feed(db, tenant_id, symbol=symbol, limit=max(limit, 30))
        raw_items = list(feed.get("items") or [])

        # Chronological sort (newest first) for vertical wire presentation. Providers publish ISO,
        # RFC-822, naive and epoch timestamps, so ordering the raw strings misplaces items; an item
        # with no usable time goes last instead of being presented as the newest story.
        timeline: list[dict[str, Any]] = []
        ordered = sorted(
            raw_items,
            key=lambda x: news_instant(x.get("published_at")) or _UNDATED,
            reverse=True,
        )
        for it in ordered[:limit]:
            title = str(it.get("title") or "")
            src = str(it.get("source") or "news")
            tickers = list(it.get("tickers") or [])
            score = float(it.get("sentiment_score") or 0.0)
            label = str(it.get("sentiment_label") or "neutral").lower()
            market = self._infer_news_market(title, src, tickers)
            takeaway = self._build_item_takeaway(title, market, label, tickers)
            timeline.append({
                **it,
                "market": market,
                "ai_takeaway": takeaway,
            })

        digest = self._synthesize_digest(timeline)
        return {
            "digest": digest,
            "timeline": timeline,
            "total": len(timeline),
            "active_sources": feed.get("active_sources") or [],
            "state": feed.get("state") or "healthy",
            "fetched_at": feed.get("fetched_at") or datetime.now(timezone.utc).isoformat(),
        }

    @staticmethod
    def _infer_news_market(title: str, source: str, tickers: list[str]) -> str:
        if source == "cls_cn" or re.search(r"A股|沪深|涨停|北向|宁德|茅台|科创|创业板", title):
            return "a_share"
        us_set = {"NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "META", "GOOGL", "AMD", "SMH", "SPY", "QQQ", "TSM", "AVGO", "COIN"}
        if any(t in us_set for t in tickers):
            return "us_stock"
        if re.search(r"\b(fed|fomc|cpi|tariff|treasury|yield)\b|美联储|降息|通胀", title.lower()):
            return "macro"
        return "crypto"

    @staticmethod
    def _build_item_takeaway(title: str, market: str, label: str, tickers: list[str]) -> str:
        sym_txt = "、".join(tickers[:2]) if tickers else (
            "A股核心板块" if market == "a_share" else "美股科技" if market == "us_stock" else "宏观与风险资产" if market == "macro" else "加密主流币"
        )
        if label == "positive":
            return f"情绪偏多，对 {sym_txt} 形成正向催化，可结合结构与量能观察顺势机会。"
        if label == "negative":
            return f"情绪偏空，注意 {sym_txt} 短线波动与回撤风险，警惕止损扫盘。"
        if market == "a_share":
            return f"涉及 {sym_txt} 盘中动态，建议结合次日 09:15 竞价挂单清单评估。"
        return f"中性事件驱动，持续跟踪 {sym_txt} 后续成交量与资金流向确认。"

    @staticmethod
    def _synthesize_digest(timeline: list[dict[str, Any]]) -> dict[str, Any]:
        if not timeline:
            return {
                "headline": "当前暂无最新外部快讯，量化引擎保持常态巡检",
                "market_tone": "neutral",
                "bullish_count": 0,
                "bearish_count": 0,
                "total_analyzed": 0,
                "generated_by": "quant_intel_agent",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "bullets": [
                    {
                        "theme": "数据源巡检",
                        "summary": "暂未拉取到最新快讯条目，可下拉刷新或在管理后台接入 CryptoPanic / X / 财联社源。",
                        "sentiment": "neutral",
                        "symbols": [],
                    }
                ],
            }

        pos = [x for x in timeline if x.get("sentiment_label") == "positive"]
        neg = [x for x in timeline if x.get("sentiment_label") == "negative"]
        tone = "bullish" if len(pos) > len(neg) + 1 else "bearish" if len(neg) > len(pos) + 1 else "balanced"

        by_market: dict[str, list[dict[str, Any]]] = {}
        for it in timeline:
            by_market.setdefault(str(it.get("market") or "crypto"), []).append(it)

        theme_labels = {
            "macro": "宏观流动性",
            "crypto": "Crypto 主线",
            "us_stock": "美股科技与资金",
            "a_share": "A 股盘中催化",
        }
        bullets: list[dict[str, Any]] = []
        for mk in ("macro", "crypto", "us_stock", "a_share"):
            group = by_market.get(mk)
            if not group:
                continue
            top = max(group, key=lambda x: float(x.get("heat_score") or 0.0))
            avg_s = sum(float(x.get("sentiment_score") or 0.0) for x in group) / len(group)
            sent_dir = "bullish" if avg_s > 0.08 else "bearish" if avg_s < -0.08 else "neutral"
            syms: list[str] = []
            for g in group:
                for t in g.get("tickers") or []:
                    if t not in syms:
                        syms.append(t)
                    if len(syms) >= 3:
                        break
            snippet = str(top.get("title") or "")[:68]
            bullets.append({
                "theme": theme_labels.get(mk, mk.upper()),
                "summary": f"汇总 {len(group)} 条动态，核心催化：{snippet}",
                "sentiment": sent_dir,
                "symbols": syms,
            })

        tone_zh = "偏多共振" if tone == "bullish" else "防守偏空" if tone == "bearish" else "多空分化"
        return {
            "headline": f"AI 情报官已提炼 {len(timeline)} 条实时快讯 · 盘面情绪{tone_zh}",
            "market_tone": tone,
            "bullish_count": len(pos),
            "bearish_count": len(neg),
            "total_analyzed": len(timeline),
            "generated_by": "quant_intel_agent",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "bullets": bullets[:4],
        }
