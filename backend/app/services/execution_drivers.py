"""Pluggable Execution Engine Drivers & NautilusTrader Sidecar Control Bridge.

Architecture:
- AlphaLoop acts as the unified AI Research, Strategy Studio, Risk Firewall, and Journal Control Plane.
- Concrete order execution & strategy runtime is routed through an ExecutionEngineDriver:
  1. ``native_oms`` (NativeOMSDriver): Lightweight multi-asset polling runner backed by
     LiveDSLStrategyRunner + BrokerExecutionService (with exchange-native bracket SL/TP).
  2. ``nautilus_sidecar`` (NautilusSidecarDriver): Connects over HMAC-SHA256 signed HTTP
     to a per-tenant isolated NautilusTrader TradingNode container for institutional-grade
     event-driven OMS, WebSocket reconnect resilience, and L2/Tick backtest-to-live parity.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Protocol

import aiohttp
from sqlalchemy.orm import Session

from app.config import settings
from app.models.v3_execution import StrategyDeployment, TradeJournalEntry
from app.security.secret_redactor import redact_secrets
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.order_ticket_notifier import normalize_market_id

logger = logging.getLogger(__name__)

SIDECAR_REPLAY_WINDOW_S = 300


# ── HMAC-SHA256 Control-Plane Authentication ─────────────────────────

def sign_sidecar_payload(secret: str, timestamp: str, body: bytes) -> str:
    """Compute hex HMAC-SHA256 over ``{timestamp}.{body}``."""
    mac = hmac.new(secret.encode("utf-8"), digestmod=hashlib.sha256)
    mac.update(timestamp.encode("utf-8"))
    mac.update(b".")
    mac.update(body)
    return mac.hexdigest()


def verify_sidecar_signature(
    secret: str,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    *,
    now_ts: float | None = None,
) -> bool:
    """Verify HMAC-SHA256 signature and replay window (fail-closed if secret empty)."""
    if not secret or not timestamp or not signature:
        return False
    try:
        ts_val = float(timestamp)
    except ValueError:
        return False
    current = time.time() if now_ts is None else now_ts
    if abs(current - ts_val) > SIDECAR_REPLAY_WINDOW_S:
        return False
    expected = sign_sidecar_payload(secret, timestamp, body)
    return hmac.compare_digest(expected, signature.strip().lower())


# ── DSL -> NautilusTrader Strategy Compiler ──────────────────────────

def _safe_class_name(name: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", name or "AlphaLoop")
    joined = "".join(t.capitalize() for t in tokens) or "AlphaLoop"
    if joined[0].isdigit():
        joined = f"Strat{joined}"
    return f"{joined}NautilusStrategy"


def _nautilus_venue_for_broker(broker_provider: str, symbol: str) -> tuple[str, str]:
    """Map AlphaLoop broker + symbol to NautilusTrader (venue, instrument_id)."""
    raw_sym = (symbol or "BTC/USDT").strip().upper()
    broker = (broker_provider or "binance").strip().lower()
    if broker == "okx":
        inst = raw_sym.replace("/", "-")
        if ":" in inst:
            inst = inst.split(":", 1)[0] + "-SWAP"
        return "OKX", f"{inst}.OKX"
    if broker == "bybit":
        clean = raw_sym.replace("/", "").replace(":USDT", "")
        return "BYBIT", f"{clean}.BYBIT"
    if broker == "dydx":
        inst = raw_sym.replace("/", "-").replace(":USD", "")
        return "DYDX", f"{inst}.DYDX"
    if broker == "hyperliquid":
        base = raw_sym.split("/")[0].split("-")[0]
        return "HYPERLIQUID", f"{base}-USD-PERP.HYPERLIQUID"
    if broker == "polymarket":
        # Preserve original hex case for Polymarket CLOB condition/token IDs (e.g. 0xABC...)
        raw_orig = (symbol or "POLY-YES").strip()
        token = raw_orig if raw_orig.upper().endswith(".POLYMARKET") else f"{raw_orig}.POLYMARKET"
        return "POLYMARKET", token
    if broker in ("ibkr", "interactive_brokers", "alpaca", "futu", "longport"):
        # FX pairs (e.g. EUR/USD, USD/JPY) route to IBKR IDEALPRO; US equities to NASDAQ/ARCA.
        if "/" in raw_sym and len(raw_sym.split("/")[0]) == 3 and len(raw_sym.split("/")[1]) == 3:
            return "INTERACTIVE_BROKERS", f"{raw_sym}.IDEALPRO"
        ticker = raw_sym.split(".")[0].replace("/", "")
        return "INTERACTIVE_BROKERS", f"{ticker}.NASDAQ"
    clean = raw_sym.replace("/", "")
    return "BINANCE", f"{clean}.BINANCE"


def _nautilus_bar_spec(timeframe: str) -> str:
    tf = (timeframe or "1h").strip().lower()
    mapping = {
        "1m": "1-MINUTE-LAST-EXTERNAL",
        "5m": "5-MINUTE-LAST-EXTERNAL",
        "15m": "15-MINUTE-LAST-EXTERNAL",
        "30m": "30-MINUTE-LAST-EXTERNAL",
        "1h": "1-HOUR-LAST-EXTERNAL",
        "4h": "4-HOUR-LAST-EXTERNAL",
        "1d": "1-DAY-LAST-EXTERNAL",
    }
    return mapping.get(tf, "1-HOUR-LAST-EXTERNAL")


def compile_dsl_to_nautilus_strategy(
    name: str,
    dsl: dict[str, Any],
    *,
    deployment_id: int | None = None,
    symbols: list[str] | None = None,
    timeframe: str = "1h",
    broker_provider: str = "okx",
    capital_budget: float = 10000.0,
    risk_per_trade_pct: float = 1.0,
    stop_loss_pct: float = 3.0,
    take_profit_pct: float = 6.0,
) -> dict[str, Any]:
    """Compile an AlphaLoop Strategy Rule DSL into a standalone NautilusTrader Strategy module."""
    cls_name = _safe_class_name(name)
    cfg_name = f"{cls_name}Config"
    target_syms = [s.strip().upper() for s in (symbols or dsl.get("symbols") or ["BTC/USDT"]) if str(s).strip()]
    primary_sym = target_syms[0] if target_syms else "BTC/USDT"
    venue, primary_instrument = _nautilus_venue_for_broker(broker_provider, primary_sym)
    bar_spec = _nautilus_bar_spec(timeframe or str(dsl.get("timeframe") or "1h"))

    entry_rules = (dsl.get("entry") or dsl.get("entry_logic") or {}).get("rules") or []
    exit_rules = (dsl.get("exit") or dsl.get("exit_logic") or {}).get("rules") or []

    # Extract common indicator parameters from DSL (defaults sensible if custom)
    rsi_period = 14
    rsi_entry_th = 35.0
    rsi_exit_th = 68.0
    ema_fast = 12
    ema_slow = 26
    for r in entry_rules:
        ind = str(r.get("indicator") or "").lower()
        params = r.get("params") or {}
        if ind == "rsi":
            rsi_period = int(params.get("period", 14))
            if r.get("value") is not None:
                rsi_entry_th = float(r["value"])
        elif ind == "ema":
            ema_fast = int(params.get("fast", params.get("period", 12)))
            ema_slow = int(params.get("slow", 26))
    for r in exit_rules:
        ind = str(r.get("indicator") or "").lower()
        if ind == "rsi" and r.get("value") is not None:
            rsi_exit_th = float(r["value"])

    dsl_json_literal = json.dumps(dsl or {}, ensure_ascii=False, indent=2)
    filename = f"{re.sub(r'[^a-z0-9_]+', '_', cls_name.lower()).strip('_')}.py"

    code = f'''"""Auto-compiled NautilusTrader Strategy generated by AlphaLoop Control Plane.

