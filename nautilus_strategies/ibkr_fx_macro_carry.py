"""Native NautilusTrader Strategy: Interactive Brokers FX & US Equities Trend Volatility-Target.

Designed for IBKR (IDEALPRO FX pairs such as EUR/USD.IDEALPRO or US Equities such as
SPY.ARCA / NVDA.NASDAQ) with ATR stop sizing and reduce-only kill-switch compliance.
"""
from __future__ import annotations

from decimal import Decimal

from nautilus_trader.config import StrategyConfig
from nautilus_trader.indicators.atr import AverageTrueRange
from nautilus_trader.indicators.average.ema import ExponentialMovingAverage
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide, TimeInForce
from nautilus_trader.model.events import OrderFilled
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.strategy import Strategy

from nautilus_strategies.base import emit_alphaloop_event, kill_switch_engaged


class IbkrCrossAssetTrendConfig(StrategyConfig, frozen=True):
    instrument_id: str = "EUR/USD.IDEALPRO"
    bar_type: str = "EUR/USD.IDEALPRO-1-HOUR-MID-EXTERNAL"
    deployment_id: int = 0
    capital_budget_usd: float = 25000.0
    risk_per_trade_pct: float = 0.75
    max_position_pct: float = 25.0
    fast_ema_period: int = 15
    slow_ema_period: int = 50
    atr_period: int = 14
    stop_atr_mult: float = 2.2


class IbkrCrossAssetTrendStrategy(Strategy):
    """Cross-asset IBKR (FX / US Equities) trend strategy with ATR volatility targeting."""

    def __init__(self, config: IbkrCrossAssetTrendConfig) -> None:
        super().__init__(config)
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        self.bar_type = BarType.from_str(config.bar_type)
        self.fast_ema = ExponentialMovingAverage(config.fast_ema_period)
        self.slow_ema = ExponentialMovingAverage(config.slow_ema_period)
        self.atr = AverageTrueRange(config.atr_period)

    def on_start(self) -> None:
        self.instrument = self.cache.instrument(self.instrument_id)
        if self.instrument is None:
            self.log.error(f"IBKR instrument {self.instrument_id} not loaded")
            self.stop()
            return
        self.register_indicator_for_bars(self.bar_type, self.fast_ema)
        self.register_indicator_for_bars(self.bar_type, self.slow_ema)
        self.register_indicator_for_bars(self.bar_type, self.atr)
        self.subscribe_bars(self.bar_type)
        emit_alphaloop_event("heartbeat", state="running", strategy="IbkrCrossAssetTrendStrategy")

    def on_bar(self, bar: Bar) -> None:
        if kill_switch_engaged():
            self.cancel_all_orders(self.instrument_id)
            return
        if not (self.fast_ema.initialized and self.slow_ema.initialized and self.atr.initialized):
            return

        close_px = float(bar.close)
        atr_val = float(self.atr.value)
        if close_px <= 0.0 or atr_val <= 0.0:
            return

        is_flat = self.portfolio.is_flat(self.instrument_id)
        if is_flat and self.fast_ema.value > self.slow_ema.value:
            sl_dist = max(atr_val * self.config.stop_atr_mult, close_px * 0.002)
            risk_usd = self.config.capital_budget_usd * (self.config.risk_per_trade_pct / 100.0)
            max_notional = self.config.capital_budget_usd * (self.config.max_position_pct / 100.0)
            raw_qty = min(risk_usd / sl_dist, max_notional / close_px)
            if raw_qty <= 0.0:
                return
            order = self.order_factory.market(
                instrument_id=self.instrument_id,
                order_side=OrderSide.BUY,
                quantity=self.instrument.make_qty(Decimal(str(round(raw_qty, 4)))),
                time_in_force=TimeInForce.GTC,
            )
            self.submit_order(order)
            return

        if not is_flat and self.fast_ema.value < self.slow_ema.value:
            self.close_all_positions(self.instrument_id)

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
        self.unsubscribe_bars(self.bar_type)
