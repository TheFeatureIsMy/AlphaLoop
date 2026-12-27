import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowUp,
  BookMarked,
  BookOpen,
  Check,
  ChevronDown,
  Compass,
  Flame,
  FlaskConical,
  Loader2,
  MessageSquarePlus,
  Search,
  Settings2,
  SlidersHorizontal,
  Square,
  Star,
  Target,
  Trash2,
} from "lucide-react";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import {
  useAdminProviders,
  useAIResearchRuns,
  useCancelResearchRun,
  useCreateResearchRunV2,
  useDeleteResearchRun,
  useExecuteResearchRunV2,
  useResearchModels,
  useResolveResearchTarget,
  useSetResearchDefaultModel,
  type ResearchTargetCandidate,
  type ResolveResearchTargetResponse,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import { resolvePromptTarget } from "@/lib/symbolResolver";
import { useToast } from "@/lib/toast";
import { useZenMode } from "@/lib/zen";
import { cn } from "@/lib/utils";
import { FactorLabPanel, RagWorkspacePanel } from "./FactorRagSubViews";
import { ResearchReportShowcase } from "./ResearchReportShowcase";

type ResearchModeId = "target_trading" | "philosophy" | "industry_discovery" | "board_screening";
type ResearchHorizonId = "short" | "medium" | "long";

const RESEARCH_MODES: Array<{
  id: ResearchModeId;
  label: string;
  desc: string;
  placeholder: string;
  icon: typeof Target;
}> = [
  {
    id: "target_trading",
    label: "标的交易与配置",
    desc: "近远期双视角 · 入场与风控",
    placeholder: "输入标的与问题，如：分析 300750.SZ 宁德时代近期波段与中长线配置机会…",
    icon: Target,
  },
  {
    id: "philosophy",
    label: "投资理念研判",
    desc: "巴菲特 / 芒格 / 林奇等框架",
    placeholder: "输入想用大师理念审视的公司或币种，如：用巴菲特护城河视角深度评估 300750.SZ…",
    icon: BookMarked,
  },
  {
    id: "industry_discovery",
    label: "产业前景挖潜力股",
    desc: "产业链格局 · 输出 3-5 家候选",
    placeholder: "输入赛道或产业主题，如：分析固态电池与全球储能产业前景并挖掘 3-5 家潜力公司…",
    icon: Compass,
  },
  {
    id: "board_screening",
    label: "热门榜单短期掘金",
    desc: "活跃榜 + 识庄排雷 · 短期跟踪",
    placeholder: "输入想筛选的榜单与市场，如：扫描 A 股成交额活跃榜，剔除庄家陷阱后推荐 3-5 只短期标的…",
    icon: Flame,
  },
];

const PHILOSOPHY_PRESETS = [
  "巴菲特价值护城河",
  "芒格逆向思维清单",
  "彼得·林奇 PEG 成长",
  "达利欧宏观周期",
  "霍华德·马克斯周期逆向",
  "利弗莫尔趋势突破",
];

const HORIZON_OPTIONS: Array<{ id: ResearchHorizonId; label: string }> = [
  { id: "short", label: "短期波段 (1-10日)" },
  { id: "medium", label: "中期趋势 (2-8周)" },
  { id: "long", label: "中长线配置 (3-12月)" },
];

const EFFORT_LEVEL_CONFIG: Record<string, { riskRounds: number; label: string }> = {
  极速: { riskRounds: 1, label: "极速" },
  均衡: { riskRounds: 1, label: "均衡" },
  深度推演: { riskRounds: 2, label: "深度" },
};

const ANALYST_OPTIONS = [
  { key: "market", label: "量化结构" },
  { key: "news", label: "宏观公告" },
  { key: "social", label: "市场情绪" },
  { key: "fundamentals", label: "雷达风控" },
];

function ratingDotClass(rating: string | null, status?: string): string {
  if (status === "running" || status === "pending") return "bg-accent animate-pulse";
  if (status === "cancelled") return "bg-text-3";
  if (status === "failed") return "bg-bear";
  const k = (rating ?? "").toLowerCase();
  if (k === "buy" || k === "overweight") return "bg-bull";
  if (k === "sell" || k === "underweight") return "bg-bear";
  return "bg-warn";
}

const MARKET_BADGE_CN: Record<string, string> = {
  crypto: "Crypto",
  a_share: "A 股",
  hk_stock: "港股",
  us_stock: "美股",
  macro: "宏观/主题",
};

export default function AIResearchRoomPage() {
  const queryClient = useQueryClient();
  const { notify } = useToast();
  const { zenMode } = useZenMode();
  const { market, meta, sectors } = useMarketScope();
  const [searchParams] = useSearchParams();
  const urlSymbol = searchParams.get("symbol");

  const { data: runs } = useAIResearchRuns();
  const { data: providers } = useAdminProviders();
  const { data: researchModelsData } = useResearchModels();
  const setDefaultModel = useSetResearchDefaultModel();
  const resolveTarget = useResolveResearchTarget();
  const createV2 = useCreateResearchRunV2();
  const execV2 = useExecuteResearchRunV2();
  const cancelRun = useCancelResearchRun();
  const deleteRun = useDeleteResearchRun();

  const [workspaceTab, setWorkspaceTab] = useState<"debate" | "factors" | "rag">("debate");
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [composingNew, setComposingNew] = useState(false);
  const [railFilter, setRailFilter] = useState("");
  const [confirmDeleteRunId, setConfirmDeleteRunId] = useState<number | null>(null);

  const [draftPrompt, setDraftPrompt] = useState("");
  const [followUpPrompt, setFollowUpPrompt] = useState("");
  const [paramsOpen, setParamsOpen] = useState(false);
  const [modelPickerOpen, setModelPickerOpen] = useState(false);
  const [selectedModelOverride, setSelectedModelOverride] = useState<string | null>(null);
  const [disambigState, setDisambigState] = useState<{
    prompt: string;
    mode: ResearchModeId;
    horizon: ResearchHorizonId;
    philosophy?: string;
    resolution: ResolveResearchTargetResponse;
  } | null>(null);
  const isComposingRef = useRef(false);

  const [researchMode, setResearchMode] = useState<ResearchModeId>("target_trading");
  const [researchHorizon, setResearchHorizon] = useState<ResearchHorizonId>("medium");
  const [investmentPhilosophy, setInvestmentPhilosophy] = useState<string>(PHILOSOPHY_PRESETS[0]);
  const [timeframe, setTimeframe] = useState("1d");
  const [debateRounds, setDebateRounds] = useState(1);
  const [thinkingEffort, setThinkingEffort] = useState("均衡");
  const [analysts, setAnalysts] = useState<string[]>(["market", "social", "news", "fundamentals"]);

  const riskRounds = EFFORT_LEVEL_CONFIG[thinkingEffort]?.riskRounds ?? 1;
  const activeModeMeta = RESEARCH_MODES.find((m) => m.id === researchMode) ?? RESEARCH_MODES[0];

  const llmProviders = useMemo(
    () => (providers ?? []).filter((p) => String(p.category) === "llm"),
    [providers]
  );
  const activeLlmProvider = useMemo(
    () => llmProviders.find((p) => p.enabled !== false && String(p.status) === "active") ?? llmProviders[0],
    [llmProviders]
  );
  const chosenModelKey = String(activeLlmProvider?.provider_name ?? "packyapi");
  const savedDefaultModel = String(
    (activeLlmProvider?.config as Record<string, unknown> | undefined)?.model || chosenModelKey
  );
  const activeModelDisplay = selectedModelOverride || savedDefaultModel;
  const isLlmHealthy = Boolean(
    activeLlmProvider && activeLlmProvider.enabled !== false && String(activeLlmProvider.status) === "active"
  );
  const llmLastError = activeLlmProvider?.last_error ? String(activeLlmProvider.last_error) : null;

  const modelChoices = useMemo(() => {
    const provs = researchModelsData?.providers ?? [];
    const activeProv = provs.find((p) => p.provider_name === chosenModelKey) ?? provs[0];
    const discovered = (activeProv?.models ?? []).map((m) => m.id).filter(Boolean);
    const curated = [
      savedDefaultModel,
      "claude-sonnet-4-6",
      "claude-opus-4-8",
      "gpt-6.2-astra",
      "gpt-6-astra",
      "gemini-3.5-flash",
      ...discovered,
    ].filter((m, idx, arr) => m && m !== "packyapi" && arr.indexOf(m) === idx);
    return curated.slice(0, 24);
  }, [researchModelsData, chosenModelKey, savedDefaultModel]);

  const hasActiveRun = useMemo(
    () => (runs ?? []).some((r) => r.status === "running" || r.status === "pending"),
    [runs]
  );
  const busy = resolveTarget.isPending || createV2.isPending || execV2.isPending || hasActiveRun;
  const trackedRunStatusRef = useRef<Record<number, string>>({});

  useEffect(() => {
    const prevMap = trackedRunStatusRef.current;
    for (const r of runs ?? []) {
      const prev = prevMap[r.id];
      if ((prev === "running" || prev === "pending") && r.status === "completed") {
        queryClient.invalidateQueries({ queryKey: ["ai", "report", r.id] });
        queryClient.invalidateQueries({ queryKey: ["ai", "candidates", r.id] });
        notify("研报已就绪", `#${r.id} ${r.symbol} 已生成完整投研报告`, "bull");
      } else if ((prev === "running" || prev === "pending") && r.status === "failed") {
        notify("研究执行受阻", r.error_message || `#${r.id} 推演失败，请检查模型配置`, "bear");
      }
      prevMap[r.id] = r.status;
    }
  }, [runs, queryClient, notify]);

  useEffect(() => {
    if (urlSymbol) {
      setComposingNew(true);
      setDraftPrompt(
        urlSymbol.startsWith("SECTOR:")
          ? `${urlSymbol} 分析该产业前景、核心龙头估值与潜力标的`
          : `@${urlSymbol} 深度分析近期波段与中长线配置机会与风险边界`
      );
    }
  }, [urlSymbol]);

  const orderedRuns = useMemo(() => {
    const list = [...(runs ?? [])].sort((a, b) => b.id - a.id);
    if (!railFilter.trim()) return list;
    const q = railFilter.trim().toLowerCase();
    return list.filter((r) => {
      const prompt = String(r.runtime_config?.user_prompt ?? "").toLowerCase();
      return r.symbol.toLowerCase().includes(q) || prompt.includes(q);
    });
  }, [runs, railFilter]);

  const focusedRun = useMemo(() => {
    if (composingNew) return null;
    const all = runs ?? [];
    if (selectedRunId != null) {
      const match = all.find((r) => r.id === selectedRunId);
      if (match) return match;
    }
    return [...all].sort((a, b) => b.id - a.id)[0] ?? null;
  }, [runs, selectedRunId, composingNew]);

  const executeConfirmedResearch = (params: {
    prompt: string;
    symbol: string;
    market: string;
    mode: ResearchModeId;
    horizon: ResearchHorizonId;
    philosophy?: string;
    assetSubtype?: string;
    assetMeta?: Record<string, unknown>;
  }) => {
    const today = new Date().toISOString().slice(0, 10);
    setDisambigState(null);
    setComposingNew(false);
    setDraftPrompt("");
    setFollowUpPrompt("");
    setWorkspaceTab("debate");

    createV2.mutate(
      {
        symbol: params.symbol,
        market: params.market,
        timeframe,
        analysis_date: today,
        selected_analysts: analysts,
        llm_provider: chosenModelKey,
        llm_model: activeModelDisplay !== chosenModelKey ? activeModelDisplay : undefined,
        max_debate_rounds: debateRounds,
        max_risk_rounds: riskRounds,
        user_prompt: params.prompt,
        research_mode: params.mode,
        research_horizon: params.horizon,
        investment_philosophy: params.philosophy,
        asset_subtype: params.assetSubtype,
        asset_meta: params.assetMeta,
      },
      {
        onSuccess: (run) => {
          setSelectedRunId(run.id);
          notify("已开始深度研究", `#${run.id} · ${run.symbol} (${activeModelDisplay}) 正在实时推演`, "amber");
          execV2.mutate(run.id, {
            onError: (e) => notify("启动研究失败", e instanceof Error ? e.message : "请检查模型配置", "bear"),
          });
        },
        onError: (e) => notify("创建研究失败", e instanceof Error ? e.message : "请求失败", "bear"),
      }
    );
  };

  const launchResearch = async (
    rawText: string,
    opts?: {
      explicitSymbol?: string;
      explicitMarket?: string;
      modeOverride?: ResearchModeId;
      horizonOverride?: ResearchHorizonId;
      philosophyOverride?: string;
      skipDisambiguation?: boolean;
    }
  ) => {
    if (busy) {
      notify("推演进行中", "请先等待当前推演完成，或点击「终止推演」后再发起。", "amber");
      return;
    }
    const trimmed = rawText.trim();
    if (!trimmed) return;
    if (!activeLlmProvider) {
      notify("未配置模型密钥", "请先前往「连接与设置 > LLM」配置可用大模型后再发起投研。", "amber");
      return;
    }

    const mode = opts?.modeOverride ?? researchMode;
    const horizon =
      opts?.horizonOverride ??
      (mode === "board_screening" ? "short" : mode === "philosophy" ? "long" : researchHorizon);
    const phil = opts?.philosophyOverride ?? (mode === "philosophy" ? investmentPhilosophy : undefined);

    // Explicit target from quick follow-up or card -> run directly
    if (opts?.explicitSymbol || opts?.skipDisambiguation) {
      const targetInput = opts?.explicitSymbol
        ? opts.explicitSymbol.startsWith("SECTOR:")
          ? opts.explicitSymbol
          : `@${opts.explicitSymbol}`
        : trimmed;
      const resolved = resolvePromptTarget(targetInput, meta.defaultSymbol, market);
      executeConfirmedResearch({
        prompt: trimmed,
        symbol: opts?.explicitSymbol ?? (resolved.matchedExplicit ? resolved.symbol : "AUTO"),
        market: opts?.explicitMarket ?? (resolved.matchedExplicit ? resolved.market : market),
        mode,
        horizon,
        philosophy: phil,
      });
      return;
    }

    // Live multi-market intent & asset verification before spending LLM tokens!
    try {
      const resolution = await resolveTarget.mutateAsync({
        prompt: trimmed,
        market_hint: market,
        research_mode: mode,
      });
      if (resolution.status === "exact" || resolution.status === "non_ticker") {
        executeConfirmedResearch({
          prompt: trimmed,
          symbol: resolution.resolved_symbol || "AUTO",
          market: resolution.resolved_market || resolution.detected_market || market,
          mode,
          horizon,
          philosophy: phil,
          assetSubtype: resolution.resolved_subtype || undefined,
          assetMeta: resolution.resolved_meta,
        });
        return;
      }
      // Ambiguous or unresolved -> open crisp Disambiguation Modal so user confirms exact market & token!
      setDisambigState({
        prompt: trimmed,
        mode,
        horizon,
        philosophy: phil,
        resolution,
      });
    } catch {
      // Fallback to local resolution only if network probe itself fails
      const resolved = resolvePromptTarget(trimmed, meta.defaultSymbol, market);
      executeConfirmedResearch({
        prompt: trimmed,
        symbol: resolved.matchedExplicit ? resolved.symbol : "AUTO",
        market: resolved.matchedExplicit ? resolved.market : market,
        mode,
        horizon,
        philosophy: phil,
      });
    }
  };

  const handleCancelRun = (runId: number) => {
    const targetRun = (runs ?? []).find((r) => r.id === runId);
    cancelRun.mutate(runId, {
      onSuccess: () => {
        notify("已终止推演", `#${runId} 已停止，你可以修改输入后重新发起`, "amber");
        const prevPrompt =
          typeof targetRun?.runtime_config?.user_prompt === "string"
            ? targetRun.runtime_config.user_prompt
            : "";
        if (prevPrompt) setDraftPrompt(prevPrompt);
      },
      onError: (e) => notify("终止失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  const handleFollowUpSubmit = () => {
    const q = followUpPrompt.trim();
    if (!q || !focusedRun) return;
    const cfg = focusedRun.runtime_config as Record<string, unknown> | undefined;
    const prevMode = (cfg?.research_mode as ResearchModeId | undefined) ?? "target_trading";
    const prevHorizon = (cfg?.research_horizon as ResearchHorizonId | undefined) ?? "medium";
    const prevPhil = typeof cfg?.investment_philosophy === "string" ? cfg.investment_philosophy : undefined;
    const prefix =
      focusedRun.symbol.startsWith("BOARD:") || focusedRun.symbol.startsWith("INDUSTRY:")
        ? ""
        : `${focusedRun.symbol} 追问：`;
    launchResearch(`${prefix}${q}`, {
      explicitSymbol: focusedRun.symbol.startsWith("BOARD:") || focusedRun.symbol.startsWith("INDUSTRY:") ? undefined : focusedRun.symbol,
      modeOverride: prevMode,
      horizonOverride: prevHorizon,
      philosophyOverride: prevPhil,
    });
  };

  const handleDeleteRun = (runId: number) => {
    deleteRun.mutate(runId, {
      onSuccess: () => {
        setConfirmDeleteRunId(null);
        if (selectedRunId === runId) {
          const remaining = orderedRuns.filter((r) => r.id !== runId);
          setSelectedRunId(remaining[0]?.id ?? null);
          if (remaining.length === 0) setComposingNew(true);
        }
        notify("已删除研究记录", `#${runId} 已移除`, "bull");
      },
      onError: (e) => notify("删除失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  const starterPrompts = useMemo(() => {
    if (researchMode === "philosophy") {
      return [
        { title: "巴菲特护城河 · 宁德时代", text: "用巴菲特护城河与安全边际框架深度评估 300750.SZ 宁德时代，判断当前是否值得长期配置" },
        { title: "芒格逆向清单 · 腾讯控股", text: "用芒格逆向思维与检查清单审计 00700.HK 腾讯控股，先列举最可能导致长期亏损的因素" },
        { title: "彼得·林奇成长 · NVDA", text: "用彼得·林奇成长股与 PEG 框架评估 NVDA，拆解业绩增速与估值匹配度" },
        { title: "马克斯周期逆向 · BTC/USDT", text: "用霍华德·马克斯周期与市场钟摆视角评估 @BTC/USDT 当前所处周期位置与赔率" },
      ];
    }
    if (researchMode === "industry_discovery") {
      return [
        { title: "A 股新能源与储能 · 挖潜力公司", text: "分析沪深A股新能源、锂电与全球储能产业前景，横向对比龙头估值并挖掘 3-5 家高潜力公司" },
        { title: "美股 AI 算力芯片 · 产业链掘金", text: "评估美股 AI 算力芯片与光模块产业前景，拆解价值链壁垒并筛选 3-5 家潜力标的" },
        { title: "港股科技互联网 · 估值修复挖掘", text: "分析港股互联网与 AI 应用产业前景，对比估值与现金流挖掘潜力龙头公司" },
        { title: "Crypto 公链与 RWA · 赛道对比", text: "分析加密货币 Layer1 公链与 RWA 赛道产业前景，筛选 3-5 个具备护城河的潜力标的" },
      ];
    }
    if (researchMode === "board_screening") {
      return [
        { title: "A 股成交额活跃榜 · 排雷掘金", text: "扫描当前沪深 A 股成交额活跃榜与扫描器异动，剔除疑似操纵陷阱后推荐 3-5 只可跟踪的短期标的" },
        { title: "A 股强势动量榜 · 放量筛选", text: "按 A 股强势涨幅动量榜单筛选放量突破标的，结合反操纵雷达给出短期跟踪清单与止损位" },
        { title: "美股高成交活跃榜 · 短线筛选", text: "扫描美股当前高成交活跃榜与异动标的，筛选 3-5 只短期波段关注标的" },
        { title: "Crypto 资金异动榜 · 防骗炮筛选", text: "扫描加密货币全市场异动与高量比榜单，避开插针陷阱并筛选 3-5 个短期顺势标的" },
      ];
    }
    return [
      { title: "宁德时代 · 近期波段与中长线配置", text: "分析 300750.SZ 宁德时代当前估值、趋势结构，并分别给出近期波段与中长线配置建议" },
      { title: "BTC/USDT · 趋势与风控边界", text: "深度分析 @BTC/USDT 当前趋势结构、链上资金与近期/中期交易策略与失效位" },
      { title: "NVDA · 技术结构与估值赔率", text: "分析美股 NVDA 近期技术结构与中长期估值赔率，给出分层操作建议" },
      {
        title: sectors[0] ? `${sectors[0].shortName} · 板块轮动` : "全市场宏观流动性周期",
        text: sectors[0]
          ? `SECTOR:${sectors[0].id} 评估${meta.label}「${sectors[0].name}」当前景气度、成分股分化与配置机会`
          : "当前美联储利率路径与跨市场风险偏好怎么看",
      },
    ];
  }, [researchMode, sectors, meta.label]);

  return (
    <div className="flex min-h-0 w-full flex-1 overflow-hidden">
      {/* Left Clean Thread Sidebar — viewport-locked so top & bottom tools never scroll out of view */}
      {!zenMode && (
        <aside className="hidden h-full w-[252px] shrink-0 flex-col justify-between overflow-hidden border-r border-border bg-bg/40 px-3 py-4 lg:flex">
          <div className="flex min-h-0 flex-1 flex-col space-y-3">
            <button
              type="button"
              onClick={() => {
                setWorkspaceTab("debate");
                setComposingNew(true);
              }}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-3.5 py-2.5 text-[13px] font-semibold text-on-accent transition hover:bg-accent-light"
            >
              <MessageSquarePlus className="size-4" />
              <span>新建深度研究</span>
            </button>

            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-text-3" />
              <input
                type="text"
                value={railFilter}
                onChange={(e) => setRailFilter(e.target.value)}
                placeholder="搜索历史线程…"
                className="w-full rounded-lg border border-border bg-surface/60 py-1.5 pr-2.5 pl-8 text-[12px] text-text placeholder:text-text-3 focus:border-accent/55 focus:outline-none"
              />
            </div>

            <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto pr-0.5">
              {orderedRuns.length === 0 ? (
                <div className="px-2 py-8 text-center text-[12px] text-text-3">暂无历史投研记录</div>
              ) : (
                orderedRuns.map((r) => {
                  const active = workspaceTab === "debate" && !composingNew && focusedRun?.id === r.id;
                  const title =
                    (typeof r.runtime_config?.user_prompt === "string" && r.runtime_config.user_prompt.trim()) ||
                    r.symbol;
                  const canDelete = r.status !== "running" && r.status !== "pending";
                  return (
                    <div
                      key={r.id}
                      onClick={() => {
                        setWorkspaceTab("debate");
                        setComposingNew(false);
                        setSelectedRunId(r.id);
                        setConfirmDeleteRunId(null);
                      }}
                      className={cn(
                        "group flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 transition",
                        active ? "bg-surface text-text" : "text-text-2 hover:bg-surface/50 hover:text-text"
                      )}
                    >
                      <div className="flex min-w-0 flex-1 items-center gap-2">
                        <span className={cn("size-1.5 shrink-0 rounded-full", ratingDotClass(r.rating, r.status))} />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[12.5px] font-medium">{title}</div>
                          <div className="flex items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                            <span>{r.symbol}</span>
                            {r.rating && (
                              <>
                                <span>·</span>
                                <span>{r.rating}</span>
                              </>
                            )}
                          </div>
                        </div>
                      </div>

                      {!canDelete ? (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleCancelRun(r.id);
                          }}
                          className="shrink-0 rounded p-1 text-bear transition hover:bg-bear-soft"
                          title="终止此推演"
                        >
                          <Square className="size-3 fill-current" />
                        </button>
                      ) : (
                        confirmDeleteRunId === r.id ? (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleDeleteRun(r.id);
                            }}
                            className="shrink-0 rounded bg-bear px-1.5 py-0.5 text-[10px] font-semibold text-white"
                          >
                            删除
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setConfirmDeleteRunId(r.id);
                            }}
                            className="shrink-0 rounded p-1 text-text-3 opacity-0 transition hover:text-bear group-hover:opacity-100"
                            title="删除线程"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        )
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>

          {/* Pinned Bottom Tools & Model Status (Always visible inside viewport-locked sidebar) */}
          <div className="mt-3 shrink-0 space-y-1 border-t border-border pt-3 text-[12px]">
            <button
              type="button"
              onClick={() => setWorkspaceTab(workspaceTab === "factors" ? "debate" : "factors")}
              className={cn(
                "flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 transition",
                workspaceTab === "factors" ? "bg-surface font-medium text-accent-text" : "text-text-2 hover:bg-surface/50 hover:text-text"
              )}
            >
              <FlaskConical className="size-3.5" />
              <span>因子实验室</span>
            </button>
            <button
              type="button"
              onClick={() => setWorkspaceTab(workspaceTab === "rag" ? "debate" : "rag")}
              className={cn(
                "flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 transition",
                workspaceTab === "rag" ? "bg-surface font-medium text-accent-text" : "text-text-2 hover:bg-surface/50 hover:text-text"
              )}
            >
              <BookOpen className="size-3.5" />
              <span>RAG 知识库</span>
            </button>
            <Link
              to="/settings?tab=connections&group=model"
              title={llmLastError || undefined}
              className={cn(
                "flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 transition hover:bg-surface/50",
                isLlmHealthy ? "text-text-3 hover:text-text" : activeLlmProvider ? "text-bear" : "text-warn"
              )}
            >
              <span className="flex min-w-0 items-center gap-2">
                <span
                  className={cn(
                    "size-1.5 shrink-0 rounded-full",
                    isLlmHealthy ? "bg-bull" : activeLlmProvider ? "bg-bear" : "bg-warn"
                  )}
                />
                <span className="truncate font-mono text-[11px]">{activeModelDisplay}</span>
              </span>
              <Settings2 className="size-3 shrink-0" />
            </Link>
          </div>
        </aside>
      )}

      {/* Main Content Stage — scrolls independently from the pinned left sidebar */}
      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {/* Compact Mobile / Sub-View Switch Bar */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border px-4 py-2.5 lg:hidden">
          <button
            type="button"
            onClick={() => {
              setWorkspaceTab("debate");
              setComposingNew(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-[12px] font-semibold text-on-accent"
          >
            <MessageSquarePlus className="size-3.5" /> 新建研究
          </button>
          <div className="flex items-center gap-1 text-[12px]">
            {(["debate", "factors", "rag"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setWorkspaceTab(t)}
                className={cn(
                  "rounded-md px-2.5 py-1",
                  workspaceTab === t ? "bg-surface font-medium text-text" : "text-text-3"
                )}
              >
                {t === "debate" ? "投研" : t === "factors" ? "因子" : "知识库"}
              </button>
            ))}
          </div>
        </div>

        {workspaceTab === "factors" && (
          <div className="min-h-0 w-full flex-1 overflow-y-auto px-6 py-5">
            <FactorLabPanel />
          </div>
        )}

        {workspaceTab === "rag" && (
          <div className="min-h-0 w-full flex-1 overflow-y-auto px-6 py-5">
            <RagWorkspacePanel />
          </div>
        )}

        {workspaceTab === "debate" && (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
              {composingNew || !focusedRun ? (
                /* ═══ State A: Clean Centered Perplexity / Deep Research Home ═══ */
                <div className="mx-auto flex max-w-[740px] flex-col justify-center py-6 sm:py-12">
                  <div className="mb-7 space-y-2 text-center">
                    <h1 className="font-display text-[28px] font-bold tracking-[-0.025em] text-text sm:text-[32px]">
                      今天想深度研究什么？
                    </h1>
                    <p className="text-[14px] text-text-2">
                      选定投研范式后直接提问，多智体将实时拉取行情、估值、公告与榜单并交叉辩论。
                    </p>
                  </div>

                  {/* 4 Crisp Mode Tiles (Single flat row, zero clutter) */}
                  <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {RESEARCH_MODES.map((m) => {
                      const Icon = m.icon;
                      const active = researchMode === m.id;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          onClick={() => setResearchMode(m.id)}
                          className={cn(
                            "flex flex-col items-start gap-1 rounded-xl border px-3.5 py-3 text-left transition",
                            active
                              ? "border-accent/60 bg-accent-soft/45 text-text"
                              : "border-border bg-card/50 text-text-2 hover:border-border-hover hover:text-text"
                          )}
                        >
                          <Icon className={cn("size-4", active ? "text-accent-text" : "text-text-3")} />
                          <div className="text-[13px] font-semibold">{m.label}</div>
                          <div className="line-clamp-1 text-[11px] text-text-3">{m.desc}</div>
                        </button>
                      );
                    })}
                  </div>

                  {/* Mode-Specific Inline Options (Philosophy / Horizon) */}
                  {researchMode === "philosophy" && (
                    <div className="mb-3 flex flex-wrap items-center gap-1.5">
                      {PHILOSOPHY_PRESETS.map((p) => (
                        <button
                          key={p}
                          type="button"
                          onClick={() => setInvestmentPhilosophy(p)}
                          className={cn(
                            "rounded-full border px-3 py-1 text-[12px] transition",
                            investmentPhilosophy === p
                              ? "border-accent/60 bg-accent-soft text-accent-text font-medium"
                              : "border-border bg-transparent text-text-2 hover:text-text"
                          )}
                        >
                          {p}
                        </button>
                      ))}
                      <input
                        value={investmentPhilosophy}
                        onChange={(e) => setInvestmentPhilosophy(e.target.value)}
                        placeholder="或自定义理念…"
                        className="min-w-[140px] flex-1 rounded-full border border-border bg-surface/60 px-3 py-1 text-[12px] text-text focus:border-accent/60 focus:outline-none"
                      />
                    </div>
                  )}

                  {researchMode === "target_trading" && (
                    <div className="mb-3 flex flex-wrap items-center gap-1.5">
                      <span className="text-[12px] text-text-3">主分析周期：</span>
                      {HORIZON_OPTIONS.map((h) => (
                        <button
                          key={h.id}
                          type="button"
                          onClick={() => setResearchHorizon(h.id)}
                          className={cn(
                            "rounded-full border px-3 py-1 text-[12px] transition",
                            researchHorizon === h.id
                              ? "border-accent/60 bg-accent-soft font-medium text-accent-text"
                              : "border-border bg-transparent text-text-2 hover:text-text"
                          )}
                        >
                          {h.label}
                        </button>
                      ))}
                    </div>
                  )}

                  {/* Main Chat-Style Composer (with strict CJK IME Enter protection + Inline Model Switcher) */}
                  <div className="rounded-2xl border border-border bg-card p-3 shadow-card transition focus-within:border-accent/55">
                    <textarea
                      rows={3}
                      value={draftPrompt}
                      onChange={(e) => setDraftPrompt(e.target.value)}
                      onCompositionStart={() => {
                        isComposingRef.current = true;
                      }}
                      onCompositionEnd={() => {
                        isComposingRef.current = false;
                      }}
                      onKeyDown={(e) => {
                        if (e.nativeEvent.isComposing || e.keyCode === 229 || isComposingRef.current) {
                          return;
                        }
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          void launchResearch(draftPrompt);
                        }
                      }}
                      placeholder={activeModeMeta.placeholder}
                      className="w-full resize-none bg-transparent px-1.5 py-1 text-[14.5px] leading-relaxed text-text placeholder:text-text-3 focus:outline-none"
                    />
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5">
                      <div className="relative flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setModelPickerOpen((v) => !v)}
                          title={llmLastError || "点击直接切换本次推演模型或设为默认"}
                          className={cn(
                            "inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[11.5px] transition",
                            isLlmHealthy
                              ? "border-border bg-surface text-text-2 hover:border-accent/50 hover:text-text"
                              : activeLlmProvider
                              ? "border-bear/40 bg-bear-soft/40 text-bear"
                              : "border-warn/40 bg-warn/10 text-warn"
                          )}
                        >
                          <span
                            className={cn(
                              "size-1.5 rounded-full",
                              isLlmHealthy ? "bg-bull" : activeLlmProvider ? "bg-bear" : "bg-warn"
                            )}
                          />
                          <span>{activeModelDisplay}</span>
                          <ChevronDown className="size-3 opacity-70" />
                        </button>

                        {modelPickerOpen && (
                          <div className="absolute bottom-full left-0 z-40 mb-2 w-[300px] rounded-xl border border-border bg-card p-2 shadow-xl">
                            <div className="mb-1.5 flex items-center justify-between px-2 py-1 text-[11px] text-text-3">
                              <span>切换推演模型（{chosenModelKey}）</span>
                              <Link
                                to="/settings?tab=connections&group=model"
                                onClick={() => setModelPickerOpen(false)}
                                className="text-accent-text hover:underline"
                              >
                                管理密钥
                              </Link>
                            </div>
                            <div className="max-h-[240px] space-y-0.5 overflow-y-auto pr-0.5">
                              {modelChoices.map((mid) => {
                                const isCurrent = activeModelDisplay === mid;
                                const isSavedDefault = savedDefaultModel === mid;
                                return (
                                  <div
                                    key={mid}
                                    className={cn(
                                      "flex items-center justify-between gap-1 rounded-lg px-2 py-1.5 text-[12px] transition",
                                      isCurrent ? "bg-accent-soft/60 text-text" : "text-text-2 hover:bg-surface"
                                    )}
                                  >
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedModelOverride(mid);
                                        setModelPickerOpen(false);
                                        notify("已切换模型", `本次推演将使用 ${mid}`, "bull");
                                      }}
                                      className="flex min-w-0 flex-1 items-center gap-1.5 text-left font-mono text-[11.5px]"
                                    >
                                      {isCurrent ? (
                                        <Check className="size-3.5 shrink-0 text-accent-text" />
                                      ) : (
                                        <span className="size-3.5 shrink-0" />
                                      )}
                                      <span className="truncate">{mid}</span>
                                    </button>
                                    {isSavedDefault ? (
                                      <span className="shrink-0 rounded bg-surface px-1.5 py-0.5 font-mono text-[10px] text-text-3">
                                        默认
                                      </span>
                                    ) : (
                                      <button
                                        type="button"
                                        disabled={setDefaultModel.isPending}
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          setDefaultModel.mutate(
                                            { provider_name: chosenModelKey, model: mid },
                                            {
                                              onSuccess: () => {
                                                setSelectedModelOverride(mid);
                                                setModelPickerOpen(false);
                                                notify("已设为默认模型", `${mid} 已保存为全局默认模型`, "bull");
                                              },
                                              onError: (err) =>
                                                notify("保存失败", err instanceof Error ? err.message : "请重试", "bear"),
                                            }
                                          );
                                        }}
                                        className="shrink-0 rounded px-1.5 py-0.5 text-[10.5px] text-text-3 hover:bg-surface hover:text-accent-text"
                                        title="设为全局默认模型"
                                      >
                                        <Star className="size-3" />
                                      </button>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        <button
                          type="button"
                          onClick={() => setParamsOpen((v) => !v)}
                          className={cn(
                            "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12px] transition",
                            paramsOpen ? "bg-accent-soft text-accent-text" : "text-text-3 hover:bg-surface hover:text-text"
                          )}
                        >
                          <SlidersHorizontal className="size-3.5" />
                          <span>{timeframe} · 对抗{debateRounds}轮</span>
                        </button>
                      </div>

                      <button
                        type="button"
                        disabled={busy || !draftPrompt.trim()}
                        onClick={() => void launchResearch(draftPrompt)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-accent px-4 py-1.5 text-[13px] font-semibold text-on-accent transition hover:bg-accent-light disabled:opacity-40"
                      >
                        {busy ? <Loader2 className="size-4 animate-spin" /> : <ArrowUp className="size-4" />}
                        <span>{resolveTarget.isPending ? "核验标的中…" : "开始研究"}</span>
                      </button>
                    </div>

                    <AnimatePresence initial={false}>
                      {paramsOpen && (
                        <motion.div
                          initial={{ opacity: 0, height: 0 }}
                          animate={{ opacity: 1, height: "auto" }}
                          exit={{ opacity: 0, height: 0 }}
                          className="overflow-hidden"
                        >
                          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3 text-[12px]">
                            <div className="flex items-center gap-1.5">
                              <span className="text-text-3">周期</span>
                              {["15m", "1h", "4h", "1d"].map((tf) => (
                                <button
                                  key={tf}
                                  type="button"
                                  onClick={() => setTimeframe(tf)}
                                  className={cn(
                                    "rounded px-2 py-0.5 font-mono text-[11.5px]",
                                    timeframe === tf ? "bg-accent font-semibold text-on-accent" : "text-text-2 hover:bg-surface"
                                  )}
                                >
                                  {tf}
                                </button>
                              ))}
                            </div>
                            <div className="flex items-center gap-2">
                              <span className="text-text-3">对抗轮次</span>
                              {[1, 2].map((rd) => (
                                <button
                                  key={rd}
                                  type="button"
                                  onClick={() => setDebateRounds(rd)}
                                  className={cn(
                                    "rounded px-2 py-0.5 font-mono text-[11.5px]",
                                    debateRounds === rd ? "bg-accent font-semibold text-on-accent" : "text-text-2 hover:bg-surface"
                                  )}
                                >
                                  {rd} 轮
                                </button>
                              ))}
                            </div>
                            <div className="flex items-center gap-1.5">
                              {ANALYST_OPTIONS.map((opt) => {
                                const on = analysts.includes(opt.key);
                                return (
                                  <button
                                    key={opt.key}
                                    type="button"
                                    onClick={() =>
                                      setAnalysts((prev) =>
                                        on ? prev.filter((x) => x !== opt.key) : [...prev, opt.key]
                                      )
                                    }
                                    className={cn(
                                      "rounded px-2 py-0.5 text-[11.5px]",
                                      on ? "bg-surface font-medium text-text" : "text-text-3 line-through"
                                    )}
                                  >
                                    {opt.label}
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>

                  {/* Clean 2-Col Starter Prompts (Perplexity style) */}
                  <div className="mt-5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {starterPrompts.map((item) => (
                      <button
                        key={item.title}
                        type="button"
                        onClick={() => setDraftPrompt(item.text)}
                        className="group rounded-xl border border-border/70 bg-transparent px-3.5 py-2.5 text-left transition hover:border-border-hover hover:bg-surface/40"
                      >
                        <div className="text-[12.5px] font-medium text-text group-hover:text-accent-text">
                          {item.title}
                        </div>
                        <div className="mt-0.5 line-clamp-1 text-[11.5px] text-text-3">
                          {item.text}
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                /* ═══ State B: Active Deep Research Thread ═══ */
                <ResearchReportShowcase
                  runs={runs ?? []}
                  focusedRun={focusedRun}
                  busy={busy}
                  effort={thinkingEffort}
                  debateRounds={debateRounds}
                  riskRounds={riskRounds}
                  analysts={analysts}
                  activePrompt={draftPrompt}
                  activeModel={activeModelDisplay}
                  onRefillPrompt={(p) => {
                    setComposingNew(true);
                    setDraftPrompt(p);
                  }}
                  onTriggerRun={(sym, p) =>
                    void launchResearch(p || `@${sym} 深度分析估值、趋势与风险`, {
                      explicitSymbol: sym,
                      modeOverride: "target_trading",
                    })
                  }
                  onCancelRun={handleCancelRun}
                  cancelling={cancelRun.isPending}
                  onDeleteRun={handleDeleteRun}
                  onOpenRag={() => setWorkspaceTab("rag")}
                />
              )}
            </div>

            {/* Docked Bottom Follow-Up Input Bar (Visible on completed/failed thread, hidden while running) */}
            {!composingNew && focusedRun && !busy && (
              <div className="shrink-0 border-t border-border bg-bg/92 px-5 py-3 backdrop-blur-sm sm:px-8">
                <div className="mx-auto flex max-w-[880px] items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 focus-within:border-accent/55">
                  <SymbolIcon symbol={focusedRun.symbol} size={18} />
                  <input
                    type="text"
                    value={followUpPrompt}
                    onChange={(e) => setFollowUpPrompt(e.target.value)}
                    onCompositionStart={() => {
                      isComposingRef.current = true;
                    }}
                    onCompositionEnd={() => {
                      isComposingRef.current = false;
                    }}
                    onKeyDown={(e) => {
                      if (e.nativeEvent.isComposing || e.keyCode === 229 || isComposingRef.current) {
                        return;
                      }
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        handleFollowUpSubmit();
                      }
                    }}
                    placeholder={`继续围绕 ${focusedRun.symbol} 追问（如：「如果跌破关键支撑位怎么应对？」「横向对比同类龙头估值」）…`}
                    className="min-w-0 flex-1 bg-transparent text-[13.5px] text-text placeholder:text-text-3 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={!followUpPrompt.trim()}
                    onClick={handleFollowUpSubmit}
                    className="inline-flex items-center gap-1 rounded-lg bg-accent px-3 py-1.5 text-[12px] font-semibold text-on-accent transition hover:bg-accent-light disabled:opacity-35"
                  >
                    <ArrowUp className="size-3.5" />
                    <span>追问</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </main>

      {/* Interactive Target Disambiguation Modal (Prevents blind symbol guessing like MAGMA -> TKNQ) */}
      <ObsidianModal
        open={Boolean(disambigState)}
        onClose={() => setDisambigState(null)}
        title="请确认本次投研目标与市场"
        subtitle={disambigState?.resolution.reason}
        maxWidth="max-w-xl"
      >
        {disambigState && (
          <div className="space-y-4">
            <div className="rounded-xl border border-border bg-surface/60 px-3.5 py-2.5 text-[12.5px] text-text-2">
              <span className="font-mono text-[11px] text-text-3">你的提问：</span>
              <span className="text-text">{disambigState.prompt}</span>
            </div>

            {disambigState.resolution.candidates.length > 0 ? (
              <div className="space-y-2">
                <div className="text-[12px] font-medium text-text-2">
                  点击最匹配的真实标的，系统将自动装载对应市场的专属工具与技能：
                </div>
                <div className="max-h-[300px] space-y-2 overflow-y-auto pr-0.5">
                  {disambigState.resolution.candidates.map((cand: ResearchTargetCandidate, idx: number) => (
                    <button
                      key={`${cand.symbol}-${cand.exchange_or_chain}-${idx}`}
                      type="button"
                      onClick={() =>
                        executeConfirmedResearch({
                          prompt: disambigState.prompt,
                          symbol: cand.symbol,
                          market: cand.market,
                          mode: disambigState.mode,
                          horizon: disambigState.horizon,
                          philosophy: disambigState.philosophy,
                          assetSubtype: cand.asset_subtype,
                          assetMeta: cand.asset_meta,
                        })
                      }
                      className="flex w-full items-center justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-3 text-left transition hover:border-accent/60 hover:bg-accent-soft/25"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded bg-accent-soft px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-accent-text">
                            {MARKET_BADGE_CN[cand.market] ?? cand.market}
                          </span>
                          <span className="font-mono text-[13px] font-bold text-text">{cand.symbol}</span>
                          <span className="truncate text-[12.5px] text-text-2">{cand.display_name}</span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-text-3">
                          <span>{cand.exchange_or_chain}</span>
                          {cand.price_text && (
                            <>
                              <span>·</span>
                              <span className="text-text-2">{cand.price_text}</span>
                            </>
                          )}
                        </div>
                      </div>
                      <span className="shrink-0 rounded-lg bg-accent px-2.5 py-1 text-[11.5px] font-semibold text-on-accent">
                        选择分析
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-warn/35 bg-warn/10 px-4 py-3 text-[12.5px] text-warn">
                未在交易所或链上池检索到完全匹配的交易代码。你可以返回补充完整代码/合约地址，或按宏观/概念主题直接展开分析。
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
              <button
                type="button"
                onClick={() => setDisambigState(null)}
                className="rounded-lg border border-border px-3 py-1.5 text-[12px] text-text-2 transition hover:border-border-hover hover:text-text"
              >
                返回修改输入
              </button>
              <button
                type="button"
                onClick={() =>
                  executeConfirmedResearch({
                    prompt: disambigState.prompt,
                    symbol: "MACRO",
                    market:
                      disambigState.resolution.detected_market === "all"
                        ? "macro"
                        : disambigState.resolution.detected_market,
                    mode: disambigState.mode,
                    horizon: disambigState.horizon,
                    philosophy: disambigState.philosophy,
                    assetSubtype: "macro",
                  })
                }
                className="rounded-lg border border-accent/40 bg-accent-soft px-3 py-1.5 text-[12px] font-medium text-accent-text transition hover:bg-accent/25"
              >
                不限定标的 · 按主题/概念直接研判
              </button>
            </div>
          </div>
        )}
      </ObsidianModal>
    </div>
  );
}
