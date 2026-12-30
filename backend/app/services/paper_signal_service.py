"""Paper Signal Simulation Service — real simulated position ledger for Signal Center."""
from __future__ import annotations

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
from app.services.system_trust import client_ssl_context

logger = logging.getLogger(__name__)

_CRYPTO_PRICE_CACHE_TS: float = 0.0
_CRYPTO_PRICE_CACHE_MAP: dict[str, float] = {}
_CRYPTO_PRICE_TTL_S: float = 4.0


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
        # Fetch Spot first, then Binance Futures overwrites so perp contracts use live perp price;
        # also fetch OKX SWAP as fallback for OKX-only contracts.
        for url in (
            "https://data-api.binance.vision/api/v3/ticker/price",
            "https://fapi.binance.com/fapi/v1/ticker/price",
        ):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
                    if getattr(resp, "status", 200) != 200:
                        continue
                    rows = json.loads(resp.read().decode("utf-8"))
                if isinstance(rows, list):
                    for item in rows:
                        sym_key = item.get("symbol")
                        px_raw = item.get("price")
                        if sym_key and px_raw is not None:
                            try:
                                px = float(px_raw)
                                if px > 0:
                                    merged[str(sym_key).upper()] = px
                            except (TypeError, ValueError):
                                continue
            except Exception as exc:
                logger.debug("Batch crypto price fetch skipped (%s): %s", url, exc)

        # Fill any OKX-only SWAP contracts not present on Binance
        missing_keys = {_binance_symbol_key(s) for s in symbols} - set(merged.keys())
        if missing_keys or not merged:
            try:
                req = urllib.request.Request(
                    "https://www.okx.com/api/v5/market/tickers?instType=SWAP",
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=5, context=ctx) as resp:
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
            import app.services.manipulation.data_adapter as da

            tf = "1d" if is_equity_symbol(symbol) else "15m"
            adapter = da.LiveMarketDataAdapter()
            candles = adapter.get_ohlcv(symbol, tf, limit=2)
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
        existing = (
            self._db.query(PaperSignalPosition)
            .filter(
                PaperSignalPosition.signal_id == sig.id,
                PaperSignalPosition.status == "open",
            )
            .first()
        )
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
                        return round(val, 6)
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
                                return round(val, 6)
                    except ValueError:
                        pass
            pct = _parse_pct(raw_val, default_pct)
            if side == "short":
                return round(price * (1.0 + pct if is_sl else 1.0 - pct), 6)
            return round(price * (1.0 - pct if is_sl else 1.0 + pct), 6)

        stop_loss = _resolve_level(trig.get("stop_loss") or struct.get("stop_loss"), 0.03, is_sl=True)
        take_profit = _resolve_level(trig.get("take_profit") or struct.get("take_profit"), 0.06, is_sl=False)

        case_id = str(struct.get("case_id") or trig.get("case_id") or (sig.source_id or "")) or None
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
            pnl_pct=0.0,
            pnl_usdt=0.0,
        )
        self._db.add(pos)
        self._db.flush()
        return pos

    @staticmethod
    def _calc_pnl(side: str, entry: float, current: float, size_usdt: float) -> tuple[float, float]:
        if entry <= 0:
            return 0.0, 0.0
        raw_ret = (current - entry) / entry
        signed = -raw_ret if side == "short" else raw_ret
        pnl_pct = round(signed * 100.0, 4)
        pnl_usdt = round(signed * size_usdt, 2)
        return pnl_pct, pnl_usdt

    def evaluate_pending_order(self, pos: PaperSignalPosition, market_price: float) -> bool:
        """Check whether a pending limit order's limit price is reached; fill into `open` if triggered."""
        if pos.status != "pending" or market_price <= 0:
            return False
        pos.current_price = float(market_price)
        triggered = (
            market_price <= pos.entry_price
            if pos.side == "long"
            else market_price >= pos.entry_price
        )
        if not triggered:
            self._db.flush()
            return False

        pos.status = "open"
        pos.opened_at = datetime.now(timezone.utc)
        pos.current_price = float(market_price)
        pos.pnl_pct, pos.pnl_usdt = self._calc_pnl(pos.side, pos.entry_price, market_price, pos.size_usdt)
        self._db.flush()
        return True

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

    def mark_to_market(
        self,
        pos: PaperSignalPosition,
        market_price: float,
        *,
        trailing_cfg: dict[str, float] | None = None,
    ) -> PaperSignalPosition:
        if pos.status != "open" or market_price <= 0:
            return pos
        pos.current_price = float(market_price)
        pos.pnl_pct, pos.pnl_usdt = self._calc_pnl(pos.side, pos.entry_price, market_price, pos.size_usdt)

        # 1. Check SL / TP trigger against current stop_loss first
        hit_reason = None
        if pos.side == "long":
            if pos.stop_loss and market_price <= pos.stop_loss:
                hit_reason = "trailing_stop" if (pos.entry_price > 0 and pos.stop_loss > pos.entry_price) else "stop_loss"
            elif pos.take_profit and market_price >= pos.take_profit:
                hit_reason = "take_profit"
        else:
            if pos.stop_loss and market_price >= pos.stop_loss:
                hit_reason = "trailing_stop" if (pos.entry_price > 0 and pos.stop_loss < pos.entry_price) else "stop_loss"
            elif pos.take_profit and market_price <= pos.take_profit:
                hit_reason = "take_profit"

        if hit_reason:
            self._finalize_close(pos, market_price, hit_reason)
            self._db.flush()
            return pos

        # 2. Ratchet trailing stop in the profitable direction once unrealized return >= offset
        if trailing_cfg and pos.entry_price > 0:
            offset = float(trailing_cfg.get("offset") or 0.0)
            dist = max(0.002, float(trailing_cfg.get("distance") or 0.025))
            raw_ret = (market_price - pos.entry_price) / pos.entry_price
            signed_ret = -raw_ret if pos.side == "short" else raw_ret
            if signed_ret >= offset:
                if pos.side == "long":
                    cand_sl = round(market_price * (1.0 - dist), 6)
                    if pos.stop_loss is None or cand_sl > pos.stop_loss:
                        pos.stop_loss = cand_sl
                else:
                    cand_sl = round(market_price * (1.0 + dist), 6)
                    if pos.stop_loss is None or cand_sl < pos.stop_loss:
                        pos.stop_loss = cand_sl

        self._db.flush()
        return pos

    def close_position(
        self,
        signal_id: uuid.UUID,
        *,
        exit_price: float | None = None,
        reason: str = "manual_close",
    ) -> PaperSignalPosition:
        pos = (
            self._db.query(PaperSignalPosition)
            .filter(
                PaperSignalPosition.signal_id == signal_id,
                PaperSignalPosition.status == "open",
            )
            .first()
        )
        if pos is None:
            raise ValueError(f"No open paper position for signal {signal_id}")

        px = exit_price or self._fetch_live_price(pos.symbol) or pos.current_price
        self._finalize_close(pos, float(px), reason)
        self._db.flush()
        return pos

    def _finalize_close(self, pos: PaperSignalPosition, exit_price: float, reason: str) -> None:
        pos.status = "closed"
        pos.current_price = exit_price
        pos.exit_price = exit_price
        pos.exit_reason = reason
        pos.pnl_pct, pos.pnl_usdt = self._calc_pnl(pos.side, pos.entry_price, exit_price, pos.size_usdt)
        pos.closed_at = datetime.now(timezone.utc)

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
        q = self._db.query(PaperSignalPosition)
        if tenant_id is not None:
            q = q.filter(
                (PaperSignalPosition.tenant_id == tenant_id)
                | (PaperSignalPosition.tenant_id.is_(None))
            )
        if status:
            q = q.filter(PaperSignalPosition.status == status)
        rows = q.order_by(PaperSignalPosition.opened_at.desc()).limit(limit).all()

        if refresh_prices:
            price_cache = self._batch_fetch_prices(
                [r.symbol for r in rows if r.status in ("open", "pending")]
            )
            trailing_map = self._load_deployment_trailing_configs(
                [r for r in rows if r.status == "open"]
            )
            for r in rows:
                px = price_cache.get(r.symbol)
                if not px or px <= 0:
                    continue
                if r.status == "pending":
                    self.evaluate_pending_order(r, float(px))
                elif r.status == "open":
                    self.mark_to_market(r, float(px), trailing_cfg=trailing_map.get(str(r.id)))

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
                    ticker_cache.set(sym, {"last": float(px), "ts": now_ms})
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
                        ticker_cache.set(row["symbol"], {"last": px, "ts": row.get("ts")})
            except Exception as exc:
                logger.debug("Batch equity price fetch skipped: %s", exc)

        for sym in missing_crypto:
            px = self._fetch_live_price(sym)
            if px and px > 0:
                price_map[sym] = float(px)

        return price_map

    def refresh_open_positions(self, *, tenant_id: int | None = None, limit: int = 200) -> dict[str, int]:
        """Evaluate pending limit orders & mark-to-market open PaperSignalPosition rows using real prices."""
        q = self._db.query(PaperSignalPosition).filter(
            PaperSignalPosition.status.in_(("open", "pending"))
        )
        if tenant_id is not None:
            q = q.filter(
                (PaperSignalPosition.tenant_id == tenant_id)
                | (PaperSignalPosition.tenant_id.is_(None))
            )
        rows = q.order_by(PaperSignalPosition.opened_at.desc()).limit(limit).all()
        if not rows:
            return {"open": 0, "pending": 0, "filled": 0, "updated": 0, "closed": 0}

        price_map = self._batch_fetch_prices([r.symbol for r in rows])
        trailing_map = self._load_deployment_trailing_configs(
            [r for r in rows if r.status == "open"]
        )
        open_count = 0
        pending_count = 0
        filled = 0
        updated = 0
        closed = 0
        for r in rows:
            px = price_map.get(r.symbol)
            if r.status == "pending":
                pending_count += 1
                if px and px > 0 and self.evaluate_pending_order(r, px):
                    filled += 1
                    open_count += 1
                    updated += 1
            elif r.status == "open":
                open_count += 1
                if px and px > 0:
                    self.mark_to_market(r, px, trailing_cfg=trailing_map.get(str(r.id)))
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
        q = self._db.query(PaperSignalPosition)
        if tenant_id is not None:
            q = q.filter(
                (PaperSignalPosition.tenant_id == tenant_id)
                | (PaperSignalPosition.tenant_id.is_(None))
            )
        rows = q.all()
        by_src: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r.status in ("pending", "cancelled"):
                continue
            bucket = by_src.setdefault(
                r.source_type,
                {"source_type": r.source_type, "total": 0, "open": 0, "closed": 0, "wins": 0, "pnl_sum_pct": 0.0, "total_pnl_usdt": 0.0},
            )
            bucket["total"] += 1
            if r.status == "open":
                bucket["open"] += 1
            elif r.status == "closed":
                bucket["closed"] += 1
                if r.pnl_pct > 0:
                    bucket["wins"] += 1
                bucket["pnl_sum_pct"] += float(r.pnl_pct)
            bucket["total_pnl_usdt"] = round(bucket["total_pnl_usdt"] + float(r.pnl_usdt), 2)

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
                "total_pnl_usdt": s["total_pnl_usdt"],
            })
        summary.sort(key=lambda x: x["total_pnl_usdt"], reverse=True)
        return {"sources": summary, "total_positions": len(rows)}

    @staticmethod
    def to_dict(r: PaperSignalPosition) -> dict[str, Any]:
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
        }
