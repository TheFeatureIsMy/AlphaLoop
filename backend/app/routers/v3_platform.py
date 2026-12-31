"""AlphaLoop V3 Unified Platform API Router.

Provides:
- Managed Multi-Asset DSL Strategy Deployments (/api/v2/execution/deployments)
- Institutional R-Multiple Position Sizer (/api/v2/brokers/position-size)
- Portfolio Equity Curve, Correlation Matrix & Trading Journal (/api/v2/journal/*)
- Custom Price/Indicator/Drawdown Alert Rules (/api/v2/alerts-v2/*)
- Backtest IS/OOS Robustness & 2D Parameter Grid + Python Export (/api/v2/backtest/robustness, /export-python)
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.v3_execution import PriceAlertRule, StrategyDeployment, TradeJournalEntry
from app.security.deps import get_current_tenant_id, parse_tenant_int, require_trader_role
from app.services.alert_engine_service import AlertEngineService
from app.services.backtest_robustness_service import export_dsl_to_python, run_robustness_suite
from app.services.execution_drivers import (
    NautilusSidecarDriver,
    execution_driver_registry,
    ingest_sidecar_fill,
    verify_sidecar_signature,
)
from app.services.live_dsl_runner import LiveDSLStrategyRunner
from app.services.order_ticket_notifier import normalize_market_id
from app.services.portfolio_journal_service import PortfolioJournalService
from app.services.position_sizer import compute_position_size
from app.services.providers.categories.cex.paper import PaperBrokerService

router = APIRouter(tags=["alphaloop-v3"])


# ── Schemas ──────────────────────────────────────────────────────────

class DeploymentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    strategy_id: str | None = None
    strategy_version_id: str | None = None
    dsl: dict[str, Any] = Field(default_factory=dict)
    symbols: list[str] = Field(default_factory=lambda: ["BTC/USDT"])
    timeframe: str = Field(default="1h", max_length=16)
    broker_provider: Literal["paper", "okx", "alpaca", "futu", "longport", "qmt_bridge"] = "paper"
    execution_mode: Literal["paper", "broker_demo", "live"] = "paper"
    engine_driver: Literal["native_oms", "nautilus_sidecar"] = "native_oms"
    capital_budget: float = Field(default=10000.0, gt=0)
    risk_per_trade_pct: float = Field(default=1.0, gt=0, le=15.0)
    max_open_positions: int = Field(default=3, ge=1, le=20)
    stop_loss_pct: float = Field(default=3.0, gt=0.1, le=50.0)
    take_profit_pct: float = Field(default=6.0, gt=0.2, le=200.0)


class PositionSizeRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell", "long", "short"] = "buy"
    entry_price: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    account_equity: float = Field(gt=0)
    risk_pct: float = Field(default=1.0, gt=0, le=25.0)
    leverage: float = Field(default=1.0, ge=1.0, le=50.0)
    max_position_pct: float = Field(default=35.0, ge=1.0, le=100.0)
    hk_lot_size: int = Field(default=100, ge=1, le=100000)


class JournalEntryUpsertRequest(BaseModel):
    trade_ref: str = Field(min_length=1, max_length=96)
    account_mode: Literal["paper", "broker_demo", "live"] = "paper"
    symbol: str = Field(min_length=1, max_length=32)
    side: str = "long"
    entry_price: float = 0.0
    exit_price: float | None = None
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0
    r_multiple: float | None = None
    mfe_pct: float | None = None
    mae_pct: float | None = None
    setup_tag: str | None = Field(default=None, max_length=64)
    mistake_tags: list[str] = Field(default_factory=list)
    notes: str = ""
    linked_research_run_id: int | None = None


class PriceAlertCreateRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    condition_type: Literal[
        "price_above",
        "price_below",
        "change_pct_above",
        "change_pct_below",
        "rsi_below",
        "rsi_above",
        "drawdown_above",
    ]
    threshold: float
    channels: list[str] = Field(default_factory=lambda: ["inbox"])
    note: str = Field(default="", max_length=256)
    cooldown_minutes: int = Field(default=30, ge=1, le=1440)


class PriceAlertUpdateRequest(BaseModel):
    enabled: bool | None = None
    threshold: float | None = None
    channels: list[str] | None = None
    note: str | None = None
    cooldown_minutes: int | None = None


class RobustnessRequest(BaseModel):
    dsl: dict[str, Any]
    symbols: list[str] | None = None
    timeframe: str | None = None
    initial_capital: float = Field(default=10000.0, gt=0)
    max_open_trades: int = Field(default=4, ge=1, le=20)
    fee: float = Field(default=0.001, ge=0, le=0.05)
    slippage_bps: float = Field(default=5.0, ge=0, le=100.0)
    is_ratio: float = Field(default=0.7, ge=0.5, le=0.85)
    stoploss_grid: list[float] | None = None
    take_profit_grid: list[float] | None = None
    allow_offline_benchmark: bool = False


class ExportPythonRequest(BaseModel):
    name: str = "AlphaLoopStrategy"
    dsl: dict[str, Any]


class PaperAccountResetRequest(BaseModel):
    starting_equity: float = Field(default=100_000.0, ge=100.0, le=100_000_000.0)
    clear_positions: bool = False


class DeploymentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    dsl: dict[str, Any] | None = None
    timeframe: str | None = Field(default=None, max_length=16)
    capital_budget: float | None = Field(default=None, gt=0)
    risk_per_trade_pct: float | None = Field(default=None, gt=0, le=20.0)
    max_open_positions: int | None = Field(default=None, ge=1, le=50)
    stop_loss_pct: float | None = Field(default=None, gt=0, le=50.0)
    take_profit_pct: float | None = Field(default=None, gt=0, le=500.0)
    strategy_id: str | None = None
    strategy_version_id: str | None = None


class SidecarFillCallbackRequest(BaseModel):
    tenant_id: int | None = None
    deployment_id: int
    order_id: str = Field(min_length=1, max_length=96)
    symbol: str = Field(min_length=1, max_length=48)
    side: Literal["buy", "sell", "long", "short"]
    qty: float = Field(gt=0)
    price: float = Field(gt=0)
    realized_pnl: float = 0.0
    exit_price: float | None = None
    notes: str = ""


def _compute_paper_ledger_stats(
    db: Session,
    tenant_id: int | None,
    deployments: list[StrategyDeployment],
) -> dict[int, dict[str, Any]]:
    """Aggregate single-source-of-truth realized/unrealized PnL and win rate from PaperSignalPosition."""
    paper_ids = [d.id for d in deployments if (d.execution_mode or "paper") == "paper"]
    if not paper_ids:
        return {}
    from app.domain.paper_signal import PaperSignalPosition

    q = db.query(
        PaperSignalPosition.source_type,
        PaperSignalPosition.status,
        PaperSignalPosition.pnl_usdt,
    ).filter(PaperSignalPosition.source_type.like("deployment:%"))
    if tenant_id is not None:
        q = q.filter(PaperSignalPosition.tenant_id == tenant_id)
    else:
        q = q.filter(PaperSignalPosition.tenant_id.is_(None))

    id_set = set(paper_ids)
    agg: dict[int, dict[str, Any]] = {
        did: {"realized": 0.0, "unrealized": 0.0, "open_cnt": 0, "closed_cnt": 0, "wins": 0}
        for did in paper_ids
    }
    for src, st, pnl in q.all():
        parts = str(src or "").split(":", 2)
        if len(parts) < 2:
            continue
        try:
            did = int(parts[1])
        except ValueError:
            continue
        if did not in id_set:
            continue
        p = float(pnl or 0.0)
        bucket = agg[did]
        if st == "closed":
            bucket["realized"] += p
            bucket["closed_cnt"] += 1
            if p > 0:
                bucket["wins"] += 1
        elif st == "open":
            bucket["unrealized"] += p
            bucket["open_cnt"] += 1

    out: dict[int, dict[str, Any]] = {}
    for did, b in agg.items():
        if b["closed_cnt"] == 0 and b["open_cnt"] == 0:
            continue
        realized = round(b["realized"], 2)
        unrealized = round(b["unrealized"], 2)
        wr = round(b["wins"] / b["closed_cnt"] * 100.0, 1) if b["closed_cnt"] > 0 else None
        out[did] = {
            "realized_pnl": realized,
            "unrealized_pnl": unrealized,
            "total_pnl": round(realized + unrealized, 2),
            "open_positions_count": b["open_cnt"],
            "closed_trades_count": b["closed_cnt"],
            "win_rate": wr,
        }
    return out


def _serialize_deployment(
    d: StrategyDeployment,
    paper_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dsl = d.dsl_snapshot if isinstance(d.dsl_snapshot, dict) else {}
    univ = dsl.get("universe") if isinstance(dsl.get("universe"), dict) else {}
    universe_mode = str(univ.get("mode") or "explicit")
    engine_profile = str(dsl.get("engine_profile") or "").strip() or None
    raw_top_k = univ.get("top_k")
    universe_top_k = (
        int(raw_top_k)
        if isinstance(raw_top_k, (int, float)) and not isinstance(raw_top_k, bool) and math.isfinite(raw_top_k)
        else None
    )
    eff_realized = (
        float(paper_stats["realized_pnl"])
        if paper_stats is not None and int(paper_stats.get("closed_trades_count") or 0) > 0
        else float(d.realized_pnl or 0.0)
    )
    eff_unrealized = float(paper_stats["unrealized_pnl"]) if paper_stats is not None else 0.0
    eff_total_pnl = round(eff_realized + eff_unrealized, 2)
    return {
        "id": d.id,
        "name": d.name,
        "strategy_id": d.strategy_id,
        "strategy_version_id": d.strategy_version_id,
        "symbols": d.symbols or [],
        "universe_mode": universe_mode,
        "universe_top_k": universe_top_k,
        "engine_profile": engine_profile,
        "timeframe": d.timeframe,
        "broker_provider": d.broker_provider,
        "execution_mode": d.execution_mode,
        "engine_driver": d.engine_driver or "native_oms",
        "sidecar_metadata": d.sidecar_metadata or {},
        "status": d.status,
        "capital_budget": d.capital_budget,
        "risk_per_trade_pct": d.risk_per_trade_pct,
        "max_open_positions": d.max_open_positions,
        "stop_loss_pct": d.stop_loss_pct,
        "take_profit_pct": d.take_profit_pct,
        "last_evaluated_at": d.last_evaluated_at.isoformat() if d.last_evaluated_at else None,
        "last_signal": d.last_signal,
        "last_error": d.last_error,
        "total_orders": d.total_orders,
        "realized_pnl": round(eff_realized, 2),
        "unrealized_pnl": round(eff_unrealized, 2),
        "total_pnl": eff_total_pnl,
        "open_positions_count": int(paper_stats["open_positions_count"]) if paper_stats is not None else 0,
        "closed_trades_count": int(paper_stats["closed_trades_count"]) if paper_stats is not None else 0,
        "win_rate": paper_stats["win_rate"] if paper_stats is not None else None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


def _serialize_alert(r: PriceAlertRule) -> dict[str, Any]:
    return {
        "id": r.id,
        "symbol": r.symbol,
        "market": r.market,
        "condition_type": r.condition_type,
        "threshold": r.threshold,
        "channels": r.channels or ["inbox"],
        "note": r.note or "",
        "enabled": bool(r.enabled),
        "cooldown_minutes": r.cooldown_minutes,
        "last_triggered_at": r.last_triggered_at.isoformat() if r.last_triggered_at else None,
        "last_observed_value": r.last_observed_value,
        "trigger_count": int(r.trigger_count or 0),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


# ── 1. Managed Multi-Asset Strategy Deployments ──────────────────────

@router.get("/api/v2/execution/drivers")
async def get_execution_drivers_status(
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    return await execution_driver_registry.status_overview(tenant_id=tid)


@router.get("/api/v2/execution/deployments")
def list_deployments(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    q = db.query(StrategyDeployment)
    q = q.filter(StrategyDeployment.tenant_id == tid) if tid is not None else q.filter(StrategyDeployment.tenant_id.is_(None))
    rows = q.order_by(StrategyDeployment.created_at.desc()).limit(100).all()
    stats_map = _compute_paper_ledger_stats(db, tid, rows)
    return {
        "deployments": [_serialize_deployment(r, stats_map.get(r.id)) for r in rows],
        "total": len(rows),
    }


@router.post("/api/v2/execution/deployments", status_code=201)
async def create_deployment(
    body: DeploymentCreateRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    dsl_data = dict(body.dsl or {})
    # Auto-hydrate DSL from StrategyVersion if strategy_version_id is provided and dsl empty
    if not dsl_data and body.strategy_version_id:
        try:
            import uuid
            from app.domain.strategy import StrategyVersion

            ver = db.get(StrategyVersion, uuid.UUID(body.strategy_version_id))
            if ver is not None and isinstance(ver.rule_dsl, dict):
                dsl_data = dict(ver.rule_dsl)
        except Exception:
            pass

    syms = [s.strip().upper() for s in (body.symbols or dsl_data.get("symbols") or ["BTC/USDT"]) if str(s).strip()]
    dep = StrategyDeployment(
        tenant_id=tid,
        name=body.name.strip(),
        strategy_id=body.strategy_id,
        strategy_version_id=body.strategy_version_id,
        dsl_snapshot=dsl_data,
        symbols=syms,
        timeframe=body.timeframe or str(dsl_data.get("timeframe") or "1h"),
        broker_provider=body.broker_provider,
        execution_mode=body.execution_mode,
        engine_driver=body.engine_driver,
        status="active",
        capital_budget=body.capital_budget,
        risk_per_trade_pct=body.risk_per_trade_pct,
        max_open_positions=body.max_open_positions,
        stop_loss_pct=body.stop_loss_pct,
        take_profit_pct=body.take_profit_pct,
    )
    db.add(dep)
    db.flush()
    driver = execution_driver_registry.get(dep.engine_driver)
    await driver.deploy(db, dep)
    db.commit()
    db.refresh(dep)
    return _serialize_deployment(dep)


@router.get("/api/v2/execution/deployments/{deployment_id}/nautilus-bundle")
def get_deployment_nautilus_bundle(
    deployment_id: int,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    dep = db.get(StrategyDeployment, deployment_id)
    if dep is None or dep.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Deployment not found")
    return NautilusSidecarDriver().build_bundle(dep)


@router.post("/api/v2/execution/sidecar/fills")
async def receive_sidecar_fill_webhook(
    request: Request,
    x_alphaloop_timestamp: str | None = Header(default=None),
    x_alphaloop_signature: str | None = Header(default=None),
    x_alphaloop_tenant_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """HMAC-SHA256 authenticated fill telemetry callback from per-tenant Nautilus Sidecar."""
    raw_body = await request.body()
    if not verify_sidecar_signature(
        settings.nautilus_sidecar_secret,
        x_alphaloop_timestamp,
        x_alphaloop_signature,
        raw_body,
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing sidecar HMAC signature")

    payload = SidecarFillCallbackRequest.model_validate_json(raw_body)
    hdr_tid = parse_tenant_int(x_alphaloop_tenant_id)
    effective_tid = hdr_tid if hdr_tid is not None else payload.tenant_id
    if effective_tid is not None:
        from sqlalchemy import text
        try:
            if db.bind is not None and db.bind.dialect.name == "postgresql":
                db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(effective_tid)})
        except Exception:
            pass
    try:
        result = ingest_sidecar_fill(
            db,
            tenant_id=effective_tid,
            deployment_id=payload.deployment_id,
            order_id=payload.order_id,
            symbol=payload.symbol,
            side=payload.side,
            qty=payload.qty,
            price=payload.price,
            realized_pnl=payload.realized_pnl,
            exit_price=payload.exit_price,
            notes=payload.notes,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Deployment not found for tenant")
    db.commit()
    return result


@router.post("/api/v2/execution/deployments/{deployment_id}/{action}")
async def control_deployment(
    deployment_id: int,
    action: Literal["pause", "resume", "stop", "run-now"],
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    dep = db.get(StrategyDeployment, deployment_id)
    if dep is None or dep.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Deployment not found")

    driver = execution_driver_registry.get(dep.engine_driver)
    driver_res = await driver.control(db, dep, action)
    db.commit()
    db.refresh(dep)
    out: dict[str, Any] = {"deployment": _serialize_deployment(dep), "action": driver_res.get("action", action)}
    if "evaluation" in driver_res:
        out["evaluation"] = driver_res["evaluation"]
    if "synced" in driver_res:
        out["synced"] = driver_res["synced"]
    return out


@router.patch("/api/v2/execution/deployments/{deployment_id}")
def update_deployment(
    deployment_id: int,
    body: DeploymentUpdateRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    dep = db.get(StrategyDeployment, deployment_id)
    if dep is None or dep.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Deployment not found")
    if body.name is not None:
        dep.name = body.name.strip()
    if body.dsl is not None:
        dep.dsl_snapshot = dict(body.dsl)
    if body.timeframe is not None:
        dep.timeframe = body.timeframe.strip()
    if body.capital_budget is not None:
        dep.capital_budget = float(body.capital_budget)
    if body.risk_per_trade_pct is not None:
        dep.risk_per_trade_pct = float(body.risk_per_trade_pct)
    if body.max_open_positions is not None:
        dep.max_open_positions = int(body.max_open_positions)
    if body.stop_loss_pct is not None:
        dep.stop_loss_pct = float(body.stop_loss_pct)
    if body.take_profit_pct is not None:
        dep.take_profit_pct = float(body.take_profit_pct)
    if body.strategy_id is not None:
        dep.strategy_id = body.strategy_id
    if body.strategy_version_id is not None:
        dep.strategy_version_id = body.strategy_version_id
    db.commit()
    db.refresh(dep)
    return _serialize_deployment(dep)


@router.delete("/api/v2/execution/deployments/{deployment_id}")
def delete_deployment(
    deployment_id: int,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    dep = db.get(StrategyDeployment, deployment_id)
    if dep is None or dep.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Deployment not found")
    db.delete(dep)
    db.commit()
    return {"deleted": deployment_id}


# ── 2. Position Sizer & Unified Paper Account ────────────────────────

@router.post("/api/v2/brokers/position-size")
def calculate_position_size(body: PositionSizeRequest):
    try:
        res = compute_position_size(
            symbol=body.symbol,
            side=body.side,
            entry_price=body.entry_price,
            stop_loss=body.stop_loss,
            take_profit=body.take_profit,
            account_equity=body.account_equity,
            risk_pct=body.risk_pct,
            leverage=body.leverage,
            max_position_pct=body.max_position_pct,
            hk_lot_size=body.hk_lot_size,
        )
        return res.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/api/v2/brokers/paper/account")
async def get_paper_broker_account(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    return await PaperBrokerService().get_account_summary(db, tenant_id=tid)


@router.post("/api/v2/brokers/paper/account/reset")
async def reset_paper_broker_account(
    body: PaperAccountResetRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    res = await PaperBrokerService().reset_account(
        db,
        tenant_id=tid,
        starting_equity=body.starting_equity,
        clear_positions=body.clear_positions,
        updated_by="web",
    )
    db.commit()
    return res


# ── 3. Trading Journal, Unified Equity Curve & Correlation Matrix ────

@router.get("/api/v2/journal/overview")
async def get_journal_overview(
    account_mode: Literal["all", "paper", "broker_demo", "live"] = Query(default="all"),
    include_correlation: bool = Query(default=True),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    data = await PortfolioJournalService().get_overview(
        db,
        tenant_id=tid,
        account_mode=account_mode,
        include_correlation=include_correlation,
    )
    db.commit()
    return data


@router.post("/api/v2/journal/snapshot")
async def trigger_equity_snapshot(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    snap = await PortfolioJournalService().capture_daily_snapshot(db, tenant_id=tid)
    db.commit()
    return {
        "date": snap.snapshot_date,
        "total_equity_usd": snap.total_equity_usd,
        "broker_equity_usd": snap.broker_equity_usd,
        "paper_equity_usd": snap.paper_equity_usd,
        "daily_pnl_usd": snap.daily_pnl_usd,
        "drawdown_pct": round(max(0.0, -float(snap.drawdown_pct or 0.0)), 3),
        "breakdown": snap.breakdown_json,
    }


@router.post("/api/v2/journal/entries")
def upsert_journal_entry(
    body: JournalEntryUpsertRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    q = db.query(TradeJournalEntry).filter(TradeJournalEntry.trade_ref == body.trade_ref)
    q = q.filter(TradeJournalEntry.tenant_id == tid) if tid is not None else q.filter(TradeJournalEntry.tenant_id.is_(None))
    row = q.first()
    if row is None:
        row = TradeJournalEntry(
            tenant_id=tid,
            trade_ref=body.trade_ref,
            account_mode=body.account_mode,
            symbol=body.symbol.strip().upper(),
            market=normalize_market_id(None, body.symbol),
            side=body.side,
            entry_price=body.entry_price,
            exit_price=body.exit_price,
            pnl_usd=body.pnl_usd,
            pnl_pct=body.pnl_pct,
            r_multiple=body.r_multiple,
            mfe_pct=body.mfe_pct,
            mae_pct=body.mae_pct,
            setup_tag=body.setup_tag,
            mistake_tags=body.mistake_tags,
            notes=body.notes,
            linked_research_run_id=body.linked_research_run_id,
            closed_at=datetime.now(timezone.utc),
        )
        db.add(row)
    else:
        row.setup_tag = body.setup_tag
        row.mistake_tags = body.mistake_tags
        row.notes = body.notes
        if body.mfe_pct is not None:
            row.mfe_pct = body.mfe_pct
        if body.mae_pct is not None:
            row.mae_pct = body.mae_pct
        if body.r_multiple is not None:
            row.r_multiple = body.r_multiple
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "trade_ref": row.trade_ref,
        "setup_tag": row.setup_tag,
        "mistake_tags": row.mistake_tags or [],
        "notes": row.notes,
        "mfe_pct": row.mfe_pct,
        "mae_pct": row.mae_pct,
    }


# ── 4. Real-Time Price / Indicator / Drawdown Alerts ─────────────────

@router.get("/api/v2/alerts-v2")
def list_price_alerts(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    q = db.query(PriceAlertRule)
    q = q.filter(PriceAlertRule.tenant_id == tid) if tid is not None else q.filter(PriceAlertRule.tenant_id.is_(None))
    rows = q.order_by(PriceAlertRule.created_at.desc()).limit(100).all()
    return {"alerts": [_serialize_alert(r) for r in rows], "total": len(rows)}


@router.post("/api/v2/alerts-v2", status_code=201)
def create_price_alert(
    body: PriceAlertCreateRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    clean_sym = body.symbol.strip().upper()
    rule = PriceAlertRule(
        tenant_id=tid,
        symbol=clean_sym,
        market=normalize_market_id(None, clean_sym),
        condition_type=body.condition_type,
        threshold=float(body.threshold),
        channels=body.channels or ["inbox"],
        note=body.note.strip(),
        cooldown_minutes=body.cooldown_minutes,
        enabled=True,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _serialize_alert(rule)


@router.patch("/api/v2/alerts-v2/{alert_id}")
def update_price_alert(
    alert_id: int,
    body: PriceAlertUpdateRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    rule = db.get(PriceAlertRule, alert_id)
    if rule is None or rule.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    if body.enabled is not None:
        rule.enabled = body.enabled
    if body.threshold is not None:
        rule.threshold = float(body.threshold)
    if body.channels is not None:
        rule.channels = body.channels
    if body.note is not None:
        rule.note = body.note
    if body.cooldown_minutes is not None:
        rule.cooldown_minutes = body.cooldown_minutes
    db.commit()
    db.refresh(rule)
    return _serialize_alert(rule)


@router.post("/api/v2/alerts-v2/{alert_id}/evaluate")
async def evaluate_price_alert_now(
    alert_id: int,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    rule = db.get(PriceAlertRule, alert_id)
    if rule is None or rule.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    res = await AlertEngineService().evaluate_rule(db, rule)
    db.commit()
    db.refresh(rule)
    return {"alert": _serialize_alert(rule), "result": res}


@router.delete("/api/v2/alerts-v2/{alert_id}")
def delete_price_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    rule = db.get(PriceAlertRule, alert_id)
    if rule is None or rule.tenant_id != tid:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    db.delete(rule)
    db.commit()
    return {"deleted": alert_id}


# ── 5. Backtest Anti-Overfitting Robustness & Python Export ──────────

@router.post("/api/v2/backtest/robustness")
def run_backtest_robustness(
    body: RobustnessRequest,
    db: Session = Depends(get_db),
):
    result = run_robustness_suite(
        db,
        dsl=body.dsl,
        symbols=body.symbols,
        timeframe=body.timeframe,
        initial_capital=body.initial_capital,
        max_open_trades=body.max_open_trades,
        fee=body.fee,
        slippage_bps=body.slippage_bps,
        is_ratio=body.is_ratio,
        stoploss_grid=body.stoploss_grid,
        take_profit_grid=body.take_profit_grid,
        allow_offline_benchmark=body.allow_offline_benchmark,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("error") or "Robustness suite failed")
    return result


@router.post("/api/v2/backtest/export-python")
def export_strategy_python(body: ExportPythonRequest):
    code = export_dsl_to_python(body.name, body.dsl)
    safe_file = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in body.name.lower()).strip("_") or "strategy"
    return {"filename": f"{safe_file}.py", "code": code}
