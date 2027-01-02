"""Whole-market ticker snapshot ingestion, L0 universe filtering, and Redis/DB cache."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import math
import os
import re
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.config import settings
from app.models.scanner import MarketUniverseSnapshot
from app.services.equity_market_data import snapshot_source_mode
from app.services.sector_catalog import enrich_items_with_sector, resolve_symbol_sector

logger = logging.getLogger(__name__)

STABLE_BASES = {
    "USDT", "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "USDE",
    "EUR", "EURT", "AEUR", "PYUSD", "USD1", "RLUSD", "XUSD",
}
LEVERAGED_SUFFIX_RE = re.compile(r"(UP|DOWN|BULL|BEAR|[235][LS])$")

# Process-local snapshot cache keyed by "{market_id}:{exchange}" -> (ts, list[dict], source_mode)
_SNAPSHOT_CACHE: dict[str, tuple[float, list[dict[str, Any]], str]] = {}
_FAILED_FETCH_UNTIL: dict[str, float] = {}
_REFRESH_IN_FLIGHT: set[str] = set()
_REFRESH_LOCK = threading.Lock()
_REDIS_CLIENT = None
_STALE_WHILE_REVALIDATE_MAX_S = 600.0


def _proxy_from_env() -> str | None:
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        value = os.environ.get(key)
        if value:
            return value
    return None


def _get_redis():
    global _REDIS_CLIENT
    if not settings.redis_url:
        return None
    if _REDIS_CLIENT is None:
        try:
            import redis

            _REDIS_CLIENT = redis.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
        except Exception:
            return None
    return _REDIS_CLIENT


@dataclass
class L0FilterConfig:
    market_id: str = "crypto"
    exchange: str = "binance"
    quote_asset: str = "USDT"
    min_24h_volume: float = 10_000_000.0
    max_24h_volume: float | None = None
    max_spread_bps: float = 35.0
    min_24h_range_pct: float | None = None
    max_24h_range_pct: float | None = None
    min_volume_ratio: float | None = None
    perp_only: bool = False
    exclude_bases: tuple[str, ...] = ()
    exclude_stables: bool = True
    exclude_leveraged_tokens: bool = True


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _published_float(val: Any) -> float | None:
    """The number the upstream ticker actually published, or None when it published none."""
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def normalize_ccxt_tickers(
    raw_tickers: dict[str, dict[str, Any]],
    *,
    market_id: str = "crypto",
    exchange: str = "binance",
    funding_rates: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Normalize CCXT fetch_tickers() map into uniform universe ticker snapshots."""
    funding = funding_rates or {}
    items: list[dict[str, Any]] = []
    for raw_sym, t in raw_tickers.items():
        if not isinstance(t, dict):
            continue
        # Strip perp settle suffix e.g. BTC/USDT:USDT -> BTC/USDT
        symbol = raw_sym.split(":", 1)[0]
        if "/" not in symbol:
            continue
        base, quote = symbol.split("/", 1)
        last = _safe_float(t.get("last") or t.get("close"))
        if last <= 0:
            continue
        bid = _safe_float(t.get("bid"), last)
        ask = _safe_float(t.get("ask"), last)
        spread_bps = ((ask - bid) / last * 10_000.0) if (ask > 0 and bid > 0 and ask >= bid) else 0.0
        # Without a published two-sided book both sides fall back to `last`, so the 0.0 above is a
        # placeholder, not a measured perfectly-tight book.
        published_bid = _published_float(t.get("bid"))
        published_ask = _published_float(t.get("ask"))
        spread_known = (
            published_bid is not None
            and published_bid > 0
            and published_ask is not None
            and published_ask > 0
            and published_ask >= published_bid
        )
        published_quote_vol = _published_float(t.get("quoteVolume"))
        published_base_vol = _published_float(t.get("baseVolume"))
        quote_vol = published_quote_vol if published_quote_vol is not None else 0.0
        # Unknown only when the ticker published neither turnover field; the 0.0 below is then
        # a placeholder, not a measured zero.
        volume_known = published_quote_vol is not None or published_base_vol is not None
        if quote_vol <= 0:
            base_vol = published_base_vol if published_base_vol is not None else 0.0
            quote_vol = base_vol * last
        high_24h = _safe_float(t.get("high"), last)
        low_24h = _safe_float(t.get("low"), last)
        range_24h_pct = ((high_24h - low_24h) / low_24h * 100.0) if low_24h > 0 else 0.0
        # A ticker that published neither `percentage` nor an `open` has no 24h change; the
        # 0.0 below is a placeholder for the scoring maths, flagged so no surface shows it as
        # a measured flat day.
        published_pct = _published_float(t.get("percentage"))
        change_pct = published_pct if published_pct is not None else 0.0
        change_known = published_pct is not None
        if change_pct == 0.0:
            open_p = _published_float(t.get("open"))
            if open_p is not None and open_p > 0:
                change_pct = (last - open_p) / open_p * 100.0
                change_known = True

        compact_sym = f"{base}{quote}"
        fr = funding.get(symbol)
        if fr is None:
            fr = funding.get(compact_sym)

        sid, sname = resolve_symbol_sector(symbol, market_id)
        items.append({
            "market_id": market_id,
            "exchange": exchange,
            "sector_id": sid,
            "sector_name": sname,
            "symbol": symbol,
            "base_asset": base,
            "quote_asset": quote,
            "price": round(last, 8),
            "bid": round(bid, 8),
            "ask": round(ask, 8),
            "spread_bps": round(spread_bps, 2),
            "spread_bps_known": spread_known,
            "change_24h_pct": round(change_pct, 4),
            "change_24h_known": change_known,
            "range_24h_pct": round(range_24h_pct, 4),
            "quote_volume_24h": round(quote_vol, 2),
            "quote_volume_24h_known": volume_known,
            "funding_rate": round(float(fr), 6) if fr is not None else None,
            "volume_ratio": round(max(0.2, min(8.0, 1.0 + abs(change_pct) / 4.5 + range_24h_pct / 15.0)), 2),
            "ts": int(t.get("timestamp") or time.time() * 1000),
        })
    return items