Source Strategy : {name}
Deployment ID   : {deployment_id if deployment_id is not None else "preview"}
Primary Venue   : {venue} ({primary_instrument})
Bar Type        : {primary_instrument}-{bar_spec}
Risk Budget     : ${capital_budget:,.2f} | {risk_per_trade_pct:.2f}% R / SL -{stop_loss_pct:.2f}% / TP +{take_profit_pct:.2f}%
"""
from __future__ import annotations

import json
import os
from decimal import Decimal

from nautilus_trader.config import StrategyConfig
from nautilus_trader.indicators.average.ema import ExponentialMovingAverage
from nautilus_trader.indicators.rsi import RelativeStrengthIndex
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.enums import OrderSide, TimeInForce
from nautilus_trader.model.events import OrderFilled
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Price, Quantity
from nautilus_trader.trading.strategy import Strategy

ALPHALOOP_SOURCE_DSL = {dsl_json_literal!r}


class {cfg_name}(StrategyConfig, frozen=True):
    instrument_id: str = "{primary_instrument}"
    bar_type: str = "{primary_instrument}-{bar_spec}"
    deployment_id: int = {int(deployment_id or 0)}
    capital_budget: float = {float(capital_budget)}
    risk_per_trade_pct: float = {float(risk_per_trade_pct)}
    stop_loss_pct: float = {float(stop_loss_pct)}
    take_profit_pct: float = {float(take_profit_pct)}
    rsi_period: int = {rsi_period}
    rsi_entry_threshold: float = {rsi_entry_th}
    rsi_exit_threshold: float = {rsi_exit_th}
    ema_fast_period: int = {ema_fast}
    ema_slow_period: int = {ema_slow}


class {cls_name}(Strategy):
    """Event-driven NautilusTrader strategy with native exchange bracket SL/TP protection."""

    def __init__(self, config: {cfg_name}) -> None:
        super().__init__(config)
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        self.bar_type = BarType.from_str(config.bar_type)
        self.rsi = RelativeStrengthIndex(config.rsi_period)
        self.ema_fast = ExponentialMovingAverage(config.ema_fast_period)
        self.ema_slow = ExponentialMovingAverage(config.ema_slow_period)

    def on_start(self) -> None:
        self.instrument = self.cache.instrument(self.instrument_id)
        if self.instrument is None:
            self.log.error(f"Instrument {{self.instrument_id}} not loaded in cache")
            self.stop()
            return
        self.register_indicator_for_bars(self.bar_type, self.rsi)
        self.register_indicator_for_bars(self.bar_type, self.ema_fast)
        self.register_indicator_for_bars(self.bar_type, self.ema_slow)
        self.subscribe_bars(self.bar_type)

    def on_bar(self, bar: Bar) -> None:
        if not (self.rsi.initialized and self.ema_fast.initialized and self.ema_slow.initialized):
            return

        close_px = float(bar.close)
        rsi_val = float(self.rsi.value) * 100.0 if self.rsi.value <= 1.0 else float(self.rsi.value)
        is_flat = self.portfolio.is_flat(self.instrument_id)

        # Entry condition: DSL trend/oscillator gate + native bracket SL/TP order
        if is_flat and (rsi_val <= self.config.rsi_entry_threshold or self.ema_fast.value > self.ema_slow.value):
            sl_dist = max(close_px * (self.config.stop_loss_pct / 100.0), 1e-8)
            risk_usd = self.config.capital_budget * (self.config.risk_per_trade_pct / 100.0)
            raw_qty = min(risk_usd / sl_dist, (self.config.capital_budget * 0.35) / max(close_px, 1e-8))
            qty = self.instrument.make_qty(Decimal(str(round(raw_qty, 6))))
            sl_px = self.instrument.make_price(Decimal(str(round(close_px * (1.0 - self.config.stop_loss_pct / 100.0), 6))))
            tp_px = self.instrument.make_price(Decimal(str(round(close_px * (1.0 + self.config.take_profit_pct / 100.0), 6))))

            bracket = self.order_factory.bracket(
                instrument_id=self.instrument_id,
                order_side=OrderSide.BUY,
                quantity=qty,
                sl_trigger_price=sl_px,
                tp_price=tp_px,
                time_in_force=TimeInForce.GTC,
            )
            self.submit_order_list(bracket)
            self.log.info(f"[AlphaLoop] Submitted native bracket BUY {{qty}} @ ~{{close_px}} SL={{sl_px}} TP={{tp_px}}")
            return

        # Exit condition when holding open position
        if not is_flat and (rsi_val >= self.config.rsi_exit_threshold and self.ema_fast.value < self.ema_slow.value):
            self.close_all_positions(self.instrument_id)
            self.log.info(f"[AlphaLoop] Signal exit triggered on {{self.instrument_id}} @ {{close_px}}")

    def on_order_filled(self, event: OrderFilled) -> None:
        # Telemetry hook picked up by sidecar daemon to sync fills back to AlphaLoop Journal
        self.log.info(
            json.dumps(
                {{
                    "alphaloop_fill": True,
                    "deployment_id": self.config.deployment_id,
                    "order_id": str(event.client_order_id),
                    "symbol": str(event.instrument_id),
                    "side": str(event.order_side).lower(),
                    "qty": float(event.last_qty),
                    "price": float(event.last_px),
                }}
            )
        )

    def on_stop(self) -> None:
        self.cancel_all_orders(self.instrument_id)
        self.unsubscribe_bars(self.bar_type)
'''

    return {
        "class_name": cls_name,
        "config_class_name": cfg_name,
        "filename": filename,
        "venue": venue,
        "primary_instrument": primary_instrument,
        "bar_type": f"{primary_instrument}-{bar_spec}",
        "code": code,
    }


# ── Driver Protocol & Implementations ────────────────────────────────

class ExecutionEngineDriver(Protocol):
    driver_name: str

    async def deploy(self, db: Session, deployment: StrategyDeployment) -> dict[str, Any]: ...
    async def control(self, db: Session, deployment: StrategyDeployment, action: str) -> dict[str, Any]: ...
    async def health(self, tenant_id: int | None = None) -> dict[str, Any]: ...


class NativeOMSDriver:
    """Default lightweight multi-asset polling driver backed by LiveDSLStrategyRunner."""

    driver_name = "native_oms"

    async def deploy(self, db: Session, deployment: StrategyDeployment) -> dict[str, Any]:
        deployment.engine_driver = self.driver_name
        deployment.status = "active"
        deployment.sidecar_metadata = {
            "driver": self.driver_name,
            "bracket_protection": "exchange_native_where_supported",
            "activated_at": datetime.now(timezone.utc).isoformat(),
        }
        db.flush()
        return {"driver": self.driver_name, "status": "active", "synced": True}

    async def control(self, db: Session, deployment: StrategyDeployment, action: str) -> dict[str, Any]:
        if action == "pause":
            deployment.status = "paused"
            return {"driver": self.driver_name, "action": "paused"}
        if action == "resume":
            deployment.status = "active"
            deployment.last_error = None
            return {"driver": self.driver_name, "action": "resumed"}
        if action == "stop":
            deployment.status = "stopped"
            return {"driver": self.driver_name, "action": "stopped"}
        if action == "run-now":
            ev = await LiveDSLStrategyRunner().evaluate_deployment(db, deployment, dry_evaluate=False)
            return {"driver": self.driver_name, "action": "run-now", "evaluation": ev}
        raise ValueError(f"Unsupported deployment action: {action}")

    async def health(self, tenant_id: int | None = None) -> dict[str, Any]:
        return {
            "driver": self.driver_name,
            "label": "AlphaLoop Native OMS（轻量多资产引擎）",
            "status": "online",
            "healthy": True,
            "best_for": "模拟盘、低频跨市场策略（Crypto / 美股 / 港股 / A股）、交易所端原生止盈止损挂单",
            "bracket_support": {
                "okx": "exchange_native (attachAlgoOrds)",
                "alpaca": "exchange_native (order_class=bracket/oto)",
                "futu": "broker_bridge / control_plane_managed",
                "paper": "ledger_native",
            },
        }


class NautilusSidecarDriver:
    """Per-tenant isolated NautilusTrader TradingNode sidecar execution driver."""

    driver_name = "nautilus_sidecar"

    def _resolve_endpoint(self, tenant_id: int | None = None) -> tuple[str, str]:
        base = (settings.nautilus_sidecar_url or "").strip().rstrip("/")
        secret = (settings.nautilus_sidecar_secret or "").strip()
        # Allow optional template "{tenant_id}" for per-tenant k8s/docker DNS isolation
        if base and "{tenant_id}" in base:
            base = base.replace("{tenant_id}", str(tenant_id or 0))
        return base, secret

    async def _call_sidecar(
        self,
        method: str,
        path: str,
        *,
        tenant_id: int | None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        base, secret = self._resolve_endpoint(tenant_id)
        if not base:
            raise RuntimeError("NAUTILUS_SIDECAR_URL is not configured")
        if not secret:
            raise RuntimeError("NAUTILUS_SIDECAR_SECRET is not configured (fail-closed)")

        body_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8") if payload is not None else b""
        ts = str(int(time.time()))
        sig = sign_sidecar_payload(secret, ts, body_bytes)
        headers = {
            "Content-Type": "application/json",
            "X-AlphaLoop-Tenant-Id": str(tenant_id if tenant_id is not None else 0),
            "X-AlphaLoop-Timestamp": ts,
            "X-AlphaLoop-Signature": sig,
        }
        timeout = aiohttp.ClientTimeout(total=max(2.0, float(settings.nautilus_sidecar_timeout_s)))
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.request(method, f"{base}{path}", data=body_bytes if payload is not None else None, headers=headers) as resp:
                txt = await resp.text()
                if resp.status >= 400:
                    raise RuntimeError(f"Sidecar HTTP {resp.status}: {redact_secrets(txt)[:200]}")
                return json.loads(txt) if txt.strip() else {"ok": True}

    def build_bundle(self, deployment: StrategyDeployment) -> dict[str, Any]:
        from app.services.backtest_robustness_service import compute_nautilus_artifact_hash

        snap = deployment.dsl_snapshot if isinstance(deployment.dsl_snapshot, dict) else {}
        primary_sym = (deployment.symbols or ["BTC/USDT"])[0]
        venue, instrument_id = _nautilus_venue_for_broker(deployment.broker_provider or "binance", primary_sym)
        bar_spec = _nautilus_bar_spec(deployment.timeframe or "1h")
        bar_type = f"{instrument_id}-{bar_spec}"
        tid = deployment.tenant_id or 0
        compose_cmd = (
            f"TENANT_ID={tid} NAUTILUS_SIDECAR_SECRET=<your-hmac-secret> "
            f"docker compose -f docker-compose.nautilus.yml up -d --build"
        )

        # First-class native Python Nautilus Strategy path (preferred over legacy DSL transpiler)
        native_key = str(snap.get("nautilus_strategy_key") or "").strip()
        native_code = str(snap.get("nautilus_strategy_code") or "").strip()
        native_class = str(snap.get("nautilus_strategy_class") or "").strip()
        native_filename = str(snap.get("nautilus_strategy_filename") or "").strip()
        native_cfg = dict(snap.get("nautilus_config") or {})

        if native_key and not native_code:
            try:
                import os as _os
                import sys as _sys
                from pathlib import Path as _Path

                here = _Path(__file__).resolve()
                for base in (
                    _Path(_os.getenv("NAUTILUS_STRATEGIES_ROOT", "")),
                    here.parents[2],  # /app inside backend Docker container
                    here.parents[3],  # repository root in local dev / CI
                ):
                    if str(base) and (base / "nautilus_strategies" / "registry.py").exists():
                        if str(base) not in _sys.path:
                            _sys.path.insert(0, str(base))
                        break
                from nautilus_strategies.registry import get_native_strategy

                spec = get_native_strategy(native_key)
                if spec is not None:
                    native_code = spec.read_source()
                    native_class = native_class or spec.class_name
                    native_filename = native_filename or spec.filename
                    merged_cfg = dict(spec.default_config)
                    merged_cfg.update(native_cfg)
                    native_cfg = merged_cfg
            except Exception as exc:
                logger.warning("Failed to load native Nautilus strategy '%s': %s", native_key, exc)

        if native_code and native_class:
            native_cfg.setdefault("deployment_id", deployment.id)
            native_cfg.setdefault("instrument_id", instrument_id)
            artifact_hash = compute_nautilus_artifact_hash(native_code, native_cfg)
            return {
                "deployment_id": deployment.id,
                "tenant_id": tid,
                "engine_driver": self.driver_name,
                "strategy_source": "nautilus_native",
                "strategy_key": native_key or None,
                "strategy_filename": native_filename or f"{native_class.lower()}.py",
                "strategy_class": native_class,
                "artifact_hash": artifact_hash,
                "venue": venue,
                "instrument_id": str(native_cfg.get("instrument_id") or instrument_id),
                "bar_type": str(native_cfg.get("bar_type") or bar_type),
                "config": native_cfg,
                "strategy_code": native_code,
                "launch_command": compose_cmd,
            }

        # Deprecated fallback: legacy DSL transpiler (kept only for backward compatibility)
        compiled = compile_dsl_to_nautilus_strategy(
            deployment.name,
            snap,
            deployment_id=deployment.id,
            symbols=deployment.symbols or [],
            timeframe=deployment.timeframe or "1h",
            broker_provider=deployment.broker_provider or "okx",
            capital_budget=float(deployment.capital_budget or 10000.0),
            risk_per_trade_pct=float(deployment.risk_per_trade_pct or 1.0),
            stop_loss_pct=float(deployment.stop_loss_pct or 3.0),
            take_profit_pct=float(deployment.take_profit_pct or 6.0),
        )
        legacy_cfg = {
            "instrument_id": compiled["primary_instrument"],
            "bar_type": compiled["bar_type"],
            "capital_budget": deployment.capital_budget,
            "risk_per_trade_pct": deployment.risk_per_trade_pct,
            "stop_loss_pct": deployment.stop_loss_pct,
            "take_profit_pct": deployment.take_profit_pct,
        }
        return {
            "deployment_id": deployment.id,
            "tenant_id": tid,
            "engine_driver": self.driver_name,
            "strategy_source": "dsl_transpiled_deprecated",
            "strategy_key": None,
            "strategy_filename": compiled["filename"],
            "strategy_class": compiled["class_name"],
            "artifact_hash": compute_nautilus_artifact_hash(compiled["code"], legacy_cfg),
            "venue": compiled["venue"],
            "instrument_id": compiled["primary_instrument"],
            "bar_type": compiled["bar_type"],
            "config": legacy_cfg,
            "strategy_code": compiled["code"],
            "launch_command": compose_cmd,
        }

    async def deploy(self, db: Session, deployment: StrategyDeployment) -> dict[str, Any]:
        bundle = self.build_bundle(deployment)
        base, secret = self._resolve_endpoint(deployment.tenant_id)
        meta: dict[str, Any] = {
            "driver": self.driver_name,
            "strategy_source": bundle["strategy_source"],
            "strategy_key": bundle.get("strategy_key"),
            "strategy_class": bundle["strategy_class"],
            "strategy_filename": bundle["strategy_filename"],
            "artifact_hash": bundle["artifact_hash"],
            "venue": bundle["venue"],
            "instrument_id": bundle["instrument_id"],
            "bar_type": bundle["bar_type"],
        }
        if not base or not secret:
            # Fail-closed: never silently fall back to native_oms or fake a live sidecar
            deployment.status = "paused"
            deployment.last_error = (
                "NautilusTrader Sidecar 未配置或离线（需配置 NAUTILUS_SIDECAR_URL 与 NAUTILUS_SIDECAR_SECRET 并启动容器；策略包已就绪）"
            )
            meta["sidecar_status"] = "offline_awaiting_container"
            deployment.sidecar_metadata = meta
            db.flush()
            return {"driver": self.driver_name, "status": "sidecar_offline", "synced": False, "meta": meta}

        try:
            res = await self._call_sidecar(
                "POST",
                "/v1/deployments",
                tenant_id=deployment.tenant_id,
                payload={
                    "deployment_id": deployment.id,
                    "tenant_id": deployment.tenant_id,
                    "name": deployment.name,
                    "broker_provider": deployment.broker_provider,
                    "execution_mode": deployment.execution_mode,
                    "strategy_source": bundle["strategy_source"],
                    "strategy_filename": bundle["strategy_filename"],
                    "strategy_class": bundle["strategy_class"],
                    "strategy_code": bundle["strategy_code"],
                    "config": bundle["config"],
                },
            )
            deployment.status = "active"
            deployment.last_error = None
            meta["sidecar_status"] = str(res.get("status") or "running")
            meta["synced_at"] = datetime.now(timezone.utc).isoformat()
            deployment.sidecar_metadata = meta
            db.flush()
            return {"driver": self.driver_name, "status": "active", "synced": True, "remote": res}
        except Exception as exc:
            err = redact_secrets(str(exc))[:240]
            deployment.status = "paused"
            deployment.last_error = f"Nautilus Sidecar 同步失败: {err}"
            meta["sidecar_status"] = "sync_error"
            deployment.sidecar_metadata = meta
            db.flush()
            return {"driver": self.driver_name, "status": "sidecar_error", "synced": False, "error": err}

    async def control(self, db: Session, deployment: StrategyDeployment, action: str) -> dict[str, Any]:
        if action == "run-now":
            # For Nautilus sidecar, "run-now" re-pushes / syncs the deployment state with the TradingNode
            return await self.deploy(db, deployment)

        target_status = {"pause": "paused", "resume": "active", "stop": "stopped"}.get(action)
        if not target_status:
            raise ValueError(f"Unsupported deployment action: {action}")

        base, secret = self._resolve_endpoint(deployment.tenant_id)
        meta = dict(deployment.sidecar_metadata or {})
        if base and secret:
            try:
                remote = await self._call_sidecar(
                    "POST",
                    f"/v1/deployments/{deployment.id}/{action}",
                    tenant_id=deployment.tenant_id,
                    payload={"deployment_id": deployment.id, "action": action},
                )
                meta["sidecar_status"] = str(remote.get("status") or target_status)
                meta["last_control_at"] = datetime.now(timezone.utc).isoformat()
                deployment.last_error = None
            except Exception as exc:
                err = redact_secrets(str(exc))[:240]
                meta["sidecar_status"] = "unreachable"
                deployment.last_error = f"Nautilus Sidecar 控制失败: {err}"
                if action == "resume":
                    deployment.status = "paused"
                    deployment.sidecar_metadata = meta
                    return {"driver": self.driver_name, "action": action, "synced": False, "error": err}
        else:
            meta["sidecar_status"] = "offline_awaiting_container"
            if action == "resume":
                deployment.status = "paused"
                deployment.last_error = "Nautilus Sidecar 未配置，无法启动远端实盘容器"
                deployment.sidecar_metadata = meta
                return {"driver": self.driver_name, "action": action, "synced": False}

        deployment.status = target_status
        deployment.sidecar_metadata = meta
        return {"driver": self.driver_name, "action": action, "status": target_status}

    async def health(self, tenant_id: int | None = None) -> dict[str, Any]:
        base, secret = self._resolve_endpoint(tenant_id)
        configured = bool(base and secret)
        healthy = False
        detail = "未配置 NAUTILUS_SIDECAR_URL / NAUTILUS_SIDECAR_SECRET（仍支持一键编译并下载 Nautilus 策略与容器包）"
        remote_info: dict[str, Any] = {}
        if configured:
            try:
                remote_info = await self._call_sidecar("GET", "/v1/health", tenant_id=tenant_id)
                healthy = bool(remote_info.get("ok", True))
                detail = f"已连接每租户 NautilusTrader Sidecar ({remote_info.get('nautilus_version', 'ready')})"
            except Exception as exc:
                detail = f"Sidecar 离线: {redact_secrets(str(exc))[:140]}"
        return {
            "driver": self.driver_name,
            "label": "NautilusTrader Sidecar v2（全市场事件驱动实盘与高保真回测引擎）",
            "status": "online" if healthy else ("offline" if configured else "standby_bundle_ready"),
            "configured": configured,
            "healthy": healthy,
            "detail": detail,
            "best_for": "Crypto（Binance/OKX/Bybit/Hyperliquid/dYdX）+ IBKR（美股/外汇/期货/期权）+ Polymarket CLOB：原生 Python Strategy 一等公民、L2 同构回测与实盘",
            "remote": remote_info,
        }

    async def emergency_stop(
        self,
        *,
        reason: str = "emergency_stop",
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        """Propagate AlphaLoop emergency stop into NautilusTrader Sidecar v2."""
        base, secret = self._resolve_endpoint(tenant_id)
        if not base or not secret:
            return {"configured": False, "reached": False, "halted": False, "reason": "sidecar_not_configured"}
        try:
            res = await self._call_sidecar(
                "POST",
                "/v1/emergency/stop",
                tenant_id=tenant_id,
                payload={"reason": reason or "emergency_stop"},
            )
            return {"configured": True, "reached": True, "halted": bool(res.get("halted", True)), "remote": res}
        except Exception as exc:
            err = redact_secrets(str(exc))[:240]
            logger.error("Failed to propagate emergency stop to Nautilus sidecar: %s", err)
            return {"configured": True, "reached": False, "halted": False, "error": err}

    async def emergency_resume(
        self,
        *,
        reason: str = "manual_resume",
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        """Clear emergency halt on NautilusTrader Sidecar v2 (does not auto-restart nodes)."""
        base, secret = self._resolve_endpoint(tenant_id)
        if not base or not secret:
            return {"configured": False, "reached": False, "halted": False}
        try:
            res = await self._call_sidecar(
                "POST",
                "/v1/emergency/resume",
                tenant_id=tenant_id,
                payload={"reason": reason or "manual_resume"},
            )
            return {"configured": True, "reached": True, "halted": bool(res.get("halted", False)), "remote": res}
        except Exception as exc:
            err = redact_secrets(str(exc))[:240]
            logger.warning("Failed to propagate emergency resume to Nautilus sidecar: %s", err)
            return {"configured": True, "reached": False, "error": err}

    async def run_backtest(
        self,
        *,
        strategy_filename: str,
        strategy_class: str,
        strategy_code: str,
        config: dict[str, Any] | None = None,
        cost_multipliers: list[float] | None = None,
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        """Dispatch a BacktestNode job to Nautilus Sidecar v2."""
        return await self._call_sidecar(
            "POST",
            "/v1/backtests",
            tenant_id=tenant_id,
            payload={
                "strategy_filename": strategy_filename,
                "strategy_class": strategy_class,
                "strategy_code": strategy_code,
                "config": config or {},
                "cost_multipliers": cost_multipliers or [1.0, 2.0, 3.0],
            },
        )


def ingest_sidecar_fill(
    db: Session,
    *,
    tenant_id: int | None,
    deployment_id: int,
    order_id: str,
    symbol: str,
    side: str,
    qty: float,
    price: float,
    realized_pnl: float = 0.0,
    exit_price: float | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Record a verified fill pushed from a tenant's NautilusTrader Sidecar into AlphaLoop."""
    dep = db.get(StrategyDeployment, deployment_id)
    if dep is None or dep.tenant_id != tenant_id:
        raise LookupError("Deployment not found for tenant")

    now = datetime.now(timezone.utc)
    dep.total_orders = int(dep.total_orders or 0) + 1
    dep.realized_pnl = round(float(dep.realized_pnl or 0.0) + float(realized_pnl or 0.0), 4)
    dep.last_evaluated_at = now
    dep.last_signal = f"nautilus_fill:{side}:{symbol}"
    meta = dict(dep.sidecar_metadata or {})
    meta["last_fill_at"] = now.isoformat()
    meta["last_order_id"] = order_id
    dep.sidecar_metadata = meta

    clean_sym = symbol.strip().upper()
    trade_ref = f"nautilus:{deployment_id}:{order_id}"
    entry = (
        db.query(TradeJournalEntry)
        .filter(TradeJournalEntry.tenant_id == tenant_id, TradeJournalEntry.trade_ref == trade_ref)
        .first()
    )
    if entry is None:
        entry = TradeJournalEntry(
            tenant_id=tenant_id,
            trade_ref=trade_ref,
            account_mode=dep.execution_mode or "live",
            symbol=clean_sym,
            market=normalize_market_id(None, clean_sym),
            side="long" if side.lower() in ("buy", "long") else "short",
            entry_price=float(price),
            exit_price=float(exit_price) if exit_price is not None else None,
            pnl_usd=float(realized_pnl or 0.0),
            setup_tag=f"nautilus:{dep.name[:40]}",
            notes=notes or f"NautilusTrader Sidecar fill qty={qty} @ {price}",
            closed_at=now,
        )
        db.add(entry)
    else:
        entry.pnl_usd = float(realized_pnl or entry.pnl_usd or 0.0)
        if exit_price is not None:
            entry.exit_price = float(exit_price)
        entry.updated_at = now

    db.flush()
    return {
        "recorded": True,
        "deployment_id": dep.id,
        "trade_ref": trade_ref,
        "total_orders": dep.total_orders,
        "realized_pnl": dep.realized_pnl,
    }


class ExecutionDriverRegistry:
    """Registry resolving execution driver implementations by name."""

    def __init__(self) -> None:
        self._drivers: dict[str, NativeOMSDriver | NautilusSidecarDriver] = {
            "native_oms": NativeOMSDriver(),
            "nautilus_sidecar": NautilusSidecarDriver(),
        }

    def get(self, name: str | None) -> NativeOMSDriver | NautilusSidecarDriver:
        key = (name or "native_oms").strip().lower()
        return self._drivers.get(key, self._drivers["native_oms"])

    async def status_overview(self, tenant_id: int | None = None) -> dict[str, Any]:
        native = await self._drivers["native_oms"].health(tenant_id=tenant_id)
        nautilus = await self._drivers["nautilus_sidecar"].health(tenant_id=tenant_id)
        return {
            "default_driver": "native_oms",
            "drivers": [native, nautilus],
        }


execution_driver_registry = ExecutionDriverRegistry()
