"""Live L2 order-book depth for the trading terminal.

Every level returned here came from a venue response. Nothing is interpolated, padded or
synthesized: when no venue answers, the payload says so and every derived number is null.
An empty ladder under a healthy state would read as "no liquidity", which is a different and
false claim.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import httpx
from fastapi import APIRouter

router = APIRouter(prefix="/api/v2/markets/depth", tags=["market-depth"])

logger = logging.getLogger(__name__)

_CACHE_TTL_S = 2.0
_CACHE_MAX_ENTRIES = 256
_depth_cache: dict[str, tuple[float, dict[str, Any]]] = {}

_client = httpx.Client(
    timeout=httpx.Timeout(connect=1.5, read=3.0, write=3.0, pool=3.0),
    headers={"User-Agent": "alphaloop-depth/1.0"},
    follow_redirects=False,
)

_QUOTE_SUFFIXES = ("USDT", "USDC", "BUSD", "BTC", "ETH", "DAI")


def _pair(symbol: str) -> str:
    clean = symbol.strip().upper().replace("/", "").replace("-", "").replace("_", "")
    if clean.endswith(_QUOTE_SUFFIXES):
        return clean
    return f"{clean}USDT"


def _okx_inst(symbol: str) -> str:
    return symbol.strip().upper().replace("/", "-").replace("_", "-")


def _epoch_ms_to_iso(raw: Any) -> str | None:
    """Venue book timestamp, when the venue publishes one. Never invented."""
    try:
        ms = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    if ms < 10_000_000_000:
        ms *= 1000
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _levels(raw: Any) -> list[tuple[float, float]]:
    """Parse `[price, size]` rows, dropping anything that is not resting liquidity."""
    out: list[tuple[float, float]] = []
    if not isinstance(raw, list):
        return out
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        try:
            price = float(row[0])
            size = float(row[1])
        except (TypeError, ValueError):
            continue
        # `1e999` parses to inf and passes a `> 0` test, then poisons every derived number.
        if not (math.isfinite(price) and math.isfinite(size)):
            continue
        if price <= 0 or size <= 0:
            continue
        out.append((price, size))
    return out


def _dec(value: float) -> Decimal:
    """The shortest round-trip decimal for a parsed venue number.

    Derived quantities are summed and differenced in decimal so the payload carries the venue's
    own decimal. Float arithmetic would publish `4.000000000000089e-09` for a `4e-09` spread and
    `3.5999999999999994e-07` for a `3.6e-07` cumulative, and a client that prints what it received
    would show the user binary noise.
    """
    return Decimal(repr(value))


def _fetch_binance(symbol: str, limit: int) -> dict[str, Any] | None:
    resp = _client.get(
        "https://api.binance.com/api/v3/depth",
        params={"symbol": _pair(symbol), "limit": limit},
    )
    if resp.status_code != 200:
        return None
    body = resp.json()
    if not isinstance(body, dict) or "bids" not in body or "asks" not in body:
        return None
    seq = body.get("lastUpdateId")
    return {
        "venue": "binance",
        "bids": _levels(body.get("bids")),
        "asks": _levels(body.get("asks")),
        # Binance's lastUpdateId is a monotonic sequence, not a clock.
        "book_sequence": int(seq) if isinstance(seq, int) else None,
        "venue_ts": None,
    }


def _fetch_bitget(symbol: str, limit: int) -> dict[str, Any] | None:
    resp = _client.get(
        "https://api.bitget.com/api/v2/spot/market/orderbook",
        params={"symbol": _pair(symbol), "limit": limit},
    )
    if resp.status_code != 200:
        return None
    body = resp.json()
    if not isinstance(body, dict) or str(body.get("code")) not in ("00000", "0"):
        return None
    data = body.get("data")
    if not isinstance(data, dict):
        return None
    return {
        "venue": "bitget",
        "bids": _levels(data.get("bids")),
        "asks": _levels(data.get("asks")),
        "book_sequence": None,
        "venue_ts": _epoch_ms_to_iso(data.get("ts")),
    }


def _fetch_okx(symbol: str, limit: int) -> dict[str, Any] | None:
    resp = _client.get(
        "https://www.okx.com/api/v5/market/books",
        params={"instId": _okx_inst(symbol), "sz": limit},
    )
    if resp.status_code != 200:
        return None
    body = resp.json()
    if not isinstance(body, dict) or str(body.get("code")) != "0":
        return None
    rows = body.get("data")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    book = rows[0]
    return {
        "venue": "okx",
        "bids": _levels(book.get("bids")),
        "asks": _levels(book.get("asks")),
        "book_sequence": None,
        "venue_ts": _epoch_ms_to_iso(book.get("ts")),
    }


_FETCHERS = (_fetch_binance, _fetch_bitget, _fetch_okx)


def _unavailable(symbol: str, reason: str) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "state": "data_source_unavailable",
        "reason_codes": [reason],
        "venue": None,
        "as_of": datetime.now(timezone.utc).isoformat(),
        "venue_ts": None,
        "book_sequence": None,
        "bids": [],
        "asks": [],
        "best_bid": None,
        "best_ask": None,
        "mid": None,
        "spread": None,
        "spread_pct": None,
    }


def _side(levels: list[tuple[float, float]], descending: bool, limit: int) -> list[dict[str, float]]:
    """Sort best-first and accumulate outward. Ordering is enforced here, never assumed."""
    ordered = sorted(levels, key=lambda lv: lv[0], reverse=descending)[:limit]
    out: list[dict[str, float]] = []
    running = Decimal(0)
    for price, size in ordered:
        running += _dec(size)
        out.append({"price": price, "size": size, "cumulative": float(running)})
    return out


@router.get("")
def depth(symbol: str = "BTC/USDT", limit: int = 20) -> dict[str, Any]:
    """Real L2 depth for one symbol. See the module docstring for the honesty contract."""
    from app.services.equity_market_data import is_equity_symbol

    sym = (symbol or "").strip().upper()
    if not sym:
        return _unavailable(symbol, "symbol_required")
    if is_equity_symbol(sym):
        return _unavailable(sym, "equity_depth_unsupported")

    clamped = max(5, min(50, int(limit or 20)))
    cache_key = f"{sym}:{clamped}"
    hit = _depth_cache.get(cache_key)
    now = time.time()
    if hit and now - hit[0] < _CACHE_TTL_S:
        return hit[1]

    book: dict[str, Any] | None = None
    answered = False
    for fetcher in _FETCHERS:
        try:
            book = fetcher(sym, clamped)
        except Exception as exc:
            logger.debug("depth fetch failed via %s for %s: %s", fetcher.__name__, sym, exc)
            book = None
        if not book:
            continue
        answered = True
        if book["bids"] and book["asks"]:
            break
        # A one-sided book is unusable, so keep looking for a venue that answers in full.
        book = None

    if not book:
        # "A venue answered but its book was unusable" is a different fact from "nothing answered".
        return _unavailable(sym, "book_incomplete" if answered else "depth_source_unavailable")

    bids = _side(book["bids"], descending=True, limit=clamped)
    asks = _side(book["asks"], descending=False, limit=clamped)
    if not bids or not asks:
        return _unavailable(sym, "book_incomplete")

    best_bid = _dec(bids[0]["price"])
    best_ask = _dec(asks[0]["price"])
    mid = (best_bid + best_ask) / 2
    spread = best_ask - best_bid
    reason_codes = ["book_crossed"] if best_bid >= best_ask else []

    payload: dict[str, Any] = {
        "symbol": sym,
        "state": "healthy",
        "reason_codes": reason_codes,
        "venue": book["venue"],
        "as_of": datetime.now(timezone.utc).isoformat(),
        "venue_ts": book["venue_ts"],
        "book_sequence": book["book_sequence"],
        "bids": bids,
        "asks": asks,
        "best_bid": float(best_bid),
        "best_ask": float(best_ask),
        "mid": float(mid),
        "spread": float(spread),
        "spread_pct": float(spread / mid * 100) if mid > 0 else None,
    }
    if len(_depth_cache) >= _CACHE_MAX_ENTRIES:
        _depth_cache.clear()
    _depth_cache[cache_key] = (now, payload)
    return payload
