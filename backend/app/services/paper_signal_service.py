"""Paper Signal Simulation Service — real simulated position ledger for Signal Center."""
from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import re
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.domain.paper_signal import PaperSignalPosition
from app.domain.signal import Signal, SignalPayload
from app.services.system_settings import SystemSettingsService
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)

# High-fidelity exchange execution cost defaults (Binance USDT-M VIP0 baseline)
PAPER_TAKER_FEE_RATE: float = float(os.getenv("PAPER_TAKER_FEE_RATE", "0.0005"))  # 5 bps
PAPER_MAKER_FEE_RATE: float = float(os.getenv("PAPER_MAKER_FEE_RATE", "0.0002"))  # 2 bps
PAPER_SLIPPAGE_RATE: float = float(os.getenv("PAPER_SLIPPAGE_RATE", "0.0005"))  # 5 bps
PAPER_FUNDING_INTERVAL_S: int = 8 * 3600
PAPER_FUNDING_SETTING_PREFIX: str = "paper_account.funding"

# Ladder partial take-profit tranches are slices of ONE position, not independent
# trades. They keep their realized PnL but never count as a closed trade / win.
LADDER_PARTIAL_EXIT_REASON: str = "ladder_partial_tp"

_CRYPTO_PRICE_CACHE_TS: float = 0.0
_CRYPTO_PRICE_CACHE_MAP: dict[str, float] = {}
_CRYPTO_PRICE_TTL_S: float = 4.0

_CRYPTO_1M_EXTREMA_CACHE: dict[str, tuple[float, list[tuple[int, float, float]]]] = {}
_CRYPTO_1M_EXTREMA_TTL_S: float = 15.0

_CRYPTO_FUNDING_CACHE_TS: float = 0.0
_CRYPTO_FUNDING_CACHE_MAP: dict[str, float] = {}
_CRYPTO_FUNDING_TTL_S: float = 300.0


def round_price(price: float) -> float:
    """Preserve precision for micro-cap crypto prices (<$0.001) while keeping normal prices clean."""
    p = float(price)
    if p <= 0:
        return 0.0
    if p < 0.001:
        return round(p, 10)
    if p < 1.0:
        return round(p, 8)
    return round(p, 6)


def apply_execution_slippage(
    price: float,
    side: str,
    *,
    is_entry: bool,
    is_maker: bool = False,
    slippage_rate: float | None = None,
) -> float:
    """Apply realistic adverse market slippage; maker/limit fills suffer 0 slippage."""
    if price <= 0 or is_maker:
        return round_price(float(price))
    slip = PAPER_SLIPPAGE_RATE if slippage_rate is None else max(0.0, float(slippage_rate))
    if slip <= 0:
        return round_price(float(price))
    is_buy = (side == "long" and is_entry) or (side == "short" and not is_entry)
    adj = price * (1.0 + slip) if is_buy else price * (1.0 - slip)
    return round_price(max(1e-10, adj))


def calc_liquidation_price(side: str, entry_price: float, leverage: float) -> float | None:
    """Compute isolated margin liquidation price (~90% margin loss / 10% maintenance buffer)."""
    if entry_price <= 0 or leverage <= 1.0:
        return None
    if side == "short":
        return round_price(entry_price * (1.0 + 0.9 / leverage))
    return round_price(max(0.0, entry_price * (1.0 - 0.9 / leverage)))


def scope_positions_to_tenant(query: Any, tenant_id: int | None) -> Any:
    """Single tenant-scoping convention for every PaperSignalPosition read.

    Strict equality: a NULL-tenant row belongs to no tenant's ledger and must
    never leak into a tenant-scoped read (the PostgreSQL RLS policy makes
    NULL-tenant rows visible to every tenant). ``tenant_id=None`` therefore
    selects only NULL-tenant rows, matching ``PaperBrokerService._tenant_filter``.
    """
    if tenant_id is None:
        return query.filter(PaperSignalPosition.tenant_id.is_(None))
    return query.filter(PaperSignalPosition.tenant_id == tenant_id)


def _funding_setting_key(tenant_id: int | None) -> str:
    return (
        f"{PAPER_FUNDING_SETTING_PREFIX}.tenant.{tenant_id}"
        if tenant_id is not None
        else PAPER_FUNDING_SETTING_PREFIX
    )


def _load_funding_ledger(db: Session, tenant_id: int | None) -> dict[str, dict[str, Any]]:
    try:
        row = SystemSettingsService().get(db, _funding_setting_key(tenant_id))
        if row is not None and isinstance(row.value, dict):
            return {
                str(k): dict(v)
                for k, v in row.value.items()
                if isinstance(v, dict)
            }
    except Exception as exc:
        logger.debug("Funding ledger load skipped: %s", exc)
    return {}


def _save_funding_ledger(
    db: Session,
    tenant_id: int | None,
    ledger: dict[str, dict[str, Any]],
) -> None:
    try:
        # Keep JSON compact by trimming oldest entries if ledger grows beyond 600 rows
        if len(ledger) > 600:
            sorted_items = sorted(
                ledger.items(),
                key=lambda kv: int(kv[1].get("last_bucket") or 0),
                reverse=True,
            )[:500]
            ledger = dict(sorted_items)
        SystemSettingsService().upsert(
            db,
            _funding_setting_key(tenant_id),
            ledger,
            "trading",
            updated_by="paper_mtm",
        )
        db.flush()
    except Exception as exc:
        logger.debug("Funding ledger save skipped: %s", exc)


def get_position_funding_usdt(db: Session, tenant_id: int | None, position_id: str) -> float:
    ledger = _load_funding_ledger(db, tenant_id)
    entry = ledger.get(str(position_id))
    if not isinstance(entry, dict):
        return 0.0
    try:
        return round(float(entry.get("accrued_usdt") or 0.0), 4)
    except (TypeError, ValueError):
        return 0.0


def _parse_entry_fee_rate(entry: Any) -> float | None:
    if not isinstance(entry, dict):
        return None
    try:
        rate = float(entry["entry_fee_rate"])
    except (KeyError, TypeError, ValueError):
        return None
    return rate if rate >= 0 else None


def get_position_entry_fee_rate(db: Session, tenant_id: int | None, position_id: str) -> float | None:
    """Entry fee rate charged when the position was filled, or None when it was never recorded.

    Without it every re-mark and close would fall back to the taker rate and overcharge a
    resting-limit (maker) fill.
    """
    return _parse_entry_fee_rate(_load_funding_ledger(db, tenant_id).get(str(position_id)))


