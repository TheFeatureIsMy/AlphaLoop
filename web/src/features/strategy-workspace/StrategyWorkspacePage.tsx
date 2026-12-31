import { lazy, Suspense, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ChevronDown,
  ChevronRight,
  Cpu,
  Flame,
  Plus,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import {
  useArchiveStrategy,
  useCreateVersion,
  useDeleteStrategy,
  useDuplicateStrategy,
  useRenameStrategy,
  useStrategyGroups,
  useStrategyWorkspace,
} from "@/lib/hooks";
import { getSectorMeta, useMarketScope } from "@/lib/market";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import type { ReadinessCheck } from "@/lib/types";
import { useThesisStore } from "@/lib/thesisStore";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { EmptyState } from "@/components/shell/EmptyState";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { Skeleton } from "@/components/shell/Skeleton";
import { VoltButton } from "@/components/shell/VoltButton";
import { CanvasEditor } from "@/canvas/CanvasEditor";
import { AIStrategyBuilderModal } from "./AIStrategyBuilderModal";
import { FactoryTopBar, type FactoryPane } from "./FactoryTopBar";
import type { StrategyCardBrief } from "./StrategyCardGrid";
import { StrategyCatalogView } from "./StrategyCatalogView";
import { StrategyGroupPanel } from "./StrategyGroupPanel";
import { StrategyStudioView } from "./StrategyStudioView";
import type { WorkspaceActivityItem, WorkspaceBindingItem } from "./StrategyBindingsPanel";
import { ReadinessDrawer } from "./ReadinessDrawer";
import { useStrategyPrefs } from "./useStrategyPrefs";

const BacktestSimulationPage = lazy(() =>
  import("@/features/backtest").then((m) => ({ default: m.BacktestSimulationPage }))
);
const FailureClusteringPage = lazy(() =>
  import("@/features/growth").then((m) => ({ default: m.FailureClusteringPage }))
);
const StrategyOptimizationPage = lazy(() =>
  import("@/features/growth").then((m) => ({ default: m.StrategyOptimizationPage }))
);
const GrowthReviewPage = lazy(() =>
  import("@/features/growth").then((m) => ({ default: m.GrowthReviewPage }))
);

interface StrategyBrief {
  id: string;
  name: string;
  strategy_type: string;
  status: string;
}

type StarterTemplateId =
  | "adaptive_dna_v3_1h"
  | "market_neutral_mom_24h"
  | "macro_donchian_cta_4h"
  | "apex_512_monster_4h"
  | "champion_f_1h"
  | "crypto_core_trend_4h"
  | "rsi"
  | "smc_radar"
  | "hotspot_x"
  | "qmom_csi300"
  | "pool_rebound_ref"
  | "regime_router_3leg";

const STARTER_TEMPLATES: {
  id: StarterTemplateId;
  name: string;
  desc: string;
  risk: string;
  riskTone: string;
  tag: string;
  dsl: Record<string, unknown>;
}[] = [
  {
    id: "adaptive_dna_v3_1h",
    name: "Adaptive DNA v4 · 复利极限7引擎自进化 (2x)",
    desc: "全市场 550+ 纯加密永续 1h 七引擎（龙一≥$200M突破多/逼空多/极负多/延续多 + 费率拐头右肩空/4h快空/破位空）· 宏观切档 + 影子自进化 · 6槽 2x",
    risk: "复利爆发极限",
    riskTone: "text-bull bg-bull/15",
    tag: "自进化 7引擎 1h",
    dsl: {
      schema_version: "2.5",
      timeframe: "1h",
      engine_profile: "adaptive_dna_v3_1h",
      symbols: [],
      adaptive_dna_config: {
        engines: [
          "E1_SQZ_L",
          "E2_EXT_L",
          "E3_DIST_S",
          "E4_FLOW_S",
          "E6_LEADER_L",
          "E7_CLIMAX4H_S",
          "E8_MOM_CONT_L",
        ],
        use_macro_regime: true,
        use_bandit_evolution: true,
        use_dd_lock: true,
        leverage: 2.0,
        max_open_trades: 6,
        cooldown_hours: 48,
      },
      entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "volume",
            params: {},
            operator: ">",
            rhs_indicator: "volume_sma",
            rhs_params: { period: 20, multiplier: 3.0 },
          },
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 20 },
          },
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: ">",
            value: 60,
          },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 20 },
          },
        ],
      },
      short_entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 20 },
          },
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 60 },
          },
        ],
      },
      short_exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 20 },
          },
        ],
      },
      filters: [
        {
          type: "funding_filter",
          indicator: "funding_rate",
          operator: "between",
          min_value: -0.03,
          max_value: 0.001,
          missing_data_policy: "degrade_to_paper_only",
        },
      ],
      position_sizing: { type: "fixed_pct", position_pct: 0.1667 },
      risk: {
        stoploss: -0.08,
        trailing_stop: false,
        max_open_trades: 6,
        leverage: 2.0,
      },
      universe: {
        mode: "dynamic_screener",
        market_id: "crypto",
        exchange: "binance",
        filters: {
          quote_asset: "USDT",
          min_24h_volume: 20_000_000,
          max_spread_bps: 45,
          perp_only: true,
          exclude_stables: true,
          exclude_leveraged_tokens: true,
        },
        rank_by: "volume_surge",
        rank_direction: "desc",
        top_k: 48,
        rebalance_interval: "1h",
        max_open_trades: 6,
      },
      metadata: {
        name: "Adaptive DNA v5 · 复利极限8引擎自进化 (1h · 6槽 · 2x)",
        description:
          "Adaptive DNA v5 升级版 8 引擎全市场 514 纯加密永续自进化策略：新增 E9 极负费率轧空吃息多 + 修复 E3 右肩空费率闸门 + 半凯利引擎加权 + 宏观四态切档 + 20笔滚动 PF 在线影子冻结/解冻。",
        tags: ["crypto", "adaptive_dna_v3", "self_evolving", "1h", "bidirectional", "dynamic_screener"],
        author: "AlphaLoop Research",
      },
    },
  },
  {
    id: "market_neutral_mom_24h",
    name: "市场中性 · 7日多空对冲动量 (1.5x)",
    desc: "全市场 >=$15M 永续每日调仓 · 做多最强12币 + 做空最弱12币 · 反波动率加权 + Top18换手缓冲 · 美元中性",
    risk: "低回撤对冲",
    riskTone: "text-success bg-success/15",
    tag: "多空对冲 24h",
    dsl: {
      schema_version: "2.5",
      timeframe: "4h",
      engine_profile: "market_neutral_mom_24h",
      symbols: [],
      mn_config: {
        top_k: 12,
        keep_buffer: 18,
        min_qv_24h: 15_000_000,
        lookback_bars: 42,
        catastrophe_sl_pct: 25,
        max_candidates: 160,
      },
      entry: {
        logic: "AND",
        rules: [
          { type: "indicator_threshold", indicator: "close", params: {}, operator: ">", rhs_indicator: "ema", rhs_params: { period: 21 } },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          { type: "indicator_threshold", indicator: "close", params: {}, operator: "<", rhs_indicator: "ema", rhs_params: { period: 21 } },
        ],
      },
      short_entry: {
        logic: "AND",
        rules: [
          { type: "indicator_threshold", indicator: "close", params: {}, operator: "<", rhs_indicator: "ema", rhs_params: { period: 21 } },
        ],
      },
      short_exit: {
        logic: "OR",
        rules: [
          { type: "indicator_threshold", indicator: "close", params: {}, operator: ">", rhs_indicator: "ema", rhs_params: { period: 21 } },
        ],
      },
      filters: [],
      position_sizing: { type: "fixed_pct", position_pct: 0.0625 },
      risk: { stoploss: -0.25, trailing_stop: false, max_open_trades: 24, leverage: 1.5 },
      universe: {
        mode: "dynamic_screener",
        market_id: "crypto",
        exchange: "binance",
        filters: { quote_asset: "USDT", min_24h_volume: 15_000_000, max_spread_bps: 40, perp_only: true, exclude_stables: true, exclude_leveraged_tokens: true },
        rank_by: "momentum",
        rank_direction: "desc",
        top_k: 24,
        rebalance_interval: "1d",
        max_open_trades: 24,
      },
      metadata: {
        name: "市场中性 · 7日多空对冲动量 (24h · Top12多空 · 1.5x)",
        description: "机构级美元中性横截面动量对冲策略：每日扫描 >=$15M 纯加密永续，做多最强12币 + 做空最弱12币，反波动率加权 + Top18换手缓冲。",
        tags: ["crypto", "market_neutral_mom", "dollar_neutral", "4h", "bidirectional", "dynamic_screener"],
        author: "AlphaLoop Research",
      },
    },
  },
  {
    id: "macro_donchian_cta_4h",
    name: "大币趋势 · 72h 唐奇安双向CTA (2x)",
    desc: "仅做 >=$50M 高流动性大币 · 72h 通道突破 + EMA21/55定势 + CVD资金流 + ATR吊灯追踪 · 8槽 2x",
    risk: "稳健趋势",
    riskTone: "text-info bg-info/15",
    tag: "大币CTA 4h",
    dsl: {
      schema_version: "2.5",
      timeframe: "4h",
      engine_profile: "macro_donchian_cta_4h",
      symbols: [],
      cta_config: { min_qv_24h: 50_000_000, donchian_bars: 18, min_cvd_24h: 0.02, cooldown_h: 24, max_candidates: 90 },
      entry: {
        logic: "AND",
        rules: [
          { type: "indicator_threshold", indicator: "ema", params: { period: 21 }, operator: ">", rhs_indicator: "ema", rhs_params: { period: 55 } },
          { type: "indicator_threshold", indicator: "close", params: {}, operator: ">", rhs_indicator: "ema", rhs_params: { period: 21 } },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          { type: "indicator_threshold", indicator: "close", params: {}, operator: "<", rhs_indicator: "ema", rhs_params: { period: 55 } },
        ],
      },
      short_entry: {
        logic: "AND",
        rules: [
          { type: "indicator_threshold", indicator: "ema", params: { period: 21 }, operator: "<", rhs_indicator: "ema", rhs_params: { period: 55 } },
          { type: "indicator_threshold", indicator: "close", params: {}, operator: "<", rhs_indicator: "ema", rhs_params: { period: 21 } },
        ],
      },
      short_exit: {
        logic: "OR",
        rules: [
          { type: "indicator_threshold", indicator: "close", params: {}, operator: ">", rhs_indicator: "ema", rhs_params: { period: 55 } },
        ],
      },
      filters: [{ type: "funding_filter", indicator: "funding_rate", operator: "between", min_value: -0.0004, max_value: 0.0003, missing_data_policy: "degrade_to_paper_only" }],
      position_sizing: { type: "fixed_pct", position_pct: 0.125 },
      risk: { stoploss: -0.09, trailing_stop: false, max_open_trades: 8, leverage: 2.0 },
      universe: {
        mode: "dynamic_screener",
        market_id: "crypto",
        exchange: "binance",
        filters: { quote_asset: "USDT", min_24h_volume: 50_000_000, max_spread_bps: 25, perp_only: true, exclude_stables: true, exclude_leveraged_tokens: true },
        rank_by: "rs_leaders",
        rank_direction: "desc",
        top_k: 90,
        rebalance_interval: "4h",
        max_open_trades: 8,
      },
      metadata: {
        name: "大币趋势 · 72h 唐奇安双向CTA (4h · 8槽 · 2x)",
        description: "机构级高流动性大波段双向趋势跟踪：>=$50M 永续 72h 通道突破 + EMA21/55定势 + 24h CVD确认 + ATR吊灯移动止损。",
        tags: ["crypto", "macro_donchian_cta", "trend_following", "4h", "bidirectional", "dynamic_screener"],
        author: "AlphaLoop Research",
      },
    },
  },
  {
    id: "apex_512_monster_4h",
    name: "APEX v2B · 全市场512冷币抓妖 (2x)",
    desc: "全市场 510+ 永续 4h 冷币突醒 (pre_qv<=$15M · surge>=8x) · 8槽 2x · 提速阶梯2x~26x止盈",
    risk: "高赔率猎妖",
    riskTone: "text-accent bg-accent/15",
    tag: "512全永续 4h",
    dsl: {
      schema_version: "2.5",
      timeframe: "4h",
      engine_profile: "apex_512_monster_4h",
      symbols: [],
      apex_config: {
        pre_qv_max_m: 15.0,
        min_qv_4h: 2_500_000.0,
        min_surge: 8.0,
        min_vol_mult: 4.0,
        min_cpos: 0.65,
        min_r4h: 0.05,
        max_fr: 0.0005,
        require_cvd_pos: true,
        max_breadth: 0.5,
        min_btc_r7d: -0.03,
        min_btc_r24: -0.04,
        perp_only_weight: 1.35,
        has_spot_weight: 0.7,
        max_retail_ls: 2.0,
        sl_pct: 0.105,
        dud_bars: 10,
        ladder: [
          [2.0, 0.15],
          [5.0, 0.25],
          [10.0, 0.25],
          [19.0, 0.2],
          [49.0, 0.1],
        ],
      },
      entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "volume",
            params: {},
            operator: ">",
            rhs_indicator: "volume_sma",
            rhs_params: { period: 20, multiplier: 5.0 },
          },
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 9 },
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 21 },
          },
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 21 },
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 42 },
          },
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 120 },
          },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "close",
            params: {},
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 9 },
          },
        ],
      },
      filters: [
        {
          type: "funding_filter",
          indicator: "funding_rate",
          operator: "between",
          min_value: -0.03,
          max_value: 0.0005,
          missing_data_policy: "degrade_to_paper_only",
        },
      ],
      position_sizing: { type: "fixed_pct", position_pct: 0.1 },
      risk: {
        stoploss: -0.105,
        trailing_stop: false,
        max_open_trades: 10,
        leverage: 1.5,
      },
      universe: {
        mode: "dynamic_screener",
        market_id: "crypto",
        exchange: "binance",
        filters: {
          quote_asset: "USDT",
          min_24h_volume: 2_000_000,
          max_spread_bps: 60,
          perp_only: true,
          exclude_stables: true,
          exclude_leveraged_tokens: true,
        },
        rank_by: "volume_surge",
        rank_direction: "desc",
        top_k: 45,
        rebalance_interval: "4h",
        max_open_trades: 10,
      },
      metadata: {
        name: "APEX · 全市场512冷币抓妖 (4h · 10槽 · 1.5x)",
        description:
          "覆盖 Binance 全量 505+ USDT 永续合约的 4h 冷门妖币动量与反洗盘持仓引擎：沉睡冷币放量突醒 (CVD>=0, FR<=+0.05%) + Perp-Only/大户剪刀差优先 + 3x~50x 挂单阶梯止盈 + 4h 收盘渐进防插针离场。",
        tags: ["crypto", "apex_512", "monster_rider", "4h", "perp_only", "ladder_tp"],
        author: "AlphaLoop Research",
      },
    },
  },
  {
    id: "champion_f_1h",
    name: "Champion F · 全市场双向滚雪球 (5x)",
    desc: "动态扫 $3M+ 永续 Top 50 · 1d定势 + 1h放量回踩 · 13槽 5x逐仓",
    risk: "高收益进阶",
    riskTone: "text-warn bg-warn/12",
    tag: "全市场 1h/1d",
    dsl: {
      schema_version: "2.5",
      timeframe: "1h",
      symbols: [],
      entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
          {
            type: "indicator_threshold",
            indicator: "volume",
            params: {},
            operator: ">",
            rhs_indicator: "volume_sma",
            rhs_params: { period: 20, multiplier: 1.15 },
          },
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: "<",
            value: 46,
          },
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "bb_lower",
            cross_params: { period: 20, std: 1.7 },
            direction: "crosses_above",
          },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: ">",
            value: 72,
          },
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
        ],
      },
      short_entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
          {
            type: "indicator_threshold",
            indicator: "volume",
            params: {},
            operator: ">",
            rhs_indicator: "volume_sma",
            rhs_params: { period: 20, multiplier: 1.15 },
          },
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: ">",
            value: 54,
          },
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "bb_upper",
            cross_params: { period: 20, std: 1.7 },
            direction: "crosses_below",
          },
        ],
      },
      short_exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: "<",
            value: 28,
          },
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
        ],
      },
      filters: [
        {
          type: "funding_filter",
          indicator: "funding_rate",
          operator: "between",
          min_value: -0.0015,
          max_value: 0.0008,
          missing_data_policy: "degrade_to_paper_only",
        },
        {
          type: "manipulation_score_filter",
          max_score: 0.72,
          missing_data_policy: "degrade_to_paper_only",
        },
      ],
      position_sizing: { type: "fixed_pct", position_pct: 0.0769 },
      risk: {
        stoploss: -0.054,
        trailing_stop: true,
        trailing_stop_positive: 0.028,
        trailing_stop_positive_offset: 0.056,
        minimal_roi: { "0": 0.18 },
        max_open_trades: 13,
        leverage: 5.0,
      },
      universe: {
        mode: "dynamic_screener",
        market_id: "crypto",
        exchange: "binance",
        filters: {
          quote_asset: "USDT",
          min_24h_volume: 3000000,
          max_spread_bps: 25,
          perp_only: true,
          exclude_stables: true,
          exclude_leveraged_tokens: true,
        },
        rank_by: "composite",
        rank_direction: "desc",
        top_k: 50,
        rebalance_interval: "1h",
        max_open_trades: 13,
      },
      metadata: {
        name: "主力 · 全市场高收益双向滚雪球 (Champion F 1d/1h · 13槽 5x)",
        description:
          "全市场动态筛选 24h 成交 ≥ $3M、点差 ≤ 25bps 的永续合约 (Top 50)，1d 定多空大势 + 1h 温和放量回踩双向执行 (13槽 · 单槽 7.69% · 5x 逐仓)。",
      },
    },
  },
  {
    id: "crypto_core_trend_4h",
    name: "Tier 1 · 主流大盘趋势底座 (4h/1d)",
    desc: "BTC/ETH/SOL 等成熟池 · 1d定势 + 4h浅回踩 · 5槽 2x逐仓 0爆仓",
    risk: "低波稳健",
    riskTone: "text-bull bg-bull-soft",
    tag: "主流大盘",
    dsl: {
      schema_version: "2.5",
      timeframe: "4h",
      symbols: ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "BNB/USDT"],
      entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: "<",
            value: 48,
          },
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "bb_lower",
            cross_params: { period: 20, std: 1.3 },
            direction: "crosses_above",
          },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: ">",
            value: 68,
          },
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
        ],
      },
      short_entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: "<",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: ">",
            value: 52,
          },
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "bb_upper",
            cross_params: { period: 20, std: 1.3 },
            direction: "crosses_below",
          },
        ],
      },
      short_exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_threshold",
            indicator: "rsi",
            params: { period: 14 },
            operator: "<",
            value: 32,
          },
          {
            type: "indicator_threshold",
            indicator: "ema",
            params: { period: 20, timeframe: "1d" },
            operator: ">",
            rhs_indicator: "ema",
            rhs_params: { period: 50, timeframe: "1d" },
          },
        ],
      },
      filters: [
        {
          type: "funding_filter",
          indicator: "funding_rate",
          operator: "between",
          min_value: -0.001,
          max_value: 0.0005,
          missing_data_policy: "degrade_to_paper_only",
        },
        {
          type: "manipulation_score_filter",
          max_score: 0.55,
          missing_data_policy: "degrade_to_paper_only",
        },
      ],
      position_sizing: { type: "fixed_pct", position_pct: 0.2 },
      risk: {
        stoploss: -0.045,
        trailing_stop: true,
        trailing_stop_positive: 0.025,
        trailing_stop_positive_offset: 0.055,
        minimal_roi: { "0": 0.14 },
        max_open_trades: 5,
        leverage: 2.0,
      },
      universe: {
        mode: "dynamic_screener",
        market_id: "crypto",
        exchange: "binance",
        filters: {
          quote_asset: "USDT",
          min_24h_volume: 18000000,
          max_spread_bps: 15,
          max_24h_range_pct: 10.5,
          perp_only: true,
          exclude_stables: true,
          exclude_leveraged_tokens: true,
        },
        rank_by: "composite",
        rank_direction: "desc",
        top_k: 10,
        rebalance_interval: "4h",
        max_open_trades: 5,
      },
      metadata: {
        name: "Tier 1 · 主流大盘趋势底座 (4h/1d · 5槽 2x)",
        description: "成熟高流动性主流币，1d 定多空 + 4h 浅回踩，5 槽 2x 逐仓。",
      },
    },
  },
  {
    id: "rsi",
    name: "RSI 超卖反转",
    desc: "RSI < 30 抄底 · > 70 止盈（默认经典均值回归）",
    risk: "中等波动",
    riskTone: "text-accent-text bg-accent-soft",
    tag: "均值回归",
    dsl: {
      schema_version: "2.5",
      timeframe: "1h",
      symbols: ["BTC/USDT"],
      entry: {
        logic: "AND",
        rules: [{ type: "indicator_threshold", indicator: "rsi", params: { period: 14 }, operator: "<", value: 30 }],
      },
      exit: {
        logic: "OR",
        rules: [{ type: "indicator_threshold", indicator: "rsi", params: { period: 14 }, operator: ">", value: 70 }],
      },
      filters: [],
      position_sizing: { type: "fixed_pct", position_pct: 0.02 },
      risk: { stoploss: -0.05, max_open_trades: 3 },
      metadata: { name: "RSI 超卖反弹模板", description: "RSI < 30 超卖买入，RSI > 70 超买卖出" },
    },
  },
  {
    id: "smc_radar",
    name: "操纵雷达护盾 + EMA",
    desc: "结合反庄分过滤(<0.5)防被砸盘收割",
    risk: "稳健风控",
    riskTone: "text-bull bg-bull-soft",
    tag: "反操纵护盾",
    dsl: {
      schema_version: "2.5",
      timeframe: "1h",
      symbols: ["BTC/USDT", "SOL/USDT"],
      entry: {
        logic: "AND",
        rules: [{ type: "indicator_threshold", indicator: "rsi", params: { period: 14 }, operator: "<", value: 42 }],
      },
      exit: {
        logic: "OR",
        rules: [{ type: "indicator_threshold", indicator: "rsi", params: { period: 14 }, operator: ">", value: 68 }],
      },
      filters: [{ type: "manipulation_score_filter", max_score: 0.5, missing_data_policy: "degrade_to_paper_only" }],
      position_sizing: { type: "fixed_pct", position_pct: 0.03 },
      risk: { stoploss: -0.04, max_open_trades: 2 },
      metadata: { name: "操纵雷达防割趋势", description: "叠加 5 层操纵雷达风险门槛" },
    },
  },
  {
    id: "hotspot_x",
    name: "突发热点 & X 共振",
    desc: "热点热度 ≥ 55 + 情绪正偏驱动介入",
    risk: "进阶事件",
    riskTone: "text-warn bg-warn/12",
    tag: "事件催化",
    dsl: {
      schema_version: "2.5",
      timeframe: "15m",
      symbols: ["SOL/USDT"],
      entry: {
        logic: "AND",
        rules: [
          {
            type: "news_heat_filter",
            indicator: "news_heat",
            params: { keywords: ["ETF", "SOL"] },
            operator: ">=",
            value: 55,
            missing_data_policy: "degrade_to_paper_only",
          },
        ],
      },
      exit: {
        logic: "OR",
        rules: [{ type: "indicator_threshold", indicator: "rsi", params: { period: 14 }, operator: ">", value: 75 }],
      },
      filters: [
        {
          type: "sentiment_filter",
          indicator: "sentiment_score",
          params: { source: "combined", requirePositive: false },
          operator: ">=",
          value: 0.1,
          missing_data_policy: "degrade_to_paper_only",
        },
      ],
      position_sizing: { type: "fixed_pct", position_pct: 0.02 },
      risk: { stoploss: -0.04, max_open_trades: 2 },
      metadata: { name: "突发热点 & X 催化策略", description: "热点热度 + X 舆情过滤入场" },
    },
  },
  {
    id: "qmom_csi300",
    name: "Q-Mom 低波质量动量",
    desc: "沪深300验证主力 · 40%动量+35%低波+25%低MAX20 · 缓冲带",
    risk: "低波稳健",
    riskTone: "text-bull bg-bull-soft",
    tag: "截面动量",
    dsl: {
      schema_version: "2.5",
      timeframe: "1d",
      symbols: [
        "600036.SH",
        "601169.SH",
        "600018.SH",
        "600900.SH",
        "600674.SH",
        "600019.SH",
        "300498.SZ",
        "601318.SH",
        "000538.SZ",
        "600519.SH",
      ],
      universe: {
        mode: "dynamic_screener",
        market_id: "a_share",
        exchange: "sse",
        rank_by: "low_vol_quality_momentum",
        rank_direction: "desc",
        top_k: 10,
        hold_rank_buffer: 25,
        max_per_sector: 2,
        rebalance_interval: "1M",
        max_open_trades: 10,
      },
      entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "sma",
            cross_params: { period: 20 },
            direction: "crosses_above",
          },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "sma",
            cross_params: { period: 120 },
            direction: "crosses_below",
          },
        ],
      },
      filters: [],
      position_sizing: { type: "fixed_pct", position_pct: 0.1 },
      risk: { stoploss: -0.15, trailing_stop: false, max_open_trades: 10 },
      metadata: {
        name: "Q-Mom 低波质量动量 (沪深300核心)",
        description: "40% 6月动量 + 35% 60日低波 + 25% 低MAX20；月度调仓，缓冲25，同行业≤2",
      },
    },
  },
  {
    id: "pool_rebound_ref",
    name: "池化超跌反弹参考",
    desc: "周线<MA30急跌超卖回归 · 支持全市场与篮子对照",
    risk: "中等波动",
    riskTone: "text-accent-text bg-accent-soft",
    tag: "超跌反弹",
    dsl: {
      schema_version: "2.5",
      timeframe: "1w",
      symbols: ["300750.SZ", "600298.SH", "600026.SH", "000100.SZ", "510300.SH"],
      entry: {
        logic: "AND",
        rules: [
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "sma",
            cross_params: { period: 30 },
            direction: "crosses_below",
          },
          { type: "indicator_threshold", indicator: "rsi", params: { period: 6 }, operator: "<", value: 35 },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "sma",
            cross_params: { period: 30 },
            direction: "crosses_above",
          },
          { type: "indicator_threshold", indicator: "rsi", params: { period: 6 }, operator: ">", value: 65 },
        ],
      },
      filters: [],
      position_sizing: { type: "fixed_pct", position_pct: 0.2 },
      risk: { stoploss: -0.05, trailing_stop: false, max_open_trades: 5, cooldown: 2 },
      metadata: {
        name: "池化超跌反弹参考",
        description: "周线跌破 MA30 且 RSI(6) 超卖入场，反弹修复离场",
      },
    },
  },
  {
    id: "regime_router_3leg",
    name: "多条件轮动模板",
    desc: "趋势突破 + 超卖回归双逻辑骨架，适合加入多策略组合",
    risk: "复合策略",
    riskTone: "text-violet bg-violet/10",
    tag: "多因子骨架",
    dsl: {
      schema_version: "2.5",
      timeframe: "1w",
      symbols: ["600026.SH", "000100.SZ", "300750.SZ", "600298.SH"],
      entry: {
        logic: "OR",
        rules: [
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "sma",
            cross_params: { period: 30 },
            direction: "crosses_above",
          },
          { type: "indicator_threshold", indicator: "rsi", params: { period: 6 }, operator: "<", value: 32 },
        ],
      },
      exit: {
        logic: "OR",
        rules: [
          {
            type: "indicator_cross",
            indicator: "close",
            params: {},
            cross_indicator: "sma",
            cross_params: { period: 30 },
            direction: "crosses_below",
          },
          { type: "indicator_threshold", indicator: "rsi", params: { period: 6 }, operator: ">", value: 72 },
        ],
      },
      filters: [],
      position_sizing: { type: "fixed_pct", position_pct: 0.25 },
      risk: { stoploss: -0.08, trailing_stop: true, max_open_trades: 4 },
      metadata: { name: "多条件轮动模板", description: "趋势突破与超卖回归组合示例" },
    },
  },
];

