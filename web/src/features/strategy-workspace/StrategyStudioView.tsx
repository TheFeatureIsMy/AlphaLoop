import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertTriangle,
  ArrowRight,
  CandlestickChart,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  Download,
  History,
  Layers,
  Minus,
  Pause,
  Play,
  Plus,
  RefreshCcw,
  Shield,
  SlidersHorizontal,
  Square,
  TrendingDown,
  TrendingUp,
  X,
  XCircle,
} from "lucide-react";
import { EquityChartV5, type EquityChartHover } from "@/components/charts/EquityChartV5";
import {
  AnimatedNumber,
  SmoothCollapse,
  SpringPillTabs,
} from "@/components/clarity/MotionPrimitives";
import { api } from "@/lib/api";
import { useAppMode } from "@/lib/appMode";
import { backtestRequestBody } from "@/lib/backtest-request";
import {
  formatDrawdownPct,
  formatExitReasonCn,
  formatSignedCurrency,
  formatSignedPct,
  formatStatusCn,
  numOrNull,
  signedTone,
} from "@/lib/format";
import { useBacktestDetail, useControlStrategyRun, useCreateVersion, useValidateDSL } from "@/lib/hooks";
import { useStrategyDeployments } from "@/lib/v3Hooks";
import { inferMarketFromSymbol, useMarketScope } from "@/lib/market";
import { countPassedReadinessSummary } from "@/lib/readinessStatus";
import { statusTone } from "@/lib/statusTone";
import { useToast } from "@/lib/toast";
import { useDialogFocus } from "@/lib/useDialogFocus";
import { cn } from "@/lib/utils";
import { EmptyState } from "@/components/shell/EmptyState";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import WarmTooltip from "@/components/WarmTooltip";
import { InteractiveLogicTree, TIMEFRAME_OPTIONS, computeDslDiffs } from "./InteractiveLogicTree";
import { PublishFlow } from "./PublishFlow";
import { RunCompareStrip } from "./RunCompareStrip";
import {
  StrategyActivityFeed,
  StrategyBindingsPanel,
  type WorkspaceActivityItem,
  type WorkspaceBindingItem,
} from "./StrategyBindingsPanel";
import { DeepTearsheetPanel, StrategyEvolutionPanel } from "./StudioDeepDiagnostics";
import { StrategyDeploymentsLiveCard } from "./StrategyDeploymentsLiveCard";
import { V3RobustnessAndDeployPanel } from "./V3RobustnessAndDeployPanel";
import { TradeReplayDrawer, type BacktestTradeRecord } from "./TradeReplayDrawer";
import { briefToneClasses, parseStrategyBrief } from "./strategyBrief";
import {
  RANK_LABEL,
  asProfitFactor,
  asWinRate,
  calcDrawdowns,
  normalizeIntelTab,
  sliceCurve,
  summarizeRule,
  type EquityPt,
  type IntelTab,
  type TimeframeId,
  type VisibleIntelTab,
} from "./studioMetrics";
import { StudioMonthlyHeatmap } from "./StudioMonthlyHeatmap";
import { VersionTimeline, type VersionItem } from "./VersionTimeline";

type ChartMode = "equity" | "dd";
type TicketTab = "tune" | "deploy";

const RUN_STATUS_CN: Record<string, string> = {
  pending: "排队中",
  running: "运行中",
  completed: "已完成",
  failed: "已失败",
  stopped: "已停止",
};

/** A stored win rate in (0, 1] that the run's own trades cannot resolve to percent or fraction. */
const WIN_RATE_UNIT_UNKNOWN_HINT =
  "该回测记录的胜率单位无法判定（历史记录可能按 0–1 的比例存储），因此不展示数值";

export interface StrategyStudioViewProps {
  strategyId: string;
  strategyName?: string;
  latest: Record<string, unknown> | undefined;
  latestVersionId: string;
  versions: Record<string, unknown>[];
  backtests: Record<string, unknown>[];
  dryruns: Record<string, unknown>[];
  bindings?: WorkspaceBindingItem[];
  activities?: WorkspaceActivityItem[];
  readiness: Record<string, unknown> | undefined;
  initialTicketTab?: TicketTab;
  initialIntelTab?: IntelTab;
  onOpenCanvas: () => void;
  onOpenReadinessDrawer: () => void;
  onOpenRunsLedger?: (runId?: number | null) => void;
}

function ParamSliderRow({
  label,
  valueLabel,
  min,
  max,
  step,
  value,
  onChange,
  hint,
}: {
  label: string;
  valueLabel: string;
  min: number;
  max: number;
  step: number;
  value: number;
  onChange: (next: number) => void;
  hint?: string;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2 text-[12px]">
        <span className="font-medium text-text-2">{label}</span>
        <span className="tnum font-mono text-[12.5px] font-bold text-text">{valueLabel}</span>
      </div>
      <input
        type="range"
        aria-label={label}
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-1.5 w-full cursor-pointer rounded-full"
        style={{ accentColor: "var(--accent)" }}
      />
      {hint && <div className="font-mono text-[10.5px] text-text-3">{hint}</div>}
    </div>
  );
}

type LampTone = "good" | "warn" | "bad" | "idle";

function DiagnosticLamp({
  label,
  value,
  caption,
  tone,
  hint,
}: {
  label: string;
  value: string;
  caption: string;
  tone: LampTone;
  hint?: string;
}) {
  const dotClass =
    tone === "good"
      ? "bg-bull"
      : tone === "warn"
        ? "bg-warn"
        : tone === "bad"
          ? "bg-bear"
          : "bg-text-3/50";
  const valueClass =
    tone === "good"
      ? "text-bull"
      : tone === "bad"
        ? "text-bear"
        : "text-text";
  return (
    <div className="min-w-0 rounded-xl border border-border bg-surface px-2.5 py-2" title={hint}>
      <div className="flex items-center justify-between gap-1 text-[10.5px] text-text-3">
        <span className="truncate" title={label}>
          {label}
        </span>
        <span className="inline-flex shrink-0 items-center gap-1 font-mono text-[10px]">
          <span className={cn("size-1.5 rounded-full", dotClass, tone !== "idle" && "animate-pulse")} />
          <span className="hidden md:inline" title={caption}>
            {caption}
          </span>
        </span>
      </div>
      <div
        className={cn("tnum mt-1 font-mono text-[16px] font-bold leading-tight tracking-tight", valueClass)}
        title={tone === "idle" ? caption : undefined}
      >
        {value}
      </div>
    </div>
  );
}

