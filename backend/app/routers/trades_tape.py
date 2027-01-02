"""Recent public trade prints for the trading terminal.

Every print returned here came from a venue response. Nothing is interpolated, padded or
synthesized: when no venue answers, the payload says so and the tape is empty. An empty tape under
a healthy state would read as "nobody is trading this pair", which is a different and false claim.

`side` is the taker's direction — the side that removed resting liquidity. Binance publishes it as
`isBuyerMaker` ("was the buyer the market maker?"), so `false` is a taker buy and `true` is a taker
sell. That mapping is the only interpretation applied here; no number in the payload is computed.

A print is dropped when it carries no finite positive price and size, no integer trade id or no
parseable venue timestamp: a print that cannot be placed in the venue's own sequence cannot be put
on a tape without inventing its position. The count of dropped rows is published as `dropped_rows`
so a thin tape is never silently thinned.

Only Binance is queried. The other venues' public trade endpoints could not be reached from the
deployment this was written on, so their field shapes and side semantics could not be checked
against a live response — and an unverified parser that mislabels the aggressor prints a wrong fact
rather than an absent one.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter

router = APIRouter(prefix="/api/v2/markets/trades", tags=["market-trades"])

logger = logging.getLogger(__name__)

_CACHE_TTL_S = 2.0
_CACHE_MAX_ENTRIES = 256
_trades_cache: dict[str, tuple[float, dict[str, Any]]] = {}

_client = httpx.Client(
    timeout=httpx.Timeout(connect=1.5, read=3.0, write=3.0, pool=3.0),
    headers={"User-Agent": "alphaloop-trades/1.0"},
    follow_redirects=False,
)

_QUOTE_SUFFIXES = ("USDT", "USDC", "BUSD", "BTC", "ETH", "DAI")


def _pair(symbol: str) -> str:
    clean = symbol.strip().upper().replace("/", "").replace("-", "").replace("_", "")
    if clean.endswith(_QUOTE_SUFFIXES):
        return clean
    return f"{clean}USDT"


def _epoch_ms(raw: Any) -> int | None:
    """Venue match time in epoch milliseconds, or None when the venue published none."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return None
    try:
        ms = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return ms if ms > 0 else None


def _iso(ms: int) -> str | None:
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _print(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        price = float(raw["price"])
        size = float(raw["qty"])
    except (KeyError, TypeError, ValueError):
        return None
    # `1e999` parses to inf and passes a `> 0` test, then poisons every column it is printed in.
    if not (math.isfinite(price) and math.isfinite(size)) or price <= 0 or size <= 0:
        return None
    trade_id = raw.get("id")
    if isinstance(trade_id, bool) or not isinstance(trade_id, int):
        return None
    ms = _epoch_ms(raw.get("time"))
    if ms is None:
        return None
    venue_ts = _iso(ms)
    if venue_ts is None:
        return None
    buyer_is_maker = raw.get("isBuyerMaker")
    if not isinstance(buyer_is_maker, bool):
        return None
    return {
        "id": str(trade_id),
        "price": price,
        "size": size,
        "side": "sell" if buyer_is_maker else "buy",
        "venue_ts": venue_ts,
        "_sort": (ms, trade_id),
    }


def _prints(rows: Any) -> list[dict[str, Any]]:
    """Newest first. Many prints share a millisecond, so the venue's own trade id breaks the tie."""
    parsed = [_print(row) for row in rows] if isinstance(rows, list) else []
    out = [p for p in parsed if p is not None]
    out.sort(key=lambda p: p["_sort"], reverse=True)
    for p in out:
        del p["_sort"]
    return out


def _fetch_binance(symbol: str, limit: int) -> list[Any] | None:
    resp = _client.get(
        "https://api.binance.com/api/v3/trades",
        params={"symbol": _pair(symbol), "limit": limit},
    )
    if resp.status_code != 200:
        return None
    body = resp.json()
    return body if isinstance(body, list) else None


def _unavailable(symbol: str, reason: str, dropped_rows: int = 0) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "state": "data_source_unavailable",
        "reason_codes": [reason],
        "venue": None,
        "as_of": datetime.now(timezone.utc).isoformat(),
        "venue_ts": None,
        "dropped_rows": dropped_rows,
        "trades": [],
    }


@router.get("")
def trades(symbol: str = "BTC/USDT", limit: int = 40) -> dict[str, Any]:
    """Real recent prints for one symbol. See the module docstring for the honesty contract."""
    from app.services.equity_market_data import is_equity_symbol

    sym = (symbol or "").strip().upper()
    if not sym:
        return _unavailable(symbol, "symbol_required")
    if is_equity_symbol(sym):
        return _unavailable(sym, "equity_trades_unsupported")

    clamped = max(10, min(100, int(limit or 40)))
    cache_key = f"{sym}:{clamped}"
    hit = _trades_cache.get(cache_key)
    now = time.time()
    if hit and now - hit[0] < _CACHE_TTL_S:
        return hit[1]

    raw: list[Any] | None
    try:
        raw = _fetch_binance(sym, clamped)
    except Exception as exc:
        logger.debug("trades fetch failed for %s: %s", sym, exc)
        raw = None

    if raw is None:
        return _unavailable(sym, "trades_source_unavailable")

    prints = _prints(raw)
    dropped = len(raw) - len(prints)
    if not prints:
        # The venue answered and no row in it was usable — a different fact from "nothing answered".
        return _unavailable(sym, "trades_incomplete", dropped_rows=dropped)

    payload: dict[str, Any] = {
        "symbol": sym,
        "state": "healthy",
        "reason_codes": ["rows_unusable"] if dropped else [],
        "venue": "binance",
        "as_of": datetime.now(timezone.utc).isoformat(),
        "venue_ts": prints[0]["venue_ts"],
        "dropped_rows": dropped,
        "trades": prints,
    }
    if len(_trades_cache) >= _CACHE_MAX_ENTRIES:
        _trades_cache.clear()
    _trades_cache[cache_key] = (now, payload)
    return payload
