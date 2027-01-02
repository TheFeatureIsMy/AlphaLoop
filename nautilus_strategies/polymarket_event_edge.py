"""Native NautilusTrader Strategy: Polymarket CLOB Event-Probability Edge.

Consumes calibrated event probability estimates (``estimated_prob`` + ``confidence``)
produced by AlphaLoop's Layer-2 AI Research / TradingAgents debate pipeline and sized
deterministically via fractional-Kelly + book-depth capacity limits.

Hard invariant: NEVER accepts quantity or notional from any LLM output.
"""
from __future__ import annotations

import math
from decimal import Decimal

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide, TimeInForce
from nautilus_trader.model.events import OrderFilled
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.strategy import Strategy

from nautilus_strategies.base import emit_alphaloop_event, kill_switch_engaged


class PolymarketEventEdgeConfig(StrategyConfig, frozen=True):
    instrument_id: str = "POLY-YES.POLYMARKET"
    deployment_id: int = 0
    estimated_prob: float = 0.65
    confidence: float = 0.70
    account_equity_usd: float = 5000.0
    kelly_fraction: float = 0.25
    min_edge_bps: float = 300.0
    fee_bps: float = 20.0
    max_event_exposure_pct: float = 5.0
    max_book_depth_share: float = 0.20


class PolymarketEventEdgeStrategy(Strategy):
    """Event-driven Polymarket CLOB limit-order strategy with Kelly & book-depth bounds."""

    def __init__(self, config: PolymarketEventEdgeConfig) -> None:
        super().__init__(config)
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        self._entry_submitted = False

    def on_start(self) -> None:
        self.instrument = self.cache.instrument(self.instrument_id)
        if self.instrument is None:
            self.log.error(f"Instrument {self.instrument_id} not found in cache")
            self.stop()
            return
        self.subscribe_quote_ticks(self.instrument_id)
        emit_alphaloop_event("heartbeat", state="running", strategy="PolymarketEventEdgeStrategy")

    def on_quote_tick(self, tick: QuoteTick) -> None:
        if kill_switch_engaged():
            self.cancel_all_orders(self.instrument_id)
            return
        if self._entry_submitted or not self.portfolio.is_flat(self.instrument_id):
            return

        ask_px = float(tick.ask_price)
        ask_sz = float(tick.ask_size)
        if ask_px <= 0.01 or ask_px >= 0.99 or ask_sz <= 0.0:
            return

        q_eff = min(0.999, ask_px * (1.0 + self.config.fee_bps / 10_000.0))
        edge = self.config.estimated_prob - q_eff
        if edge < (self.config.min_edge_bps / 10_000.0):
            return

        full_kelly = max(0.0, edge / max(1.0 - q_eff, 1e-6))
        alloc_frac = min(
            self.config.kelly_fraction * self.config.confidence * full_kelly,
            self.config.max_event_exposure_pct / 100.0,
        )
        book_depth_usd = ask_px * ask_sz
        notional_usd = min(
            self.config.account_equity_usd * alloc_frac,
            book_depth_usd * self.config.max_book_depth_share,
        )
        shares = math.floor((notional_usd / q_eff) * 100.0) / 100.0
        if shares <= 0.0:
            return

        order = self.order_factory.limit(
            instrument_id=self.instrument_id,
            order_side=OrderSide.BUY,
            quantity=self.instrument.make_qty(Decimal(str(shares))),
            price=self.instrument.make_price(Decimal(str(round(ask_px, 4)))),
            time_in_force=TimeInForce.IOC,
        )
        self.submit_order(order)
        self._entry_submitted = True

    def on_order_filled(self, event: OrderFilled) -> None:
        emit_alphaloop_event(
            "fill",
            payload={
                "deployment_id": self.config.deployment_id,
                "order_id": str(event.client_order_id),
                "symbol": str(event.instrument_id),
                "side": str(event.order_side).lower(),
                "qty": float(event.last_qty),
                "price": float(event.last_px),
                "realized_pnl": 0.0,
            },
        )

    def on_stop(self) -> None:
        self.cancel_all_orders(self.instrument_id)
        self.unsubscribe_quote_ticks(self.instrument_id)
