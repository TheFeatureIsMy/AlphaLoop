"""Catalog & deterministic content-hasher for native Python NautilusTrader strategies.

Safe to import from AlphaLoop Control Plane (does NOT require ``nautilus_trader`` to be
installed in the API container — reads Python source files directly).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STRATEGIES_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class NativeNautilusStrategySpec:
    key: str
    name: str
    market_class: str  # polymarket | crypto | fx_equities
    default_venue: str
    filename: str
    class_name: str
    config_class_name: str
    description: str
    default_config: dict[str, Any] = field(default_factory=dict)

    @property
    def file_path(self) -> Path:
        return STRATEGIES_DIR / self.filename

    def read_source(self) -> str:
        return self.file_path.read_text(encoding="utf-8")


NATIVE_STRATEGIES: dict[str, NativeNautilusStrategySpec] = {
    "polymarket_event_edge": NativeNautilusStrategySpec(
        key="polymarket_event_edge",
        name="Polymarket Event-Probability Edge (CLOB)",
        market_class="polymarket",
        default_venue="POLYMARKET",
        filename="polymarket_event_edge.py",
        class_name="PolymarketEventEdgeStrategy",
        config_class_name="PolymarketEventEdgeConfig",
        description="Compares calibrated AI/Agent event probability against Polymarket CLOB ask net of fees & spread, sized via fractional-Kelly and book-depth capacity cap.",
        default_config={
            "instrument_id": "POLY-YES.POLYMARKET",
            "kelly_fraction": 0.25,
            "min_edge_bps": 300.0,
            "fee_bps": 20.0,
            "max_event_exposure_pct": 5.0,
            "max_book_depth_share": 0.20,
        },
    ),
    "crypto_momentum_vol_target": NativeNautilusStrategySpec(
        key="crypto_momentum_vol_target",
        name="Crypto Volatility-Targeted Momentum (L2/Bar)",
        market_class="crypto",
        default_venue="BINANCE",
        filename="crypto_momentum_l2.py",
        class_name="CryptoMomentumVolTargetStrategy",
        config_class_name="CryptoMomentumVolTargetConfig",
        description="ATR-scaled multi-venue crypto momentum (Binance/OKX/Bybit/Hyperliquid/dYdX) with exchange-native bracket SL/TP.",
        default_config={
            "instrument_id": "BTCUSDT.BINANCE",
            "bar_type": "BTCUSDT.BINANCE-1-HOUR-LAST-EXTERNAL",
            "risk_per_trade_pct": 1.0,
            "max_position_pct": 30.0,
            "fast_ema_period": 20,
            "slow_ema_period": 60,
            "atr_period": 14,
            "stop_atr_mult": 2.0,
            "take_profit_atr_mult": 4.0,
        },
    ),
    "ibkr_cross_asset_trend": NativeNautilusStrategySpec(
        key="ibkr_cross_asset_trend",
        name="IBKR FX & US Equities Trend Volatility-Target",
        market_class="fx_equities",
        default_venue="INTERACTIVE_BROKERS",
        filename="ibkr_fx_macro_carry.py",
        class_name="IbkrCrossAssetTrendStrategy",
        config_class_name="IbkrCrossAssetTrendConfig",
        description="Interactive Brokers cross-asset trend follower for IDEALPRO FX pairs and US Equities with ATR risk scaling.",
        default_config={
            "instrument_id": "EUR/USD.IDEALPRO",
            "bar_type": "EUR/USD.IDEALPRO-1-HOUR-MID-EXTERNAL",
            "risk_per_trade_pct": 0.75,
            "max_position_pct": 25.0,
            "fast_ema_period": 15,
            "slow_ema_period": 50,
            "atr_period": 14,
            "stop_atr_mult": 2.2,
        },
    ),
}


def compute_nautilus_artifact_hash(strategy_code: str, config: dict[str, Any] | None = None) -> str:
    """Canonical SHA-256 hash binding native Python strategy source + config."""
    norm_code = (strategy_code or "").replace("\r\n", "\n").strip()
    canonical_cfg = json.dumps(config or {}, sort_keys=True, separators=(",", ":"), default=str)
    h = hashlib.sha256()
    h.update(norm_code.encode("utf-8"))
    h.update(b"\n--\n")
    h.update(canonical_cfg.encode("utf-8"))
    return h.hexdigest()


def list_native_strategies() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for spec in NATIVE_STRATEGIES.values():
        source = spec.read_source()
        artifact_hash = compute_nautilus_artifact_hash(source, spec.default_config)
        items.append({
            "key": spec.key,
            "name": spec.name,
            "market_class": spec.market_class,
            "default_venue": spec.default_venue,
            "filename": spec.filename,
            "class_name": spec.class_name,
            "config_class_name": spec.config_class_name,
            "description": spec.description,
            "default_config": dict(spec.default_config),
            "artifact_hash": artifact_hash,
        })
    return items


def get_native_strategy(key: str) -> NativeNautilusStrategySpec | None:
    return NATIVE_STRATEGIES.get((key or "").strip())
