"""Canonical A-share strategy presets integrated into AlphaLoop.

Contains three validated StrategyRuleDSL v2.5 packages:
  1. qmom_csi300       — Primary winner: Low-Vol Quality Momentum (40% 6m mom + 35% low vol + 25% low MAX20)
  2. pool_rebound_ref  — Colleague's original Pool Rebound strategy (preserved as baseline/reference)
  3. regime_router_3leg — 3-leg Regime Router reference (Bull/Range/Bear + Meta-Router contract)
"""
from __future__ import annotations

from typing import Any

QMOM_CSI300_TOP10_SYMBOLS_20261223 = [
    "600036.SH",  # 招商银行
    "601169.SH",  # 北京银行
    "600018.SH",  # 上港集团
    "600900.SH",  # 长江电力
    "600674.SH",  # 川投能源
    "600019.SH",  # 宝钢股份
    "300498.SZ",  # 温氏股份
    "601318.SH",  # 中国平安
    "000538.SZ",  # 云南白药
    "600519.SH",  # 贵州茅台
]

QMOM_CSI300_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1d",
    "symbols": list(QMOM_CSI300_TOP10_SYMBOLS_20261223),
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "a_share",
        "exchange": "sse",
        "filters": {
            "quote_asset": "CNY",
            "min_24h_volume": 50_000_000.0,
            "max_spread_bps": 30.0,
            "exclude_stables": False,
            "exclude_leveraged_tokens": False,
            "min_listing_days": 180,
        },
        "rank_by": "low_vol_quality_momentum",
        "rank_direction": "desc",
        "top_k": 10,
        "hold_rank_buffer": 25,
        "max_per_sector": 2,
        "rebalance_interval": "1M",
        "max_open_trades": 10,
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "sma",
                "cross_params": {"period": 20},
                "direction": "crosses_above",
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "sma",
                "cross_params": {"period": 120},
                "direction": "crosses_below",
            },
        ],
    },
    "filters": [],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.10},
    "risk": {
        "stoploss": -0.15,
        "trailing_stop": False,
        "max_open_trades": 10,
    },
    "metadata": {
        "name": "Q-Mom 低波质量动量 (沪深300核心)",
        "description": (
            "核心主力策略：40% 6月动量(RET120) + 35% 60日低波(-VOL60) + 25% 低MAX20妖股特征。"
            "月度调仓，Top 10买入、跌出Top 25卖出（缓冲带降换手），同行业最多2只。"
            "全市场沪深300(300/300)回测(2016-2026-12-23, 无前视, T+1, 0.15%/边)："
            "全年化+17.6% / MDD -22.1% / 夏普1.19 / OOS 2022-2026 +16.9%(MDD -12.7%) / 月胜65.6%。"
            "实盘扣除调样幸存者偏差建议保守预算10%-14%/年。"
        ),
        "tags": ["a_share", "csi300", "q_mom", "low_vol", "momentum", "production"],
        "author": "AlphaLoop Research",
        "factor_weights": {"ret_120": 0.40, "neg_vol_60": 0.35, "neg_max_20": 0.25},
        "backtest_summary": {
            "universe": "CSI300 (300/300)",
            "period": "2016-01-04~2026-12-23",
            "cost_per_side": 0.0015,
            "cagr_pct": 17.6,
            "max_drawdown_pct": -22.1,
            "sharpe": 1.19,
            "oos_cagr_pct": 16.9,
            "oos_mdd_pct": -12.7,
            "monthly_win_rate_pct": 65.6,
            "trade_win_rate_pct": 54.3,
        },
    },
}

