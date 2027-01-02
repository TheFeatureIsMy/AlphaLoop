from __future__ import annotations

import logging
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class FailureCluster:
    cluster_name: str
    trade_count: int
    total_loss: float
    avg_loss_pct: float
    example_trade_ids: list[str]
    suggested_fix: str
    strategy_id: str | None = None


CLUSTER_SUGGESTIONS = {
    "entered_before_reclaim_confirmation": "Require confirmed_sweep state before entry — add reclaim confirmation filter",
    "stop_too_close_to_liquidity_pool": "止损距离过窄易被短线插针扫损 — 建议适当放宽止损幅度或提高 ATR 缓冲系数 (stop_policy)",
    "failed_due_to_news_shock": "单笔回撤过大（极端波动/消息冲击）— 建议收紧单笔风险上限或启用高波动过滤",
    "failed_due_to_panic": "Add market_regime NOT IN ['panic'] to entry conditions",
    "failed_due_to_high_volatility": "极短持仓高波动止损 — 建议在高波动环境下降低仓位或增加入场确认延迟",
    "ai_cache_expired_reduced_size": "Increase AI cache refresh frequency or TTL",
    "ai_cache_missing": "Ensure AI Slow Track is running before live trading",
    "snapshot_disconnect_emergency_close": "Check Redis/network reliability, increase max_snapshot_miss_ticks",
    "liquidation_leverage_too_high": "触发强平亏损 — 建议降低杠杆倍数并确保硬止损距离远早于强平价",
    "stop_loss_hit_trend_reversal": "常规止损离场（趋势未延续）— 建议加强大周期趋势过滤或提高入场动量阈值",
    "signal_exit_whipsaw": "反向信号平仓产生震荡磨损 — 建议在震荡市提高出场确认门槛或拉长冷却周期",
    "unclassified_loss": "建议复盘入场结构、持仓周期与止损位设置",
}


def _severity_from_loss(total_loss: float, count: int) -> str:
    abs_loss = abs(float(total_loss or 0.0))
    if abs_loss > 1000 or count >= 20:
        return "critical"
    if abs_loss > 500 or count >= 10:
        return "high"
    if abs_loss > 100 or count >= 4:
        return "medium"
    return "low"


def _parse_uuid_or_none(raw: Any) -> uuid.UUID | None:
    if raw is None:
        return None
    if isinstance(raw, uuid.UUID):
        return raw
    try:
        return uuid.UUID(str(raw).strip())
    except (ValueError, TypeError, AttributeError):
        return None


def cluster_failures(
    trades: list[dict],
    labels: dict[str, list[str]],
) -> list[FailureCluster]:
    clusters: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "count": 0,
        "total_loss": 0.0,
        "pct_losses": [],
        "ids": [],
        "strategy_ids": Counter(),
    })

    for trade in trades:
        trade_id = str(trade.get("trade_id", ""))
        profit_pct = float(trade.get("profit_pct", 0.0) or 0.0)
        # Cluster on the DOLLAR loss only. profit_pct is a percentage and must never
        # be substituted into the dollar total_loss field (unit mixing), and a trade
        # with profit_abs >= 0 is not a failure even if profit_pct < 0.
        raw_abs = trade.get("profit_abs")
        if raw_abs is None:
            continue
        try:
            profit_abs = float(raw_abs)
        except (TypeError, ValueError):
            continue
        if profit_abs >= 0:
            continue

        trade_labels = labels.get(trade_id, [])
        if not trade_labels:
            trade_labels = ["unclassified_loss"]

        primary = trade_labels[0]
        clusters[primary]["count"] += 1
        clusters[primary]["total_loss"] += profit_abs
        clusters[primary]["pct_losses"].append(profit_pct)
        if len(clusters[primary]["ids"]) < 5:
            clusters[primary]["ids"].append(trade_id)
        sid = trade.get("strategy_id")
        if sid:
            clusters[primary]["strategy_ids"][str(sid)] += 1

    result: list[FailureCluster] = []
    for name, data in clusters.items():
        cnt = data["count"]
        avg_loss_pct = (sum(data["pct_losses"]) / cnt) if cnt > 0 else 0.0
        dominant_sid = (
            data["strategy_ids"].most_common(1)[0][0]
            if data["strategy_ids"]
            else None
        )
        result.append(FailureCluster(
            cluster_name=name,
            trade_count=cnt,
            total_loss=round(data["total_loss"], 4),
            avg_loss_pct=round(avg_loss_pct, 4),
            example_trade_ids=data["ids"],
            suggested_fix=CLUSTER_SUGGESTIONS.get(name, "Review trade setup and market conditions"),
            strategy_id=dominant_sid,
        ))

    result.sort(key=lambda c: c.total_loss)
    return result


