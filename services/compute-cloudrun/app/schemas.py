"""Strict Pydantic v2 request schemas with safety bounds."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class CandleBar(BaseModel):
    timestamp: str | int | float
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class QlibRankRequest(BaseModel):
    candles_by_symbol: dict[str, list[CandleBar]] = Field(
        ..., description="Daily OHLCV bars keyed by symbol (min 4, max 60 symbols)."
    )
    market: str = Field(default="crypto", max_length=32)
    period: str = Field(default="6M", max_length=16)
    forward_days: int = Field(default=5, ge=1, le=60)
    train_ratio: float = Field(default=0.7, ge=0.4, le=0.9)

    @field_validator("candles_by_symbol")
    @classmethod
    def _bound_universe(cls, v: dict[str, list[CandleBar]]) -> dict[str, list[CandleBar]]:
        if len(v) > 60:
            raise ValueError("At most 60 symbols are allowed per Qlib rank request")
        for sym, bars in v.items():
            if len(bars) > 1500:
                raise ValueError(f"Symbol {sym} exceeds 1500 bar limit")
        return v


class RobustnessRequest(BaseModel):
    dsl: dict[str, Any]
    candles_by_symbol: dict[str, list[CandleBar]]
    timeframe: str = Field(default="1d", max_length=16)
    data_source_mode: str = Field(default="exchange_live", max_length=64)
    initial_capital: float = Field(default=10000.0, gt=0, le=1e9)
    max_open_trades: int = Field(default=4, ge=1, le=20)
    fee: float = Field(default=0.001, ge=0.0, le=0.05)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=500.0)
    is_ratio: float = Field(default=0.7, ge=0.5, le=0.85)
    stoploss_grid: list[float] = Field(default_factory=lambda: [2.0, 4.0, 6.0, 10.0])
    take_profit_grid: list[float] = Field(default_factory=lambda: [4.0, 8.0, 12.0, 20.0])
    monte_carlo_runs: int = Field(default=200, ge=0, le=2000)

    @field_validator("candles_by_symbol")
    @classmethod
    def _bound_candles(cls, v: dict[str, list[CandleBar]]) -> dict[str, list[CandleBar]]:
        if len(v) > 30:
            raise ValueError("At most 30 symbols are allowed per robustness request")
        for sym, bars in v.items():
            if len(bars) > 3000:
                raise ValueError(f"Symbol {sym} exceeds 3000 bar limit")
        return v

    @field_validator("stoploss_grid", "take_profit_grid")
    @classmethod
    def _bound_grid(cls, v: list[float]) -> list[float]:
        if len(v) > 8:
            raise ValueError("Grid axis cannot exceed 8 values")
        return v


class ForecastRequest(BaseModel):
    history: list[float] = Field(..., min_length=4, max_length=2000)
    horizon: int = Field(default=7, ge=1, le=90)
    model: str = Field(default="auto", max_length=32)
