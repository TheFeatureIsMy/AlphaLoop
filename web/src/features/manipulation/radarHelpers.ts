import type { ManipulationEvidenceLayer, ManipulationScore, ScannerHitItem } from "@/lib/types";

export const RADAR_TIMEFRAMES = ["5m", "15m", "1h", "4h"] as const;

export const LAYER_LABELS: Record<string, string> = {
  A_price: "A 量价",
  B_orderbook: "B 盘口",
  C_onchain: "C 链上",
  D_social: "D 舆情",
  E_cross_market: "E 合约",
};

export const FSM_STAGES = [
  { key: "suspected", aliases: ["suspected"], label: "嫌疑" },
  { key: "accumulate", aliases: ["accumulate", "accumulating"], label: "吸筹" },
  { key: "markup", aliases: ["markup"], label: "拉升" },
  { key: "distribute", aliases: ["distribute", "markdown"], label: "派发" },
  { key: "collapse", aliases: ["collapse", "completed"], label: "砸盘" },
] as const;

export const STAGE_ZH: Record<string, string> = {
  suspected: "嫌疑初现",
  accumulate: "暗中吸筹",
  accumulating: "暗中吸筹",
  markup: "拉升诱多",
  distribute: "高位派发",
  markdown: "高位派发",
  collapse: "砸盘收割",
  completed: "周期已结案",
  false_alarm: "误报排除",
  standby: "常态平稳",
  resolved: "已结案",
  closed: "已结案",
};

const MANIPULATION_TYPE_ZH: Record<string, string> = {
  pump_and_dump: "拉高出货",
  pump_dump: "拉高出货",
  stop_hunt: "插针扫损",
  spoofing: "盘口假墙诱捕",
  wash_trading: "对倒洗盘",
  liquidity_trap: "流动性陷阱",
  funding_squeeze: "费率轧空挤压",
  bear_raid: "砸盘打压",
  short_squeeze: "逼空拉爆",
  long_squeeze: "多杀多连环爆",
  accumulation_breakout: "暗中吸筹拉升",
  distribution_dump: "高位派发砸盘",
  whale_dump: "巨鲸集中抛售",
  front_running: "抢跑夹击",
};

export const RISK_LEVEL_ZH: Record<string, string> = {
  critical: "极高危",
  extreme: "极高危",
  high: "高危",
  elevated: "偏高",
  medium: "中危",
  moderate: "中危",
  low: "低危",
  normal: "平稳",
  none: "平稳",
  unassessed: "未评估",
};

export const DIRECTION_ZH: Record<string, string> = {
  long: "偏多",
  short: "偏空",
  neutral: "观望",
  buy: "偏多",
  sell: "偏空",
  none: "观望",
};

const ACTION_ZH: Record<string, string> = {
  avoid: "规避开仓",
  block: "禁止新开",
  hard_block: "强制拦截",
  reduce: "减仓防守",
  exit: "清仓离场",
  exit_or_short: "离场/择机反手",
  ambush: "小仓埋伏",
  ride: "顺势持有",
  caution: "收紧止损",
  watch: "持续观察",
  wait: "暂缓观察",
  hold: "维持观察",
  follow: "顺势跟进",
  long: "顺势偏多",
  short: "反手偏空",
  alert: "高危警戒",
  warning: "预警关注",
  monitor: "持续盯盘",
};

const SIZING_ZH: Record<string, string> = {
  small: "轻仓",
  medium: "中仓",
  large: "重仓",
  reduce: "减仓",
  none: "空仓观望",
};

/** Aligned with backend `case_repository.COMPLETED_STAGES = {"completed", "false_alarm"}` */
export function isCaseClosed(stage?: string | null): boolean {
  const s = (stage ?? "").trim().toLowerCase();
  return s === "completed" || s === "false_alarm" || s === "resolved" || s === "closed";
}

export function formatStageCn(stage?: string | null): string {
  if (!stage) return "常态平稳";
  const key = stage.trim().toLowerCase();
  return STAGE_ZH[key] ?? stage;
}

export function formatManipulationTypeCn(raw?: string | null): string {
  if (!raw) return "异常异动";
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
  return MANIPULATION_TYPE_ZH[key] ?? raw;
}

export function formatRiskLevelCn(level?: string | null): string {
  if (!level) return "平稳";
  const key = level.trim().toLowerCase();
  return RISK_LEVEL_ZH[key] ?? level;
}

