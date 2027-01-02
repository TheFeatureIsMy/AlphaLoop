"""NautilusTrader v1.219.0 Venue Adapter Config & Factory Builder.

Supports all 7 AlphaLoop cross-market venues:
  - Crypto CEX: BINANCE, OKX, BYBIT
  - Crypto DEX: DYDX, HYPERLIQUID
  - Prediction Markets: POLYMARKET (CLOB)
  - Multi-Asset Traditional Brokerage: INTERACTIVE_BROKERS (US Equities / FX IDEALPRO / Futures / Options)

Pure config specification (``build_venue_adapter_specs``) is unit-testable without
``nautilus_trader`` installed; ``build_trading_node_config`` & ``wire_trading_node_adapters``
instantiate the actual ``nautilus_trader`` configs & client factories inside the sidecar container.
"""
from __future__ import annotations

import importlib
import os
from typing import Any, Mapping

VENUE_ADAPTER_MODULES: dict[str, dict[str, str]] = {
    "BINANCE": {
        "module": "nautilus_trader.adapters.binance",
        "data_cfg": "BinanceDataClientConfig",
        "exec_cfg": "BinanceExecClientConfig",
        "data_factory": "BinanceLiveDataClientFactory",
        "exec_factory": "BinanceLiveExecClientFactory",
    },
    "OKX": {
        "module": "nautilus_trader.adapters.okx",
        "data_cfg": "OKXDataClientConfig",
        "exec_cfg": "OKXExecClientConfig",
        "data_factory": "OKXLiveDataClientFactory",
        "exec_factory": "OKXLiveExecClientFactory",
    },
    "BYBIT": {
        "module": "nautilus_trader.adapters.bybit",
        "data_cfg": "BybitDataClientConfig",
        "exec_cfg": "BybitExecClientConfig",
        "data_factory": "BybitLiveDataClientFactory",
        "exec_factory": "BybitLiveExecClientFactory",
    },
    "DYDX": {
        "module": "nautilus_trader.adapters.dydx",
        "data_cfg": "DYDXDataClientConfig",
        "exec_cfg": "DYDXExecClientConfig",
        "data_factory": "DYDXLiveDataClientFactory",
        "exec_factory": "DYDXLiveExecClientFactory",
    },
    "HYPERLIQUID": {
        "module": "nautilus_trader.adapters.hyperliquid",
        "data_cfg": "HyperliquidDataClientConfig",
        "exec_cfg": "HyperliquidExecClientConfig",
        "data_factory": "HyperliquidLiveDataClientFactory",
        "exec_factory": "HyperliquidLiveExecClientFactory",
    },
    "POLYMARKET": {
        "module": "nautilus_trader.adapters.polymarket",
        "data_cfg": "PolymarketDataClientConfig",
        "exec_cfg": "PolymarketExecClientConfig",
        "data_factory": "PolymarketLiveDataClientFactory",
        "exec_factory": "PolymarketLiveExecClientFactory",
    },
    "INTERACTIVE_BROKERS": {
        "module": "nautilus_trader.adapters.interactive_brokers",
        "data_cfg": "InteractiveBrokersDataClientConfig",
        "exec_cfg": "InteractiveBrokersExecClientConfig",
        "data_factory": "InteractiveBrokersLiveDataClientFactory",
        "exec_factory": "InteractiveBrokersLiveExecClientFactory",
    },
}


