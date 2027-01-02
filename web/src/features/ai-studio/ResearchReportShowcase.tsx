import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "motion/react";
import {
  Activity,
  ArrowRight,
  BookPlus,
  Check,
  CheckCircle2,
  ChevronDown,
  Code2,
  Database,
  Download,
  Loader2,
  Network,
  Radio,
  RotateCcw,
  Scale,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { api } from "@/lib/api";
import { formatSignedPct } from "@/lib/format";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import {
  useConfirmStrategyDraft,
  useGenerateStrategyDraft,
  usePublishResearchSignal,
  useResearchCandidates,
  useResearchReport,
  useSaveResearchToRag,
} from "@/lib/hooks";
import { inferMarketFromSymbol, MARKET_METAS, type MarketScopeId } from "@/lib/market";
import { useTheme } from "@/theme/ThemeProvider";
import { useToast } from "@/lib/toast";
import type {
  AIResearchRun,
  AgentOpinion,
  ResearchReportResponse,
  SignalCandidateResponse,
  StrategyDraftResponse,
} from "@/lib/types";
import { cn } from "@/lib/utils";
import { AIReasoningTheater } from "./AIReasoningTheater";
import {
  extractLiveStage,
  extractMarketSnapshot,
  extractOrchestrationTrace,
  mapBackendStageToStep,
  type LiveDebateTurn,
  type LiveToolCallItem,
} from "./ReasoningProcessPanel";

export interface ResearchReportShowcaseProps {
  runs: AIResearchRun[];
  focusedRun: AIResearchRun | null;
  preloadedReport?: ResearchReportResponse | null;
  preloadedCandidates?: SignalCandidateResponse[];
  bundleLoading?: boolean;
  busy: boolean;
  effort: string;
  debateRounds: number;
  riskRounds: number;
  analysts: string[];
  activePrompt: string;
  activeModel: string;
  onRefillPrompt: (promptText: string) => void;
  onTriggerRun: (symbol: string, promptText?: string) => void;
  onCancelRun?: (runId: number) => void;
  cancelling?: boolean;
  onDeleteRun?: (runId: number) => void;
  onOpenRag?: () => void;
}

const RATING_LABEL: Record<string, { zh: string; tone: "bull" | "bear" | "warn" }> = {
  buy: { zh: "买入做多", tone: "bull" },
  overweight: { zh: "偏多增持", tone: "bull" },
  hold: { zh: "观望持有", tone: "warn" },
  underweight: { zh: "偏空减持", tone: "bear" },
  sell: { zh: "卖出避险", tone: "bear" },
};

const RISK_LABEL: Record<string, { zh: string; cls: string }> = {
  low: { zh: "低风险", cls: "text-bull" },
  medium: { zh: "中风险", cls: "text-warn" },
  high: { zh: "高风险", cls: "text-bear" },
  extreme: { zh: "极高风险", cls: "text-bear" },
};

const STANCE_LABEL: Record<string, { label: string; cls: string }> = {
  bullish: { label: "看多", cls: "text-bull" },
  buy: { label: "看多", cls: "text-bull" },
  long: { label: "看多", cls: "text-bull" },
  bearish: { label: "看空", cls: "text-bear" },
  sell: { label: "看空", cls: "text-bear" },
  short: { label: "看空", cls: "text-bear" },
  cautious: { label: "谨慎", cls: "text-warn" },
  neutral: { label: "中性", cls: "text-text-2" },
};

function getStanceMeta(stance?: string) {
  const k = (stance || "neutral").toLowerCase();
  for (const [key, val] of Object.entries(STANCE_LABEL)) {
    if (k.includes(key)) return val;
  }
  return STANCE_LABEL.neutral;
}

function parseUtcMs(raw?: string | null): number {
  if (!raw) return Date.now();
  const s = raw.trim();
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(s) ? s : `${s.replace(" ", "T")}Z`;
  const parsed = Date.parse(normalized);
  return Number.isFinite(parsed) ? parsed : Date.now();
}

/** Extract clean valuation / price KPIs from live tool_calls summary when available. */
function extractFundKpis(toolCalls: LiveToolCallItem[]): Array<{ label: string; value: string }> {
  const priceTool = toolCalls.find((t) => t.tool === "get_price_and_technicals");
  if (!priceTool?.summary) return [];
  const txt = priceTool.summary;
  const kpis: Array<{ label: string; value: string }> = [];
  const patterns: Array<[string, RegExp]> = [
    ["PE", /PE=([0-9.]+)/],
    ["PB", /PB=([0-9.]+)/],
    ["ROE", /ROE=([0-9.]+%)/],
    ["总市值", /总市值=([0-9.]+亿)/],
    ["净利同比", /净利同比=([+-]?[0-9.]+%)/],
    ["Hurst", /Hurst=([0-9.]+)/],
  ];
  const factorTool = toolCalls.find((t) => t.tool === "get_factor_lab_scores");
  const combined = `${txt} ${factorTool?.summary ?? ""}`;
  for (const [label, rx] of patterns) {
    const m = combined.match(rx);
    if (m?.[1]) kpis.push({ label, value: m[1] });
  }
  return kpis;
}

/** Render inline [E#] citations as interactive subtle pill badges. */
function CitedText({
  text,
  onCiteClick,
}: {
  text: string;
  onCiteClick?: (eid: string) => void;
}) {
  if (!text) return null;
  const parts = text.split(/(\[E\d+\])/g);
  return (
    <>
      {parts.map((part, idx) => {
        const match = part.match(/^\[(E\d+)\]$/);
        if (match) {
          const eid = match[1];
          return (
            <button
              key={`${eid}-${idx}`}
              type="button"
              onClick={() => onCiteClick?.(eid)}
              className="mx-0.5 inline-flex items-center rounded bg-accent-soft px-1.5 py-0.5 align-baseline font-mono text-[10.5px] font-semibold text-accent-text transition hover:bg-accent/25"
              title={`查看实盘证据 ${eid}`}
            >
              {eid}
            </button>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </>
  );
}

export function ResearchReportShowcase({
  runs,
  focusedRun,
  preloadedReport,
  preloadedCandidates,
  bundleLoading = false,
  busy,
  effort,
  debateRounds,
  riskRounds,
  analysts,
  activePrompt,
  activeModel,
  onRefillPrompt,
  onTriggerRun,
  onCancelRun,
  cancelling = false,
  onDeleteRun,
  onOpenRag,
}: ResearchReportShowcaseProps) {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { isDark } = useTheme();
  const [viewMode, setViewMode] = useState<"report" | "graph">("report");
  const [thinkingOpen, setThinkingOpen] = useState(false);
  const [thinkingTab, setThinkingTab] = useState<"evidence" | "briefs" | "debate">("evidence");
  const [highlightedEid, setHighlightedEid] = useState<string | null>(null);
  const [selectedAnalystKey, setSelectedAnalystKey] = useState<string>("market");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [savedRagRunIds, setSavedRagRunIds] = useState<Record<number, boolean>>({});
  const [draft, setDraft] = useState<StrategyDraftResponse | null>(null);
  const [confirmedStrategyId, setConfirmedStrategyId] = useState<string | null>(null);
  const [showDraftJson, setShowDraftJson] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0.1);
  const [exportMenuOpen, setExportMenuOpen] = useState(false);

  const isRunWorking =
    focusedRun?.status === "running" ||
    focusedRun?.status === "pending" ||
    (busy && !focusedRun);

  const reportRunId =
    focusedRun && (focusedRun.status === "completed" || focusedRun.status === "degraded")
      ? focusedRun.id
      : null;

  const hasBundle = preloadedReport !== undefined || bundleLoading;
  const { data: fetchedReport, isLoading: fetchedReportLoading } = useResearchReport(reportRunId, !hasBundle);
  const { data: fetchedCandidates } = useResearchCandidates(reportRunId, !hasBundle);
  const report = preloadedReport !== undefined ? preloadedReport : fetchedReport;
  const candidates = preloadedCandidates !== undefined ? preloadedCandidates : fetchedCandidates;
  const reportLoading = bundleLoading || (!hasBundle && fetchedReportLoading);

  const handleExportReport = async (fmt: "html" | "md") => {
    if (!focusedRun) return;
    setExportMenuOpen(false);
    const theme = isDark ? "dark" : "light";
    try {
      const content = await api.getText(
        `/api/ai-research/v2/runs/${focusedRun.id}/export?format=${fmt}&theme=${theme}`
      );
      const blob = new Blob([content], {
        type: fmt === "html" ? "text/html;charset=utf-8" : "text/markdown;charset=utf-8",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `research_${focusedRun.id}_${focusedRun.symbol.replace(/[\\/\s]+/g, "-")}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      notify("研报已导出", `已下载 ${fmt.toUpperCase()} 文件`, "bull");
    } catch (err) {
      notify("导出失败", err instanceof Error ? err.message : "请重试", "bear");
    }
  };
  const generateDraft = useGenerateStrategyDraft();
  const confirmDraft = useConfirmStrategyDraft();
  const publishSignal = usePublishResearchSignal();
  const saveToRag = useSaveResearchToRag();

  // Auto-enter Fused Live Reasoning Graph Studio while running, then auto-transition to Report once completed!
  useEffect(() => {
    setConfirmDelete(false);
    setHighlightedEid(null);
    if (isRunWorking) {
      setViewMode("graph");
    } else if (focusedRun?.status === "completed") {
      setViewMode("report");
      setThinkingOpen(false);
    }
  }, [focusedRun?.id, focusedRun?.status, isRunWorking]);

  useEffect(() => {
    if (!isRunWorking) return;
    const baseMs = parseUtcMs(focusedRun?.started_at);
    const update = () => setElapsedSec(Math.max(0.1, (Date.now() - baseMs) / 1000));
    update();
    const id = window.setInterval(update, 500);
    return () => window.clearInterval(id);
  }, [isRunWorking, focusedRun?.id, focusedRun?.started_at]);

  const liveStage = extractLiveStage(focusedRun);
  const orchTrace = extractOrchestrationTrace(focusedRun);
  const snapshot = extractMarketSnapshot(focusedRun);

  const toolCalls: LiveToolCallItem[] = useMemo(() => {
    const fromTrace = Array.isArray(orchTrace?.tool_calls) ? (orchTrace.tool_calls as LiveToolCallItem[]) : [];
    const fromLive = Array.isArray(liveStage?.tool_calls) ? liveStage.tool_calls : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [orchTrace, liveStage]);

  const specialistBriefs: Record<string, { label?: string; content?: string }> = useMemo(() => {
    const fromTrace = (orchTrace?.specialist_briefs && typeof orchTrace.specialist_briefs === "object"
      ? orchTrace.specialist_briefs : {}) as Record<string, { label?: string; content?: string }>;
    const fromLive = (liveStage?.specialist_briefs && typeof liveStage.specialist_briefs === "object"
      ? liveStage.specialist_briefs : {}) as Record<string, { label?: string; content?: string }>;
    return Object.keys(fromTrace).length >= Object.keys(fromLive).length ? fromTrace : fromLive;
  }, [orchTrace, liveStage]);

  const debateTranscript: LiveDebateTurn[] = useMemo(() => {
    const fromTrace = Array.isArray(orchTrace?.debate_transcript) ? (orchTrace.debate_transcript as LiveDebateTurn[]) : [];
    const fromLive = Array.isArray(liveStage?.debate_transcript) ? liveStage.debate_transcript : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [orchTrace, liveStage]);

  const discoveredPicks = useMemo(() => {
    const raw = orchTrace?.discovered_picks;
    return Array.isArray(raw)
      ? (raw as Array<{
          symbol: string;
          name?: string;
          role_in_chain?: string;
          metric?: string;
          thesis?: string;
          catalyst?: string;
          risk?: string;
          horizon?: string;
        }>)
      : [];
  }, [orchTrace]);

  const fundKpis = useMemo(() => extractFundKpis(toolCalls), [toolCalls]);

  interface StructuredTradePlan {
    bias?: string;
    current_price?: number;
    entry_zone?: string;
    stop_loss?: string;
    stop_loss_num?: number;
    entry_low_num?: number;
    entry_high_num?: number;
    take_profit_1?: string;
    take_profit_1_num?: number;
    take_profit_2?: string;
    take_profit_2_num?: number;
    risk_reward?: string;
    position_pct?: string;
    timeframe_label?: string;
    invalidation_rule?: string;
  }
  interface StructuredScenario {
    type?: string;
    label?: string;
    probability_pct?: number;
    trigger?: string;
    target_range?: string;
    action?: string;
  }
  interface StructuredBullet {
    title?: string;
    detail?: string;
  }
  interface StructuredEarningsForecast {
    next_quarter_label?: string;
    beat_miss_bias?: string;
    revenue_outlook?: string;
    margin_outlook?: string;
    profit_outlook?: string;
    key_leading_indicators?: string[];
    watch_triggers?: string;
  }
  interface StructuredMomentumDiagnosis {
    move_root_cause?: string;
    manipulation_verdict?: string;
    lifecycle_phase?: string;
    catalyst_half_life?: string;
    rally_runway?: string;
    selloff_stabilization?: string;
  }
  const structuredReport = useMemo(() => {
    const raw = orchTrace?.structured_report;
    if (!raw || typeof raw !== "object") return null;
    return raw as {
      verdict_headline?: string;
      asset_overview?: string;
      trade_plan?: StructuredTradePlan;
      scenarios?: StructuredScenario[];
      key_bullets?: StructuredBullet[];
      earnings_forecast?: StructuredEarningsForecast;
      momentum_diagnosis?: StructuredMomentumDiagnosis;
    };
  }, [orchTrace]);

  const metricsPanel = useMemo(() => {
    const raw = orchTrace?.market_metrics_panel ?? (liveStage as Record<string, unknown> | null)?.market_metrics_panel;
    if (!raw || typeof raw !== "object") return null;
    return raw as {
      perp?: { mark_price?: number; funding_rate_pct?: number; basis_bps?: number; open_interest_usd?: number };
      dex?: {
        token_name?: string;
        chain_id?: string;
        dex_id?: string;
        price_usd?: number;
        liquidity_usd?: number;
        volume_24h_usd?: number;
        fdv_usd?: number;
        buys_24h?: number;
        sells_24h?: number;
        change_24h_pct?: number;
      };
      equity?: {
        name?: string;
        industry?: string;
        pe_ttm?: number;
        pe_dynamic?: number;
        pb?: number;
        roe_pct?: number;
        market_cap_yi?: number;
        net_profit_yoy_pct?: number;
        turnover_rate_pct?: number;
      };
      financials?: {
        ytd_reports?: Array<{
          report_name?: string;
          revenue_yi?: number | null;
          rev_yoy_pct?: number | null;
          net_profit_yi?: number | null;
          np_yoy_pct?: number | null;
          dedu_profit_yi?: number | null;
          dedu_yoy_pct?: number | null;
          gross_margin_pct?: number | null;
          net_margin_pct?: number | null;
          roe_pct?: number | null;
          ocf_per_share?: number | null;
          debt_ratio_pct?: number | null;
        }>;
        quarters?: Array<{
          period?: string;
          revenue_yi?: number | null;
          rev_yoy_pct?: number | null;
          rev_qoq_pct?: number | null;
          net_profit_yi?: number | null;
          np_yoy_pct?: number | null;
          gross_margin_pct?: number | null;
          ocf_per_share?: number | null;
        }>;
        segments?: Array<{
          group?: string;
          name?: string;
          revenue_yi?: number | null;
          revenue_share_pct?: number | null;
          gross_margin_pct?: number | null;
          period?: string;
        }>;
      };
      consensus?: {
        avg_eps_this_year?: number;
        avg_eps_next_year?: number;
        implied_eps_growth_pct?: number;
        avg_pe_this_year?: number;
        avg_pe_next_year?: number;
        ratings?: Record<string, number>;
        reports?: Array<{ title?: string; broker?: string; date?: string; rating?: string }>;
      };
      official_site?: { org_name?: string; url?: string; has_excerpt?: boolean };
      web_investigation?: {
        engine?: string;
        queries?: string[];
        findings_count?: number;
        top_findings?: Array<{ query?: string; title?: string; source?: string; published?: string }>;
      };
      radar?: {
        risk_score?: number;
        live_stage?: string;
        stage_label?: string;
        drivers?: string[];
        kline_patterns?: {
          historical_pump_bars_90d?: number;
          historical_pump_and_dump_cycles_90d?: number;
          upper_wick_distribution_bars_10d?: number;
          drawdown_from_20d_high_pct?: number;
          stabilization_status?: string;
        };
      };
      factors?: { hurst?: number; z_score?: number; momentum_20?: number; rsv20?: number };
      profile?: { name?: string; categories?: string[]; circulating_ratio_pct?: number; market_cap_usd?: number; description?: string };
      price_tech?: { last_close?: number; daily_change_pct?: number; rsi14?: number; ann_vol_pct?: number; max_dd_pct?: number; var_95_pct?: number; vol_ratio?: number };
    };
  }, [orchTrace, liveStage]);

  const fmtCompactUsd = (val?: number | null) => {
    if (!val || !Number.isFinite(val) || val <= 0) return "—";
    if (val >= 1e9) return `$${(val / 1e9).toFixed(2)}B`;
    if (val >= 1e6) return `$${(val / 1e6).toFixed(2)}M`;
    if (val >= 1e3) return `$${(val / 1e3).toFixed(1)}K`;
    return `$${val.toFixed(0)}`;
  };

  const resolvedSymbol = focusedRun?.symbol || "RESEARCH";
  const isMacroOrBoard =
    resolvedSymbol === "MACRO" ||
    resolvedSymbol.startsWith("SECTOR:") ||
    resolvedSymbol.startsWith("BOARD:") ||
    resolvedSymbol.startsWith("INDUSTRY:");

  const resolvedMarketId: MarketScopeId =
    focusedRun?.asset_type && focusedRun.asset_type in MARKET_METAS
      ? (focusedRun.asset_type as MarketScopeId)
      : inferMarketFromSymbol(resolvedSymbol);
  const marketMeta = MARKET_METAS[resolvedMarketId] ?? MARKET_METAS.all;

  const displayPrompt =
    (typeof focusedRun?.runtime_config?.user_prompt === "string" && focusedRun.runtime_config.user_prompt) ||
    activePrompt ||
    `${resolvedSymbol} 深度投研分析`;

  const displayModel =
    (typeof focusedRun?.runtime_config?.llm_model === "string" && focusedRun.runtime_config.llm_model) ||
    (typeof focusedRun?.runtime_config?.llm_provider === "string" && focusedRun.runtime_config.llm_provider) ||
    activeModel ||
    "LLM";

  const marketProfileLabel =
    liveStage?.market_profile ||
    (typeof orchTrace?.market_profile === "string" ? orchTrace.market_profile : "") ||
    marketMeta.shortLabel;

  const appliedSkills: string[] = useMemo(() => {
    const fromTrace = Array.isArray(orchTrace?.skills_applied) ? (orchTrace.skills_applied as string[]) : [];
    const fromLive = Array.isArray(liveStage?.skills_applied) ? liveStage.skills_applied : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [orchTrace, liveStage]);

  const displayTimeframe =
    (typeof focusedRun?.runtime_config?.timeframe === "string" && focusedRun.runtime_config.timeframe) || "1d";

  const modeBadge = useMemo(() => {
    const cfg = focusedRun?.runtime_config as Record<string, unknown> | undefined;
    const mode = String(cfg?.research_mode || orchTrace?.research_mode || "");
    const phil = String(cfg?.investment_philosophy || orchTrace?.investment_philosophy || "");
    const horizon = String(cfg?.research_horizon || orchTrace?.research_horizon || "");
    if (mode === "philosophy") return phil ? `投资理念 · ${phil}` : "投资理念大师研判";
    if (mode === "industry_discovery") return "产业前景挖潜力股";
    if (mode === "board_screening") return "热门榜单短期掘金";
    if (horizon === "long") return "中长线配置";
    if (horizon === "short") return "短期波段";
    return "标的深度研判";
  }, [focusedRun, orchTrace]);

  const opinions = useMemo(() => Object.entries(report?.agent_opinions ?? {}), [report]);
  useEffect(() => {
    if (opinions.length > 0 && !opinions.some(([k]) => k === selectedAnalystKey)) {
      setSelectedAnalystKey(opinions[0][0]);
    }
  }, [opinions, selectedAnalystKey]);

  const bullOp = opinions.find(([k, v]) => k.includes("bull") || String(v.stance).toLowerCase().includes("bull"));
  const bearOp = opinions.find(([k, v]) => k.includes("bear") || String(v.stance).toLowerCase().includes("bear"));
  const bullScore = bullOp ? Math.round((bullOp[1].confidence ?? 0.5) * 100) : 50;
  const bearScore = bearOp ? Math.round((bearOp[1].confidence ?? 0.5) * 100) : 50;
  const bullSharePct = Math.round((bullScore / Math.max(1, bullScore + bearScore)) * 100);

  const ratingKey = (report?.rating || focusedRun?.rating || "hold").toLowerCase();
  const ratingMeta = RATING_LABEL[ratingKey] ?? { zh: report?.rating || "观望持有", tone: "warn" as const };
  const riskMeta = RISK_LABEL[(report?.risk_level || "medium").toLowerCase()] ?? RISK_LABEL.medium;
  const confPct = Math.round(((report?.confidence ?? focusedRun?.confidence) ?? 0) * 100);
  const uncertPct = Math.round((report?.uncertainty ?? 0.5) * 100);

  const totalTokens = typeof orchTrace?.total_tokens === "number" ? orchTrace.total_tokens : null;
  const totalLatencyMs = typeof orchTrace?.total_latency_ms === "number" ? orchTrace.total_latency_ms : null;
  const primaryCandidate = (candidates ?? [])[0] ?? null;

  const handleCiteClick = (eid: string) => {
    setThinkingOpen(true);
    setThinkingTab("evidence");
    setHighlightedEid(eid);
  };

  const handleOpenDraftModal = (candidateId: string) => {
    setConfirmedStrategyId(null);
    setShowDraftJson(false);
    generateDraft.mutate(
      { candidateId },
      {
        onSuccess: (res) => setDraft(res),
        onError: (e) => notify("生成策略草案失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const activeStageNum = mapBackendStageToStep(liveStage?.stage, focusedRun?.status);
  const liveStages = [
    { num: 1, label: "并发采集实盘工具与行情", detail: toolCalls.length > 0 ? `已入账 ${toolCalls.length} 条真实证据` : "拉取 K 线、估值、公告、快讯与雷达" },
    { num: 2, label: "多席专精分析师并行研判", detail: Object.keys(specialistBriefs).length > 0 ? `${Object.keys(specialistBriefs).length} 席简报已产出` : "基于 [E#] 证据撰写独立分析" },
    { num: 3, label: "Bull vs Bear 对抗交锋", detail: liveStage?.stage === "debate_bull" ? "多头研究员立论中" : liveStage?.stage === "debate_bear" ? "空头质证官反驳与事前验尸中" : debateTranscript.length > 0 ? `已完成 ${debateTranscript.length} 轮交锋` : "等待前序简报" },
    { num: 4, label: "CIO 终裁与结构化合成", detail: activeStageNum === 4 ? "正在生成最终研报与候选清单" : "等待多空收敛" },
  ];

  if (!focusedRun) return null;

  const activeOpinionEntry = opinions.find(([k]) => k === selectedAnalystKey) ?? opinions[0];
  const isFusedGraphStage = viewMode === "graph" || isRunWorking;

  return (
    <div
      className={cn(
        "mx-auto w-full space-y-6 pb-8 transition-[max-width] duration-200",
        isFusedGraphStage ? "max-w-[1260px]" : "max-w-[880px]"
      )}
    >
      {/* 1. Minimal Sticky-Feel Thread Top Bar (Flat, zero box clutter) */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {!isMacroOrBoard && <SymbolIcon symbol={resolvedSymbol} size={22} />}
          <span className="font-mono text-[13px] font-semibold text-text">
            {resolvedSymbol}
          </span>
          <span className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
            {marketProfileLabel}
          </span>
          <span className="text-[12.5px] font-medium text-accent-text">{modeBadge}</span>
          <span className="hidden text-text-3 sm:inline">·</span>
          <span className="hidden font-mono text-[11.5px] text-text-3 sm:inline">
            #{focusedRun.id} · {displayModel}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {isRunWorking && onCancelRun && (
            <button
              type="button"
              disabled={cancelling}
              onClick={() => onCancelRun(focusedRun.id)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-bear/50 bg-bear-soft/75 px-3 py-1.5 text-[12px] font-semibold text-bear transition hover:bg-bear hover:text-on-bear disabled:opacity-50"
            >
              <Square className="size-3 fill-current" />
              <span>{cancelling ? "正在终止…" : "终止推演"}</span>
            </button>
          )}

          {/* Clean View Switcher: Report vs Fused Graph & Thinking Studio */}
          {!isRunWorking && (
            <div className="inline-flex items-center rounded-lg border border-border bg-surface p-0.5 text-[12px]">
              <button
                type="button"
                onClick={() => setViewMode("report")}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium transition",
                  viewMode === "report"
                    ? "bg-card text-text shadow-sm"
                    : "text-text-2 hover:text-text"
                )}
              >
                研报正文
              </button>
              <button
                type="button"
                onClick={() => setViewMode("graph")}
                className={cn(
                  "inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition",
                  viewMode === "graph"
                    ? "bg-card text-text shadow-sm"
                    : "text-text-2 hover:text-text"
                )}
              >
                <Network className="size-3.5" />
                推演图谱与过程
              </button>
            </div>
          )}

          {focusedRun.status === "completed" && report && !isRunWorking && (
            <>
              <button
                type="button"
                disabled={saveToRag.isPending}
                onClick={() => {
                  if (savedRagRunIds[focusedRun.id]) {
                    onOpenRag?.();
                    return;
                  }
                  saveToRag.mutate(focusedRun.id, {
                    onSuccess: (res) => {
                      setSavedRagRunIds((prev) => ({ ...prev, [focusedRun.id]: true }));
                      notify(
                        "已归档到知识库（支持 HTML / Markdown 预览）",
                        `${res.filename}（${res.chunks_created} 个片段）`,
                        "bull"
                      );
                    },
                    onError: (e) => notify("入库失败", e instanceof Error ? e.message : "请重试", "bear"),
                  });
                }}
                className={cn(
                  "inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-medium transition",
                  savedRagRunIds[focusedRun.id]
                    ? "border-bull/40 bg-bull-soft/40 text-bull"
                    : "border-border bg-transparent text-text-2 hover:border-border-hover hover:text-text"
                )}
                title="将研报存入私有知识库（支持 HTML 研报样式与 Markdown 预览）"
              >
                {savedRagRunIds[focusedRun.id] ? <Check className="size-3.5" /> : <BookPlus className="size-3.5" />}
                <span className="hidden sm:inline">{savedRagRunIds[focusedRun.id] ? "已存库" : "存知识库"}</span>
              </button>

              <div className="relative">
                <button
                  type="button"
                  onClick={() => setExportMenuOpen((v) => !v)}
                  className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-[12px] font-medium text-text-2 transition hover:border-border-hover hover:text-text"
                  title="导出为 HTML（同页样式）或 Markdown"
                >
                  <Download className="size-3.5" />
                  <span className="hidden sm:inline">导出</span>
                </button>
                {exportMenuOpen && (
                  <div className="absolute right-0 top-full z-40 mt-1.5 w-44 rounded-xl border border-border-hover bg-popover p-1.5 shadow-modal">
                    <button
                      type="button"
                      onClick={() => void handleExportReport("html")}
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[12px] text-text transition hover:bg-surface"
                    >
                      <span>导出 HTML 研报</span>
                      <span className="font-mono text-[10px] text-accent-text">.html</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleExportReport("md")}
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[12px] text-text transition hover:bg-surface"
                    >
                      <span>导出 Markdown</span>
                      <span className="font-mono text-[10px] text-text-3">.md</span>
                    </button>
                  </div>
                )}
              </div>

              <button
                type="button"
                disabled={generateDraft.isPending}
                onClick={() => {
                  if (primaryCandidate) handleOpenDraftModal(primaryCandidate.id);
                  else navigate(`/factory?keyword=${encodeURIComponent(isMacroOrBoard ? "SPY" : report.symbol)}`);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-[12px] font-medium text-text-2 transition hover:border-accent/50 hover:text-accent-text"
                title="转为可执行策略草案去回测"
              >
                <Code2 className="size-3.5" />
                <span className="hidden sm:inline">转策略</span>
              </button>
            </>
          )}

          {!isRunWorking && (
            <button
              type="button"
              onClick={() => onRefillPrompt(displayPrompt)}
              className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-1.5 text-[12px] text-text-2 transition hover:border-border-hover hover:text-text"
              title="重新发起此研究"
            >
              <RotateCcw className="size-3.5" />
            </button>
          )}

          {onDeleteRun && !isRunWorking && (
            confirmDelete ? (
              <div className="inline-flex items-center gap-1 rounded-lg border border-bear/45 bg-bear-soft px-2 py-1 text-[11.5px]">
                <button
                  type="button"
                  onClick={() => {
                    onDeleteRun(focusedRun.id);
                    setConfirmDelete(false);
                  }}
                  className="font-semibold text-bear hover:underline"
                >
                  确认删除
                </button>
                <button type="button" onClick={() => setConfirmDelete(false)} className="text-text-2">
                  取消
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                className="inline-flex items-center rounded-lg border border-border p-1.5 text-text-3 transition hover:border-bear/40 hover:text-bear"
                title="删除此研究"
              >
                <Trash2 className="size-3.5" />
              </button>
            )
          )}
        </div>
      </header>

      {/* 2. Research Query Title (Editorial H1) */}
      <h1 className="font-display text-[24px] font-bold leading-snug tracking-[-0.02em] text-text sm:text-[26px]">
        {displayPrompt}
      </h1>

      {/* 3. Main View Switch: Single-Canvas Live Reasoning Studio vs Institutional Desk Research Report */}
      <AnimatePresence mode="wait">
        {isFusedGraphStage ? (
          <motion.div
            key="graph"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16 }}
          >
            <AIReasoningTheater
              runs={runs}
              activeRunId={focusedRun.id}
              busy={busy}
              effort={effort}
              debateRounds={debateRounds}
              riskRounds={riskRounds}
              analysts={analysts}
              activePrompt={displayPrompt}
              activeModel={displayModel}
              elapsedSec={elapsedSec}
              embedded
              onRefillPrompt={onRefillPrompt}
              onTriggerRun={onTriggerRun}
              onExpandRun={() => setViewMode("report")}
            />
          </motion.div>
        ) : (
          <motion.div
            key="report"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16 }}
            className="space-y-8"
          >
            {/* A. Real-Time Thinking Chain (Expanded while running, sleek 1-line disclosure when done) */}
            {isRunWorking ? (
              <section className="space-y-5 rounded-xl border border-border bg-surface/40 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 text-[13.5px] font-semibold text-text">
                    <Loader2 className="size-4 animate-spin text-accent-text" />
                    <span>{liveStage?.detail || "多智能体正在并发采集实盘数据与交叉研判…"}</span>
                  </div>
                  <span className="tnum font-mono text-[12px] text-text-2">
                    {elapsedSec.toFixed(1)}s
                  </span>
                </div>

                {/* Clean Vertical Stepper — 100% real backend live_stage */}
                <ol className="space-y-3 border-l border-border pl-4">
                  {liveStages.map((st) => {
                    const done = st.num < activeStageNum;
                    const current = st.num === activeStageNum;
                    return (
                      <li key={st.num} className="relative">
                        <span
                          className={cn(
                            "absolute -left-[21px] top-1 size-2.5 rounded-full border-2 border-bg",
                            done ? "bg-bull" : current ? "animate-pulse bg-accent" : "bg-border-hover"
                          )}
                        />
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <span
                            className={cn(
                              "text-[13.5px] font-medium",
                              done ? "text-text" : current ? "text-accent-text" : "text-text-3"
                            )}
                          >
                            {st.label}
                          </span>
                          <span className="font-mono text-[11.5px] text-text-3">{st.detail}</span>
                        </div>
                      </li>
                    );
                  })}
                </ol>

                {/* Live Arrived Real Evidence Lines */}
                {toolCalls.length > 0 && (
                  <div className="space-y-1.5 border-t border-border pt-3.5">
                    <div className="flex items-center gap-1.5 text-[12px] font-medium text-text-2">
                      <Database className="size-3.5 text-bull" />
                      <span>已实时入账的实盘工具证据（{toolCalls.length}）</span>
                    </div>
                    <div className="space-y-1">
                      {toolCalls.map((tc) => (
                        <div key={`${tc.evidence_id}-${tc.tool}`} className="flex items-baseline gap-2 text-[12px] text-text-2">
                          <span className="shrink-0 font-mono text-[11px] font-semibold text-bull">
                            [{tc.evidence_id}]
                          </span>
                          <span className="min-w-0 flex-1 truncate">{tc.summary}</span>
                          <span className="shrink-0 font-mono text-[10.5px] text-text-3">{tc.latency_ms}ms</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Live Arrived Debate Preview */}
                {debateTranscript.length > 0 && (
                  <div className="space-y-2 border-t border-border pt-3.5">
                    {debateTranscript.map((turn, idx) => (
                      <div key={idx} className="text-[12.5px] leading-relaxed text-text-2">
                        <span className={cn("mr-2 font-semibold", turn.speaker === "bull" ? "text-bull" : "text-bear")}>
                          {turn.label}：
                        </span>
                        <span className="line-clamp-2">{turn.content}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            ) : (
              /* Completed / Failed Collapsible Thinking Chain Bar */
              <section className="rounded-xl border border-border bg-surface/35">
                <button
                  type="button"
                  onClick={() => setThinkingOpen((v) => !v)}
                  className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-surface/60"
                >
                  <div className="flex flex-wrap items-center gap-2 text-[13px]">
                    {focusedRun.status === "failed" ? (
                      <ShieldAlert className="size-4 text-bear" />
                    ) : (
                      <CheckCircle2 className="size-4 text-bull" />
                    )}
                    <span className="font-medium text-text">
                      {focusedRun.status === "failed" ? "推演执行中断 · 查看过程与报错" : "已深度思考与实盘取证"}
                    </span>
                    <span className="font-mono text-[11.5px] text-text-3">
                      {toolCalls.length} 次实盘工具 · {Object.keys(specialistBriefs).length} 席专家 · {debateTranscript.length} 轮交锋
                      {totalLatencyMs ? ` · ${(totalLatencyMs / 1000).toFixed(1)}s` : ""}
                      {totalTokens ? ` · ${(totalTokens / 1000).toFixed(1)}k tok` : ""}
                    </span>
                  </div>
                  <ChevronDown
                    className={cn(
                      "size-4 shrink-0 text-text-3 transition-transform duration-200",
                      thinkingOpen && "rotate-180"
                    )}
                  />
                </button>

                <AnimatePresence initial={false}>
                  {thinkingOpen && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: "auto" }}
                      exit={{ opacity: 0, height: 0 }}
                      transition={{ duration: 0.18 }}
                      className="overflow-hidden border-t border-border"
                    >
                      <div className="space-y-4 p-4">
                        <div className="flex items-center gap-4 border-b border-border pb-2 text-[12.5px]">
                          {[
                            { id: "evidence" as const, label: `实盘工具账本 (${toolCalls.length})` },
                            { id: "briefs" as const, label: `专家原始简报 (${Object.keys(specialistBriefs).length})` },
                            { id: "debate" as const, label: `多空对抗原话 (${debateTranscript.length})` },
                          ].map((t) => (
                            <button
                              key={t.id}
                              type="button"
                              onClick={() => setThinkingTab(t.id)}
                              className={cn(
                                "pb-1 font-medium transition",
                                thinkingTab === t.id
                                  ? "border-b-2 border-accent text-text"
                                  : "text-text-3 hover:text-text-2"
                              )}
                            >
                              {t.label}
                            </button>
                          ))}
                        </div>

                        {thinkingTab === "evidence" && (
                          <div className="divide-y divide-border/60">
                            {toolCalls.length === 0 ? (
                              <p className="py-2 text-[12.5px] text-text-3">暂无工具账本记录</p>
                            ) : (
                              toolCalls.map((tc) => (
                                <div
                                  key={`${tc.evidence_id}-${tc.tool}`}
                                  className={cn(
                                    "flex items-start gap-3 py-2.5 text-[12.5px] transition",
                                    highlightedEid === tc.evidence_id && "rounded-lg bg-accent-soft/40 px-2"
                                  )}
                                >
                                  <span className="shrink-0 font-mono text-[11.5px] font-bold text-accent-text">
                                    [{tc.evidence_id}]
                                  </span>
                                  <div className="min-w-0 flex-1 space-y-0.5">
                                    <div className="flex items-center gap-2 font-mono text-[11px] text-text-3">
                                      <span>{tc.tool}</span>
                                      <span>·</span>
                                      <span>{tc.latency_ms}ms</span>
                                    </div>
                                    <p className="leading-relaxed text-text-2">{tc.summary}</p>
                                  </div>
                                </div>
                              ))
                            )}
                          </div>
                        )}

                        {thinkingTab === "briefs" && (
                          <div className="space-y-4">
                            {Object.entries(specialistBriefs).map(([key, info]) => (
                              <div key={key} className="space-y-1">
                                <div className="text-[12.5px] font-semibold text-text">{info?.label || key}</div>
                                <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-text-2">
                                  {info?.content || ""}
                                </p>
                              </div>
                            ))}
                          </div>
                        )}

                        {thinkingTab === "debate" && (
                          <div className="space-y-4">
                            {debateTranscript.map((turn, idx) => (
                              <div key={idx} className="space-y-1">
                                <div className="flex items-center gap-2 text-[12.5px] font-semibold">
                                  <span className={turn.speaker === "bull" ? "text-bull" : "text-bear"}>
                                    第 {turn.round} 轮 · {turn.label}
                                  </span>
                                </div>
                                <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-text-2">
                                  {turn.content}
                                </p>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </section>
            )}

            {/* B. Cancelled / Error State (Strict: Zero Fake Report) */}
            {!isRunWorking && focusedRun.status === "cancelled" ? (
              <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface/50 p-5">
                <div className="space-y-1">
                  <div className="text-[14px] font-semibold text-text">本次推演已由你手动终止</div>
                  <p className="text-[12.5px] text-text-2">
                    后台任务已停止，你可以将原问题填回输入框修改后重新发起。
                  </p>
                </div>
                <VoltButton size="sm" variant="primary" onClick={() => onRefillPrompt(displayPrompt)}>
                  <RotateCcw className="size-3.5" /> 修改并重新发起
                </VoltButton>
              </section>
            ) : !isRunWorking && (focusedRun.status === "failed" || (!report && !reportLoading)) && (
              <section className="space-y-3 rounded-xl border border-bear/35 bg-bear-soft/20 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-[14.5px] font-semibold text-text">
                    <ShieldAlert className="size-4 text-bear" />
                    <span>上游大模型推演失败（已拒绝生成假报告）</span>
                  </div>
                  <Link
                    to="/settings?tab=connections&group=model"
                    className="inline-flex items-center gap-1 text-[12.5px] font-medium text-accent-text hover:underline"
                  >
                    检查模型与线路配置 <ArrowRight className="size-3.5" />
                  </Link>
                </div>
                {(focusedRun.error_message || (typeof orchTrace?.llm_error === "string" && orchTrace.llm_error)) && (
                  <p className="break-all font-mono text-[12px] text-bear">
                    {focusedRun.error_message || String(orchTrace?.llm_error)}
                  </p>
                )}
              </section>
            )}

            {!isRunWorking && reportLoading && (
              <div className="flex items-center gap-2 py-12 text-[13px] text-text-3">
                <Loader2 className="size-4 animate-spin text-accent-text" />
                <span>正在加载结构化研报…</span>
              </div>
            )}

            {/* C. V4 Institutional Desk Research Report Body */}
            {!isRunWorking && report && (
              <article className="space-y-7">
                {/* C1. Editorial Hero Verdict + Asset Overview Card */}
                <section className="space-y-4">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[13px] font-bold",
                        ratingMeta.tone === "bull"
                          ? "bg-bull-soft text-bull"
                          : ratingMeta.tone === "bear"
                          ? "bg-bear-soft text-bear"
                          : "bg-accent-soft text-accent-text"
                      )}
                    >
                      {ratingMeta.tone === "bull" ? (
                        <TrendingUp className="size-3.5" />
                      ) : ratingMeta.tone === "bear" ? (
                        <TrendingDown className="size-3.5" />
                      ) : (
                        <Scale className="size-3.5" />
                      )}
                      {ratingMeta.zh} · {report.rating}
                    </span>
                    <span className={cn("text-[12.5px] font-medium", riskMeta.cls)}>{riskMeta.zh}</span>
                    {metricsPanel?.radar?.risk_score != null && (
                      <span
                        className={cn(
                          "rounded-md border px-2 py-0.5 font-mono text-[11px] font-semibold",
                          metricsPanel.radar.risk_score >= 65
                            ? "border-bear/35 bg-bear-soft/30 text-bear"
                            : metricsPanel.radar.risk_score >= 45
                            ? "border-warn/35 bg-warn/10 text-warn"
                            : "border-bull/35 bg-bull-soft/30 text-bull"
                        )}
                      >
                        识庄风险 {metricsPanel.radar.risk_score}/100 · {metricsPanel.radar.stage_label || "实时评估"}
                      </span>
                    )}
                    <span className="text-[12px] text-text-3">
                      {marketProfileLabel}（{marketMeta.settlement}）
                    </span>
                  </div>

                  {/* Buy-Side Desk Editorial Headline */}
                  {structuredReport?.verdict_headline && (
                    <h2 className="font-display text-[20px] font-bold leading-snug tracking-[-0.015em] text-text sm:text-[22px]">
                      {structuredReport.verdict_headline}
                    </h2>
                  )}

                  {/* Asset / Project Identity Card (What it is + Why it moved) */}
                  {structuredReport?.asset_overview && (
                    <div className="rounded-xl border border-accent/25 bg-accent-soft/20 px-4 py-3 text-[13.5px] leading-[1.7] text-text">
                      <span className="mr-2 rounded bg-accent-soft px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-accent-text">
                        标的速览
                      </span>
                      <CitedText text={structuredReport.asset_overview} onCiteClick={handleCiteClick} />
                    </div>
                  )}

                  <p className="max-w-[74ch] text-[14.5px] leading-[1.8] text-text-2">
                    <CitedText text={report.summary} onCiteClick={handleCiteClick} />
                  </p>

                  {/* Single Clean Horizontal KPI Strip */}
                  <div className="grid grid-cols-2 gap-x-6 gap-y-3 border-y border-border py-4 sm:grid-cols-4 lg:grid-cols-6">
                    <div>
                      <div className="text-[11.5px] text-text-3">研究置信度</div>
                      <div className="tnum mt-0.5 font-mono text-[17px] font-bold text-bull">{confPct}%</div>
                    </div>
                    <div>
                      <div className="text-[11.5px] text-text-3">不确定性</div>
                      <div className="tnum mt-0.5 font-mono text-[17px] font-bold text-text">{uncertPct}%</div>
                    </div>
                    {snapshot && snapshot.last_close > 0 && (
                      <>
                        <div>
                          <div className="text-[11.5px] text-text-3">最新价</div>
                          <div className="tnum mt-0.5 font-mono text-[17px] font-bold text-text">
                            {snapshot.last_close}
                          </div>
                        </div>
                        <div>
                          <div className="text-[11.5px] text-text-3">窗口涨跌 ({snapshot.bars}根)</div>
                          <div
                            className={cn(
                              "tnum mt-0.5 font-mono text-[17px] font-bold",
                              snapshot.change_pct >= 0 ? "text-bull" : "text-bear"
                            )}
                          >
                            {snapshot.change_pct >= 0 ? "+" : ""}
                            {snapshot.change_pct}%
                          </div>
                        </div>
                      </>
                    )}
                    {metricsPanel?.perp?.funding_rate_pct != null && (
                      <div>
                        <div className="text-[11.5px] text-text-3">永续资金费率</div>
                        <div
                          className={cn(
                            "tnum mt-0.5 font-mono text-[17px] font-bold",
                            Math.abs(metricsPanel.perp.funding_rate_pct) >= 0.05 ? "text-bear" : "text-text"
                          )}
                        >
                          {metricsPanel.perp.funding_rate_pct >= 0 ? "+" : ""}
                          {metricsPanel.perp.funding_rate_pct}%
                        </div>
                      </div>
                    )}
                    {metricsPanel?.perp?.open_interest_usd != null && (
                      <div>
                        <div className="text-[11.5px] text-text-3">永续持仓 OI</div>
                        <div className="tnum mt-0.5 font-mono text-[17px] font-bold text-text">
                          {fmtCompactUsd(metricsPanel.perp.open_interest_usd)}
                        </div>
                      </div>
                    )}
                    {!metricsPanel?.perp &&
                      fundKpis.slice(0, snapshot && snapshot.last_close > 0 ? 2 : 4).map((k) => (
                        <div key={k.label}>
                          <div className="text-[11.5px] text-text-3">{k.label}</div>
                          <div className="tnum mt-0.5 font-mono text-[17px] font-bold text-text">{k.value}</div>
                        </div>
                      ))}
                  </div>
                </section>

                {/* C1.4A Track A: Next-Quarter Earnings Forecast Card (Fundamental / Industry / Philosophy) */}
                {structuredReport?.earnings_forecast && (
                  <section className="space-y-4 rounded-xl border border-accent/30 bg-gradient-to-br from-accent-soft/20 via-card to-card p-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="font-display text-[16.5px] font-bold text-text">
                          下一季度财报前瞻与业绩推演
                        </h2>
                        {structuredReport.earnings_forecast.next_quarter_label && (
                          <span className="rounded-md bg-surface px-2 py-0.5 font-mono text-[11px] font-semibold text-text-2">
                            {structuredReport.earnings_forecast.next_quarter_label}
                          </span>
                        )}
                      </div>
                      {structuredReport.earnings_forecast.beat_miss_bias && (
                        <span
                          className={cn(
                            "rounded-full px-2.5 py-0.5 font-mono text-[11.5px] font-bold",
                            structuredReport.earnings_forecast.beat_miss_bias.includes("超预期")
                              ? "bg-bull-soft text-bull"
                              : structuredReport.earnings_forecast.beat_miss_bias.includes("低于")
                              ? "bg-bear-soft text-bear"
                              : "bg-accent-soft text-accent-text"
                          )}
                        >
                          {structuredReport.earnings_forecast.beat_miss_bias}
                        </span>
                      )}
                    </div>

                    <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                      {structuredReport.earnings_forecast.revenue_outlook && (
                        <div className="rounded-lg border border-border/80 bg-surface/50 p-3.5">
                          <div className="text-[11px] font-semibold text-accent-text">下季营收推演</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.earnings_forecast.revenue_outlook} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                      {structuredReport.earnings_forecast.margin_outlook && (
                        <div className="rounded-lg border border-border/80 bg-surface/50 p-3.5">
                          <div className="text-[11px] font-semibold text-accent-text">毛利率与成本趋势</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.earnings_forecast.margin_outlook} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                      {structuredReport.earnings_forecast.profit_outlook && (
                        <div className="rounded-lg border border-border/80 bg-surface/50 p-3.5">
                          <div className="text-[11px] font-semibold text-accent-text">归母净利与盈利质量</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.earnings_forecast.profit_outlook} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                    </div>

                    {(structuredReport.earnings_forecast.key_leading_indicators?.length ?? 0) > 0 && (
                      <div className="space-y-1.5">
                        <div className="text-[11px] font-semibold text-text-3">全网先行指标（官网 / 订单 / 建厂 / 渠道）</div>
                        <div className="flex flex-wrap gap-2">
                          {structuredReport.earnings_forecast.key_leading_indicators!.map((ind, i) => (
                            <span
                              key={i}
                              className="rounded-lg border border-border bg-card px-2.5 py-1 text-[12px] text-text-2"
                            >
                              <CitedText text={ind} onCiteClick={handleCiteClick} />
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {structuredReport.earnings_forecast.watch_triggers && (
                      <div className="border-t border-border/70 pt-2.5 text-[12px] text-text-2">
                        <span className="font-semibold text-text">下季财报披露前高频跟踪点：</span>
                        <CitedText text={structuredReport.earnings_forecast.watch_triggers} onCiteClick={handleCiteClick} />
                      </div>
                    )}
                  </section>
                )}

                {/* C1.4B Track B: Move Root-Cause, Manipulation Audit, Rally Runway & Stabilization Card */}
                {structuredReport?.momentum_diagnosis && (
                  <section className="space-y-4 rounded-xl border border-border bg-card p-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="font-display text-[16.5px] font-bold text-text">
                          涨跌根因溯源 · K线识庄 · 续航与止跌判定
                        </h2>
                        {structuredReport.momentum_diagnosis.lifecycle_phase && (
                          <span className="rounded-md bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                            当前阶段：{structuredReport.momentum_diagnosis.lifecycle_phase}
                          </span>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                        {structuredReport.momentum_diagnosis.catalyst_half_life && (
                          <span className="rounded border border-border bg-surface px-2 py-0.5 text-text-2">
                            催化半衰期：{structuredReport.momentum_diagnosis.catalyst_half_life}
                          </span>
                        )}
                        {metricsPanel?.radar?.kline_patterns?.historical_pump_bars_90d != null && (
                          <span className="rounded border border-warn/30 bg-warn/10 px-2 py-0.5 text-warn">
                            近90期拉砸前科 {metricsPanel.radar.kline_patterns.historical_pump_and_dump_cycles_90d ?? 0}/
                            {metricsPanel.radar.kline_patterns.historical_pump_bars_90d} 次
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      {structuredReport.momentum_diagnosis.move_root_cause && (
                        <div className="rounded-lg border border-border/80 bg-surface/45 p-3.5">
                          <div className="text-[11px] font-semibold text-accent-text">推动大幅涨跌的真实根因</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.momentum_diagnosis.move_root_cause} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                      {structuredReport.momentum_diagnosis.manipulation_verdict && (
                        <div className="rounded-lg border border-warn/30 bg-warn/5 p-3.5">
                          <div className="text-[11px] font-semibold text-warn">历史 K 线识庄与操纵审计</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.momentum_diagnosis.manipulation_verdict} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                      {structuredReport.momentum_diagnosis.rally_runway && (
                        <div className="rounded-lg border border-bull/30 bg-bull-soft/10 p-3.5">
                          <div className="text-[11px] font-semibold text-bull">还能推动上涨多久（续航评估）</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.momentum_diagnosis.rally_runway} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                      {structuredReport.momentum_diagnosis.selloff_stabilization && (
                        <div className="rounded-lg border border-border/80 bg-surface/45 p-3.5">
                          <div className="text-[11px] font-semibold text-text-2">下跌是否已经止住（止跌确认）</div>
                          <p className="mt-1.5 text-[12.5px] leading-[1.65] text-text">
                            <CitedText text={structuredReport.momentum_diagnosis.selloff_stabilization} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      )}
                    </div>
                  </section>
                )}

                {/* C1.5 Structured Actionable Trade Plan & Visual Price Ladder */}
                {structuredReport?.trade_plan && (
                  <section className="space-y-4 rounded-xl border border-border bg-card p-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <h2 className="font-display text-[16.5px] font-bold text-text">可执行交易计划与价位标尺</h2>
                        {structuredReport.trade_plan.bias && (
                          <span className="rounded-md bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                            {structuredReport.trade_plan.bias}
                          </span>
                        )}
                      </div>
                      {structuredReport.trade_plan.timeframe_label && (
                        <span className="font-mono text-[11.5px] text-text-3">
                          适用周期：{structuredReport.trade_plan.timeframe_label}
                        </span>
                      )}
                    </div>

                    {/* Visual Horizontal Price Ruler (when numeric levels are valid) */}
                    {(() => {
                      const tp = structuredReport.trade_plan!;
                      const cur = Number(tp.current_price || snapshot?.last_close || 0);
                      const sl = Number(tp.stop_loss_num || 0);
                      const t1 = Number(tp.take_profit_1_num || 0);
                      const t2 = Number(tp.take_profit_2_num || 0);
                      const pts = [
                        sl > 0 ? { label: "硬止损", val: sl, cls: "bg-bear text-bear" } : null,
                        cur > 0 ? { label: "现价", val: cur, cls: "bg-text text-text" } : null,
                        t1 > 0 ? { label: "目标1", val: t1, cls: "bg-bull text-bull" } : null,
                        t2 > 0 ? { label: "目标2", val: t2, cls: "bg-accent text-accent-text" } : null,
                      ].filter(Boolean) as Array<{ label: string; val: number; cls: string }>;
                      if (pts.length < 2) return null;
                      const minV = Math.min(...pts.map((p) => p.val)) * 0.96;
                      const maxV = Math.max(...pts.map((p) => p.val)) * 1.04;
                      const span = Math.max(maxV - minV, 1e-9);
                      const pctOf = (v: number) => Math.max(4, Math.min(96, ((v - minV) / span) * 100));
                      return (
                        <div className="rounded-lg border border-border/80 bg-surface/50 px-4 pt-7 pb-5">
                          <div className="relative h-2 rounded-full bg-surface-2">
                            {sl > 0 && cur > sl && (
                              <div
                                className="absolute top-0 h-full rounded-l-full bg-bear/35"
                                style={{ left: `${pctOf(sl)}%`, width: `${Math.max(1, pctOf(cur) - pctOf(sl))}%` }}
                              />
                            )}
                            {cur > 0 && t1 > cur && (
                              <div
                                className="absolute top-0 h-full rounded-r-full bg-bull/40"
                                style={{ left: `${pctOf(cur)}%`, width: `${Math.max(1, pctOf(t2 > t1 ? t2 : t1) - pctOf(cur))}%` }}
                              />
                            )}
                            {pts.map((pt) => (
                              <div
                                key={pt.label}
                                style={{ left: `${pctOf(pt.val)}%` }}
                                className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2"
                              >
                                <div className={cn("size-3 rounded-full ring-2 ring-bg", pt.cls.split(" ")[0])} />
                                <div
                                  className={cn(
                                    "absolute -top-6 left-1/2 -translate-x-1/2 whitespace-nowrap font-mono text-[10px] font-semibold",
                                    pt.cls.split(" ")[1]
                                  )}
                                >
                                  {pt.label}
                                </div>
                                <div className="tnum absolute top-4 left-1/2 -translate-x-1/2 whitespace-nowrap font-mono text-[10.5px] text-text-2">
                                  {pt.val < 1 ? pt.val.toFixed(4) : pt.val.toFixed(2)}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      );
                    })()}

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                      <div className="rounded-lg border border-border/70 bg-surface/40 p-3">
                        <div className="text-[11px] text-text-3">观察入场区</div>
                        <div className="mt-1 text-[12.5px] font-semibold text-text">
                          {structuredReport.trade_plan.entry_zone || "等待回踩确认"}
                        </div>
                      </div>
                      <div className="rounded-lg border border-bear/25 bg-bear-soft/10 p-3">
                        <div className="text-[11px] text-bear/80">硬止损 / 失效位</div>
                        <div className="mt-1 text-[12.5px] font-semibold text-bear">
                          {structuredReport.trade_plan.stop_loss || "—"}
                        </div>
                      </div>
                      <div className="rounded-lg border border-bull/25 bg-bull-soft/10 p-3">
                        <div className="text-[11px] text-bull/80">目标区间 · 盈亏比</div>
                        <div className="mt-1 text-[12.5px] font-semibold text-bull">
                          {[structuredReport.trade_plan.take_profit_1, structuredReport.trade_plan.take_profit_2]
                            .filter(Boolean)
                            .join(" / ") || "—"}
                          {structuredReport.trade_plan.risk_reward && (
                            <span className="ml-1.5 font-mono text-[11px] text-text-2">
                              ({structuredReport.trade_plan.risk_reward})
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="rounded-lg border border-border/70 bg-surface/40 p-3">
                        <div className="text-[11px] text-text-3">建议仓位与纪律</div>
                        <div className="mt-1 text-[12.5px] font-semibold text-text">
                          {structuredReport.trade_plan.position_pct || "轻仓分批"}
                        </div>
                      </div>
                    </div>

                    {structuredReport.trade_plan.invalidation_rule && (
                      <div className="text-[12px] text-text-2">
                        <span className="font-semibold text-bear">失效红线：</span>
                        {structuredReport.trade_plan.invalidation_rule}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-2.5 pt-1">
                      <VoltButton
                        size="sm"
                        variant="primary"
                        disabled={generateDraft.isPending}
                        onClick={() => {
                          if (primaryCandidate) handleOpenDraftModal(primaryCandidate.id);
                          else navigate(`/factory?keyword=${encodeURIComponent(isMacroOrBoard ? "SPY" : report.symbol)}`);
                        }}
                      >
                        <Code2 className="size-3.5" />
                        {generateDraft.isPending ? "生成策略规则中…" : "一键生成策略去回测"}
                      </VoltButton>
                      <VoltButton
                        size="sm"
                        variant="secondary"
                        disabled={publishSignal.isPending}
                        onClick={() =>
                          publishSignal.mutate(report.run_id, {
                            onSuccess: () =>
                              notify("已发布至信号中心", `研究 #${report.run_id} (${report.symbol}) 已转为跟踪信号`, "bull"),
                            onError: (e) => notify("发布失败", e instanceof Error ? e.message : "请重试", "bear"),
                          })
                        }
                      >
                        <Radio className="size-3.5" /> 发布为跟踪信号
                      </VoltButton>
                    </div>
                  </section>
                )}

                {/* C1.8 Market-Specific Real Telemetry Panel (Crypto Perp/DEX OR Equity Fundamentals) */}
                {(metricsPanel?.dex || metricsPanel?.equity) && (
                  <section className="space-y-3">
                    <div className="flex items-baseline justify-between">
                      <h2 className="font-display text-[16.5px] font-bold text-text">
                        {metricsPanel.dex ? "加密链上主池与衍生品基线" : "股票估值与资金基线"}
                      </h2>
                      {metricsPanel.dex && (
                        <span className="font-mono text-[11px] text-text-3">
                          {String(metricsPanel.dex.chain_id || "").toUpperCase()} · {metricsPanel.dex.dex_id}
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-4">
                      {metricsPanel.dex
                        ? [
                            { k: "主池现价 (24h)", v: (() => {
                              const rawPx = metricsPanel.dex.price_usd;
                              const rawChg = metricsPanel.dex.change_24h_pct;
                              const px = rawPx == null ? NaN : Number(rawPx);
                              const chg = rawChg == null ? NaN : Number(rawChg);
                              if (!Number.isFinite(px)) return "—";
                              return `$${px.toPrecision(5)}${Number.isFinite(chg) ? ` (${formatSignedPct(chg, 1)})` : ""}`;
                            })() },
                            { k: "池流动性 / FDV", v: `${fmtCompactUsd(metricsPanel.dex.liquidity_usd)} / ${fmtCompactUsd(metricsPanel.dex.fdv_usd)}` },
                            { k: "DEX 24h 成交量", v: fmtCompactUsd(metricsPanel.dex.volume_24h_usd) },
                            { k: "24h 买 / 卖笔数", v: metricsPanel.dex.buys_24h == null && metricsPanel.dex.sells_24h == null ? "—" : `${metricsPanel.dex.buys_24h ?? "—"} 买 : ${metricsPanel.dex.sells_24h ?? "—"} 卖` },
                            metricsPanel.factors?.hurst != null ? { k: "Hurst 体制", v: `${Number(metricsPanel.factors.hurst).toFixed(3)} (${Number(metricsPanel.factors.hurst) > 0.55 ? "趋势市" : "震荡市"})` } : null,
                            metricsPanel.price_tech?.rsi14 != null ? { k: "RSI(14) / 量比", v: `${metricsPanel.price_tech.rsi14} · ${metricsPanel.price_tech.vol_ratio ?? "-"}x` } : null,
                            metricsPanel.price_tech?.ann_vol_pct != null ? { k: "年化波动 / 日VaR", v: `${metricsPanel.price_tech.ann_vol_pct}% / ${metricsPanel.price_tech.var_95_pct ?? "-"}%` } : null,
                            metricsPanel.profile?.circulating_ratio_pct != null ? { k: "代币流通率", v: `${metricsPanel.profile.circulating_ratio_pct}%` } : null,
                          ]
                            .filter(Boolean)
                            .map((cell) => (
                              <div key={cell!.k} className="bg-card px-3.5 py-2.5">
                                <div className="text-[11px] text-text-3">{cell!.k}</div>
                                <div className="tnum mt-0.5 font-mono text-[12.5px] font-semibold text-text">
                                  {cell!.v}
                                </div>
                              </div>
                            ))
                        : [
                            { k: "PE-TTM", v: String(metricsPanel.equity?.pe_ttm ?? metricsPanel.equity?.pe_dynamic ?? "—") },
                            { k: "PB", v: String(metricsPanel.equity?.pb ?? "—") },
                            { k: "ROE", v: metricsPanel.equity?.roe_pct != null ? `${metricsPanel.equity.roe_pct}%` : "—" },
                            { k: "总市值", v: metricsPanel.equity?.market_cap_yi != null ? `${metricsPanel.equity.market_cap_yi}亿` : "—" },
                            { k: "净利同比", v: metricsPanel.equity?.net_profit_yoy_pct != null ? `${metricsPanel.equity.net_profit_yoy_pct}%` : "—" },
                            { k: "换手率", v: metricsPanel.equity?.turnover_rate_pct != null ? `${metricsPanel.equity.turnover_rate_pct}%` : "—" },
                            { k: "所属行业", v: String(metricsPanel.equity?.industry || "—") },
                            { k: "Hurst 体制", v: metricsPanel.factors?.hurst != null ? `${Number(metricsPanel.factors.hurst).toFixed(2)}` : "—" },
                          ].map((cell) => (
                            <div key={cell.k} className="bg-card px-3.5 py-2.5">
                              <div className="text-[11px] text-text-3">{cell.k}</div>
                              <div className="tnum mt-0.5 font-mono text-[12.5px] font-semibold text-text">{cell.v}</div>
                            </div>
                          ))}
                    </div>
                  </section>
                )}

                {/* C1.85 Multi-Quarter Financial Statements + Business Breakdown + Brokerage Consensus (Track A) */}
                {(metricsPanel?.financials?.quarters?.length || metricsPanel?.financials?.ytd_reports?.length || metricsPanel?.consensus?.avg_eps_this_year) && (
                  <section className="space-y-4 rounded-xl border border-border bg-card p-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="font-display text-[16.5px] font-bold text-text">
                        多季度真实财报、主营构成与卖方一致预期
                      </h2>
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                        {metricsPanel.official_site?.url && (
                          <a
                            href={metricsPanel.official_site.url}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded border border-accent/30 bg-accent-soft/40 px-2 py-0.5 text-accent-text hover:underline"
                          >
                            已直连官网：{metricsPanel.official_site.url.replace(/^https?:\/\//, "")}
                          </a>
                        )}
                        {metricsPanel.web_investigation?.findings_count ? (
                          <span className="rounded border border-border bg-surface px-2 py-0.5 text-text-2">
                            全网调研命中 {metricsPanel.web_investigation.findings_count} 条
                          </span>
                        ) : null}
                      </div>
                    </div>

                    {/* Multi-quarter real financial trend table */}
                    {((metricsPanel.financials?.quarters?.length ?? 0) > 0 || (metricsPanel.financials?.ytd_reports?.length ?? 0) > 0) && (
                      <div className="overflow-x-auto rounded-lg border border-border">
                        <table className="w-full text-left font-mono text-[12px]">
                          <thead className="bg-surface/70 text-[11px] text-text-3">
                            <tr>
                              <th className="px-3 py-2">报告期</th>
                              <th className="px-3 py-2 text-right">营收 (亿)</th>
                              <th className="px-3 py-2 text-right">营收同比</th>
                              <th className="px-3 py-2 text-right">归母净利 (亿)</th>
                              <th className="px-3 py-2 text-right">净利同比</th>
                              <th className="px-3 py-2 text-right">毛利率</th>
                              <th className="px-3 py-2 text-right">每股经营现金流</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border/70">
                            {(metricsPanel.financials?.quarters?.length
                              ? metricsPanel.financials.quarters.map((q) => ({
                                  label: q.period || "—",
                                  rev: q.revenue_yi,
                                  revYoy: q.rev_yoy_pct,
                                  np: q.net_profit_yi,
                                  npYoy: q.np_yoy_pct,
                                  gm: q.gross_margin_pct,
                                  ocf: q.ocf_per_share,
                                }))
                              : (metricsPanel.financials?.ytd_reports ?? []).map((y) => ({
                                  label: y.report_name || "—",
                                  rev: y.revenue_yi,
                                  revYoy: y.rev_yoy_pct,
                                  np: y.net_profit_yi,
                                  npYoy: y.np_yoy_pct,
                                  gm: y.gross_margin_pct,
                                  ocf: y.ocf_per_share,
                                }))
                            ).map((row, idx) => (
                              <tr key={idx} className="bg-card hover:bg-surface/40">
                                <td className="px-3 py-2 font-semibold text-text">{row.label}</td>
                                <td className="tnum px-3 py-2 text-right text-text">{row.rev ?? "—"}</td>
                                <td
                                  className={cn(
                                    "tnum px-3 py-2 text-right",
                                    (row.revYoy ?? 0) >= 0 ? "text-bull" : "text-bear"
                                  )}
                                >
                                  {row.revYoy != null ? `${row.revYoy >= 0 ? "+" : ""}${row.revYoy}%` : "—"}
                                </td>
                                <td className="tnum px-3 py-2 text-right text-text">{row.np ?? "—"}</td>
                                <td
                                  className={cn(
                                    "tnum px-3 py-2 text-right",
                                    (row.npYoy ?? 0) >= 0 ? "text-bull" : "text-bear"
                                  )}
                                >
                                  {row.npYoy != null ? `${row.npYoy >= 0 ? "+" : ""}${row.npYoy}%` : "—"}
                                </td>
                                <td className="tnum px-3 py-2 text-right text-text">
                                  {row.gm != null ? `${row.gm}%` : "—"}
                                </td>
                                <td className="tnum px-3 py-2 text-right text-text-2">
                                  {row.ocf != null ? `${row.ocf}元` : "—"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {/* Business segments & Brokerage Consensus row */}
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      {(metricsPanel.financials?.segments?.length ?? 0) > 0 && (
                        <div className="rounded-lg border border-border/80 bg-surface/40 p-3">
                          <div className="text-[11px] font-semibold text-text-3">主营产品与地区营收/毛利拆解</div>
                          <div className="mt-2 space-y-1.5">
                            {metricsPanel.financials!.segments!.slice(0, 4).map((seg, i) => (
                              <div key={i} className="flex items-center justify-between gap-2 text-[12px]">
                                <span className="truncate text-text">
                                  <span className="mr-1.5 text-[10.5px] text-text-3">[{seg.group}]</span>
                                  {seg.name}
                                </span>
                                <span className="tnum shrink-0 font-mono text-[11.5px] text-text-2">
                                  占比 {seg.revenue_share_pct ?? "-"}% · 毛利 {seg.gross_margin_pct ?? "-"}%
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                      {metricsPanel.consensus?.avg_eps_this_year && (
                        <div className="rounded-lg border border-border/80 bg-surface/40 p-3">
                          <div className="text-[11px] font-semibold text-text-3">机构卖方一致盈利预测</div>
                          <div className="mt-2 grid grid-cols-3 gap-2 font-mono">
                            <div>
                              <div className="text-[10.5px] text-text-3">今年预测 EPS</div>
                              <div className="tnum text-[14px] font-bold text-text">
                                {metricsPanel.consensus.avg_eps_this_year}
                              </div>
                            </div>
                            <div>
                              <div className="text-[10.5px] text-text-3">明年预测 EPS</div>
                              <div className="tnum text-[14px] font-bold text-bull">
                                {metricsPanel.consensus.avg_eps_next_year ?? "—"}
                              </div>
                            </div>
                            <div>
                              <div className="text-[10.5px] text-text-3">隐含 EPS 增速</div>
                              <div className="tnum text-[14px] font-bold text-accent-text">
                                {metricsPanel.consensus.implied_eps_growth_pct != null
                                  ? `+${metricsPanel.consensus.implied_eps_growth_pct}%`
                                  : "—"}
                              </div>
                            </div>
                          </div>
                          {metricsPanel.consensus.reports?.[0]?.title && (
                            <div className="mt-2 truncate text-[11.5px] text-text-2">
                              最新研报：[{metricsPanel.consensus.reports[0].broker}] {metricsPanel.consensus.reports[0].title}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </section>
                )}

                {/* C1.9 Three-Scenario Matrix (Bull / Base / Bear) */}
                {(structuredReport?.scenarios?.length ?? 0) > 0 && (
                  <section className="space-y-3 border-t border-border pt-6">
                    <h2 className="font-display text-[17px] font-bold text-text">多情景推演矩阵</h2>
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                      {structuredReport!.scenarios!.map((sc, idx) => {
                        const isBull = sc.type === "bull";
                        const isBear = sc.type === "bear";
                        const toneText = isBull ? "text-bull" : isBear ? "text-bear" : "text-accent-text";
                        const toneBar = isBull ? "bg-bull" : isBear ? "bg-bear" : "bg-accent";
                        const toneBorder = isBull
                          ? "border-bull/30 bg-bull-soft/10"
                          : isBear
                          ? "border-bear/30 bg-bear-soft/10"
                          : "border-border bg-surface/40";
                        return (
                          <div key={idx} className={cn("flex flex-col justify-between gap-3 rounded-xl border p-4", toneBorder)}>
                            <div className="space-y-2">
                              <div className="flex items-center justify-between gap-2">
                                <span className={cn("text-[13.5px] font-bold", toneText)}>{sc.label}</span>
                                <span className="tnum font-mono text-[12px] font-semibold text-text">
                                  {sc.probability_pct ?? 33}%
                                </span>
                              </div>
                              <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
                                <div
                                  className={cn("h-full rounded-full", toneBar)}
                                  style={{ width: `${Math.min(100, Math.max(8, sc.probability_pct ?? 33))}%` }}
                                />
                              </div>
                              <div className="space-y-1.5 pt-1 text-[12.5px] leading-relaxed text-text-2">
                                <div>
                                  <span className="font-semibold text-text">触发：</span>
                                  {sc.trigger}
                                </div>
                                {sc.target_range && (
                                  <div>
                                    <span className="font-semibold text-text">区间：</span>
                                    <span className="font-mono text-text">{sc.target_range}</span>
                                  </div>
                                )}
                              </div>
                            </div>
                            <div className="border-t border-border/60 pt-2.5 text-[12px] text-text">
                              <span className="font-semibold text-text-3">应对：</span>
                              {sc.action}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </section>
                )}

                {/* C1.10 Scannable Key Insight Bullets (Replaces dense wall-of-text prose) */}
                {(structuredReport?.key_bullets?.length ?? 0) > 0 && (
                  <section className="space-y-3 border-t border-border pt-6">
                    <h2 className="font-display text-[17px] font-bold text-text">核心研判要点</h2>
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      {structuredReport!.key_bullets!.map((kb, idx) => (
                        <div key={idx} className="rounded-xl border border-border bg-surface/40 p-4">
                          <div className="text-[13.5px] font-bold text-text">{kb.title}</div>
                          <p className="mt-1.5 text-[13px] leading-[1.72] text-text-2">
                            <CitedText text={kb.detail || ""} onCiteClick={handleCiteClick} />
                          </p>
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                {/* C2. Structured Comparison Table for Discovered Picks (Industry / Board modes) */}
                {discoveredPicks.length > 0 && (
                  <section className="space-y-3">
                    <div className="flex items-baseline justify-between gap-2">
                      <h2 className="font-display text-[17px] font-bold text-text">
                        挖掘候选标的横向对比（{discoveredPicks.length} 只）
                      </h2>
                      <span className="text-[12px] text-text-3">点击右侧「深研」可发起该单标的专题推演</span>
                    </div>
                    <div className="overflow-x-auto rounded-xl border border-border">
                      <table className="w-full min-w-[680px] border-collapse text-left text-[12.5px]">
                        <thead>
                          <tr className="border-b border-border bg-surface/60 text-[11.5px] font-medium text-text-3">
                            <th className="px-3.5 py-2.5">标的 / 定位</th>
                            <th className="px-3.5 py-2.5">关键指标</th>
                            <th className="px-3.5 py-2.5">核心逻辑与催化</th>
                            <th className="px-3.5 py-2.5">核心风险</th>
                            <th className="px-3.5 py-2.5 text-right">操作</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/70">
                          {discoveredPicks.map((pick, idx) => (
                            <tr key={`${pick.symbol}-${idx}`} className="transition hover:bg-surface/40">
                              <td className="px-3.5 py-3 align-top">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={pick.symbol} size={20} />
                                  <div>
                                    <div className="font-semibold text-text">{pick.name || pick.symbol}</div>
                                    <div className="font-mono text-[11px] text-text-3">
                                      {pick.symbol}
                                      {pick.role_in_chain ? ` · ${pick.role_in_chain}` : ""}
                                    </div>
                                  </div>
                                </div>
                              </td>
                              <td className="px-3.5 py-3 align-top font-mono text-[11.5px] text-text">
                                <div>{pick.metric || "-"}</div>
                                {pick.horizon && (
                                  <span className="mt-1 inline-block text-[10.5px] text-accent-text">
                                    {pick.horizon}
                                  </span>
                                )}
                              </td>
                              <td className="max-w-[260px] px-3.5 py-3 align-top leading-relaxed text-text-2">
                                <div className="text-text">{pick.thesis}</div>
                                {pick.catalyst && (
                                  <div className="mt-1 text-[11.5px] text-text-3">催化：{pick.catalyst}</div>
                                )}
                              </td>
                              <td className="max-w-[180px] px-3.5 py-3 align-top text-[12px] leading-relaxed text-bear/90">
                                {pick.risk || "-"}
                              </td>
                              <td className="px-3.5 py-3 text-right align-top">
                                <button
                                  type="button"
                                  onClick={() =>
                                    onTriggerRun(
                                      pick.symbol,
                                      `@${pick.symbol} 深度分析 ${pick.name || pick.symbol} 当前估值、趋势结构、风险边界与操作计划`
                                    )
                                  }
                                  className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-[11.5px] font-medium text-accent-text transition hover:border-accent/55 hover:bg-accent-soft"
                                >
                                  深研 <ArrowRight className="size-3" />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                )}

                {/* C3. Structured Quantitative & Fundamental Snapshot Table (Single-target runs) */}
                {snapshot && snapshot.last_close > 0 && !snapshot.anchors?.length && (
                  <section className="space-y-3">
                    <div className="flex items-baseline justify-between">
                      <h2 className="font-display text-[17px] font-bold text-text">实盘量价与估值基线</h2>
                      <span className="font-mono text-[11.5px] text-text-3">
                        {snapshot.source} · {snapshot.bar_time}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-4">
                      {[
                        { k: "EMA(7 / 25)", v: `${snapshot.ema7.toFixed(2)} / ${snapshot.ema25.toFixed(2)}`, tone: snapshot.ema7 >= snapshot.ema25 ? "text-bull" : "text-bear" },
                        { k: "RSI(14)", v: `${snapshot.rsi14} (${snapshot.rsi14 >= 70 ? "超买" : snapshot.rsi14 <= 30 ? "超卖" : "中性"})`, tone: "text-text" },
                        { k: "量比", v: `${snapshot.vol_ratio}x`, tone: "text-text" },
                        { k: "窗口区间", v: `${snapshot.win_low} – ${snapshot.win_high}`, tone: "text-text" },
                        ...fundKpis.map((item) => ({ k: item.label, v: item.value, tone: "text-text" })),
                      ].map((cell) => (
                        <div key={cell.k} className="bg-card px-3.5 py-2.5">
                          <div className="text-[11px] text-text-3">{cell.k}</div>
                          <div className={cn("tnum mt-0.5 font-mono text-[13px] font-semibold", cell.tone)}>
                            {cell.v}
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                {/* C4. Bull vs Bear Tension Bar & Side-by-Side Comparison */}
                {(bullOp || bearOp) && (
                  <section className="space-y-4 border-t border-border pt-6">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="font-display text-[17px] font-bold text-text">多空核心分歧对照</h2>
                      <div className="flex items-center gap-3 font-mono text-[12px]">
                        <span className="text-bull">多头置信 {bullScore}%</span>
                        <span className="text-text-3">/</span>
                        <span className="text-bear">空头置信 {bearScore}%</span>
                      </div>
                    </div>

                    {/* Clean Thin Dual-Color Balance Bar */}
                    <div className="flex h-2 w-full overflow-hidden rounded-full bg-surface-2">
                      <div className="h-full bg-bull transition-all duration-500" style={{ width: `${bullSharePct}%` }} />
                      <div className="h-full bg-bear transition-all duration-500" style={{ width: `${100 - bullSharePct}%` }} />
                    </div>

                    <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                      <div className="space-y-1.5">
                        <div className="flex items-center gap-1.5 text-[13px] font-semibold text-bull">
                          <TrendingUp className="size-4" />
                          <span>多头核心论据</span>
                        </div>
                        <p className="text-[13.5px] leading-[1.75] text-text-2">
                          <CitedText
                            text={bullOp?.[1]?.reasoning || "多头席位未给出明确看多论据。"}
                            onCiteClick={handleCiteClick}
                          />
                        </p>
                      </div>
                      <div className="space-y-1.5 md:border-l md:border-border md:pl-6">
                        <div className="flex items-center gap-1.5 text-[13px] font-semibold text-bear">
                          <TrendingDown className="size-4" />
                          <span>空头反证与事前验尸</span>
                        </div>
                        <p className="text-[13.5px] leading-[1.75] text-text-2">
                          <CitedText
                            text={bearOp?.[1]?.reasoning || "空头席位未补充反驳意见。"}
                            onCiteClick={handleCiteClick}
                          />
                        </p>
                      </div>
                    </div>
                  </section>
                )}

                {/* C5. Core Interpretation & Action Plan (Clean Editorial Prose) */}
                {report.model_interpretation && (
                  <section className="space-y-2.5 border-t border-border pt-6">
                    <h2 className="font-display text-[17px] font-bold text-text">深度研判与核心逻辑</h2>
                    <p className="max-w-[74ch] whitespace-pre-line text-[14.5px] leading-[1.82] text-text-2">
                      <CitedText text={report.model_interpretation} onCiteClick={handleCiteClick} />
                    </p>
                  </section>
                )}

                {(report.trading_implication || report.strategy_impact) && (
                  <section className="space-y-3 border-t border-border pt-6">
                    <h2 className="font-display text-[17px] font-bold text-text">操作与配置建议</h2>
                    {report.trading_implication && (
                      <p className="max-w-[74ch] whitespace-pre-line text-[14.5px] leading-[1.82] text-text">
                        <CitedText text={report.trading_implication} onCiteClick={handleCiteClick} />
                      </p>
                    )}
                    {report.strategy_impact && (
                      <p className="max-w-[74ch] whitespace-pre-line text-[13.5px] leading-[1.75] text-text-2">
                        <span className="font-semibold text-text">组合与仓位影响：</span>
                        <CitedText text={report.strategy_impact} onCiteClick={handleCiteClick} />
                      </p>
                    )}
                    <div className="flex flex-wrap items-center gap-2.5 pt-2">
                      <VoltButton
                        size="sm"
                        variant="primary"
                        disabled={generateDraft.isPending}
                        onClick={() => {
                          if (primaryCandidate) handleOpenDraftModal(primaryCandidate.id);
                          else navigate(`/factory?keyword=${encodeURIComponent(isMacroOrBoard ? "SPY" : report.symbol)}`);
                        }}
                      >
                        <Code2 className="size-3.5" />
                        {generateDraft.isPending ? "生成策略规则中…" : "一键生成策略去回测"}
                      </VoltButton>
                      <VoltButton
                        size="sm"
                        variant="secondary"
                        disabled={publishSignal.isPending}
                        onClick={() =>
                          publishSignal.mutate(report.run_id, {
                            onSuccess: () =>
                              notify("已发布至信号中心", `研究 #${report.run_id} (${report.symbol}) 已转为跟踪信号`, "bull"),
                            onError: (e) => notify("发布失败", e instanceof Error ? e.message : "请重试", "bear"),
                          })
                        }
                      >
                        <Radio className="size-3.5" /> 发布为跟踪信号
                      </VoltButton>
                    </div>
                  </section>
                )}

                {/* C6. Risk Warning (Subtle, legible callout) */}
                {report.risk_warning && (
                  <section className="space-y-2 rounded-xl border border-bear/30 bg-bear-soft/15 px-5 py-4">
                    <div className="flex items-center gap-2 text-[13.5px] font-semibold text-bear">
                      <ShieldAlert className="size-4" />
                      <span>风险警示与证伪边界</span>
                    </div>
                    <p className="max-w-[74ch] whitespace-pre-line text-[13.5px] leading-[1.75] text-text-2">
                      <CitedText text={report.risk_warning} onCiteClick={handleCiteClick} />
                    </p>
                  </section>
                )}

                {/* C7. Interactive Analyst Perspective Switcher (Replaces cluttered 6-card wall) */}
                {opinions.length > 0 && (
                  <section className="space-y-4 border-t border-border pt-6">
                    <h2 className="font-display text-[17px] font-bold text-text">多智体分席观点</h2>
                    <div className="flex flex-wrap gap-1.5">
                      {opinions.map(([key, op]) => {
                        const active = key === activeOpinionEntry?.[0];
                        const sm = getStanceMeta(op.stance);
                        return (
                          <button
                            key={key}
                            type="button"
                            onClick={() => setSelectedAnalystKey(key)}
                            className={cn(
                              "inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-[12.5px] transition",
                              active
                                ? "border-accent/55 bg-accent-soft/60 font-semibold text-text"
                                : "border-border bg-transparent text-text-2 hover:border-border-hover hover:text-text"
                            )}
                          >
                            <span>{op.role || key}</span>
                            <span className={cn("font-mono text-[11px]", sm.cls)}>
                              {sm.label} {Math.round((op.confidence ?? 0) * 100)}%
                            </span>
                          </button>
                        );
                      })}
                    </div>

                    {activeOpinionEntry && (
                      <div className="space-y-2.5 rounded-xl bg-surface/40 px-4 py-3.5">
                        <p className="max-w-[74ch] text-[13.5px] leading-[1.78] text-text">
                          <CitedText text={activeOpinionEntry[1].reasoning} onCiteClick={handleCiteClick} />
                        </p>
                        {activeOpinionEntry[1].key_factors?.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {activeOpinionEntry[1].key_factors.map((f, idx) => (
                              <span
                                key={idx}
                                className="rounded-md border border-border bg-card px-2 py-0.5 text-[11.5px] text-text-2"
                              >
                                {f}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </section>
                )}

                {/* C8. Objective Facts & Citations */}
                {(report.facts?.length ?? 0) > 0 && (
                  <section className="space-y-2.5 border-t border-border pt-6">
                    <h2 className="font-display text-[17px] font-bold text-text">客观事实与实盘引用</h2>
                    <ul className="space-y-2 text-[13.5px] leading-relaxed text-text-2">
                      {report.facts.map((fact, idx) => (
                        <li key={idx} className="flex items-start gap-2.5">
                          <span className="mt-2 size-1.5 shrink-0 rounded-full bg-accent" />
                          <span>
                            <CitedText text={fact} onCiteClick={handleCiteClick} />
                          </span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
              </article>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Strategy Draft Modal (Protected human-in-the-loop confirmation before saving Rule DSL) */}
      <ObsidianModal
        open={draft !== null}
        onClose={() => setDraft(null)}
        title={draft?.name || "AI 策略规则草案"}
        subtitle="由投研报告转换的 JSON Rule DSL，人工确认后方可写入策略工坊回测。"
        maxWidth="max-w-[680px]"
        footer={
          draft && (
            <>
              <VoltButton variant="secondary" onClick={() => setDraft(null)}>关闭</VoltButton>
              {confirmedStrategyId ? (
                <VoltButton variant="primary" onClick={() => navigate(`/factory?strategyId=${confirmedStrategyId}`)}>
                  前往策略工坊回测 <ArrowRight className="size-3.5" />
                </VoltButton>
              ) : (
                <VoltButton
                  variant="primary"
                  disabled={!draft.dsl_valid || confirmDraft.isPending}
                  onClick={() =>
                    confirmDraft.mutate(draft.id, {
                      onSuccess: (res) => {
                        setConfirmedStrategyId(res.strategy_id);
                        notify("已存入策略工坊", `策略版本已创建，可直接前往回测`, "bull");
                      },
                      onError: (e) => notify("确认失败", e instanceof Error ? e.message : "请重试", "bear"),
                    })
                  }
                >
                  <Sparkles className="size-3.5" />
                  {confirmDraft.isPending ? "写入中…" : "确认写入策略工坊"}
                </VoltButton>
              )}
            </>
          )
        }
      >
        {draft && (
          <div className="space-y-3 text-[13px]">
            <p className="text-text-2">{draft.description}</p>
            <div className="flex items-center justify-between font-mono text-[12px]">
              <span className={draft.dsl_valid ? "text-bull" : "text-bear"}>
                DSL 校验：{draft.dsl_valid ? "通过" : "存在错误"}
              </span>
              <button
                type="button"
                onClick={() => setShowDraftJson((v) => !v)}
                className="text-accent-text hover:underline"
              >
                {showDraftJson ? "隐藏 JSON" : "查看 Rule DSL JSON"}
              </button>
            </div>
            {showDraftJson && (
              <pre className="max-h-72 overflow-auto rounded-lg border border-border bg-surface p-3 font-mono text-[11.5px] text-text-2">
                {JSON.stringify(draft.rule_dsl, null, 2)}
              </pre>
            )}
          </div>
        )}
      </ObsidianModal>
    </div>
  );
}
