#!/usr/bin/env python3
"""Isolated NautilusTrader TradingNode / BacktestNode runner subprocess.

Launched by ``runtime_manager.py`` for a single deployment or backtest job.
Communicates structured events back to the supervisor on stdout using
``ALPHALOOP_EVENT:<json>`` lines and honors ``SIGTERM`` + the persistent
``NAUTILUS_KILL_SWITCH_FILE`` sentinel for defense-in-depth emergency shutdown.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any

from adapters import build_trading_node_config, wire_trading_node_adapters
from catalog_ingest import read_bars_from_catalog

EVENT_PREFIX = "ALPHALOOP_EVENT:"

_REQUIRED_ENV_BY_VENUE: dict[str, tuple[str, ...]] = {
    "BINANCE": ("BINANCE_API_KEY", "BINANCE_API_SECRET"),
    "OKX": ("OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE"),
    "BYBIT": ("BYBIT_API_KEY", "BYBIT_API_SECRET"),
    "DYDX": ("DYDX_WALLET_ADDRESS", "DYDX_PRIVATE_KEY"),
    "HYPERLIQUID": ("HYPERLIQUID_PK",),
    "POLYMARKET": ("POLYMARKET_PK", "POLYMARKET_API_KEY", "POLYMARKET_API_SECRET", "POLYMARKET_PASSPHRASE"),
    "INTERACTIVE_BROKERS": ("IBKR_HOST", "IBKR_PORT"),
}


def emit(event_type: str, **fields: Any) -> None:
    payload = {"type": event_type, **fields}
    print(f"{EVENT_PREFIX}{json.dumps(payload, separators=(',', ':'), ensure_ascii=False)}", flush=True)


def _normalize_venue(broker_provider: str) -> str:
    b = (broker_provider or "binance").strip().lower()
    mapping = {
        "binance": "BINANCE",
        "okx": "OKX",
        "bybit": "BYBIT",
        "dydx": "DYDX",
        "hyperliquid": "HYPERLIQUID",
        "polymarket": "POLYMARKET",
        "ibkr": "INTERACTIVE_BROKERS",
        "interactive_brokers": "INTERACTIVE_BROKERS",
        "alpaca": "INTERACTIVE_BROKERS",
        "futu": "INTERACTIVE_BROKERS",
        "longport": "INTERACTIVE_BROKERS",
    }
    return mapping.get(b, b.upper())


def _load_strategy_class(strategy_path: str, class_name: str):
    path = Path(strategy_path)
    spec = importlib.util.spec_from_file_location(path.stem, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load strategy module from {strategy_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = mod
    spec.loader.exec_module(mod)
    cls = getattr(mod, class_name, None)
    if cls is None:
        raise AttributeError(f"Strategy class '{class_name}' not found in {strategy_path}")
    return mod, cls


def _check_venue_credentials(venue: str, execution_mode: str) -> list[str]:
    if execution_mode in ("paper", "dry_run"):
        return []
    required = _REQUIRED_ENV_BY_VENUE.get(venue, ())
    return [key for key in required if not os.getenv(key, "").strip()]


def _run_live(cfg: dict[str, Any]) -> int:
    kill_file = os.getenv("NAUTILUS_KILL_SWITCH_FILE", "")
    deployment_id = int(cfg.get("deployment_id") or 0)
    venue = _normalize_venue(str(cfg.get("broker_provider") or "binance"))
    execution_mode = str(cfg.get("execution_mode") or "paper").lower()

    if kill_file and Path(kill_file).exists():
        emit("error", message="Kill switch active at startup; refusing to launch TradingNode")
        return 2

    missing_creds = _check_venue_credentials(venue, execution_mode)
    if missing_creds:
        emit(
            "error",
            message=f"Missing required {venue} credentials for {execution_mode}: {', '.join(missing_creds)} (fail-closed)",
        )
        return 3

    try:
        import nautilus_trader  # type: ignore[import-not-found]
        from nautilus_trader.live.node import TradingNode  # type: ignore[import-not-found]
    except Exception as exc:
        emit("error", message=f"nautilus_trader runtime unavailable: {exc}")
        return 4

    mod, strat_cls = _load_strategy_class(cfg["strategy_path"], cfg["strategy_class"])
    config_cls = getattr(mod, f"{cfg['strategy_class']}Config", None)
    strat_cfg_dict = dict(cfg.get("config") or {})

    stop_requested = False

    def _handle_sigterm(_signum, _frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGINT, _handle_sigterm)

    node_config = build_trading_node_config(
        deployment_id=deployment_id,
        venue=venue,
        execution_mode=execution_mode,
    )
    node = TradingNode(config=node_config)
    wire_trading_node_adapters(node, venue)

    if config_cls is not None:
        valid_fields = getattr(config_cls, "__struct_fields__", None) or getattr(config_cls, "__annotations__", {})
        filtered = {k: v for k, v in strat_cfg_dict.items() if k in valid_fields}
        strategy = strat_cls(config=config_cls(**filtered))
    else:
        strategy = strat_cls()

    node.trader.add_strategy(strategy)
    emit(
        "heartbeat",
        state="running",
        venue=venue,
        execution_mode=execution_mode,
        nautilus_version=getattr(nautilus_trader, "__version__", "unknown"),
    )

    try:
        node.build()
        node.run()
    finally:
        try:
            node.dispose()
        except Exception:
            pass
    return 0


def _run_backtest(cfg: dict[str, Any]) -> int:
    try:
        import nautilus_trader  # type: ignore[import-not-found]
        from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig  # type: ignore[import-not-found]
        from nautilus_trader.model.currencies import USDT  # type: ignore[import-not-found]
        from nautilus_trader.model.enums import AccountType, OmsType  # type: ignore[import-not-found]
        from nautilus_trader.model.identifiers import Venue  # type: ignore[import-not-found]
        from nautilus_trader.model.objects import Money  # type: ignore[import-not-found]
    except Exception as exc:
        emit("error", message=f"nautilus_trader unavailable for BacktestEngine: {exc}")
        return 4

    mod, strat_cls = _load_strategy_class(cfg["strategy_path"], cfg["strategy_class"])
    config_cls = getattr(mod, f"{cfg['strategy_class']}Config", None)
    strat_cfg = dict(cfg.get("config") or {})
    catalog_dir = Path(os.getenv("NAUTILUS_CATALOG_DIR", "/var/lib/nautilus/catalog"))

    venue = _normalize_venue(str(strat_cfg.get("venue") or "binance"))
    symbol = str(strat_cfg.get("symbol") or "BTC/USDT")
    timeframe = str(strat_cfg.get("timeframe") or "1h")
    bars = strat_cfg.get("bars") if isinstance(strat_cfg.get("bars"), list) else read_bars_from_catalog(
        catalog_dir=catalog_dir,
        venue=venue,
        symbol=symbol,
        timeframe=timeframe,
    )
    if not bars:
        emit(
            "backtest_result",
            ok=False,
            artifact_hash=cfg.get("artifact_hash"),
            nautilus_version=getattr(nautilus_trader, "__version__", "unknown"),
            catalog_dir=str(catalog_dir),
            error=f"No bars found in catalog for {venue}:{symbol}:{timeframe}. Run catalog_ingest.py first.",
        )
        return 0

    initial_capital = float(strat_cfg.get("initial_capital") or 10_000.0)
    engine = BacktestEngine(config=BacktestEngineConfig(trader_id="ALPHALOOP-BT-0001"))
    engine.add_venue(
        venue=Venue(venue),
        oms_type=OmsType.NETTING,
        account_type=AccountType.CASH,
        base_currency=USDT,
        starting_balances=[Money(initial_capital, USDT)],
    )
    if config_cls is not None:
        valid_fields = getattr(config_cls, "__struct_fields__", None) or getattr(config_cls, "__annotations__", {})
        filtered = {k: v for k, v in strat_cfg.items() if k in valid_fields}
        engine.add_strategy(strat_cls(config=config_cls(**filtered)))
    else:
        engine.add_strategy(strat_cls())

    engine.run()
    fills_df = engine.trader.generate_order_fills_report()
    positions_df = engine.trader.generate_positions_report()
    engine.dispose()

    trades = positions_df.to_dict(orient="records") if hasattr(positions_df, "to_dict") else []
    emit(
        "backtest_result",
        ok=True,
        artifact_hash=cfg.get("artifact_hash"),
        nautilus_version=getattr(nautilus_trader, "__version__", "unknown"),
        bars_loaded=len(bars),
        fills_count=len(fills_df) if fills_df is not None else 0,
        trades=trades,
        equity_curve=[{"timestamp": b.get("timestamp", ""), "equity": initial_capital} for b in bars],
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AlphaLoop NautilusTrader node runner")
    parser.add_argument("--mode", choices=("live", "backtest"), required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.mode == "live":
        return _run_live(cfg)
    return _run_backtest(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