def load_entry_fee_rates(
    db: Session,
    tenant_id: int | None,
    position_ids: list[str],
) -> dict[str, float]:
    """Recorded entry fee rates for a batch of positions from a single ledger load."""
    ledger = _load_funding_ledger(db, tenant_id)
    out: dict[str, float] = {}
    for pid in position_ids:
        rate = _parse_entry_fee_rate(ledger.get(str(pid)))
        if rate is not None:
            out[str(pid)] = rate
    return out


def set_position_entry_fee_rate(
    db: Session,
    tenant_id: int | None,
    position_id: str,
    rate: float,
) -> None:
    ledger = _load_funding_ledger(db, tenant_id)
    pid = str(position_id)
    entry = ledger.get(pid)
    if not isinstance(entry, dict):
        entry = {
            "last_bucket": int(datetime.now(timezone.utc).timestamp() // PAPER_FUNDING_INTERVAL_S),
            "accrued_usdt": 0.0,
            "payments": 0,
            "last_rate": 0.0,
        }
    entry["entry_fee_rate"] = max(0.0, float(rate))
    ledger[pid] = entry
    _save_funding_ledger(db, tenant_id, ledger)


def transfer_partial_funding_usdt(
    db: Session,
    tenant_id: int | None,
    position_id: str,
    close_fraction: float,
) -> float:
    """Realize proportional accrued funding on a partial reduce-only close and keep remainder on open row."""
    if close_fraction <= 0:
        return 0.0
    ledger = _load_funding_ledger(db, tenant_id)
    entry = ledger.get(str(position_id))
    if not isinstance(entry, dict):
        return 0.0
    try:
        total = float(entry.get("accrued_usdt") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if abs(total) < 1e-6:
        return 0.0
    realized = round(total * min(1.0, max(0.0, close_fraction)), 4)
    entry["accrued_usdt"] = round(total - realized, 4)
    ledger[str(position_id)] = entry
    _save_funding_ledger(db, tenant_id, ledger)
    return realized


def clear_funding_ledger(db: Session, tenant_id: int | None) -> None:
    _save_funding_ledger(db, tenant_id, {})


def _fetch_binance_funding_rates() -> dict[str, float]:
    """Fetch all Binance USDT-M perpetual funding rates in one lightweight HTTP call (cached 5m)."""
    global _CRYPTO_FUNDING_CACHE_TS, _CRYPTO_FUNDING_CACHE_MAP
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    now = time.monotonic()
    if (now - _CRYPTO_FUNDING_CACHE_TS) <= _CRYPTO_FUNDING_TTL_S and _CRYPTO_FUNDING_CACHE_MAP:
        return _CRYPTO_FUNDING_CACHE_MAP

    ctx = client_ssl_context()
    headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"}
    try:
        req = urllib.request.Request(
            "https://fapi.binance.com/fapi/v1/premiumIndex",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
            if getattr(resp, "status", 200) == 200:
                rows = json.loads(resp.read().decode("utf-8"))
                if isinstance(rows, list):
                    parsed: dict[str, float] = {}
                    for item in rows:
                        sym_key = str(item.get("symbol") or "").upper()
                        raw_rate = item.get("lastFundingRate")
                        if sym_key and raw_rate is not None:
                            try:
                                parsed[sym_key] = float(raw_rate)
                            except (TypeError, ValueError):
                                continue
                    if parsed:
                        _CRYPTO_FUNDING_CACHE_MAP = parsed
                        _CRYPTO_FUNDING_CACHE_TS = now
                        return parsed
    except Exception as exc:
        logger.debug("Binance funding rate batch fetch skipped: %s", exc)
    return _CRYPTO_FUNDING_CACHE_MAP


def _fetch_single_1m_klines(sym_key: str) -> list[tuple[int, float, float]]:
    ctx = client_ssl_context()
    headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"}
    for base_url in (
        f"https://fapi.binance.com/fapi/v1/klines?symbol={sym_key}&interval=1m&limit=2",
        f"https://data-api.binance.vision/api/v3/klines?symbol={sym_key}&interval=1m&limit=2",
    ):
        try:
            req = urllib.request.Request(base_url, headers=headers)
            with urllib.request.urlopen(req, timeout=4, context=ctx) as resp:
                if getattr(resp, "status", 200) != 200:
                    continue
                rows = json.loads(resp.read().decode("utf-8"))
            if isinstance(rows, list) and rows:
                out: list[tuple[int, float, float]] = []
                for k in rows:
                    if isinstance(k, list) and len(k) >= 5:
                        open_ms = int(k[0])
                        high_px = float(k[2])
                        low_px = float(k[3])
                        if high_px > 0 and low_px > 0:
                            out.append((open_ms, low_px, high_px))
                if out:
                    return out
        except Exception:
            continue
    return []


def _fetch_binance_recent_1m_extrema(symbols: list[str]) -> dict[str, list[tuple[int, float, float]]]:
    """Fetch last 2 1m klines (open_ms, low, high) per open/pending Crypto symbol in parallel."""
    if not symbols or os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    from app.services.equity_market_data import is_equity_symbol

    now = time.monotonic()
    unique_crypto = list(dict.fromkeys(s for s in symbols if s and not is_equity_symbol(s)))
    if not unique_crypto:
        return {}

    result: dict[str, list[tuple[int, float, float]]] = {}
    to_fetch: list[tuple[str, str]] = []
    for sym in unique_crypto:
        key = _binance_symbol_key(sym)
        cached = _CRYPTO_1M_EXTREMA_CACHE.get(key)
        if cached and (now - cached[0]) <= _CRYPTO_1M_EXTREMA_TTL_S:
            result[sym] = cached[1]
        else:
            to_fetch.append((sym, key))

    if to_fetch:
        max_workers = min(8, len(to_fetch))
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                fut_map = {
                    pool.submit(_fetch_single_1m_klines, key): (sym, key)
                    for sym, key in to_fetch
                }
                for fut in concurrent.futures.as_completed(fut_map, timeout=6):
                    sym, key = fut_map[fut]
                    try:
                        bars = fut.result()
                    except Exception:
                        bars = []
                    _CRYPTO_1M_EXTREMA_CACHE[key] = (now, bars)
                    if bars:
                        result[sym] = bars
        except Exception as exc:
            logger.debug("1m intrabar extrema batch fetch skipped: %s", exc)
    return result


def _extract_post_entry_extrema(
    bars: list[tuple[int, float, float]] | None,
    ref_dt: datetime | None,
) -> tuple[float | None, float | None]:
    """Return (bar_low, bar_high) strictly from 1m bars that opened at or after position/order timestamp."""
    if not bars or ref_dt is None:
        return None, None
    dt = ref_dt if ref_dt.tzinfo is not None else ref_dt.replace(tzinfo=timezone.utc)
    ref_ms = int(dt.timestamp() * 1000)
    eligible = [b for b in bars if b[0] >= ref_ms]
    if not eligible:
        return None, None
    return min(b[1] for b in eligible), max(b[2] for b in eligible)


def _binance_symbol_key(symbol: str) -> str:
    clean = symbol.strip().upper().split(":")[0]
    return clean.replace("/", "").replace("-", "")


def _fetch_binance_batch_prices(symbols: list[str]) -> dict[str, float]:
    """Fetch real-time batch Crypto prices from Binance Futures + Spot in 1 lightweight HTTP call (~120ms)."""
    global _CRYPTO_PRICE_CACHE_TS, _CRYPTO_PRICE_CACHE_MAP
    if not symbols or os.environ.get("PYTEST_CURRENT_TEST"):
        return {}

    now = time.monotonic()
    if (now - _CRYPTO_PRICE_CACHE_TS) > _CRYPTO_PRICE_TTL_S or not _CRYPTO_PRICE_CACHE_MAP:
        merged: dict[str, float] = {}
        ctx = client_ssl_context()
        headers = {"User-Agent": "AlphaLoop/2.5", "Accept": "application/json"}

        def _pull_binance_url(url: str) -> list[tuple[str, float]]:
            pairs: list[tuple[str, float]] = []
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=2.5, context=ctx) as resp:
                    if getattr(resp, "status", 200) != 200:
                        return pairs
                    rows = json.loads(resp.read().decode("utf-8"))
                if isinstance(rows, list):
                    for item in rows:
                        sym_key = item.get("symbol")
                        px_raw = item.get("price")
                        if sym_key and px_raw is not None:
                            try:
                                px = float(px_raw)
                                if px > 0:
                                    pairs.append((str(sym_key).upper(), px))
                            except (TypeError, ValueError):
                                continue
            except Exception as exc:
                logger.debug("Batch crypto price fetch skipped (%s): %s", url, exc)
            return pairs

        # Fetch Spot & Futures in parallel (Futures overwrites Spot so perps use live perp price)
        spot_url = "https://data-api.binance.vision/api/v3/ticker/price"
        fapi_url = "https://fapi.binance.com/fapi/v1/ticker/price"
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f_spot = pool.submit(_pull_binance_url, spot_url)
            f_fapi = pool.submit(_pull_binance_url, fapi_url)
            for k, v in f_spot.result():
                merged[k] = v
            for k, v in f_fapi.result():
                merged[k] = v

        # Fill any OKX-only SWAP contracts not present on Binance (short 2.5s timeout)
        missing_keys = {_binance_symbol_key(s) for s in symbols} - set(merged.keys())
        if missing_keys or not merged:
            try:
                req = urllib.request.Request(
                    "https://www.okx.com/api/v5/market/tickers?instType=SWAP",
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=2.5, context=ctx) as resp:
                    if getattr(resp, "status", 200) == 200:
                        payload = json.loads(resp.read().decode("utf-8"))
                        for item in (payload.get("data") or []):
                            inst_id = str(item.get("instId") or "").upper()
                            if not inst_id.endswith("-USDT-SWAP"):
                                continue
                            sym_key = inst_id[:-len("-USDT-SWAP")] + "USDT"
                            if sym_key in merged:
                                continue
                            try:
                                px = float(item.get("last") or 0)
                                if px > 0:
                                    merged[sym_key] = px
                            except (TypeError, ValueError):
                                continue
            except Exception as exc:
                logger.debug("OKX SWAP batch price fallback skipped: %s", exc)
        if merged:
            _CRYPTO_PRICE_CACHE_MAP = merged
            _CRYPTO_PRICE_CACHE_TS = now

    out: dict[str, float] = {}
    for sym in symbols:
        px = _CRYPTO_PRICE_CACHE_MAP.get(_binance_symbol_key(sym))
        if px and px > 0:
            out[sym] = px
    return out


def _parse_pct(text: str | None, default: float) -> float:
    if not text:
        return default
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", str(text))
    if not m:
        return default
    val = float(m.group(1))
    return max(0.005, min(val / 100.0, 0.5))


class PaperSignalService:
    """Manages paper simulated positions opened from Signal Center signals."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def _fetch_live_price(self, symbol: str) -> float | None:
        try:
            from app.services.providers.realtime.ticker_cache import ticker_cache

            cached = ticker_cache.get(symbol)
            if isinstance(cached, dict) and float(cached.get("last") or 0) > 0:
                return float(cached["last"])
        except Exception:
            pass
        try:
            from app.services.equity_market_data import is_equity_symbol
            from app.services.market_data import LIVE_QUOTE_MAX_STALE_S
            import app.services.manipulation.data_adapter as da

            tf = "1d" if is_equity_symbol(symbol) else "15m"
            adapter = da.LiveMarketDataAdapter()
            candles = adapter.get_ohlcv(symbol, tf, limit=2, max_stale_s=LIVE_QUOTE_MAX_STALE_S)
            if candles:
                return float(candles[-1]["close"] if isinstance(candles[-1], dict) else candles[-1].close)
        except Exception as exc:
            logger.debug("Live price fetch skipped for %s: %s", symbol, exc)
        return None

    def open_from_signal(
        self,
        sig: Signal,
        payload: SignalPayload | None = None,
        *,
        tenant_id: int | None = None,
        entry_price: float | None = None,
        size_usdt: float = 1000.0,
    ) -> PaperSignalPosition:
        existing = scope_positions_to_tenant(
            self._db.query(PaperSignalPosition).filter(
                PaperSignalPosition.signal_id == sig.id,
                PaperSignalPosition.status == "open",
            ),
            tenant_id,
        ).first()
        if existing is not None:
            return existing

        trig = (payload.trigger_condition if payload else None) or {}
        struct = (payload.structured_output if payload else None) or {}
        raw_entry = entry_price or self._fetch_live_price(sig.symbol) or (
            trig.get("entry_price") or struct.get("entry_price")
        )
        price = float(raw_entry) if raw_entry is not None and float(raw_entry) > 0 else 0.0
        if price <= 0:
            raise ValueError(
                f"Unable to fetch real-time quote for {sig.symbol}; please supply an explicit entry_price"
            )

        side = "short" if str(sig.direction).lower() == "short" else "long"

        def _resolve_level(raw_val: Any, default_pct: float, is_sl: bool) -> float:
            # Support both explicit absolute prices (number or plain numeric string)
            # and percentage strings like "3%" or "-5%".
            if raw_val is not None:
                if isinstance(raw_val, (int, float)) and float(raw_val) > 0:
                    val = float(raw_val)
                    valid = (
                        (val < price if is_sl else val > price)
                        if side == "long"
                        else (val > price if is_sl else val < price)
                    )
                    if valid:
                        return round_price(val)
                elif isinstance(raw_val, str) and "%" not in raw_val:
                    try:
                        val = float(raw_val.strip().lstrip("$¥"))
                        if val > 0:
                            valid = (
                                (val < price if is_sl else val > price)
                                if side == "long"
                                else (val > price if is_sl else val < price)
                            )
                            if valid:
                                return round_price(val)
                    except ValueError:
                        pass
            pct = _parse_pct(raw_val, default_pct)
            if side == "short":
                return round_price(price * (1.0 + pct if is_sl else 1.0 - pct))
            return round_price(price * (1.0 - pct if is_sl else 1.0 + pct))

        stop_loss = _resolve_level(trig.get("stop_loss") or struct.get("stop_loss"), 0.03, is_sl=True)
        take_profit = _resolve_level(trig.get("take_profit") or struct.get("take_profit"), 0.06, is_sl=False)

        case_id = str(struct.get("case_id") or trig.get("case_id") or (sig.source_id or "")) or None
        init_pnl_pct, init_pnl_usdt = self._calc_pnl(
            side, float(price), float(price), float(size_usdt), include_exit_fee=False
        )
        pos = PaperSignalPosition(
            tenant_id=tenant_id,
            signal_id=sig.id,
            symbol=sig.symbol,
            source_type=sig.source_type,
            case_id=case_id,
            side=side,
            entry_price=float(price),
            current_price=float(price),
            stop_loss=stop_loss,
            take_profit=take_profit,
            size_usdt=float(size_usdt),
            status="open",
            pnl_pct=init_pnl_pct,
            pnl_usdt=init_pnl_usdt,
        )
        self._db.add(pos)
        self._db.flush()
        return pos

    @staticmethod
    def _calc_pnl(
        side: str,
        entry: float,
        current: float,
        size_usdt: float,
        *,
        entry_fee_rate: float | None = None,
        exit_fee_rate: float | None = None,
        funding_usdt: float = 0.0,
        include_exit_fee: bool = False,
    ) -> tuple[float, float]:
        if entry <= 0 or size_usdt <= 0:
            return 0.0, 0.0
        raw_ret = (current - entry) / entry
        signed = -raw_ret if side == "short" else raw_ret
        gross_usdt = signed * size_usdt
        e_rate = PAPER_TAKER_FEE_RATE if entry_fee_rate is None else max(0.0, float(entry_fee_rate))
        entry_fee = size_usdt * e_rate
        exit_fee = 0.0
        if include_exit_fee:
            x_rate = PAPER_TAKER_FEE_RATE if exit_fee_rate is None else max(0.0, float(exit_fee_rate))
            exit_notional = size_usdt * max(0.0, current / entry)
            exit_fee = exit_notional * x_rate
        net_usdt = gross_usdt - entry_fee - exit_fee + float(funding_usdt or 0.0)
        pnl_pct = round((net_usdt / size_usdt) * 100.0, 4)
        pnl_usdt = round(net_usdt, 2)
        return pnl_pct, pnl_usdt

    def evaluate_pending_order(
        self,
        pos: PaperSignalPosition,
        market_price: float,
        *,
        bar_high: float | None = None,
        bar_low: float | None = None,
    ) -> bool:
        """Check whether a pending limit order's limit price is reached (including 1m intrabar wicks)."""
        if pos.status != "pending" or market_price <= 0:
            return False
        check_low = min(market_price, bar_low) if (bar_low is not None and bar_low > 0) else market_price
        check_high = max(market_price, bar_high) if (bar_high is not None and bar_high > 0) else market_price
        pos.current_price = float(market_price)
        pos.updated_at = datetime.now(timezone.utc)
        triggered = (
            check_low <= pos.entry_price
            if pos.side == "long"
            else check_high >= pos.entry_price
        )
        if not triggered:
            self._db.flush()
            return False

        pos.status = "open"
        pos.opened_at = datetime.now(timezone.utc)
        pos.current_price = float(market_price)
        # Resting limit fill pays Maker fee (0 entry slippage)
        set_position_entry_fee_rate(self._db, pos.tenant_id, str(pos.id), PAPER_MAKER_FEE_RATE)
        pos.pnl_pct, pos.pnl_usdt = self._calc_pnl(
            pos.side,
            pos.entry_price,
            market_price,
            pos.size_usdt,
            entry_fee_rate=PAPER_MAKER_FEE_RATE,
            include_exit_fee=False,
        )
        self._db.flush()
        return True

    def _accrue_funding_for_open_positions(
        self,
        rows: list[PaperSignalPosition],
        price_map: dict[str, float],
        *,
        tenant_id: int | None,
        funding_rates: dict[str, float] | None = None,
        now_utc: datetime | None = None,
    ) -> dict[str, float]:
        """Accrue 8h perpetual funding cashflows for open Crypto positions without DB schema changes."""
        from app.services.equity_market_data import is_equity_symbol

        open_crypto = [r for r in rows if r.status == "open" and r.symbol and not is_equity_symbol(r.symbol)]
        if not open_crypto:
            return {}

        now_dt = now_utc or datetime.now(timezone.utc)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        current_bucket = int(now_dt.timestamp() // PAPER_FUNDING_INTERVAL_S)

        rates = funding_rates if funding_rates is not None else _fetch_binance_funding_rates()
        # Group by tenant_id so global refresh (tenant_id=None) keeps each tenant's ledger isolated
        by_tenant: dict[int | None, list[PaperSignalPosition]] = {}
        for r in open_crypto:
            tid = r.tenant_id if tenant_id is None else tenant_id
            by_tenant.setdefault(tid, []).append(r)

        accrued_out: dict[str, float] = {}
        for tid, group in by_tenant.items():
            ledger = _load_funding_ledger(self._db, tid)
            dirty = False
            for pos in group:
                pid = str(pos.id)
                opened_dt = pos.opened_at or now_dt
                if opened_dt.tzinfo is None:
                    opened_dt = opened_dt.replace(tzinfo=timezone.utc)
                opened_bucket = int(opened_dt.timestamp() // PAPER_FUNDING_INTERVAL_S)
                entry = ledger.get(pid)
                if not isinstance(entry, dict):
                    entry = {
                        "last_bucket": opened_bucket,
                        "accrued_usdt": 0.0,
                        "payments": 0,
                        "last_rate": 0.0,
                    }
                last_bucket = int(entry.get("last_bucket", opened_bucket))
                accrued = float(entry.get("accrued_usdt") or 0.0)
                if current_bucket > last_bucket:
                    rate = rates.get(_binance_symbol_key(pos.symbol))
                    if rate is not None:
                        missed = min(current_bucket - last_bucket, 12)
                        mark_px = float(price_map.get(pos.symbol) or pos.current_price or pos.entry_price or 0.0)
                        if mark_px > 0 and pos.entry_price > 0:
                            cur_notional = float(pos.size_usdt) * (mark_px / float(pos.entry_price))
                            # Positive funding rate: longs pay (-), shorts receive (+)
                            direction_sign = -1.0 if pos.side == "long" else 1.0
                            delta = direction_sign * cur_notional * float(rate) * missed
                            accrued = round(accrued + delta, 4)
                            entry["last_bucket"] = current_bucket
                            entry["accrued_usdt"] = accrued
                            entry["payments"] = int(entry.get("payments") or 0) + missed
                            entry["last_rate"] = float(rate)
                            ledger[pid] = entry
                            dirty = True
                accrued_out[pid] = round(accrued, 4)
            if dirty:
                _save_funding_ledger(self._db, tid, ledger)
        return accrued_out

    def _load_deployment_trailing_configs(
        self,
        rows: list[PaperSignalPosition],
    ) -> dict[str, dict[str, float]]:
        """Load trailing_stop parameters from StrategyDeployment.dsl_snapshot.risk for deployment rows."""
        dep_ids: set[int] = set()
        for r in rows:
            src = str(r.source_type or "")
            if src.startswith("deployment:"):
                try:
                    dep_ids.add(int(src.split(":", 2)[1]))
                except (IndexError, ValueError):
                    pass
        if not dep_ids:
            return {}

        dep_cfg: dict[int, dict[str, float]] = {}
        try:
            from app.models.v3_execution import StrategyDeployment

            deps = self._db.query(StrategyDeployment).filter(StrategyDeployment.id.in_(dep_ids)).all()
            for d in deps:
                dsl = d.dsl_snapshot if isinstance(d.dsl_snapshot, dict) else {}
                # Multi-engine / custom-exit profiles manage per-position trailing stops directly
                # and must not be overridden by a uniform global Paper trailing stop.
                eng_profile = str(dsl.get("engine_profile") or "").strip().lower()
                if eng_profile in (
                    "apex_512_monster_4h",
                    "adaptive_dna_v3_1h",
                    "hf_3e_bandit_15m",
                    "micro_oi_spot_15m",
                    "macro_donchian_cta_4h",
                    "market_neutral_mom_24h",
                ):
                    continue
                risk = dsl.get("risk") if isinstance(dsl.get("risk"), dict) else {}
                if not risk.get("trailing_stop"):
                    continue
                try:
                    dist = float(risk.get("trailing_stop_positive") or 0.025)
                    offset = float(risk.get("trailing_stop_positive_offset") or 0.0)
                    if dist > 0:
                        dep_cfg[d.id] = {
                            "distance": max(0.002, min(dist, 0.5)),
                            "offset": max(0.0, min(offset, 5.0)),
                        }
                except (TypeError, ValueError):
                    continue
        except Exception as exc:
            logger.debug("Deployment trailing config lookup skipped: %s", exc)

        out: dict[str, dict[str, float]] = {}
        for r in rows:
            src = str(r.source_type or "")
            if src.startswith("deployment:"):
                try:
                    did = int(src.split(":", 2)[1])
                    if did in dep_cfg:
                        out[str(r.id)] = dep_cfg[did]
                except (IndexError, ValueError):
                    pass
        return out

    def _preload_entry_fee_rates(self, rows: list[PaperSignalPosition]) -> dict[str, float]:
        by_tenant: dict[int | None, list[str]] = {}
        for r in rows:
            by_tenant.setdefault(r.tenant_id, []).append(str(r.id))
        rates: dict[str, float] = {}
        for tid, pids in by_tenant.items():
            rates.update(load_entry_fee_rates(self._db, tid, pids))
        return rates

    def mark_to_market(
        self,
        pos: PaperSignalPosition,
        market_price: float,
        *,
        bar_high: float | None = None,
        bar_low: float | None = None,
        leverage: float = 1.0,
        trailing_cfg: dict[str, float] | None = None,
        funding_usdt: float = 0.0,
        entry_fee_rates: dict[str, float] | None = None,
    ) -> PaperSignalPosition:
        if pos.status != "open" or market_price <= 0:
            return pos

        entry_rate = (
            entry_fee_rates.get(str(pos.id))
            if entry_fee_rates is not None
            else get_position_entry_fee_rate(self._db, pos.tenant_id, str(pos.id))
        )

        check_low = min(market_price, bar_low) if (bar_low is not None and bar_low > 0) else market_price
        check_high = max(market_price, bar_high) if (bar_high is not None and bar_high > 0) else market_price

        # 1. Isolated margin liquidation check (highest priority)
        if leverage > 1.0 and pos.entry_price > 0:
            liq_px = calc_liquidation_price(pos.side, pos.entry_price, leverage)
            liquidated = (
                (liq_px is not None and check_low <= liq_px)
                if pos.side == "long"
                else (liq_px is not None and check_high >= liq_px)
            )
            if liquidated and liq_px is not None:
                self._finalize_close(
                    pos,
                    liq_px,
                    "liquidation",
                    is_maker_exit=False,
                    funding_usdt=funding_usdt,
                    liquidation_leverage=leverage,
                    entry_fee_rate=entry_rate,
                )
                self._db.flush()
                return pos

        # 2. Check SL / TP trigger against intrabar extremes (worst-case SL before TP)
        hit_reason: str | None = None
        fill_px: float = float(market_price)
        is_maker_exit = False

        if pos.side == "long":
            if pos.stop_loss and check_low <= pos.stop_loss:
                hit_reason = (
                    "trailing_stop"
                    if (pos.entry_price > 0 and pos.stop_loss > pos.entry_price)
                    else "stop_loss"
                )
                raw_trigger = min(pos.stop_loss, market_price) if market_price <= pos.stop_loss else pos.stop_loss
                fill_px = apply_execution_slippage(raw_trigger, pos.side, is_entry=False, is_maker=False)
                is_maker_exit = False
            elif pos.take_profit and check_high >= pos.take_profit:
                hit_reason = "take_profit"
                fill_px = max(pos.take_profit, market_price) if market_price >= pos.take_profit else pos.take_profit
                is_maker_exit = True
        else:
            if pos.stop_loss and check_high >= pos.stop_loss:
                hit_reason = (
                    "trailing_stop"
                    if (pos.entry_price > 0 and pos.stop_loss < pos.entry_price)
                    else "stop_loss"
                )
                raw_trigger = max(pos.stop_loss, market_price) if market_price >= pos.stop_loss else pos.stop_loss
                fill_px = apply_execution_slippage(raw_trigger, pos.side, is_entry=False, is_maker=False)
                is_maker_exit = False
            elif pos.take_profit and check_low <= pos.take_profit:
                hit_reason = "take_profit"
                fill_px = min(pos.take_profit, market_price) if market_price <= pos.take_profit else pos.take_profit
                is_maker_exit = True

        if hit_reason:
            self._finalize_close(
                pos,
                fill_px,
                hit_reason,
                is_maker_exit=is_maker_exit,
                funding_usdt=funding_usdt,
                entry_fee_rate=entry_rate,
            )
            self._db.flush()
            return pos

        # 3. Update unrealized PnL (includes entry fee + accrued funding)
        pos.current_price = float(market_price)
        # Stamp the mark explicitly: an unchanged price emits no UPDATE, so `onupdate` alone
        # would freeze updated_at — the mark age the client reads — on a freshly quoted row.
        pos.updated_at = datetime.now(timezone.utc)
        pos.pnl_pct, pos.pnl_usdt = self._calc_pnl(
            pos.side,
            pos.entry_price,
            market_price,
            pos.size_usdt,
            entry_fee_rate=entry_rate,
            funding_usdt=funding_usdt,
            include_exit_fee=False,
        )

        # 4. Ratchet trailing stop in the profitable direction using intrabar peak once unrealized return >= offset
        if trailing_cfg and pos.entry_price > 0:
            offset = float(trailing_cfg.get("offset") or 0.0)
            dist = max(0.002, float(trailing_cfg.get("distance") or 0.025))
            peak_px = check_high if pos.side == "long" else check_low
            raw_ret = (peak_px - pos.entry_price) / pos.entry_price
            signed_ret = -raw_ret if pos.side == "short" else raw_ret
            if signed_ret >= offset:
                if pos.side == "long":
                    cand_sl = round_price(peak_px * (1.0 - dist))
                    if pos.stop_loss is None or cand_sl > pos.stop_loss:
                        pos.stop_loss = cand_sl
                else:
                    cand_sl = round_price(peak_px * (1.0 + dist))
                    if pos.stop_loss is None or cand_sl < pos.stop_loss:
                        pos.stop_loss = cand_sl

        self._db.flush()
        return pos

    def close_position(
        self,
        signal_id: uuid.UUID,
        *,
        tenant_id: int | None = None,
        exit_price: float | None = None,
        reason: str = "manual_close",
    ) -> PaperSignalPosition:
        pos = scope_positions_to_tenant(
            self._db.query(PaperSignalPosition).filter(
                PaperSignalPosition.signal_id == signal_id,
                PaperSignalPosition.status == "open",
            ),
            tenant_id,
        ).first()
        if pos is None:
            raise ValueError(f"No open paper position for signal {signal_id}")

        raw_px = float(exit_price or self._fetch_live_price(pos.symbol) or pos.current_price)
        is_maker_exit = reason in ("take_profit", LADDER_PARTIAL_EXIT_REASON)
        fill_px = apply_execution_slippage(raw_px, pos.side, is_entry=False, is_maker=is_maker_exit)
        funding_usdt = get_position_funding_usdt(self._db, pos.tenant_id, str(pos.id))
        self._finalize_close(
            pos,
            fill_px,
            reason,
            is_maker_exit=is_maker_exit,
            funding_usdt=funding_usdt,
        )
        self._db.flush()
        return pos

    def _finalize_close(
        self,
        pos: PaperSignalPosition,
        exit_price: float,
        reason: str,
        *,
        is_maker_exit: bool = False,
        funding_usdt: float = 0.0,
        liquidation_leverage: float | None = None,
        entry_fee_rate: float | None = None,
    ) -> None:
        pos.status = "closed"
        pos.current_price = exit_price
        pos.exit_price = exit_price
        pos.exit_reason = reason
        if reason == "liquidation" and liquidation_leverage and liquidation_leverage > 1.0:
            # Isolated margin liquidation loses the full allocated margin, but accrued
            # funding is still settled — same sign convention as _calc_pnl (funding is
            # added to net PnL).
            isolated_margin = round(float(pos.size_usdt) / float(liquidation_leverage), 2)
            net_usdt = -isolated_margin + float(funding_usdt or 0.0)
            pos.pnl_usdt = round(net_usdt, 2)
            pos.pnl_pct = round((net_usdt / float(pos.size_usdt)) * 100.0, 4) if pos.size_usdt > 0 else -100.0
        else:
            exit_fee_rate = PAPER_MAKER_FEE_RATE if is_maker_exit else PAPER_TAKER_FEE_RATE
            entry_rate = (
                get_position_entry_fee_rate(self._db, pos.tenant_id, str(pos.id))
                if entry_fee_rate is None
                else entry_fee_rate
            )
            pos.pnl_pct, pos.pnl_usdt = self._calc_pnl(
                pos.side,
                pos.entry_price,
                exit_price,
                pos.size_usdt,
                entry_fee_rate=entry_rate,
                exit_fee_rate=exit_fee_rate,
                funding_usdt=funding_usdt,
                include_exit_fee=True,
            )
        pos.closed_at = datetime.now(timezone.utc)

        # Real-time iPhone Bark + WS push for automatic SL / TP / Trailing Stop / Liquidation
        if reason in ("take_profit", "stop_loss", "trailing_stop", "liquidation"):
            try:
                from app.services.notification_dispatcher import notify_trade_event_sync

                sign = "+" if pos.pnl_usdt >= 0 else ""
                side_cn = "空" if pos.side == "short" else "多"
                if reason == "liquidation":
                    title = f"🚨 逐仓强平 · {pos.symbol}"
                    deep_link = "alphaloop://shield"
                    sound = "alarm"
                    level = "critical"
                    ws_ch = "risk_alert"
                elif reason == "take_profit":
                    title = f"🎯 触发止盈 · {pos.symbol}"
                    deep_link = "alphaloop://strategies"
                    sound = "minuet"
                    level = "timeSensitive"
                    ws_ch = "signal_new"
                elif reason == "trailing_stop":
                    title = f"📈 移动止盈触发 · {pos.symbol}"
                    deep_link = "alphaloop://strategies"
                    sound = "minuet"
                    level = "timeSensitive"
                    ws_ch = "signal_new"
                else:
                    title = f"🛑 触发止损 · {pos.symbol}"
                    deep_link = "alphaloop://shield"
                    sound = "alarm"
                    level = "timeSensitive"
                    ws_ch = "risk_alert"

                body = (
                    f"{side_cn}仓｜入场 {pos.entry_price:.6g} → 平仓 {exit_price:.6g}｜"
                    f"净盈亏 {sign}${pos.pnl_usdt:.2f} ({sign}{pos.pnl_pct:.2f}%)"
                )
                notify_trade_event_sync(
                    self._db,
                    pos.tenant_id,
                    title=title,
                    body=body,
                    deep_link=deep_link,
                    group="AlphaLoop-Trade",
                    sound=sound,
                    level=level,
                    ws_channel=ws_ch,
                    ws_payload={
                        "symbol": pos.symbol,
                        "direction": pos.side,
                        "exit_reason": reason,
                        "pnl_usdt": pos.pnl_usdt,
                        "pnl_pct": pos.pnl_pct,
                    },
                )
            except Exception as exc:
                logger.debug("Auto-close push skipped for %s: %s", pos.symbol, exc)

        # Feed outcome back into ManipulationCaseRecord when originating from radar
        if pos.source_type == "manipulation_radar" and pos.case_id:
            try:
                from app.domain.manipulation import ManipulationCaseRecord

                case_row = self._db.get(ManipulationCaseRecord, uuid.UUID(pos.case_id))
                if case_row is not None:
                    outcome = dict(case_row.outcome or {})
                    outcome["paper_verified"] = True
                    outcome["paper_pnl_pct"] = pos.pnl_pct
                    outcome["paper_pnl_usdt"] = pos.pnl_usdt
                    outcome["paper_exit_reason"] = reason
                    case_row.outcome = outcome
            except Exception as exc:
                logger.debug("Case outcome feedback skipped for %s: %s", pos.case_id, exc)

    def list_positions(
        self,
        *,
        tenant_id: int | None = None,
        status: str | None = None,
        refresh_prices: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        q = scope_positions_to_tenant(self._db.query(PaperSignalPosition), tenant_id)
        if status:
            q = q.filter(PaperSignalPosition.status == status)
        rows = q.order_by(PaperSignalPosition.opened_at.desc()).limit(limit).all()

        if refresh_prices:
            active_rows = [r for r in rows if r.status in ("open", "pending")]
            active_syms = [r.symbol for r in active_rows]
            price_cache = self._batch_fetch_prices(active_syms)
            extrema_map = _fetch_binance_recent_1m_extrema(active_syms)
            open_rows = [r for r in rows if r.status == "open"]
            trailing_map = self._load_deployment_trailing_configs(open_rows)
            from app.services.providers.categories.cex.paper import PaperBrokerService

            lev_map = PaperBrokerService._resolve_position_leverages(self._db, open_rows)
            funding_map = self._accrue_funding_for_open_positions(
                open_rows, price_cache, tenant_id=tenant_id
            )
            entry_rate_map = self._preload_entry_fee_rates(rows)
            for r in rows:
                px = price_cache.get(r.symbol)
                if not px or px <= 0:
                    continue
                b_low, b_high = _extract_post_entry_extrema(
                    extrema_map.get(r.symbol), r.opened_at or r.created_at
                )
                if r.status == "pending":
                    self.evaluate_pending_order(r, float(px), bar_high=b_high, bar_low=b_low)
                elif r.status == "open":
                    self.mark_to_market(
                        r,
                        float(px),
                        bar_high=b_high,
                        bar_low=b_low,
                        leverage=lev_map.get(str(r.id), 1.0),
                        trailing_cfg=trailing_map.get(str(r.id)),
                        funding_usdt=funding_map.get(str(r.id), 0.0),
                        entry_fee_rates=entry_rate_map,
                    )

        return [self.to_dict(r) for r in rows]

    def _batch_fetch_prices(self, symbols: list[str]) -> dict[str, float]:
        from app.services.equity_market_data import fetch_equity_batch_snapshots, is_equity_symbol
        from app.services.providers.realtime.ticker_cache import ticker_cache

        unique_syms = list(dict.fromkeys(s for s in symbols if s))
        price_map: dict[str, float] = {}
        missing_equities: list[str] = []
        missing_crypto: list[str] = []

        for sym in unique_syms:
            if is_equity_symbol(sym):
                cached = ticker_cache.get(sym)
                if isinstance(cached, dict) and float(cached.get("last") or 0) > 0:
                    price_map[sym] = float(cached["last"])
                else:
                    missing_equities.append(sym)
            else:
                missing_crypto.append(sym)

        if missing_crypto:
            live_crypto = _fetch_binance_batch_prices(missing_crypto)
            now_ms = int(time.time() * 1000)
            still_missing: list[str] = []
            for sym in missing_crypto:
                px = live_crypto.get(sym)
                if px and px > 0:
                    price_map[sym] = float(px)
                    ticker_cache.set_price(sym, float(px), ts=now_ms)
                else:
                    cached = ticker_cache.get(sym)
                    if isinstance(cached, dict) and float(cached.get("last") or 0) > 0:
                        price_map[sym] = float(cached["last"])
                    else:
                        still_missing.append(sym)
            missing_crypto = still_missing

        if missing_equities:
            try:
                for row in fetch_equity_batch_snapshots(missing_equities):
                    px = float(row.get("price") or 0)
                    if px > 0:
                        price_map[row["symbol"]] = px
                        ticker_cache.set_price(row["symbol"], px, ts=row.get("ts"))
            except Exception as exc:
                logger.debug("Batch equity price fetch skipped: %s", exc)

        for sym in missing_crypto:
            px = self._fetch_live_price(sym)
            if px and px > 0:
                price_map[sym] = float(px)

        return price_map

    def refresh_open_positions(
        self,
        *,
        tenant_id: int | None = None,
        limit: int = 200,
        fetch_1m_extrema: bool = True,
    ) -> dict[str, int]:
        """Evaluate pending limit orders & mark-to-market open PaperSignalPosition rows using real prices."""
        q = self._db.query(PaperSignalPosition).filter(
            PaperSignalPosition.status.in_(("open", "pending"))
        )
        if tenant_id is not None:
            q = q.filter(PaperSignalPosition.tenant_id == tenant_id)
        # tenant_id=None keeps the worker-wide scope on purpose:
        # PaperSignalMarkToMarketScheduler marks every tenant's book in one pass
        # (worker session runs with BYPASSRLS). A tenant-scoped refresh is strict
        # and never touches NULL-tenant rows.
        rows = q.order_by(PaperSignalPosition.opened_at.desc()).limit(limit).all()
        if not rows:
            return {"open": 0, "pending": 0, "filled": 0, "updated": 0, "closed": 0}

        active_syms = [r.symbol for r in rows]
        price_map = self._batch_fetch_prices(active_syms)
        extrema_map = _fetch_binance_recent_1m_extrema(active_syms) if fetch_1m_extrema else {}
        open_rows = [r for r in rows if r.status == "open"]
        trailing_map = self._load_deployment_trailing_configs(open_rows)
        from app.services.providers.categories.cex.paper import PaperBrokerService

        lev_map = PaperBrokerService._resolve_position_leverages(self._db, open_rows)
        funding_map = self._accrue_funding_for_open_positions(
            open_rows, price_map, tenant_id=tenant_id
        )
        entry_rate_map = self._preload_entry_fee_rates(rows)
        open_count = 0
        pending_count = 0
        filled = 0
        updated = 0
        closed = 0
        for r in rows:
            px = price_map.get(r.symbol)
            b_low, b_high = _extract_post_entry_extrema(
                extrema_map.get(r.symbol), r.opened_at or r.created_at
            )
            if r.status == "pending":
                pending_count += 1
                if px and px > 0 and self.evaluate_pending_order(r, px, bar_high=b_high, bar_low=b_low):
                    filled += 1
                    open_count += 1
                    updated += 1
            elif r.status == "open":
                open_count += 1
                if px and px > 0:
                    self.mark_to_market(
                        r,
                        px,
                        bar_high=b_high,
                        bar_low=b_low,
                        leverage=lev_map.get(str(r.id), 1.0),
                        trailing_cfg=trailing_map.get(str(r.id)),
                        funding_usdt=funding_map.get(str(r.id), 0.0),
                        entry_fee_rates=entry_rate_map,
                    )
                    updated += 1
                    if r.status == "closed":
                        closed += 1
        return {
            "open": open_count,
            "pending": max(0, pending_count - filled),
            "filled": filled,
            "updated": updated,
            "closed": closed,
        }

    def source_stats(self, *, tenant_id: int | None = None) -> dict[str, Any]:
        rows = scope_positions_to_tenant(self._db.query(PaperSignalPosition), tenant_id).all()
        by_src: dict[str, dict[str, Any]] = {}
        counted_positions = 0
        for r in rows:
            if r.status in ("pending", "cancelled"):
                continue
            bucket = by_src.setdefault(
                r.source_type,
                {
                    "source_type": r.source_type,
                    "total": 0,
                    "open": 0,
                    "closed": 0,
                    "wins": 0,
                    "pnl_sum_pct": 0.0,
                    "realized_pnl_usdt": 0.0,
                    "unrealized_pnl_usdt": 0.0,
                },
            )
            pnl = float(r.pnl_usdt or 0.0)
            if r.status == "closed" and r.exit_reason == LADDER_PARTIAL_EXIT_REASON:
                # Ladder tranche: realized cash of a slice of one position, not a trade.
                bucket["realized_pnl_usdt"] = round(bucket["realized_pnl_usdt"] + pnl, 2)
                continue
            counted_positions += 1
            bucket["total"] += 1
            if r.status == "open":
                bucket["open"] += 1
                bucket["unrealized_pnl_usdt"] = round(bucket["unrealized_pnl_usdt"] + pnl, 2)
            elif r.status == "closed":
                bucket["closed"] += 1
                if r.pnl_pct > 0:
                    bucket["wins"] += 1
                bucket["pnl_sum_pct"] += float(r.pnl_pct)
                bucket["realized_pnl_usdt"] = round(bucket["realized_pnl_usdt"] + pnl, 2)

        summary = []
        for s in by_src.values():
            closed = s["closed"]
            summary.append({
                "source_type": s["source_type"],
                "total": s["total"],
                "open": s["open"],
                "closed": closed,
                "wins": s["wins"],
                "win_rate_pct": round((s["wins"] / closed) * 100.0, 2) if closed > 0 else 0.0,
                "avg_pnl_pct": round(s["pnl_sum_pct"] / closed, 2) if closed > 0 else 0.0,
                "realized_pnl_usdt": s["realized_pnl_usdt"],
                "unrealized_pnl_usdt": s["unrealized_pnl_usdt"],
                "total_pnl_usdt": round(s["realized_pnl_usdt"] + s["unrealized_pnl_usdt"], 2),
            })
        summary.sort(key=lambda x: x["total_pnl_usdt"], reverse=True)
        return {"sources": summary, "total_positions": counted_positions}

    @staticmethod
    def to_dict(r: PaperSignalPosition) -> dict[str, Any]:
        marked_at = r.updated_at
        if marked_at is not None and marked_at.tzinfo is None:
            marked_at = marked_at.replace(tzinfo=timezone.utc)
        price_age_s = (
            max(0, int((datetime.now(timezone.utc) - marked_at).total_seconds()))
            if marked_at is not None
            else None
        )
        return {
            "id": str(r.id),
            "signal_id": str(r.signal_id),
            "symbol": r.symbol,
            "source_type": r.source_type,
            "case_id": r.case_id,
            "side": r.side,
            "entry_price": r.entry_price,
            "current_price": r.current_price,
            "stop_loss": r.stop_loss,
            "take_profit": r.take_profit,
            "size_usdt": r.size_usdt,
            "status": r.status,
            "exit_price": r.exit_price,
            "exit_reason": r.exit_reason,
            "pnl_pct": r.pnl_pct,
            "pnl_usdt": r.pnl_usdt,
            "opened_at": r.opened_at.isoformat() if r.opened_at else None,
            "closed_at": r.closed_at.isoformat() if r.closed_at else None,
            # Age of the mark behind current_price/pnl_*: a row whose live quote could not be
            # fetched keeps its last valuation, and the client must not present it as live.
            "price_as_of": marked_at.isoformat() if marked_at is not None else None,
            "price_age_s": price_age_s,
        }