POOL_REBOUND_REF_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1w",
    "symbols": ["300750.SZ", "600298.SH", "600026.SH", "000100.SZ", "510300.SH"],
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "a_share",
        "exchange": "sse",
        "filters": {
            "quote_asset": "CNY",
            "min_24h_volume": 20_000_000.0,
            "max_spread_bps": 30.0,
            "exclude_stables": False,
            "exclude_leveraged_tokens": False,
            "min_listing_days": 400,
        },
        "rank_by": "rs_leaders",
        "rank_direction": "desc",
        "top_k": 10,
        "rebalance_interval": "1w",
        "max_open_trades": 5,
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "sma",
                "cross_params": {"period": 30},
                "direction": "crosses_below",
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 6},
                "operator": "<",
                "value": 35,
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "sma",
                "cross_params": {"period": 30},
                "direction": "crosses_above",
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 6},
                "operator": ">",
                "value": 65,
            },
        ],
    },
    "filters": [],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.20},
    "risk": {
        "stoploss": -0.05,
        "trailing_stop": False,
        "max_open_trades": 5,
        "cooldown": 2,
    },
    "metadata": {
        "name": "同事参考 · 池化超跌反弹 (Pool Rebound Ref)",
        "description": (
            "保留同事原始 pool_rebound 思路作为参考对照：周线收盘 < MA30、当周急跌 ≥ 3%、"
            "按相对510300 26周强弱排序，+10%止盈 / -5%止损 / 最多2周。"
            "审计警示：原脚本存在RS未来函数(MOM[s].get(d))与跳过入场周检查；"
            "彻底修复无前视+T+1后，全300股(2016-2026)为 +1.8%/年@0.15% (OOS -4.8%) / -3.3%/年@0.30%。仅作参考。"
        ),
        "tags": ["a_share", "reference", "colleague", "pool_rebound", "oversold"],
        "author": "Colleague Baseline (Audited)",
        "audit_warning": (
            "Original build_pool_report.py contained entry-week RS lookahead and skipped "
            "entry-week SL checks. Verified causal CSI300 CAGR: +1.8% (0.15%) / -3.3% (0.30%)."
        ),
        "original_rules": {
            "trend_filter": "close < weekly SMA(30)",
            "trigger": "weekly drop <= -3%",
            "rank": "26w_mom - 510300_26w_mom >= 0 (must use prior Friday close)",
            "tp_pct": 0.10,
            "sl_pct": -0.05,
            "max_hold_weeks": 2,
        },
    },
}

REGIME_ROUTER_3LEG_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1w",
    "symbols": ["600026.SH", "000100.SZ", "300750.SZ", "600298.SH"],
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "a_share",
        "exchange": "sse",
        "filters": {
            "quote_asset": "CNY",
            "min_24h_volume": 20_000_000.0,
            "max_spread_bps": 30.0,
            "exclude_stables": False,
            "exclude_leveraged_tokens": False,
            "min_listing_days": 180,
        },
        "rank_by": "composite",
        "rank_direction": "desc",
        "top_k": 4,
        "max_per_sector": 2,
        "rebalance_interval": "1w",
        "max_open_trades": 4,
    },
    "entry": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "sma",
                "cross_params": {"period": 30},
                "direction": "crosses_above",
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 6},
                "operator": "<",
                "value": 32,
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "sma",
                "cross_params": {"period": 30},
                "direction": "crosses_below",
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 6},
                "operator": ">",
                "value": 72,
            },
        ],
    },
    "filters": [],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.25},
    "risk": {
        "stoploss": -0.08,
        "trailing_stop": False,
        "max_open_trades": 4,
    },
    "metadata": {
        "name": "三态组合路由 · 牛震熊 (Meta-Router Ref)",
        "description": (
            "3个独立子策略(Bull滚仓/Range箱体/Bear反弹) + 极简宏观Meta-Router(510300滞后2周确认) + 等权/共享槽位对照。"
            "实证结论：产品当前StrategyV2仅支持单DSL+CapitalPool，上层路由器与净额下单层已在 "
            "backend/app/services/portfolio_router_service.py 提供无侵入服务契约。"
            "4票实测(2016-2026)：合并硬切A(+69.4%, 23+ -8.8%) vs 固定等权1/3死切B(+18.6%, Sh 0.35) "
            "vs 软权重Router C(+18.6%, Sh 0.26) vs 去熊腿共享槽位B++(+70.8%, 23+ +0.8%, 换手-20%)。"
        ),
        "tags": ["a_share", "meta_router", "multi_leg", "regime_switching", "architecture"],
        "author": "AlphaLoop Research",
        "architecture": "meta_router_3leg",
        "service_module": "app.services.portfolio_router_service",
        "sub_strategies": {
            "bull": "底仓60% + 回踩MA12企稳最多滚仓2次各+20%, 跌破MA30清仓 (独立+47.9%, 23+ -18.3%)",
            "range": "26周箱体下沿<=30%分位+企稳买, 上沿>=78%分位高抛 (独立+12.5%, 23+ +23.3%)",
            "bear": "空头态恐慌急跌抢反弹, +10%/-6%/最多3周 (独立-6.7%, 23+ -0.8% -> 建议默认关停)",
        },
        "soft_weight_matrix": {
            "BULL": {"bull": 0.65, "range": 0.30, "bear": 0.05},
            "RANGE": {"bull": 0.25, "range": 0.45, "bear": 0.15},
            "BEAR": {"bull": 0.00, "range": 0.15, "bear": 0.30},
        },
        "recommended_mode": "shared_slot",
    },
}

