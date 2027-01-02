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
            "【出身来源】系统第一代通用 DSL 规则原型策略（纯技术指标驱动，无独立风控引擎）。\n"
            "【核心原理】动态选币安成交额 Top 50 永续，日线 EMA20/50 定多空大势 + 1h 温和放量回踩双向进场；固定 -5.4% 止损、+18% 止盈 + 移动追踪止盈，最多持仓 13 槽、5x 逐仓杠杆。\n"
            "【设计目标】早期用于跑通全市场高杠杆双向流程；因缺少动态 ATR 止损、自进化开关和费率防拥挤盾，震荡市磨损偏大。\n"
            "【版本定位】历史原型对照组（仅作对照参考，不建议直接上真钱）。"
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
            "【出身来源】APEX 512 冷币抓妖的 2.0 升级版（基于 512 币全市场 183 天连续零偏差深度优化）。\n"
            "【核心原理】全市场扫 500+ 冷门纯加密永续，专抓冷币突醒首波 (pre_qv≤$15M, surge≥8x, vmult≥4x, CVD≥0, 散户未扎堆)，配大户/散户剪刀差打分 + 提速阶梯止盈 (2x/3.5x/6x/11x/26x，涨1倍即锁保本) + 4h 收盘防插针离场 + 48h 哑弹换仓。\n"
            "【设计目标】高赔率抓妖奇兵升级版：小止损博翻倍妖币，提频提效并更早落袋保本。\n"
            "【版本定位】APEX 2.0 主力升级版（8 槽 · 2.0x）。"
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
            "【出身来源】⭐ 从你个人 5,511 笔真实币安合约历史交易记录里沉淀出来的专属策略（个人交易 DNA + 妖币四阶段微结构，v5 升级版）。\n"
            "【核心原理】融合 8 套子引擎（含新增 E9 极负费率轧空吃息多 + 修复 E3 右肩空费率闸门）与反收割铁律（禁空新币、禁抄底接飞刀、绝不逆势补仓、单币 48h 冷却），配半凯利引擎加权 + 宏观四态切档 + 20 笔滚动自进化影子开关。\n"
            "【设计目标】保留你个人最赚钱的盘感基因，同时用程序纪律彻底戒掉上头扛单与补仓爆仓的弱点。\n"
            "【版本定位】DNA v5 升级主力版（8 引擎 · 6 槽 · 2x）。"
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
            "【出身来源】华尔街机构经典“横截面多空动量因子”，经全币安 510 永续 183 天连续零偏差验证（抗 3 倍滑点）。\n"
            "【核心原理】每 24h 扫成交额 ≥$1,500 万纯加密永续，按 7 日涨幅排序，等额做多最强 Top12 + 做空最弱 Bottom12，波动率反比配重 + Top18/Bottom18 换手缓冲带降手续费。\n"
            "【设计目标】全天候抗牛熊压舱石：多空等额完全对冲大盘涨跌，只赚“强币比弱币强”的相对差价。\n"
            "【版本定位】机构级市场中性底座（24h 调仓 · 24 槽多空对冲 · 1.5x）。"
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
            "【出身来源】经典海龟交易法则（Donchian 通道趋势跟踪）的加密大币现代化版，经 3 年历史 + 183 天 510 币双盲验证。\n"
            "【核心原理】仅做 24h 成交额 ≥$5,000 万的高流动性大市值币；突破近 72h 高低点 + EMA21/55 顺势 + 24h 主动资金流同向 + 费率不过热即进场，配 ATR 吊灯移动止损与 7 天超时换仓。\n"
            "【设计目标】大资金长线趋势引擎：逻辑极简、几乎零过拟合、滑点极低，专吃 3~7 天单边主升/主跌浪。\n"
            "【版本定位】高流动性大币 CTA 稳健波段车（4h · 8 槽 · 2x）。"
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
            "【出身来源】专为“单策略高频、高速积累原始本金”打造，经 142 币 × 93.7 天（124 万根 15m K 线）14 轮盲测筛选定型。\n"
            "【核心原理】每 15 分钟扫币安成交额前 65（≥$3,000 万）活跃永续，多空镜像运行 3 套互补引擎（EMA21 回踩反包 / EMA13 浅回踩 / 鲸鱼大单突破），配 ATR 10h 追踪止盈 + 35 笔自进化 Bandit + 波动率等风险分仓 + BTC 1h 防暴跌护盾 + 连亏冷静锁。\n"
            "【设计目标】高频高速复利主力车：日均约 19.7 笔，93 天真实 14bps 吃单回测 +711%（双倍滑点仍 +209%、夏普 +4.82）。\n"
            "【版本定位】高频三车之「均衡爆发档」（10 槽 · 3.0x · R=1.6%）。"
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


CRYPTO_MICRO_OI_SPOT_15M_DSL: dict[str, Any] = {
    "schema_version": "2.5",
    "timeframe": "15m",
    "engine_profile": "micro_oi_spot_15m",
    "symbols": [],
    "micro_oi_config": {
        "arms": ["L1_OI_BRK", "L2_1H_DELEV", "S5_CROWD_S", "S2_DIST_S"],
        "min_qv_24h": 10_000_000.0,
        "max_coins": 60,
        "cooldown_min": 180,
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
                "rhs_params": {"period": 20},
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
                "rhs_params": {"period": 60},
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
                "indicator": "ema",
                "params": {"period": 20},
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
    "filters": [],
    "position_sizing": {"type": "fixed_pct", "position_pct": 0.167},
    "risk": {
        "stoploss": -0.045,
        "trailing_stop": True,
        "max_open_trades": 6,
        "leverage": 5.0,
    },
    "universe": {
        "mode": "dynamic_screener",
        "market_id": "crypto",
        "exchange": "binance",
        "filters": {
            "quote_asset": "USDT",
            "min_24h_volume": 10_000_000.0,
            "spot_backed_only": True,
            "exclude_stables": True,
        },
        "rank_by": "rs_leaders",
        "rank_direction": "desc",
        "top_k": 60,
        "rebalance_interval": "15m",
        "max_open_trades": 6,
    },
    "metadata": {
        "name": "C5 · 现货OI全维四引擎 · 均衡爆发 (15m · 6槽 · 5x)",
        "description": (
            "【由来】跳出纯K线内卷，融合币安真实合约持仓量(OI)、大户/散户多空比与现货主动买卖流，经反庄消融实验踢掉无现货纯合约妖币后定型。\n"
            "【怎么赚钱】只做有币安现货背书的前60活跃币，2多2空四腿并行：OI大增+现货买盘做多突破、OI大降去杠杆后1h企稳抄底、散户极多+大户反手顺势做空、合约虚拉+现货砸盘反杀做空，全配单向追踪止盈。\n"
            "【目的与定位】新一代非K线高频复利主力，与纯K线高频策略底层数据完全独立互补，小资金高爆发冲刺。"
        ),
        "tags": [
            "crypto",
            "micro_oi_spot_15m",
            "open_interest",
            "spot_flow",
            "15m",
            "bidirectional",
        ],
        "author": "AlphaLoop Research",
    },
}


CRYPTO_CORE_SATELLITE_PRESETS: list[dict[str, Any]] = [
    {
        "key": "crypto_micro_oi_spot_15m",
        "name": CRYPTO_MICRO_OI_SPOT_15M_DSL["metadata"]["name"],
        "strategy_type": "rule_dsl",
        "source_type": "research",
        "description": CRYPTO_MICRO_OI_SPOT_15M_DSL["metadata"]["description"],
        "dsl": CRYPTO_MICRO_OI_SPOT_15M_DSL,
    },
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