def apply_l0_filters(
    items: list[dict[str, Any]],
    cfg: L0FilterConfig,
) -> list[dict[str, Any]]:
    """Apply L0 hard eligibility filters before scoring (supports Crypto + A-Share + US + HK)."""
    quote_target = cfg.quote_asset.upper()
    mkt_target = cfg.market_id.lower()
    excluded = {str(b).strip().upper() for b in (cfg.exclude_bases or ()) if str(b).strip()}
    out: list[dict[str, Any]] = []
    for item in items:
        item_mkt = str(item.get("market_id") or "crypto").lower()
        if mkt_target != "all" and item_mkt != mkt_target:
            continue
        sym = str(item.get("symbol") or "")
        if not sym:
            continue
        if item_mkt == "crypto":
            if "/" not in sym:
                continue
            base, quote = sym.split("/", 1)
            base_u = base.upper()
            quote_u = quote.upper()
            if mkt_target == "all":
                if quote_u not in ("USDT", "USDC", "USD"):
                    continue
            elif quote_target != "*" and quote_u != quote_target:
                continue
            if excluded and base_u in excluded:
                continue
            if cfg.exclude_stables and base_u in STABLE_BASES:
                continue
            if cfg.exclude_leveraged_tokens and LEVERAGED_SUFFIX_RE.search(base_u):
                continue
            if cfg.perp_only and item.get("funding_rate") is None:
                continue
        else:
            # Equities: enforce optional quote currency match only when explicitly scoped and matching market currency
            item_quote = str(item.get("quote_asset") or "").upper()
            if mkt_target != "all" and quote_target not in ("*", "USDT", "ALL") and item_quote and item_quote != quote_target:
                continue
        qvol = _safe_float(item.get("quote_volume_24h"))
        if qvol < cfg.min_24h_volume:
            continue
        if cfg.max_24h_volume is not None and qvol > cfg.max_24h_volume:
            continue
        spread = _safe_float(item.get("spread_bps"))
        if spread > 0 and spread > cfg.max_spread_bps:
            continue
        rng_24h = _safe_float(item.get("range_24h_pct"))
        if cfg.min_24h_range_pct is not None and rng_24h < cfg.min_24h_range_pct:
            continue
        if cfg.max_24h_range_pct is not None and rng_24h > cfg.max_24h_range_pct:
            continue
        if cfg.min_volume_ratio is not None and _safe_float(item.get("volume_ratio")) < cfg.min_volume_ratio:
            continue
        out.append(item)
    return out