function PaneLoader() {
  return (
    <div className="flex flex-1 items-center justify-center py-20">
      <div className="flex items-center gap-2 rounded-full border border-border bg-card px-4 py-2 text-[12.5px] font-medium text-text-2 shadow-card">
        <span className="size-2 animate-pulse rounded-full bg-accent" />
        <span>加载模块…</span>
      </div>
    </div>
  );
}

function resolveInitialPane(params: URLSearchParams): FactoryPane {
  const viewParam = params.get("view");
  const tabParam = params.get("tab");
  if (viewParam === "catalog") return "catalog";
  if (viewParam === "groups") return "groups";
  if (viewParam === "blueprints") return "blueprints";
  if (viewParam === "runs" || tabParam === "backtest" || params.get("universe") === "1" || params.get("run")) {
    return "runs";
  }
  if (viewParam === "evolve" || tabParam === "evolve") return "evolve";
  return "strategy";
}

export default function StrategyWorkspacePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const keywordHint = searchParams.get("keyword");
  const symbolsParam = searchParams.get("symbols");
  const sectorParam = searchParams.get("sector");
  const marketParam = searchParams.get("market");
  const excludeSymbolsParam = searchParams.get("exclude_symbols");
  const strategyIdHint = searchParams.get("strategyId");
  const openTabHint = searchParams.get("openTab");

  const { market, meta } = useMarketScope();
  const { excludedSymbols: storedExclusions, cleanBasket: storedCleanBasket } = useThesisStore();
  const { notify } = useToast();
  const { recordRecent } = useStrategyPrefs();

  const { data: strategiesRaw, isLoading: listLoading } = useQuery({
    queryKey: ["strategies", "list"],
    queryFn: () => api.get<StrategyBrief[]>("/api/v2/strategies"),
  });
  const { data: strategyGroups = [] } = useStrategyGroups();
  const strategies = Array.isArray(strategiesRaw) ? strategiesRaw : [];

  const [activePane, setActivePane] = useState<FactoryPane>(() => resolveInitialPane(searchParams));
  const [selectedId, setSelectedId] = useState<string | null>(strategyIdHint);
  const [strategyMode, setStrategyMode] = useState<"studio" | "canvas">(
    openTabHint === "canvas" ? "canvas" : "studio"
  );
  const [evolveSub, setEvolveSub] = useState<"clusters" | "shadow" | "review">(() => {
    const s = searchParams.get("sub");
    return s === "shadow" || s === "review" ? s : "clusters";
  });

  // Sync URL query params into pane/selection
  useEffect(() => {
    const nextPane = resolveInitialPane(searchParams);
    if (
      searchParams.get("tab") === "backtest" ||
      searchParams.get("universe") === "1" ||
      searchParams.get("run") ||
      searchParams.get("view") === "runs"
    ) {
      setActivePane("runs");
    } else if (searchParams.get("tab") === "evolve" || searchParams.get("view") === "evolve") {
      setActivePane("evolve");
      const s = searchParams.get("sub");
      if (s === "shadow" || s === "review" || s === "clusters") setEvolveSub(s);
    } else if (searchParams.get("view") === "catalog") {
      setActivePane("catalog");
    } else if (searchParams.get("view") === "groups") {
      setActivePane("groups");
    } else if (searchParams.get("view") === "blueprints") {
      setActivePane("blueprints");
    } else if (strategyIdHint) {
      setActivePane("strategy");
      setSelectedId(strategyIdHint);
      if (openTabHint === "canvas") setStrategyMode("canvas");
      else setStrategyMode("studio");
    } else if (nextPane !== activePane && searchParams.get("view")) {
      setActivePane(nextPane);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, strategyIdHint, openTabHint]);

  // Default to first active strategy automatically when entering /factory
  useEffect(() => {
    if (activePane === "strategy" && !selectedId && strategies.length > 0) {
      setSelectedId(strategies[0].id);
    }
  }, [activePane, selectedId, strategies]);

  useEffect(() => {
    if (searchParams.get("ai") === "1") {
      const idea = searchParams.get("idea") || undefined;
      if (idea) setAiInitialPrompt(idea);
      setShowAIBuilder(true);
      const next = new URLSearchParams(searchParams);
      next.delete("ai");
      next.delete("idea");
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    const isBacktestUniverse = searchParams.get("tab") === "backtest" || searchParams.get("universe") === "1";
    if (!isBacktestUniverse && (symbolsParam || excludeSymbolsParam || keywordHint)) {
      setShowNew(true);
    }
  }, [symbolsParam, excludeSymbolsParam, keywordHint, searchParams]);

  const activeId = activePane === "strategy" ? (selectedId ?? strategies[0]?.id ?? null) : null;
  const { data: workspace, isLoading: wsLoading } = useStrategyWorkspace(activeId);
  const createVersion = useCreateVersion(activeId);
  const deleteStrategy = useDeleteStrategy();
  const archiveStrategy = useArchiveStrategy();
  const duplicateStrategy = useDuplicateStrategy();
  const renameStrategy = useRenameStrategy();

  const [saveMsg, setSaveMsg] = useState("");
  const [showAIBuilder, setShowAIBuilder] = useState(() => searchParams.get("ai") === "1");
  const [aiInitialPrompt, setAiInitialPrompt] = useState<string | undefined>(
    () => searchParams.get("idea") || undefined
  );
  const [showReadinessDrawer, setShowReadinessDrawer] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<StrategyCardBrief | null>(null);
  const [deleteConflict, setDeleteConflict] = useState<{ message: string; hint?: string } | null>(null);
  const [renameTarget, setRenameTarget] = useState<StrategyCardBrief | null>(null);
  const [renameValue, setRenameValue] = useState("");

  const qc = useQueryClient();
  const [showNew, setShowNew] = useState(false);
  const [newName, setNewName] = useState("");
  const [poolMode, setPoolMode] = useState<"universe" | "basket">("universe");
  // Default null = 空白起步（不必强制选择骨架模板）
  const [templateId, setTemplateId] = useState<StarterTemplateId | null>(keywordHint ? "hotspot_x" : null);
  const [showTemplatePicker, setShowTemplatePicker] = useState(Boolean(keywordHint));

  const createStrategy = useMutation({
    mutationFn: async (name: string) => {
      const tpl = templateId ? STARTER_TEMPLATES.find((t) => t.id === templateId) : null;
      const blankDsl: Record<string, unknown> = {
        schema_version: "2.5",
        timeframe: "1d",
        symbols: meta.watchSymbols.slice(0, 5),
        entry: {
          logic: "AND",
          rules: [
            {
              type: "indicator_cross",
              indicator: "close",
              params: {},
              cross_indicator: "sma",
              cross_params: { period: 20 },
              direction: "crosses_above",
            },
          ],
        },
        exit: {
          logic: "OR",
          rules: [
            {
              type: "indicator_cross",
              indicator: "close",
              params: {},
              cross_indicator: "sma",
              cross_params: { period: 60 },
              direction: "crosses_below",
            },
          ],
        },
        filters: [],
        position_sizing: { type: "fixed_pct", position_pct: 0.1 },
        risk: { stoploss: -0.08, max_open_trades: 5 },
        metadata: { name, description: "自由新建策略，可在研究台或画布自定义全部规则" },
      };
      const dsl = structuredClone(tpl ? tpl.dsl : blankDsl) as Record<string, unknown>;
      const resolvedMarket = marketParam || market;
      const resolvedSector = sectorParam || "all";
      const secMeta = getSectorMeta(resolvedSector);
      const parsedParamSymbols = symbolsParam
        ? symbolsParam.split(",").map((s) => s.trim()).filter(Boolean)
        : [];
      const paramExclusions = excludeSymbolsParam
        ? excludeSymbolsParam.split(",").map((s) => s.trim()).filter(Boolean)
        : [];
      const excludedList = Array.from(new Set([...paramExclusions, ...storedExclusions]));
      const basketPool =
        parsedParamSymbols.length > 0
          ? parsedParamSymbols
          : keywordHint
            ? [
                keywordHint.includes("/") || keywordHint.includes(".") || /^[A-Z]{2,6}$/.test(keywordHint.trim())
                  ? keywordHint.trim()
                  : `${keywordHint.trim()}/USDT`,
              ]
            : storedCleanBasket.length > 0
              ? storedCleanBasket.slice(0, 6)
              : (secMeta?.tickers ?? meta.watchSymbols).slice(0, 5);
      const cleanPool = basketPool.filter((s) => !excludedList.includes(s));
      const tplHasDedicatedUniverse = Boolean(tpl?.dsl?.universe);
      if (parsedParamSymbols.length > 0 || !tplHasDedicatedUniverse) {
        dsl.symbols = cleanPool.length > 0 ? cleanPool : basketPool;
      }
      if (poolMode === "universe" && !(tpl?.dsl?.universe)) {
        dsl.universe = {
          mode: "dynamic_screener",
          market_id: secMeta?.marketId ?? resolvedMarket,
          sector_id: resolvedSector || "all",
          rank_by:
            templateId === "hotspot_x"
              ? "rs_leaders"
              : templateId === "qmom_csi300"
                ? "low_vol_quality_momentum"
                : "volume_surge",
          top_k: Math.max(5, dsl.symbols ? (dsl.symbols as string[]).length : 6),
          rebalance_interval: templateId === "qmom_csi300" ? "1M" : "1d",
          max_open_trades: templateId === "qmom_csi300" ? 10 : 5,
          exclude_symbols: excludedList,
        };
      }
      if (excludedList.length > 0) {
        const existingFilters = Array.isArray(dsl.filters) ? [...dsl.filters] : [];
        if (!existingFilters.some((f) => (f as { type?: string }).type === "manipulation_score_filter")) {
          existingFilters.push({
            type: "manipulation_score_filter",
            max_score: 0.45,
            missing_data_policy: "degrade_to_paper_only",
          });
        }
        dsl.filters = existingFilters;
      }
      const created = await api.post<{ id: string; name?: string }>("/api/v2/strategies", {
        name,
        strategy_type: "rule_dsl",
        source_type: "manual",
      });
      await api.post(`/api/v2/strategies/${created.id}/versions`, { rule_dsl: dsl, created_by: "web" });
      return { ...created, name };
    },
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ["strategies"] });
      setShowNew(false);
      setNewName("");
      setTemplateId(null);
      setShowTemplatePicker(false);
      if (created?.id) {
        recordRecent(created.id);
        setSelectedId(created.id);
        setActivePane("strategy");
        setStrategyMode("studio");
      }
    },
  });

  const active = strategies.find((s) => s.id === activeId);
  const ws = workspace as Record<string, unknown> | undefined;
  const versions = (ws?.versions ?? []) as Record<string, unknown>[];
  const latest = versions[0];
  const latestVersionId = String(ws?.latest_version_id ?? latest?.id ?? "");
  const recentBacktests = (ws?.recent_backtests ?? []) as Record<string, unknown>[];
  const recentDryruns = (ws?.recent_dryruns ?? []) as Record<string, unknown>[];
  const workspaceBindings = (ws?.bindings ?? []) as WorkspaceBindingItem[];
  const workspaceActivities = (ws?.activity ?? []) as WorkspaceActivityItem[];
  const readiness = ws?.readiness as Record<string, unknown> | undefined;
  const readinessChecks = Array.isArray(readiness?.checks)
    ? (readiness.checks as ReadinessCheck[])
    : undefined;
  const { passed: readinessPassed, total: readinessTotal } = readinessChecks
    ? countPassedReadinessChecks(readinessChecks)
    : { passed: Number(readiness?.passed_count ?? 0), total: Number(readiness?.total ?? 11) };

  const selectPaneClean = (pane: FactoryPane) => {
    setActivePane(pane);
    const next = new URLSearchParams(searchParams);
    next.delete("tab");
    next.delete("run");
    next.delete("universe");
    if (pane === "strategy") next.delete("view");
    else next.set("view", pane);
    setSearchParams(next, { replace: true });
  };

  const selectStrategyClean = (id: string, mode: "studio" | "canvas" = "studio") => {
    recordRecent(id);
    setSelectedId(id);
    setActivePane("strategy");
    setStrategyMode(mode);
    const next = new URLSearchParams(searchParams);
    next.delete("tab");
    next.delete("view");
    next.delete("run");
    next.delete("universe");
    setSearchParams(next, { replace: true });
  };

  const clearKeyword = () => {
    const next = new URLSearchParams(searchParams);
    next.delete("keyword");
    setSearchParams(next, { replace: true });
  };

  const handleDuplicate = (s: StrategyCardBrief) => {
    duplicateStrategy.mutate(
      { strategyId: s.id, name: `${s.name} (副本)` },
      {
        onSuccess: (cloned) => {
          notify("策略已克隆", `已生成新副本：${cloned.name}`, "bull");
          selectStrategyClean(cloned.id, "studio");
        },
        onError: (err) => notify("克隆失败", err instanceof Error ? err.message : "请重试", "bear"),
      },
    );
  };

  const handleOpenRename = (s: StrategyCardBrief) => {
    setRenameTarget(s);
    setRenameValue(s.name);
  };

  const handleArchive = (s: StrategyCardBrief) => {
    archiveStrategy.mutate(
      { strategyId: s.id, reason: "user_archived_from_factory" },
      {
        onSuccess: () => notify("已归档策略", `${s.name} 及未归档版本已归档`, "amber"),
        onError: (err) => notify("归档失败", err instanceof Error ? err.message : "操作失败", "bear"),
      },
    );
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      {/* SINGLE FULL-BLEED TOP WORKSPACE SWITCHER BAR (Zero Double Sidebar!) */}
      <FactoryTopBar
        activePane={activePane}
        strategyMode={strategyMode}
        activeStrategy={active}
        activeVersionNo={latest?.version_no as number | string | undefined}
        strategies={strategies}
        strategyGroups={strategyGroups}
        readinessPassed={readinessPassed}
        readinessTotal={readinessTotal}
        onSelectStrategy={selectStrategyClean}
        onSelectPane={selectPaneClean}
        onChangeStrategyMode={setStrategyMode}
        onNewStrategy={() => {
          setTemplateId(null);
          setShowTemplatePicker(false);
          setShowNew(true);
        }}
        onOpenAI={() => setShowAIBuilder(true)}
        onOpenReadinessDrawer={() => setShowReadinessDrawer(true)}
        onDuplicateStrategy={handleDuplicate}
        onRenameStrategy={handleOpenRename}
        onArchiveStrategy={handleArchive}
        onDeleteStrategy={(s) => {
          setDeleteConflict(null);
          setDeleteTarget(s);
        }}
      />

      {/* FULL-BLEED WORKBENCH STAGE (100% remaining viewport width, ZERO second sidebar!) */}
      <div className="quant-canvas flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {keywordHint && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-accent/25 bg-accent-soft px-5 py-2 text-[12.5px]">
            <div className="flex items-center gap-2 text-text">
              <Flame className="size-3.5 text-accent-text" />
              <span>已携带突发热点线索</span>
              <span className="rounded-full bg-card px-2 py-0.5 font-mono text-[11.5px] font-semibold text-accent-text shadow-card">
                ${keywordHint}
              </span>
              <span className="text-text-2">新建策略或打开画布可直接注入。</span>
            </div>
            <button type="button" onClick={clearKeyword} className="text-[12px] font-medium text-text-2 hover:text-text">
              清除
            </button>
          </div>
        )}

        {/* PANE 0: FULL-BLEED HIGH-DENSITY STRATEGY CATALOG TABLE (Scales cleanly to 100+ strategies!) */}
        {activePane === "catalog" && (
          <StrategyCatalogView
            strategies={strategies}
            activeStrategyId={activeId}
            onOpenStrategy={(id) => selectStrategyClean(id, "studio")}
            onOpenCanvas={(id) => selectStrategyClean(id, "canvas")}
            onNewStrategy={() => {
              setTemplateId(null);
              setShowTemplatePicker(false);
              setShowNew(true);
            }}
            onOpenAI={() => setShowAIBuilder(true)}
            onDuplicateStrategy={handleDuplicate}
            onRenameStrategy={handleOpenRename}
            onArchiveStrategy={handleArchive}
            onDeleteStrategy={(s) => {
              setDeleteConflict(null);
              setDeleteTarget(s);
            }}
          />
        )}

        {/* PANE 1: SINGLE STRATEGY WORKBENCH */}
        {activePane === "strategy" && (
          <>
            {active ? (
              <div className="min-h-0 flex-1 overflow-hidden">
                  {wsLoading ? (
                    <div className="space-y-3 p-6">
                      {[0, 1, 2].map((i) => (
                        <Skeleton key={i} className="h-24" />
                      ))}
                    </div>
                  ) : strategyMode === "canvas" ? (
                    <div className="relative h-full w-full">
                      {saveMsg && (
                        <div className="absolute left-1/2 top-4 z-20 -translate-x-1/2 rounded-full bg-ink-cta px-4 py-1.5 text-[12px] font-semibold text-on-ink-cta shadow-elevated">
                          {saveMsg}
                        </div>
                      )}
                      <CanvasEditor
                        initialDsl={(latest?.rule_dsl as Record<string, unknown>) ?? null}
                        keywordHint={keywordHint}
                        onSave={(dsl) => {
                          setSaveMsg("");
                          createVersion.mutate(
                            { rule_dsl: dsl, created_by: "web-canvas" },
                            {
                              onSuccess: () => {
                                setSaveMsg("已保存为新版本");
                                window.setTimeout(() => setSaveMsg(""), 2500);
                              },
                              onError: (e) => setSaveMsg(e instanceof Error ? e.message : "保存失败"),
                            }
                          );
                        }}
                      />
                    </div>
                  ) : (
                    <StrategyStudioView
                      strategyId={active.id}
                      strategyName={active.name}
                      latest={latest}
                      latestVersionId={latestVersionId}
                      versions={versions}
                      backtests={recentBacktests}
                      dryruns={recentDryruns}
                      bindings={workspaceBindings}
                      activities={workspaceActivities}
                      readiness={readiness}
                      onOpenCanvas={() => setStrategyMode("canvas")}
                      onOpenReadinessDrawer={() => setShowReadinessDrawer(true)}
                      onOpenRunsLedger={(runId) => {
                        const next = new URLSearchParams(searchParams);
                        next.set("view", "runs");
                        if (runId != null) next.set("run", String(runId));
                        setSearchParams(next, { replace: true });
                        setActivePane("runs");
                      }}
                    />
                  )}
                </div>
            ) : listLoading ? (
              <div className="space-y-3 p-6">
                <Skeleton className="h-28" />
                <Skeleton className="h-64" />
              </div>
            ) : (
              <div className="flex flex-1 flex-col items-center justify-center p-8">
                <EmptyState
                  icon={<Cpu />}
                  title="创建你的第一个量化策略"
                  description="用自然语言生成策略规则，或从精选蓝图一键克隆并运行历史回测。"
                  action={
                    <div className="flex flex-wrap items-center gap-2.5">
                      <VoltButton size="md" variant="primary" icon={<Plus />} onClick={() => setShowNew(true)}>
                        新建策略
                      </VoltButton>
                      <VoltButton size="md" variant="secondary" icon={<Sparkles />} onClick={() => setShowAIBuilder(true)}>
                        AI 生成策略
                      </VoltButton>
                      <VoltButton size="md" variant="ghost" onClick={() => selectPaneClean("blueprints")}>
                        浏览蓝图库
                      </VoltButton>
                    </div>
                  }
                />
              </div>
            )}
          </>
        )}

        {/* PANE 2: UNIVERSAL MULTI-STRATEGY PORTFOLIO WORKBENCH (FULL-BLEED) */}
        {activePane === "groups" && (
          <div className="min-h-0 flex-1 overflow-y-auto p-5 lg:p-6">
            <StrategyGroupPanel strategies={strategies} />
          </div>
        )}

        {/* PANE 3: FULL-BLEED STARTER BLUEPRINT LIBRARY */}
        {activePane === "blueprints" && (
          <div className="min-h-0 flex-1 overflow-y-auto p-5 lg:p-6">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-5">
              <div>
                <h2 className="font-display text-[20px] font-bold tracking-tight text-text">策略蓝图库</h2>
                <p className="mt-1 text-[13px] text-text-2">
                  精选常见量化范式骨架，点击任意蓝图一键克隆为你的策略并进入满屏研究台自由调参。
                </p>
              </div>
              <div className="flex items-center gap-2">
                <VoltButton size="md" variant="secondary" icon={<Sparkles />} onClick={() => setShowAIBuilder(true)}>
                  AI 对话定制
                </VoltButton>
                <VoltButton size="md" variant="primary" icon={<Plus />} onClick={() => setShowNew(true)}>
                  新建空白策略
                </VoltButton>
              </div>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
              {STARTER_TEMPLATES.map((tpl) => (
                <button
                  key={tpl.id}
                  type="button"
                  onClick={() => {
                    setTemplateId(tpl.id);
                    setShowTemplatePicker(true);
                    setNewName(tpl.name);
                    setShowNew(true);
                  }}
                  className="group flex flex-col justify-between gap-4 rounded-2xl border border-border bg-card p-5 text-left shadow-card transition-all hover:border-border-hover hover:shadow-elevated"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", tpl.riskTone)}>
                        {tpl.risk}
                      </span>
                      <span className="text-[11.5px] font-medium text-text-3">{tpl.tag}</span>
                    </div>
                    <div className="mt-3 font-display text-[16px] font-bold text-text group-hover:text-accent-text">
                      {tpl.name}
                    </div>
                    <div className="mt-1.5 text-[13px] leading-relaxed text-text-2">{tpl.desc}</div>
                  </div>
                  <div className="flex items-center justify-between border-t border-border pt-3 text-[12.5px] font-semibold text-accent-text">
                    <span>克隆并进入研究台</span>
                    <ChevronRight className="size-4 transition-transform group-hover:translate-x-0.5" />
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* PANE 4: CROSS-STRATEGY RUN LEDGER & DRY-RUN PROCESS MONITOR */}
        {activePane === "runs" && (
          <div className="min-h-0 flex-1 overflow-y-auto">
            <Suspense fallback={<PaneLoader />}>
              <BacktestSimulationPage />
            </Suspense>
          </div>
        )}

        {/* PANE 5: ACCOUNT-WIDE ATTRIBUTION & EVOLUTION */}
        {activePane === "evolve" && (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border bg-card px-5">
              <div className="font-display text-[15px] font-bold text-text">全局归因与影子进化</div>
              <SpringPillTabs
                size="sm"
                items={[
                  { id: "clusters", label: "失败聚类与补丁" },
                  { id: "shadow", label: "影子对比与升级" },
                  { id: "review", label: "成长复盘报告" },
                ]}
                value={evolveSub}
                onChange={setEvolveSub}
              />
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto py-4">
              <Suspense fallback={<PaneLoader />}>
                {evolveSub === "clusters" && <FailureClusteringPage />}
                {evolveSub === "shadow" && <StrategyOptimizationPage />}
                {evolveSub === "review" && <GrowthReviewPage />}
              </Suspense>
            </div>
          </div>
        )}
      </div>

      {/* 新建策略弹窗（极简轻快：填名称即建，模板骨架完全可选） */}
      {showNew && (
        <ObsidianModal
          open
          onClose={() => setShowNew(false)}
          tone="amber"
          maxWidth="max-w-[480px]"
          title="新建策略"
          subtitle="输入名称即可快速创建，进入后可在研究台或画布自由编辑全部规则。"
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setShowNew(false)}>
                取消
              </VoltButton>
              <VoltButton
                variant="primary"
                disabled={!newName.trim() || createStrategy.isPending}
                onClick={() => createStrategy.mutate(newName.trim())}
              >
                {createStrategy.isPending ? "创建中…" : "创建"}
              </VoltButton>
            </>
          }
        >
          <div className="space-y-4">
            <div>
              <label className="mb-1.5 block text-[12px] font-semibold text-text-2">策略名称</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && newName.trim() && !createStrategy.isPending) {
                    createStrategy.mutate(newName.trim());
                  }
                }}
                placeholder="策略名称"
                autoFocus
                className="w-full rounded-xl border border-border bg-surface px-3.5 py-2.5 text-[13.5px] text-text focus:border-accent focus:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
              />
            </div>

            <div>
              <div className="mb-1.5 text-[12px] font-semibold text-text-2">
                交易范围（{sectorParam && sectorParam !== "all" ? getSectorMeta(sectorParam)?.name ?? meta.shortLabel : meta.shortLabel}）
              </div>
              <div className="grid grid-cols-2 gap-2 text-[12px]">
                <button
                  type="button"
                  onClick={() => setPoolMode("universe")}
                  className={cn(
                    "rounded-xl border px-3 py-2.5 text-left transition",
                    poolMode === "universe"
                      ? "border-accent bg-accent-soft font-semibold text-accent-text"
                      : "border-border bg-surface/60 text-text-2 hover:text-text"
                  )}
                >
                  <div>全市场 / 行业动态池</div>
                  <div className="mt-0.5 text-[11px] opacity-75">按因子自动轮动 Top-K</div>
                </button>
                <button
                  type="button"
                  onClick={() => setPoolMode("basket")}
                  className={cn(
                    "rounded-xl border px-3 py-2.5 text-left transition",
                    poolMode === "basket"
                      ? "border-accent bg-accent-soft font-semibold text-accent-text"
                      : "border-border bg-surface/60 text-text-2 hover:text-text"
                  )}
                >
                  <div>自定义标的篮子</div>
                  <div className="mt-0.5 text-[11px] opacity-75">追踪 {meta.watchSymbols.slice(0, 2).join(", ")} 等</div>
                </button>
              </div>
            </div>

            {/* Optional Starter Template Accordion — collapsed by default, NEVER mandatory */}
            <div className="rounded-xl border border-border bg-surface/45">
              <button
                type="button"
                onClick={() => setShowTemplatePicker((v) => !v)}
                className="flex w-full items-center justify-between px-3.5 py-2.5 text-left"
              >
                <div className="min-w-0">
                  <span className="text-[12.5px] font-semibold text-text">
                    使用初始模板（可选）
                  </span>
                  <span className="ml-2 text-[11.5px] text-text-3">
                    {templateId
                      ? `已选：${STARTER_TEMPLATES.find((t) => t.id === templateId)?.name ?? templateId}`
                      : "默认空白起步"}
                  </span>
                </div>
                <ChevronDown
                  className={cn("size-4 shrink-0 text-text-3 transition-transform", showTemplatePicker && "rotate-180")}
                />
              </button>
              {showTemplatePicker && (
                <div className="grid grid-cols-1 gap-1.5 border-t border-border p-2.5 sm:grid-cols-2">
                  {STARTER_TEMPLATES.map((tpl) => {
                    const isPicked = templateId === tpl.id;
                    return (
                      <button
                        key={tpl.id}
                        type="button"
                        onClick={() =>
                          setTemplateId((cur) => {
                            const next = cur === tpl.id ? null : tpl.id;
                            if (next && !newName.trim()) {
                              setNewName(tpl.name);
                            }
                            return next;
                          })
                        }
                        className={cn(
                          "rounded-xl border px-3 py-2 text-left transition",
                          isPicked
                            ? "border-accent bg-accent-soft"
                            : "border-border bg-card hover:border-border-hover"
                        )}
                      >
                        <div className="text-[12.5px] font-semibold text-text">{tpl.name}</div>
                        <div className="mt-0.5 line-clamp-1 text-[11px] text-text-3">{tpl.desc}</div>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
          {createStrategy.isError && (
            <div className="mt-2 rounded-xl bg-bear-soft px-3 py-2 text-[12px] text-bear">
              {createStrategy.error instanceof Error ? createStrategy.error.message : "创建失败，请重试"}
            </div>
          )}
        </ObsidianModal>
      )}

      {/* AI 对话生成策略工作台 */}
      {showAIBuilder && (
        <AIStrategyBuilderModal
          open
          initialPrompt={aiInitialPrompt}
          onClose={() => {
            setShowAIBuilder(false);
            setAiInitialPrompt(undefined);
          }}
          onCreated={(newId) => {
            qc.invalidateQueries({ queryKey: ["strategies"] });
            setSelectedId(newId);
            setActivePane("strategy");
            setStrategyMode("studio");
          }}
        />
      )}

      {/* 删除 / 归档确认弹窗 */}
      {deleteTarget && (
        <ObsidianModal
          open
          onClose={() => {
            setDeleteTarget(null);
            setDeleteConflict(null);
          }}
          tone="danger"
          maxWidth="max-w-[460px]"
          eyebrow="STRATEGY LIFECYCLE"
          title={`删除策略「${deleteTarget.name}」`}
          subtitle="删除后将永久移除该策略草稿及其未绑定版本，不可撤销。"
          footer={
            <div className="flex w-full items-center justify-end gap-2">
              <VoltButton
                variant="secondary"
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteConflict(null);
                }}
              >
                取消
              </VoltButton>
              {deleteConflict ? (
                <VoltButton
                  variant="primary"
                  disabled={archiveStrategy.isPending}
                  onClick={async () => {
                    try {
                      await archiveStrategy.mutateAsync(deleteTarget.id);
                      notify("已归档策略", `${deleteTarget.name} 已归档`, "amber");
                      setDeleteTarget(null);
                      setDeleteConflict(null);
                    } catch (err) {
                      notify("归档失败", err instanceof Error ? err.message : "操作失败", "bear");
                    }
                  }}
                >
                  <Archive className="size-3.5" />
                  {archiveStrategy.isPending ? "归档中…" : "改为归档"}
                </VoltButton>
              ) : (
                <VoltButton
                  variant="danger"
                  disabled={deleteStrategy.isPending}
                  onClick={async () => {
                    const target = deleteTarget;
                    try {
                      await deleteStrategy.mutateAsync(target.id);
                      if (selectedId === target.id) {
                        const fallback = strategies.find((s) => s.id !== target.id);
                        setSelectedId(fallback?.id ?? null);
                      }
                      notify("策略已删除", target.name, "bull");
                      setDeleteTarget(null);
                    } catch (err) {
                      if (err instanceof ApiError && err.status === 409) {
                        try {
                          const parsed = JSON.parse(err.message);
                          const d = parsed?.detail ?? parsed;
                          setDeleteConflict({
                            message: d?.message || "该策略存在历史回测或资金关联记录，无法直接物理删除",
                            hint: d?.hint,
                          });
                          return;
                        } catch {
                          setDeleteConflict({
                            message: "该策略存在关联运行记录，建议改为归档以保留审计历史。",
                          });
                          return;
                        }
                      }
                      notify("删除失败", err instanceof Error ? err.message : "请重试", "bear");
                    }
                  }}
                >
                  <Trash2 className="size-3.5" />
                  {deleteStrategy.isPending ? "删除中…" : "确认删除"}
                </VoltButton>
              )}
            </div>
          }
        >
          {deleteConflict ? (
            <div className="space-y-2 rounded-xl border border-warn/35 bg-warn/10 p-3.5 text-[12.5px] leading-relaxed text-text">
              <div className="font-semibold text-warn">{deleteConflict.message}</div>
              {deleteConflict.hint && <div className="text-xs text-text-2">{deleteConflict.hint}</div>}
            </div>
          ) : (
            <div className="rounded-xl border border-border bg-surface p-3.5 text-[12.5px] leading-relaxed text-text-2">
              若该策略已关联历史回测或成长进化档案，系统会自动保护并发起归档提示，不会误删审计轨迹。
            </div>
          )}
        </ObsidianModal>
      )}

      {/* 重命名策略弹窗 */}
      {renameTarget && (
        <ObsidianModal
          open
          onClose={() => setRenameTarget(null)}
          tone="amber"
          maxWidth="max-w-[440px]"
          title="重命名策略"
          subtitle="修改策略显示名称，不影响已有版本和回测记录。"
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setRenameTarget(null)}>
                取消
              </VoltButton>
              <VoltButton
                variant="primary"
                disabled={!renameValue.trim() || renameValue.trim() === renameTarget.name || renameStrategy.isPending}
                onClick={() =>
                  renameStrategy.mutate(
                    { strategyId: renameTarget.id, name: renameValue.trim() },
                    {
                      onSuccess: () => {
                        notify("已重命名策略", renameValue.trim(), "bull");
                        setRenameTarget(null);
                      },
                      onError: (err) =>
                        notify("重命名失败", err instanceof Error ? err.message : "请检查名称是否重复", "bear"),
                    },
                  )
                }
              >
                {renameStrategy.isPending ? "保存中…" : "确认修改"}
              </VoltButton>
            </>
          }
        >
          <input
            value={renameValue}
            onChange={(e) => setRenameValue(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                renameValue.trim() &&
                renameValue.trim() !== renameTarget.name &&
                !renameStrategy.isPending
              ) {
                renameStrategy.mutate(
                  { strategyId: renameTarget.id, name: renameValue.trim() },
                  {
                    onSuccess: () => {
                      notify("已重命名策略", renameValue.trim(), "bull");
                      setRenameTarget(null);
                    },
                    onError: (err) =>
                      notify("重命名失败", err instanceof Error ? err.message : "请检查名称是否重复", "bear"),
                  },
                );
              }
            }}
            placeholder="输入新的策略名称"
            autoFocus
            maxLength={128}
            className="w-full rounded-xl border border-border bg-surface px-3.5 py-2.5 text-[13.5px] text-text focus:border-accent focus:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
          />
        </ObsidianModal>
      )}

      {/* 单策略实盘体检抽屉 */}
      <ReadinessDrawer
        open={showReadinessDrawer}
        strategyId={activeId}
        strategyName={active?.name}
        onClose={() => setShowReadinessDrawer(false)}
      />
    </div>
  );
}