def generate_optimization_suggestions(clusters: list[FailureCluster]) -> list[str]:
    return [c.suggested_fix for c in clusters if c.suggested_fix]


# ---------------------------------------------------------------------------
# DB persistence layer — FailureClusterRecord
# ---------------------------------------------------------------------------

def _coerce_cluster_item(item: FailureCluster | dict[str, Any]) -> FailureCluster:
    if isinstance(item, FailureCluster):
        return item
    name = str(item.get("cluster_name") or item.get("label") or "unclassified_loss")
    raw_ids = item.get("example_trade_ids") or item.get("representative_trade_ids") or []
    ids = [str(x) for x in raw_ids] if isinstance(raw_ids, list) else []
    return FailureCluster(
        cluster_name=name,
        trade_count=int(item.get("trade_count") or item.get("sample_size") or 0),
        total_loss=float(item.get("total_loss") or 0.0),
        avg_loss_pct=float(item.get("avg_loss_pct") or item.get("avg_loss") or 0.0),
        example_trade_ids=ids,
        suggested_fix=str(item.get("suggested_fix") or CLUSTER_SUGGESTIONS.get(name, "")),
        strategy_id=item.get("strategy_id"),
    )


def save_clusters(
    db: Session,
    clusters: list[FailureCluster | dict[str, Any]],
    strategy_id: str | uuid.UUID | None = None,
    tenant_id: int | None = None,
) -> list:
    """Persist a batch of FailureCluster instances (or serialized dicts) to
    ``failure_clusters`` table, returning the created ORM rows.

    Existing *active* rows for the same ``(tenant_id, strategy_id)`` are marked
    ``status='archived'`` before inserting the fresh batch, so the table
    always reflects the latest clustering run.
    """
    from app.domain.shadow_strategy import FailureClusterRecord

    coerced = [_coerce_cluster_item(c) for c in clusters]
    explicit_sid = _parse_uuid_or_none(strategy_id)

    # Archive previous active clusters matching the target scope
    archive_sids = {
        explicit_sid or _parse_uuid_or_none(c.strategy_id)
        for c in coerced
    }
    for sid in archive_sids:
        aq = db.query(FailureClusterRecord).filter(
            FailureClusterRecord.status == "active",
        )
        if tenant_id is not None:
            aq = aq.filter(FailureClusterRecord.tenant_id == tenant_id)
        if sid is not None:
            aq = aq.filter(FailureClusterRecord.strategy_id == sid)
        else:
            aq = aq.filter(FailureClusterRecord.strategy_id.is_(None))
        aq.update({"status": "archived"})

    rows = []
    for cluster in coerced:
        row_sid = explicit_sid or _parse_uuid_or_none(cluster.strategy_id)
        row = FailureClusterRecord(
            tenant_id=tenant_id,
            strategy_id=row_sid,
            label=cluster.cluster_name,
            sample_size=cluster.trade_count,
            total_loss=cluster.total_loss,
            avg_loss=cluster.avg_loss_pct,
            common_features={
                "suggested_fix": cluster.suggested_fix,
            },
            representative_trade_ids=cluster.example_trade_ids,
            status="active",
        )
        db.add(row)
        rows.append(row)

    db.flush()
    logger.info(
        "Saved %d failure clusters for tenant=%s strategy=%s",
        len(rows),
        tenant_id,
        strategy_id,
    )
    return rows


