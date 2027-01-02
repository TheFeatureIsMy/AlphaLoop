"""Stop Protection Service — 止损保护"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.services.freqtrade_client import FreqtradeClient
from app.services.freqtrade_db import FreqtradeDB
from app.services.runtime_redis_store import RuntimeRedisStore

logger = logging.getLogger(__name__)

# A position whose price, side or protective stop could not be verified must never be
# summarised as healthy.
_UNVERIFIED_REASON_CODES = frozenset({
    "current_price_unavailable",
    "side_unverified",
    "stop_calculation_pending",
})


@dataclass
class StopLevels:
    raw_structure_stop: float | None = None
    last_known_good_stop: float | None = None
    secure_runtime_stop: float | None = None
    exchange_protective_stop: float | None = None
    volatility_locked: bool = False


@dataclass
class PositionStopState:
    position_id: str
    symbol: str
    side: str
    entry_price: float
    current_price: float
    stops: StopLevels = field(default_factory=StopLevels)
    stop_update_allowed: bool = True
    reason_codes: list[str] = field(default_factory=list)


@dataclass
class StopProtectionResult:
    state: str = "healthy"
    reason_codes: list[str] = field(default_factory=list)
    positions: list[PositionStopState] = field(default_factory=list)
    volatility_locks: list[dict] = field(default_factory=list)


class StopProtectionService:
    def __init__(
        self,
        redis_store: RuntimeRedisStore | None = None,
        freqtrade_client: FreqtradeClient | None = None,
        freqtrade_db: FreqtradeDB | None = None,
    ):
        self._store = redis_store
        self._ft_client = freqtrade_client or FreqtradeClient()
        self._ft_db = freqtrade_db or FreqtradeDB()

    async def get_all(self) -> StopProtectionResult:
        """Get stop protection state for all active positions from real data sources.

        Queries open trades from FreqtradeDB and current prices from FreqtradeClient.
        Structure-based stop levels (raw_structure_stop, last_known_good_stop) are
        left as None pending a full OHLCV-based calculation via StructureEngine.
        """
        try:
            if not self._ft_db.is_available():
                # An unreadable trade DB is not "no open positions": reporting it as healthy
                # would claim stop protection that was never verified.
                return StopProtectionResult(
                    state="data_source_unavailable",
                    reason_codes=["freqtrade_db_unavailable"],
                    positions=[], volatility_locks=[],
                )

            db_trades = self._ft_db.get_open_trades()

            if not db_trades:
                # No open trades — healthy empty result
                return StopProtectionResult(
                    state="healthy", reason_codes=[], positions=[], volatility_locks=[],
                )

            # Current price and side come from /status, the only Freqtrade endpoint that
            # reports them. /performance carries neither `current_rate` nor `is_short`, so
            # reading them there left every position displaying its entry price as the
            # current price and every position labelled long.
            live_by_id: dict[str, dict] = {}
            live_by_pair: dict[str, list[dict]] = {}
            try:
                status = await self._ft_client.get_status()
                if FreqtradeClient.is_success(status):
                    entries = status if isinstance(status, list) else status.get("result", [])
                    for p in entries:
                        if not isinstance(p, dict):
                            continue
                        tid = p.get("trade_id")
                        if tid is not None:
                            live_by_id[str(tid)] = p
                        pair = p.get("pair")
                        if pair:
                            live_by_pair.setdefault(str(pair), []).append(p)
            except Exception as e:
                logger.debug("Could not fetch open-trade status from Freqtrade: %s", e)

            positions: list[PositionStopState] = []
            overall_state = "healthy"
            overall_reasons: list[str] = []

            for trade in db_trades:
                symbol = str(trade.get("symbol", ""))
                position_id = str(trade.get("id", ""))
                entry_price = float(trade.get("avg_price", 0) or 0)
                side = str(trade.get("side", "long"))
                live = live_by_id.get(position_id)
                if live is None:
                    # A pair match is only unambiguous when that pair has a single open
                    # trade; otherwise another trade's price would be shown as this one's.
                    same_pair = live_by_pair.get(symbol, [])
                    live = same_pair[0] if len(same_pair) == 1 else None

                stops = StopLevels()
                reason_codes: list[str] = []

                rate = live.get("current_rate") if live else None
                try:
                    current_price = float(rate) if rate is not None else None
                except (TypeError, ValueError):
                    current_price = None
                if current_price is None:
                    # The shared Swift decoder requires a numeric `current_price`, so an
                    # unknown price is sent as 0.0 and flagged rather than silently
                    # repeating the entry price.
                    current_price = 0.0
                    reason_codes.append("current_price_unavailable")

                if live is not None and live.get("is_short") is not None:
                    side = "short" if bool(live.get("is_short")) else "long"
                else:
                    reason_codes.append("side_unverified")

                stop_loss_price = trade.get("stop_loss_price")
                if stop_loss_price is not None:
                    try:
                        stop_loss_price = float(stop_loss_price)
                    except (TypeError, ValueError):
                        stop_loss_price = None

                if stop_loss_price is not None:
                    stops.exchange_protective_stop = stop_loss_price
                    stops.secure_runtime_stop = stop_loss_price
                    reason_codes.append("exchange_stop_available")
                else:
                    reason_codes.append("stop_calculation_pending")

                pos = PositionStopState(
                    position_id=position_id,
                    symbol=symbol,
                    side=side,
                    entry_price=entry_price,
                    current_price=current_price,
                    stops=stops,
                    stop_update_allowed=True,
                    reason_codes=reason_codes,
                )
                positions.append(pos)

                unverified = [c for c in reason_codes if c in _UNVERIFIED_REASON_CODES]
                if unverified:
                    overall_state = "warning"
                    for code in unverified:
                        if code not in overall_reasons:
                            overall_reasons.append(code)

                if self._store:
                    await self._store.write_stop_protection(pos.position_id, {
                        "symbol": pos.symbol, "side": pos.side,
                        "entry_price": pos.entry_price, "current_price": pos.current_price,
                        "raw_structure_stop": pos.stops.raw_structure_stop,
                        "last_known_good_stop": pos.stops.last_known_good_stop,
                        "secure_runtime_stop": pos.stops.secure_runtime_stop,
                        "exchange_protective_stop": pos.stops.exchange_protective_stop,
                        "volatility_locked": pos.stops.volatility_locked,
                        "stop_update_allowed": pos.stop_update_allowed,
                        "reason_codes": pos.reason_codes,
                    }, ttl=5)

            return StopProtectionResult(
                state=overall_state, reason_codes=overall_reasons,
                positions=positions, volatility_locks=[],
            )

        except Exception as e:
            logger.exception("StopProtectionService.get_all failed: %s", e)
            return StopProtectionResult(
                state="data_source_unavailable",
                reason_codes=["data_source_unavailable", type(e).__name__],
                positions=[],
                volatility_locks=[],
            )

    async def refresh_position(self, position_id: str) -> PositionStopState | None:
        """Refresh stop levels for a single position."""
        result = await self.get_all()
        for pos in result.positions:
            if pos.position_id == position_id:
                return pos
        return None