A_SHARE_STRATEGY_PRESETS: list[dict[str, Any]] = [
    {
        "key": "qmom_csi300",
        "name": "Q-Mom 低波质量动量 (沪深300核心)",
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": QMOM_CSI300_DSL["metadata"]["description"],
        "dsl": QMOM_CSI300_DSL,
    },
    {
        "key": "pool_rebound_ref",
        "name": "同事参考 · 池化超跌反弹 (Pool Rebound Ref)",
        "strategy_type": "rule_dsl",
        "source_type": "manual",
        "description": POOL_REBOUND_REF_DSL["metadata"]["description"],
        "dsl": POOL_REBOUND_REF_DSL,
    },
    {
        "key": "regime_router_3leg",
        "name": "三态组合路由 · 牛震熊 (Meta-Router Ref)",
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": REGIME_ROUTER_3LEG_DSL["metadata"]["description"],
        "dsl": REGIME_ROUTER_3LEG_DSL,
    },
]


CRYPTO_CORE_TREND_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "4h",
    "symbols": ["BTC/USDT", "ETH/USDT", "SOL/USDT"],
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 48,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_lower",
                "cross_params": {"period": 20, "std": 1.3},
                "direction": "crosses_above",
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 64,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 52,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_upper",
                "cross_params": {"period": 20, "std": 1.3},
                "direction": "crosses_below",
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 36,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
        ],
    },
    "filters": [
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "<=",
            "value": 0.0004,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.20},
    "risk": {
        "stoploss": -0.045,
        "trailing_stop": True,
        "trailing_stop_positive": 0.025,
        "trailing_stop_positive_offset": 0.045,
        "minimal_roi": {"0": 0.12},
        "max_open_trades": 5,
        "leverage": 2.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 18_000_000.0,
            "max_spread_bps": 10.0,
            "max_24h_range_pct": 10.5,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "rs_leaders",
        "rank_direction": "desc",
        "top_k": 10,
        "rebalance_interval": "4h",
        "max_open_trades": 5,
    },
    "metadata": {
        "name": "Tier 1 · 主流币动态扫描双向 (Core Bidir 4h/1d · 2x)",
        "description": (
            "全市场动态筛选 24h 成交 ≥ $18M、振幅 ≤ 10.5% 的永续主流 (Top 10)，1d 定多空大势 + 4h 浅回踩/反抽高胜率双向执行 (2x 逐仓)。"
        ),
        "tags": ["crypto", "tier1", "core", "4h", "mtf", "bidirectional", "dynamic_screener"],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_SNOWBALL_1H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1h",
    "symbols": ["SOL/USDT", "DOGE/USDT", "SUI/USDT", "AVAX/USDT", "PEPE/USDT"],
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "4h"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "4h"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 1.25},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 40,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_lower",
                "cross_params": {"period": 20, "std": 2.0},
                "direction": "crosses_above",
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 72,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "4h"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "4h"},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "4h"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "4h"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 1.25},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 60,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_upper",
                "cross_params": {"period": 20, "std": 2.0},
                "direction": "crosses_below",
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 28,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "4h"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "4h"},
            },
        ],
    },
    "filters": [
        {
            "type": "manipulation_score_filter",
            "max_score": 0.55,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.16},
    "risk": {
        "stoploss": -0.05,
        "trailing_stop": True,
        "trailing_stop_positive": 0.025,
        "trailing_stop_positive_offset": 0.055,
        "minimal_roi": {"0": 0.14},
        "max_open_trades": 6,
        "leverage": 2.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 10_000_000.0,
            "max_24h_volume": 450_000_000.0,
            "max_spread_bps": 16.0,
            "max_24h_range_pct": 13.0,
            "perp_only": True,
            "exclude_bases": ["BTC", "ETH", "BNB"],
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "composite",
        "rank_direction": "desc",
        "top_k": 25,
        "rebalance_interval": "4h",
        "max_open_trades": 6,
    },
    "metadata": {
        "name": "Tier 2 · 主流山寨动态轮动 (Snowball Bidir 4h/1h · 2x)",
        "description": (
            "全市场动态筛选 24h 成交 $10M~$450M 永续主流山寨 (Top 25)，4h 锁方向 + 1h 温和放量双向收回 + 识庄防插针 (2x 逐仓)。"
        ),
        "tags": ["crypto", "tier2", "snowball", "1h", "mtf", "bidirectional", "dynamic_screener"],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_MANIP_HIGHVOL_1H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1h",
    "symbols": ["WIF/USDT", "PEPE/USDT", "SUI/USDT", "ENA/USDT", "SEI/USDT"],
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 1.4},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 42,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_lower",
                "cross_params": {"period": 20, "std": 2.0},
                "direction": "crosses_above",
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 68,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 1.4},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 60,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_upper",
                "cross_params": {"period": 20, "std": 2.0},
                "direction": "crosses_below",
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 32,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
        ],
    },
    "filters": [
        {
            "type": "manipulation_score_filter",
            "min_score": 0.20,
            "max_score": 0.78,
            "allowed_stages": ["accumulate", "markup", "suspected"],
            "missing_data_policy": "degrade_to_paper_only",
        },
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "between",
            "min_value": -0.0015,
            "max_value": 0.0005,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.12},
    "risk": {
        "stoploss": -0.045,
        "trailing_stop": True,
        "trailing_stop_positive": 0.025,
        "trailing_stop_positive_offset": 0.055,
        "minimal_roi": {"0": 0.18},
        "max_open_trades": 5,
        "leverage": 2.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 6_000_000.0,
            "max_24h_volume": 200_000_000.0,
            "max_spread_bps": 25.0,
            "min_24h_range_pct": 6.5,
            "min_volume_ratio": 1.3,
            "perp_only": True,
            "exclude_bases": ["BTC", "ETH", "BNB"],
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "funding_squeeze",
        "rank_direction": "desc",
        "top_k": 28,
        "rebalance_interval": "1h",
        "max_open_trades": 5,
    },
    "metadata": {
        "name": "Tier 3 · 操纵山寨高波动异动扫描 (Manip High-Vol 1d/1h · 2x)",
        "description": (
            "全市场扫描 24h 成交 $6M~$200M、振幅 ≥ 6.5%、量比 ≥ 1.3 的永续异动山寨 (Top 28)，"
            "1d 定大势 + 1h 放量洗盘收回 + 识庄阶段与费率挤仓过滤 (严格小仓 12% · 2x 逐仓)。"
        ),
        "tags": ["crypto", "tier3", "manipulation", "high_vol", "1h", "dynamic_screener"],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1h",
    # No fixed basket. The 1h runner scans universe.mode=dynamic_screener every cycle.
    "symbols": [],
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 1.15},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 46,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_lower",
                "cross_params": {"period": 20, "std": 1.7},
                "direction": "crosses_above",
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 72,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 1.15},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 54,
            },
            {
                "type": "indicator_cross",
                "indicator": "close",
                "params": {},
                "cross_indicator": "bb_upper",
                "cross_params": {"period": 20, "std": 1.7},
                "direction": "crosses_below",
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": "<",
                "value": 28,
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 20, "timeframe": "1d"},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 50, "timeframe": "1d"},
            },
        ],
    },
    "filters": [
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "between",
            "min_value": -0.0015,
            "max_value": 0.0008,
            "missing_data_policy": "degrade_to_paper_only",
        },
        {
            "type": "manipulation_score_filter",
            "max_score": 0.72,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.0769},
    "risk": {
        "stoploss": -0.054,
        "trailing_stop": True,
        "trailing_stop_positive": 0.028,
        "trailing_stop_positive_offset": 0.056,
        "minimal_roi": {"0": 0.18},
        "max_open_trades": 13,
        "leverage": 5.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 3_000_000.0,
            "max_spread_bps": 25.0,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "composite",
        "rank_direction": "desc",
        "top_k": 50,
        "rebalance_interval": "1h",
        "max_open_trades": 13,
    },
    "metadata": {
        "name": "主力 · 全市场高收益双向滚雪球 (Champion F 1d/1h · 13槽 5x)",
        "description": (
            "全市场动态筛选 24h 成交 ≥ $3M、点差 ≤ 25bps 的永续合约 (Top 50)，"
            "1d 定多空大势 + 1h 温和放量回踩双向执行 (13槽 · 单槽 7.69% · 5x 逐仓)。"
        ),
        "tags": ["crypto", "champion_f", "whole_market", "1h", "mtf", "bidirectional", "dynamic_screener"],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_APEX_512_MONSTER_4H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "4h",
    "engine_profile": "apex_512_monster_4h",
    # The engine scans every USDT perp. These names were historical examples, not a basket.
    "symbols": [],
    "apex_config": {
        "pre_qv_max_m": 15.0,
        "min_qv_4h": 2_500_000.0,
        "min_surge": 8.0,
        "min_vol_mult": 4.0,
        "min_cpos": 0.65,
        "min_r4h": 0.05,
        "max_fr": 0.0005,
        "require_cvd_pos": True,
        "max_breadth": 0.50,
        "min_btc_r7d": -0.03,
        "min_btc_r24": -0.04,
        "perp_only_weight": 1.25,
        "has_spot_weight": 0.65,
        "max_retail_ls": 2.0,
        "sl_pct": 0.105,
        "dud_bars": 12,
        "ladder": [
            [1.0, 0.25],
            [2.5, 0.25],
            [5.0, 0.25],
            [10.0, 0.15],
            [25.0, 0.10],
        ],
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 5.0},
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 9},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 21},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 42},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 120},
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 9},
            },
        ],
    },
    "filters": [
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "between",
            "min_value": -0.03,
            "max_value": 0.0005,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.125},
    "risk": {
        "stoploss": -0.105,
        "trailing_stop": False,
        "max_open_trades": 8,
        "leverage": 2.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 2_500_000.0,
            "max_spread_bps": 60.0,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "volume_surge",
        "rank_direction": "desc",
        "top_k": 45,
        "rebalance_interval": "4h",
        "max_open_trades": 8,
    },
    "metadata": {
        "name": "APEX v2B · 全市场512冷币抓妖 (4h · 8槽 · 2x)",
        "description": (
            "APEX 2.0 升级版全市场 510+ 纯加密永续 4h 冷门妖币动量与反洗盘持仓引擎："
            "放宽冷币突醒阈值 (pre_qv <= $15M, surge >= 8x, vmult >= 4x, CVD_24h >= 0, FR <= +0.05%) + "
            "Perp-Only/OI/大户多空剪刀差优先打分 + 散户拥挤否决 (ret_ls > 2.0) + "
            "提速挂单阶梯止盈 (2x/3.5x/6x/11x/26x，涨1倍即锁保本) + 4h 收盘渐进防插针离场 + 48h 哑弹换仓。"
        ),
        "tags": [
            "crypto",
            "apex_512",
            "monster_rider",
            "4h",
            "perp_only",
            "ladder_tp",
            "long_only",
        ],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_ADAPTIVE_DNA_V3_1H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "1h",
    "engine_profile": "adaptive_dna_v3_1h",
    "symbols": [],
    "adaptive_dna_config": {
        "engines": [
            "E1_SQZ_L",
            "E2_EXT_L",
            "E3_DIST_S",
            "E4_FLOW_S",
            "E6_LEADER_L",
            "E7_CLIMAX4H_S",
            "E8_MOM_CONT_L",
            "E9_CARRY_SQZ_L",
        ],
        "use_macro_regime": True,
        "use_bandit_evolution": True,
        "use_dd_lock": True,
        "use_kelly_weights": True,
        "leverage": 2.0,
        "max_open_trades": 6,
        "cooldown_hours": 48,
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "volume",
                "params": {},
                "operator": ">",
                "rhs_indicator": "volume_sma",
                "rhs_params": {"period": 20, "multiplier": 3.0},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 20},
            },
            {
                "type": "indicator_threshold",
                "indicator": "rsi",
                "params": {"period": 14},
                "operator": ">",
                "value": 60,
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 20},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 20},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 60},
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 20},
            },
        ],
    },
    "filters": [
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "between",
            "min_value": -0.03,
            "max_value": 0.001,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.1667},
    "risk": {
        "stoploss": -0.08,
        "trailing_stop": False,
        "max_open_trades": 6,
        "leverage": 2.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 20_000_000.0,
            "max_spread_bps": 45.0,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "volume_surge",
        "rank_direction": "desc",
        "top_k": 48,
        "rebalance_interval": "1h",
        "max_open_trades": 6,
    },
    "metadata": {
        "name": "Adaptive DNA v5 · 复利极限8引擎自进化 (1h · 6槽 · 2x)",
        "description": (
            "Adaptive DNA v5 升级版 8 引擎全市场 514 纯加密永续自进化策略："
            "新增 E9 极负费率轧空吃息多 (单笔均值白赚+1.36%费率, OOS PF 1.61) + "
            "修复 E3 右肩空费率归零闸门 (fb>=-6bp 止血-0.81%费率损耗) + 延长多单持仓至 32h + "
            "半凯利引擎加权 + 宏观四态切档 + 20笔滚动 PF 在线影子冻结/解冻 + 高水位回撤降档。"
        ),
        "tags": [
            "crypto",
            "adaptive_dna_v3",
            "self_evolving",
            "1h",
            "bidirectional",
            "dynamic_screener",
        ],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "4h",
    "engine_profile": "market_neutral_mom_24h",
    "symbols": [],
    "mn_config": {
        "top_k": 12,
        "keep_buffer": 18,
        "min_qv_24h": 15_000_000.0,
        "lookback_bars": 42,
        "catastrophe_sl_pct": 25.0,
        "max_candidates": 160,
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "filters": [],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.0625},
    "risk": {
        "stoploss": -0.25,
        "trailing_stop": False,
        "max_open_trades": 24,
        "leverage": 1.5,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 15_000_000.0,
            "max_spread_bps": 40.0,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "momentum",
        "rank_direction": "desc",
        "top_k": 24,
        "rebalance_interval": "1d",
        "max_open_trades": 24,
    },
    "metadata": {
        "name": "市场中性 · 7日多空对冲动量 (24h · Top12多空 · 1.5x)",
        "description": (
            "机构级美元中性横截面动量对冲策略（全币安 510 永续 183 天零偏差实测 +340.9%, 夏普 +4.26, 3倍滑点仍大赚）："
            "每 24h 扫描全部 24h 成交额 >=$15M 纯加密永续，按 7 日涨幅排序，等额做多最强 Top12 + 做空最弱 Bottom12，"
            "反波动率加权 + Top18/Bottom18 换手缓冲带降滑点，对冲大盘系统性暴跌风险。"
        ),
        "tags": [
            "crypto",
            "market_neutral_mom",
            "dollar_neutral",
            "4h",
            "bidirectional",
            "dynamic_screener",
        ],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "4h",
    "engine_profile": "macro_donchian_cta_4h",
    "symbols": [],
    "cta_config": {
        "min_qv_24h": 50_000_000.0,
        "donchian_bars": 18,
        "min_cvd_24h": 0.02,
        "cooldown_h": 24,
        "max_candidates": 90,
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 21},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 21},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
        ],
    },
    "filters": [
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "between",
            "min_value": -0.0004,
            "max_value": 0.0003,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.125},
    "risk": {
        "stoploss": -0.09,
        "trailing_stop": False,
        "max_open_trades": 8,
        "leverage": 2.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 50_000_000.0,
            "max_spread_bps": 25.0,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "rs_leaders",
        "rank_direction": "desc",
        "top_k": 90,
        "rebalance_interval": "4h",
        "max_open_trades": 8,
    },
    "metadata": {
        "name": "大币趋势 · 72h 唐奇安双向CTA (4h · 8槽 · 2x)",
        "description": (
            "机构级高流动性大波段双向趋势跟踪策略（3年 OOS 2026 +440% PF 1.32；510 币零偏差 183 天 +68%, OOS 夏普 +3.63）："
            "仅交易 24h 成交额 >=$50M 主流/高流动性永续，72h 唐奇安通道突破 + EMA21/55 定势 + 24h CVD 资金流确认 + "
            "费率防拥挤过滤 + ATR 吊灯移动止损 + 7 天超时换仓，与其他妖币/对冲引擎近乎零相关。"
        ),
        "tags": [
            "crypto",
            "macro_donchian_cta",
            "trend_following",
            "4h",
            "bidirectional",
            "dynamic_screener",
        ],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_HF_3E_BANDIT_15M_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "15m",
    "engine_profile": "hf_3e_bandit_15m",
    "symbols": [],
    "hf3e_config": {
        "min_qv_24h": 30_000_000.0,
        "max_qv_rank": 65,
        "cooldown_min": 20,
        "sizing": "risk_parity",
        "risk_pct": 1.6,
        "use_bandit": True,
        "use_dd_lock": True,
        "max_hold_h": 10.0,
    },
    "entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 9},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 21},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
        ],
    },
    "short_entry": {
        "logic": "AND",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 9},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
            {
                "type": "indicator_threshold",
                "indicator": "ema",
                "params": {"period": 21},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": "<",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 21},
            },
        ],
    },
    "short_exit": {
        "logic": "OR",
        "rules": [
            {
                "type": "indicator_threshold",
                "indicator": "close",
                "params": {},
                "operator": ">",
                "rhs_indicator": "ema",
                "rhs_params": {"period": 55},
            },
        ],
    },
    "filters": [
        {
            "type": "funding_filter",
            "indicator": "funding_rate",
            "operator": "between",
            "min_value": -0.0004,
            "max_value": 0.0003,
            "missing_data_policy": "degrade_to_paper_only",
        },
    ],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.10},
    "risk": {
        "stoploss": -0.035,
        "trailing_stop": True,
        "max_open_trades": 10,
        "leverage": 3.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 30_000_000.0,
            "max_spread_bps": 25.0,
            "perp_only": True,
            "exclude_stables": True,
            "exclude_leveraged_tokens": True,
        },
        "rank_by": "rs_leaders",
        "rank_direction": "desc",
        "top_k": 65,
        "rebalance_interval": "15m",
        "max_open_trades": 10,
    },
    "metadata": {
        "name": "高频3引擎自进化 · 均衡爆发 (15m · 10槽 · 3x)",
        "description": (
            "15m 高频 3 引擎自进化策略（142 币 93 天真实 14bps 吃单盲测 +711.1%, 日均 19.7 笔, 夏普 +4.82, 2倍滑点仍 +209%）："
            "仅扫币安 24h 成交额前 65 (≥$30M) 活跃永续，融合 EMA21 回踩接力 + EMA13 急趋势浅回踩 + 鲸鱼大单突破三大互补引擎，"
            "35 笔在线自进化 Bandit 自动静默冷引擎 + 波动率等风险分仓 (R=1.6%) + ATR 10h 移动追踪止盈 + 连亏防上头冷静锁。"
        ),
        "tags": [
            "crypto",
            "hf_3e_bandit",
            "high_frequency",
            "15m",
            "bidirectional",
            "dynamic_screener",
        ],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_CORE_SATELLITE_PRESETS: list[dict[str, Any]] = [
    {
        "key": "crypto_hf_3e_bandit_15m",
        "name": CRYPTO_HF_3E_BANDIT_15M_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_HF_3E_BANDIT_15M_DSL["metadata"]["description"],
        "dsl": CRYPTO_HF_3E_BANDIT_15M_DSL,
    },
    {
        "key": "crypto_market_neutral_mom_24h",
        "name": CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL["metadata"]["description"],
        "dsl": CRYPTO_MARKET_NEUTRAL_MOM_24H_DSL,
    },
    {
        "key": "crypto_macro_donchian_cta_4h",
        "name": CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL["metadata"]["description"],
        "dsl": CRYPTO_MACRO_DONCHIAN_CTA_4H_DSL,
    },
    {
        "key": "crypto_adaptive_dna_v3_1h",
        "name": CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_ADAPTIVE_DNA_V3_1H_DSL["metadata"]["description"],
        "dsl": CRYPTO_ADAPTIVE_DNA_V3_1H_DSL,
    },
    {
        "key": "crypto_apex_512_monster_4h",
        "name": CRYPTO_APEX_512_MONSTER_4H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_APEX_512_MONSTER_4H_DSL["metadata"]["description"],
        "dsl": CRYPTO_APEX_512_MONSTER_4H_DSL,
    },
    {
        "key": "crypto_whole_market_alpha_1h",
        "name": CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL["metadata"]["description"],
        "dsl": CRYPTO_WHOLE_MARKET_ALPHA_1H_DSL,
    },
    {
        "key": "crypto_core_trend_4h",
        "name": CRYPTO_CORE_TREND_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_CORE_TREND_DSL["metadata"]["description"],
        "dsl": CRYPTO_CORE_TREND_DSL,
    },
    {
        "key": "crypto_snowball_1h",
        "name": CRYPTO_SNOWBALL_1H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_SNOWBALL_1H_DSL["metadata"]["description"],
        "dsl": CRYPTO_SNOWBALL_1H_DSL,
    },
    {
        "key": "crypto_manip_highvol_1h",
        "name": CRYPTO_MANIP_HIGHVOL_1H_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_MANIP_HIGHVOL_1H_DSL["metadata"]["description"],
        "dsl": CRYPTO_MANIP_HIGHVOL_1H_DSL,
    },
]
