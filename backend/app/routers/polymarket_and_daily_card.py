"""Polymarket Event-Edge & Daily Decision Card REST API (P1 #4 + P1 #5)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id, parse_tenant_int, require_trader_role
from app.services.daily_decision_card_service import (
    build_daily_decision_card,
    get_daily_card_config,
    push_daily_decision_card,
    save_daily_card_config,
)
from app.services.polymarket_edge_service import (
    execute_polymarket_paper_ticket,
    fetch_active_polymarket_markets,
    run_polymarket_auto_scan,
    scan_polymarket_edges,
)

router = APIRouter(tags=["polymarket-and-daily-card"])


# ── Schemas ──────────────────────────────────────────────────────────


class PolymarketScanRequest(BaseModel):
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    account_equity: float = Field(default=10_000.0, gt=0)
    fee_bps: float = Field(default=20.0, ge=0.0, le=500.0)
    kelly_fraction: float = Field(default=0.25, gt=0.0, le=1.0)
    min_edge_bps: float = Field(default=300.0, ge=0.0, le=5000.0)
    max_event_exposure_pct: float = Field(default=5.0, gt=0.0, le=50.0)
    max_book_depth_share: float = Field(default=0.20, gt=0.0, le=1.0)
    max_total_portfolio_allocation_pct: float = Field(default=25.0, gt=0.0, le=100.0)


class PolymarketPaperExecuteRequest(BaseModel):
    market_id: str = Field(min_length=1, max_length=128)
    question: str = Field(default="", max_length=500)
    opinion: dict[str, Any]
    yes_bid: float = Field(gt=0.0, lt=1.0)
    yes_ask: float = Field(gt=0.0, lt=1.0)
    account_equity: float = Field(gt=0)
    yes_depth_usd: float = Field(ge=0.0)
    no_depth_usd: float | None = Field(default=None, ge=0.0)
    fee_bps: float = Field(default=20.0, ge=0.0, le=500.0)
    kelly_fraction: float = Field(default=0.25, gt=0.0, le=1.0)
    min_edge_bps: float = Field(default=300.0, ge=0.0, le=5000.0)
    max_event_exposure_pct: float = Field(default=5.0, gt=0.0, le=50.0)
    max_book_depth_share: float = Field(default=0.20, gt=0.0, le=1.0)


class DailyCardConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    symbols: list[str] | None = None
    daily_time_utc8: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    push_channel: str | None = None
    account_equity: float | None = Field(default=None, gt=0)
    polymarket_candidates: list[dict[str, Any]] | None = None


class DailyCardPushRequest(BaseModel):
    channel: str | None = None


# ── P1 #4: Polymarket Event-Probability Edge Endpoints ───────────────


@router.get("/api/v2/polymarket/markets")
async def list_polymarket_markets(
    limit: int = Query(default=20, ge=1, le=100),
    min_liquidity_usd: float = Query(default=1000.0, ge=0.0),
):
    """Fetch active Polymarket binary markets from the public Gamma API (fail-honest)."""
    return await fetch_active_polymarket_markets(
        limit=limit,
        min_liquidity_usd=min_liquidity_usd,
    )


@router.post("/api/v2/polymarket/scan-edges")
def scan_polymarket_event_edges(
    body: PolymarketScanRequest,
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Evaluate & rank Polymarket event-probability mispricings with strict zero-LLM sizing."""
    tid = parse_tenant_int(tenant_raw)
    return scan_polymarket_edges(
        body.candidates,
        account_equity=body.account_equity,
        fee_bps=body.fee_bps,
        kelly_fraction=body.kelly_fraction,
        min_edge_bps=body.min_edge_bps,
        max_event_exposure_pct=body.max_event_exposure_pct,
        max_book_depth_share=body.max_book_depth_share,
        max_total_portfolio_allocation_pct=body.max_total_portfolio_allocation_pct,
        tenant_id=tid,
    )


class PolymarketAutoScanRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)
    min_liquidity_usd: float = Field(default=5000.0, ge=0.0)
    account_equity: float = Field(default=10_000.0, gt=0)
    opinions_by_market_id: dict[str, dict[str, Any]] = Field(default_factory=dict)
    use_tradingagents: bool = False
    sync_to_daily_card: bool = False
    min_edge_bps: float = Field(default=300.0, ge=0.0, le=5000.0)


@router.post("/api/v2/polymarket/auto-scan")
async def auto_scan_polymarket(
    body: PolymarketAutoScanRequest,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Fetch live Gamma markets + CLOB books, score with opinions/TradingAgents, and optionally sync to Daily Card."""
    tid = parse_tenant_int(tenant_raw)
    res = await run_polymarket_auto_scan(
        db,
        tenant_id=tid,
        limit=body.limit,
        min_liquidity_usd=body.min_liquidity_usd,
        account_equity=body.account_equity,
        opinions_by_market_id=body.opinions_by_market_id,
        use_tradingagents=body.use_tradingagents,
        sync_to_daily_card=body.sync_to_daily_card,
        min_edge_bps=body.min_edge_bps,
    )
    if res.get("synced_to_daily_card"):
        db.commit()
    return res


@router.post("/api/v2/polymarket/paper-execute")
def paper_execute_polymarket_ticket(
    body: PolymarketPaperExecuteRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Record a deterministically sized Polymarket paper bet in the journal (firewall-guarded)."""
    tid = parse_tenant_int(tenant_raw)
    try:
        res = execute_polymarket_paper_ticket(
            db,
            tenant_id=tid,
            market_id=body.market_id,
            question=body.question,
            opinion=body.opinion,
            yes_bid=body.yes_bid,
            yes_ask=body.yes_ask,
            account_equity=body.account_equity,
            yes_depth_usd=body.yes_depth_usd,
            no_depth_usd=body.no_depth_usd,
            fee_bps=body.fee_bps,
            kelly_fraction=body.kelly_fraction,
            min_edge_bps=body.min_edge_bps,
            max_event_exposure_pct=body.max_event_exposure_pct,
            max_book_depth_share=body.max_book_depth_share,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if not res["executed"]:
        raise HTTPException(status_code=422, detail=res)
    db.commit()
    return res


# ── P1 #5: Daily Decision Card Endpoints ─────────────────────────────


@router.get("/api/v2/daily-card")
async def get_daily_decision_card(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Build today's structured Daily Decision Card (JSON + Markdown for Web/iOS/push)."""
    tid = parse_tenant_int(tenant_raw)
    return await build_daily_decision_card(db, tenant_id=tid)


@router.get("/api/v2/daily-card/config")
def read_daily_card_config(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    return get_daily_card_config(db, tenant_id=tid)


@router.put("/api/v2/daily-card/config")
def update_daily_card_config(
    body: DailyCardConfigUpdateRequest,
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    tid = parse_tenant_int(tenant_raw)
    updated = save_daily_card_config(
        db,
        tid,
        body.model_dump(exclude_unset=True),
        updated_by="api:daily-card",
    )
    db.commit()
    return updated


@router.post("/api/v2/daily-card/push")
async def trigger_daily_card_push(
    body: DailyCardPushRequest = DailyCardPushRequest(),
    db: Session = Depends(get_db),
    _trader=Depends(require_trader_role),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Build and immediately push today's Daily Decision Card to the configured channel."""
    tid = parse_tenant_int(tenant_raw)
    res = await push_daily_decision_card(
        db,
        tenant_id=tid,
        channel_override=body.channel,
    )
    db.commit()
    return res
