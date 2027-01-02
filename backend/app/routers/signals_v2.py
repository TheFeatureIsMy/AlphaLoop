"""Signal Center v2 API — create, list, detail, lifecycle, conflict, aggregate, & Paper positions."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.security.deps import get_current_tenant_id
from app.services.order_ticket_notifier import push_signal_order_ticket
from app.services.paper_signal_service import PaperSignalService
from app.services.signal_service import SignalService
from app.schemas.signal_v2 import (
    SignalCreate, SignalSummary, SignalView, SignalTransitionRequest,
    SignalConflictCheckRequest, SignalConflictCheckResponse,
    SignalAggregateRequest, SignalAggregateResponse,
)

router = APIRouter(prefix="/api/v2/signals", tags=["signals-v2"])


def _tenant_int(raw: str | None) -> int | None:
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


class ObservePaperRequest(BaseModel):
    entry_price: float | None = None
    size_usdt: float = 1000.0


class ClosePaperRequest(BaseModel):
    exit_price: float | None = None
    reason: str = "manual_close"


class PushOrderTicketRequest(BaseModel):
    channels: list[str] | None = None
    entry_price: float | None = None


@router.get("/paper-positions")
def list_paper_positions(
    status: str | None = Query(None, description="open | closed"),
    refresh: bool = Query(False, description="Mark-to-market open positions using live prices"),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    svc = PaperSignalService(db)
    positions = svc.list_positions(
        tenant_id=_tenant_int(tenant_raw),
        status=status,
        refresh_prices=refresh,
        limit=limit,
    )
    if refresh:
        db.commit()
    return {"positions": positions, "total": len(positions)}


@router.post("/paper-positions/refresh")
def refresh_paper_positions(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    summary = PaperSignalService(db).refresh_open_positions(tenant_id=_tenant_int(tenant_raw))
    db.commit()
    return summary


@router.get("/source-stats")
def get_signal_source_stats(
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    return PaperSignalService(db).source_stats(tenant_id=_tenant_int(tenant_raw))


class AutoDiscoverRequest(BaseModel):
    market: str = "all"
    open_paper: bool = True
    max_signals: int = 5


@router.post("/auto-discover")
async def auto_discover_signals(
    body: AutoDiscoverRequest | None = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """One-click signal discovery: sync recent actionable AI research reports + scan live momentum breakouts."""
    import asyncio
    from app.models.research_v2 import ResearchReport as ResearchReportModel
    from app.services.research.report_builder import fetch_public_klines

    req = body or AutoDiscoverRequest()
    tid = _tenant_int(tenant_raw)
    svc = SignalService(db)
    existing = svc.list_signals(days=2, limit=100)
    existing_keys = {(s.symbol.upper(), (s.source_type or "").lower()) for s in existing}

    created: list[dict] = []
    paper_opened = 0

    def _try_create(payload: dict, entry_px: float | None = None) -> None:
        nonlocal paper_opened
        sym = str(payload["symbol"]).upper()
        src = str(payload["source_type"]).lower()
        if (sym, src) in existing_keys:
            return
        sig = svc.create_signal(payload)
        existing_keys.add((sym, src))
        try:
            svc.transition_status(sig.id, "active", "auto-discovered")
        except Exception:
            pass
        opened = False
        if req.open_paper and payload.get("direction") in ("long", "short"):
            try:
                svc.observe_paper(sig.id, tenant_id=tid, entry_price=entry_px, size_usdt=1000.0)
                paper_opened += 1
                opened = True
            except Exception:
                pass
        created.append({
            "id": str(sig.id),
            "symbol": sym,
            "direction": payload["direction"],
            "source_type": src,
            "confidence": payload["confidence"],
            "paper_opened": opened,
        })

    # 1. Sync actionable recent AI research reports into Signal Center
    rep_q = db.query(ResearchReportModel).order_by(ResearchReportModel.created_at.desc()).limit(10)
    for rep in rep_q.all():
        if len(created) >= req.max_signals:
            break
        sym = (rep.symbol or "").upper()
        if not sym or sym.startswith(("SECTOR:", "BOARD:", "INDUSTRY:", "MACRO")):
            continue
        rating = (rep.rating or "").lower()
        direction = "long" if rating in ("buy", "overweight") else "short" if rating in ("sell", "underweight") else None
        if not direction:
            continue
        summary_text = (rep.summary or f"AI 多智体投研给出 {rep.rating}")[:360]
        _try_create(
            {
                "source_type": "ai_research",
                "source_id": str(rep.run_id),
                "source_name": f"AI投研 #{rep.run_id}",
                "symbol": sym,
                "direction": direction,
                "confidence": max(0.55, min(0.95, float(rep.confidence or 0.68))),
                "score": round(float(rep.confidence or 0.68) * 100.0, 1),
                "risk_level": (rep.risk_level or "medium").lower(),
                "timeframe": rep.timeframe or "1d",
                "reasoning": summary_text,
                "structured_output": {"run_id": rep.run_id, "rating": rep.rating},
            }
        )

    # 2. Live multi-market technical momentum/breakout scan (Crypto + A-share + US + HK)
    mkt = (req.market or "all").strip().lower()
    scan_pool: list[str] = []
    if mkt in ("all", "crypto"):
        scan_pool.extend(["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "SUI/USDT"])
    if mkt in ("all", "a_share"):
        scan_pool.extend(["300750.SZ", "600519.SH", "002594.SZ", "601318.SH"])
    if mkt in ("all", "us_stock"):
        scan_pool.extend(["NVDA", "AAPL", "MSFT", "TSLA", "META"])
    if mkt in ("all", "hk_stock"):
        scan_pool.extend(["00700.HK", "09988.HK", "03690.HK", "01810.HK"])

    async def _probe(sym: str):
        try:
            rows = await fetch_public_klines(sym, "1d")
            if not rows or len(rows) < 25:
                return None
            closes = [float(r["close"] if isinstance(r, dict) else r[4]) for r in rows]
            vols = [float(r["volume"] if isinstance(r, dict) else r[5]) for r in rows]
            last = closes[-1]
            ema7 = sum(closes[-7:]) / 7.0
            ema20 = sum(closes[-20:]) / 20.0
            ret5 = (last / closes[-6] - 1.0) * 100.0
            avg_v = sum(vols[-20:]) / 20.0
            vratio = (vols[-1] / avg_v) if avg_v > 0 else 1.0
            score = abs(ret5) * 4.0 + min(vratio, 4.0) * 12.0 + (15.0 if (ema7 > ema20) == (ret5 > 0) else 0.0)
            direction = "long" if ema7 >= ema20 and ret5 >= -1.0 else "short" if ema7 < ema20 and ret5 <= 1.0 else None
            if not direction:
                return None
            # A-share T+1 long-only constraint
            if sym.endswith((".SH", ".SZ", ".BJ")) and direction == "short":
                return None
            return {
                "symbol": sym,
                "direction": direction,
                "price": last,
                "ret5": round(ret5, 2),
                "vratio": round(vratio, 2),
                "score": round(min(94.0, max(58.0, score + 38.0)), 1),
            }
        except Exception:
            return None

    scanned = [x for x in await asyncio.gather(*(_probe(s) for s in scan_pool)) if x]
    scanned.sort(key=lambda x: x["score"], reverse=True)
    for item in scanned:
        if len(created) >= req.max_signals:
            break
        px = item["price"]
        sl = round(px * (0.94 if item["direction"] == "long" else 1.06), 4 if px < 10 else 2)
        tp = round(px * (1.10 if item["direction"] == "long" else 0.90), 4 if px < 10 else 2)
        _try_create(
            {
                "source_type": "market_scanner",
                "source_name": "多市场动量雷达",
                "symbol": item["symbol"],
                "direction": item["direction"],
                "confidence": round(min(0.88, item["score"] / 100.0), 2),
                "score": item["score"],
                "risk_level": "medium",
                "timeframe": "1d",
                "reasoning": (
                    f"实时动量扫描命中：{item['symbol']} 现价 {px}，近5日 {item['ret5']:+.2f}%，"
                    f"量比 {item['vratio']:.2f}x，EMA7/20 结构{'多头排列' if item['direction'] == 'long' else '空头承压'}。"
                ),
                "structured_output": {
                    "entry_price": px,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "ret5_pct": item["ret5"],
                    "volume_ratio": item["vratio"],
                },
            },
            entry_px=px,
        )

    db.commit()
    return {
        "created_count": len(created),
        "paper_opened": paper_opened,
        "signals": created,
    }


@router.post("", status_code=201, response_model=SignalSummary)
async def create_signal(
    body: SignalCreate,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    svc = SignalService(db)
    signal = svc.create_signal(body.model_dump())
    try:
        payload = svc._repo.get_payload(signal.id)
        await push_signal_order_ticket(
            db,
            signal,
            payload,
            tenant_id=_tenant_int(tenant_raw),
            force=False,
        )
    except Exception:
        pass
    db.commit()
    return svc.to_summary(signal)


@router.get("", response_model=list[SignalSummary])
def list_signals(
    source_type: str | None = None,
    symbol: str | None = None,
    direction: str | None = None,
    status: str | None = None,
    risk_level: str | None = None,
    days: int = Query(default=7, ge=1, le=90),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    svc = SignalService(db)
    signals = svc.list_signals(
        source_type=source_type, symbol=symbol, direction=direction,
        status=status, risk_level=risk_level, days=days,
        limit=limit, offset=offset,
    )
    # One batched payload read for the whole page (no N+1).
    return svc.to_summaries(signals)


@router.get("/{signal_id}", response_model=SignalView)
def get_signal(signal_id: uuid.UUID, db: Session = Depends(get_db)):
    svc = SignalService(db)
    result = svc.get_signal_detail(signal_id)
    if not result:
        raise HTTPException(status_code=404, detail="Signal not found")
    return result


@router.post("/{signal_id}/transition", response_model=SignalSummary)
def transition_signal(signal_id: uuid.UUID, body: SignalTransitionRequest, db: Session = Depends(get_db)):
    svc = SignalService(db)
    try:
        signal = svc.transition_status(signal_id, body.target_status, body.reason)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return svc.to_summary(signal)


@router.post("/{signal_id}/archive", response_model=SignalSummary)
def archive_signal(signal_id: uuid.UUID, db: Session = Depends(get_db)):
    svc = SignalService(db)
    try:
        signal = svc.archive_signal(signal_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return svc.to_summary(signal)


@router.post("/{signal_id}/publish-to-strategy", status_code=201)
def publish_to_strategy(signal_id: uuid.UUID, db: Session = Depends(get_db)):
    svc = SignalService(db)
    try:
        result = svc.publish_to_strategy(signal_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    db.commit()
    return result


@router.post("/{signal_id}/observe-paper", response_model=SignalSummary)
def observe_paper(
    signal_id: uuid.UUID,
    body: ObservePaperRequest | None = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    svc = SignalService(db)
    try:
        signal = svc.observe_paper(
            signal_id,
            tenant_id=_tenant_int(tenant_raw),
            entry_price=body.entry_price if body else None,
            size_usdt=body.size_usdt if body else 1000.0,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return svc.to_summary(signal)


@router.post("/{signal_id}/close-paper")
def close_paper_position(
    signal_id: uuid.UUID,
    body: ClosePaperRequest | None = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    svc = PaperSignalService(db)
    try:
        pos = svc.close_position(
            signal_id,
            tenant_id=_tenant_int(tenant_raw),
            exit_price=body.exit_price if body else None,
            reason=body.reason if body else "manual_close",
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    db.commit()
    return PaperSignalService.to_dict(pos)


@router.post("/conflict-check", response_model=SignalConflictCheckResponse)
def conflict_check(body: SignalConflictCheckRequest, db: Session = Depends(get_db)):
    svc = SignalService(db)
    result = svc.conflict_check(body.symbol, body.direction)
    conflicts = result.get("conflicting_signals") or []
    if conflicts:
        result = {**result, "conflicting_signals": svc.to_summaries(list(conflicts))}
    return result


@router.post("/aggregate", response_model=SignalAggregateResponse)
def aggregate_signals(body: SignalAggregateRequest, db: Session = Depends(get_db)):
    svc = SignalService(db)
    result = svc.aggregate(symbols=body.symbols, group_by=body.group_by)
    return result


@router.post("/{signal_id}/push-order-ticket")
async def push_signal_ticket(
    signal_id: uuid.UUID,
    body: PushOrderTicketRequest | None = None,
    db: Session = Depends(get_db),
    tenant_raw: str | None = Depends(get_current_tenant_id),
):
    """Build a structured manual order ticket for this signal and push via chosen notification channels."""
    svc = SignalService(db)
    sig = svc._repo.get_by_id(signal_id)
    if sig is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    payload = svc._repo.get_payload(signal_id)
    res = await push_signal_order_ticket(
        db,
        sig,
        payload,
        tenant_id=_tenant_int(tenant_raw),
        channels=body.channels if body else None,
        entry_price=body.entry_price if body else None,
        force=True,
    )
    db.commit()
    return res


@router.get("/{signal_id}/next-actions")
def get_signal_next_actions(signal_id: uuid.UUID, db: Session = Depends(get_db)):
    """Return available next actions for a signal based on its current status."""
    svc = SignalService(db)
    detail = svc.get_signal_detail(signal_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Signal not found")

    status = detail.get("status", "") if isinstance(detail, dict) else getattr(detail, "status", "")

    actions = []
    if status == "pending":
        actions = [
            {"type": "transition_active", "enabled": True, "label": "激活"},
            {"type": "reject", "enabled": True, "label": "拒绝"},
        ]
    elif status == "active":
        actions = [
            {"type": "create_strategy_draft", "enabled": True, "label": "生成策略草稿"},
            {"type": "observe_in_dryrun", "enabled": True, "label": "加入 dry-run 观察"},
            {"type": "publish_to_strategy", "enabled": True, "label": "发布到策略"},
            {"type": "reject", "enabled": True, "label": "拒绝"},
        ]
    elif status in ("used_in_strategy", "executed"):
        actions = [
            {"type": "archive", "enabled": True, "label": "归档"},
        ]

    return {"signal_id": str(signal_id), "status": status, "next_actions": actions}