def build_offline_benchmark_universe(
    *,
    market_id: str = "crypto",
    exchange: str = "binance",
    quote_asset: str = "USDT",
) -> list[dict[str, Any]]:
    """Deterministic multi-asset benchmark snapshot when explicit offline preview is requested."""
    now_ms = int(time.time() * 1000)

    def _pack(mkt: str, exch: str, quote: str, seeds: list[tuple[str, float, float, float, float, float | None, float, float]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for sym_or_base, price, chg, vol, spread_bps, fr, vol_ratio, rng in seeds:
            half_spread = price * (spread_bps / 20_000.0)
            full_sym = f"{sym_or_base}/{quote}" if mkt == "crypto" and "/" not in sym_or_base else sym_or_base
            base_name = full_sym.split("/", 1)[0]
            sid, sname = resolve_symbol_sector(full_sym, mkt)
            rows.append({
                "market_id": mkt,
                "exchange": exch,
                "sector_id": sid,
                "sector_name": sname,
                "symbol": full_sym,
                "base_asset": base_name,
                "quote_asset": quote,
                "price": price,
                "bid": round(price - half_spread, 8),
                "ask": round(price + half_spread, 8),
                "spread_bps": spread_bps,
                "change_24h_pct": chg,
                "range_24h_pct": rng,
                "quote_volume_24h": vol,
                "funding_rate": fr,
                "volume_ratio": vol_ratio,
                "ts": now_ms,
                # Deterministic seed values, not measurements: a caller that mixes these rows into
                # a live payload must be able to tell them apart.
                "offline_benchmark": True,
            })
        return rows

    crypto_seeds = [
        ("BTC", 94250.0, 1.85, 2_450_000_000.0, 0.8, 0.00010, 1.35, 3.2),
        ("ETH", 3320.0, 2.65, 1_380_000_000.0, 1.1, 0.00012, 1.55, 4.1),
        ("SOL", 218.5, 6.40, 890_000_000.0, 1.6, 0.00021, 2.85, 8.9),
        ("SUI", 3.84, 9.80, 420_000_000.0, 2.4, -0.00048, 3.65, 12.6),
        ("TAO", 592.0, 8.15, 210_000_000.0, 3.8, -0.00035, 3.20, 11.4),
        ("RENDER", 8.65, 7.45, 185_000_000.0, 3.1, -0.00022, 2.90, 10.2),
        ("FET", 1.78, 6.10, 155_000_000.0, 2.9, 0.00014, 2.55, 8.6),
        ("AVAX", 44.2, 4.30, 315_000_000.0, 2.1, 0.00015, 2.15, 6.8),
        ("LINK", 19.6, 5.90, 265_000_000.0, 2.0, 0.00011, 2.55, 7.9),
        ("AAVE", 268.0, 5.35, 195_000_000.0, 2.3, 0.00018, 2.40, 7.5),
        ("ARB", 1.12, 3.85, 225_000_000.0, 2.5, 0.00009, 2.10, 6.4),
        ("DOGE", 0.382, -4.15, 760_000_000.0, 1.9, 0.00085, 2.40, 8.4),
        ("PEPE", 0.0000192, 11.20, 610_000_000.0, 3.2, 0.00095, 3.90, 14.2),
        ("WIF", 3.12, -7.85, 340_000_000.0, 3.6, -0.00062, 3.10, 11.8),
        ("NEAR", 6.45, 4.95, 175_000_000.0, 2.6, 0.00014, 2.25, 7.1),
        ("INJ", 28.9, 7.25, 165_000_000.0, 2.9, -0.00041, 2.95, 9.6),
    ]
    ashare_seeds = [
        ("600519.SH", 1548.0, 2.15, 5_620_000_000.0, 2.5, None, 1.85, 3.4),
        ("000858.SZ", 142.8, 1.95, 2_890_000_000.0, 2.6, None, 1.72, 3.1),
        ("300750.SZ", 268.4, 5.80, 7_850_000_000.0, 3.2, None, 2.95, 7.2),
        ("002594.SZ", 296.5, 4.20, 4_120_000_000.0, 3.0, None, 2.40, 5.8),
        ("300274.SZ", 84.6, 6.15, 3_640_000_000.0, 3.5, None, 2.85, 7.8),
        ("688981.SH", 92.6, 8.65, 6_340_000_000.0, 4.1, None, 3.55, 10.4),
        ("688256.SH", 542.0, 9.40, 5_980_000_000.0, 4.4, None, 3.80, 11.2),
        ("300308.SZ", 136.5, 7.35, 4_760_000_000.0, 3.8, None, 3.15, 8.9),
        ("300059.SZ", 25.4, 7.10, 8_920_000_000.0, 3.6, None, 3.35, 9.1),
        ("600030.SH", 28.9, 3.25, 4_150_000_000.0, 2.7, None, 2.15, 4.6),
        ("601318.SH", 54.8, -1.90, 3_480_000_000.0, 2.8, None, 1.45, 3.2),
        ("600036.SH", 38.2, 1.40, 2_760_000_000.0, 2.4, None, 1.52, 2.9),
        ("000001.SZ", 11.65, -3.45, 1_940_000_000.0, 3.4, None, 2.20, 5.1),
    ]
    us_seeds = [
        ("NVDA", 142.8, 4.85, 36_400_000_000.0, 1.2, None, 2.65, 6.4),
        ("AVGO", 184.6, 3.90, 9_450_000_000.0, 1.4, None, 2.30, 5.2),
        ("TSM", 198.4, 3.15, 7_820_000_000.0, 1.3, None, 2.05, 4.5),
        ("AMD", 146.2, -4.60, 7_450_000_000.0, 1.7, None, 2.45, 6.9),
        ("AAPL", 238.5, 1.35, 11_200_000_000.0, 0.9, None, 1.30, 2.4),
        ("MSFT", 426.1, 1.65, 9_800_000_000.0, 1.0, None, 1.40, 2.8),
        ("GOOGL", 182.4, 2.30, 6_900_000_000.0, 1.1, None, 1.65, 3.4),
        ("META", 594.2, 2.95, 8_900_000_000.0, 1.4, None, 1.85, 4.1),
        ("PLTR", 66.8, 9.40, 6_200_000_000.0, 2.4, None, 3.60, 11.2),
        ("TSLA", 352.4, 6.90, 28_500_000_000.0, 1.8, None, 3.15, 8.8),
        ("SPY", 604.2, 0.85, 24_100_000_000.0, 0.5, None, 1.15, 1.4),
        ("GLD", 246.5, 1.15, 3_400_000_000.0, 0.7, None, 1.28, 1.9),
    ]
    hk_seeds = [
        ("00700.HK", 412.6, 3.45, 9_650_000_000.0, 2.4, None, 2.35, 5.1),
        ("09988.HK", 88.4, 4.95, 6_420_000_000.0, 2.9, None, 2.80, 6.8),
        ("03690.HK", 174.2, 6.20, 5_840_000_000.0, 3.1, None, 3.10, 8.2),
        ("01024.HK", 49.8, 5.40, 2_760_000_000.0, 3.0, None, 2.65, 7.1),
        ("01810.HK", 29.8, 7.60, 7_120_000_000.0, 3.3, None, 3.40, 9.4),
        ("01211.HK", 268.0, 2.15, 2_890_000_000.0, 2.7, None, 1.75, 4.3),
        ("02015.HK", 96.5, 4.10, 2_450_000_000.0, 2.9, None, 2.25, 6.1),
        ("00981.HK", 26.4, -3.80, 3_250_000_000.0, 3.8, None, 2.55, 7.5),
        ("00883.HK", 18.6, 1.25, 2_120_000_000.0, 2.2, None, 1.45, 2.8),
        ("02800.HK", 20.4, 1.65, 4_350_000_000.0, 1.6, None, 1.35, 2.2),
    ]

    mkt = market_id.lower()
    if mkt == "a_share":
        return _pack("a_share", "sse_szse", "CNY", ashare_seeds)
    if mkt == "us_stock":
        return _pack("us_stock", "nasdaq_nyse", "USD", us_seeds)
    if mkt == "hk_stock":
        return _pack("hk_stock", "hkex", "HKD", hk_seeds)
    if mkt == "all":
        return (
            _pack("crypto", "binance", quote_asset or "USDT", crypto_seeds)
            + _pack("a_share", "sse_szse", "CNY", ashare_seeds)
            + _pack("us_stock", "nasdaq_nyse", "USD", us_seeds)
            + _pack("hk_stock", "hkex", "HKD", hk_seeds)
        )
    return _pack("crypto", exchange, quote_asset or "USDT", crypto_seeds)


class MarketSnapshotService:
    """Ingests, caches, and serves normalized whole-market snapshots."""

    def __init__(self, cache_ttl_s: float = 20.0) -> None:
        self._ttl_s = cache_ttl_s

    @staticmethod
    def cache_key(market_id: str, exchange: str) -> str:
        return f"{market_id}:{exchange}".lower()

    def set_cached_snapshot(
        self,
        items: list[dict[str, Any]],
        *,
        market_id: str = "crypto",
        exchange: str = "binance",
        source_mode: str = "live_exchange",
        captured_at: float | None = None,
    ) -> None:
        import json

        key = self.cache_key(market_id, exchange)
        now = captured_at if captured_at is not None else time.time()
        _SNAPSHOT_CACHE[key] = (now, items, source_mode)
        r = _get_redis()
        if r is not None:
            try:
                r.setex(
                    f"alphaloop:market:snapshot:{key}",
                    int(max(self._ttl_s, 120)),
                    json.dumps({"ts": now, "source_mode": source_mode, "items": items}),
                )
            except Exception:
                pass

    def get_cached_snapshot(
        self,
        *,
        market_id: str = "crypto",
        exchange: str = "binance",
    ) -> tuple[list[dict[str, Any]], str, float | None]:
        import json

        key = self.cache_key(market_id, exchange)
        entry = _SNAPSHOT_CACHE.get(key)
        if entry is not None:
            ts, items, mode = entry
            if time.time() - ts <= self._ttl_s and items:
                return items, mode, ts

        r = _get_redis()
        if r is not None:
            try:
                raw = r.get(f"alphaloop:market:snapshot:{key}")
                if raw:
                    parsed = json.loads(raw)
                    items = parsed.get("items") or []
                    mode = str(parsed.get("source_mode") or "cached_snapshot")
                    ts = float(parsed.get("ts") or time.time())
                    if items:
                        _SNAPSHOT_CACHE[key] = (ts, items, mode)
                        return items, mode, ts
            except Exception:
                pass

        return [], "unavailable", None

    @staticmethod
    def _rest_get_json(url: str, timeout: float = 8.0) -> Any:
        import json
        import urllib.request
        from app.services.system_trust import client_ssl_context

        req = urllib.request.Request(
            url,
            headers={"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout, context=client_ssl_context()) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))

    def _fetch_binance_rest_tickers(self) -> list[dict[str, Any]]:
        """Lightweight REST fetch combining Binance Futures (USDT-M Perps) + Spot (zero CCXT RAM spike).

        The four upstream payloads are independent, so they are fetched concurrently.
        Run back to back they took 22-30s on a normal network, which starved the
        WebSocket tick pusher for longer than the client's 30s quote-freshness window.
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed

        def _pull_premium() -> Any:
            try:
                return self._rest_get_json("https://fapi.binance.com/fapi/v1/premiumIndex", timeout=6.0)
            except Exception as exc:
                logger.debug("Binance premiumIndex fetch skipped: %s", exc)
                return None

        def _pull_spot() -> Any:
            """Race the two spot mirrors and keep the first usable payload.

            ``data-api.binance.vision`` is the geo-safe mirror but measured 4x slower
            (22s vs 5s for the same 3779 rows), and a slow bulk download is what starves
            the WebSocket quote pusher.
            """
            urls = (
                "https://api.binance.com/api/v3/ticker/24hr",
                "https://data-api.binance.vision/api/v3/ticker/24hr",
            )

            def _one(url: str) -> Any:
                try:
                    rows = self._rest_get_json(url, timeout=12.0)
                    return rows if isinstance(rows, list) and rows else None
                except Exception as exc:
                    logger.debug("Binance Spot ticker fetch skipped (%s): %s", url, exc)
                    return None

            pool = ThreadPoolExecutor(max_workers=2)
            try:
                futures = [pool.submit(_one, url) for url in urls]
                rows = None
                for fut in as_completed(futures):
                    rows = fut.result()
                    if rows:
                        break
            finally:
                # The losing mirror keeps downloading in the background; waiting for it
                # would put the slow path back on the critical path.
                pool.shutdown(wait=False, cancel_futures=True)
            return rows

        def _pull_perp_allowlist() -> set[str]:
            try:
                from app.services.apex_monster_engine import fetch_binance_crypto_perp_symbols_sync

                return fetch_binance_crypto_perp_symbols_sync() or set()
            except Exception as exc:
                logger.debug("Binance fapi crypto-perp allowlist skipped: %s", exc)
                return set()

        def _pull_fapi() -> Any:
            try:
                return self._rest_get_json("https://fapi.binance.com/fapi/v1/ticker/24hr", timeout=8.0)
            except Exception as exc:
                logger.debug("Binance FAPI 24h ticker fetch skipped: %s", exc)
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            fut_premium = pool.submit(_pull_premium)
            fut_spot = pool.submit(_pull_spot)
            fut_allowlist = pool.submit(_pull_perp_allowlist)
            fut_fapi = pool.submit(_pull_fapi)
            prem = fut_premium.result()
            spot_rows = fut_spot.result()
            crypto_perp_set = fut_allowlist.result()
            fapi_rows = fut_fapi.result()

        raw_tickers: dict[str, dict[str, Any]] = {}
        funding_map: dict[str, float] = {}

        # 1. Funding rates from Binance Futures premiumIndex
        if isinstance(prem, list):
            for row in prem:
                sym = row.get("symbol")
                fr = row.get("lastFundingRate")
                if sym and fr is not None:
                    try:
                        funding_map[str(sym).upper()] = float(fr)
                    except (TypeError, ValueError):
                        pass

        # 2. Binance Spot 24h tickers (base layer)
        if isinstance(spot_rows, list):
            for r in spot_rows:
                sym = str(r.get("symbol") or "").upper()
                if not sym.endswith("USDT") or len(sym) <= 4:
                    continue
                pair = f"{sym[:-4]}/USDT"
                raw_tickers[pair] = {
                    "last": _safe_float(r.get("lastPrice")),
                    "bid": _safe_float(r.get("bidPrice")),
                    "ask": _safe_float(r.get("askPrice")),
                    "high": _safe_float(r.get("highPrice")),
                    "low": _safe_float(r.get("lowPrice")),
                    "percentage": _safe_float(r.get("priceChangePercent")),
                    "quoteVolume": _safe_float(r.get("quoteVolume")),
                    "timestamp": int(r.get("closeTime") or time.time() * 1000),
                }

        # 3. Binance Futures 24h tickers (strictly pure Crypto COIN perpetuals — exclude TradFi stock/commodity perps)
        if isinstance(fapi_rows, list):
            for r in fapi_rows:
                sym = str(r.get("symbol") or "").upper()
                if not sym.endswith("USDT") or len(sym) <= 4:
                    continue
                if crypto_perp_set and sym not in crypto_perp_set:
                    continue
                pair = f"{sym[:-4]}/USDT"
                last = _safe_float(r.get("lastPrice"))
                if last <= 0:
                    continue
                if sym not in funding_map:
                    funding_map[sym] = 0.0
                existing = raw_tickers.get(pair) or {}
                raw_tickers[pair] = {
                    "last": last,
                    # An absent spot book stays absent so the normalizer flags the spread as unmeasured.
                    "bid": existing.get("bid") or None,
                    "ask": existing.get("ask") or None,
                    "high": _safe_float(r.get("highPrice")),
                    "low": _safe_float(r.get("lowPrice")),
                    "percentage": _safe_float(r.get("priceChangePercent")),
                    "quoteVolume": _safe_float(r.get("quoteVolume")),
                    "timestamp": int(r.get("closeTime") or time.time() * 1000),
                }

        if not raw_tickers:
            return []
        return normalize_ccxt_tickers(
            raw_tickers,
            market_id="crypto",
            exchange="binance",
            funding_rates=funding_map,
        )

    def _fetch_okx_swap_rest_tickers(self) -> list[dict[str, Any]]:
        """Lightweight REST fetch of all live OKX USDT-SWAP perpetual contracts (exact OKX tradable universe)."""
        raw_tickers: dict[str, dict[str, Any]] = {}
        funding_map: dict[str, float] = {}

        payload = self._rest_get_json("https://www.okx.com/api/v5/market/tickers?instType=SWAP", timeout=8.0)
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not rows:
            return []

        for r in rows:
            inst_id = str(r.get("instId") or "").upper()
            if not inst_id.endswith("-USDT-SWAP"):
                continue
            base = inst_id[:-len("-USDT-SWAP")]
            if not base:
                continue
            last = _safe_float(r.get("last"))
            if last <= 0:
                continue
            open24 = _safe_float(r.get("open24h"))
            pct = ((last - open24) / open24 * 100.0) if open24 > 0 else 0.0
            # On OKX SWAP tickers, volCcy24h is denominated in the base coin (e.g. BTC), so USD vol = volCcy24h * last
            vol_base = _safe_float(r.get("volCcy24h"))
            quote_vol = vol_base * last if vol_base > 0 else 0.0
            pair = f"{base}/USDT"
            raw_tickers[pair] = {
                "last": last,
                # An absent quote stays absent so the normalizer flags the spread as unmeasured.
                "bid": _safe_float(r.get("bidPx")) or None,
                "ask": _safe_float(r.get("askPx")) or None,
                "high": _safe_float(r.get("high24h")) or last,
                "low": _safe_float(r.get("low24h")) or last,
                "percentage": pct,
                "quoteVolume": quote_vol,
                "timestamp": int(r.get("ts") or time.time() * 1000),
            }
            funding_map[f"{base}USDT"] = 0.0

        return normalize_ccxt_tickers(
            raw_tickers,
            market_id="crypto",
            exchange="okx",
            funding_rates=funding_map,
        )

    def fetch_live_crypto_tickers(self, exchange_id: str = "binance") -> list[dict[str, Any]]:
        """Synchronously fetch full-market Crypto tickers (Perp + Spot via lightweight REST, CCXT fallback)."""
        ex_low = exchange_id.lower().strip()
        if ex_low == "binance":
            items = self._fetch_binance_rest_tickers()
            if items:
                return items
        elif ex_low == "okx":
            items = self._fetch_okx_swap_rest_tickers()
            if items:
                return items

        import ccxt

        cls = getattr(ccxt, ex_low, None)
        if cls is None:
            raise ValueError(f"Unsupported CCXT exchange: {exchange_id}")

        cfg: dict[str, Any] = {"enableRateLimit": True, "timeout": 6000}
        proxy = _proxy_from_env()
        if proxy:
            cfg["proxies"] = {"http": proxy, "https": proxy}

        ex = cls(cfg)
        raw_tickers = ex.fetch_tickers()
        funding_map: dict[str, float] = {}
        if ex_low == "binance" and hasattr(ex, "fapiPublicGetPremiumIndex"):
            try:
                prem = ex.fapiPublicGetPremiumIndex()
                if isinstance(prem, list):
                    for row in prem:
                        sym = row.get("symbol")
                        fr = row.get("lastFundingRate")
                        if sym and fr is not None:
                            funding_map[str(sym)] = float(fr)
            except Exception as exc:
                logger.debug("Optional futures funding batch skipped: %s", exc)

        return normalize_ccxt_tickers(
            raw_tickers,
            market_id="crypto",
            exchange=ex_low,
            funding_rates=funding_map,
        )

    def fetch_live_equity_tickers(self, market_id: str = "all") -> list[dict[str, Any]]:
        """Fetch real-time/latest equity snapshots (A-share, HK, US) from public endpoints."""
        from app.services.equity_market_data import fetch_equity_batch_snapshots

        return fetch_equity_batch_snapshots(market_id=market_id)

    def _fetch_live_parts(
        self,
        *,
        market_id: str,
        exchange: str,
        in_pytest: bool,
    ) -> tuple[list[dict[str, Any]], str]:
        """Fetch live crypto and equity tickers concurrently when market_id == 'all'."""
        want_crypto = market_id in ("crypto", "all")
        want_equity = market_id in ("a_share", "us_stock", "hk_stock", "all") and not in_pytest

        def _do_crypto() -> tuple[list[dict[str, Any]], str]:
            exchanges_to_try = [exchange]
            if exchange.lower() == "binance" and not in_pytest:
                exchanges_to_try.extend(["okx", "bitget"])
            for cand_ex in exchanges_to_try:
                try:
                    live_crypto = self.fetch_live_crypto_tickers(exchange_id=cand_ex)
                    if live_crypto:
                        self.set_cached_snapshot(
                            live_crypto,
                            market_id="crypto",
                            exchange=exchange,
                            source_mode="live_exchange",
                        )
                        return live_crypto, cand_ex
                except Exception as exc:
                    logger.info("Full-market live fetch unavailable (%s/%s): %s", market_id, cand_ex, exc)
            return [], exchange

        def _do_equity() -> list[dict[str, Any]]:
            try:
                live_equities = self.fetch_live_equity_tickers(market_id=market_id)
                if live_equities:
                    for eq_mkt in ("a_share", "us_stock", "hk_stock"):
                        sub = [r for r in live_equities if r.get("market_id") == eq_mkt]
                        if sub:
                            self.set_cached_snapshot(
                                sub,
                                market_id=eq_mkt,
                                exchange=exchange,
                                source_mode=snapshot_source_mode(sub),
                            )
                    return live_equities
            except Exception as exc:
                logger.info("Equity live snapshot unavailable (%s): %s", market_id, exc)
            return []

        if want_crypto and want_equity:
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_c = pool.submit(_do_crypto)
                fut_e = pool.submit(_do_equity)
                crypto_rows, used_ex = fut_c.result()
                equity_rows = fut_e.result()
            return [*crypto_rows, *equity_rows], used_ex

        live_parts: list[dict[str, Any]] = []
        used_exchange = exchange
        if want_crypto:
            crypto_rows, used_exchange = _do_crypto()
            live_parts.extend(crypto_rows)
        if want_equity:
            live_parts.extend(_do_equity())
        return live_parts, used_exchange

    def _trigger_background_refresh(self, *, market_id: str, exchange: str) -> None:
        cache_k = self.cache_key(market_id, exchange)
        with _REFRESH_LOCK:
            if cache_k in _REFRESH_IN_FLIGHT:
                return
            _REFRESH_IN_FLIGHT.add(cache_k)

        def _worker() -> None:
            try:
                live_parts, used_exchange = self._fetch_live_parts(
                    market_id=market_id,
                    exchange=exchange,
                    in_pytest=False,
                )
                if live_parts:
                    _FAILED_FETCH_UNTIL.pop(cache_k, None)
                    live_mode = snapshot_source_mode(live_parts)
                    self.set_cached_snapshot(
                        live_parts,
                        market_id=market_id,
                        exchange=used_exchange,
                        source_mode=live_mode,
                    )
                    if used_exchange != exchange:
                        self.set_cached_snapshot(
                            live_parts,
                            market_id=market_id,
                            exchange=exchange,
                            source_mode=live_mode,
                        )
                else:
                    _FAILED_FETCH_UNTIL[cache_k] = time.time() + 45.0
            finally:
                with _REFRESH_LOCK:
                    _REFRESH_IN_FLIGHT.discard(cache_k)

        threading.Thread(target=_worker, daemon=True, name=f"snap-swr-{market_id}").start()

    def get_or_refresh_snapshot(
        self,
        *,
        db: Session | None = None,
        market_id: str = "crypto",
        exchange: str = "binance",
        quote_asset: str = "USDT",
        force_refresh: bool = False,
        allow_offline_benchmark: bool = False,
        persist_top_n: int = 80,
    ) -> dict[str, Any]:
        """Return full-market snapshot with honest provenance, SWR caching, and parallel ingestion."""
        items, mode, ts = self.get_cached_snapshot(market_id=market_id, exchange=exchange)
        cache_k = self.cache_key(market_id, exchange)
        now_ts = time.time()
        skip_live = (not force_refresh) and (_FAILED_FETCH_UNTIL.get(cache_k, 0.0) > now_ts)
        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))

        # Stale-While-Revalidate: if an expired local entry is still recent (<10m), serve immediately
        # and refresh in background so UI loads in <10ms instead of blocking on upstream exchanges.
        if not items and not force_refresh and not in_pytest:
            stale_entry = _SNAPSHOT_CACHE.get(cache_k)
            if stale_entry is not None:
                stale_ts, stale_items, stale_mode = stale_entry
                if stale_items and (now_ts - stale_ts <= _STALE_WHILE_REVALIDATE_MAX_S):
                    items, mode, ts = stale_items, stale_mode, stale_ts
                    if not skip_live:
                        self._trigger_background_refresh(market_id=market_id, exchange=exchange)

        if (not items or force_refresh) and not skip_live:
            live_parts, used_exchange = self._fetch_live_parts(
                market_id=market_id,
                exchange=exchange,
                in_pytest=in_pytest,
            )

            if live_parts:
                items = live_parts
                mode = snapshot_source_mode(items)
                ts = time.time()
                exchange = used_exchange
                _FAILED_FETCH_UNTIL.pop(cache_k, None)
                self.set_cached_snapshot(items, market_id=market_id, exchange=exchange, source_mode=mode)
                if db is not None and persist_top_n > 0:
                    self.persist_snapshot(db, items, limit=persist_top_n)
            else:
                _FAILED_FETCH_UNTIL[cache_k] = time.time() + 45.0

        # Fallback to latest DB snapshot before checking offline benchmark
        if not items and db is not None:
            db_items = self.load_latest_db_snapshot(db, market_id=market_id, exchange=exchange)
            if db_items:
                items = db_items
                mode = "cached_snapshot"
                # The rows carry the capture time of the persisted snapshot; stamping `now` here
                # would report a stale replay as freshly updated.
                ts = float(db_items[0].get("ts") or 0) / 1000.0 or None
                self.set_cached_snapshot(
                    items,
                    market_id=market_id,
                    exchange=exchange,
                    source_mode=mode,
                    captured_at=ts,
                )

        contains_offline_benchmark = False
        if not items and allow_offline_benchmark:
            items = build_offline_benchmark_universe(
                market_id=market_id,
                exchange=exchange,
                quote_asset=quote_asset,
            )
            mode = "offline_benchmark"
            ts = time.time()
            contains_offline_benchmark = True
        elif items and market_id == "all" and allow_offline_benchmark:
            present = {str(it.get("market_id") or "crypto") for it in items}
            missing = [m for m in ("crypto", "a_share", "us_stock", "hk_stock") if m not in present]
            if missing:
                merged = list(items)
                for m in missing:
                    merged.extend(build_offline_benchmark_universe(market_id=m, exchange=exchange, quote_asset=quote_asset))
                items = merged
                # Measured rows now sit next to deterministic seed rows, so the payload can no
                # longer be described as a live exchange snapshot.
                mode = "mixed"
                contains_offline_benchmark = True

        return {
            "market_id": market_id,
            "exchange": exchange,
            "source_mode": mode,
            "contains_offline_benchmark": contains_offline_benchmark,
            "updated_at": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None,
            "items": enrich_items_with_sector(items),
        }

    def persist_snapshot(self, db: Session, items: list[dict[str, Any]], *, limit: int = 100) -> int:
        # The table has no column for "unknown", so an unmeasured row cannot be stored without
        # its placeholder 0.0 becoming a claim: a flat day, a zero-turnover market or a perfectly
        # tight book. A row the upstream could not measure is therefore not persisted at all.
        measured = [
            row
            for row in items
            if row.get("change_24h_known") is not False
            and row.get("quote_volume_24h_known") is not False
            and row.get("spread_bps_known") is not False
            and _safe_float(row.get("price")) > 0
            and _safe_float(row.get("quote_volume_24h")) > 0
        ]
        ranked = sorted(measured, key=lambda x: _safe_float(x.get("quote_volume_24h")), reverse=True)[:limit]
        now = datetime.now(timezone.utc)
        for row in ranked:
            db.add(
                MarketUniverseSnapshot(
                    market_id=str(row.get("market_id") or "crypto"),
                    exchange=str(row.get("exchange") or "binance"),
                    symbol=str(row["symbol"]),
                    quote_asset=str(row.get("quote_asset") or "USDT"),
                    price=_safe_float(row.get("price")),
                    change_24h_pct=_safe_float(row.get("change_24h_pct")),
                    quote_volume_24h=_safe_float(row.get("quote_volume_24h")),
                    spread_bps=_safe_float(row.get("spread_bps")),
                    funding_rate=row.get("funding_rate"),
                    volume_ratio=_safe_float(row.get("volume_ratio"), 1.0),
                    captured_at=now,
                )
            )
        db.flush()
        return len(ranked)

    def load_latest_db_snapshot(
        self,
        db: Session,
        *,
        market_id: str = "crypto",
        exchange: str = "binance",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        if market_id == "all":
            rows = (
                db.query(MarketUniverseSnapshot)
                .order_by(MarketUniverseSnapshot.captured_at.desc(), MarketUniverseSnapshot.quote_volume_24h.desc())
                .limit(limit)
                .all()
            )
            seen_syms: set[str] = set()
            deduped = []
            for r in rows:
                if r.symbol not in seen_syms:
                    seen_syms.add(r.symbol)
                    deduped.append(r)
            rows = deduped
            latest_ts = rows[0].captured_at if rows else None
        else:
            q = db.query(MarketUniverseSnapshot.captured_at).filter(
                MarketUniverseSnapshot.market_id == market_id,
            )
            if market_id == "crypto":
                q = q.filter(MarketUniverseSnapshot.exchange == exchange)
            latest_ts = q.order_by(MarketUniverseSnapshot.captured_at.desc()).limit(1).scalar()
            if latest_ts is None:
                return []
            rows_q = db.query(MarketUniverseSnapshot).filter(
                MarketUniverseSnapshot.market_id == market_id,
                MarketUniverseSnapshot.captured_at == latest_ts,
            )
            if market_id == "crypto":
                rows_q = rows_q.filter(MarketUniverseSnapshot.exchange == exchange)
            rows = rows_q.order_by(MarketUniverseSnapshot.quote_volume_24h.desc()).limit(limit).all()
        if not rows:
            return []
        return [
            {
                "market_id": r.market_id,
                "exchange": r.exchange,
                "symbol": r.symbol,
                "base_asset": r.symbol.split("/", 1)[0] if "/" in r.symbol else r.symbol,
                "quote_asset": r.quote_asset,
                "price": r.price,
                # The table stores no book and no high/low, so a replayed row has neither. It used
                # to stand `price` in for both sides and invent a range from the 24h change, which
                # claimed a zero-spread book and a range that was never observed.
                "bid": None,
                "ask": None,
                "bid_ask_known": False,
                "spread_bps": r.spread_bps,
                "spread_bps_known": r.spread_bps > 0,
                "change_24h_pct": r.change_24h_pct,
                "range_24h_pct": None,
                "range_24h_pct_known": False,
                "quote_volume_24h": r.quote_volume_24h,
                "quote_volume_24h_known": r.quote_volume_24h > 0,
                "funding_rate": r.funding_rate,
                "volume_ratio": r.volume_ratio,
                "ts": int(latest_ts.timestamp() * 1000) if latest_ts else int(time.time() * 1000),
            }
            for r in rows
        ]
