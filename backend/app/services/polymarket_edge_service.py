"""Polymarket CLOB Event-Probability Edge Pipeline (P1 #4).

Connects public read-only Polymarket Gamma + CLOB order-book feeds to AlphaLoop's
sanitized ``size_polymarket_event_opinion`` fractional-Kelly sizer, producing:
  1. Ranked actionable event-mispricing tickets (strictly zero LLM sizing)
  2. Paper execution recording in ``TradeJournalEntry`` (honoring AccountRiskFirewall)
  3. Ready-to-deploy native ``PolymarketEventEdgeConfig`` payloads for NautilusTrader
"""
from __future__ import annotations

import json
import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.models.v3_execution import TradeJournalEntry
from app.services.account_risk_firewall import AccountRiskFirewall
from app.services.opinion_sizing_service import size_polymarket_event_opinion

logger = logging.getLogger(__name__)

GAMMA_API_BASE = "https://gamma-api.polymarket.com"
CLOB_API_BASE = "https://clob.polymarket.com"


def _parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            return []
    return []


def _finite_float(val: Any, default: float | None = None) -> float | None:
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def normalize_gamma_market(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a raw Polymarket Gamma API market record into a clean quote summary."""
    if not isinstance(raw, dict):
        return None
    market_id = str(raw.get("conditionId") or raw.get("id") or raw.get("slug") or "").strip()
    question = str(raw.get("question") or raw.get("title") or "").strip()
    if not market_id or not question:
        return None

    outcomes = _parse_json_list(raw.get("outcomes"))
    prices = _parse_json_list(raw.get("outcomePrices"))
    token_ids = _parse_json_list(raw.get("clobTokenIds"))

    yes_price = _finite_float(prices[0]) if len(prices) >= 1 else None
    no_price = _finite_float(prices[1]) if len(prices) >= 2 else (round(1.0 - yes_price, 4) if yes_price is not None else None)
    yes_token_id = str(token_ids[0]).strip() if len(token_ids) >= 1 else ""
    no_token_id = str(token_ids[1]).strip() if len(token_ids) >= 2 else ""

    best_bid = _finite_float(raw.get("bestBid"))
    best_ask = _finite_float(raw.get("bestAsk"))
    if best_bid is None and yes_price is not None and 0.01 < yes_price < 0.99:
        best_bid = round(max(0.01, yes_price - 0.01), 4)
    if best_ask is None and yes_price is not None and 0.01 < yes_price < 0.99:
        best_ask = round(min(0.99, yes_price + 0.01), 4)

    liquidity_usd = _finite_float(raw.get("liquidityNum", raw.get("liquidity")), 0.0) or 0.0
    volume_24h_usd = _finite_float(raw.get("volume24hr", raw.get("volumeNum", raw.get("volume"))), 0.0) or 0.0

    return {
        "market_id": market_id,
        "slug": str(raw.get("slug") or ""),
        "question": question,
        "end_date": raw.get("endDate") or raw.get("end_date_iso"),
        "outcomes": [str(o) for o in outcomes] or ["Yes", "No"],
        "yes_token_id": yes_token_id,
        "no_token_id": no_token_id,
        "yes_mid": round(yes_price, 4) if yes_price is not None else None,
        "no_mid": round(no_price, 4) if no_price is not None else None,
        "yes_bid": best_bid,
        "yes_ask": best_ask,
        "liquidity_usd": round(liquidity_usd, 2),
        "volume_24h_usd": round(volume_24h_usd, 2),
        "active": bool(raw.get("active", True)) and not bool(raw.get("closed", False)),
    }


def summarize_clob_book(book: dict[str, Any], *, levels: int = 3) -> dict[str, Any]:
    """Compute top-of-book bid/ask and top-N-level USD depth from a Polymarket CLOB book."""
    bids = book.get("bids") if isinstance(book, dict) else []
    asks = book.get("asks") if isinstance(book, dict) else []

    def _clean_levels(rows: Any, reverse: bool) -> list[tuple[float, float]]:
        parsed: list[tuple[float, float]] = []
        if not isinstance(rows, list):
            return parsed
        for r in rows:
            if not isinstance(r, dict):
                continue
            px = _finite_float(r.get("price"))
            sz = _finite_float(r.get("size"))
            if px is not None and sz is not None and 0.0 < px < 1.0 and sz > 0.0:
                parsed.append((px, sz))
        parsed.sort(key=lambda t: t[0], reverse=reverse)
        return parsed

    clean_bids = _clean_levels(bids, reverse=True)
    clean_asks = _clean_levels(asks, reverse=False)
    best_bid = clean_bids[0][0] if clean_bids else None
    best_ask = clean_asks[0][0] if clean_asks else None
    bid_depth_usd = sum(px * sz for px, sz in clean_bids[:levels])
    ask_depth_usd = sum(px * sz for px, sz in clean_asks[:levels])
    spread_bps = (
        round((best_ask - best_bid) * 10_000.0, 1)
        if best_bid is not None and best_ask is not None and best_ask >= best_bid
        else None
    )
    return {
        "best_bid": round(best_bid, 4) if best_bid is not None else None,
        "best_ask": round(best_ask, 4) if best_ask is not None else None,
        "bid_depth_usd": round(bid_depth_usd, 2),
        "ask_depth_usd": round(ask_depth_usd, 2),
        "spread_bps": spread_bps,
    }


async def fetch_active_polymarket_markets(
    *,
    limit: int = 20,
    min_liquidity_usd: float = 1000.0,
    timeout_s: float = 8.0,
) -> dict[str, Any]:
    """Fetch live active binary markets from Polymarket public Gamma API (fail-honest)."""
    lim = max(1, min(int(limit), 100))
    params = {
        "active": "true",
        "closed": "false",
        "limit": str(lim),
        "order": "volume24hr",
        "ascending": "false",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.get(f"{GAMMA_API_BASE}/markets", params=params)
            resp.raise_for_status()
            raw_list = resp.json()
    except Exception as exc:
        logger.warning("Polymarket Gamma API fetch failed: %s", exc)
        return {
            "source_status": "unavailable",
            "error": f"Polymarket Gamma API unreachable: {str(exc)[:180]}",
            "markets": [],
            "total": 0,
        }

    markets: list[dict[str, Any]] = []
    if isinstance(raw_list, list):
        for item in raw_list:
            norm = normalize_gamma_market(item)
            if norm is None or not norm["active"]:
                continue
            if norm["liquidity_usd"] < min_liquidity_usd:
                continue
            markets.append(norm)

    return {
        "source_status": "live",
        "error": None,
        "markets": markets,
        "total": len(markets),
    }


async def fetch_polymarket_clob_book(token_id: str, *, timeout_s: float = 6.0) -> dict[str, Any] | None:
    """Fetch live CLOB order book for a Polymarket binary outcome token."""
    if not token_id:
        return None
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.get(f"{CLOB_API_BASE}/book", params={"token_id": token_id})
            resp.raise_for_status()
            return summarize_clob_book(resp.json())
    except Exception as exc:
        logger.debug("Polymarket CLOB book fetch failed for token=%s: %s", token_id, exc)
        return None


def scan_polymarket_edges(
    candidates: list[dict[str, Any]],
    *,
    account_equity: float,
    fee_bps: float = 20.0,
    kelly_fraction: float = 0.25,
    min_edge_bps: float = 300.0,
    max_event_exposure_pct: float = 5.0,
    max_book_depth_share: float = 0.20,
    max_total_portfolio_allocation_pct: float = 25.0,
    tenant_id: int | None = None,
) -> dict[str, Any]:
    """Evaluate & rank Polymarket event-probability opportunities via deterministic Kelly sizer.

    Each candidate dict supplies:
      - ``market_id`` (str), optional ``question`` (str), optional ``yes_token_id`` / ``no_token_id``
      - ``yes_bid``, ``yes_ask``, ``yes_depth_usd``, optional ``no_depth_usd``
      - ``opinion``: raw LLM / TradingAgents EventProbabilityOpinion dict (sanitized strictly)
    """
    actionable: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for cand in candidates:
        market_id = str(cand.get("market_id") or "").strip()
        question = str(cand.get("question") or "").strip()
        yes_bid = _finite_float(cand.get("yes_bid"))
        yes_ask = _finite_float(cand.get("yes_ask"))
        yes_depth = _finite_float(cand.get("yes_depth_usd"), 0.0) or 0.0
        no_depth = _finite_float(cand.get("no_depth_usd"))
        opinion = cand.get("opinion") if isinstance(cand.get("opinion"), dict) else {}

        if not market_id or yes_bid is None or yes_ask is None or not (0.0 < yes_bid <= yes_ask < 1.0):
            rejected.append({
                "market_id": market_id or "unknown",
                "question": question,
                "allowed": False,
                "reason_code": "invalid_quote",
                "net_edge_bps": 0.0,
                "recommended_notional_usd": 0.0,
                "recommended_shares": 0.0,
            })
            continue

        sized = size_polymarket_event_opinion(
            opinion,
            market_id=market_id,
            yes_bid=yes_bid,
            yes_ask=yes_ask,
            account_equity=account_equity,
            yes_depth_usd=yes_depth,
            no_depth_usd=no_depth,
            fee_bps=fee_bps,
            kelly_fraction=kelly_fraction,
            min_edge_bps=min_edge_bps,
            max_event_exposure_pct=max_event_exposure_pct,
            max_book_depth_share=max_book_depth_share,
            tenant_id=tenant_id,
        )
        entry = sized.to_dict()
        entry["question"] = question or str(opinion.get("question") or "")
        entry["yes_token_id"] = str(cand.get("yes_token_id") or "")
        entry["no_token_id"] = str(cand.get("no_token_id") or "")

        if sized.allowed:
            token_id = (
                entry["yes_token_id"] if sized.chosen_outcome == "YES" else entry["no_token_id"]
            ) or f"{market_id}-{sized.chosen_outcome}"
            entry["nautilus_config"] = {
                "instrument_id": token_id if token_id.upper().endswith(".POLYMARKET") else f"{token_id}.POLYMARKET",
                "estimated_prob": round(sized.side_prob or sized.estimated_prob_yes, 4),
                "confidence": round(float(opinion.get("confidence", 0.5)), 4),
                "account_equity_usd": round(account_equity, 2),
                "kelly_fraction": kelly_fraction,
                "min_edge_bps": min_edge_bps,
                "fee_bps": fee_bps,
                "max_event_exposure_pct": max_event_exposure_pct,
                "max_book_depth_share": max_book_depth_share,
            }
            actionable.append(entry)
        else:
            rejected.append(entry)

    # Rank strictly by net edge bps descending
    actionable.sort(key=lambda r: float(r.get("net_edge_bps") or 0.0), reverse=True)
    rejected.sort(key=lambda r: float(r.get("net_edge_bps") or 0.0), reverse=True)

    # Enforce aggregate portfolio allocation budget across simultaneous event bets
    portfolio_cap_usd = account_equity * (max(0.0, min(100.0, max_total_portfolio_allocation_pct)) / 100.0)
    running_notional = 0.0
    for item in actionable:
        proposed = float(item["recommended_notional_usd"])
        remaining = max(0.0, portfolio_cap_usd - running_notional)
        if proposed > remaining:
            q_eff = float(item.get("effective_entry_price") or 1.0)
            capped_shares = math.floor((remaining / max(q_eff, 1e-6)) * 100.0) / 100.0
            item["recommended_shares"] = capped_shares
            item["recommended_notional_usd"] = round(capped_shares * q_eff, 2)
            item.setdefault("warnings", []).append(
                f"Trimmed to respect aggregate Polymarket budget ({max_total_portfolio_allocation_pct:.1f}%)"
            )
            if capped_shares <= 0.0:
                item["allowed"] = False
                item["reason_code"] = "portfolio_event_budget_exhausted"
        running_notional += float(item["recommended_notional_usd"])

    final_actionable = [i for i in actionable if i["allowed"]]
    overflow_rejected = [i for i in actionable if not i["allowed"]]
    rejected.extend(overflow_rejected)

    return {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "account_equity": round(account_equity, 2),
        "portfolio_cap_usd": round(portfolio_cap_usd, 2),
        "total_proposed_notional_usd": round(sum(float(i["recommended_notional_usd"]) for i in final_actionable), 2),
        "actionable_count": len(final_actionable),
        "rejected_count": len(rejected),
        "actionable": final_actionable,
        "rejected": rejected,
    }


def execute_polymarket_paper_ticket(
    db: Session,
    *,
    tenant_id: int | None,
    market_id: str,
    question: str,
    opinion: dict[str, Any],
    yes_bid: float,
    yes_ask: float,
    account_equity: float,
    yes_depth_usd: float,
    no_depth_usd: float | None = None,
    fee_bps: float = 20.0,
    kelly_fraction: float = 0.25,
    min_edge_bps: float = 300.0,
    max_event_exposure_pct: float = 5.0,
    max_book_depth_share: float = 0.20,
) -> dict[str, Any]:
    """Re-verify sizing deterministically and record a paper Polymarket event order in the journal."""
    if AccountRiskFirewall.current_locks(tenant_id=tenant_id):
        return {
            "executed": False,
            "reason_code": "risk_firewall_manual_block",
            "sizing": None,
            "trade_ref": None,
        }

    sized = size_polymarket_event_opinion(
        opinion,
        market_id=market_id,
        yes_bid=yes_bid,
        yes_ask=yes_ask,
        account_equity=account_equity,
        yes_depth_usd=yes_depth_usd,
        no_depth_usd=no_depth_usd,
        fee_bps=fee_bps,
        kelly_fraction=kelly_fraction,
        min_edge_bps=min_edge_bps,
        max_event_exposure_pct=max_event_exposure_pct,
        max_book_depth_share=max_book_depth_share,
        tenant_id=tenant_id,
    )
    if not sized.allowed:
        return {
            "executed": False,
            "reason_code": sized.reason_code,
            "sizing": sized.to_dict(),
            "trade_ref": None,
        }

    now = datetime.now(timezone.utc)
    trade_ref = f"polymarket_paper:{market_id[:28]}:{sized.chosen_outcome}:{uuid.uuid4().hex[:8]}"
    symbol_tag = f"PM:{market_id[:20]}:{sized.chosen_outcome}"
    entry = TradeJournalEntry(
        tenant_id=tenant_id,
        trade_ref=trade_ref,
        account_mode="paper",
        symbol=symbol_tag,
        market="polymarket",
        side="long",
        entry_price=float(sized.effective_entry_price or sized.market_ask or 0.5),
        exit_price=None,
        pnl_usd=0.0,
        pnl_pct=0.0,
        setup_tag="polymarket_event_edge",
        notes=(
            f"Q: {question[:140]} | outcome={sized.chosen_outcome} "
            f"p_side={sized.side_prob:.3f} ask={sized.market_ask:.3f} "
            f"edge={sized.net_edge_bps:.0f}bps shares={sized.recommended_shares} "
            f"notional=${sized.recommended_notional_usd:.2f}"
        ),
        closed_at=now,
    )
    db.add(entry)
    db.flush()
    return {
        "executed": True,
        "reason_code": "paper_ticket_recorded",
        "trade_ref": trade_ref,
        "journal_entry_id": entry.id,
        "sizing": sized.to_dict(),
    }


async def run_polymarket_auto_scan(
    db: Session,
    *,
    tenant_id: int | None = None,
    limit: int = 10,
    min_liquidity_usd: float = 5000.0,
    account_equity: float = 10_000.0,
    opinions_by_market_id: dict[str, dict[str, Any]] | None = None,
    use_tradingagents: bool = False,
    sync_to_daily_card: bool = False,
    min_edge_bps: float = 300.0,
) -> dict[str, Any]:
    """End-to-end Polymarket scanner: Gamma markets -> CLOB books -> Agent/User opinions -> Kelly tickets.

    Optionally persists evaluated candidates into ``daily_card.config`` so the Daily Decision Card
    stays continuously fed. Strictly fail-honest if Gamma or TradingAgents is unavailable.
    """
    feed = await fetch_active_polymarket_markets(limit=limit, min_liquidity_usd=min_liquidity_usd)
    if feed["source_status"] != "live":
        return {
            "source_status": feed["source_status"],
            "error": feed.get("error"),
            "scanned_markets": 0,
            "synced_to_daily_card": False,
            "scan": {
                "actionable_count": 0,
                "rejected_count": 0,
                "total_proposed_notional_usd": 0.0,
                "actionable": [],
                "rejected": [],
            },
        }

    opinions_map = opinions_by_market_id or {}
    candidates: list[dict[str, Any]] = []
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for mkt in feed["markets"]:
        mid = mkt["market_id"]
        yes_bid = mkt.get("yes_bid")
        yes_ask = mkt.get("yes_ask")
        yes_depth = float(mkt.get("liquidity_usd") or 0.0) * 0.1
        no_depth = yes_depth

        if mkt.get("yes_token_id"):
            book = await fetch_polymarket_clob_book(mkt["yes_token_id"])
            if book:
                if book.get("best_bid") is not None:
                    yes_bid = book["best_bid"]
                if book.get("best_ask") is not None:
                    yes_ask = book["best_ask"]
                if book.get("ask_depth_usd") is not None:
                    yes_depth = float(book["ask_depth_usd"])
                if book.get("bid_depth_usd") is not None:
                    no_depth = float(book["bid_depth_usd"])

        op = opinions_map.get(mid)
        if op is None and use_tradingagents:
            try:
                from app.services.tradingagents_adapter import TradingAgentsConfig, run_tradingagents_analysis

                ta_res = run_tradingagents_analysis(
                    symbol=mkt["question"][:120],
                    analysis_date=today_str,
                    asset_type="polymarket",
                    selected_analysts=["news", "sentiment"],
                    config=TradingAgentsConfig(),
                )
                if ta_res.get("estimated_prob") is not None:
                    op = {
                        "market_id": mid,
                        "question": mkt["question"],
                        "estimated_prob": ta_res["estimated_prob"],
                        "confidence": ta_res.get("confidence", 0.6),
                        "risk_veto": ta_res.get("risk_veto", False),
                        "risk_veto_reason": ta_res.get("risk_veto_reason", ""),
                        "thesis": ta_res.get("final_decision", ""),
                    }
            except Exception as exc:
                logger.debug("TradingAgents Polymarket evaluation skipped for %s: %s", mid, exc)

        if op is None:
            continue

        candidates.append({
            "market_id": mid,
            "question": mkt["question"],
            "yes_token_id": mkt.get("yes_token_id", ""),
            "no_token_id": mkt.get("no_token_id", ""),
            "yes_bid": yes_bid,
            "yes_ask": yes_ask,
            "yes_depth_usd": yes_depth,
            "no_depth_usd": no_depth,
            "opinion": op,
        })

    scan = scan_polymarket_edges(
        candidates,
        account_equity=account_equity,
        min_edge_bps=min_edge_bps,
        tenant_id=tenant_id,
    )

    synced = False
    if sync_to_daily_card and candidates:
        from app.services.daily_decision_card_service import save_daily_card_config

        save_daily_card_config(
            db,
            tenant_id,
            {"polymarket_candidates": candidates[:15]},
            updated_by="polymarket_auto_scan",
        )
        synced = True

    return {
        "source_status": "live",
        "error": None,
        "scanned_markets": len(feed["markets"]),
        "evaluated_candidates": len(candidates),
        "synced_to_daily_card": synced,
        "scan": scan,
    }