def build_venue_adapter_specs(
    venue: str,
    execution_mode: str,
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Build normalized, safe-by-default adapter kwargs for a given venue & execution mode.

    Automatically enforces ``testnet=True`` / ``is_demo=True`` unless ``execution_mode == 'live'``.
    """
    v = venue.strip().upper()
    if v not in VENUE_ADAPTER_MODULES:
        raise ValueError(f"Unsupported Nautilus venue: {v}")
    e = env if env is not None else os.environ
    is_live = (execution_mode or "paper").strip().lower() == "live"
    is_testnet = not is_live

    if v == "BINANCE":
        common = {
            "api_key": e.get("BINANCE_API_KEY", "").strip() or None,
            "api_secret": e.get("BINANCE_API_SECRET", "").strip() or None,
            "testnet": is_testnet,
        }
        return {"venue": v, "data_kwargs": dict(common), "exec_kwargs": dict(common)}

    if v == "OKX":
        common = {
            "api_key": e.get("OKX_API_KEY", "").strip() or None,
            "api_secret": e.get("OKX_API_SECRET", "").strip() or None,
            "api_passphrase": e.get("OKX_API_PASSPHRASE", "").strip() or None,
            "is_demo": is_testnet,
        }
        return {"venue": v, "data_kwargs": dict(common), "exec_kwargs": dict(common)}

    if v == "BYBIT":
        common = {
            "api_key": e.get("BYBIT_API_KEY", "").strip() or None,
            "api_secret": e.get("BYBIT_API_SECRET", "").strip() or None,
            "testnet": is_testnet,
        }
        return {"venue": v, "data_kwargs": dict(common), "exec_kwargs": dict(common)}

    if v == "DYDX":
        common = {
            "wallet_address": e.get("DYDX_WALLET_ADDRESS", "").strip() or None,
            "is_testnet": is_testnet,
        }
        exec_kw = {
            **common,
            "private_key": e.get("DYDX_PRIVATE_KEY", "").strip() or None,
        }
        return {"venue": v, "data_kwargs": common, "exec_kwargs": exec_kw}

    if v == "HYPERLIQUID":
        common = {"testnet": is_testnet}
        exec_kw = {
            **common,
            "private_key": e.get("HYPERLIQUID_PK", "").strip() or None,
        }
        return {"venue": v, "data_kwargs": common, "exec_kwargs": exec_kw}

    if v == "POLYMARKET":
        # Polymarket CLOB uses Polygon signing key + L2 CLOB API credentials.
        data_kw = {"signature_type": int(e.get("POLYMARKET_SIGNATURE_TYPE", "0") or "0")}
        exec_kw = {
            "private_key": e.get("POLYMARKET_PK", "").strip() or None,
            "api_key": e.get("POLYMARKET_API_KEY", "").strip() or None,
            "api_secret": e.get("POLYMARKET_API_SECRET", "").strip() or None,
            "passphrase": e.get("POLYMARKET_PASSPHRASE", "").strip() or None,
            "funder": e.get("POLYMARKET_FUNDER", "").strip() or None,
            "signature_type": int(e.get("POLYMARKET_SIGNATURE_TYPE", "0") or "0"),
        }
        return {"venue": v, "data_kwargs": data_kw, "exec_kwargs": exec_kw}

    # INTERACTIVE_BROKERS (US Equities, FX IDEALPRO, Futures, Options)
    ib_host = e.get("IBKR_HOST", "ib-gateway").strip() or "ib-gateway"
    # Port 4002 = IB Gateway paper, 4001 = IB Gateway live
    default_port = "4001" if is_live else "4002"
    ib_port = int(e.get("IBKR_PORT", default_port) or default_port)
    ib_client_id = int(e.get("IBKR_CLIENT_ID", "1") or "1")
    common_ib = {
        "ibg_host": ib_host,
        "ibg_port": ib_port,
        "ibg_client_id": ib_client_id,
    }
    exec_ib = {
        **common_ib,
        "account_id": e.get("IBKR_ACCOUNT_ID", "").strip() or None,
    }
    return {"venue": v, "data_kwargs": common_ib, "exec_kwargs": exec_ib}


def _resolve_attr(module_path: str, attr_name: str):
    """Import an adapter class from top-level package or ``.config`` / ``.factories`` submodules."""
    for candidate in (module_path, f"{module_path}.config", f"{module_path}.factories"):
        try:
            mod = importlib.import_module(candidate)
            obj = getattr(mod, attr_name, None)
            if obj is not None:
                return obj
        except ImportError:
            continue
    raise ImportError(f"Could not resolve {attr_name} from {module_path}")


def _filter_supported_kwargs(cls: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    """Filter kwargs to fields accepted by a Nautilus msgspec/dataclass config class."""
    fields = getattr(cls, "__struct_fields__", None) or getattr(cls, "__annotations__", None)
    if not fields:
        return {k: v for k, v in kwargs.items() if v is not None}
    allowed = set(fields)
    return {k: v for k, v in kwargs.items() if k in allowed and v is not None}


def build_trading_node_config(
    *,
    deployment_id: int,
    venue: str,
    execution_mode: str,
    env: Mapping[str, str] | None = None,
):
    """Instantiate a real ``nautilus_trader.config.TradingNodeConfig`` with venue clients."""
    from nautilus_trader.config import TradingNodeConfig  # type: ignore[import-not-found]

    v = venue.strip().upper()
    meta = VENUE_ADAPTER_MODULES[v]
    specs = build_venue_adapter_specs(v, execution_mode, env=env)

    data_cfg_cls = _resolve_attr(meta["module"], meta["data_cfg"])
    exec_cfg_cls = _resolve_attr(meta["module"], meta["exec_cfg"])

    data_cfg = data_cfg_cls(**_filter_supported_kwargs(data_cfg_cls, specs["data_kwargs"]))
    exec_cfg = exec_cfg_cls(**_filter_supported_kwargs(exec_cfg_cls, specs["exec_kwargs"]))

    return TradingNodeConfig(
        trader_id=f"ALPHALOOP-{deployment_id:04d}",
        data_clients={v: data_cfg},
        exec_clients={v: exec_cfg},
    )


def wire_trading_node_adapters(node: Any, venue: str) -> None:
    """Register live data & execution client factories on a ``TradingNode``."""
    v = venue.strip().upper()
    meta = VENUE_ADAPTER_MODULES[v]
    data_factory = _resolve_attr(meta["module"], meta["data_factory"])
    exec_factory = _resolve_attr(meta["module"], meta["exec_factory"])
    node.add_data_client_factory(v, data_factory)
    node.add_exec_client_factory(v, exec_factory)