export function StrategyStudioView({
  strategyId,
  strategyName,
  latest,
  latestVersionId,
  versions,
  backtests,
  dryruns,
  bindings = [],
  activities = [],
  readiness,
  initialTicketTab = "tune",
  initialIntelTab = "pipeline",
  onOpenCanvas,
  onOpenReadinessDrawer,
  onOpenRunsLedger,
}: StrategyStudioViewProps) {
  const qc = useQueryClient();
  const { notify } = useToast();
  const { market, meta } = useMarketScope();
  const { isLite } = useAppMode();
  const controlRun = useControlStrategyRun();
  const [briefCollapsed, setBriefCollapsed] = useState(false);

  const baseDsl = (latest?.rule_dsl as Record<string, unknown> | undefined) ?? null;
  const draftStorageKey = strategyId && latestVersionId ? `alphaloop-dsl-draft:${strategyId}:${latestVersionId}` : null;
  const [draftDsl, setDraftDsl] = useState<Record<string, unknown> | null>(() => {
    if (draftStorageKey && typeof window !== "undefined") {
      try {
        const raw = window.sessionStorage.getItem(draftStorageKey);
        if (raw) return JSON.parse(raw) as Record<string, unknown>;
      } catch {
        // ignore storage read error
      }
    }
    return baseDsl ? structuredClone(baseDsl) : null;
  });
  const [undoStack, setUndoStack] = useState<Array<Record<string, unknown>>>([]);
  const [redoStack, setRedoStack] = useState<Array<Record<string, unknown>>>([]);

  useEffect(() => {
    if (draftStorageKey && typeof window !== "undefined") {
      try {
        const raw = window.sessionStorage.getItem(draftStorageKey);
        if (raw) {
          const restored = JSON.parse(raw) as Record<string, unknown>;
          setDraftDsl(restored);
          setUndoStack([]);
          setRedoStack([]);
          return;
        }
      } catch {
        // ignore storage read error
      }
    }
    setDraftDsl(baseDsl ? structuredClone(baseDsl) : null);
    setUndoStack([]);
    setRedoStack([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latestVersionId, draftStorageKey]);

  const applyDraftDsl = (next: Record<string, unknown>) => {
    if (draftDsl) {
      setUndoStack((prev) => [...prev.slice(-29), structuredClone(draftDsl)]);
    }
    setRedoStack([]);
    setDraftDsl(next);
  };

  const handleUndoDsl = () => {
    if (undoStack.length === 0) return;
    const prevDsl = undoStack[undoStack.length - 1];
    if (draftDsl) {
      setRedoStack((r) => [...r.slice(-29), structuredClone(draftDsl)]);
    }
    setUndoStack((u) => u.slice(0, -1));
    setDraftDsl(prevDsl);
  };

  const handleRedoDsl = () => {
    if (redoStack.length === 0) return;
    const nextDsl = redoStack[redoStack.length - 1];
    if (draftDsl) {
      setUndoStack((u) => [...u.slice(-29), structuredClone(draftDsl)]);
    }
    setRedoStack((r) => r.slice(0, -1));
    setDraftDsl(nextDsl);
  };

  useEffect(() => {
    const onUndoKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "z") return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.shiftKey) {
        if (redoStack.length > 0) {
          e.preventDefault();
          handleRedoDsl();
        }
      } else if (undoStack.length > 0) {
        e.preventDefault();
        handleUndoDsl();
      }
    };
    window.addEventListener("keydown", onUndoKey);
    return () => window.removeEventListener("keydown", onUndoKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [undoStack, redoStack, draftDsl]);

  const dsl = draftDsl ?? baseDsl;
  const univCfg = (dsl?.universe ?? {}) as Record<string, unknown>;
  const riskCfg = (dsl?.risk ?? {}) as Record<string, unknown>;
  const baseUnivCfg = (baseDsl?.universe ?? {}) as Record<string, unknown>;
  const baseRiskCfg = (baseDsl?.risk ?? {}) as Record<string, unknown>;
  const isApexEngine = String(dsl?.engine_profile ?? "") === "apex_512_monster_4h";
  const isAdaptiveDnaEngine = String(dsl?.engine_profile ?? "") === "adaptive_dna_v3_1h";
  const isDynamicUniverse =
    isApexEngine ||
    isAdaptiveDnaEngine ||
    String(univCfg.mode ?? "") === "dynamic_screener" ||
    String(univCfg.mode ?? "") === "scanner_replay";
  const dynamicUniverseLabel = isAdaptiveDnaEngine
    ? "全币安 550+ 纯加密永续 · 自进化 7 引擎"
    : isApexEngine
      ? "全币安 500+ USDT 永续 · 动态扫描"
      : univCfg.top_k
        ? `全市场动态扫描 Top ${String(univCfg.top_k)}`
        : "全市场动态扫描";
  const explicitSymbols = useMemo(
    () => (Array.isArray(dsl?.symbols) ? (dsl.symbols as unknown[]).map(String).filter(Boolean) : []),
    [dsl],
  );
  const symbols = useMemo(
    () => (explicitSymbols.length > 0 ? explicitSymbols : meta.watchSymbols.slice(0, 5)),
    [explicitSymbols, meta.watchSymbols],
  );
  const { data: deploymentsData } = useStrategyDeployments();
  const linkedDeployments = useMemo(
    () => (deploymentsData?.deployments ?? []).filter((d) => d.strategy_id === strategyId),
    [deploymentsData, strategyId],
  );
  const activeDeployment = useMemo(
    () => linkedDeployments.find((d) => d.status === "active") ?? null,
    [linkedDeployments],
  );
  const pausedDeployment = useMemo(
    () => linkedDeployments.find((d) => d.status === "paused") ?? null,
    [linkedDeployments],
  );
  const activeDeploymentStatus: "active" | "paused" | null = activeDeployment
    ? "active"
    : pausedDeployment
      ? "paused"
      : null;

  // Backtest selection (default: latest run) + user-selectable A/B comparison baseline run
  const [selectedRunId, setSelectedRunId] = useState<number | null>(() => {
    const firstId = Number(backtests[0]?.id);
    return Number.isFinite(firstId) && firstId > 0 ? firstId : null;
  });
  const [compareRunId, setCompareRunId] = useState<number | null>(null);
  useEffect(() => {
    const firstId = Number(backtests[0]?.id);
    if (Number.isFinite(firstId) && firstId > 0) {
      setSelectedRunId((prev) =>
        prev != null && backtests.some((b) => Number(b.id) === prev) ? prev : firstId,
      );
    } else {
      setSelectedRunId(null);
    }
  }, [backtests]);

  const defaultPrevRunId = useMemo(() => {
    if (backtests.length < 2) return null;
    const alt = backtests.find((b) => Number(b.id) !== selectedRunId);
    const id = Number(alt?.id);
    return Number.isFinite(id) && id > 0 ? id : null;
  }, [backtests, selectedRunId]);

  const prevRunId = useMemo(() => {
    if (
      compareRunId != null &&
      compareRunId !== selectedRunId &&
      backtests.some((b) => Number(b.id) === compareRunId)
    ) {
      return compareRunId;
    }
    return defaultPrevRunId;
  }, [compareRunId, selectedRunId, backtests, defaultPrevRunId]);

  const { data: btDetailRaw, isLoading: btLoading } = useBacktestDetail(selectedRunId);
  const { data: prevDetailRaw } = useBacktestDetail(prevRunId);
  const btDetail = btDetailRaw as Record<string, unknown> | undefined;
  const prevDetail = prevDetailRaw as Record<string, unknown> | undefined;

  // Chart, Tab & Trade Replay Drawer States
  const [chartMode, setChartMode] = useState<ChartMode>("equity");
  const [tf, setTf] = useState<TimeframeId>("ALL");
  const [showPrevOverlay, setShowPrevOverlay] = useState(true);
  const [chartHover, setChartHover] = useState<EquityChartHover | null>(null);
  const [intelTab, setIntelTab] = useState<VisibleIntelTab>(() => normalizeIntelTab(initialIntelTab));
  const [ticketTab, setTicketTab] = useState<TicketTab>(initialTicketTab);
  const [showAllTrades, setShowAllTrades] = useState(false);
  const [showAdvancedRisk, setShowAdvancedRisk] = useState(false);
  const [replayTradeIdx, setReplayTradeIdx] = useState<number | null>(null);
  const [pollErrors, setPollErrors] = useState(0);
  const [confirmStopDryrunId, setConfirmStopDryrunId] = useState<string | null>(null);
  const [leftView, setLeftView] = useState<"blocks" | "params">("blocks");
  const [rightBottomTab, setRightBottomTab] = useState<"heatmap" | "compare" | "trades" | "tearsheet">("heatmap");
  const [deployDrawerOpen, setDeployDrawerOpen] = useState(initialTicketTab === "deploy");
  const deployDrawerRef = useRef<HTMLElement>(null);
  useDialogFocus(deployDrawerOpen, deployDrawerRef, () => setDeployDrawerOpen(false));

  useEffect(() => {
    setTicketTab(initialTicketTab);
    if (initialTicketTab === "deploy") setDeployDrawerOpen(true);
  }, [initialTicketTab]);
  useEffect(() => {
    setIntelTab(normalizeIntelTab(initialIntelTab));
  }, [initialIntelTab]);

  // Inline DSL validation (replaces dead-end Validation Tab)
  const validate = useValidateDSL();
  const [showValDetails, setShowValDetails] = useState(false);
  useEffect(() => {
    if (baseDsl && latestVersionId) {
      validate.mutate(baseDsl);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latestVersionId]);

  // Tactile Ticket Controls — two-way synced with draftDsl (Single Source of Truth!)
  const baseStopPct = Math.max(1, Math.min(30, Math.round(Math.abs(Number(baseRiskCfg.stoploss ?? -0.08)) * 100)));
  const baseSlots = Math.max(1, Math.min(30, Number(baseUnivCfg.max_open_trades ?? baseRiskCfg.max_open_trades ?? 5)));
  const stopPct = Math.max(1, Math.min(30, Math.round(Math.abs(Number(riskCfg.stoploss ?? -0.08)) * 100)));
  const slots = Math.max(1, Math.min(30, Number(univCfg.max_open_trades ?? riskCfg.max_open_trades ?? 5)));
  // Prioritize strategy's own DSL market / primary symbol before falling back to global market scope
  const strategyMarket = useMemo(() => {
    const uMkt = String(univCfg.market_id ?? "").toLowerCase();
    if (uMkt === "a_share" || uMkt === "hk_stock" || uMkt === "us_stock" || uMkt === "crypto") {
      return uMkt;
    }
    const rawSyms = Array.isArray(dsl?.symbols) ? (dsl.symbols as unknown[]).map(String) : [];
    if (rawSyms.length > 0) {
      return inferMarketFromSymbol(rawSyms[0]);
    }
    return market;
  }, [univCfg.market_id, dsl, market]);
  const isEquity = strategyMarket === "a_share" || strategyMarket === "us_stock" || strategyMarket === "hk_stock";
  const defaultCap = isEquity ? 100000 : 10000;
  const [capital, setCapital] = useState(defaultCap);
  const [capitalDraft, setCapitalDraft] = useState(() => String(defaultCap));
  const [stopPctDraft, setStopPctDraft] = useState(() => String(stopPct));
  const [slotsDraft, setSlotsDraft] = useState(() => String(slots));

  useEffect(() => {
    setCapital(defaultCap);
    setCapitalDraft(String(defaultCap));
  }, [defaultCap]);
  useEffect(() => {
    setCapitalDraft(String(capital));
  }, [capital]);
  useEffect(() => {
    setStopPctDraft(String(stopPct));
  }, [stopPct]);
  useEffect(() => {
    setSlotsDraft(String(slots));
  }, [slots]);
  useEffect(() => {
    if (validate.data && !validate.data.valid) {
      setShowAdvancedRisk(true);
      setShowValDetails(true);
    }
  }, [validate.data]);

  const setStopPct = (updater: number | ((v: number) => number)) => {
    if (!dsl) return;
    const nextVal = typeof updater === "function" ? updater(stopPct) : updater;
    const clamped = Math.max(2, Math.min(25, Math.round(nextVal)));
    const clone = structuredClone(dsl);
    clone.risk = { ...((clone.risk as Record<string, unknown>) ?? {}), stoploss: -Number((clamped / 100).toFixed(4)) };
    applyDraftDsl(clone);
  };

  const setSlots = (updater: number | ((v: number) => number)) => {
    if (!dsl) return;
    const nextVal = typeof updater === "function" ? updater(slots) : updater;
    const clamped = Math.max(1, Math.min(25, Math.round(nextVal)));
    const clone = structuredClone(dsl);
    clone.risk = { ...((clone.risk as Record<string, unknown>) ?? {}), max_open_trades: clamped };
    if (clone.universe && typeof clone.universe === "object") {
      clone.universe = { ...(clone.universe as Record<string, unknown>), max_open_trades: clamped };
    }
    applyDraftDsl(clone);
  };

  const dslDiffs = useMemo(() => computeDslDiffs(baseDsl, draftDsl), [baseDsl, draftDsl]);
  const paramsModified = dslDiffs.length > 0;
  const stakeAmount = Math.round(((capital * 0.99) / Math.max(1, slots)) * 100) / 100;

  // Auto-persist unsaved DSL draft in sessionStorage & guard browser reload when modified
  useEffect(() => {
    if (!draftStorageKey || typeof window === "undefined") return;
    try {
      if (paramsModified && draftDsl) {
        window.sessionStorage.setItem(draftStorageKey, JSON.stringify(draftDsl));
      } else {
        window.sessionStorage.removeItem(draftStorageKey);
      }
    } catch {
      // ignore quota errors
    }
  }, [draftStorageKey, paramsModified, draftDsl]);

  useEffect(() => {
    if (!paramsModified) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [paramsModified]);

  // Live Backtest Submission + Polling + Elapsed Timer
  const createVersion = useCreateVersion(strategyId);
  const [starting, setStarting] = useState(false);
  const [universeStarting, setUniverseStarting] = useState(false);
  const [message, setMessage] = useState("");
  const [messageTone, setMessageTone] = useState<"info" | "bear">("info");
  const [activeJob, setActiveJob] = useState<{
    commandId: string;
    status: string;
    startedAt: number;
    error?: string | null;
  } | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    if (!activeJob || ["succeeded", "completed", "failed", "cancelled", "timeout"].includes(activeJob.status)) {
      return;
    }
    setElapsedSec(Math.max(0, Math.floor((Date.now() - activeJob.startedAt) / 1000)));
    const t = window.setInterval(() => {
      setElapsedSec(Math.max(0, Math.floor((Date.now() - activeJob.startedAt) / 1000)));
    }, 1000);
    return () => window.clearInterval(t);
  }, [activeJob]);

  const refreshWorkspace = () => {
    void qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
    void qc.invalidateQueries({ queryKey: ["backtest", "list"] });
  };

  useEffect(() => {
    if (!activeJob) return;
    if (["succeeded", "completed", "failed", "cancelled", "timeout"].includes(activeJob.status)) return;
    let cancelled = false;
    const poll = async () => {
      try {
        const res = await api.get<{
          command_id: string;
          command_status: string;
          error_message?: string | null;
          backtest_run?: { id: number } | null;
        }>(`/api/v2/backtest/status/${activeJob.commandId}`);
        if (cancelled) return;
        setPollErrors(0);
        const st = res.command_status || "unknown";
        const runId = res.backtest_run?.id ?? null;
        setActiveJob((prev) => ({
          commandId: res.command_id,
          status: st,
          startedAt: prev?.startedAt ?? Date.now(),
          error: res.error_message,
        }));
        if (["succeeded", "completed"].includes(st)) {
          setMessageTone("info");
          setMessage(`回测已完成${runId ? ` (#${runId})` : ""}，主图已刷新。`);
          notify("回测已完成", runId ? `记录 #${runId}` : "结果已更新", "bull");
          if (runId != null) setSelectedRunId(runId);
          refreshWorkspace();
        } else if (["failed", "cancelled", "timeout"].includes(st)) {
          setMessageTone("bear");
          setMessage(`回测失败：${res.error_message || formatStatusCn(st)}`);
          notify("回测失败", res.error_message || formatStatusCn(st), "bear");
          refreshWorkspace();
        }
      } catch {
        if (!cancelled) {
          setPollErrors((c) => c + 1);
        }
      }
    };
    const timer = window.setInterval(() => void poll(), 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeJob, strategyId]);

  const buildEffectiveDsl = (): Record<string, unknown> | null => dsl;

  const handleSaveDraftVersion = async () => {
    if (!dsl || !paramsModified) return;
    try {
      const saved = (await createVersion.mutateAsync({
        rule_dsl: dsl,
        created_by: "web-studio-inline",
      })) as { version_no?: number } | undefined;
      if (draftStorageKey && typeof window !== "undefined") {
        try { window.sessionStorage.removeItem(draftStorageKey); } catch { /* ignore */ }
      }
      notify("策略新版本已保存", saved?.version_no ? `v${saved.version_no} 已生效` : "已生成新版本", "bull");
      refreshWorkspace();
    } catch (err) {
      notify("保存新版本失败", err instanceof Error ? err.message : "请检查规则参数", "bear");
    }
  };

  const handleStartBacktest = async () => {
    if (!latestVersionId || !dsl) return;
    setStarting(true);
    setMessage("");
    try {
      let targetVersionId = latestVersionId;
      const effectiveDsl = buildEffectiveDsl() ?? dsl;
      if (paramsModified) {
        const saved = (await createVersion.mutateAsync({
          rule_dsl: effectiveDsl,
          created_by: "web-studio",
        })) as { id?: string } | undefined;
        if (saved?.id) targetVersionId = saved.id;
        if (draftStorageKey && typeof window !== "undefined") {
          try { window.sessionStorage.removeItem(draftStorageKey); } catch { /* ignore */ }
        }
      }
      const res = await api.post<{ command_id: string; status: string }>(
        "/api/v2/backtest",
        backtestRequestBody({
          dsl: effectiveDsl,
          strategyVersionId: targetVersionId,
          symbols: symbols.length > 0 ? symbols : [meta.defaultSymbol],
          initialCapital: capital,
          maxOpenTrades: slots,
          stakeAmount,
        }),
      );
      setActiveJob({ commandId: res.command_id, status: res.status || "pending", startedAt: Date.now() });
      setMessageTone("info");
      setMessage(`回测已提交 (${res.command_id.slice(0, 8)} · ${formatStatusCn(res.status || "pending")})，正在实时追踪…`);
      notify("回测已提交", `ID: ${res.command_id.slice(0, 8)}`, "amber");
      refreshWorkspace();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "提交失败";
      setMessageTone("bear");
      setMessage(msg);
      notify("回测提交失败", msg, "bear");
    } finally {
      setStarting(false);
    }
  };

  const handleUniverseBacktest = async () => {
    if (!dsl) return;
    setUniverseStarting(true);
    setMessage("");
    try {
      const effectiveDsl = buildEffectiveDsl() ?? dsl;
      const res = await api.post<{
        backtest_run_id: number | null;
        universe_symbols: string[];
        source_mode?: string;
        metrics: Record<string, unknown>;
      }>("/api/v2/scanner/universe-backtest", {
        strategy_version_id: latestVersionId || undefined,
        dsl: effectiveDsl,
        mode: String(univCfg.mode ?? "dynamic_screener") as "dynamic_screener" | "scanner_replay",
        market_id: String(univCfg.market_id ?? market),
        sector_id: String(univCfg.sector_id ?? "all"),
        rank_by: String(univCfg.rank_by ?? "volume_surge"),
        top_k: Number(univCfg.top_k ?? 6),
        rebalance_interval: String(univCfg.rebalance_interval ?? "4h"),
        max_open_trades: slots,
        initial_capital: capital,
        stake_amount: stakeAmount,
        allow_offline_benchmark: false,
        persist: true,
      });
      if (res.backtest_run_id != null) setSelectedRunId(res.backtest_run_id);
      const srcMode = (res as { data_source_mode?: string; source_mode?: string }).data_source_mode ?? res.source_mode;
      const srcNote = srcMode === "offline_benchmark" ? " · 离线基准回退" : "";
      setMessageTone("info");
      setMessage(
        `全市场组合回测已完成 (#${res.backtest_run_id ?? "—"} · ${res.universe_symbols.length} 只 · 收益 ${formatSignedPct(numOrNull(res.metrics?.total_return), 2)}${srcNote})`,
      );
      notify("组合回测已完成", `#${res.backtest_run_id ?? "—"}${srcNote}`, "bull");
      refreshWorkspace();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "组合回测提交失败";
      setMessageTone("bear");
      setMessage(msg);
      notify("组合回测失败", msg, "bear");
    } finally {
      setUniverseStarting(false);
    }
  };

  // Equity curve & derived series
  const fullCurve = useMemo<EquityPt[]>(() => {
    const raw = (btDetail?.equity_curve ?? []) as Array<Record<string, unknown>>;
    return raw
      .map((p) => ({
        date: String(p.date ?? p.timestamp ?? ""),
        value: Number(p.value ?? p.equity ?? 0),
      }))
      .filter((p) => p.date && Number.isFinite(p.value));
  }, [btDetail]);

  const prevFullCurve = useMemo<EquityPt[]>(() => {
    const raw = (prevDetail?.equity_curve ?? []) as Array<Record<string, unknown>>;
    return raw
      .map((p) => ({
        date: String(p.date ?? p.timestamp ?? ""),
        value: Number(p.value ?? p.equity ?? 0),
      }))
      .filter((p) => p.date && Number.isFinite(p.value));
  }, [prevDetail]);

  const curve = useMemo(() => sliceCurve(fullCurve, tf), [fullCurve, tf]);
  const normCurve = useMemo(() => {
    if (curve.length < 2) return [];
    // ALL must agree with the run's headline total_return, which is measured against initial capital.
    const initialCapital = Number(btDetail?.initial_capital);
    const base =
      tf === "ALL" && Number.isFinite(initialCapital) && initialCapital > 0
        ? initialCapital
        : curve[0].value;
    if (!(base > 0)) return [];
    return curve.map((p) => ({ date: p.date, raw: p.value, nav: p.value / base }));
  }, [curve, tf, btDetail]);

  const ddVals = useMemo(() => calcDrawdowns(normCurve.map((p) => p.nav)), [normCurve]);
  // Deepest point of the displayed window; the run-level max_drawdown covers a different interval.
  const windowMaxDd = useMemo(
    () => (ddVals.length ? ddVals.reduce((m, v) => (v < m ? v : m), ddVals[0]) : null),
    [ddVals],
  );

  const primarySeriesData = useMemo(
    () => normCurve.map((p) => ({ date: p.date, value: (p.nav - 1) * 100 })),
    [normCurve]
  );
  const overlaySeriesData = useMemo(() => {
    if (!showPrevOverlay || prevFullCurve.length < 2) return [];
    const sliced = sliceCurve(prevFullCurve, tf);
    if (sliced.length < 2) return [];
    const prevInitial = Number(prevDetail?.initial_capital);
    const base =
      tf === "ALL" && Number.isFinite(prevInitial) && prevInitial > 0 ? prevInitial : sliced[0].value;
    if (!(base > 0)) return [];
    // The previous run keeps its own dates: both lines share the chart's time scale, so the
    // x positions are aligned by date instead of by array index.
    return sliced.map((p) => ({ date: p.date, value: (p.value / base - 1) * 100 }));
  }, [showPrevOverlay, prevFullCurve, tf, prevDetail]);
  const drawdownSeriesData = useMemo(
    () => normCurve.map((p, i) => ({ date: p.date, value: ddVals[i] ?? 0 })),
    [normCurve, ddVals]
  );

  // Headline Hero Stats (live-updated when hovering lightweight-charts v5!)
  const activeSummaryBt = backtests.find((b) => Number(b.id) === selectedRunId) ?? backtests[0];
  const resObj = (btDetail?.result ?? {}) as Record<string, unknown>;
  const alphaPct = resObj.alpha_pct as number | undefined;
  const benchPct = resObj.benchmark_return_pct as number | undefined;

  // A run that has not completed carries schema defaults (0 / 0.0), not metrics, and a
  // completed run with no closed trade has no ratio at all. Both must read as unknown.
  const btStatusRaw = btDetail?.status ?? activeSummaryBt?.status;
  const btStatus = typeof btStatusRaw === "string" ? btStatusRaw : null;
  const btTradesRaw = btDetail?.total_trades ?? activeSummaryBt?.total_trades;
  const btTradesNum =
    btTradesRaw != null && Number.isFinite(Number(btTradesRaw)) ? Number(btTradesRaw) : null;
  const btMetricsReady = btStatus === "completed" && btTradesNum != null && btTradesNum > 0;
  const btNotReadyCaption =
    btStatus == null
      ? "待回测"
      : btStatus === "completed"
      ? "无交易"
      : RUN_STATUS_CN[btStatus] ?? "未完成";
  const btNotReadyHint =
    btStatus == null
      ? "尚未选择已完成的回测，指标不可用"
      : btStatus !== "completed"
      ? `回测尚未完成（当前状态：${RUN_STATUS_CN[btStatus] ?? btStatus}），指标不可用`
      : btTradesNum == null
      ? "回测报告未返回交易笔数，指标不可用"
      : "回测没有产生任何已平仓交易，指标无定义";

  const hoveredPointIdx = useMemo(() => {
    // `dd` is index-aligned with normCurve too, so the underwater chart hovers the same point.
    const pt = chartHover?.points.primary ?? chartHover?.points.dd;
    if (!pt) return null;
    // Guard against a hover captured before the curve underneath it changed.
    return normCurve[pt.index]?.date === pt.date ? pt.index : null;
  }, [chartHover, normCurve]);

  const lastIdx = Math.max(0, normCurve.length - 1);
  // While the crosshair is on the chart, never fall back to another point.
  const activeIdx = chartHover ? hoveredPointIdx : lastIdx;
  const activePoint = activeIdx != null ? normCurve[activeIdx] : undefined;

  const displayReturnPct = useMemo(() => {
    if (chartHover) {
      return hoveredPointIdx != null ? (normCurve[hoveredPointIdx].nav - 1) * 100 : null;
    }
    if (normCurve.length >= 2 && tf !== "ALL") {
      return (normCurve[lastIdx].nav - 1) * 100;
    }
    if (!btMetricsReady) return null;
    const raw = btDetail?.total_return ?? activeSummaryBt?.total_return;
    return raw != null && Number.isFinite(Number(raw)) ? Number(raw) : null;
  }, [chartHover, hoveredPointIdx, normCurve, tf, lastIdx, btDetail, activeSummaryBt, btMetricsReady]);

  const displayEquity = activePoint ? activePoint.raw : null;
  const isPositive = displayReturnPct == null ? true : displayReturnPct >= 0;

  // Trades & CSV Export
  const trades = (btDetail?.trades ?? []) as Record<string, unknown>[];
  const exportTradesCsv = () => {
    if (!trades.length) return;
    const headers = ["pair", "side", "open_time", "close_time", "open_price", "close_price", "quantity", "profit", "profit_pct", "exit_reason"];
    const rows = trades.map((t) => headers.map((h) => JSON.stringify(t[h] ?? "")).join(","));
    const blob = new Blob([[headers.join(","), ...rows].join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `alphaloop-backtest-${selectedRunId ?? "run"}-trades.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Human-readable universe summary for cold-start onboarding
  const universeSummary = useMemo(() => {
    if (isApexEngine) {
      return `全币安 500+ USDT 永续 · 4h 冷币突醒 · 不锁定名单`;
    }
    const rankStr = univCfg.rank_by ? (RANK_LABEL[String(univCfg.rank_by)] ?? String(univCfg.rank_by)) : null;
    if (isDynamicUniverse) {
      return `${rankStr ?? "全市场动态筛选"} · Top-${String(univCfg.top_k ?? 10)} · 换仓 ${String(univCfg.rebalance_interval ?? "1h")}`;
    }
    return rankStr
      ? `${rankStr} · Top-${String(univCfg.top_k ?? 10)} · 换仓 ${String(univCfg.rebalance_interval ?? "1M")}`
      : `${symbols.slice(0, 4).join(", ")}${symbols.length > 4 ? ` 等 ${symbols.length} 只` : ""}`;
  }, [isApexEngine, isDynamicUniverse, univCfg, symbols]);

  // Readiness summary for right ticket deploy tab (unified pass/passed/healthy check)
  const computedReadiness = countPassedReadinessSummary(readiness);
  const readinessPassed = computedReadiness.passed;
  const readinessTotal = computedReadiness.total;
  const readinessPct = computedReadiness.pct;
  const readinessKnown = computedReadiness.known;

  const capPresets = isEquity ? [100000, 500000, 1000000] : [10000, 50000, 100000];
  const sharpeVal = btMetricsReady ? btDetail?.sharpe_ratio ?? activeSummaryBt?.sharpe_ratio : null;
  const mddVal = btMetricsReady ? btDetail?.max_drawdown ?? activeSummaryBt?.max_drawdown : null;
  const mddAbs = mddVal != null && Number.isFinite(Number(mddVal)) ? Math.abs(Number(mddVal)) : null;
  // A stored win rate in (0, 1] is either a genuine sub-1% reading or a legacy fraction the
  // run's own trades cannot decide between; such a value must not be printed.
  const wrAmbiguous =
    btMetricsReady &&
    (btDetail?.win_rate_unit_ambiguous === true ||
      (btDetail?.win_rate == null && activeSummaryBt?.win_rate_unit_ambiguous === true));
  const wrVal = btMetricsReady && !wrAmbiguous ? btDetail?.win_rate ?? activeSummaryBt?.win_rate : null;
  const pfState =
    btDetail != null && typeof btDetail.profit_factor_state === "string"
      ? (btDetail.profit_factor_state as string)
      : null;
  // A run that reports the state owns its own value; mixing in the summary would pair a
  // number with a state that describes a different one.
  const pfVal =
    pfState != null ? btDetail?.profit_factor : btDetail?.profit_factor ?? activeSummaryBt?.profit_factor;
  const currSym = strategyMarket === "a_share" ? "¥" : strategyMarket === "hk_stock" ? "HK$" : "$";
  const projectedEnd = displayReturnPct != null ? capital * (1 + displayReturnPct / 100) : null;
  const projectedProfit = displayReturnPct != null ? capital * (displayReturnPct / 100) : null;
  const projectedMaxLoss = mddVal != null ? -Math.abs(capital * (Number(mddVal) / 100)) : null;
  const projectedAlpha = alphaPct != null ? capital * (alphaPct / 100) : null;
  // The headline follows the chart window (or the hovered point) while max drawdown and alpha are
  // whole-run figures, so each row names the interval it actually measures.
  const projectedEndLabel = chartHover ? "悬停点模拟资产" : tf === "ALL" ? "历史模拟期末资产" : `${tf} 区间模拟期末资产`;
  const hasValidationIssue = Boolean(validate.data && (!validate.data.valid || validate.data.warning_count > 0));

  const patchDraftDsl = (updater: (clone: Record<string, unknown>) => void) => {
    if (!dsl) return;
    const clone = structuredClone(dsl);
    updater(clone);
    applyDraftDsl(clone);
  };

  const posPct = Math.max(
    2,
    Math.min(100, Math.round(Number(((dsl?.position_sizing ?? {}) as Record<string, unknown>).position_pct ?? 0.1) * 100)),
  );
  const leverage = Math.max(1, Math.min(10, Number(riskCfg.leverage ?? 1)));
  const entryRules = Array.isArray((dsl?.entry as Record<string, unknown> | undefined)?.rules)
    ? ((dsl?.entry as Record<string, unknown>).rules as Record<string, unknown>[])
    : [];
  const exitRules = Array.isArray((dsl?.exit as Record<string, unknown> | undefined)?.rules)
    ? ((dsl?.exit as Record<string, unknown>).rules as Record<string, unknown>[])
    : [];

  const annualizedPct = useMemo(() => {
    if (normCurve.length < 2) return null;
    const t0 = Date.parse(normCurve[0].date);
    const t1 = Date.parse(normCurve[normCurve.length - 1].date);
    const days = Number.isFinite(t0) && Number.isFinite(t1) ? (t1 - t0) / 86_400_000 : 0;
    const startNav = normCurve[0].nav;
    const endNav = normCurve[normCurve.length - 1].nav;
    // Annualizing a window shorter than a month produces meaningless figures.
    if (days < 30 || startNav <= 0 || endNav <= 0) return null;
    return (Math.pow(endNav / startNav, 365 / days) - 1) * 100;
  }, [normCurve]);

  if (isLite) {
    const lampValForRet = annualizedPct ?? displayReturnPct;
    const sharpeNum = sharpeVal != null && Number.isFinite(Number(sharpeVal)) ? Number(sharpeVal) : null;
    const mddNum = mddVal != null && Number.isFinite(Number(mddVal)) ? Math.abs(Number(mddVal)) : null;
    // Backend persists win_rate as PERCENT (0-100) — never rescale it here.
    const wrPctNum = wrVal != null && Number.isFinite(Number(wrVal)) ? Number(wrVal) : null;
    const pfNum = pfVal != null && Number.isFinite(Number(pfVal)) ? Number(pfVal) : null;

    return (
      <div className="relative flex h-full min-h-0 w-full flex-col overflow-y-auto bg-bg xl:overflow-hidden">
        <div className="flex min-h-0 flex-1 flex-col gap-3 p-3 lg:p-3.5 xl:flex-row xl:overflow-hidden">
          {/* LEFT 42%: Composer Logic Blocks / Parameter Sheet */}
          <section className="quant-card flex min-h-[380px] flex-col overflow-hidden rounded-2xl xl:min-h-0 xl:w-[42%] xl:shrink-0">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3.5 py-2.5">
              <div className="flex items-center gap-2">
                <Layers className="size-4 text-accent-text" />
                <span className="text-[13px] font-bold text-text">策略逻辑与参数</span>
                {paramsModified && (
                  <span className="rounded-full bg-accent-soft px-2 py-0.5 font-mono text-[10.5px] font-semibold text-accent-text">
                    未存改动 {dslDiffs.length}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                <SpringPillTabs
                  size="sm"
                  items={[
                    { id: "blocks", label: "积木视图" },
                    { id: "params", label: "参数表" },
                  ]}
                  value={leftView}
                  onChange={(v) => setLeftView(v as "blocks" | "params")}
                />
                <button
                  type="button"
                  onClick={onOpenCanvas}
                  title="在 16 节点画布中编辑"
                  className="inline-flex h-8 items-center gap-1 rounded-full border border-border bg-card px-2.5 text-[11.5px] font-semibold text-text-2 hover:border-border-hover hover:text-text"
                >
                  <Cpu className="size-3.5 text-accent-text" />
                  <span className="hidden 2xl:inline">画布</span>
                </button>
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-3.5">
              {leftView === "blocks" ? (
                <InteractiveLogicTree
                  draftDsl={dsl}
                  baseDsl={baseDsl}
                  symbols={symbols}
                  savingVersion={createVersion.isPending}
                  canUndo={undoStack.length > 0}
                  canRedo={redoStack.length > 0}
                  onUndo={handleUndoDsl}
                  onRedo={handleRedoDsl}
                  onChangeDsl={applyDraftDsl}
                  onResetDraft={() => {
                    setUndoStack([]);
                    setRedoStack([]);
                    setDraftDsl(baseDsl ? structuredClone(baseDsl) : null);
                  }}
                  onSaveAsVersion={() => void handleSaveDraftVersion()}
                  onOpenCanvas={onOpenCanvas}
                  compact
                />
              ) : (
                <div className="space-y-3.5">
                  {/* Group 1: Entry & Timeframe */}
                  <div className="space-y-3 rounded-xl border border-border bg-surface/45 p-3.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[12px] font-bold text-text">01 入场条件与周期</span>
                      <span className="font-mono text-[10.5px] text-text-3">{entryRules.length} 条入场规则</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {TIMEFRAME_OPTIONS.map((t) => (
                        <button
                          key={t}
                          type="button"
                          onClick={() => patchDraftDsl((c) => { c.timeframe = t; })}
                          className={cn(
                            "rounded-md px-2.5 py-1 font-mono text-[11.5px] font-semibold transition-colors",
                            String(dsl?.timeframe ?? "1d") === t
                              ? "bg-accent text-on-accent"
                              : "border border-border bg-card text-text-2 hover:text-text",
                          )}
                        >
                          {t}
                        </button>
                      ))}
                    </div>
                    {entryRules.length > 0 && (
                      <ul className="space-y-1.5 text-[11.5px] text-text-2">
                        {entryRules.slice(0, 6).map((r, i) => (
                          <li key={i} className="flex items-start gap-2 rounded-md bg-card px-2.5 py-1.5">
                            <span className="font-mono text-[10px] text-accent-text">{String(dsl?.entry && typeof dsl.entry === "object" ? (dsl.entry as Record<string, unknown>).logic ?? "AND" : "AND")}</span>
                            <span>{summarizeRule(r)}</span>
                          </li>
                        ))}
                        {entryRules.length > 6 && (
                          <li className="text-[11px] text-text-3">+{entryRules.length - 6} 条规则（切到积木视图查看全部）</li>
                        )}
                      </ul>
                    )}
                    {exitRules.length > 0 && (
                      <div className="border-t border-border pt-2 text-[11px] text-text-3">
                        出场：{exitRules.slice(0, 3).map((r) => summarizeRule(r)).join(" · ")}
                      </div>
                    )}
                  </div>

                  {/* Group 2: Position & Capital */}
                  <div className="space-y-3.5 rounded-xl border border-border bg-surface/45 p-3.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[12px] font-bold text-text">02 仓位与资金分配</span>
                      <span className="font-mono text-[11px] text-text-3">单槽 ≈ {currSym}{stakeAmount.toLocaleString()}</span>
                    </div>
                    <ParamSliderRow
                      label="假设投入本金"
                      valueLabel={`${currSym}${capital.toLocaleString()}`}
                      min={isEquity ? 10000 : 1000}
                      max={isEquity ? 5000000 : 1000000}
                      step={isEquity ? 10000 : 1000}
                      value={capital}
                      onChange={setCapital}
                      hint={`回测与模拟盘共用本金 · 结算币种 ${meta.settlement}`}
                    />
                    <ParamSliderRow
                      label="单仓资金占比"
                      valueLabel={`${posPct}%`}
                      min={2}
                      max={50}
                      step={1}
                      value={posPct}
                      onChange={(v) =>
                        patchDraftDsl((c) => {
                          c.position_sizing = {
                            ...((c.position_sizing as Record<string, unknown>) ?? { type: "fixed_pct" }),
                            position_pct: Number((v / 100).toFixed(2)),
                          };
                        })
                      }
                    />
                    <ParamSliderRow
                      label="并发持仓槽位"
                      valueLabel={`${slots} 只`}
                      min={1}
                      max={25}
                      step={1}
                      value={slots}
                      onChange={setSlots}
                    />
                    {!isEquity && (
                      <ParamSliderRow
                        label="杠杆倍数"
                        valueLabel={`${leverage}x`}
                        min={1}
                        max={10}
                        step={0.5}
                        value={leverage}
                        onChange={(v) =>
                          patchDraftDsl((c) => {
                            c.risk = { ...((c.risk as Record<string, unknown>) ?? {}), leverage: v };
                          })
                        }
                      />
                    )}
                  </div>

                  {/* Group 3: Take Profit / Stop Loss & Risk */}
                  <div className="space-y-3.5 rounded-xl border border-border bg-surface/45 p-3.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[12px] font-bold text-text">03 止盈止损与风控校验</span>
                      <span className="font-mono text-[10.5px] text-text-3">基线止损 -{baseStopPct}%</span>
                    </div>
                    <ParamSliderRow
                      label="单标的硬止损"
                      valueLabel={`-${stopPct}%`}
                      min={2}
                      max={25}
                      step={0.5}
                      value={stopPct}
                      onChange={setStopPct}
                    />

                    <div className="rounded-lg border border-border bg-card px-3 py-2.5">
                      <div className="flex items-center justify-between gap-2 text-[11.5px]">
                        <span className={cn("inline-flex items-center gap-1.5 font-semibold", validate.data?.valid ? "text-bull" : validate.data ? "text-bear" : "text-text-3")}>
                          {validate.isPending ? (
                            <RefreshCcw className="size-3.5 animate-spin" />
                          ) : validate.data?.valid ? (
                            <CheckCircle2 className="size-3.5" />
                          ) : validate.data ? (
                            <XCircle className="size-3.5" />
                          ) : (
                            <Shield className="size-3.5" />
                          )}
                          {validate.isPending
                            ? "规则校验中…"
                            : validate.data?.valid
                              ? `规则校验通过 (${validate.data.warning_count} 提示)`
                              : validate.data
                                ? `校验未通过 (${validate.data.error_count} 错误)`
                                : "尚未校验"}
                        </span>
                        <button
                          type="button"
                          onClick={() => dsl && validate.mutate(buildEffectiveDsl() ?? dsl)}
                          className="font-semibold text-accent-text hover:underline"
                        >
                          重新校验
                        </button>
                      </div>
                      {validate.data && !validate.data.valid && (
                        <ul className="mt-2 space-y-1 border-t border-border pt-2 text-[11px] text-bear">
                          {validate.data.errors.slice(0, 4).map((e, i) => (
                            <li key={i}>• {e.message}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>

          {/* RIGHT 58%: 5 Diagnostic Lamps + Dual Equity/Drawdown Chart + Research Tabs */}
          <section className="quant-card flex min-h-[620px] min-w-0 flex-1 flex-col overflow-hidden rounded-2xl xl:min-h-0">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="truncate text-[13.5px] font-bold text-text">策略表现与风险验证</span>
                  {selectedRunId != null && (
                    <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[10.5px] text-text-3">回测 #{selectedRunId}</span>
                  )}
                </div>
                <div className="truncate text-[11px] text-text-3">{universeSummary}</div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {prevRunId != null && normCurve.length >= 2 && (
                  <button
                    type="button"
                    onClick={() => setShowPrevOverlay((v) => !v)}
                    className={cn(
                      "h-7 rounded-full border px-2.5 text-[11px] font-semibold transition-colors",
                      showPrevOverlay
                        ? "border-accent/40 bg-accent-soft text-accent-text"
                        : "border-border bg-card text-text-2 hover:text-text",
                    )}
                  >
                    对比 #{prevRunId}
                  </button>
                )}
                <SpringPillTabs
                  size="sm"
                  items={[
                    { id: "3M", label: "3M" },
                    { id: "6M", label: "6M" },
                    { id: "1Y", label: "1Y" },
                    { id: "ALL", label: "ALL" },
                  ]}
                  value={tf}
                  onChange={(next) => {
                    setTf(next as TimeframeId);
                    setChartHover(null);
                  }}
                />
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto p-4">
              {/* 5 Tearsheet Diagnostic Lamps */}
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                <DiagnosticLamp
                  label={annualizedPct != null ? "年化 CAGR" : "区间收益"}
                  value={formatSignedPct(lampValForRet, annualizedPct != null ? 1 : 2)}
                  caption={
                    lampValForRet == null ? btNotReadyCaption : lampValForRet >= 10 ? "正期望" : lampValForRet >= 0 ? "微正" : "亏损"
                  }
                  tone={
                    lampValForRet == null ? "idle" : lampValForRet >= 10 ? "good" : lampValForRet >= 0 ? "warn" : "bad"
                  }
                />
                <DiagnosticLamp
                  label="夏普比率"
                  value={sharpeNum != null ? sharpeNum.toFixed(2) : "—"}
                  caption={sharpeNum == null ? btNotReadyCaption : sharpeNum >= 1.5 ? "优秀" : sharpeNum >= 1 ? "稳健" : sharpeNum >= 0 ? "偏弱" : "负夏普"}
                  tone={sharpeNum == null ? "idle" : sharpeNum >= 1 ? "good" : sharpeNum >= 0 ? "warn" : "bad"}
                />
                <DiagnosticLamp
                  label="最大回撤"
                  value={formatDrawdownPct(mddNum, 1)}
                  caption={mddNum == null ? btNotReadyCaption : mddNum <= 10 ? "低回撤" : mddNum <= 20 ? "可控" : "偏高"}
                  tone={mddNum == null ? "idle" : mddNum <= 10 ? "good" : mddNum <= 20 ? "warn" : "bad"}
                />
                <DiagnosticLamp
                  label="交易胜率"
                  value={wrVal != null ? asWinRate(wrVal, false) : "—"}
                  caption={
                    wrPctNum == null ? (wrAmbiguous ? "单位未知" : btNotReadyCaption) : wrPctNum >= 50 ? "较高" : wrPctNum >= 40 ? "正常" : "偏低"
                  }
                  tone={wrPctNum == null ? "idle" : wrPctNum >= 50 ? "good" : wrPctNum >= 40 ? "warn" : "bad"}
                  hint={wrAmbiguous ? WIN_RATE_UNIT_UNKNOWN_HINT : undefined}
                />
                <DiagnosticLamp
                  label="盈亏比 PF"
                  value={btMetricsReady ? asProfitFactor(pfVal, pfState) : "—"}
                  caption={
                    !btMetricsReady
                      ? btNotReadyCaption
                      : pfState === "unreported"
                      ? "报告未返回"
                      : pfNum == null
                      ? "无亏损交易"
                      : pfNum >= 1.5
                      ? "正期望"
                      : pfNum >= 1
                      ? "及格"
                      : "负期望"
                  }
                  tone={pfNum == null ? "idle" : pfNum >= 1.5 ? "good" : pfNum >= 1 ? "warn" : "bad"}
                />
              </div>

              {/* Main Equity + Underwater Drawdown */}
              <div className="mt-3 space-y-2">
                {btLoading && selectedRunId != null ? (
                  <div className="flex h-[268px] items-center justify-center rounded-xl border border-border bg-surface/50 text-[12.5px] text-text-2">
                    正在加载回测 #{selectedRunId} 净值与回撤…
                  </div>
                ) : normCurve.length < 2 ? (
                  <div className="flex h-[268px] flex-col items-center justify-center gap-2.5 rounded-xl border border-dashed border-border bg-surface/45 px-6 text-center">
                    <History className="size-6 text-accent-text" />
                    <div className="text-[14px] font-bold text-text">改左边参数，右边立即验证效果</div>
                    <p className="max-w-md text-[12px] leading-relaxed text-text-3">
                      当前覆盖 {universeSummary}。点击底部「启动回测」即可生成净值曲线、水下回撤、月度热力矩阵与逐笔买卖点复盘。
                    </p>
                    <button
                      type="button"
                      disabled={starting || !latestVersionId || !dsl || validate.data?.valid === false}
                      onClick={() => void handleStartBacktest()}
                      className="mt-1 inline-flex items-center gap-1.5 rounded-full border border-accent/40 bg-accent-soft px-4 py-1.5 text-[12px] font-semibold text-accent-text hover:bg-accent hover:text-on-accent disabled:opacity-45"
                    >
                      <Play className="size-3.5" />
                      立即运行首次回测
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="relative overflow-hidden rounded-xl border border-border bg-surface">
                      <div className="pointer-events-none absolute top-2 left-3 z-10 flex flex-wrap items-center gap-2 font-mono text-[10.5px]">
                        <span className={cn("inline-flex items-center gap-1 rounded bg-card/90 px-2 py-0.5 font-semibold", displayReturnPct == null ? "text-text-3" : isPositive ? "text-bull" : "text-bear")}>
                          {formatSignedPct(displayReturnPct)}
                        </span>
                        {chartHover && <span className="rounded bg-card/90 px-1.5 py-0.5 text-text-3">{chartHover.date}</span>}
                        {showPrevOverlay && prevRunId != null && <span className="rounded bg-card/90 px-1.5 py-0.5 text-accent-text">虚线 #{prevRunId}</span>}
                      </div>
                      <EquityChartV5
                        mode="equity"
                        primaryData={primarySeriesData}
                        overlayData={showPrevOverlay ? overlaySeriesData : []}
                        positive={isPositive}
                        height={206}
                        onHover={setChartHover}
                      />
                    </div>
                    <div className="relative overflow-hidden rounded-xl border border-border bg-surface">
                      <div className="pointer-events-none absolute top-1.5 right-[86px] left-3 z-10 flex items-center justify-between gap-2 whitespace-nowrap font-mono text-[10px]">
                        <span className="flex items-center gap-1 rounded bg-card/90 px-1.5 py-0.5 text-text-3">
                          <TrendingDown className="size-3 text-bear" />
                          水下回撤
                        </span>
                        <span className="rounded bg-card/90 px-1.5 py-0.5 text-bear tnum">
                          当前 {activeIdx != null ? formatDrawdownPct(ddVals[activeIdx], 2) : "—"} · 最深 {formatDrawdownPct(windowMaxDd, 2)}
                        </span>
                      </div>
                      <EquityChartV5 mode="dd" drawdownData={drawdownSeriesData} height={74} ddCompact />
                    </div>
                  </>
                )}
              </div>

              {/* Lower Research Tabs */}
              <div className="mt-3.5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <SpringPillTabs
                    size="sm"
                    items={[
                      { id: "heatmap", label: "月度热力" },
                      { id: "compare", label: `版本对比 (${versions.length})` },
                      { id: "trades", label: `成交明细 (${trades.length})` },
                      { id: "tearsheet", label: "深度体检" },
                    ]}
                    value={rightBottomTab}
                    onChange={(v) => setRightBottomTab(v as typeof rightBottomTab)}
                  />
                  {rightBottomTab === "trades" && trades.length > 0 && (
                    <button
                      type="button"
                      onClick={exportTradesCsv}
                      className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] text-accent-text hover:border-accent/50"
                    >
                      <Download className="size-3" />
                      CSV
                    </button>
                  )}
                </div>

                {rightBottomTab === "heatmap" && (
                  <StudioMonthlyHeatmap curve={fullCurve} initialCapital={Number(btDetail?.initial_capital)} />
                )}

                {rightBottomTab === "compare" && (
                  <RunCompareStrip
                    backtests={backtests}
                    selectedRunId={selectedRunId}
                    compareRunId={prevRunId}
                    onSelectCompareRun={(id) => {
                      setCompareRunId(id);
                      if (id != null) setShowPrevOverlay(true);
                    }}
                    versions={versions}
                  />
                )}

                {rightBottomTab === "trades" &&
                  (trades.length > 0 ? (
                    <div className="space-y-2">
                      <div className="text-[11px] text-text-3">点击任意成交行弹出 K 线买卖点复盘（共 {trades.length} 笔）</div>
                      <div className="max-h-[280px] overflow-auto rounded-xl border border-border bg-card">
                        <table className="w-full border-collapse text-left">
                          <thead className="sticky top-0 bg-surface">
                            <tr className="border-b border-border text-[11px] font-medium text-text-3">
                              <th className="py-2 pl-3 pr-2 font-medium">标的</th>
                              <th className="px-2 py-2 font-medium">退出原因</th>
                              <th
                                className="px-2 py-2 text-right font-medium"
                                title="回测账户金额；回测未记录计价币种，因此不带货币符号"
                              >
                                净收益
                              </th>
                              <th className="px-2 py-2 text-right font-medium">收益率</th>
                              <th className="py-2 pr-3 pl-2 text-right font-medium">复盘</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border/50">
                            {(showAllTrades ? trades : trades.slice(0, 30)).map((t, i) => {
                              const profitAbs = numOrNull(t.profit);
                              const profitPct = numOrNull(t.profit_pct);
                              const absTone = signedTone(profitAbs);
                              const pctTone = signedTone(profitPct);
                              return (
                                <tr
                                  key={i}
                                  onClick={() => setReplayTradeIdx(i)}
                                  className="cursor-pointer transition-colors hover:bg-accent-soft/40"
                                >
                                  <td className="py-2 pl-3 pr-2 font-mono text-[12px] font-semibold text-text">
                                    {String(t.symbol ?? t.pair ?? "—")}
                                  </td>
                                  <td className="px-2 py-2 text-[11.5px] text-text-2">
                                    {formatExitReasonCn(String(t.exit_reason ?? ""))}
                                  </td>
                                  <td
                                    className={cn(
                                      "tnum px-2 py-2 text-right font-mono text-[12px] font-bold",
                                      absTone === "bull" ? "text-bull" : absTone === "bear" ? "text-bear" : "text-text-2",
                                    )}
                                  >
                                    {formatSignedCurrency(profitAbs, "", 2)}
                                  </td>
                                  <td
                                    className={cn(
                                      "tnum px-2 py-2 text-right font-mono text-[12px] font-bold",
                                      pctTone === "bull" ? "text-bull" : pctTone === "bear" ? "text-bear" : "text-text-2",
                                    )}
                                  >
                                    {formatSignedPct(profitPct, 2)}
                                  </td>
                                  <td className="py-2 pr-3 pl-2 text-right">
                                    <CandlestickChart className="ml-auto size-3.5 text-accent-text" />
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                      {trades.length > 30 && (
                        <button
                          type="button"
                          onClick={() => setShowAllTrades((v) => !v)}
                          className="text-[11.5px] font-semibold text-accent-text hover:underline"
                        >
                          {showAllTrades ? "收起列表" : `展开全部 ${trades.length} 笔`}
                        </button>
                      )}
                    </div>
                  ) : (
                    <EmptyState compact icon={<History />} title="暂无成交明细" description="运行回测后，点击成交行即可联动 K 线买卖点复盘。" />
                  ))}

                {rightBottomTab === "tearsheet" && (
                  <div className="space-y-4">
                    <DeepTearsheetPanel resultObj={resObj} curve={fullCurve} selectedRunId={selectedRunId} />
                    <V3RobustnessAndDeployPanel
                      strategyId={strategyId}
                      strategyVersionId={latestVersionId}
                      strategyName={strategyName ?? "未命名策略"}
                      dsl={dsl}
                      symbols={isDynamicUniverse ? [] : symbols}
                      timeframe={String(dsl?.timeframe ?? "1d")}
                      initialCapital={capital}
                      existingDeploymentCount={linkedDeployments.length}
                    />
                  </div>
                )}
              </div>
            </div>
          </section>
        </div>

        {/* Fixed Bottom Lifecycle Bar: Run Backtest -> Paper Deploy -> Live Readiness */}
        <footer className="sticky bottom-0 z-20 flex flex-wrap items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5 shadow-card">
          <div className="flex flex-wrap items-center gap-2.5">
            <div
              role="radiogroup"
              aria-label="运行模式"
              className="flex items-center rounded-[10px] border border-border bg-surface p-[3px]"
            >
              {(
                [
                  { id: "tune", label: "回测" },
                  { id: "deploy", label: "模拟运行" },
                ] as const
              ).map((item) => {
                const active = item.id === "deploy" ? deployDrawerOpen : !deployDrawerOpen;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => {
                      if (item.id === "deploy") {
                        setTicketTab("deploy");
                        setDeployDrawerOpen(true);
                      } else {
                        setDeployDrawerOpen(false);
                        setTicketTab("tune");
                      }
                    }}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-[7px] px-3 py-1 text-[12px] font-semibold transition-colors",
                      active ? "bg-nav-sel text-accent-text shadow-card" : "text-text-2 hover:text-text",
                    )}
                  >
                    {item.label}
                    {item.id === "deploy" && activeDeploymentStatus && (
                      <span
                        className={cn(
                          "size-1.5 rounded-full",
                          activeDeploymentStatus === "active" ? "animate-pulse bg-bull" : "bg-warn",
                        )}
                      />
                    )}
                  </button>
                );
              })}
            </div>

            {paramsModified && (
              <button
                type="button"
                disabled={createVersion.isPending}
                onClick={() => void handleSaveDraftVersion()}
                className="inline-flex items-center gap-1 rounded-lg border border-accent/35 bg-accent-soft px-2.5 py-1.5 text-[11.5px] font-semibold text-accent-text hover:opacity-90"
              >
                保存 v 新版本 ({dslDiffs.length})
              </button>
            )}

            <div className="min-w-[160px] flex-1 text-[11.5px]">
              {activeJob && !["succeeded", "completed", "failed", "cancelled", "timeout"].includes(activeJob.status) ? (
                <span className="inline-flex items-center gap-1.5 text-accent-text">
                  <RefreshCcw className="size-3 animate-spin" />
                  引擎计算中 · 已耗时 {elapsedSec}s
                  {message && <span className="ml-1.5 text-text-3">{message}</span>}
                  {pollErrors >= 2 && <span className="text-warn">(网络重试 {pollErrors} 次)</span>}
                </span>
              ) : message ? (
                <span className={messageTone === "bear" ? "text-bear" : "text-bull"}>{message}</span>
              ) : validate.data?.valid === false ? (
                <span className="text-bear">规则存在校验错误，请先在左侧「参数表」修正</span>
              ) : (
                <span className="text-text-3">
                  本金 {currSym}{capital.toLocaleString()} · {slots} 槽 · 止损 -{stopPct}%
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={starting || !latestVersionId || !dsl || validate.data?.valid === false}
              title={validate.data?.valid === false ? "规则校验未通过，请先修正错误后再启动回测" : undefined}
              onClick={() => void handleStartBacktest()}
              className="quant-btn-primary inline-flex h-9 items-center gap-1.5 rounded-[10px] px-4 text-[12.5px] font-semibold disabled:cursor-not-allowed disabled:opacity-45"
            >
              <History className="size-3.5" />
              {starting ? "提交中…" : "启动回测"}
            </button>
            <button
              type="button"
              onClick={() => {
                setTicketTab("deploy");
                setDeployDrawerOpen(true);
              }}
              className={cn(
                "inline-flex h-9 items-center gap-1.5 rounded-[10px] border px-3.5 text-[12.5px] font-semibold transition-colors",
                activeDeployment
                  ? "border-bull/45 bg-bull-soft text-bull hover:opacity-90"
                  : "border-accent/45 bg-accent-soft text-accent-text hover:bg-accent hover:text-on-accent",
              )}
            >
              {activeDeployment ? (
                <>
                  <span className="size-2 animate-pulse rounded-full bg-bull" />
                  模拟运行中 (#{activeDeployment.id})
                </>
              ) : (
                <>
                  <ArrowRight className="size-3.5" />
                  投入模拟盘
                </>
              )}
            </button>
            <button
              type="button"
              onClick={onOpenReadinessDrawer}
              className="inline-flex h-9 items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3.5 text-[12.5px] font-semibold text-text-2 transition-colors hover:border-border-hover hover:text-text"
            >
              <Shield className="size-3.5 text-bull" />
              申请实盘托管
            </button>
          </div>
        </footer>

        {/* Deploy & Paper Trading Slide-over Drawer */}
        <AnimatePresence>
          {deployDrawerOpen && (
            <>
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.18 }}
                onClick={() => setDeployDrawerOpen(false)}
                className="fixed inset-0 z-40 bg-black/60"
              />
              <motion.aside
                ref={deployDrawerRef}
                role="dialog"
                aria-modal="true"
                aria-label="模拟托管与上线配置"
                tabIndex={-1}
                initial={{ x: "100%" }}
                animate={{ x: 0 }}
                exit={{ x: "100%" }}
                transition={{ type: "spring", stiffness: 380, damping: 36 }}
                className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[480px] flex-col border-l border-border bg-card shadow-elevated outline-none"
              >
                <div className="flex items-center justify-between border-b border-border px-4 py-3">
                  <div>
                    <div className="text-[14px] font-bold text-text">模拟托管与上线配置</div>
                    <div className="text-[11.5px] text-text-3">部署直连模拟撮合 · 配置资金池 · 查看 72h 准入门禁</div>
                  </div>
                  <button
                    type="button"
                    aria-label="关闭模拟托管面板"
                    onClick={() => setDeployDrawerOpen(false)}
                    className="grid size-8 place-items-center rounded-lg border border-border bg-surface text-text-2 hover:text-text"
                  >
                    <X className="size-4" />
                  </button>
                </div>

                <div className="flex-1 space-y-4 overflow-y-auto p-4">
                  <StrategyDeploymentsLiveCard strategyId={strategyId} compact />

                  <V3RobustnessAndDeployPanel
                    compact
                    strategyId={strategyId}
                    strategyVersionId={latestVersionId}
                    strategyName={strategyName ?? "未命名策略"}
                    dsl={dsl}
                    symbols={isDynamicUniverse ? [] : symbols}
                    timeframe={String(dsl?.timeframe ?? "1h")}
                    initialCapital={capital}
                    existingDeploymentCount={linkedDeployments.length}
                  />

                  <div className="rounded-xl border border-border bg-surface/60 p-3">
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="font-semibold text-text">实盘准入门禁</span>
                      <span className="tnum font-mono font-bold text-accent-text">
                        {readinessKnown ? `${readinessPassed}/${readinessTotal}` : "—"}
                      </span>
                    </div>
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-card">
                      <div
                        className="h-full rounded-full transition-[width] duration-500"
                        style={{
                          width: `${readinessKnown ? readinessPct : 0}%`,
                          background: readinessPct >= 80 ? "var(--bull)" : "var(--accent)",
                        }}
                      />
                    </div>
                    <div className="mt-2.5 flex items-center justify-between">
                      <span className="text-[11px] text-text-3">72h 观察期与系统门禁</span>
                      <button
                        type="button"
                        onClick={onOpenReadinessDrawer}
                        className="text-[11.5px] font-semibold text-accent-text hover:underline"
                      >
                        {readinessKnown ? `查看全部 ${readinessTotal} 项 →` : "查看门禁详情 →"}
                      </button>
                    </div>
                  </div>

                  <StrategyBindingsPanel
                    strategyId={strategyId}
                    latestVersionId={latestVersionId}
                    bindings={bindings}
                  />

                  <PublishFlow
                    version={
                      latest
                        ? {
                            id: latestVersionId,
                            version_no: Number(latest.version_no ?? 0),
                            status: String(latest.status ?? "draft"),
                          }
                        : null
                    }
                    dslSymbols={isDynamicUniverse ? [] : symbols}
                    isDynamicUniverse={isDynamicUniverse}
                    universeLabel={dynamicUniverseLabel}
                    activeDeploymentStatus={activeDeploymentStatus}
                    initialWallet={capital}
                    maxOpenTrades={slots}
                    currencySymbol={currSym}
                    onGoto={() => {
                      setLeftView("params");
                      setShowAdvancedRisk(true);
                      setShowValDetails(true);
                    }}
                  />

                  {dryruns.length > 0 && (
                    <div className="space-y-1.5 border-t border-border pt-3">
                      <div className="text-[11.5px] font-semibold text-text-2">历史遗留模拟进程 ({dryruns.length})</div>
                      {dryruns.slice(0, 6).map((dr) => {
                        const idStr = String(dr.id ?? "");
                        const st = String(dr.status ?? "").toLowerCase();
                        const isRunning = st === "running" || st === "pending";
                        const isPaused = st === "paused" || st === "stopped";
                        const confirmingStop = confirmStopDryrunId === idStr;
                        return (
                          <div
                            key={idStr}
                            className="flex items-center justify-between gap-2 rounded-lg border border-border bg-surface px-2.5 py-2 font-mono text-[11.5px]"
                          >
                            <div className="min-w-0">
                              <span className="font-semibold text-text">#{idStr.slice(0, 8)}</span>
                              <span className="ml-2 font-sans font-medium" style={{ color: statusTone(st) }}>
                                {formatStatusCn(st)}
                              </span>
                            </div>
                            <div className="flex shrink-0 items-center gap-1.5">
                              {isRunning && !confirmingStop && (
                                <>
                                  <button
                                    type="button"
                                    disabled={controlRun.isPending}
                                    aria-label={`暂停模拟进程 #${idStr.slice(0, 8)}`}
                                    onClick={() =>
                                      controlRun.mutate(
                                        { runId: idStr, action: "pause" },
                                        { onError: (e) => notify("暂停失败", e instanceof Error ? e.message : "请重试", "bear") },
                                      )
                                    }
                                    className="grid size-7 place-items-center rounded-full border border-border bg-card text-text-2 hover:text-text"
                                  >
                                    <Pause className="size-3" />
                                  </button>
                                  <button
                                    type="button"
                                    disabled={controlRun.isPending}
                                    aria-label={`停止模拟进程 #${idStr.slice(0, 8)}`}
                                    onClick={() => setConfirmStopDryrunId(idStr)}
                                    className="grid size-7 place-items-center rounded-full border border-border bg-card text-bear hover:bg-bear-soft"
                                  >
                                    <Square className="size-3" />
                                  </button>
                                </>
                              )}
                              {isRunning && confirmingStop && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => setConfirmStopDryrunId(null)}
                                    className="rounded-full px-2 py-1 font-sans text-[11px] text-text-3 hover:text-text"
                                  >
                                    取消
                                  </button>
                                  <button
                                    type="button"
                                    disabled={controlRun.isPending}
                                    onClick={() => {
                                      controlRun.mutate({ runId: idStr, action: "stop" });
                                      setConfirmStopDryrunId(null);
                                    }}
                                    className="rounded-full bg-bear px-2.5 py-1 font-sans text-[11px] font-semibold text-on-bear"
                                  >
                                    确认停止
                                  </button>
                                </>
                              )}
                              {isPaused && (
                                <button
                                  type="button"
                                  disabled={controlRun.isPending}
                                  aria-label={`恢复模拟进程 #${idStr.slice(0, 8)}`}
                                  onClick={() =>
                                    controlRun.mutate(
                                      { runId: idStr, action: "resume" },
                                      { onError: (e) => notify("恢复失败", e instanceof Error ? e.message : "请重试", "bear") },
                                    )
                                  }
                                  className="grid size-7 place-items-center rounded-full border border-border bg-card text-bull hover:bg-bull-soft"
                                >
                                  <Play className="size-3" />
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </motion.aside>
            </>
          )}
        </AnimatePresence>

        <TradeReplayDrawer
          trades={trades as BacktestTradeRecord[]}
          activeIndex={replayTradeIdx}
          timeframe={String(dsl?.timeframe ?? "1d")}
          stopLossPct={stopPct}
          onSelectIndex={setReplayTradeIdx}
          onClose={() => setReplayTradeIdx(null)}
        />
      </div>
    );
  }

  const strategyBrief = String(
    (draftDsl?.metadata as Record<string, unknown> | undefined)?.description ??
      (baseDsl?.metadata as Record<string, unknown> | undefined)?.description ??
      ""
  ).trim();
  const briefSections = parseStrategyBrief(strategyBrief);

  return (
    <div className="quant-canvas flex h-full min-h-0 w-full flex-col gap-3.5 p-3.5 font-sans lg:p-4 xl:flex-row">
      {/* ================= CENTER RESEARCH CANVAS (Elevated Porcelain/Obsidian Sheet over Quant Grid) ================= */}
      <div className="quant-card min-w-0 flex-1 overflow-y-auto rounded-2xl">
        {briefSections.length > 0 && (
          <section className="border-b border-border bg-surface/40">
            <div className="flex items-center justify-between gap-2 px-6 py-2">
              <div className="flex min-w-0 items-center gap-2 text-[12px] text-text-2">
                <span className="font-semibold text-text">策略说明</span>
                {briefCollapsed && (
                  <span className="truncate text-text-3">
                    {briefSections[0]?.body}
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => setBriefCollapsed((v) => !v)}
                className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium text-text-3 transition-colors hover:bg-surface hover:text-text"
              >
                {briefCollapsed ? (
                  <>
                    <span>展开</span>
                    <ChevronDown className="size-3.5" />
                  </>
                ) : (
                  <>
                    <span>收起</span>
                    <ChevronUp className="size-3.5" />
                  </>
                )}
              </button>
            </div>
            {!briefCollapsed && (
              <div
                className={cn(
                  "grid border-t border-border/60 divide-y divide-border/60",
                  briefSections.length >= 3
                    ? "md:grid-cols-3 md:divide-x md:divide-y-0"
                    : briefSections.length === 2
                      ? "md:grid-cols-2 md:divide-x md:divide-y-0"
                      : "grid-cols-1",
                )}
              >
                {briefSections.map((sec) => (
                  <div key={sec.key} className="px-6 py-3">
                    <span
                      className={cn(
                        "inline-flex items-center rounded border px-1.5 py-[1px] text-[10.5px] font-semibold leading-tight",
                        briefToneClasses(sec.tone),
                      )}
                    >
                      {sec.label}
                    </span>
                    <p className="mt-1.5 text-[12.5px] leading-[1.6] text-text-2">
                      {sec.body}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}
        {/* Top Hero Return + Interactive TradingView Lightweight Charts v5 */}
        <section className="border-b border-border px-6 py-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="text-[12px] font-medium text-text-3">
                {chartMode === "dd" ? "历史水下回撤深度" : "策略历史累计收益率"}
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-3">
                {displayReturnPct != null ? (
                  <AnimatedNumber
                    value={displayReturnPct}
                    decimals={2}
                    showSign
                    suffix="%"
                    className={cn(
                      "font-display text-[40px] font-bold leading-none tracking-[-0.035em]",
                      isPositive ? "text-bull" : "text-bear",
                    )}
                  />
                ) : (
                  <span className="font-display text-[30px] font-bold leading-none tracking-[-0.03em] text-text-3">
                    {chartHover ? "—" : "尚未回测"}
                  </span>
                )}
                {displayEquity != null && (
                  <span className="tnum font-display text-[14.5px] font-semibold text-text">
                    净值 {displayEquity.toLocaleString(undefined, { maximumFractionDigits: 0 })} {meta.settlement}
                  </span>
                )}
                {alphaPct != null && (
                  <span
                    className={cn(
                      "tnum rounded-full px-2.5 py-0.5 text-[12px] font-semibold",
                      signedTone(alphaPct, 1) === "bull"
                        ? "bg-bull-soft text-bull"
                        : signedTone(alphaPct, 1) === "bear"
                          ? "bg-bear-soft text-bear"
                          : "bg-surface text-text-2",
                    )}
                  >
                    全回测超额收益 {formatSignedPct(alphaPct, 1)}
                  </span>
                )}
              </div>
              <div className="tnum mt-1.5 text-[12.5px] text-text-3">
                {normCurve.length >= 2 ? (
                  chartHover ? (
                    <>
                      {chartHover.date} 该点水下回撤{" "}
                      <span className="font-semibold text-bear">
                        {activeIdx != null ? formatDrawdownPct(ddVals[activeIdx], 2) : "—"}
                      </span>
                      {benchPct != null ? `，全回测基准 ${formatSignedPct(benchPct, 2)}` : ""}
                    </>
                  ) : (
                    <>
                      区间 {normCurve[0].date.slice(0, 10)} 至 {normCurve[normCurve.length - 1].date.slice(0, 10)}
                      {selectedRunId != null ? `（记录 #${selectedRunId}）` : ""}
                    </>
                  )
                ) : (
                  "点击下方或右侧「启动回测」，立即解锁实时交互曲线、深度归因报告与金额试算"
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {prevRunId != null && chartMode === "equity" && (
                <button
                  type="button"
                  onClick={() => setShowPrevOverlay((v) => !v)}
                  className={cn(
                    "h-8 rounded-full border px-3 text-[12px] font-semibold transition-colors",
                    showPrevOverlay
                      ? "border-accent/40 bg-accent-soft text-accent-text"
                      : "border-border bg-card text-text-2 hover:bg-surface hover:text-text",
                  )}
                >
                  对比 #{prevRunId}
                </button>
              )}
              <SpringPillTabs
                size="sm"
                items={[
                  { id: "equity", label: "净值曲线" },
                  { id: "dd", label: "水下回撤" },
                ]}
                value={chartMode}
                onChange={setChartMode}
              />
            </div>
          </div>

          {/* Real TradingView Lightweight Charts v5 Canvas OR Friendly Cold-Start Onboarding */}
          <div className="mt-4">
            {btLoading && selectedRunId != null ? (
              <div className="flex h-[300px] items-center justify-center rounded-xl bg-surface/60 text-[13px] font-medium text-text-2">
                正在加载回测 #{selectedRunId} 净值数据…
              </div>
            ) : normCurve.length < 2 ? (
              <div className="flex h-[268px] flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border bg-surface/45 px-6 text-center">
                <div className="grid size-11 place-items-center rounded-2xl bg-accent-soft text-accent-text">
                  <History className="size-5" />
                </div>
                <div className="max-w-md space-y-1">
                  <div className="font-display text-[16px] font-bold text-text">准备好验证这套策略了吗？</div>
                  <div className="text-[13px] leading-relaxed text-text-2">
                    当前策略覆盖 <span className="font-semibold text-text">{universeSummary}</span>，运行一次历史回测即可查看净值曲线、回撤修复周期与逐笔归因明细。
                  </div>
                </div>
                <button
                  type="button"
                  disabled={starting || !latestVersionId || !dsl}
                  onClick={() => void handleStartBacktest()}
                  className="quant-btn-primary mt-1 inline-flex h-10 items-center gap-2 rounded-full px-5 text-[13px] font-semibold disabled:opacity-45"
                >
                  <History className="size-4" />
                  {starting ? "提交回测中…" : "立即跑一次历史回测"}
                </button>
              </div>
            ) : (
              <>
                <EquityChartV5
                  mode={chartMode}
                  primaryData={primarySeriesData}
                  overlayData={showPrevOverlay ? overlaySeriesData : []}
                  drawdownData={drawdownSeriesData}
                  positive={isPositive}
                  height={308}
                  onHover={setChartHover}
                />

                {/* Spring Timeframe Pills + Deep Report & Ledger Links */}
                <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
                  <SpringPillTabs
                    size="sm"
                    items={[
                      { id: "3M", label: "近3月" },
                      { id: "6M", label: "近6月" },
                      { id: "1Y", label: "近1年" },
                      { id: "ALL", label: "全部" },
                    ]}
                    value={tf}
                    onChange={(next) => {
                      setTf(next);
                      setChartHover(null);
                    }}
                  />
                  {selectedRunId != null && (
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={() => setIntelTab("tearsheet")}
                        className="inline-flex items-center gap-1 text-[12.5px] font-semibold text-accent-text hover:underline"
                      >
                        查看完整绩效报告
                        <ArrowRight className="size-3.5" />
                      </button>
                      {onOpenRunsLedger && (
                        <button
                          type="button"
                          onClick={() => onOpenRunsLedger(selectedRunId)}
                          className="text-[12px] font-medium text-text-3 hover:text-text"
                        >
                          在账本中打开
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>

          {/* Hairline-Divided 4-Metric Institutional Strip */}
          <div className="mt-4 grid grid-cols-2 divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface/50 sm:grid-cols-4 sm:divide-x sm:divide-y-0">
            <div className="px-4 py-3">
              <WarmTooltip content="夏普比率：每承担 1 单位波动风险换取的超额收益。一般 >1.0 较稳健，>2.0 为优秀。">
                <span tabIndex={0} className="inline-block cursor-help text-[11.5px] text-text-3 underline decoration-dotted underline-offset-4">夏普比率</span>
              </WarmTooltip>
              <div
                className="tnum mt-1 font-display text-[18px] font-bold text-text"
                title={sharpeVal == null ? btNotReadyHint : undefined}
              >
                {sharpeVal != null ? Number(sharpeVal).toFixed(2) : "—"}
              </div>
            </div>
            <div className="px-4 py-3">
              <WarmTooltip content="最大回撤：历史净值从阶段最高点回落到最低点的最大跌幅，用来衡量最坏情况下的心理与资金承受力。">
                <span tabIndex={0} className="inline-block cursor-help text-[11.5px] text-text-3 underline decoration-dotted underline-offset-4">最大回撤</span>
              </WarmTooltip>
              <div
                className={cn(
                  "tnum mt-1 font-display text-[18px] font-bold",
                  mddAbs == null ? "text-text-3" : "text-bear"
                )}
                title={mddAbs == null ? btNotReadyHint : undefined}
              >
                {formatDrawdownPct(mddAbs, 1)}
              </div>
            </div>
            <div className="px-4 py-3">
              <WarmTooltip content="交易胜率：盈利平仓笔数占总平仓笔数的比例。趋势策略常为 35%–50%，需配合盈亏比一起看。">
                <span tabIndex={0} className="inline-block cursor-help text-[11.5px] text-text-3 underline decoration-dotted underline-offset-4">交易胜率</span>
              </WarmTooltip>
              <div
                className="tnum mt-1 font-display text-[18px] font-bold text-text"
                title={wrVal == null ? (wrAmbiguous ? WIN_RATE_UNIT_UNKNOWN_HINT : btNotReadyHint) : undefined}
              >
                {wrVal != null ? asWinRate(wrVal, false) : "—"}
              </div>
            </div>
            <div className="px-4 py-3">
              <WarmTooltip content="盈亏比（Profit Factor）：总盈利额除以总亏损额。>1.5 表示策略长期具备正期望值。">
                <span tabIndex={0} className="inline-block cursor-help text-[11.5px] text-text-3 underline decoration-dotted underline-offset-4">盈亏比</span>
              </WarmTooltip>
              <div
                className="tnum mt-1 font-display text-[18px] font-bold text-text"
                title={
                  !btMetricsReady
                    ? btNotReadyHint
                    : pfState === "unreported"
                    ? "回测报告未返回盈亏比"
                    : undefined
                }
              >
                {btMetricsReady ? asProfitFactor(pfVal, pfState) : "—"}
              </div>
            </div>
          </div>

          {/* Side-by-Side A/B Run Comparison + Version DSL Diff */}
          <RunCompareStrip
            backtests={backtests}
            selectedRunId={selectedRunId}
            compareRunId={prevRunId}
            onSelectCompareRun={(id) => {
              setCompareRunId(id);
              if (id != null) setShowPrevOverlay(true);
            }}
            versions={versions}
          />
        </section>

        {/* Lower Seamless Research Tabs — Consolidated to 4 Focused Modules (<=4 cognitive cap) */}
        <section className="px-6 py-5">
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <SpringPillTabs
                items={[
                  { id: "pipeline", label: "策略逻辑" },
                  { id: "tearsheet", label: "深度绩效与月度" },
                  { id: "trades", label: `成交明细 (${trades.length})` },
                  { id: "evolution", label: `归因与版本 (${versions.length})` },
                ]}
                value={intelTab}
                onChange={setIntelTab}
              />
              {intelTab === "pipeline" && (
                <button
                  type="button"
                  onClick={onOpenCanvas}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full border border-border bg-card px-3.5 text-[12px] font-semibold text-text-2 transition-colors hover:border-border-hover hover:bg-surface hover:text-text"
                >
                  <Cpu className="size-3.5 text-accent-text" />
                  在 16 节点画布中编辑
                </button>
              )}
            </div>

            {/* Tab 1: Composer.trade Inline Editable Logic Flow */}
            {intelTab === "pipeline" && (
              <InteractiveLogicTree
                draftDsl={dsl}
                baseDsl={baseDsl}
                symbols={symbols}
                savingVersion={createVersion.isPending}
                canUndo={undoStack.length > 0}
                canRedo={redoStack.length > 0}
                onUndo={handleUndoDsl}
                onRedo={handleRedoDsl}
                onChangeDsl={applyDraftDsl}
                onResetDraft={() => {
                  setUndoStack([]);
                  setRedoStack([]);
                  setDraftDsl(baseDsl ? structuredClone(baseDsl) : null);
                }}
                onSaveAsVersion={() => void handleSaveDraftVersion()}
                onOpenCanvas={onOpenCanvas}
              />
            )}

            {/* Tab 2: Institutional Deep Tearsheet + Monthly Return Heatmap + V3 Robustness & Deploy */}
            {intelTab === "tearsheet" && (
              <div className="space-y-5">
                <V3RobustnessAndDeployPanel
                  strategyId={strategyId}
                  strategyVersionId={latestVersionId}
                  strategyName={strategyName ?? "未命名策略"}
                  dsl={dsl}
                  symbols={symbols}
                  timeframe={String(dsl?.timeframe ?? "1d")}
                  initialCapital={capital}
                />
                <DeepTearsheetPanel resultObj={resObj} curve={fullCurve} selectedRunId={selectedRunId} />
                <StudioMonthlyHeatmap curve={fullCurve} initialCapital={Number(btDetail?.initial_capital)} />
              </div>
            )}

            {/* Tab 2: Backtest History Switcher + Trade Blotter */}
            {intelTab === "trades" && (
              <div className="space-y-4">
                {backtests.length > 0 && (
                  <div className="overflow-x-auto rounded-xl border border-border bg-card">
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="border-b border-border bg-surface/40 text-[11px] font-medium text-text-3">
                          <th className="py-2 pl-4 pr-2 font-medium">回测记录</th>
                          <th className="px-2 py-2 font-medium">状态</th>
                          <th className="px-2 py-2 text-right font-medium">总收益</th>
                          <th className="px-2 py-2 text-right font-medium">夏普</th>
                          <th className="px-2 py-2 text-right font-medium">最大回撤</th>
                          <th className="pl-2 pr-4 py-2 text-right font-medium">时间</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50">
                        {backtests.map((bt) => {
                          const idNum = Number(bt.id);
                          const isSel = idNum === selectedRunId;
                          const ret = bt.total_return != null ? Number(bt.total_return) : null;
                          const tone = statusTone(String(bt.status ?? ""));
                          return (
                            <tr
                              key={String(bt.id)}
                              tabIndex={0}
                              onClick={() => {
                                if (Number.isFinite(idNum)) {
                                  setSelectedRunId(idNum);
                                  setChartHover(null);
                                }
                              }}
                              onKeyDown={(e) => {
                                if (e.target !== e.currentTarget) return;
                                if ((e.key === "Enter" || e.key === " ") && Number.isFinite(idNum)) {
                                  e.preventDefault();
                                  setSelectedRunId(idNum);
                                  setChartHover(null);
                                }
                              }}
                              className={cn(
                                "cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent",
                                isSel ? "bg-accent-soft/45" : "hover:bg-surface-hover/60",
                              )}
                            >
                              <td className="py-2.5 pl-4 pr-2 font-mono text-[12px] font-bold text-text">
                                #{String(bt.id)}
                              </td>
                              <td className="px-2 py-2.5">
                                <span className="inline-flex items-center gap-1.5 text-[11.5px] font-medium" style={{ color: tone }}>
                                  <span className="size-1.5 rounded-full" style={{ background: tone }} />
                                  {formatStatusCn(String(bt.status ?? ""))}
                                </span>
                              </td>
                              <td className="tnum px-2 py-2.5 text-right font-mono text-[12px] font-bold">
                                {ret != null ? (
                                  <span
                                    className={
                                      signedTone(ret, 2) === "bull"
                                        ? "text-bull"
                                        : signedTone(ret, 2) === "bear"
                                          ? "text-bear"
                                          : "text-text-2"
                                    }
                                  >
                                    {formatSignedPct(ret, 2)}
                                  </span>
                                ) : (
                                  "—"
                                )}
                              </td>
                              <td className="tnum px-2 py-2.5 text-right font-mono text-[12px] text-text-2">
                                {bt.sharpe_ratio != null ? Number(bt.sharpe_ratio).toFixed(2) : "—"}
                              </td>
                              <td
                                className={cn(
                                  "tnum px-2 py-2.5 text-right font-mono text-[12px]",
                                  bt.max_drawdown == null || !Number.isFinite(Number(bt.max_drawdown))
                                    ? "text-text-3"
                                    : signedTone(-Math.abs(Number(bt.max_drawdown)), 1) === "bear"
                                      ? "text-bear"
                                      : "text-text-2"
                                )}
                              >
                                {bt.max_drawdown != null && Number.isFinite(Number(bt.max_drawdown))
                                  ? formatDrawdownPct(Number(bt.max_drawdown), 1)
                                  : "—"}
                              </td>
                              <td className="tnum pl-2 pr-4 py-2.5 text-right font-mono text-[11px] text-text-3">
                                {bt.completed_at
                                  ? new Date(String(bt.completed_at)).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
                                  : "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}

                {trades.length > 0 ? (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between font-mono text-[11.5px] text-text-3">
                      <span>回测 #{selectedRunId} 成交明细 · 共 {trades.length} 笔（点击任意行弹出 K 线买卖点复盘）</span>
                      <div className="flex items-center gap-2">
                        {trades.length > 20 && (
                          <button
                            type="button"
                            onClick={() => setShowAllTrades((v) => !v)}
                            className="rounded-md border border-border px-2 py-0.5 text-text-2 hover:text-text"
                          >
                            {showAllTrades ? "收起" : `展开全部 ${trades.length} 笔`}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={exportTradesCsv}
                          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-accent-text hover:border-accent/50"
                        >
                          <Download className="size-3" />
                          CSV
                        </button>
                      </div>
                    </div>
                    <div className="max-h-[340px] overflow-auto rounded-xl border border-border bg-card [scroll-padding-top:40px]">
                      <table className="w-full border-collapse text-left">
                        <thead className="sticky top-0 bg-surface">
                          <tr className="border-b border-border text-[11px] font-medium text-text-3">
                            <th className="py-2 pl-4 pr-2 font-medium">标的</th>
                            <th className="px-2 py-2 font-medium">退出原因</th>
                            <th
                              className="px-2 py-2 text-right font-medium"
                              title="回测账户金额；回测未记录计价币种，因此不带货币符号"
                            >
                              净收益
                            </th>
                            <th className="px-2 py-2 text-right font-medium">收益率</th>
                            <th className="px-2 py-2 text-right font-medium">平仓日</th>
                            <th className="pl-2 pr-4 py-2 text-right font-medium">复盘</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/50">
                          {(showAllTrades ? trades : trades.slice(0, 20)).map((t, i) => {
                            const profitAbs = numOrNull(t.profit);
                            const profitPct = numOrNull(t.profit_pct);
                            const win = (profitAbs ?? profitPct ?? 0) >= 0;
                            const absTone = signedTone(profitAbs);
                            const pctTone = signedTone(profitPct);
                            const rawClose = t.close_time ?? t.close_date;
                            const d = rawClose ? new Date(String(rawClose)) : null;
                            return (
                              <tr
                                key={i}
                                tabIndex={0}
                                onClick={() => setReplayTradeIdx(i)}
                                onKeyDown={(e) => {
                                  if (e.target !== e.currentTarget) return;
                                  if (e.key === "Enter" || e.key === " ") {
                                    e.preventDefault();
                                    setReplayTradeIdx(i);
                                  }
                                }}
                                className="group cursor-pointer transition-colors hover:bg-accent-soft/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
                              >
                                <td className="py-2 pl-4 pr-2">
                                  <span className="inline-flex items-center gap-2 font-mono text-[12px] font-semibold text-text">
                                    {t.symbol || t.pair ? (
                                      <SymbolIcon symbol={String(t.symbol ?? t.pair)} size={18} />
                                    ) : win ? (
                                      <TrendingUp className="size-3.5 text-bull" />
                                    ) : (
                                      <TrendingDown className="size-3.5 text-bear" />
                                    )}
                                    <span>{String(t.symbol ?? t.pair ?? "—")}</span>
                                  </span>
                                </td>
                                <td className="px-2 py-2 text-[11.5px] text-text-2">
                                  {formatExitReasonCn(String(t.exit_reason ?? ""))}
                                </td>
                                <td
                                  className={cn(
                                    "tnum px-2 py-2 text-right font-mono text-[12px] font-bold",
                                    absTone === "bull" ? "text-bull" : absTone === "bear" ? "text-bear" : "text-text-2",
                                  )}
                                >
                                  {formatSignedCurrency(profitAbs, "", 2)}
                                </td>
                                <td
                                  className={cn(
                                    "tnum px-2 py-2 text-right font-mono text-[12px] font-bold",
                                    pctTone === "bull" ? "text-bull" : pctTone === "bear" ? "text-bear" : "text-text-2",
                                  )}
                                >
                                  {formatSignedPct(profitPct, 2)}
                                </td>
                                <td className="tnum px-2 py-2 text-right font-mono text-[11px] text-text-3">
                                  {d && !Number.isNaN(d.getTime()) ? d.toLocaleDateString("zh-CN") : "—"}
                                </td>
                                <td className="pl-2 pr-4 py-2 text-right">
                                  <span className="inline-flex items-center gap-1 rounded-full bg-surface px-2 py-0.5 text-[11px] font-semibold text-accent-text group-hover:bg-accent group-hover:text-on-accent">
                                    <CandlestickChart className="size-3" />
                                    K线
                                  </span>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : (
                  <EmptyState compact icon={<History />} title="暂无成交记录" description="启动一次回测后，逐笔成交与指标将显示在这里。" />
                )}
              </div>
            )}

            {/* Tab 4: Strategy-Scoped Evolution + Version Timeline & Audit Activity */}
            {intelTab === "evolution" && (
              <div className="space-y-5">
                <StrategyEvolutionPanel strategyId={strategyId} strategyName={strategyName} />
                <div className="grid grid-cols-1 gap-5 pt-1 2xl:grid-cols-2">
                  <VersionTimeline
                    strategyId={strategyId}
                    versions={versions as unknown as VersionItem[]}
                    latestVersionId={latestVersionId}
                  />
                  <StrategyActivityFeed activities={activities} />
                </div>
              </div>
            )}
          </div>
        </section>
      </div>

      {/* ================= RIGHT ELEVATED EXECUTION TICKET RAIL ================= */}
      <aside className="quant-card w-full shrink-0 rounded-2xl p-4.5 xl:h-full xl:w-[376px] xl:overflow-y-auto">
        {/* Accessible Radiogroup Switcher — keeps exact "回测" radio name for E2E smoke test */}
        <div
          role="radiogroup"
          aria-label="运行模式"
          className="cyber-segment-shell grid w-full grid-cols-2 rounded-[10px] border border-border bg-surface p-[3px]"
        >
          {(
            [
              { id: "tune", label: "回测" },
              { id: "deploy", label: "模拟运行" },
            ] as const
          ).map((item) => {
            const active = ticketTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => setTicketTab(item.id)}
                className={cn(
                  "relative z-10 rounded-[7px] py-1.5 text-[13px] font-semibold transition-colors",
                  active ? "text-on-nav-sel" : "text-text-2 hover:text-text",
                )}
              >
                {active && (
                  <motion.span
                    layoutId="studio-ticket-radio-pill"
                    transition={{ type: "spring", stiffness: 480, damping: 35 }}
                    className="cyber-tab-active absolute inset-0 -z-10 rounded-[7px] bg-nav-sel shadow-card"
                  />
                )}
                {item.label}
                {item.id === "deploy" && activeDeploymentStatus && (
                  <span
                    className={cn(
                      "ml-1.5 inline-block size-1.5 rounded-full align-middle",
                      activeDeploymentStatus === "active" ? "animate-pulse bg-bull" : "bg-warn",
                    )}
                  />
                )}
              </button>
            );
          })}
        </div>

          {ticketTab === "tune" ? (
            <div className="mt-5 space-y-4">
              {/* Capital Input & Quick Chips */}
              <div className="space-y-2">
                <div className="flex items-center justify-between text-[12.5px] font-medium text-text-2">
                  <span>假设投入本金</span>
                  <span className="font-mono text-[12px] text-text-3">{meta.settlement}</span>
                </div>
                <div className="rounded-xl border border-border bg-surface px-3.5 py-2.5 focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/30">
                  <div className="flex items-baseline justify-between gap-2">
                    <div className="flex min-w-0 flex-1 items-baseline gap-1">
                      <span className="font-mono text-[16px] font-bold text-text-3">{currSym}</span>
                      <input
                        type="number"
                        min={1000}
                        max={100000000}
                        step={1000}
                        value={capitalDraft}
                        onChange={(e) => setCapitalDraft(e.target.value)}
                        onBlur={() => {
                          const v = Number(capitalDraft.trim());
                          if (Number.isFinite(v) && capitalDraft.trim() !== "") {
                            const clamped = Math.max(1000, Math.min(100000000, Math.round(v)));
                            setCapital(clamped);
                            setCapitalDraft(String(clamped));
                          } else {
                            setCapitalDraft(String(capital));
                          }
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur();
                        }}
                        aria-label="假设投入本金"
                        className="tnum w-full min-w-0 bg-transparent font-mono text-[22px] font-bold tracking-tight text-text focus:outline-none"
                      />
                    </div>
                    <span className="tnum shrink-0 font-mono text-[12px] text-text-3">
                      单槽 {currSym}{stakeAmount.toLocaleString()}
                    </span>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-1.5">
                  {capPresets.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setCapital(c)}
                      className={cn(
                        "tnum rounded-[8px] border py-1.5 font-mono text-[12px] font-semibold transition-colors",
                        capital === c
                          ? "volt-nav-active bg-nav-sel text-accent-text"
                          : "border-border bg-card text-text-2 hover:border-border-hover hover:bg-surface hover:text-text",
                      )}
                    >
                      {c >= 10000 ? `${c / 10000}万` : c.toLocaleString()}
                    </button>
                  ))}
                </div>
              </div>

              {/* Polymarket × Wealthfront Monetary Outcome Card */}
              <div className="rounded-2xl border border-border bg-surface/75 p-4">
                {projectedEnd != null && projectedProfit != null ? (
                  <div className="space-y-3">
                    <div>
                      <div className="text-[12px] font-medium text-text-3">{projectedEndLabel}</div>
                      <div className="mt-0.5 flex items-baseline justify-between gap-2">
                        <AnimatedNumber
                          value={projectedEnd}
                          decimals={0}
                          prefix={currSym}
                          formatLocale
                          className="font-display text-[24px] font-bold tracking-[-0.03em] text-text"
                        />
                        <AnimatedNumber
                          value={projectedProfit}
                          decimals={0}
                          prefix={currSym}
                          showSign
                          formatLocale
                          className={cn(
                            "font-display text-[14px] font-bold",
                            projectedProfit >= 0 ? "text-bull" : "text-bear",
                          )}
                        />
                      </div>
                    </div>
                    <div className="space-y-1.5 border-t border-border pt-2.5 text-[12.5px]">
                      {projectedMaxLoss != null && (
                        <div className="flex items-center justify-between">
                          <span className="text-text-2">历史最深浮亏（全回测）</span>
                          <AnimatedNumber
                            value={projectedMaxLoss}
                            decimals={0}
                            prefix={currSym}
                            formatLocale
                            className="font-display font-semibold text-bear"
                          />
                        </div>
                      )}
                      {projectedAlpha != null && (
                        <div className="flex items-center justify-between">
                          <span className="text-text-2">对比基准多赚（全回测）</span>
                          <AnimatedNumber
                            value={projectedAlpha}
                            decimals={0}
                            prefix={currSym}
                            showSign
                            formatLocale
                            className={cn(
                              "font-display font-semibold",
                              projectedAlpha >= 0 ? "text-bull" : "text-bear",
                            )}
                          />
                        </div>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="space-y-1.5 text-[12.5px]">
                    <div className="font-semibold text-text">投入试算待解锁</div>
                    <p className="leading-relaxed text-text-2">
                      按当前配置每槽位将分配 <strong className="tnum text-text">{currSym}{stakeAmount.toLocaleString()}</strong>，完成首次回测后此处自动换算历史期末资产与最大浮亏。
                    </p>
                  </div>
                )}
              </div>

              {/* Progressive Disclosure: Risk & DSL Validation Accordion */}
              <div className="rounded-xl border border-border bg-card">
                <button
                  type="button"
                  aria-expanded={showAdvancedRisk}
                  onClick={() => setShowAdvancedRisk((v) => !v)}
                  className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left"
                >
                  <span className="inline-flex items-center gap-2 text-[12.5px] font-semibold text-text">
                    <SlidersHorizontal className="size-3.5 text-text-3" />
                    风控与高级参数
                  </span>
                  <span className="inline-flex items-center gap-1.5 text-[11.5px] text-text-2">
                    <span className="tnum">止损 -{stopPct}% · {slots}槽</span>
                    {validate.data?.valid ? (
                      <CheckCircle2 className="size-3.5 text-bull" />
                    ) : hasValidationIssue ? (
                      <AlertTriangle className="size-3.5 text-warn" />
                    ) : null}
                    <ChevronDown
                      className={cn("size-3.5 text-text-3 transition-transform duration-200", showAdvancedRisk && "rotate-180")}
                    />
                  </span>
                </button>

                <SmoothCollapse open={showAdvancedRisk}>
                  <div className="space-y-3.5 border-t border-border px-3.5 py-3.5">
                    {/* DSL Validation Status */}
                    <div className="rounded-xl bg-surface/75 px-3 py-2">
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => setShowValDetails((v) => !v)}
                          className="flex items-center gap-1.5 text-left text-[12px] font-semibold"
                        >
                          {validate.isPending ? (
                            <RefreshCcw className="size-3.5 animate-spin text-accent-text" />
                          ) : validate.data?.valid ? (
                            <CheckCircle2 className="size-3.5 text-bull" />
                          ) : validate.data ? (
                            <XCircle className="size-3.5 text-bear" />
                          ) : (
                            <Shield className="size-3.5 text-text-3" />
                          )}
                          <span className={validate.data?.valid ? "text-bull" : validate.data ? "text-bear" : "text-text-2"}>
                            {validate.isPending
                              ? "校验规则中…"
                              : validate.data?.valid
                                ? `规则校验通过${validate.data.warning_count > 0 ? ` (${validate.data.warning_count} 提示)` : ""}`
                                : validate.data
                                  ? `校验失败 (${validate.data.error_count} 错误)`
                                  : "待校验"}
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={() => dsl && validate.mutate(buildEffectiveDsl() ?? dsl)}
                          className="text-[11.5px] font-medium text-accent-text hover:underline"
                        >
                          重检
                        </button>
                      </div>
                      {(showValDetails || (validate.data && !validate.data.valid)) && validate.data && (validate.data.errors.length > 0 || validate.data.warnings.length > 0) && (
                        <div className="mt-2 space-y-1.5 border-t border-border pt-2 text-[11.5px]">
                          {validate.data.errors.map((e, i) => (
                            <div key={`e-${i}`} className="flex items-start gap-1.5 text-bear">
                              <XCircle className="mt-0.5 size-3 shrink-0" />
                              <span>{e.message}</span>
                            </div>
                          ))}
                          {validate.data.warnings.map((w, i) => (
                            <div key={`w-${i}`} className="flex items-start gap-1.5 text-warn">
                              <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                              <span>{w.message}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Stop-loss Stepper (Keyboard Editable + Min/Max Disabled Guards) */}
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between text-[12px] text-text-2">
                        <span>单标的硬止损</span>
                        <span className="text-[11.5px] text-text-3">{stopPct !== baseStopPct ? `原 -${baseStopPct}%` : "自动止损"}</span>
                      </div>
                      <div className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface p-1">
                        <button
                          type="button"
                          disabled={stopPct <= 2}
                          aria-label="减少止损幅度"
                          onClick={() => setStopPct((v) => Math.max(2, v - 1))}
                          className="grid size-8 shrink-0 place-items-center rounded-lg bg-card text-text shadow-card hover:bg-surface-hover disabled:cursor-not-allowed disabled:opacity-35"
                        >
                          <Minus className="size-3.5" />
                        </button>
                        <div className="flex items-center justify-center gap-0.5 font-mono text-[14px] font-bold text-text">
                          <span>-</span>
                          <input
                            type="number"
                            min={2}
                            max={25}
                            step={1}
                            value={stopPctDraft}
                            aria-label="单标的硬止损百分比"
                            onChange={(e) => setStopPctDraft(e.target.value)}
                            onBlur={() => {
                              const n = Number(stopPctDraft.trim());
                              if (Number.isFinite(n) && stopPctDraft.trim() !== "") {
                                const clamped = Math.max(2, Math.min(25, Math.round(n)));
                                setStopPct(clamped);
                                setStopPctDraft(String(clamped));
                              } else {
                                setStopPctDraft(String(stopPct));
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur();
                            }}
                            className="tnum w-12 bg-transparent text-center font-mono text-[14px] font-bold text-text"
                          />
                          <span>%</span>
                        </div>
                        <button
                          type="button"
                          disabled={stopPct >= 25}
                          aria-label="增加止损幅度"
                          onClick={() => setStopPct((v) => Math.min(25, v + 1))}
                          className="grid size-8 shrink-0 place-items-center rounded-lg bg-card text-text shadow-card hover:bg-surface-hover disabled:cursor-not-allowed disabled:opacity-35"
                        >
                          <Plus className="size-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Slots Stepper (Keyboard Editable + Min/Max Disabled Guards) */}
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between text-[12px] text-text-2">
                        <span>并发持仓槽位</span>
                        <span className="tnum text-[11.5px] text-text-3">
                          {isDynamicUniverse ? "全市场动态扫描" : `${symbols.length} 只标的池`}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface p-1">
                        <button
                          type="button"
                          disabled={slots <= 1}
                          aria-label="减少持仓槽位"
                          onClick={() => setSlots((v) => Math.max(1, v - 1))}
                          className="grid size-8 shrink-0 place-items-center rounded-lg bg-card text-text shadow-card hover:bg-surface-hover disabled:cursor-not-allowed disabled:opacity-35"
                        >
                          <Minus className="size-3.5" />
                        </button>
                        <div className="flex items-center justify-center gap-1 font-mono text-[14px] font-bold text-text">
                          <input
                            type="number"
                            min={1}
                            max={25}
                            step={1}
                            value={slotsDraft}
                            aria-label="并发持仓槽位数量"
                            onChange={(e) => setSlotsDraft(e.target.value)}
                            onBlur={() => {
                              const n = Number(slotsDraft.trim());
                              if (Number.isFinite(n) && slotsDraft.trim() !== "") {
                                const clamped = Math.max(1, Math.min(25, Math.round(n)));
                                setSlots(clamped);
                                setSlotsDraft(String(clamped));
                              } else {
                                setSlotsDraft(String(slots));
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") (e.currentTarget as HTMLInputElement).blur();
                            }}
                            className="tnum w-12 bg-transparent text-center font-mono text-[14px] font-bold text-text"
                          />
                          <span className="font-sans text-[12.5px] font-semibold text-text-2">只</span>
                        </div>
                        <button
                          type="button"
                          disabled={slots >= 25}
                          aria-label="增加持仓槽位"
                          onClick={() => setSlots((v) => Math.min(25, v + 1))}
                          className="grid size-8 shrink-0 place-items-center rounded-lg bg-card text-text shadow-card hover:bg-surface-hover disabled:cursor-not-allowed disabled:opacity-35"
                        >
                          <Plus className="size-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                </SmoothCollapse>
              </div>

              {/* Primary CTA (Preserves exact "启动回测" text for e2e!) */}
              <div className="space-y-2.5 pt-1">
                <button
                  type="button"
                  disabled={starting || !latestVersionId || !dsl || validate.data?.valid === false}
                  title={validate.data?.valid === false ? "规则校验未通过，请先修正错误后再启动回测" : undefined}
                  onClick={() => void handleStartBacktest()}
                  className="quant-btn-primary flex h-11 w-full items-center justify-center gap-2 rounded-[10px] text-[13.5px] font-semibold disabled:cursor-not-allowed disabled:opacity-45"
                >
                  <History className="size-4" />
                  {starting ? "提交中…" : "启动回测"}
                </button>
                {(!latestVersionId || !dsl || validate.data?.valid === false) && (
                  <p className="text-center text-[11.5px] text-text-3">
                    {validate.data?.valid === false
                      ? "规则校验未通过，请展开「风控与高级参数」查看错误"
                      : "当前版本尚未配置策略规则，请进入 16 节点画布或用 AI 共创生成"}
                  </p>
                )}
                <button
                  type="button"
                  disabled={universeStarting || !dsl || validate.data?.valid === false}
                  title={validate.data?.valid === false ? "规则校验未通过，请先修正错误后再启动组合回测" : undefined}
                  onClick={() => void handleUniverseBacktest()}
                  className="h-9.5 w-full rounded-[10px] border border-border bg-card text-[12.5px] font-medium text-text-2 transition-colors hover:border-border-hover hover:bg-surface hover:text-text disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {universeStarting ? "全市场测算中…" : "全市场 / 行业组合回测"}
                </button>
              </div>

              {/* Honest Backtest Job Status & Poll Error Recovery ("回测已提交" preserved for e2e!) */}
              {(activeJob || message || universeStarting) && (
                <div
                  role="status"
                  aria-live="polite"
                  className="space-y-2 rounded-xl border border-border bg-card px-3.5 py-3 text-[12px] shadow-card"
                >
                  {(activeJob || universeStarting) && (() => {
                    const st = universeStarting ? "running" : (activeJob?.status ?? "pending");
                    const isDone = ["succeeded", "completed"].includes(st);
                    const isErr = ["failed", "cancelled", "timeout"].includes(st);
                    return (
                      <div className="space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span
                            className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
                            style={{
                              color: statusTone(st),
                              background: `color-mix(in srgb, ${statusTone(st)} 14%, transparent)`,
                            }}
                          >
                            {!isDone && !isErr && (
                              <span
                                className="size-1.5 animate-pulse rounded-full"
                                style={{ background: statusTone(st) }}
                                aria-hidden="true"
                              />
                            )}
                            {isDone
                              ? "回测已完成"
                              : isErr
                              ? `执行异常 (${formatStatusCn(st)})`
                              : st === "running"
                              ? "回测引擎计算中…"
                              : "已进入后端回测队列"}
                          </span>
                          {!isDone && !isErr && (
                            <span className="tnum font-mono text-[11px] text-text-3">
                              已耗时 {elapsedSec}s
                            </span>
                          )}
                        </div>
                        {pollErrors >= 2 && !isDone && !isErr && (
                          <div className="flex items-center justify-between gap-2 rounded-lg bg-warn/12 px-2.5 py-1.5 text-[11.5px] text-warn">
                            <span>状态轮询连续波动（{pollErrors} 次），仍在后台自动重试</span>
                            <button
                              type="button"
                              onClick={() => {
                                setPollErrors(0);
                                refreshWorkspace();
                              }}
                              className="shrink-0 font-semibold underline"
                            >
                              手动刷新
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })()}
                  {message && (
                    <div
                      role={messageTone === "bear" ? "alert" : "status"}
                      className={cn(
                        "leading-relaxed",
                        messageTone === "bear" ? "text-bear" : "text-accent-text",
                      )}
                    >
                      {message}
                    </div>
                  )}
                </div>
              )}

              {/* Clean 3-Step Strategy Lifecycle Journey */}
              <div className="border-t border-border pt-3.5">
                <div className="grid grid-cols-3 gap-1.5 text-center text-[11.5px]">
                  <div className={cn("rounded-xl px-2 py-2", backtests.length > 0 ? "bg-bull-soft text-bull font-semibold" : "bg-surface text-text-2")}>
                    1. 历史回测
                  </div>
                  <button
                    type="button"
                    onClick={() => setTicketTab("deploy")}
                    className={cn(
                      "rounded-xl px-2 py-2 transition-colors",
                      activeDeployment
                        ? "bg-bull-soft text-bull font-semibold"
                        : linkedDeployments.length > 0 || dryruns.length > 0
                          ? "bg-accent-soft text-accent-text font-semibold"
                          : "bg-surface text-text-2 hover:text-text",
                    )}
                  >
                    {activeDeployment ? "2. 模拟运行中" : "2. 模拟观察"}
                  </button>
                  <button
                    type="button"
                    onClick={onOpenReadinessDrawer}
                    className={cn("rounded-xl px-2 py-2 transition-colors", readinessPct >= 100 ? "bg-bull-soft text-bull font-semibold" : "bg-surface text-text-2 hover:text-text")}
                  >
                    3. 实盘上线
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="mt-4 space-y-4">
              {/* Live Managed Paper/Live Deployments bound to THIS strategy */}
              <StrategyDeploymentsLiveCard strategyId={strategyId} compact />

              {/* Direct One-Click Managed Deployment (Native LiveDSLRunner / Paper / Broker) */}
              <V3RobustnessAndDeployPanel
                compact
                strategyId={strategyId}
                strategyVersionId={latestVersionId}
                strategyName={strategyName ?? "未命名策略"}
                dsl={dsl}
                symbols={isDynamicUniverse ? [] : symbols}
                timeframe={String(dsl?.timeframe ?? "1h")}
                initialCapital={capital}
                existingDeploymentCount={linkedDeployments.length}
              />

              {/* Readiness Mini Progress */}
              <div className="rounded-xl border border-border bg-surface/60 p-3">
                <div className="flex items-center justify-between text-[12px]">
                  <span className="font-semibold text-text">实盘准入门禁</span>
                  <span className="tnum font-mono font-bold text-accent-text">
                    {readinessKnown ? `${readinessPassed}/${readinessTotal}` : "—"}
                  </span>
                </div>
                <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-card">
                  <div
                    className="h-full rounded-full transition-[width] duration-500"
                    style={{
                      width: `${readinessKnown ? readinessPct : 0}%`,
                      background: readinessPct >= 80 ? "var(--bull)" : "var(--accent)",
                    }}
                  />
                </div>
                <div className="mt-2.5 flex items-center justify-between">
                  <span className="text-[11px] text-text-3">72h 观察期与系统门禁</span>
                  <button
                    type="button"
                    onClick={onOpenReadinessDrawer}
                    className="text-[11.5px] font-semibold text-accent-text hover:underline"
                  >
                    {readinessKnown ? `查看全部 ${readinessTotal} 项 →` : "查看门禁详情 →"}
                  </button>
                </div>
              </div>

              {/* Capital Pool & Risk Policy Bindings (aligned with /api/v2/strategies/{id}/bindings) */}
              <StrategyBindingsPanel
                strategyId={strategyId}
                latestVersionId={latestVersionId}
                bindings={bindings}
              />

              {/* Publish Flow (inherits capital & slots from Backtest Ticket) */}
              <PublishFlow
                version={
                  latest
                    ? {
                        id: latestVersionId,
                        version_no: Number(latest.version_no ?? 0),
                        status: String(latest.status ?? "draft"),
                      }
                    : null
                }
                dslSymbols={isDynamicUniverse ? [] : symbols}
                isDynamicUniverse={isDynamicUniverse}
                universeLabel={dynamicUniverseLabel}
                activeDeploymentStatus={activeDeploymentStatus}
                initialWallet={capital}
                maxOpenTrades={slots}
                currencySymbol={currSym}
                onGoto={(tab) => {
                  setTicketTab("tune");
                  if (tab === "validation") {
                    setShowAdvancedRisk(true);
                    setShowValDetails(true);
                  }
                }}
              />

              {/* Recent Dryruns with real Pause / Resume / Stop Command Bus controls */}
              {dryruns.length > 0 && (
                <div className="space-y-1.5 border-t border-border pt-3">
                  <div className="text-[11.5px] font-semibold text-text-2">
                    历史遗留模拟进程 ({dryruns.length})
                  </div>
                  {dryruns.slice(0, 4).map((dr) => {
                    const idStr = String(dr.id ?? "");
                    const st = String(dr.status ?? "").toLowerCase();
                    const isRunning = st === "running" || st === "pending";
                    const isPaused = st === "paused" || st === "stopped";
                    const confirmingStop = confirmStopDryrunId === idStr;
                    return (
                      <div
                        key={idStr}
                        className="flex items-center justify-between gap-2 rounded-lg border border-border bg-card px-2.5 py-2 font-mono text-[11.5px]"
                      >
                        <div className="min-w-0">
                          <span className="font-semibold text-text">#{idStr.slice(0, 8)}</span>
                          <span className="ml-2 font-sans font-medium" style={{ color: statusTone(st) }}>
                            {formatStatusCn(st)}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {isRunning && !confirmingStop && (
                            <>
                              <button
                                type="button"
                                disabled={controlRun.isPending}
                                title="暂停模拟进程"
                                aria-label={`暂停模拟进程 #${idStr.slice(0, 8)}`}
                                onClick={() =>
                                  controlRun.mutate(
                                    { runId: idStr, action: "pause" },
                                    {
                                      onSuccess: () => notify("已发送暂停指令", `#${idStr.slice(0, 8)}`, "amber"),
                                      onError: (e) => notify("暂停失败", e instanceof Error ? e.message : "请重试", "bear"),
                                    },
                                  )
                                }
                                className="grid size-8 place-items-center rounded-full border border-border bg-surface text-text-2 hover:text-text"
                              >
                                <Pause className="size-3.5" />
                              </button>
                              <button
                                type="button"
                                disabled={controlRun.isPending}
                                title="停止模拟进程"
                                aria-label={`停止模拟进程 #${idStr.slice(0, 8)}`}
                                onClick={() => setConfirmStopDryrunId(idStr)}
                                className="grid size-8 place-items-center rounded-full border border-border bg-surface text-bear hover:bg-bear-soft"
                              >
                                <Square className="size-3.5" />
                              </button>
                            </>
                          )}
                          {isRunning && confirmingStop && (
                            <>
                              <button
                                type="button"
                                onClick={() => setConfirmStopDryrunId(null)}
                                className="rounded-full px-2 py-1 font-sans text-[11px] text-text-3 hover:text-text"
                              >
                                取消
                              </button>
                              <button
                                type="button"
                                disabled={controlRun.isPending}
                                onClick={() => {
                                  controlRun.mutate(
                                    { runId: idStr, action: "stop" },
                                    {
                                      onSuccess: () => notify("已发送停止指令", `#${idStr.slice(0, 8)}`, "amber"),
                                      onError: (e) => notify("停止失败", e instanceof Error ? e.message : "请重试", "bear"),
                                    },
                                  );
                                  setConfirmStopDryrunId(null);
                                }}
                                className="rounded-full bg-bear px-2.5 py-1 font-sans text-[11px] font-semibold text-on-bear"
                              >
                                确认停止
                              </button>
                            </>
                          )}
                          {isPaused && (
                            <button
                              type="button"
                              disabled={controlRun.isPending}
                              title="恢复运行"
                              aria-label={`恢复模拟进程 #${idStr.slice(0, 8)}`}
                              onClick={() =>
                                controlRun.mutate(
                                  { runId: idStr, action: "resume" },
                                  {
                                    onSuccess: () => notify("已发送恢复指令", `#${idStr.slice(0, 8)}`, "bull"),
                                    onError: (e) => notify("恢复失败", e instanceof Error ? e.message : "请重试", "bear"),
                                  },
                                )
                              }
                              className="grid size-8 place-items-center rounded-full border border-border bg-surface text-bull hover:bg-bull-soft"
                            >
                              <Play className="size-3.5" />
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
        )}
      </aside>

      {/* Single-Trade K-Line Replay Drawer (Real TradingView Candlesticks + Buy/Sell Markers) */}
      <TradeReplayDrawer
        trades={trades as BacktestTradeRecord[]}
        activeIndex={replayTradeIdx}
        timeframe={String(dsl?.timeframe ?? "1d")}
        stopLossPct={stopPct}
        onSelectIndex={setReplayTradeIdx}
        onClose={() => setReplayTradeIdx(null)}
      />
    </div>
  );
}
