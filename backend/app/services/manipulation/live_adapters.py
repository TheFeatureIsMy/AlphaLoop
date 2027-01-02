"""Real-data adapters for Manipulation Radar Layers B, C, D, and E.

Integrates:
- Layer B (Orderbook / LOB Spoofing): CCXT L2 orderbook snapshots + rolling wall diff
- Layer C (On-chain / Bubblemaps-style concentration): Tenant providers (Whale Alert,
  Glassnode, CryptoQuant) + public GoPlus Token Security & DexScreener endpoints + Gini/HHI
- Layer D (Social / Sentiment): Tenant providers (CryptoPanic, CryptoCompare) +
  FinBERT sentiment + public Fear & Greed Index
- Layer E (Cross-Market / Coinglass-style derivatives): Public Binance Spot + Futures
  /fapi/v1 & /futures/data historical funding settlements, open interest and long/short ratios

Zero silent mock fallbacks: if an upstream source cannot return data, adapters return
an empty snapshot/history so `data_quality` honestly marks the layer unavailable.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import math
from collections import deque
from datetime import datetime, timezone
from typing import Any

from app.services.manipulation.cross_market_adapter import (
    CrossMarketAdapter,
    CrossMarketSnapshot,
)
from app.services.manipulation.onchain_adapter import OnchainAdapter, OnchainSnapshot
from app.services.manipulation.orderbook_adapter import (
    OrderbookAdapter,
    OrderbookSnapshot,
)
from app.services.manipulation.social_adapter import SocialAdapter, SocialSnapshot
from app.services.providers.http_client import base_asset, binance_pair, fetch_json

logger = logging.getLogger(__name__)

# Well-known Ethereum mainnet contract addresses for zero-config GoPlus/DexScreener lookup
KNOWN_TOKEN_CONTRACTS: dict[str, tuple[str, str]] = {
    "USDT": ("1", "0xdac17f958d2ee523a2206206994597c13d831ec7"),
    "USDC": ("1", "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"),
    "PEPE": ("1", "0x6982508145454ce325ddbe47a25d4ec3d2311933"),
    "SHIB": ("1", "0x95ad61b0a150d79219dcf64e1e6cc01f0b64c4ce"),
    "UNI": ("1", "0x1f9840a85d5af5bf1d1762f925bdaddc4201f984"),
    "LINK": ("1", "0x514910771af9ca656af840dff83e8264ecf986ca"),
    "AAVE": ("1", "0x7fc66500c84a76ad7e9c93437bfc5ac33e2ddae9"),
    "ARB": ("42161", "0x912ce59144191c1204e64559fe8253a0e49e6548"),
    "ENA": ("1", "0x57e114b691db790c35207b2e685d4a43181e6061"),
    "ONDO": ("1", "0xfaba6f8e4a5e8ab82f62fe7c39859fa577269be3"),
    "LDO": ("1", "0x5a98fcbea516cf06857215779fd812ca3bef1b32"),
    "WLD": ("1", "0x163f8c2467924be0ae7b5347228cabf260318753"),
}

_ORDERBOOK_RING: dict[str, deque[tuple[OrderbookSnapshot, dict[float, float], dict[float, float]]]] = {}
_ONCHAIN_RING: dict[str, deque[OnchainSnapshot]] = {}
_SOCIAL_RING: dict[str, deque[SocialSnapshot]] = {}
_CROSS_MARKET_RING: dict[str, deque[CrossMarketSnapshot]] = {}

_ORDERBOOK_FIELDS: tuple[str, ...] = (
    "bid_ask_spread",
    "depth_1pct",
    "depth_5pct",
    "bid_depth_ratio",
    "large_order_count",
    "cancel_rate_5m",
    "spoof_pattern_count",
    "liquidity_void_depth",
)

_CROSS_MARKET_FIELDS: tuple[str, ...] = (
    "spot_price",
    "perpetual_price",
    "basis",
    "basis_pct",
    "funding_rate",
    "predicted_funding_rate",
    "open_interest",
    "oi_change_24h_pct",
    "long_short_ratio",
    "top_trader_long_short",
    "liquidation_24h_long",
    "liquidation_24h_short",
)


def _as_float(row: dict, key: str) -> float | None:
    """A finite number the upstream published under `key`, or None when it did not."""
    raw = row.get(key)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _positive(value: float | None) -> float | None:
    """A level or ratio of zero is a missing observation, not a real reading."""
    return value if value is not None and value > 0 else None


def _epoch_ms(row: dict, *keys: str) -> int | None:
    """The row's own bar time in epoch milliseconds, or None when it carries no usable one."""
    for key in keys:
        raw = row.get(key)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            ts = int(float(raw))
        except (TypeError, ValueError):
            continue
        if 1_000_000_000_000 <= ts <= 4_000_000_000_000:
            return ts
    return None