def load_clusters(
    db: Session,
    strategy_id: str | uuid.UUID | None = None,
    status: str = "active",
    tenant_id: int | None = None,
) -> list:
    """Load FailureClusterRecord rows from DB, optionally filtered by
    tenant, strategy, and status. Returns ORM instances."""
    from app.domain.shadow_strategy import FailureClusterRecord

    q = db.query(FailureClusterRecord)
    if tenant_id is not None:
        q = q.filter(FailureClusterRecord.tenant_id == tenant_id)
    if strategy_id:
        _strategy_id = _parse_uuid_or_none(strategy_id)
        if _strategy_id is not None:
            q = q.filter(FailureClusterRecord.strategy_id == _strategy_id)
    q = q.filter(FailureClusterRecord.status == status)
    q = q.order_by(FailureClusterRecord.total_loss.asc())
    return q.all()


# ---------------------------------------------------------------------------
# Live FailureClusteringService — ExecutionTrade + PaperSignalPosition
# ---------------------------------------------------------------------------

def _parse_deployment_id(source_type: str | None) -> int | None:
    src = str(source_type or "")
    if not src.startswith("deployment:"):
        return None
    try:
        return int(src.split(":", 2)[1])
    except (IndexError, ValueError):
        return None


def _duration_hours(opened_at: Any, closed_at: Any) -> float:
    if not opened_at or not closed_at:
        return 0.0
    o = opened_at.replace(tzinfo=None) if getattr(opened_at, "tzinfo", None) else opened_at
    c = closed_at.replace(tzinfo=None) if getattr(closed_at, "tzinfo", None) else closed_at
    return max(0.0, (c - o).total_seconds() / 3600.0)


