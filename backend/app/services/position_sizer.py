"""Institutional R-Multiple Position Sizer across Crypto, US, HK, and A-Share markets."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from app.services.order_ticket_notifier import normalize_market_id
from app.services.paper_signal_service import calc_liquidation_price


@dataclass
class PositionSizeResult:
    symbol: str
    market: str
    side: str
    entry_price: float
    stop_loss: float
    take_profit: float | None
    account_equity: float
    risk_pct: float
    risk_budget: float
    stop_distance: float
    stop_distance_pct: float
    recommended_qty: float
    notional_value: float
    equity_utilization_pct: float
    leverage: float
    reward_risk_ratio: float | None
    est_liquidation_price: float | None
    lot_rule: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "market": self.market,
            "side": self.side,
            "entry_price": round(self.entry_price, 6),
            "stop_loss": round(self.stop_loss, 6),
            "take_profit": round(self.take_profit, 6) if self.take_profit is not None else None,
            "account_equity": round(self.account_equity, 2),
            "risk_pct": round(self.risk_pct, 3),
            "risk_budget": round(self.risk_budget, 2),
            "stop_distance": round(self.stop_distance, 6),
            "stop_distance_pct": round(self.stop_distance_pct, 3),
            "recommended_qty": self.recommended_qty,
            "notional_value": round(self.notional_value, 2),
            "equity_utilization_pct": round(self.equity_utilization_pct, 2),
            "leverage": round(self.leverage, 2),
            "reward_risk_ratio": round(self.reward_risk_ratio, 2) if self.reward_risk_ratio is not None else None,
            "est_liquidation_price": round(self.est_liquidation_price, 6) if self.est_liquidation_price is not None else None,
            "lot_rule": self.lot_rule,
            "warnings": self.warnings,
        }


def compute_position_size(
    *,
    symbol: str,
    side: str,
    entry_price: float,
    stop_loss: float,
    account_equity: float,
    risk_pct: float = 1.0,
    take_profit: float | None = None,
    leverage: float = 1.0,
    max_position_pct: float = 35.0,
    hk_lot_size: int = 100,
) -> PositionSizeResult:
    """Calculate risk-budget-aligned position quantity with market lot rules and safety checks."""
    clean_sym = symbol.strip().upper()
    mkt = normalize_market_id(None, clean_sym)
    clean_side = "sell" if str(side).lower() in ("sell", "short") else "buy"
    lev = max(1.0, min(float(leverage or 1.0), 50.0))

    if entry_price <= 0:
        raise ValueError("entry_price must be > 0")
    if stop_loss <= 0:
        raise ValueError("stop_loss must be > 0")
    if account_equity <= 0:
        raise ValueError("account_equity must be > 0")
    if risk_pct <= 0 or risk_pct > 25:
        raise ValueError("risk_pct must be between 0 and 25%")

    warnings: list[str] = []
    if clean_side == "buy" and stop_loss >= entry_price:
        raise ValueError("做多止损价必须低于入场价")
    if clean_side == "sell" and stop_loss <= entry_price:
        raise ValueError("做空止损价必须高于入场价")

    if mkt == "a_share" and clean_side == "sell":
        warnings.append("A股普通账户不支持裸做空（T+1 限制），请确认仅用于平仓或融券")

    stop_dist = abs(entry_price - stop_loss)
    stop_dist_pct = (stop_dist / entry_price) * 100.0
    risk_budget = account_equity * (risk_pct / 100.0)
    raw_qty = risk_budget / stop_dist

    # Cap by max allowed notional exposure (account_equity * leverage * max_position_pct / 100)
    cap_pct = min(max(float(max_position_pct), 0.0), 100.0)
    max_notional = account_equity * lev * (cap_pct / 100.0)
    max_qty_by_cap = max_notional / entry_price
    if raw_qty > max_qty_by_cap:
        raw_qty = max_qty_by_cap
        warnings.append(f"已按单仓上限 {cap_pct:.2f}%（杠杆 {lev:.1f}x）自动限幅")

    # Apply market-specific lot rounding (never round UP — that would overstate the risk budget)
    if mkt == "a_share":
        lot_rule = "A股 100 股/手（T+1）"
        qty = float(math.floor(raw_qty / 100.0) * 100)
        if qty < 100 and raw_qty > 0:
            warnings.append("按当前风险预算不足 1 手（100股），已输出 0 股；可适度放宽单笔风险或换低价标的")
    elif mkt == "hk_stock":
        lot = max(1, int(hk_lot_size or 100))
        lot_rule = f"港股 {lot} 股/手"
        qty = float(math.floor(raw_qty / lot) * lot)
        if qty < lot and raw_qty > 0:
            warnings.append(f"按当前风险预算不足 1 手（{lot}股）")
    elif mkt == "us_stock":
        lot_rule = "美股整股（支持 1 股起）"
        qty = float(math.floor(raw_qty + 1e-9))
        if qty < 1 and raw_qty > 0:
            warnings.append("按当前风险预算不足 1 股，已输出 0 股；可适度放宽单笔风险或换低价标的")
    else:
        lot_rule = "Crypto 连续小数精度"
        if entry_price >= 1000:
            decimals = 4
        elif entry_price >= 1:
            decimals = 3
        else:
            # Price-scaled precision so sub-$1 assets keep a meaningful lot size
            decimals = min(8, max(1, int(math.ceil(-math.log10(entry_price))) + 3))
        scale = 10.0 ** decimals
        qty = math.floor(raw_qty * scale + 1e-9) / scale
        if qty <= 0 and raw_qty > 0:
            warnings.append(
                f"按当前风险预算可买数量低于最小精度（{decimals} 位小数），已输出 0；可适度放宽单笔风险"
            )

    notional = qty * entry_price
    util_pct = (notional / (account_equity * lev)) * 100.0 if account_equity > 0 else 0.0

    rr: float | None = None
    if take_profit is not None and take_profit > 0:
        if (clean_side == "buy" and take_profit > entry_price) or (clean_side == "sell" and take_profit < entry_price):
            rr = abs(take_profit - entry_price) / stop_dist
            if rr < 1.5:
                warnings.append(f"盈亏比 {rr:.2f}R 偏低（建议 >= 1.5R）")
        else:
            warnings.append("止盈价方向与开仓方向不一致，请核对")

    est_liq: float | None = None
    if mkt == "crypto" and lev > 1.0:
        # Single source of truth: the exact helper the paper ledger liquidates at.
        est_liq = calc_liquidation_price("long" if clean_side == "buy" else "short", entry_price, lev)
        if est_liq is not None:
            if clean_side == "buy" and est_liq >= stop_loss:
                warnings.append(f"预估强平价 {est_liq:.4f} 高于止损价，请降低杠杆！")
            elif clean_side == "sell" and est_liq <= stop_loss:
                warnings.append(f"预估强平价 {est_liq:.4f} 低于止损价，请降低杠杆！")

    return PositionSizeResult(
        symbol=clean_sym,
        market=mkt,
        side=clean_side,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        account_equity=account_equity,
        risk_pct=risk_pct,
        risk_budget=risk_budget,
        stop_distance=stop_dist,
        stop_distance_pct=stop_dist_pct,
        recommended_qty=qty,
        notional_value=notional,
        equity_utilization_pct=util_pct,
        leverage=lev,
        reward_risk_ratio=rr,
        est_liquidation_price=est_liq,
        lot_rule=lot_rule,
        warnings=warnings,
    )
