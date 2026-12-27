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
import { useToast } from "@/lib/toast";
import type { AIResearchRun, AgentOpinion, StrategyDraftResponse } from "@/lib/types";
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

  const isRunWorking =
    focusedRun?.status === "running" ||
    focusedRun?.status === "pending" ||
    (busy && !focusedRun);

  const reportRunId =
    focusedRun && (focusedRun.status === "completed" || focusedRun.status === "degraded")
      ? focusedRun.id
      : null;

  const { data: report, isLoading: reportLoading } = useResearchReport(reportRunId);
  const { data: candidates } = useResearchCandidates(reportRunId);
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
              className="inline-flex items-center gap-1.5 rounded-lg border border-bear/50 bg-bear-soft/75 px-3 py-1.5 text-[12px] font-semibold text-bear transition hover:bg-bear hover:text-white disabled:opacity-50"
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
                      notify("已归档到知识库", `${res.filename}（${res.chunks_created} 个片段）`, "bull");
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
                title="将研报存入私有 RAG 知识库"
              >
                {savedRagRunIds[focusedRun.id] ? <Check className="size-3.5" /> : <BookPlus className="size-3.5" />}
                <span className="hidden sm:inline">{savedRagRunIds[focusedRun.id] ? "已存库" : "存知识库"}</span>
              </button>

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

      {/* 3. Main View Switch: Fused Live Reasoning Graph + Thinking Process Studio vs Editorial Report */}
      <AnimatePresence mode="wait">
        {isFusedGraphStage ? (
          <motion.div
            key="graph"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16 }}
            className="space-y-4"
          >
            {/* Fused Top Live Progress & Market Skill Routing Strip */}
            <section className="space-y-3.5 rounded-xl border border-accent/25 bg-surface/45 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex min-w-0 items-center gap-2.5 text-[13.5px] font-semibold text-text">
                  {isRunWorking ? (
                    <Loader2 className="size-4 shrink-0 animate-spin text-accent-text" />
                  ) : focusedRun.status === "completed" ? (
                    <CheckCircle2 className="size-4 shrink-0 text-bull" />
                  ) : (
                    <ShieldAlert className="size-4 shrink-0 text-bear" />
                  )}
                  <span className="truncate">
                    {isRunWorking
                      ? liveStage?.detail || "多智能体正在按市场专属工具链并行取证与推理…"
                      : focusedRun.status === "completed"
                      ? `推演已完成（${toolCalls.length} 条实盘证据 · ${debateTranscript.length} 轮对抗）— 点击「研报正文」查看完整结论`
                      : focusedRun.error_message || "推演已终止或异常"}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-2 font-mono text-[11.5px] text-text-2">
                  {isRunWorking && (
                    <span className="tnum rounded-md border border-accent/35 bg-accent-soft px-2 py-0.5 font-semibold text-accent-text">
                      阶段 {Math.min(activeStageNum, 4)}/4 · {elapsedSec.toFixed(1)}s
                    </span>
                  )}
                  {!isRunWorking && totalLatencyMs && (
                    <span>{(totalLatencyMs / 1000).toFixed(1)}s</span>
                  )}
                </div>
              </div>

              {/* Active Market Profile + Mounted Skills Pills */}
              {appliedSkills.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span className="font-mono text-text-3">已装载市场技能：</span>
                  {appliedSkills.map((sk) => (
                    <span
                      key={sk}
                      className="rounded-md border border-accent/30 bg-accent-soft/50 px-2 py-0.5 font-mono text-accent-text"
                    >
                      {sk}
                    </span>
                  ))}
                  {toolCalls.length > 0 && (
                    <span className="ml-auto font-mono text-bull">
                      实时证据账本 {toolCalls.length} 条
                    </span>
                  )}
                </div>
              )}

              {/* Compact 4-Step Horizontal Stage Stepper */}
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                {liveStages.map((st) => {
                  const done = st.num < activeStageNum;
                  const current = st.num === activeStageNum && isRunWorking;
                  return (
                    <div
                      key={st.num}
                      className={cn(
                        "rounded-lg border px-3 py-2 transition",
                        done
                          ? "border-bull/35 bg-bull-soft/25"
                          : current
                          ? "border-accent/55 bg-accent-soft/45"
                          : "border-border bg-card/50 opacity-75"
                      )}
                    >
                      <div className="flex items-center justify-between font-mono text-[10.5px]">
                        <span className={cn("font-semibold", done ? "text-bull" : current ? "text-accent-text" : "text-text-3")}>
                          {done ? "✓" : current ? "●" : "○"} 阶段 {st.num}
                        </span>
                        <span className="text-text-3">
                          {done ? "完成" : current ? "进行中" : "待接力"}
                        </span>
                      </div>
                      <div className="mt-0.5 truncate text-[12px] font-semibold text-text">{st.label}</div>
                      <div className="truncate font-mono text-[10.5px] text-text-3">{st.detail}</div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* Fused Interactive DAG Execution Graph + Synchronized Node Inspector */}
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
              embedded
              onRefillPrompt={onRefillPrompt}
              onTriggerRun={onTriggerRun}
              onExpandRun={() => setViewMode("report")}
            />

            {/* Synchronized Real-Time Evidence Ledger & Live Debate Stream directly below Graph */}
            {(toolCalls.length > 0 || debateTranscript.length > 0) && (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {toolCalls.length > 0 && (
                  <section className="space-y-2 rounded-xl border border-border bg-surface/40 p-4">
                    <div className="flex items-center justify-between text-[12px] font-semibold text-text">
                      <span className="flex items-center gap-1.5">
                        <Database className="size-3.5 text-bull" />
                        实盘工具取证流（{toolCalls.length}）
                      </span>
                      <span className="font-mono text-[10.5px] text-text-3">REAL TELEMETRY</span>
                    </div>
                    <div className="max-h-[240px] space-y-1.5 overflow-y-auto pr-1">
                      {toolCalls.map((tc) => (
                        <div key={`${tc.evidence_id}-${tc.tool}`} className="flex items-baseline gap-2 rounded-lg border border-border/70 bg-card/70 px-2.5 py-1.5 text-[11.5px] text-text-2">
                          <span className="shrink-0 font-mono text-[10.5px] font-bold text-bull">[{tc.evidence_id}]</span>
                          <span className="shrink-0 font-mono text-[10.5px] text-text-3">{tc.tool}</span>
                          <span className="min-w-0 flex-1 truncate">{tc.summary}</span>
                          <span className="shrink-0 font-mono text-[10px] text-text-3">{tc.latency_ms}ms</span>
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                {debateTranscript.length > 0 && (
                  <section className="space-y-2 rounded-xl border border-border bg-surface/40 p-4">
                    <div className="flex items-center justify-between text-[12px] font-semibold text-text">
                      <span className="flex items-center gap-1.5">
                        <Scale className="size-3.5 text-accent-text" />
                        多空实时交锋实录（{debateTranscript.length} 轮）
                      </span>
                    </div>
                    <div className="max-h-[240px] space-y-2 overflow-y-auto pr-1">
                      {debateTranscript.map((turn, idx) => (
                        <div key={idx} className="rounded-lg border border-border/70 bg-card/70 p-2.5 text-[12px] leading-relaxed text-text-2">
                          <div className={cn("mb-1 font-mono text-[11px] font-semibold", turn.speaker === "bull" ? "text-bull" : "text-bear")}>
                            第 {turn.round} 轮 · {turn.label}
                          </div>
                          <p className="line-clamp-4 whitespace-pre-wrap">{turn.content}</p>
                        </div>
                      ))}
                    </div>
                  </section>
                )}
              </div>
            )}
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

            {/* C. Magazine-Grade Research Report Body */}
            {!isRunWorking && report && (
              <article className="space-y-8">
                {/* C1. Verdict + Clean Editorial Summary */}
                <section className="space-y-4">
                  <div className="flex flex-wrap items-center gap-3">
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
                    <span className={cn("text-[12.5px] font-medium", riskMeta.cls)}>
                      {riskMeta.zh}
                    </span>
                    <span className="text-text-3">·</span>
                    <span className="text-[12.5px] text-text-2">
                      {marketMeta.label}（{marketMeta.settlement}）
                    </span>
                  </div>

                  <p className="max-w-[74ch] text-[15.5px] leading-[1.82] text-text">
                    <CitedText text={report.summary} onCiteClick={handleCiteClick} />
                  </p>

                  {/* Single Clean Horizontal KPI Strip (No nested boxes) */}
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
                          <div className="text-[11.5px] text-text-3">最新收盘价</div>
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
                    {fundKpis.slice(0, snapshot && snapshot.last_close > 0 ? 2 : 4).map((k) => (
                      <div key={k.label}>
                        <div className="text-[11.5px] text-text-3">{k.label}</div>
                        <div className="tnum mt-0.5 font-mono text-[17px] font-bold text-text">{k.value}</div>
                      </div>
                    ))}
                  </div>
                </section>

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
                <VoltButton variant="primary" onClick={() => navigate(`/factory?strategy=${confirmedStrategyId}`)}>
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