class FailureClusteringService:
    """Failure clustering service — aggregates losing trades from both ExecutionTrade
    and V3 PaperSignalPosition ledgers using the caller's tenant-scoped DB session."""

    async def get_summary(
        self,
        strategy_run_id: Optional[str] = None,
        *,
        db: Session | None = None,
        strategy_id: Optional[str] = None,
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        from sqlalchemy import select
        from app.database import SessionLocal
        from app.domain.order import ExecutionTrade
        from app.domain.paper_signal import PaperSignalPosition
        from app.models.v3_execution import StrategyDeployment

        owns_db = db is None
        session = db if db is not None else SessionLocal()
        try:
            trade_dicts: list[dict[str, Any]] = []
            labels_map: dict[str, list[str]] = {}
            regime_buckets: dict[tuple[str, str], dict[str, Any]] = defaultdict(
                lambda: {"count": 0, "total_loss": 0.0}
            )

            # 1) Legacy / Freqtrade ExecutionTrade losing trades
            if not strategy_id:
                stmt = select(ExecutionTrade).where(
                    ExecutionTrade.status == "closed",
                    ExecutionTrade.profit_abs < 0,
                )
                if strategy_run_id:
                    run_uuid = _parse_uuid_or_none(strategy_run_id)
                    if run_uuid is not None:
                        stmt = stmt.where(ExecutionTrade.strategy_run_id == run_uuid)
                stmt = stmt.order_by(ExecutionTrade.closed_at.desc()).limit(200)
                exec_trades = list(session.scalars(stmt).all())
                for t in exec_trades:
                    tid = str(t.id)
                    # ExecutionTrade.profit_pct stores freqtrade's profit_ratio (0.015 = +1.5%), so
                    # the conversion is unconditional. A leveraged loss exceeds 1.0, and a magnitude
                    # test would leave it in ratio units and report a -135% loss as -1.35%.
                    pct_display = float(t.profit_pct or 0.0) * 100.0
                    loss_abs = float(t.profit_abs or 0.0)
                    dur_h = _duration_hours(t.opened_at, t.closed_at)
                    lbls = self._auto_label(t)
                    labels_map[tid] = lbls
                    trade_dicts.append({
                        "trade_id": tid,
                        "profit_pct": round(pct_display, 4),
                        "profit_abs": loss_abs,
                        "symbol": t.symbol,
                        "duration_hours": dur_h,
                        "strategy_id": None,
                    })
                    regime_key = f"{t.source_system or 'execution'} · {(t.side or 'long').upper()}"
                    regime_buckets[(regime_key, lbls[0])]["count"] += 1
                    regime_buckets[(regime_key, lbls[0])]["total_loss"] += loss_abs

            # 2) V3 Managed Paper Deployments & Paper Signal Ledger losing positions
            if not strategy_run_id:
                dep_q = session.query(StrategyDeployment)
                if tenant_id is not None:
                    dep_q = dep_q.filter(StrategyDeployment.tenant_id == tenant_id)
                dep_rows = dep_q.all()
                dep_map: dict[int, StrategyDeployment] = {d.id: d for d in dep_rows}

                matching_dep_ids: set[int] | None = None
                if strategy_id:
                    target_sid = str(strategy_id).strip()
                    matching_dep_ids = {
                        d.id for d in dep_rows
                        if d.strategy_id and str(d.strategy_id).strip() == target_sid
                    }

                pq = session.query(PaperSignalPosition).filter(
                    PaperSignalPosition.status == "closed",
                    PaperSignalPosition.pnl_usdt < 0,
                )
                if tenant_id is not None:
                    pq = pq.filter(PaperSignalPosition.tenant_id == tenant_id)
                paper_rows = pq.order_by(PaperSignalPosition.closed_at.desc()).limit(250).all()

                for p in paper_rows:
                    dep_id = _parse_deployment_id(p.source_type)
                    if matching_dep_ids is not None and (dep_id is None or dep_id not in matching_dep_ids):
                        continue
                    dep = dep_map.get(dep_id) if dep_id is not None else None
                    dep_strategy_id = str(dep.strategy_id) if (dep and dep.strategy_id) else None
                    tid = f"paper:{p.id}"
                    loss_abs = float(p.pnl_usdt or 0.0)
                    pct_val = float(p.pnl_pct or 0.0)
                    dur_h = _duration_hours(p.opened_at, p.closed_at)
                    lbls = self._auto_label_paper(p, dur_h)
                    labels_map[tid] = lbls
                    trade_dicts.append({
                        "trade_id": tid,
                        "profit_pct": round(pct_val, 4),
                        "profit_abs": loss_abs,
                        "symbol": p.symbol,
                        "duration_hours": dur_h,
                        "strategy_id": dep_strategy_id,
                    })
                    src_label = (dep.name[:24] if dep and dep.name else (p.source_type or "paper"))
                    regime_key = f"{src_label} · {(p.side or 'long').upper()}"
                    regime_buckets[(regime_key, lbls[0])]["count"] += 1
                    regime_buckets[(regime_key, lbls[0])]["total_loss"] += loss_abs

            if not trade_dicts:
                return {
                    "state": "healthy",
                    "reason_codes": [],
                    "available_actions": [],
                    "total_loss_trades": 0,
                    "total_loss_amount": 0.0,
                    "clusters": [],
                    "regime_matrix": [],
                    "common_reject_reasons": [],
                    "labels": [],
                }

            clusters = cluster_failures(trade_dicts, labels_map)
            total_loss = sum(float(t["profit_abs"]) for t in trade_dicts)
            regime_matrix = [
                {
                    "regime": regime,
                    "failure_type": ftype,
                    "count": cell["count"],
                    "total_loss": round(cell["total_loss"], 2),
                }
                for (regime, ftype), cell in sorted(
                    regime_buckets.items(),
                    key=lambda kv: kv[1]["total_loss"],
                )
            ]

            return {
                "state": "healthy",
                "reason_codes": [],
                "available_actions": [
                    {"type": "refresh_clusters", "enabled": True, "label": "刷新聚类分析"},
                    {"type": "generate_optimization", "enabled": True, "label": "生成优化建议"},
                ],
                "total_loss_trades": len(trade_dicts),
                "total_loss_amount": round(total_loss, 2),
                "clusters": [
                    {
                        "cluster_id": None,
                        "cluster_name": c.cluster_name,
                        "label": c.cluster_name,
                        "trade_count": c.trade_count,
                        "total_loss": round(c.total_loss, 2),
                        "avg_loss_pct": round(c.avg_loss_pct, 2),
                        "example_trade_ids": c.example_trade_ids,
                        "suggested_fix": c.suggested_fix,
                        "severity": _severity_from_loss(c.total_loss, c.trade_count),
                        "strategy_id": c.strategy_id,
                    }
                    for c in clusters
                ],
                "regime_matrix": regime_matrix,
                "common_reject_reasons": [],
                "labels": sorted({lbl for ls in labels_map.values() for lbl in ls}),
            }
        except Exception as exc:
            logger.exception("Failure clustering failed: %s", exc)
            return {
                "state": "data_source_unavailable",
                "reason_codes": [str(exc)],
                "available_actions": [],
                "total_loss_trades": 0,
                "total_loss_amount": 0.0,
                "clusters": [],
                "regime_matrix": [],
                "common_reject_reasons": [],
                "labels": [],
            }
        finally:
            if owns_db:
                session.close()

    async def get_clusters(
        self,
        strategy_run_id: Optional[str] = None,
        *,
        db: Session | None = None,
        strategy_id: Optional[str] = None,
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        summary = await self.get_summary(
            strategy_run_id,
            db=db,
            strategy_id=strategy_id,
            tenant_id=tenant_id,
        )
        return {
            "state": summary["state"],
            "reason_codes": summary["reason_codes"],
            "clusters": summary["clusters"],
        }

    async def get_labels(
        self,
        strategy_run_id: Optional[str] = None,
        *,
        db: Session | None = None,
        strategy_id: Optional[str] = None,
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        summary = await self.get_summary(
            strategy_run_id,
            db=db,
            strategy_id=strategy_id,
            tenant_id=tenant_id,
        )
        return {
            "state": summary["state"],
            "reason_codes": summary["reason_codes"],
            "labels": summary["labels"],
        }

    async def get_regime_matrix(
        self,
        *,
        db: Session | None = None,
        strategy_id: Optional[str] = None,
        tenant_id: int | None = None,
    ) -> dict[str, Any]:
        summary = await self.get_summary(
            db=db,
            strategy_id=strategy_id,
            tenant_id=tenant_id,
        )
        return {
            "state": summary["state"],
            "reason_codes": summary["reason_codes"],
            "regime_matrix": summary["regime_matrix"],
        }

    @staticmethod
    def _auto_label(trade: Any) -> list[str]:
        """Auto-label a losing ExecutionTrade based on its characteristics."""
        labels: list[str] = []
        profit_pct = float(trade.profit_pct or 0)
        duration_hours = _duration_hours(trade.opened_at, trade.closed_at)

        # Quick loss (< 30 min) suggests stop hit or volatility
        if duration_hours < 0.5 and profit_pct < -0.02:
            labels.append("stop_too_close_to_liquidity_pool")
        elif duration_hours < 0.1:
            labels.append("failed_due_to_high_volatility")

        # Large loss suggests news/panic
        if profit_pct < -0.05:
            labels.append("failed_due_to_news_shock")

        if not labels:
            labels.append("unclassified_loss")

        return labels

    @staticmethod
    def _auto_label_paper(pos: Any, duration_hours: float) -> list[str]:
        """Auto-label a losing PaperSignalPosition using exit_reason, duration, and loss magnitude."""
        labels: list[str] = []
        reason = str(getattr(pos, "exit_reason", "") or "").lower()
        pnl_pct = float(getattr(pos, "pnl_pct", 0.0) or 0.0)  # percentage points, e.g. -5.2

        if "liquidat" in reason:
            labels.append("liquidation_leverage_too_high")
        elif "stop_loss" in reason or "sl" in reason:
            if duration_hours < 0.5:
                labels.append("stop_too_close_to_liquidity_pool")
            elif pnl_pct <= -6.0:
                labels.append("failed_due_to_news_shock")
            else:
                labels.append("stop_loss_hit_trend_reversal")
        elif "paper_broker_close" in reason or "dud" in reason or "signal" in reason:
            labels.append("signal_exit_whipsaw")
        else:
            if duration_hours < 0.25:
                labels.append("failed_due_to_high_volatility")
            elif pnl_pct <= -6.0:
                labels.append("failed_due_to_news_shock")

        if not labels:
            labels.append("unclassified_loss")
        return labels