export function formatDirectionCn(dir?: string | null): string {
  if (!dir) return "观望";
  const key = dir.trim().toLowerCase();
  return DIRECTION_ZH[key] ?? dir;
}

export function formatActionCn(action?: string | null): string {
  if (!action) return "持续观察";
  const key = action.trim().toLowerCase().replace(/[\s-]+/g, "_");
  return ACTION_ZH[key] ?? action;
}

export function formatSizingCn(sizing?: string | null): string {
  if (!sizing) return "标准";
  const key = sizing.trim().toLowerCase();
  return SIZING_ZH[key] ?? sizing;
}

export function normalizeStageKey(stage?: string | null): string {
  const s = (stage ?? "").toLowerCase();
  if (s === "accumulating") return "accumulate";
  if (s === "markdown") return "distribute";
  if (s === "completed") return "collapse";
  return s;
}

/**
 * Rescales a 0..1 fraction (confidence, completeness, similarity, layer score) to 0..100.
 * NOT for backend manipulation scores — those already arrive on 0..100, use `scorePct`.
 */
export function normalizePct(val: number | null | undefined): number {
  const num = Number.isFinite(val) ? Number(val) : 0;
  const scaled = num > 1 ? num : num * 100;
  return Math.min(Math.max(scaled, 0), 100);
}

/** Backend manipulation scores are already 0..100 — render as delivered, never rescale. */
export function scorePct(val: number | null | undefined): number | null {
  if (val === null || val === undefined) return null;
  const num = Number(val);
  if (!Number.isFinite(num)) return null;
  return Math.min(Math.max(num, 0), 100);
}

/**
 * Sub-scores fed by an optional evidence layer are persisted as 0 when that layer had no data
 * (`compute_manipulation_scores` skips absent layers), so 0 is not a measurement there. Return null
 * unless `data_quality` confirms the layer was available.
 */
export function layerScorePct(
  val: number | null | undefined,
  dataQuality: Record<string, boolean> | null | undefined,
  layer: string,
): number | null {
  if (!dataQuality || dataQuality[layer] !== true) return null;
  return scorePct(val);
}

/**
 * Same contract for a single scored component (`stop_hunt`, `pump_dump`, `liquidity_trap`,
 * `holder_concentration`, `funding_squeeze`, or the overall `assessed` verdict): a component nobody
 * could measure is persisted as 0, so 0 is not a reading there. Rows written since the backend added
 * per-component flags carry `component_flags`; older rows fall back to `legacyLayer`, or to the
 * delivered value when no layer gate applied to that component before.
 */
export function componentScorePct(
  val: number | null | undefined,
  dataQuality: Record<string, boolean> | null | undefined,
  component: string,
  legacyLayer?: string,
): number | null {
  if (dataQuality?.component_flags === true) {
    return dataQuality[component] === true ? scorePct(val) : null;
  }
  return legacyLayer ? layerScorePct(val, dataQuality, legacyLayer) : scorePct(val);
}

/** Backend verdict only (`scoring._risk_level`: >=60 high, >=80 extreme) — never a client-side score threshold. */
export function isHighRiskLevel(level?: string | null): boolean {
  const s = (level ?? "").trim().toLowerCase();
  return s === "high" || s === "extreme" || s === "critical";
}

/** Detect default English backend rationale so UI can render crisp Chinese guidance instead */
export function isPlainAsciiSentence(text?: string | null): boolean {
  if (!text) return false;
  return !/[\u4e00-\u9fff]/.test(text);
}

/** Measured evidence features per layer, keyed by the backend feature name. */
const EVIDENCE_FEATURE_ZH: Record<string, string> = {
  // A · price
  wick_ratio_up: "上影线占比",
  wick_ratio_down: "下影线占比",
  volume_zscore: "成交量异常",
  price_range_spike: "振幅突增",
  pump_then_dump: "拉高后砸盘",
  dump_then_recover: "砸盘后收回",
  pinbar_score: "针形 K 线",
  volume_price_divergence: "量价背离",
  consolidation_score: "横盘收敛",
  breakout_velocity: "突破速度",
  distribution_signature: "派发特征",
  // B · orderbook
  spoof_score: "撤单诱捕",
  depth_imbalance_score: "盘口失衡",
  liquidity_void_score: "流动性空洞",
  large_order_pressure: "大单压力",
  spread_volatility: "价差波动",
  // C · on-chain
  holder_concentration_score: "筹码集中度",
  holder_concentration_delta: "集中度变化",
  exchange_inflow_zscore: "交易所流入异常",
  whale_activity_score: "巨鲸活跃度",
  new_holder_velocity: "新地址增速",
  // D · social
  social_mention_velocity: "提及增速",
  kol_pump_score: "KOL 喊单热度",
  sentiment_extreme_score: "情绪极端度",
  retail_fomo_score: "散户追高",
  social_price_divergence: "舆情价差背离",
  // E · cross-market
  funding_rate_zscore: "资金费率异常",
  basis_zscore: "基差异常",
  oi_surge_score: "持仓量突增",
  liquidation_imbalance: "爆仓失衡",
  long_short_extreme: "多空比极端",
  cross_market_squeeze_score: "合约挤压指数",
};

