"""Shared lightweight HTTP JSON client and feed-normalization helpers for provider fetchers."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import aiohttp

from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)


_QUOTES = ("USDT", "USDC", "FDUSD", "BUSD", "USD", "BTC", "ETH")


def base_asset(symbol: str) -> str:
    """Extract the normalized base ticker from every pair shape this system is queried with.

    Accepts 'BTC/USDT', 'BTC-USDT', 'BTC_USDT', 'BTCUSDT', CCXT perps ('BTC/USDT:USDT'), Binance
    contract symbols ('BTCUSD_PERP', 'BTCUSDT_240329') and bare tickers. A shape that is not
    recognized is returned unchanged rather than guessed at.
    """
    s = symbol.strip().upper()
    if not s:
        return s
    s = s.split(":", 1)[0]
    for sep in ("/", "-", "_"):
        if sep in s:
            s = s.split(sep, 1)[0]
            break
    for quote in _QUOTES:
        if s.endswith(quote) and len(s) > len(quote):
            return s[: -len(quote)]
    return s


def _is_binance_contract(s: str) -> bool:
    """Whether `s` is already a Binance contract symbol ('BTCUSD_PERP', 'BTCUSDT_240329')."""
    head, sep, tail = s.rpartition("_")
    if not sep or not head:
        return False
    if tail != "PERP" and not (tail.isdigit() and len(tail) == 6):
        return False
    if any(ch in head for ch in ("_", "/", "-")):
        return False
    return any(head.endswith(q) and len(head) > len(q) for q in _QUOTES)


def binance_pair(symbol: str) -> str:
    """Normalize a pair to Binance's concatenated shape ('BTC/USDT' -> 'BTCUSDT').

    A symbol Binance already uses is returned unchanged, an explicit pair keeps its own quote
    ('ETH/BTC' -> 'ETHBTC'), and only a bare ticker gets the USDT quote — appending USDT to a
    pair would query a symbol that does not exist.
    """
    s = symbol.strip().upper()
    if not s:
        return s
    s = s.split(":", 1)[0]
    if _is_binance_contract(s):
        return s
    pair = s
    for sep in ("/", "-", "_"):
        pair = pair.replace(sep, "")
    if pair != s or pair.endswith(("USDT", "USDC", "FDUSD", "BUSD")):
        return pair
    return f"{pair}USDT"


def _epoch_instant(value: float) -> datetime | None:
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None


def news_instant(raw: Any) -> datetime | None:
    """Parse a provider news timestamp into an aware UTC instant, or None when it is unusable.

    Feeds publish ISO-8601 (with 'Z' or an offset), RFC-822, naive local strings and bare epoch
    seconds (as a number or a numeric string), so ordering the raw strings misplaces items.
    A naive string states no zone and is ordered as if it were UTC, which is only as accurate as
    the producer's own zone.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return _epoch_instant(raw)
    s = str(raw).strip()
    if not s:
        return None
    try:
        epoch: float | None = float(s)
    except ValueError:
        epoch = None
    if epoch is not None:
        instant = _epoch_instant(epoch)
        if instant is not None:
            return instant
    try:
        parsed = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(s)
        except (IndexError, TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_news_timestamp(raw: Any) -> str:
    """Publish-time string for a provider row: a bare epoch becomes ISO-8601 UTC.

    ``new Date("1735668590")`` is Invalid Date, so a raw epoch renders without a time. A value that
    is already a date string is passed through untouched; a missing or unusable value becomes "",
    because stamping "now" would present a stale item as breaking news.
    """
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, (int, float)):
        instant = _epoch_instant(raw)
        return instant.isoformat() if instant is not None else ""
    s = str(raw).strip()
    if not s:
        return ""
    try:
        epoch = float(s)
    except ValueError:
        return s
    instant = _epoch_instant(epoch)
    return instant.isoformat() if instant is not None else s


async def fetch_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_s: float = 10.0,
) -> tuple[int, Any]:
    """Fetch JSON over aiohttp with standard SSL trust and bounded timeout.

    Returns ``(status_code, parsed_json_or_none)``; returns ``(0, None)`` on transport error.
    """
    timeout = aiohttp.ClientTimeout(total=timeout_s)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url, params=params, headers=headers) as resp:
                if resp.status != 200:
                    return resp.status, None
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    return resp.status, None
                return resp.status, data
    except Exception as exc:
        logger.debug("fetch_json(%s) failed: %s", url, exc)
        return 0, None


async def fetch_text(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_s: float = 10.0,
) -> tuple[int, str | None]:
    """Fetch plain text/XML over aiohttp with bounded timeout."""
    timeout = aiohttp.ClientTimeout(total=timeout_s)
    connector = aiohttp.TCPConnector(ssl=client_ssl_context())
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url, params=params, headers=headers) as resp:
                if resp.status != 200:
                    return resp.status, None
                return resp.status, await resp.text()
    except Exception as exc:
        logger.debug("fetch_text(%s) failed: %s", url, exc)
        return 0, None
