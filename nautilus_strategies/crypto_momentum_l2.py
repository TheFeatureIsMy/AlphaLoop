"""Native NautilusTrader Strategy: Multi-Venue Crypto Volatility-Targeted Momentum.

Runs identically on BacktestNode (Parquet catalog) and live TradingNode across
Binance, OKX, Bybit, dYdX, and Hyperliquid with exchange-native bracket protection
and persistent kill-switch compliance.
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


class CryptoMomentumVolTargetConfig(StrategyConfig, frozen=True):
    instrument_id: str = "BTCUSDT.BINANCE"
    bar_type: str = "BTCUSDT.BINANCE-1-HOUR-LAST-EXTERNAL"
    deployment_id: int = 0
    capital_budget_usd: float = 10000.0
    risk_per_trade_pct: float = 1.0
    max_position_pct: float = 30.0
    fast_ema_period: int = 20
    slow_ema_period: int = 60
    atr_period: int = 14
    stop_atr_mult: float = 2.0
    take_profit_atr_mult: float = 4.0


class CryptoMomentumVolTargetStrategy(Strategy):
    """ATR-scaled trend-following strategy with native bracket SL/TP orders."""

    def __init__(self, config: CryptoMomentumVolTargetConfig) -> None:
        super().__init__(config)
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        self.bar_type = BarType.from_str(config.bar_type)
        self.fast_ema = ExponentialMovingAverage(config.fast_ema_period)
        self.slow_ema = ExponentialMovingAverage(config.slow_ema_period)
        self.atr = AverageTrueRange(config.atr_period)

    def on_start(self) -> None:
        self.instrument = self.cache.instrument(self.instrument_id)
        if self.instrument is None:
            self.log.error(f"Instrument {self.instrument_id} not loaded")
            self.stop()
            return
        self.register_indicator_for_bars(self.bar_type, self.fast_ema)
        self.register_indicator_for_bars(self.bar_type, self.slow_ema)
        self.register_indicator_for_bars(self.bar_type, self.atr)
        self.subscribe_bars(self.bar_type)
        emit_alphaloop_event("heartbeat", state="running", strategy="CryptoMomentumVolTargetStrategy")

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
            sl_dist = max(atr_val * self.config.stop_atr_mult, close_px * 0.005)
            risk_usd = self.config.capital_budget_usd * (self.config.risk_per_trade_pct / 100.0)
            max_notional = self.config.capital_budget_usd * (self.config.max_position_pct / 100.0)
            raw_qty = min(risk_usd / sl_dist, max_notional / close_px)
            if raw_qty <= 0.0:
                return

            sl_px = max(close_px - sl_dist, close_px * 0.5)
            tp_px = close_px + atr_val * self.config.take_profit_atr_mult
            bracket = self.order_factory.bracket(
                instrument_id=self.instrument_id,
                order_side=OrderSide.BUY,
                quantity=self.instrument.make_qty(Decimal(str(round(raw_qty, 6)))),
                sl_trigger_price=self.instrument.make_price(Decimal(str(round(sl_px, 6)))),
                tp_price=self.instrument.make_price(Decimal(str(round(tp_px, 6)))),
                time_in_force=TimeInForce.GTC,
            )
            self.submit_order_list(bracket)
            return

        # Reduce-only exit stays allowed even under soft caution; hard trend break closes cleanly.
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