def _run_sync(coro: Any) -> Any:
    """Execute async coroutine from sync service methods safely inside/outside event loops."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def compute_holder_concentration_metrics(holders: list[dict[str, Any]]) -> dict[str, float]:
    """Bubblemaps-style supply concentration calculation (Top-10, Top-50, Gini, HHI).

    Accepts GoPlus/explorer holder objects containing ``percent`` (0..1 or 0..100).
    """
    if not holders:
        return {"top_10_holder_pct": 0.0, "top_50_holder_pct": 0.0, "gini_coefficient": 0.0, "hhi": 0.0}

    raw_pcts: list[float] = []
    for h in holders:
        try:
            val = float(h.get("percent") or 0.0)
        except (TypeError, ValueError):
            continue
        if val <= 0:
            continue
        # GoPlus returns decimal ratios like 0.145 for 14.5%; normalize to 0..100 scale
        raw_pcts.append(val * 100.0 if val <= 1.0 else val)

    if not raw_pcts:
        return {"top_10_holder_pct": 0.0, "top_50_holder_pct": 0.0, "gini_coefficient": 0.0, "hhi": 0.0}

    raw_pcts.sort(reverse=True)
    top_10 = min(100.0, sum(raw_pcts[:10]))
    top_50 = min(100.0, sum(raw_pcts[:50]))
    hhi = sum((p / 100.0) ** 2 for p in raw_pcts[:50])

    # Standard discrete Gini over observed top wallets
    asc = sorted(raw_pcts[:50])
    n = len(asc)
    total = sum(asc)
    gini = 0.0
    if n > 1 and total > 0:
        weighted_sum = sum((i + 1) * x for i, x in enumerate(asc))
        gini = max(0.0, min(1.0, (2 * weighted_sum) / (n * total) - (n + 1) / n))

    return {
        "top_10_holder_pct": round(top_10, 2),
        "top_50_holder_pct": round(top_50, 2),
        "gini_coefficient": round(gini, 4),
        "hhi": round(hhi, 4),
    }


def _analyze_orderbook_levels(
    bids: list[list[float]],
    asks: list[list[float]],
    prev_bid_walls: dict[float, float] | None = None,
    prev_ask_walls: dict[float, float] | None = None,
) -> tuple[OrderbookSnapshot, dict[float, float], dict[float, float]]:
    """Compute real Layer-B metrics and wall cancellations from CCXT L2 levels."""
    now = datetime.now(timezone.utc).isoformat()
    if not bids or not asks:
        return (
            OrderbookSnapshot(timestamp=now, data_quality=0.0, unmeasured=list(_ORDERBOOK_FIELDS)),
            {},
            {},
        )

    unmeasured: set[str] = set()
    best_bid = float(bids[0][0])
    best_ask = float(asks[0][0])
    mid = (best_bid + best_ask) / 2.0
    if mid > 0:
        spread_pct = (best_ask - best_bid) / mid * 100.0
    else:
        spread_pct = 0.0
        unmeasured.add("bid_ask_spread")

    bid_notionals = [(float(p), float(q), float(p) * float(q)) for p, q in bids[:20]]
    ask_notionals = [(float(p), float(q), float(p) * float(q)) for p, q in asks[:20]]
    all_notionals = [n for _, _, n in bid_notionals + ask_notionals]
    avg_notional = (sum(all_notionals) / len(all_notionals)) if all_notionals else 0.0

    depth_1pct = sum(n for p, _, n in bid_notionals if mid > 0 and (mid - p) / mid <= 0.01) + sum(
        n for p, _, n in ask_notionals if mid > 0 and (p - mid) / mid <= 0.01
    )
    depth_5pct = sum(n for p, _, n in bid_notionals if mid > 0 and (mid - p) / mid <= 0.05) + sum(
        n for p, _, n in ask_notionals if mid > 0 and (p - mid) / mid <= 0.05
    )
    if mid <= 0:
        # Depth bands and price gaps are fractions of mid; without a positive mid they are undefined.
        unmeasured.update(("depth_1pct", "depth_5pct"))

    total_bid_notional = sum(n for _, _, n in bid_notionals)
    total_ask_notional = sum(n for _, _, n in ask_notionals)
    total_depth = total_bid_notional + total_ask_notional
    if total_depth > 0:
        bid_depth_ratio = total_bid_notional / total_depth
    else:
        bid_depth_ratio = 0.5
        unmeasured.add("bid_depth_ratio")

    if avg_notional > 0:
        wall_threshold = avg_notional * 3.5
    else:
        wall_threshold = float("inf")
        unmeasured.add("large_order_count")
    cur_bid_walls = {round(p, 6): n for p, _, n in bid_notionals if n >= wall_threshold}
    cur_ask_walls = {round(p, 6): n for p, _, n in ask_notionals if n >= wall_threshold}
    large_order_count = len(cur_bid_walls) + len(cur_ask_walls)

    # Estimate spoofing via disappeared large walls between snapshots
    spoof_count = 0
    cancel_rate = 0.0
    if prev_bid_walls is None or prev_ask_walls is None:
        # No previous book to diff against: neither a cancellation nor a spoof can be observed.
        unmeasured.update(("cancel_rate_5m", "spoof_pattern_count"))
    else:
        prev_total_walls = len(prev_bid_walls) + len(prev_ask_walls)
        for p, n in prev_bid_walls.items():
            # Disappeared while best bid did not cross through it
            if p < best_bid * 0.999 and cur_bid_walls.get(p, 0.0) < n * 0.35:
                spoof_count += 1
        for p, n in prev_ask_walls.items():
            if p > best_ask * 1.001 and cur_ask_walls.get(p, 0.0) < n * 0.35:
                spoof_count += 1
        if prev_total_walls > 0:
            cancel_rate = spoof_count / prev_total_walls
        else:
            # Nothing was resting on the previous book, so a cancellation rate has no denominator.
            unmeasured.add("cancel_rate_5m")

    # Largest relative price gap inside top 20 levels on either side
    gaps = []
    for levels in (bid_notionals, ask_notionals):
        for i in range(1, len(levels)):
            prev_p = levels[i - 1][0]
            curr_p = levels[i][0]
            if mid > 0:
                gaps.append(abs(curr_p - prev_p) / mid * 100.0)
    if gaps:
        void_depth = max(gaps)
    else:
        void_depth = 0.0
        unmeasured.add("liquidity_void_depth")

    snap = OrderbookSnapshot(
        timestamp=now,
        bid_ask_spread=round(spread_pct, 5),
        depth_1pct=round(depth_1pct, 2),
        depth_5pct=round(depth_5pct, 2),
        bid_depth_ratio=round(bid_depth_ratio, 4),
        large_order_count=large_order_count,
        cancel_rate_5m=round(min(1.0, cancel_rate), 4),
        spoof_pattern_count=spoof_count,
        liquidity_void_depth=round(void_depth, 4),
        data_quality=round(1.0 - len(unmeasured) / len(_ORDERBOOK_FIELDS), 2),
        unmeasured=sorted(unmeasured),
    )
    return snap, cur_bid_walls, cur_ask_walls


class LiveOrderbookAdapter(OrderbookAdapter):
    """Real CCXT L2 orderbook adapter with rolling wall-cancellation memory."""

    def __init__(self, exchange_id: str = "binance") -> None:
        self._exchange_id = exchange_id

    def get_snapshot(self, symbol: str) -> OrderbookSnapshot:
        ring = _ORDERBOOK_RING.setdefault(symbol, deque(maxlen=60))
        prev_bid = ring[-1][1] if ring else None
        prev_ask = ring[-1][2] if ring else None
        ob = self._fetch_ccxt_orderbook(symbol)
        if not ob:
            return OrderbookSnapshot(
                timestamp=datetime.now(timezone.utc).isoformat(),
                data_quality=0.0,
                unmeasured=list(_ORDERBOOK_FIELDS),
            )
        snap, bid_walls, ask_walls = _analyze_orderbook_levels(
            ob.get("bids") or [], ob.get("asks") or [], prev_bid, prev_ask,
        )
        if snap.data_quality > 0:
            ring.append((snap, bid_walls, ask_walls))
        return snap

    def get_history(self, symbol: str, limit: int = 60) -> list[OrderbookSnapshot]:
        self.get_snapshot(symbol)
        ring = _ORDERBOOK_RING.get(symbol)
        if not ring:
            return []
        return [item[0] for item in list(ring)[-limit:]]

    def _fetch_ccxt_orderbook(self, symbol: str) -> dict[str, Any] | None:
        from app.services.equity_market_data import is_equity_symbol

        if is_equity_symbol(symbol):
            return None
        candidates = [self._exchange_id]
        if self._exchange_id.lower() == "binance":
            candidates.extend(["okx", "bitget"])
        for ex_id in candidates:
            try:
                import ccxt
                cls = getattr(ccxt, ex_id, None)
                if cls is None:
                    continue
                ex = cls({"enableRateLimit": True, "timeout": 6000})
                ob = ex.fetch_order_book(symbol, limit=20)
                if ob:
                    return ob
            except Exception as exc:
                logger.debug("LiveOrderbookAdapter(%s/%s) fetch failed: %s", symbol, ex_id, exc)
        return None


class LiveCrossMarketAdapter(CrossMarketAdapter):
    """Public Binance Spot + Futures derivatives adapter (Coinglass-style telemetry, zero API key).

    The upstream feeds publish on different clocks — funding settles every 8 hours, open interest
    and the long/short ratio are hourly — so the history is a union time grid: one row per instant
    any feed published, carrying only what was published then, with the rest marked unmeasured.
    """

    SPOT_BASE = "https://api.binance.com"
    FAPI_BASE = "https://fapi.binance.com"
    # A 31-observation z-score window over 8-hourly settlements spans ~10 days.
    FUNDING_LIMIT = 100

    def get_snapshot(self, symbol: str) -> CrossMarketSnapshot:
        hist = self.get_history(symbol)
        if hist:
            return hist[-1]
        return CrossMarketSnapshot(
            timestamp=datetime.now(timezone.utc).isoformat(),
            data_quality=0.0,
            unmeasured=list(_CROSS_MARKET_FIELDS),
        )

    def get_history(self, symbol: str, limit: int = 30) -> list[CrossMarketSnapshot]:
        from app.services.equity_market_data import is_equity_symbol

        if is_equity_symbol(symbol):
            return []
        snapshots = _run_sync(self._fetch_history_async(symbol, limit=limit))
        if snapshots:
            ring = _CROSS_MARKET_RING.setdefault(symbol, deque(maxlen=240))
            ring.clear()
            ring.extend(snapshots)
            return list(ring)
        existing = _CROSS_MARKET_RING.get(symbol)
        return list(existing) if existing else []

    async def _fetch_history_async(self, symbol: str, limit: int = 30) -> list[CrossMarketSnapshot]:
        pair = binance_pair(symbol)
        n = max(10, min(limit, 50))
        (_, spot_data), (_, prem_data), (_, fr_hist), (_, oi_hist), (_, ls_hist) = await asyncio.gather(
            fetch_json(f"{self.SPOT_BASE}/api/v3/ticker/price", params={"symbol": pair}, timeout_s=8.0),
            fetch_json(f"{self.FAPI_BASE}/fapi/v1/premiumIndex", params={"symbol": pair}, timeout_s=8.0),
            fetch_json(
                f"{self.FAPI_BASE}/fapi/v1/fundingRate",
                params={"symbol": pair, "limit": self.FUNDING_LIMIT},
                timeout_s=8.0,
            ),
            fetch_json(
                f"{self.FAPI_BASE}/futures/data/openInterestHist",
                params={"symbol": pair, "period": "1h", "limit": n},
                timeout_s=8.0,
            ),
            fetch_json(
                f"{self.FAPI_BASE}/futures/data/globalLongShortAccountRatio",
                params={"symbol": pair, "period": "1h", "limit": n},
                timeout_s=8.0,
            ),
        )

        fr_list = fr_hist if isinstance(fr_hist, list) else []
        oi_list = oi_hist if isinstance(oi_hist, list) else []
        ls_list = ls_hist if isinstance(ls_hist, list) else []

        rows: dict[int, dict[str, Any]] = {}

        def publish(ts: int, **fields: float | None) -> None:
            row = rows.setdefault(ts, {"fields": {}, "unmeasured": set(_CROSS_MARKET_FIELDS)})
            for key, value in fields.items():
                if value is None:
                    continue
                row["fields"][key] = value
                row["unmeasured"].discard(key)

        for row in fr_list:
            if not isinstance(row, dict):
                continue
            ts = _epoch_ms(row, "fundingTime")
            if ts is None:
                continue
            publish(
                ts,
                funding_rate=_as_float(row, "fundingRate"),
                perpetual_price=_as_float(row, "markPrice"),
            )

        for row in oi_list:
            if not isinstance(row, dict):
                continue
            ts = _epoch_ms(row, "timestamp")
            if ts is None:
                continue
            # USD notional only: mixing it with the contract count would compare different units.
            publish(ts, open_interest=_positive(_as_float(row, "sumOpenInterestValue")))

        for row in ls_list:
            if not isinstance(row, dict):
                continue
            ts = _epoch_ms(row, "timestamp")
            if ts is None:
                continue
            publish(ts, long_short_ratio=_positive(_as_float(row, "longShortRatio")))

        spot_price = _as_float(spot_data, "price") if isinstance(spot_data, dict) else None
        perp_price = _as_float(prem_data, "markPrice") if isinstance(prem_data, dict) else None
        basis: float | None = None
        basis_pct: float | None = None
        if spot_price is not None and perp_price is not None and spot_price > 0 and perp_price > 0:
            basis = round(perp_price - spot_price, 4)
            basis_pct = round(basis / spot_price * 100.0, 4)
        if spot_price is not None or perp_price is not None:
            # Now is the only instant both legs are published, so it is the only real basis.
            publish(
                int(datetime.now(timezone.utc).timestamp() * 1000),
                spot_price=spot_price,
                perpetual_price=perp_price,
                basis=basis,
                basis_pct=basis_pct,
            )

        if not rows:
            return []

        out: list[CrossMarketSnapshot] = []
        for ts in sorted(rows):
            entry = rows[ts]
            fields = entry["fields"]
            unmeasured = sorted(entry["unmeasured"])
            out.append(
                CrossMarketSnapshot(
                    timestamp=datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc).isoformat(),
                    spot_price=fields.get("spot_price", 0.0),
                    perpetual_price=fields.get("perpetual_price", 0.0),
                    basis=fields.get("basis", 0.0),
                    basis_pct=fields.get("basis_pct", 0.0),
                    funding_rate=fields.get("funding_rate", 0.0),
                    predicted_funding_rate=0.0,
                    open_interest=fields.get("open_interest", 0.0),
                    oi_change_24h_pct=0.0,
                    long_short_ratio=fields.get("long_short_ratio", 1.0),
                    top_trader_long_short=1.0,
                    liquidation_24h_long=0.0,
                    liquidation_24h_short=0.0,
                    data_quality=round(1.0 - len(unmeasured) / len(_CROSS_MARKET_FIELDS), 2),
                    unmeasured=unmeasured,
                )
            )
        return out


class LiveOnchainAdapter(OnchainAdapter):
    """Real On-chain adapter fusing tenant providers (Whale Alert/Glassnode/CryptoQuant)
    and public GoPlus + DexScreener + GeckoTerminal endpoints with Bubblemaps-style HHI/Gini math.
    """

    GOPLUS_BASE = "https://api.gopluslabs.io/api/v1/token_security"
    DEXSCREENER_BASE = "https://api.dexscreener.com/latest/dex/tokens"
    DEXSCREENER_SEARCH_URL = "https://api.dexscreener.com/latest/dex/search"
    GECKOTERMINAL_SEARCH_URL = "https://api.geckoterminal.com/api/v2/search/pools"
    _RESOLVED_CONTRACTS: dict[str, tuple[str | None, str, float]] = {}

    _GOPLUS_CHAIN_MAP: dict[str, str] = {
        "ethereum": "1",
        "bsc": "56",
        "polygon": "137",
        "optimism": "10",
        "arbitrum": "42161",
        "avalanche": "43114",
        "base": "8453",
    }

    def __init__(self, provider_feeds: list[tuple[Any, dict, dict]] | None = None) -> None:
        # List of (ProviderAdapter, decrypted_credentials, config)
        self._provider_feeds = provider_feeds or []

    async def _resolve_token_contract(self, asset: str) -> tuple[str | None, str, list[dict[str, Any]]] | None:
        """Resolve contract address dynamically via static map -> DexScreener Search -> GeckoTerminal."""
        import time

        static = KNOWN_TOKEN_CONTRACTS.get(asset)
        if static is not None:
            return static[0], static[1], []

        cached = self._RESOLVED_CONTRACTS.get(asset)
        if cached and (time.monotonic() - cached[2]) < 21600.0:
            return cached[0], cached[1], []

        # 1) DexScreener dynamic search (covers EVM + Solana/TON/Sui DEX tokens)
        ds_status, ds_search = await fetch_json(
            self.DEXSCREENER_SEARCH_URL, params={"q": asset}, timeout_s=6.0,
        )
        if ds_status == 200 and isinstance(ds_search, dict):
            pairs = [
                p for p in (ds_search.get("pairs") or [])
                if isinstance(p, dict)
                and str((p.get("baseToken") or {}).get("symbol") or "").upper() == asset
            ]
            if pairs:
                pairs.sort(key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0.0), reverse=True)
                top = pairs[0]
                addr = str((top.get("baseToken") or {}).get("address") or "").strip()
                chain_slug = str(top.get("chainId") or "").lower()
                goplus_chain = self._GOPLUS_CHAIN_MAP.get(chain_slug)
                if addr:
                    self._RESOLVED_CONTRACTS[asset] = (goplus_chain, addr, time.monotonic())
                    return goplus_chain, addr, pairs[:5]

        # 2) GeckoTerminal fallback search
        gt_status, gt_search = await fetch_json(
            self.GECKOTERMINAL_SEARCH_URL,
            params={"query": asset},
            headers={"Accept": "application/json"},
            timeout_s=6.0,
        )
        if gt_status == 200 and isinstance(gt_search, dict):
            rows = gt_search.get("data") or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                attrs = row.get("attributes") or {}
                name = str(attrs.get("name") or "").upper()
                if not name.startswith(f"{asset} /") and asset not in name.split("/")[0]:
                    continue
                rel = ((row.get("relationships") or {}).get("base_token") or {}).get("data") or {}
                rel_id = str(rel.get("id") or "")
                # Format: "<network>_<address>"
                if "_" in rel_id:
                    net_slug, addr = rel_id.split("_", 1)
                    norm_chain = "ethereum" if net_slug == "eth" else "bsc" if net_slug == "bsc" else net_slug
                    goplus_chain = self._GOPLUS_CHAIN_MAP.get(norm_chain)
                    vol_usd = float(((attrs.get("volume_usd") or {}).get("h24")) or 0.0)
                    self._RESOLVED_CONTRACTS[asset] = (goplus_chain, addr, time.monotonic())
                    return goplus_chain, addr, [{"volume": {"h24": vol_usd}}]

        return None

    def get_snapshot(self, symbol: str) -> OnchainSnapshot:
        snap = _run_sync(self._fetch_snapshot_async(symbol))
        if snap.data_quality > 0:
            ring = _ONCHAIN_RING.setdefault(symbol, deque(maxlen=60))
            ring.append(snap)
        return snap

    def get_history(self, symbol: str, limit: int = 30) -> list[OnchainSnapshot]:
        self.get_snapshot(symbol)
        ring = _ONCHAIN_RING.get(symbol)
        return list(ring)[-limit:] if ring else []

    async def _fetch_snapshot_async(self, symbol: str) -> OnchainSnapshot:
        from app.services.equity_market_data import is_equity_symbol

        now = datetime.now(timezone.utc).isoformat()
        if is_equity_symbol(symbol):
            return OnchainSnapshot(timestamp=now, data_quality=0.0)
        asset = base_asset(symbol)
        metrics: dict[str, Any] = {
            "top_10_holder_pct": 0.0,
            "top_50_holder_pct": 0.0,
            "gini_coefficient": 0.0,
            "exchange_inflow_24h": 0.0,
            "exchange_outflow_24h": 0.0,
            "whale_transfer_count": 0,
            "new_holders_24h": 0,
            "dex_volume_24h": 0.0,
            "contract_interactions": 0,
        }
        unmeasured: set[str] = set(metrics)
        got_real_data = False

        # 1) Query any tenant-configured onchain providers first
        for adapter, creds, cfg in self._provider_feeds:
            fn = getattr(adapter, "fetch_onchain_metrics", None)
            if fn is None:
                continue
            try:
                res = await fn(creds, cfg, symbol)
            except Exception:
                res = None
            if isinstance(res, dict):
                got_real_data = True
                for k in ("exchange_inflow_24h", "exchange_outflow_24h", "whale_transfer_count", "new_holders_24h", "contract_interactions"):
                    val = res.get(k)
                    # 0 is a legitimate measurement (e.g. no whale transfers in the window).
                    if isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0:
                        metrics[k] = val
                        unmeasured.discard(k)

        # 2) Public GoPlus + DexScreener/GeckoTerminal (static + dynamic discovery)
        resolved = await self._resolve_token_contract(asset)
        if resolved is not None:
            chain_id, address, prefetched_pairs = resolved
            gp_task = (
                fetch_json(f"{self.GOPLUS_BASE}/{chain_id}", params={"contract_addresses": address}, timeout_s=8.0)
                if chain_id
                else asyncio.sleep(0, result=(0, None))
            )
            ds_task = (
                asyncio.sleep(0, result=(200, {"pairs": prefetched_pairs}))
                if prefetched_pairs
                else fetch_json(f"{self.DEXSCREENER_BASE}/{address}", timeout_s=8.0)
            )
            (_, gp_data), (_, ds_data) = await asyncio.gather(gp_task, ds_task)
            if isinstance(gp_data, dict):
                token_info = (gp_data.get("result") or {}).get(address.lower())
                if isinstance(token_info, dict) and token_info.get("holders"):
                    conc = compute_holder_concentration_metrics(token_info.get("holders") or [])
                    metrics["top_10_holder_pct"] = conc["top_10_holder_pct"]
                    metrics["top_50_holder_pct"] = conc["top_50_holder_pct"]
                    metrics["gini_coefficient"] = conc["gini_coefficient"]
                    unmeasured.difference_update(("top_10_holder_pct", "top_50_holder_pct", "gini_coefficient"))
                    # holder_count is a holder count, not a contract-interaction count.
                    got_real_data = True
            if isinstance(ds_data, dict) and ds_data.get("pairs"):
                pairs = ds_data.get("pairs") or []
                metrics["dex_volume_24h"] = round(
                    sum(float((p.get("volume") or {}).get("h24") or 0.0) for p in pairs[:5]), 2
                )
                unmeasured.discard("dex_volume_24h")
                got_real_data = True

        if not got_real_data:
            return OnchainSnapshot(timestamp=now, data_quality=0.0)

        return OnchainSnapshot(
            timestamp=now,
            top_10_holder_pct=float(metrics["top_10_holder_pct"]),
            top_50_holder_pct=float(metrics["top_50_holder_pct"]),
            gini_coefficient=float(metrics["gini_coefficient"]),
            exchange_inflow_24h=float(metrics["exchange_inflow_24h"]),
            exchange_outflow_24h=float(metrics["exchange_outflow_24h"]),
            whale_transfer_count=int(metrics["whale_transfer_count"]),
            new_holders_24h=int(metrics["new_holders_24h"]),
            dex_volume_24h=float(metrics["dex_volume_24h"]),
            contract_interactions=int(metrics["contract_interactions"]),
            data_quality=round(1.0 - len(unmeasured) / len(metrics), 2),
            unmeasured=sorted(unmeasured),
        )


class LiveSocialAdapter(SocialAdapter):
    """Real Social/News sentiment adapter using configured news/social providers + FinBERT."""

    FNG_URL = "https://api.alternative.me/fng/"

    def __init__(self, provider_feeds: list[tuple[Any, dict, dict]] | None = None) -> None:
        self._provider_feeds = provider_feeds or []

    def get_snapshot(self, symbol: str) -> SocialSnapshot:
        snap = _run_sync(self._fetch_snapshot_async(symbol))
        if snap.data_quality > 0:
            ring = _SOCIAL_RING.setdefault(symbol, deque(maxlen=48))
            ring.append(snap)
        return snap

    def get_history(self, symbol: str, limit: int = 48) -> list[SocialSnapshot]:
        self.get_snapshot(symbol)
        ring = _SOCIAL_RING.get(symbol)
        return list(ring)[-limit:] if ring else []

    async def _fetch_snapshot_async(self, symbol: str) -> SocialSnapshot:
        now = datetime.now(timezone.utc).isoformat()
        texts: list[str] = []
        feed_scores: list[float] = []
        fng_value: int | None = None
        got_real = False

        # Tenant-configured news/social feeds
        for adapter, creds, cfg in self._provider_feeds:
            fn = getattr(adapter, "fetch_symbol_sentiment_feed", None)
            if fn is None:
                continue
            try:
                res = await fn(creds, cfg, symbol)
            except Exception:
                res = None
            if isinstance(res, dict):
                got_real = True
                score = res.get("score")
                if isinstance(score, (int, float)) and not isinstance(score, bool):
                    # The provider published a polarity for this feed; its summary text is synthetic,
                    # so scoring that text again would be a second, unrelated opinion.
                    feed_scores.append(float(score))
                else:
                    texts.extend(res.get("texts") or [])
                fng = res.get("fear_greed_value")
                if isinstance(fng, (int, float)) and not isinstance(fng, bool):
                    fng_value = int(fng)

        # Public Fear & Greed Index (always available crypto macro sentiment gauge)
        fng_status, fng_data = await fetch_json(self.FNG_URL, params={"limit": 1}, timeout_s=6.0)
        if fng_status == 200 and isinstance(fng_data, dict):
            rows = fng_data.get("data") or []
            if rows:
                try:
                    parsed = int(rows[0]["value"])
                except (KeyError, TypeError, ValueError):
                    parsed = None
                if parsed is not None:
                    fng_value = parsed
                    got_real = True

        if not got_real:
            return SocialSnapshot(timestamp=now, data_quality=0.0)

        unmeasured = [
            "twitter_mentions_1h",
            "twitter_mentions_24h",
            "mention_velocity",
            "kol_mention_count",
            "kol_avg_followers",
            "telegram_message_velocity",
            "reddit_posts_24h",
            "google_trend_zscore",
        ]

        sentiment_score: float | None = None
        if feed_scores:
            sentiment_score = round(sum(feed_scores) / len(feed_scores), 4)
        elif texts:
            from app.services.sentiment_finbert import FinBERTAdapter
            finbert = FinBERTAdapter()
            scores = [float(finbert.analyze_text(t).get("score") or 0.0) for t in texts[:8]]
            if scores:
                sentiment_score = round(sum(scores) / len(scores), 4)
        if sentiment_score is None:
            unmeasured.append("sentiment_score")
        if fng_value is None:
            unmeasured.append("fear_greed_index")

        return SocialSnapshot(
            timestamp=now,
            sentiment_score=sentiment_score if sentiment_score is not None else 0.0,
            fear_greed_index=fng_value if fng_value is not None else 50,
            data_quality=round((10 - len(unmeasured)) / 10, 2),
            unmeasured=unmeasured,
        )