/** The display text of one feature payload, or null when it carries no usable reading. */
function featureValueText(raw: unknown): string | null {
  if (typeof raw === "number") return Number.isFinite(raw) ? raw.toFixed(2) : null;
  if (typeof raw === "string") return raw.trim() === "" ? null : raw;
  if (raw && typeof raw === "object") {
    const payload = raw as { value?: unknown; display?: unknown };
    if (typeof payload.display === "string" && payload.display.trim() !== "") return payload.display;
    return featureValueText(payload.value);
  }
  return null;
}

export function normalizeEvidenceFeatures(
  raw?: ManipulationEvidenceLayer["features"]
): Array<{ name: string; value: string }> {
  if (!raw) return [];
  const entries: Array<[string, unknown]> = Array.isArray(raw)
    ? raw.map((f) => [String(f.name), f.value] as [string, unknown])
    : typeof raw === "object"
    ? Object.entries(raw)
    : [];
  const out: Array<{ name: string; value: string }> = [];
  for (const [key, value] of entries) {
    // A payload without a usable reading is dropped: an absent feature was never measured.
    const text = featureValueText(value);
    if (text === null) continue;
    out.push({ name: EVIDENCE_FEATURE_ZH[key] ?? key, value: text });
  }
  return out;
}

export interface RadarLiveRow {
  symbol: string;
  score: number | null;
  change24h: number | null;
  volumeRatio: number | null;
  marketId?: string;
  sectorName?: string;
  direction: string;
  scoreObj?: ManipulationScore;
}

/**
 * The one ordering of the live surveillance universe, shared by the suspect list and by the detail
 * panel's default target so the panel can never open on a symbol the list does not render. Rows are
 * scored symbols first (highest score), unscored rows last — an unknown score sorts below every real
 * 0..100 reading instead of masquerading as 0.
 */
export function mergeLiveRows(
  marketHits: ScannerHitItem[],
  scoreList: ManipulationScore[],
): RadarLiveRow[] {
  const scoreMap = new Map<string, ManipulationScore>();
  for (const s of scoreList) scoreMap.set(s.symbol, s);

  const rows = new Map<string, RadarLiveRow>();
  for (const h of marketHits) {
    const sObj = scoreMap.get(h.symbol);
    const leadPct = componentScorePct(sObj?.manipulation_score, sObj?.data_quality, "assessed");
    // The backend flags a row whose 24h change was never measured; `null` is not a measured 0.
    const chg =
      h.change_24h_known === false || !Number.isFinite(h.change_24h_pct) ? null : h.change_24h_pct;
    rows.set(h.symbol, {
      symbol: h.symbol,
      score: leadPct === null ? null : Math.round(leadPct),
      change24h: chg,
      volumeRatio: h.volume_ratio ?? null,
      marketId: h.market_id,
      sectorName: h.sector_name,
      // An unknown 24h change carries no direction; `null >= 0` would have claimed 偏多.
      direction: h.direction ?? (chg === null ? "neutral" : chg >= 0 ? "long" : "short"),
      scoreObj: sObj,
    });
  }
  for (const s of scoreList) {
    if (rows.has(s.symbol)) continue;
    const pct = componentScorePct(s.manipulation_score, s.data_quality, "assessed");
    rows.set(s.symbol, {
      symbol: s.symbol,
      score: pct === null ? null : Math.round(pct),
      change24h: null,
      volumeRatio: null,
      direction: "neutral",
      scoreObj: s,
    });
  }

  return Array.from(rows.values()).sort(
    (a, b) => (b.score ?? -1) - (a.score ?? -1) || (b.volumeRatio ?? 0) - (a.volumeRatio ?? 0),
  );
}
