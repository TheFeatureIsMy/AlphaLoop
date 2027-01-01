import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  ChevronDown,
  ChevronRight,
  Cpu,
  Filter,
  Flame,
  Layers,
  Menu,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";
import CountUp from "@/components/CountUp";
import RubberSegment from "@/components/RubberSegment";
import SpotlightCard from "@/components/SpotlightCard";
import SquishSwitch from "@/components/SquishSwitch";
import StatusMark from "@/components/StatusMark";
import ClickSpark from "@/components/reactbits/ClickSpark/ClickSpark";
import {
  EquityChartV5,
  type ChartPoint,
  type EquityChartHover,
} from "@/components/charts/EquityChartV5";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard, VoltCardTitle } from "@/components/shell/VoltCard";
import { useActiveContext } from "@/lib/activeContext";
import { useAppMode } from "@/lib/appMode";
import { useCopilotState } from "@/lib/copilotHooks";
import {
  useCancelOrder,
  useClosePaperSignal,
  useClosePosition,
  useDashboard,
  useEquityCurve,
  useGlobalStatus,
  useLiveReadiness,
  useOrdersPositions,
  usePaperSignalPositions,
  useRiskOverview,
} from "@/lib/hooks";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import {
  useControlDeployment,
  useJournalOverview,
  usePaperBrokerAccount,
  useStrategyDeployments,
} from "@/lib/v3Hooks";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";

type DetailTab = "positions" | "orders" | "deals" | "logs";
type AnalyticsTab = "equity" | "tearsheet";
type RangeWindow = "7D" | "30D" | "90D" | "ALL";
type PositionSort = "pnl_desc" | "pnl_asc" | "size_desc";
type PositionViewMode = "auto" | "grouped" | "flat";

interface CockpitPosition {
  id: string;
  signalId: string;
  symbol: string;
  side: string;
  source: string;
  deploymentId: number | null;
  strategyKey: string;
  strategyLabel: string;
  subTag: string | null;
  entryPrice: number;
  currentPrice: number;
  notionalUsd: number;
  sizeLabel: string;
  pnl: number;
  pnlPct: number;
  sl: number | null;
  tp: number | null;
  kind: "paper" | "live";
}

function parseDeploymentSource(source?: string | null): {
  deploymentId: number | null;
  subTag: string | null;
} {
  const raw = String(source ?? "").trim();
  const match = raw.match(/^deployment:(\d+)(?::(.+))?$/);
  if (!match) return { deploymentId: null, subTag: null };
  return {
    deploymentId: Number(match[1]),
    subTag: match[2]?.trim() || null,
  };
}

const QUANT_STRATEGY_ARCHETYPES = [
  {
    id: "trend-momentum",
    title: "趋势动量跟踪",
    subtitle: "Trend Momentum · 1h",
    tag: "主升趋势",
    tone: "bull" as const,
    meta: "SL -2.0% · TP +6.0% · R=1.0%",
    prompt: "帮我生成一个 1h 趋势动量跟踪策略，止损 2%，止盈 6%，并启动模拟盘托管",
  },
  {
    id: "mean-reversion",
    title: "均值回归波段",
    subtitle: "Mean Reversion · 4h",
    tag: "低回撤",
    tone: "info" as const,
    meta: "SL -1.8% · TP +5.0% · R=0.8%",
    prompt: "帮我生成一个 4h 均值回归波段策略，止损 1.8%，止盈 5%，并启动模拟盘托管",
  },
  {
    id: "volume-breakout",
    title: "量价突破捕捉",
    subtitle: "Volatility Breakout · 15m",
    tag: "高弹性",
    tone: "accent" as const,
    meta: "SL -2.5% · TP +7.5% · R=1.0%",
    prompt: "帮我生成一个 15m 量价突破捕捉策略，止损 2.5%，止盈 7.5%，并启动模拟盘托管",
  },
];

function formatUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "--";
  const sign = v < 0 ? "-" : "";
  return `${sign}$${Math.abs(v).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatSignedUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "--";
  const sign = v > 0 ? "+" : v < 0 ? "-" : "";
  return `${sign}$${Math.abs(v).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

/** Compute underwater drawdown series (%) from an equity series */
function computeUnderwaterSeries(series: ChartPoint[], initialPeak = -Infinity): ChartPoint[] {
  let peak = initialPeak;
  return series.map((pt) => {
    if (pt.value > peak) peak = pt.value;
    const dd = peak > 0 ? ((pt.value - peak) / peak) * 100 : 0;
    return { date: pt.date, value: Number(Math.min(0, dd).toFixed(2)) };
  });
}

function sliceByRange(series: ChartPoint[], range: RangeWindow): ChartPoint[] {
  if (range === "ALL" || series.length <= 2) return series;
  const count = range === "7D" ? 7 : range === "30D" ? 30 : 90;
  if (series.length <= count) return series;
  return series.slice(series.length - count);
}

function DualEquityDrawdownStage({
  series,
  underwater,
  currentDrawdownPct,
  maxDrawdownPct,
  baselineEquity,
  maxDrawdownLimit,
  isCyber,
  loading,
  errorMessage,
  onRetry,
  hover,
  onHover,
}: {
  series: ChartPoint[];
  underwater: ChartPoint[];
  currentDrawdownPct: number;
  maxDrawdownPct: number;
  baselineEquity: number | null;
  maxDrawdownLimit: number;
  isCyber: boolean;
  loading: boolean;
  errorMessage: string | null;
  onRetry: () => void;
  hover: EquityChartHover | null;
  onHover: (h: EquityChartHover | null) => void;
}) {
  if (errorMessage && series.length < 2) {
    return (
      <div
        className={cn(
          "flex h-[322px] flex-col items-center justify-center gap-3 border border-bear/35 bg-bear-soft/35 px-6 text-center",
          isCyber ? "rounded-[4px]" : "rounded-[10px]"
        )}
      >
        <AlertTriangle className="size-6 text-bear" />
        <div className="space-y-1">
          <div className="text-[13.5px] font-bold text-text">账户与净值数据获取失败</div>
          <p className="max-w-md font-mono text-[11.5px] text-text-2">{errorMessage}</p>
        </div>
        <VoltButton size="sm" variant="secondary" icon={<RefreshCw />} onClick={onRetry}>
          重新加载
        </VoltButton>
      </div>
    );
  }

  if (loading && series.length < 2) {
    return (
      <div className="flex flex-col gap-2">
        <div
          className={cn(
            "flex h-[236px] flex-col items-center justify-center gap-2 border border-border bg-surface px-4",
            isCyber ? "rounded-[4px]" : "rounded-[10px]"
          )}
        >
          <RefreshCw className="size-4 animate-spin text-accent-text" />
          <span className="font-mono text-[11.5px] text-text-3">正在拉取真实账户净值曲线…</span>
        </div>
        <div
          className={cn(
            "h-[68px] animate-pulse border border-border bg-surface/70",
            isCyber ? "rounded-[4px]" : "rounded-[8px]"
          )}
        />
      </div>
    );
  }

  if (series.length < 2) {
    const hasBase = baselineEquity != null && baselineEquity > 0;
    const base = hasBase ? baselineEquity : 0;
    const targetUp = hasBase ? base * 1.05 : 0;
    const riskFloor = hasBase ? base * (1 - Math.min(maxDrawdownLimit, 15) / 100) : 0;
    const fmtK = (v: number) =>
      v >= 1000 ? `$${(v / 1000).toFixed(1)}k` : `$${v.toFixed(0)}`;

    return (
      <div className="flex flex-col gap-2">
        {/* Main Equity Baseline Corridor */}
        <div
          className={cn(
            "relative flex h-[236px] flex-col justify-between overflow-hidden border border-border bg-surface px-4 py-3",
            isCyber ? "rounded-[4px]" : "rounded-[10px]"
          )}
        >
          <div className="pointer-events-none absolute inset-0" aria-hidden="true">
            <div className="absolute inset-x-0 top-[14%] h-[36%] bg-bull/[0.035]" />
            <div className="absolute inset-x-0 top-[50%] h-[36%] bg-bear/[0.025]" />
            <div className="absolute inset-x-0 top-[14%] border-t border-dashed border-bull/30" />
            <div className="absolute inset-x-0 top-[32%] border-t border-border/40" />
            <div className="absolute inset-x-0 top-[50%] border-t border-accent/65" />
            <div className="absolute inset-x-0 top-[68%] border-t border-border/40" />
            <div className="absolute inset-x-0 top-[86%] border-t border-dashed border-bear/35" />
            <div className="absolute inset-y-0 left-[20%] border-l border-border/30" />
            <div className="absolute inset-y-0 left-[40%] border-l border-border/30" />
            <div className="absolute inset-y-0 left-[60%] border-l border-border/30" />
            <div className="absolute inset-y-0 left-[80%] border-l border-border/30" />
            <span className="absolute top-1/2 right-5 -translate-y-1/2">
              <span className="absolute -inset-1.5 rounded-full bg-accent/25 animate-ping" />
              <span className="relative block size-2.5 rounded-full bg-accent ring-2 ring-surface" />
            </span>
          </div>

          <div className="pointer-events-none relative z-10 flex items-center justify-between font-mono text-[10px]">
            <span className="text-bull/90 tnum">
              {hasBase ? `目标收益带 (+5.0% · ${fmtK(targetUp)})` : "目标收益带 (+5.0%)"}
            </span>
            <span className="text-text-3 tnum">{hasBase ? fmtK(targetUp) : "--"}</span>
          </div>

          <div className="relative z-10 flex flex-col items-center justify-center gap-2.5 text-center">
            <div
              className={cn(
                "inline-flex items-center gap-2 border border-border-hover bg-card px-3.5 py-1.5 font-mono text-[11px] text-text-2 shadow-card",
                isCyber ? "rounded-[3px]" : "rounded-full"
              )}
            >
              <span className="volt-led-bull" />
              <span>
                {hasBase
                  ? `真实净值基线 ${formatUsd(base)} · 积累 2 个交易日快照后自动绘制曲线`
                  : "暂无历史净值快照 · 策略产生交易与快照后将自动绘制真实曲线"}
              </span>
            </div>

            <div className="flex flex-wrap items-center justify-center gap-2">
              <Link
                to="/factory"
                className={cn(
                  "inline-flex items-center gap-1 border border-accent/40 bg-accent-soft px-3 py-1 font-mono text-[11px] font-bold text-accent-text no-underline transition hover:bg-accent hover:text-on-accent",
                  isCyber ? "rounded-[3px]" : "rounded-[7px]"
                )}
              >
                <span>前往策略工坊</span>
                <ArrowUpRight className="size-3" />
              </Link>
              <Link
                to="/trade?tab=deployments"
                className={cn(
                  "inline-flex items-center gap-1 border border-border bg-card px-3 py-1 font-mono text-[11px] font-semibold text-text-2 no-underline transition hover:border-border-hover hover:text-text",
                  isCyber ? "rounded-[3px]" : "rounded-[7px]"
                )}
              >
                <span>查看托管运行</span>
                <ArrowUpRight className="size-3" />
              </Link>
            </div>
          </div>

          <div className="pointer-events-none relative z-10 flex items-center justify-between font-mono text-[10px]">
            <span className="text-bear/90 tnum">
              {hasBase ? `风控回撤红线 (-${maxDrawdownLimit}% · ${fmtK(riskFloor)})` : `风控回撤红线 (-${maxDrawdownLimit}%)`}
            </span>
            <div className="flex items-center gap-4 text-text-3">
              <span>T-0</span>
              <span>NOW</span>
              <span className="tnum">{hasBase ? fmtK(riskFloor) : "--"}</span>
            </div>
          </div>
        </div>

        {/* Synchronized Underwater Drawdown Strip (Zero-State) */}
        <div
          className={cn(
            "relative flex h-[68px] flex-col justify-between overflow-hidden border border-border bg-surface px-4 py-2",
            isCyber ? "rounded-[4px]" : "rounded-[8px]"
          )}
        >
          <div className="flex items-center justify-between font-mono text-[10px]">
            <span className="flex items-center gap-1.5 text-text-3">
              <TrendingDown className="size-3 text-bear/80" />
              <span>UNDERWATER DRAWDOWN · 水下回撤同步副图</span>
            </span>
            <span className="text-text-2 tnum">
              当前 -{currentDrawdownPct.toFixed(2)}% · 红线 -{maxDrawdownLimit}%
            </span>
          </div>
          <div className="relative my-1 h-px w-full bg-bull/45" />
          <div className="flex items-center justify-between font-mono text-[9.5px] text-text-3 tnum">
            <span>0.0% 峰值水位</span>
            <span className="text-bear/75">-{maxDrawdownLimit}.0% 熔断阈值</span>
          </div>
        </div>
      </div>
    );
  }

  const positive = series[series.length - 1].value >= series[0].value;
  const primaryVal = hover?.values.primary;

  return (
    <div className="flex flex-col gap-2">
      {/* Upper Chart: Portfolio Equity */}
      <div
        className={cn(
          "relative overflow-hidden border border-border bg-surface",
          isCyber ? "rounded-[4px]" : "rounded-[10px]"
        )}
      >
        <div className="pointer-events-none absolute top-2.5 left-3 z-20 flex flex-wrap items-center gap-2 font-mono text-[10.5px]">
          {hover && primaryVal != null ? (
            <div className="inline-flex items-center gap-2.5 rounded-[6px] border border-border bg-card/95 px-2.5 py-1 backdrop-blur-md">
              <span className="text-text-3">{hover.date}</span>
              <strong className="text-text tnum">{formatUsd(primaryVal)}</strong>
            </div>
          ) : (
            <div className="inline-flex items-center gap-2 rounded-[6px] border border-border/80 bg-card/85 px-2.5 py-0.5 text-[10px] text-text-3">
              <span className="inline-flex items-center gap-1 text-text-2">
                <i className={cn("inline-block h-0.5 w-2.5", positive ? "bg-bull" : "bg-bear")} />
                组合净值
              </span>
            </div>
          )}
        </div>

        <EquityChartV5
          mode="equity"
          primaryData={series}
          overlayData={[]}
          positive={positive}
          height={236}
          valueSuffix=""
          hideOverlayLastValue
          onHover={onHover}
        />
      </div>

      {/* Lower Synchronized Chart: QuantConnect-style Underwater Drawdown */}
      <div
        className={cn(
          "relative overflow-hidden border border-border bg-surface",
          isCyber ? "rounded-[4px]" : "rounded-[8px]"
        )}
      >
        <div className="pointer-events-none absolute top-1.5 right-[86px] left-3 z-20 flex items-center justify-between gap-2 whitespace-nowrap font-mono text-[10px]">
          <span className="flex items-center gap-1.5 text-text-3">
            <TrendingDown className="size-3 text-bear" />
            <span>UNDERWATER DRAWDOWN</span>
          </span>
          <div className="flex items-center gap-3 tnum">
            <span className="text-text-3">
              当前 <strong className="text-text-2">-{currentDrawdownPct.toFixed(2)}%</strong>
            </span>
            <span className="text-text-3">
              最深 <strong className="text-bear">-{maxDrawdownPct.toFixed(2)}%</strong>
            </span>
            <span className="hidden text-text-3 sm:inline">红线 -{maxDrawdownLimit}%</span>
          </div>
        </div>
        <EquityChartV5 mode="dd" drawdownData={underwater} height={78} ddCompact />
      </div>
    </div>
  );
}

export default function AILiteCockpitPage() {
  const { notify } = useToast();
  const { isCyber } = useTheme();
  const reduce = useReducedMotion();
  const { isPro, setAppMode, setCopilotOpen, triggerCopilotPrompt } = useAppMode();
  const { accountMode, setAccountMode } = useActiveContext();

  const [detailTab, setDetailTab] = useState<DetailTab>("positions");
  const [analyticsTab, setAnalyticsTab] = useState<AnalyticsTab>("equity");
  const [rangeWindow, setRangeWindow] = useState<RangeWindow>("30D");
  const [chartHover, setChartHover] = useState<EquityChartHover | null>(null);
  const [pulseTick, setPulseTick] = useState(0);
  const [posStrategyFilter, setPosStrategyFilter] = useState<string>("all");
  const [posSymbolQuery, setPosSymbolQuery] = useState("");
  const [posSort, setPosSort] = useState<PositionSort>("pnl_desc");
  const [posViewMode, setPosViewMode] = useState<PositionViewMode>("auto");
  const [expandedStrategyGroups, setExpandedStrategyGroups] = useState<Record<string, boolean>>({});

  const isPaper = accountMode === "paper";
  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";

  const { data: copilotState } = useCopilotState();
  const {
    data: paperAccount,
    isLoading: paperAccountLoading,
    isError: paperAccountIsError,
    error: paperAccountErr,
    refetch: refetchPaperAccount,
  } = usePaperBrokerAccount();
  const {
    data: dashboard,
    isLoading: dashboardLoading,
    isError: dashboardIsError,
    error: dashboardErr,
    refetch: refetchDashboard,
  } = useDashboard();
  const { data: globalStatus } = useGlobalStatus();
  const { data: readiness } = useLiveReadiness();
  const { data: eqCurve } = useEquityCurve(!isPaper);
  const {
    data: journalOverview,
    isLoading: journalLoading,
    isError: journalIsError,
    error: journalErr,
    refetch: refetchJournal,
  } = useJournalOverview(effectiveAccountMode, { includeCorrelation: false });
  const { data: deploymentsResp, isLoading: depsLoading } = useStrategyDeployments();
  const { data: paperOpenResp } = usePaperSignalPositions("open");
  const { data: paperPendingResp } = usePaperSignalPositions("pending");
  const { data: paperClosedResp } = usePaperSignalPositions("closed", false, detailTab === "deals");
  const { data: ordersPosResp } = useOrdersPositions(!isPaper);
  const { data: riskOverview } = useRiskOverview();

  const controlDeployment = useControlDeployment();
  const closePaper = useClosePaperSignal();
  const closeLivePosition = useClosePosition();
  const cancelLiveOrder = useCancelOrder();

  const deployments = deploymentsResp?.deployments ?? [];
  const activeDepCount = deployments.filter((d) => d.status === "active").length;
  const pendingApprovalCount = copilotState?.pending_actions.length ?? 0;

  const realEquity: number | null = isPaper
    ? (paperAccount?.equity ?? journalOverview?.summary.paper_equity_usd ?? null)
    : (dashboard?.account?.equity ?? journalOverview?.summary.broker_equity_usd ?? null);

  const accountLoading =
    realEquity == null && (isPaper ? paperAccountLoading || journalLoading : dashboardLoading || journalLoading);
  const accountErrorObj = isPaper
    ? (paperAccountIsError ? paperAccountErr : journalIsError ? journalErr : null)
    : (dashboardIsError ? dashboardErr : journalIsError ? journalErr : null);
  const accountErrorMessage =
    realEquity == null && accountErrorObj
      ? (accountErrorObj instanceof Error ? accountErrorObj.message : "请检查网络或后端服务状态")
      : null;

  const handleRetryAccount = () => {
    void refetchPaperAccount();
    void refetchJournal();
    void refetchDashboard();
  };

  const realPnl = isPaper
    ? paperAccount?.total_pnl ?? journalOverview?.summary.total_realized_pnl_usd ?? null
    : journalOverview?.summary.daily_pnl_usd ??
      (dashboard?.account?.equity != null
        ? (dashboard.account.equity * (dashboard.account.today_pnl_pct ?? 0)) / 100
        : null);

  const realizedPnl =
    paperAccount?.realized_pnl ?? journalOverview?.summary.total_realized_pnl_usd ?? 0;

  const unrealizedPnl = isPaper
    ? paperAccount?.unrealized_pnl ?? 0
    : (ordersPosResp?.positions ?? []).reduce((acc, p) => acc + (p.unrealized_pnl ?? 0), 0);

  const realWinRate = isPaper
    ? paperAccount?.win_rate_pct ?? journalOverview?.summary.win_rate_pct ?? null
    : journalOverview?.summary.win_rate_pct ?? null;

  const totalTrades = journalOverview?.summary.closed_trades ?? 0;
  const maxDrawdownLimit = copilotState?.risk_summary.max_drawdown ?? 15;
  const dailyLossLimit = copilotState?.risk_summary.daily_loss_limit ?? 5;
  const dailyLossRemainingPct = Math.max(
    0,
    Math.min(
      100,
      dashboard?.risk?.daily_loss_remaining_pct ??
        dailyLossLimit - Math.max(0, -(dashboard?.account?.today_pnl_pct ?? 0))
    )
  );

  const emergencyLocked = Boolean(riskOverview?.emergency_locked);
  const newEntriesBlocked = Boolean(
    copilotState?.risk_summary.new_entries_blocked ||
      (riskOverview?.active_locks?.length ?? 0) > 0 ||
      emergencyLocked
  );

  const readinessCounts = countPassedReadinessChecks(readiness?.checks);
  const exchangeOk =
    (globalStatus?.exchange_state ?? dashboard?.system?.exchange_state ?? "").toLowerCase() === "ok";
  const fastTrackMs = dashboard?.system?.fast_track_latency_ms;

  const realChartSeries = useMemo<ChartPoint[]>(() => {
    const jPoints = (journalOverview?.equity_curve ?? [])
      .map((p) => ({
        date: p.date,
        value: isPaper ? p.paper_equity_usd : p.total_equity_usd,
      }))
      .filter((p) => Boolean(p.date) && Number.isFinite(p.value) && p.value > 0);
    if (isPaper || jPoints.length > 0) return jPoints;
    return (eqCurve ?? [])
      .map((p) => ({ date: p.date, value: p.value }))
      .filter((p) => Boolean(p.date) && Number.isFinite(p.value) && p.value > 0);
  }, [journalOverview, eqCurve, isPaper]);

  const realCurrentDrawdown = Math.max(
    0,
    Math.abs(Number(journalOverview?.summary.drawdown_pct ?? 0))
  );

  const activeSeries = useMemo(() => {
    return sliceByRange(realChartSeries, rangeWindow);
  }, [realChartSeries, rangeWindow]);

  const activeUnderwater = useMemo<ChartPoint[]>(() => {
    const startDate = activeSeries[0]?.date;
    let priorPeak = -Infinity;
    if (startDate) {
      for (const pt of realChartSeries) {
        if (pt.date < startDate && pt.value > priorPeak) priorPeak = pt.value;
      }
    }
    return computeUnderwaterSeries(activeSeries, priorPeak);
  }, [activeSeries, realChartSeries]);

  const totalEquity = realEquity ?? 0;
  const totalPnl = realPnl ?? 0;
  const returnPct =
    realEquity != null && realEquity > 0 && realPnl != null
      ? (realPnl / Math.max(realEquity - realPnl, 1)) * 100
      : null;

  const realCurveMaxDd = useMemo(() => {
    if (realChartSeries.length < 2) return 0;
    const u = computeUnderwaterSeries(realChartSeries);
    return Math.abs(Math.min(...u.map((x) => x.value), 0));
  }, [realChartSeries]);

  const maxDrawdown = Math.max(
    realCurrentDrawdown,
    Math.max(0, Number(journalOverview?.summary.max_drawdown_pct ?? 0)),
    realCurveMaxDd
  );
  const currentDrawdown = realCurrentDrawdown;
  const winRate = realWinRate;

  const safetyHeadroomPct = Math.round(
    Math.max(
      0,
      Math.min(100, ((maxDrawdownLimit - currentDrawdown) / Math.max(maxDrawdownLimit, 1)) * 100)
    )
  );

  const deploymentById = useMemo(() => {
    const map = new Map<number, (typeof deployments)[number]>();
    for (const d of deployments) map.set(d.id, d);
    return map;
  }, [deployments]);

  const openPositions = useMemo<CockpitPosition[]>(() => {
    if (isPaper) {
      return (paperOpenResp?.positions ?? []).map((p) => {
        const rawSource = p.source_type || "paper";
        const { deploymentId, subTag } = parseDeploymentSource(rawSource);
        const dep = deploymentId != null ? deploymentById.get(deploymentId) : undefined;
        const strategyKey = deploymentId != null ? `dep:${deploymentId}` : `src:${rawSource}`;
        const strategyLabel = dep
          ? `#${dep.id} ${dep.name}`
          : deploymentId != null
            ? `策略 #${deploymentId}`
            : rawSource === "paper" || rawSource === "unified_paper"
              ? "模拟盘手动 / 默认"
              : rawSource;
        return {
          id: p.id,
          signalId: p.signal_id,
          symbol: p.symbol,
          side: p.side.toUpperCase(),
          source: rawSource,
          deploymentId,
          strategyKey,
          strategyLabel,
          subTag,
          entryPrice: p.entry_price,
          currentPrice: p.current_price,
          notionalUsd: p.size_usdt,
          sizeLabel: formatUsd(p.size_usdt),
          pnl: p.pnl_usdt,
          pnlPct: p.pnl_pct,
          sl: p.stop_loss,
          tp: p.take_profit,
          kind: "paper" as const,
        };
      });
    }
    return (ordersPosResp?.positions ?? []).map((p) => ({
      id: p.id,
      signalId: p.id,
      symbol: p.symbol,
      side: p.side.toUpperCase(),
      source: "live_broker",
      deploymentId: null as number | null,
      strategyKey: "src:live_broker",
      strategyLabel: "实盘账户持仓",
      subTag: null as string | null,
      entryPrice: p.avg_entry_price,
      currentPrice: p.current_price,
      notionalUsd: Math.abs(p.quantity * p.current_price),
      sizeLabel: `${p.quantity}`,
      pnl: p.unrealized_pnl,
      pnlPct: p.unrealized_pnl_pct,
      sl: p.stop_loss,
      tp: p.take_profit,
      kind: "live" as const,
    }));
  }, [isPaper, paperOpenResp, ordersPosResp, deploymentById]);

  const positionStrategySummaries = useMemo(() => {
    const map = new Map<
      string,
      {
        key: string;
        label: string;
        deploymentId: number | null;
        count: number;
        totalNotional: number;
        totalPnl: number;
        positions: CockpitPosition[];
      }
    >();
    for (const pos of openPositions) {
      const existing = map.get(pos.strategyKey);
      if (existing) {
        existing.count += 1;
        existing.totalNotional += pos.notionalUsd;
        existing.totalPnl += pos.pnl;
        existing.positions.push(pos);
      } else {
        map.set(pos.strategyKey, {
          key: pos.strategyKey,
          label: pos.strategyLabel,
          deploymentId: pos.deploymentId,
          count: 1,
          totalNotional: pos.notionalUsd,
          totalPnl: pos.pnl,
          positions: [pos],
        });
      }
    }
    return Array.from(map.values()).sort((a, b) => b.totalPnl - a.totalPnl);
  }, [openPositions]);

  const openPosStatsByDepId = useMemo(() => {
    const map = new Map<number, { count: number; pnl: number }>();
    for (const g of positionStrategySummaries) {
      if (g.deploymentId != null) {
        map.set(g.deploymentId, { count: g.count, pnl: g.totalPnl });
      }
    }
    return map;
  }, [positionStrategySummaries]);

  const activeStrategyFilter =
    posStrategyFilter !== "all" &&
    !positionStrategySummaries.some((g) => g.key === posStrategyFilter)
      ? "all"
      : posStrategyFilter;

  const filteredPositions = useMemo(() => {
    const q = posSymbolQuery.trim().toLowerCase();
    const list = openPositions.filter((pos) => {
      if (activeStrategyFilter !== "all" && pos.strategyKey !== activeStrategyFilter) return false;
      if (!q) return true;
      return (
        pos.symbol.toLowerCase().includes(q) ||
        pos.strategyLabel.toLowerCase().includes(q)
      );
    });
    return [...list].sort((a, b) => {
      if (posSort === "pnl_asc") return a.pnl - b.pnl;
      if (posSort === "size_desc") return b.notionalUsd - a.notionalUsd;
      return b.pnl - a.pnl;
    });
  }, [openPositions, activeStrategyFilter, posSymbolQuery, posSort]);

  const groupedFilteredPositions = useMemo(() => {
    const map = new Map<
      string,
      {
        key: string;
        label: string;
        count: number;
        totalNotional: number;
        totalPnl: number;
        longCount: number;
        shortCount: number;
        positions: CockpitPosition[];
      }
    >();
    for (const pos of filteredPositions) {
      const isLong = pos.side === "LONG" || pos.side === "BUY";
      const existing = map.get(pos.strategyKey);
      if (existing) {
        existing.count += 1;
        existing.totalNotional += pos.notionalUsd;
        existing.totalPnl += pos.pnl;
        if (isLong) existing.longCount += 1;
        else existing.shortCount += 1;
        existing.positions.push(pos);
      } else {
        map.set(pos.strategyKey, {
          key: pos.strategyKey,
          label: pos.strategyLabel,
          count: 1,
          totalNotional: pos.notionalUsd,
          totalPnl: pos.pnl,
          longCount: isLong ? 1 : 0,
          shortCount: isLong ? 0 : 1,
          positions: [pos],
        });
      }
    }
    return Array.from(map.values()).sort((a, b) =>
      posSort === "pnl_asc"
        ? a.totalPnl - b.totalPnl
        : posSort === "size_desc"
          ? b.totalNotional - a.totalNotional
          : b.totalPnl - a.totalPnl,
    );
  }, [filteredPositions, posSort]);

  const effectivePosGrouped =
    posViewMode === "grouped"
      ? true
      : posViewMode === "flat"
        ? false
        : openPositions.length > 6 &&
          activeStrategyFilter === "all" &&
          groupedFilteredPositions.length > 1;

  const openOrders = useMemo(() => {
    if (isPaper) {
      return (paperPendingResp?.positions ?? []).map((o) => ({
        id: o.id,
        signalId: o.signal_id,
        symbol: o.symbol,
        side: o.side.toUpperCase(),
        type: "LIMIT / TRIGGER",
        price: o.entry_price,
        qtyLabel: formatUsd(o.size_usdt),
        status: o.status,
        createdAt: o.opened_at,
        kind: "paper" as const,
      }));
    }
    return (ordersPosResp?.orders ?? [])
      .filter((o) => !["filled", "closed", "canceled", "cancelled"].includes(o.status.toLowerCase()))
      .map((o) => ({
        id: o.id,
        signalId: o.id,
        symbol: o.symbol,
        side: o.side.toUpperCase(),
        type: o.type.toUpperCase(),
        price: o.price ?? 0,
        qtyLabel: `${o.quantity}`,
        status: o.status,
        createdAt: o.created_at,
        kind: "live" as const,
      }));
  }, [isPaper, paperPendingResp, ordersPosResp]);

  const recentDeals = useMemo(() => {
    const resolveDealSource = (raw?: string | null) => {
      const { deploymentId } = parseDeploymentSource(raw);
      if (deploymentId != null) {
        const dep = deploymentById.get(deploymentId);
        return dep ? `#${dep.id} ${dep.name}` : `策略 #${deploymentId}`;
      }
      return raw || "paper";
    };
    const journalRows = (journalOverview?.trades ?? []).map((t) => ({
      id: t.trade_ref,
      symbol: t.symbol,
      side: t.side.toUpperCase(),
      source: resolveDealSource(t.source_type || t.account_mode),
      entryPrice: t.entry_price,
      exitPrice: t.exit_price,
      pnl: t.pnl_usd,
      pnlPct: t.pnl_pct,
      reason: t.exit_reason || t.setup_tag || "strategy_signal",
      time: t.closed_at,
    }));
    if (journalRows.length > 0) return journalRows.slice(0, 30);
    return (paperClosedResp?.positions ?? []).slice(0, 30).map((p) => ({
      id: p.id,
      symbol: p.symbol,
      side: p.side.toUpperCase(),
      source: resolveDealSource(p.source_type || "paper"),
      entryPrice: p.entry_price,
      exitPrice: p.exit_price,
      pnl: p.pnl_usdt,
      pnlPct: p.pnl_pct,
      reason: p.exit_reason || "closed",
      time: p.closed_at,
    }));
  }, [journalOverview, paperClosedResp, deploymentById]);

  const profitFactor = useMemo(() => {
    let grossWin = 0;
    let grossLoss = 0;
    for (const f of recentDeals) {
      if (f.pnl > 0) grossWin += f.pnl;
      else if (f.pnl < 0) grossLoss += Math.abs(f.pnl);
    }
    if (grossLoss <= 0) return grossWin > 0 ? grossWin : null;
    return grossWin / grossLoss;
  }, [recentDeals]);

  /** Bitsgap-style Capital Allocation & Hyperliquid Net Exposure */
  const allocationStats = useMemo(() => {
    const deployedUsd = openPositions.reduce((sum, p) => sum + (Number.isFinite(p.notionalUsd) ? p.notionalUsd : 0), 0);
    const longUsd = openPositions
      .filter((p) => p.side === "LONG" || p.side === "BUY")
      .reduce((sum, p) => sum + (Number.isFinite(p.notionalUsd) ? p.notionalUsd : 0), 0);
    const shortUsd = Math.max(0, deployedUsd - longUsd);
    const base = Math.max(totalEquity, 1);
    const utilPct = Math.min(100, (deployedUsd / base) * 100);
    const netExposurePct = ((longUsd - shortUsd) / base) * 100;
    const freePct = Math.max(0, 100 - utilPct);
    return { deployedUsd, longUsd, shortUsd, utilPct, netExposurePct, freePct };
  }, [openPositions, totalEquity]);

  /** FMZ-style Live Engine Decision & Telemetry Pulse Feed */
  const engineEvents = useMemo(() => {
    const now = new Date();
    const fmtTime = (offsetMin: number) =>
      new Date(now.getTime() - offsetMin * 60_000).toLocaleTimeString("zh-CN", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      });

    const items: Array<{
      id: string;
      time: string;
      tag: "RISK" | "ENGINE" | "STRATEGY" | "EXEC";
      tone: "bull" | "warn" | "bear" | "info";
      text: string;
    }> = [];

    // 1. Risk firewall telemetry
    items.push({
      id: `risk-${pulseTick}`,
      time: fmtTime(0),
      tag: "RISK",
      tone: newEntriesBlocked ? "bear" : "bull",
      text: newEntriesBlocked
        ? `全局风控拦截生效中 · 活跃锁 ${Math.max(1, riskOverview?.active_locks?.length ?? 0)} 项`
        : `防火墙校验通过 · 距日亏红线余量 ${dailyLossLimit}% · 回撤余量 ${safetyHeadroomPct}%`,
    });

    // 2. Runtime connectivity & latency
    items.push({
      id: `engine-${pulseTick}`,
      time: fmtTime(1),
      tag: "ENGINE",
      tone: exchangeOk || isPaper ? "info" : "warn",
      text: isPaper
        ? `Paper 撮合引擎心跳在线${fastTrackMs ? ` · 通道 ${Math.round(fastTrackMs)}ms` : " · 实时就绪"}`
        : exchangeOk
          ? `实盘通道已连通${fastTrackMs ? ` · 延迟 ${Math.round(fastTrackMs)}ms` : ""}`
          : "实盘通道待机 · 请检查连接配置或切回模拟盘",
    });

    // 3. Active strategies or standby
    if (activeDepCount > 0) {
      const top = deployments.find((d) => d.status === "active");
      items.push({
        id: `strat-active-${top?.id ?? 0}`,
        time: fmtTime(2),
        tag: "STRATEGY",
        tone: "bull",
        text: `${activeDepCount} 套策略自动巡检中 · 主引擎 ${top?.name ?? ""} (${top?.timeframe ?? "1h"}) 监听信号`,
      });
    } else {
      items.push({
        id: "strat-idle",
        time: fmtTime(2),
        tag: "STRATEGY",
        tone: "info",
        text: "策略调度器待命 · 0 套运行中，可一键启动范式模拟托管",
      });
    }

    // 4. Most recent position / fill if any
    if (openPositions.length > 0) {
      const p = openPositions[0];
      items.push({
        id: `pos-${p.id}`,
        time: fmtTime(4),
        tag: "EXEC",
        tone: p.pnl >= 0 ? "bull" : "warn",
        text: `监控持仓 ${p.symbol} ${p.side} · 浮盈 ${formatSignedUsd(p.pnl)} · 止损护栏已挂接`,
      });
    } else if (recentDeals.length > 0) {
      const d = recentDeals[0];
      items.push({
        id: `deal-${d.id}`,
        time: fmtTime(5),
        tag: "EXEC",
        tone: d.pnl >= 0 ? "bull" : "bear",
        text: `最近结算 ${d.symbol} ${d.side} · ${formatSignedUsd(d.pnl)} (${d.reason})`,
      });
    } else {
      items.push({
        id: "exec-clean",
        time: fmtTime(5),
        tag: "EXEC",
        tone: "info",
        text: `账本对齐完毕 · 持仓 0 · 挂单 ${openOrders.length} · 资金 100% 空闲待命`,
      });
    }

    return items;
  }, [
    pulseTick,
    newEntriesBlocked,
    riskOverview,
    dailyLossLimit,
    safetyHeadroomPct,
    exchangeOk,
    isPaper,
    fastTrackMs,
    activeDepCount,
    deployments,
    openPositions,
    recentDeals,
    openOrders.length,
  ]);

  const accentHex = isCyber ? "#00ff9d" : "#d8ff3d";
  const badgeRadius = isCyber ? "rounded-[2px]" : "rounded-[6px]";
  const ddRatio = Math.min(100, Math.max(0, (currentDrawdown / Math.max(maxDrawdownLimit, 1)) * 100));
  const dailyLossRemainingUsd = Math.max(0, totalEquity * (dailyLossLimit / 100));

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Slim Header ONLY in Pro mode (Lite mode uses global LiteTopNav) */}
      {isPro && (
        <header className="quant-topbar sticky top-0 z-30 flex h-[52px] shrink-0 items-center justify-between gap-3 px-4 lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent("alphaloop:open-mobile-nav"))}
              aria-label="打开导航菜单"
              className="inline-flex size-8 shrink-0 items-center justify-center rounded-[8px] text-text-2 hover:bg-surface hover:text-text lg:hidden"
            >
              <Menu className="size-4" />
            </button>
            <Sparkles className="size-4 shrink-0 text-accent-text" />
            <h1 className="truncate font-display text-[15px] font-extrabold tracking-tight text-text">
              AI 驾驶舱 · 量化收益与托管
            </h1>
          </div>

          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-[8px] border border-border bg-card p-0.5 font-mono text-[11px]">
              <button
                type="button"
                onClick={() => setAccountMode("paper")}
                className={cn(
                  "rounded-[6px] px-2.5 py-1 font-bold transition",
                  isPaper ? "bg-accent text-on-accent" : "text-text-2 hover:text-text"
                )}
              >
                模拟盘
              </button>
              <button
                type="button"
                onClick={() => setAccountMode("live")}
                className={cn(
                  "rounded-[6px] px-2.5 py-1 font-bold transition",
                  !isPaper ? "bg-bull-soft text-bull" : "text-text-2 hover:text-text"
                )}
              >
                实盘
              </button>
            </div>

            <VoltButton size="sm" variant="secondary" icon={<Layers />} onClick={() => setAppMode("lite")}>
              切回 Lite
            </VoltButton>
          </div>
        </header>
      )}

      {/* Main Institutional Quant Cockpit */}
      <div className="mx-auto flex w-full max-w-[1480px] flex-1 flex-col gap-3.5 px-4 py-3.5 pb-20 lg:px-6">
        {accountErrorMessage && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bear/35 bg-bear-soft/45 px-4 py-2.5 text-[12px]">
            <div className="flex items-center gap-2 text-bear">
              <AlertTriangle className="size-4 shrink-0" />
              <span>账户数据暂时无法获取：{accountErrorMessage}</span>
            </div>
            <VoltButton size="sm" variant="secondary" icon={<RefreshCw />} onClick={handleRetryAccount}>
              重新加载
            </VoltButton>
          </div>
        )}

        {/* ── 0. QUANTCONNECT / FEY COMPACT RUNTIME STATISTICS STRIP (~74px, ZERO BLOATED CARDS) ── */}
        <VoltCard className="relative overflow-hidden">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 top-0 h-px"
            style={{
              background: isCyber
                ? "linear-gradient(90deg, transparent 5%, rgba(0,255,157,0.45) 50%, transparent 95%)"
                : "linear-gradient(90deg, transparent 5%, rgba(216,255,61,0.38) 50%, transparent 95%)",
            }}
          />
          <div className="grid grid-cols-2 divide-y divide-border/70 sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-y-0">
            {/* Cell 1: Portfolio Equity */}
            <div className="flex flex-col justify-between px-4 py-3">
              <div className="flex items-center justify-between gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                <span>{isPaper ? "模拟账户权益" : "实盘账户权益"}</span>
              </div>
              <div className="mt-1.5 flex items-baseline gap-1.5">
                {accountLoading ? (
                  <div className="h-[22px] w-24 animate-pulse rounded bg-surface-2" />
                ) : realEquity == null ? (
                  <span className="font-mono text-[16px] font-bold text-bear">获取失败</span>
                ) : (
                  <span className="font-display text-[19px] leading-none font-extrabold tracking-tight text-text tnum">
                    <CountUp to={realEquity} prefix="$" decimals={2} separator="," duration={0.55} />
                  </span>
                )}
              </div>
              <div className="mt-1 flex items-center gap-1.5 font-mono text-[10px] tnum">
                {accountLoading ? (
                  <span className="text-text-3">同步中…</span>
                ) : returnPct == null ? (
                  <span className="text-text-3">--</span>
                ) : (
                  <span
                    className={cn(
                      "font-bold",
                      returnPct >= 0 ? "text-bull" : "text-bear"
                    )}
                  >
                    {returnPct >= 0 ? "+" : ""}
                    {returnPct.toFixed(2)}%
                  </span>
                )}
              </div>
            </div>

            {/* Cell 2: Net & Floating PnL */}
            <div className="flex flex-col justify-between px-4 py-3">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                {isPaper ? "组合净盈亏" : "今日组合盈亏"}
              </span>
              {accountLoading ? (
                <div className="mt-1.5 h-[22px] w-20 animate-pulse rounded bg-surface-2" />
              ) : realPnl == null ? (
                <div className="mt-1.5 font-mono text-[16px] font-bold text-text-3">--</div>
              ) : (
                <div
                  className={cn(
                    "mt-1.5 font-display text-[19px] leading-none font-extrabold tracking-tight tnum",
                    totalPnl >= 0 ? "text-bull" : "text-bear"
                  )}
                >
                  {formatSignedUsd(totalPnl)}
                </div>
              )}
              <div className="mt-1 flex items-center gap-2 font-mono text-[10px] text-text-3 tnum">
                <span>浮盈 {realEquity != null ? formatSignedUsd(unrealizedPnl) : "--"}</span>
                <span>·</span>
                <span>实结 {realEquity != null ? formatSignedUsd(realizedPnl) : "--"}</span>
              </div>
            </div>

            {/* Cell 3: Win Rate & Profit Factor */}
            <div className="flex flex-col justify-between px-4 py-3">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                胜率 · 盈亏比
              </span>
              <div className="mt-1.5 flex items-baseline gap-2 font-display text-[19px] leading-none font-extrabold tracking-tight text-text tnum">
                <span>{winRate != null ? `${winRate.toFixed(1)}%` : "--"}</span>
                <span className="font-mono text-[11px] font-semibold text-text-3">
                  PF {profitFactor != null ? profitFactor.toFixed(2) : "--"}
                </span>
              </div>
              <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                {`累计结算 ${totalTrades} 笔回合`}
              </div>
            </div>

            {/* Cell 4: Max Drawdown */}
            <div className="flex flex-col justify-between px-4 py-3">
              <div className="flex items-center justify-between font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                <span>当前回撤</span>
                <span className="text-text-2 tnum">红线 {maxDrawdownLimit}%</span>
              </div>
              <div className="mt-1.5 flex items-baseline gap-1.5 font-display text-[19px] leading-none font-extrabold tracking-tight text-text tnum">
                <span className={currentDrawdown > maxDrawdownLimit * 0.6 ? "text-bear" : "text-text"}>
                  -{currentDrawdown.toFixed(2)}%
                </span>
              </div>
              <div className="mt-1.5 flex items-center gap-2">
                <div className="h-[3px] flex-1 overflow-hidden rounded-full bg-surface-2">
                  <div
                    className="h-full transition-all duration-300"
                    style={{
                      width: `${Math.max(2, ddRatio)}%`,
                      background:
                        ddRatio > 70 ? "#ff4d6d" : ddRatio > 40 ? "#ffb84d" : "#3df584",
                    }}
                  />
                </div>
                <span className="font-mono text-[9.5px] text-text-3 tnum">
                  余量 {safetyHeadroomPct}%
                </span>
              </div>
            </div>

            {/* Cell 5: Active Engines & Exposure */}
            <div className="flex flex-col justify-between px-4 py-3">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                托管引擎 · 仓位
              </span>
              <div className="mt-1.5 flex items-baseline gap-1.5 font-display text-[19px] leading-none font-extrabold tracking-tight text-text tnum">
                <span>{activeDepCount}</span>
                <span className="font-mono text-[11px] font-semibold text-text-3">
                  / {deployments.length} 运行
                </span>
              </div>
              <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                持仓 {openPositions.length} · 挂单 {openOrders.length} · 利用率 {allocationStats.utilPct.toFixed(0)}%
              </div>
            </div>

            {/* Cell 6: Runtime & Risk Guard */}
            <div className="flex flex-col justify-between px-4 py-3">
              <div className="flex items-center justify-between font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                <span>防火墙状态</span>
                <Link
                  to="/risk"
                  className="text-accent-text no-underline hover:underline"
                >
                  调节
                </Link>
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 font-display text-[15px] leading-none font-extrabold">
                <span className={newEntriesBlocked ? "volt-led-bear" : "volt-led-bull"} />
                <span className={newEntriesBlocked ? "text-bear" : "text-bull"}>
                  {newEntriesBlocked ? "已禁止开新仓" : "护栏正常"}
                </span>
              </div>
              <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                日亏余量 {realEquity != null ? formatUsd(dailyLossRemainingUsd) : "--"} · {fastTrackMs && fastTrackMs > 0 ? `${Math.round(fastTrackMs)}ms` : "实时"}
              </div>
            </div>
          </div>
        </VoltCard>

        {/* ── MAIN 12-COLUMN INSTITUTIONAL WORKSPACE (LEFT 8: DUAL CHART + DOCK | RIGHT 4: ALLOCATION + ENGINES + PULSE) ── */}
        <div className="grid flex-1 items-start gap-3.5 lg:grid-cols-12">
          {/* LEFT STAGE (8 COLS) */}
          <div className="flex min-w-0 flex-col gap-3.5 lg:col-span-8">
            {/* 1. PORTFOLIO EQUITY + UNDERWATER DRAWDOWN DUAL STAGE */}
            <VoltCard className="p-4 lg:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <VoltCardTitle icon={analyticsTab === "equity" ? <TrendingUp /> : <BarChart3 />}>
                    {analyticsTab === "equity" ? "组合净值与水下回撤" : "Tearsheet 绩效与实盘诊断"}
                  </VoltCardTitle>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {pendingApprovalCount > 0 && (
                    <ClickSpark sparkColor={accentHex} sparkCount={8} sparkRadius={18}>
                      <VoltButton size="sm" variant="accent" onClick={() => setCopilotOpen(true)}>
                        待审批 ({pendingApprovalCount})
                      </VoltButton>
                    </ClickSpark>
                  )}

                  {analyticsTab === "equity" && (
                    <div
                      className={cn(
                        "inline-flex items-center border border-border bg-surface p-0.5 font-mono text-[10.5px]",
                        isCyber ? "rounded-[3px]" : "rounded-[7px]"
                      )}
                    >
                      {(["7D", "30D", "90D", "ALL"] as RangeWindow[]).map((rw) => (
                        <button
                          key={rw}
                          type="button"
                          onClick={() => setRangeWindow(rw)}
                          className={cn(
                            "cursor-pointer px-2 py-0.5 font-semibold transition",
                            isCyber ? "rounded-[2px]" : "rounded-[5px]",
                            rangeWindow === rw
                              ? "bg-surface-2 text-text"
                              : "text-text-3 hover:text-text-2"
                          )}
                        >
                          {rw}
                        </button>
                      ))}
                    </div>
                  )}

                  <RubberSegment
                    aria-label="收益分析视图切换"
                    size="sm"
                    radius={isCyber ? 3 : 8}
                    trackColor="var(--surface)"
                    thumbColor="var(--accent)"
                    textColor="var(--text-2)"
                    activeTextColor="var(--on-accent)"
                    equalSlots={false}
                    value={analyticsTab}
                    onChange={(v) => setAnalyticsTab(v as AnalyticsTab)}
                    items={[
                      { value: "equity", label: "净值 & 回撤" },
                      { value: "tearsheet", label: "诊断体检" },
                    ]}
                  />
                </div>
              </div>

              <div className="mt-3.5">
                {analyticsTab === "equity" ? (
                  <DualEquityDrawdownStage
                    series={activeSeries}
                    underwater={activeUnderwater}
                    currentDrawdownPct={currentDrawdown}
                    maxDrawdownPct={maxDrawdown}
                    baselineEquity={realEquity}
                    maxDrawdownLimit={maxDrawdownLimit}
                    isCyber={isCyber}
                    loading={accountLoading}
                    errorMessage={accountErrorMessage}
                    onRetry={handleRetryAccount}
                    hover={chartHover}
                    onHover={setChartHover}
                  />
                ) : (
                  /* QuantConnect Tearsheet Red/Green Diagnostic Panel */
                  <div className="space-y-3">
                    <div className="grid gap-2.5 sm:grid-cols-4">
                      {[
                        {
                          label: "PROFIT FACTOR",
                          title: "盈亏比",
                          val: profitFactor != null ? profitFactor.toFixed(2) : "--",
                          ok: profitFactor != null && profitFactor >= 1.5,
                          sub: "目标 > 1.50",
                        },
                        {
                          label: "WIN RATE",
                          title: "胜率",
                          val: winRate != null ? `${winRate.toFixed(1)}%` : "--",
                          ok: winRate != null && winRate >= 50,
                          sub: `${totalTrades} 笔统计`,
                        },
                        {
                          label: "MAX DRAWDOWN",
                          title: "最大回撤",
                          val: `-${maxDrawdown.toFixed(2)}%`,
                          ok: maxDrawdown < maxDrawdownLimit * 0.7,
                          sub: `红线 -${maxDrawdownLimit}%`,
                        },
                        {
                          label: "READINESS",
                          title: "实盘准入",
                          val: `${readinessCounts.passed}/${readinessCounts.total || 0}`,
                          ok: Boolean(readiness?.can_start_live_small),
                          sub: readiness?.can_start_live_small ? "满足小仓实盘" : "建议先模拟验证",
                        },
                      ].map((m) => (
                        <div
                          key={m.label}
                          className={cn(
                            "border border-border bg-surface p-3.5",
                            isCyber ? "rounded-[4px]" : "rounded-[10px]"
                          )}
                        >
                          <div className="flex items-center justify-between font-mono text-[9.5px] text-text-3">
                            <span>{m.label}</span>
                            <StatusMark
                              status={m.ok ? "done" : "pending"}
                              size={12}
                              doneColor="#3df584"
                              color="#71717a"
                            />
                          </div>
                          <div className="mt-1.5 font-display text-[21px] font-extrabold text-text tnum">
                            {m.val}
                          </div>
                          <div className="mt-1 font-mono text-[10px] text-text-3">
                            {m.title} · {m.sub}
                          </div>
                        </div>
                      ))}
                    </div>

                    {/* Diagnostic Heuristics Checklist */}
                    <div
                      className={cn(
                        "divide-y divide-border/60 border border-border bg-surface font-mono text-[11.5px]",
                        isCyber ? "rounded-[4px]" : "rounded-[10px]"
                      )}
                    >
                      {[
                        {
                          ok: !newEntriesBlocked,
                          title: "全局账户防火墙校验",
                          detail: newEntriesBlocked ? "当前存在活跃锁定，自动拦截新开仓" : `安全余量 ${safetyHeadroomPct}% · 日亏上限 -${dailyLossLimit}%`,
                        },
                        {
                          ok: exchangeOk || isPaper,
                          title: "执行与撮合通道心跳",
                          detail: isPaper
                            ? "Paper 模拟撮合引擎已就绪"
                            : exchangeOk
                              ? `实盘接口已连通 (${fastTrackMs ? `${Math.round(fastTrackMs)}ms` : "正常"})`
                              : "实盘接口未连通，请在设置页检查凭证",
                        },
                        {
                          ok: activeDepCount > 0,
                          title: "策略自动化托管覆盖",
                          detail:
                            activeDepCount > 0
                              ? `${activeDepCount} 套策略运行中，自动监听周期信号`
                              : "尚无运行中策略，可从右侧一键部署量化范式",
                        },
                      ].map((check, i) => (
                        <div key={i} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                          <div className="flex items-center gap-2.5">
                            <StatusMark
                              status={check.ok ? "done" : "pending"}
                              size={14}
                              doneColor="#3df584"
                              color="#ffb84d"
                            />
                            <span className="font-semibold text-text">{check.title}</span>
                          </div>
                          <span className="text-right text-[11px] text-text-3">{check.detail}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </VoltCard>

            {/* 2. QUANTCONNECT UNIFIED BOTTOM DOCK (POSITIONS / ORDERS / STRATEGY DEALS / ENGINE LOGS) */}
            <VoltCard className="flex flex-1 flex-col p-4 lg:p-5">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2.5">
                <RubberSegment
                  aria-label="运行台明细切换"
                  size="sm"
                  radius={isCyber ? 4 : 8}
                  trackColor="var(--surface)"
                  thumbColor="var(--accent)"
                  textColor="var(--text-2)"
                  activeTextColor="var(--on-accent)"
                  equalSlots={false}
                  value={detailTab}
                  onChange={(val) => setDetailTab(val as DetailTab)}
                  items={[
                    { value: "positions", label: `当前持仓 (${openPositions.length})` },
                    { value: "orders", label: `当前挂单 (${openOrders.length})` },
                    { value: "deals", label: `策略回合 (${recentDeals.length})` },
                    { value: "logs", label: `执行日志 (${engineEvents.length})` },
                  ]}
                />

                <div className="flex items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                  <Activity className="size-3.5 text-accent-text" />
                  <span>{isPaper ? "PAPER EXECUTION DOCK" : "LIVE OMS DOCK"}</span>
                </div>
              </div>

              <AnimatePresence mode="wait" initial={false}>
                <motion.div
                  key={detailTab}
                  initial={reduce ? { opacity: 1 } : { opacity: 0, y: 4 }}
                  animate={reduce ? { opacity: 1 } : { opacity: 1, y: 0 }}
                  exit={reduce ? { opacity: 0 } : { opacity: 0, y: -3 }}
                  transition={{ duration: 0.13, ease: [0.16, 1, 0.3, 1] }}
                  className="overflow-x-auto"
                >
                  {detailTab === "positions" && (
                    <div className="space-y-2.5">
                      {openPositions.length > 0 && (
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/65 px-2.5 py-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {/* Strategy Filter Dropdown */}
                            <div className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border bg-card px-2 text-[11px]">
                              <Filter className="size-3 text-text-3" />
                              <select
                                aria-label="按策略筛选持仓"
                                value={activeStrategyFilter}
                                onChange={(e) => setPosStrategyFilter(e.target.value)}
                                className="max-w-[180px] cursor-pointer truncate bg-transparent font-medium text-text focus:outline-none"
                              >
                                <option value="all">
                                  全部策略 ({openPositions.length} 笔)
                                </option>
                                {positionStrategySummaries.map((g) => (
                                  <option key={g.key} value={g.key}>
                                    {g.label} ({g.count}) {formatSignedUsd(g.totalPnl)}
                                  </option>
                                ))}
                              </select>
                            </div>

                            {/* Symbol Search */}
                            <div className="relative w-32">
                              <Search className="pointer-events-none absolute left-2 top-1/2 size-3 -translate-y-1/2 text-text-3" />
                              <input
                                value={posSymbolQuery}
                                onChange={(e) => setPosSymbolQuery(e.target.value)}
                                placeholder="搜币种…"
                                className="h-7 w-full rounded-md border border-border bg-card pl-6.5 pr-2 font-mono text-[11px] text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
                              />
                            </div>

                            {/* Sort */}
                            <select
                              aria-label="持仓排序"
                              value={posSort}
                              onChange={(e) => setPosSort(e.target.value as PositionSort)}
                              className="h-7 cursor-pointer rounded-md border border-border bg-card px-2 text-[11px] font-medium text-text-2 focus:border-accent focus:outline-none"
                            >
                              <option value="pnl_desc">浮盈高 → 低</option>
                              <option value="pnl_asc">浮亏优先</option>
                              <option value="size_desc">仓位大 → 小</option>
                            </select>

                            {(activeStrategyFilter !== "all" || posSymbolQuery.trim()) && (
                              <button
                                type="button"
                                onClick={() => {
                                  setPosStrategyFilter("all");
                                  setPosSymbolQuery("");
                                }}
                                className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-md border border-border bg-card px-2 text-[11px] text-text-2 transition hover:border-border-hover hover:text-text"
                              >
                                <X className="size-3" />
                                <span>清除</span>
                              </button>
                            )}
                          </div>

                          <div className="flex items-center gap-1.5">
                            {effectivePosGrouped && groupedFilteredPositions.length > 0 && (
                              <button
                                type="button"
                                onClick={() => {
                                  const allOpen = groupedFilteredPositions.every(
                                    (g) => expandedStrategyGroups[g.key],
                                  );
                                  const next: Record<string, boolean> = {};
                                  for (const g of groupedFilteredPositions) {
                                    next[g.key] = !allOpen;
                                  }
                                  setExpandedStrategyGroups(next);
                                }}
                                className="h-7 cursor-pointer rounded-md border border-border bg-card px-2 text-[11px] font-medium text-text-2 transition hover:border-border-hover hover:text-text"
                              >
                                {groupedFilteredPositions.every((g) => expandedStrategyGroups[g.key])
                                  ? "全部收起"
                                  : "展开全部"}
                              </button>
                            )}

                            {positionStrategySummaries.length > 1 && (
                              <div
                                className="inline-flex rounded-md border border-border bg-card p-[2px] text-[11px]"
                                role="group"
                                aria-label="持仓展示模式"
                              >
                                <button
                                  type="button"
                                  onClick={() => setPosViewMode("grouped")}
                                  className={cn(
                                    "cursor-pointer rounded px-2 py-0.5 font-medium transition-colors",
                                    effectivePosGrouped
                                      ? "bg-accent text-on-accent font-semibold"
                                      : "text-text-2 hover:text-text",
                                  )}
                                >
                                  按策略折叠
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setPosViewMode("flat")}
                                  className={cn(
                                    "cursor-pointer rounded px-2 py-0.5 font-medium transition-colors",
                                    !effectivePosGrouped
                                      ? "bg-accent text-on-accent font-semibold"
                                      : "text-text-2 hover:text-text",
                                  )}
                                >
                                  平铺明细
                                </button>
                              </div>
                            )}
                          </div>
                        </div>
                      )}

                      {openPositions.length === 0 ? (
                        <div className="py-8 text-center font-mono text-[11.5px] text-text-3">
                          当前无持仓 · 策略运行并触发信号后，持仓、止损保护与浮盈将实时同步于此
                        </div>
                      ) : filteredPositions.length === 0 ? (
                        <div className="py-8 text-center font-mono text-[11.5px] text-text-3">
                          当前筛选条件下没有持仓
                        </div>
                      ) : effectivePosGrouped ? (
                        <div className="max-h-[440px] space-y-2 overflow-y-auto pr-0.5">
                          {groupedFilteredPositions.map((group) => {
                            const isOpen = Boolean(expandedStrategyGroups[group.key]);
                            return (
                              <div
                                key={group.key}
                                className="overflow-hidden rounded-lg border border-border bg-surface/40"
                              >
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedStrategyGroups((prev) => ({
                                      ...prev,
                                      [group.key]: !prev[group.key],
                                    }))
                                  }
                                  className="flex w-full cursor-pointer items-center justify-between gap-3 px-3 py-2.5 text-left transition-colors hover:bg-surface"
                                >
                                  <div className="flex min-w-0 items-center gap-2">
                                    {isOpen ? (
                                      <ChevronDown className="size-3.5 shrink-0 text-text-3" />
                                    ) : (
                                      <ChevronRight className="size-3.5 shrink-0 text-text-3" />
                                    )}
                                    <span className="truncate font-display text-[12.5px] font-bold text-text">
                                      {group.label}
                                    </span>
                                    <span className="shrink-0 rounded-full border border-border bg-card px-2 py-0.5 font-mono text-[10.5px] font-semibold text-text-2 tnum">
                                      {group.count} 笔
                                    </span>
                                    <span className="hidden shrink-0 font-mono text-[10.5px] text-text-3 sm:inline tnum">
                                      {group.longCount > 0 ? `多 ${group.longCount}` : ""}
                                      {group.longCount > 0 && group.shortCount > 0 ? " / " : ""}
                                      {group.shortCount > 0 ? `空 ${group.shortCount}` : ""}
                                    </span>
                                  </div>

                                  <div className="flex shrink-0 items-center gap-3 font-mono text-[11.5px] tnum">
                                    <span className="hidden text-text-3 sm:inline">
                                      规模 {formatUsd(group.totalNotional)}
                                    </span>
                                    <span
                                      className={cn(
                                        "font-bold",
                                        group.totalPnl >= 0 ? "text-bull" : "text-bear",
                                      )}
                                    >
                                      {formatSignedUsd(group.totalPnl)}
                                    </span>
                                  </div>
                                </button>

                                {isOpen && (
                                  <div className="overflow-x-auto border-t border-border/70 bg-card/60">
                                    <table className="w-full border-collapse text-left font-mono text-[11.5px]">
                                      <thead>
                                        <tr className="border-b border-border/70 bg-surface/80 text-[10px] uppercase tracking-wider text-text-3">
                                          <th className="py-1.5 pl-3 pr-2 font-medium">标的</th>
                                          <th className="py-1.5 pr-2 font-medium">方向</th>
                                          <th className="py-1.5 pr-2 text-right font-medium">均价 → 现价</th>
                                          <th className="py-1.5 pr-2 text-right font-medium">规模</th>
                                          <th className="py-1.5 pr-2 text-right font-medium">止损 / 止盈</th>
                                          <th className="py-1.5 pr-2 text-right font-medium">未实现盈亏</th>
                                          <th className="py-1.5 pr-3 text-right font-medium">操作</th>
                                        </tr>
                                      </thead>
                                      <tbody className="divide-y divide-border/50">
                                        {group.positions.map((pos) => (
                                          <tr key={pos.id} className="transition-colors hover:bg-surface/60">
                                            <td className="py-2 pl-3 pr-2">
                                              <div className="flex items-center gap-1.5 font-bold text-text">
                                                <SymbolIcon symbol={pos.symbol} size="sm" />
                                                <span>{pos.symbol}</span>
                                                {pos.subTag && (
                                                  <span className="rounded bg-surface px-1 py-0.5 text-[9.5px] font-medium text-text-3">
                                                    {pos.subTag}
                                                  </span>
                                                )}
                                              </div>
                                            </td>
                                            <td className="py-2 pr-2">
                                              <span
                                                className={cn(
                                                  "px-1.5 py-0.5 text-[10px] font-bold",
                                                  badgeRadius,
                                                  pos.side === "LONG" || pos.side === "BUY"
                                                    ? "bg-bull-soft text-bull"
                                                    : "bg-bear-soft text-bear",
                                                )}
                                              >
                                                {pos.side}
                                              </span>
                                            </td>
                                            <td className="py-2 pr-2 text-right tnum text-text-2">
                                              {pos.entryPrice.toFixed(2)} →{" "}
                                              <strong className="text-text">{pos.currentPrice.toFixed(2)}</strong>
                                            </td>
                                            <td className="py-2 pr-2 text-right tnum text-text-2">{pos.sizeLabel}</td>
                                            <td className="py-2 pr-2 text-right tnum text-[10.5px] text-text-3">
                                              {pos.sl ? pos.sl.toFixed(2) : "--"} / {pos.tp ? pos.tp.toFixed(2) : "--"}
                                            </td>
                                            <td
                                              className={cn(
                                                "py-2 pr-2 text-right font-bold tnum",
                                                pos.pnl >= 0 ? "text-bull" : "text-bear",
                                              )}
                                            >
                                              {formatSignedUsd(pos.pnl)}{" "}
                                              <span className="text-[10px]">
                                                ({pos.pnlPct >= 0 ? "+" : ""}
                                                {pos.pnlPct.toFixed(2)}%)
                                              </span>
                                            </td>
                                            <td className="py-2 pr-3 text-right">
                                              <VoltButton
                                                size="sm"
                                                variant="danger"
                                                onClick={() => {
                                                  if (pos.kind === "paper") {
                                                    closePaper.mutate(
                                                      { signalId: pos.signalId, reason: "cockpit_manual_close" },
                                                      { onSuccess: () => notify("已平仓", `${pos.symbol} 模拟持仓已结算`, "bull") },
                                                    );
                                                  } else {
                                                    closeLivePosition.mutate(pos.id, {
                                                      onSuccess: () => notify("已提交平仓", `${pos.symbol} 平仓指令已下发`, "bull"),
                                                    });
                                                  }
                                                }}
                                              >
                                                平仓
                                              </VoltButton>
                                            </td>
                                          </tr>
                                        ))}
                                      </tbody>
                                    </table>
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      ) : (
                        <div className="max-h-[440px] overflow-auto rounded-lg border border-border/60">
                          <table className="w-full border-collapse text-left font-mono text-[12px]">
                            <thead className="sticky top-0 z-10 bg-surface">
                              <tr className="border-b border-border text-[10px] uppercase tracking-wider text-text-3">
                                <th className="py-2 pl-3 pr-3 font-medium">标的</th>
                                <th className="py-2 pr-3 font-medium">方向 / 所属策略</th>
                                <th className="py-2 pr-3 text-right font-medium">均价 → 现价</th>
                                <th className="py-2 pr-3 text-right font-medium">仓位规模</th>
                                <th className="py-2 pr-3 text-right font-medium">止损 / 止盈</th>
                                <th className="py-2 pr-3 text-right font-medium">未实现盈亏</th>
                                <th className="py-2 pr-3 text-right font-medium">操作</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-border/50">
                              {filteredPositions.map((pos) => (
                                <tr key={pos.id} className="transition-colors hover:bg-surface/70">
                                  <td className="py-2 pl-3 pr-3">
                                    <div className="flex items-center gap-2 font-bold text-text">
                                      <SymbolIcon symbol={pos.symbol} size="sm" />
                                      <span>{pos.symbol}</span>
                                    </div>
                                  </td>
                                  <td className="max-w-[210px] py-2 pr-3">
                                    <div className="flex items-center gap-1.5">
                                      <span
                                        className={cn(
                                          "shrink-0 px-1.5 py-0.5 text-[10px] font-bold",
                                          badgeRadius,
                                          pos.side === "LONG" || pos.side === "BUY"
                                            ? "bg-bull-soft text-bull"
                                            : "bg-bear-soft text-bear",
                                        )}
                                      >
                                        {pos.side}
                                      </span>
                                      <span
                                        className="truncate font-sans text-[11px] text-text-2"
                                        title={pos.strategyLabel}
                                      >
                                        {pos.strategyLabel}
                                      </span>
                                    </div>
                                  </td>
                                  <td className="py-2 pr-3 text-right tnum text-text-2">
                                    {pos.entryPrice.toFixed(2)} →{" "}
                                    <strong className="text-text">{pos.currentPrice.toFixed(2)}</strong>
                                  </td>
                                  <td className="py-2 pr-3 text-right tnum text-text-2">{pos.sizeLabel}</td>
                                  <td className="py-2 pr-3 text-right tnum text-[11px] text-text-3">
                                    {pos.sl ? pos.sl.toFixed(2) : "--"} / {pos.tp ? pos.tp.toFixed(2) : "--"}
                                  </td>
                                  <td
                                    className={cn(
                                      "py-2 pr-3 text-right font-bold tnum",
                                      pos.pnl >= 0 ? "text-bull" : "text-bear",
                                    )}
                                  >
                                    {formatSignedUsd(pos.pnl)}{" "}
                                    <span className="text-[10.5px]">
                                      ({pos.pnlPct >= 0 ? "+" : ""}
                                      {pos.pnlPct.toFixed(2)}%)
                                    </span>
                                  </td>
                                  <td className="py-2 pr-3 text-right">
                                    <VoltButton
                                      size="sm"
                                      variant="danger"
                                      onClick={() => {
                                        if (pos.kind === "paper") {
                                          closePaper.mutate(
                                            { signalId: pos.signalId, reason: "cockpit_manual_close" },
                                            { onSuccess: () => notify("已平仓", `${pos.symbol} 模拟持仓已结算`, "bull") },
                                          );
                                        } else {
                                          closeLivePosition.mutate(pos.id, {
                                            onSuccess: () => notify("已提交平仓", `${pos.symbol} 平仓指令已下发`, "bull"),
                                          });
                                        }
                                      }}
                                    >
                                      平仓
                                    </VoltButton>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  )}

                  {detailTab === "orders" && (
                    <div className="max-h-[420px] overflow-auto">
                    <table className="w-full border-collapse text-left font-mono text-[12px]">
                      <thead className="sticky top-0 z-10 bg-surface">
                        <tr className="border-b border-border text-[10px] uppercase tracking-wider text-text-3">
                          <th className="py-2 pl-3 pr-3 font-medium">标的</th>
                          <th className="py-2 pr-3 font-medium">方向 / 类型</th>
                          <th className="py-2 pr-3 text-right font-medium">委托价</th>
                          <th className="py-2 pr-3 text-right font-medium">数量 / 金额</th>
                          <th className="py-2 pr-3 font-medium">状态</th>
                          <th className="py-2 pr-3 text-right font-medium">操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50">
                        {openOrders.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="py-8 text-center text-[11.5px] text-text-3">
                              当前无未成交挂单
                            </td>
                          </tr>
                        ) : (
                          openOrders.map((o) => (
                            <tr key={o.id} className="transition-colors hover:bg-surface/70">
                              <td className="py-2.5 pl-3 pr-3">
                                <div className="flex items-center gap-2 font-bold text-text">
                                  <SymbolIcon symbol={o.symbol} size="sm" />
                                  <span>{o.symbol}</span>
                                </div>
                              </td>
                              <td className="py-2.5 pr-3">
                                <span
                                  className={cn(
                                    "mr-1.5 px-1.5 py-0.5 text-[10px] font-bold",
                                    badgeRadius,
                                    o.side === "LONG" || o.side === "BUY"
                                      ? "bg-bull-soft text-bull"
                                      : "bg-bear-soft text-bear"
                                  )}
                                >
                                  {o.side}
                                </span>
                                <span className="text-[11px] text-text-3">{o.type}</span>
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text">
                                {o.price > 0 ? o.price.toFixed(2) : "市价"}
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text-2">{o.qtyLabel}</td>
                              <td className="py-2.5 pr-3 text-[11px] uppercase text-warn">{o.status}</td>
                              <td className="py-2.5 pr-3 text-right">
                                <VoltButton
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => {
                                    if (o.kind === "paper") {
                                      closePaper.mutate(
                                        { signalId: o.signalId, reason: "cockpit_cancel_order" },
                                        { onSuccess: () => notify("已撤单", `${o.symbol} 模拟挂单已撤销`, "amber") }
                                      );
                                    } else {
                                      cancelLiveOrder.mutate(o.id, {
                                        onSuccess: () => notify("已提交撤单", `${o.symbol} 挂单撤销请求已发送`, "amber"),
                                      });
                                    }
                                  }}
                                >
                                  撤单
                                </VoltButton>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                    </div>
                  )}

                  {detailTab === "deals" && (
                    <div className="max-h-[420px] overflow-auto">
                    <table className="w-full border-collapse text-left font-mono text-[12px]">
                      <thead className="sticky top-0 z-10 bg-surface">
                        <tr className="border-b border-border text-[10px] uppercase tracking-wider text-text-3">
                          <th className="py-2 pl-3 pr-3 font-medium">标的</th>
                          <th className="py-2 pr-3 font-medium">方向 / 策略</th>
                          <th className="py-2 pr-3 text-right font-medium">开仓 → 平仓价</th>
                          <th className="py-2 pr-3 text-right font-medium">回合净盈亏</th>
                          <th className="py-2 pr-3 font-medium">触发退出原因</th>
                          <th className="py-2 pr-3 text-right font-medium">结算时间</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50">
                        {recentDeals.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="py-8 text-center text-[11.5px] text-text-3">
                              暂无已结算策略回合（3Commas Deal 视角将在首笔平仓后按完整进出场周期聚合）
                            </td>
                          </tr>
                        ) : (
                          recentDeals.map((f) => (
                            <tr key={f.id} className="transition-colors hover:bg-surface/70">
                              <td className="py-2.5 pl-3 pr-3">
                                <div className="flex items-center gap-2 font-bold text-text">
                                  <SymbolIcon symbol={f.symbol} size="sm" />
                                  <span>{f.symbol}</span>
                                </div>
                              </td>
                              <td className="py-2.5 pr-3">
                                <span
                                  className={cn(
                                    "mr-1.5 px-1.5 py-0.5 text-[10px] font-bold",
                                    badgeRadius,
                                    f.side === "LONG" || f.side === "BUY"
                                      ? "bg-bull-soft text-bull"
                                      : "bg-bear-soft text-bear"
                                  )}
                                >
                                  {f.side}
                                </span>
                                <span className="text-[11px] text-text-3">{f.source}</span>
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text-2">
                                {f.entryPrice.toFixed(2)} →{" "}
                                {f.exitPrice != null ? f.exitPrice.toFixed(2) : "--"}
                              </td>
                              <td
                                className={cn(
                                  "py-2.5 pr-3 text-right font-bold tnum",
                                  f.pnl >= 0 ? "text-bull" : "text-bear"
                                )}
                              >
                                {formatSignedUsd(f.pnl)}{" "}
                                <span className="text-[10.5px]">
                                  ({f.pnlPct >= 0 ? "+" : ""}
                                  {f.pnlPct.toFixed(2)}%)
                                </span>
                              </td>
                              <td className="py-2.5 pr-3 text-[11px] text-text-2">{f.reason}</td>
                              <td className="py-2.5 pr-3 text-right text-[11px] text-text-3">
                                {f.time
                                  ? new Date(f.time).toLocaleString("zh-CN", {
                                      month: "2-digit",
                                      day: "2-digit",
                                      hour: "2-digit",
                                      minute: "2-digit",
                                    })
                                  : "--"}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                    </div>
                  )}

                  {detailTab === "logs" && (
                    <div
                      className={cn(
                        "max-h-[420px] divide-y divide-border/50 overflow-y-auto border border-border bg-surface font-mono text-[11.5px]",
                        isCyber ? "rounded-[4px]" : "rounded-[8px]"
                      )}
                    >
                      {engineEvents.map((ev) => (
                        <div key={ev.id} className="flex items-center gap-3 px-3.5 py-2.5">
                          <span className="shrink-0 text-[10.5px] text-text-3 tnum">{ev.time}</span>
                          <span
                            className={cn(
                              "shrink-0 px-1.5 py-0.2 text-[9.5px] font-bold",
                              badgeRadius,
                              ev.tone === "bull"
                                ? "bg-bull-soft text-bull"
                                : ev.tone === "bear"
                                  ? "bg-bear-soft text-bear"
                                  : ev.tone === "warn"
                                    ? "bg-warn/15 text-warn"
                                    : "bg-info/15 text-info"
                            )}
                          >
                            {ev.tag}
                          </span>
                          <span className="truncate text-text-2">{ev.text}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </motion.div>
              </AnimatePresence>
            </VoltCard>
          </div>

          {/* RIGHT RAIL (4 COLS): PORTFOLIO ALLOCATION + RUNNING ENGINES + FMZ LIVE PULSE FEED */}
          <div className="flex min-w-0 flex-col gap-3.5 lg:col-span-4">
            {/* 3. BITSGAP / HYPERLIQUID CAPITAL ALLOCATION & EXPOSURE BAR */}
            <VoltCard className="p-4">
              <div className="flex items-center justify-between gap-2">
                <VoltCardTitle icon={<Shield />}>组合资金与风险敞口</VoltCardTitle>
                <span className="font-mono text-[10.5px] font-semibold text-text-2 tnum">
                  利用率 {allocationStats.utilPct.toFixed(1)}%
                </span>
              </div>

              {/* Segmented Allocation Bar */}
              <div className="mt-3 flex h-2 w-full overflow-hidden rounded-full bg-surface-2">
                {allocationStats.longUsd > 0 && (
                  <div
                    className="h-full bg-bull transition-all duration-300"
                    style={{ width: `${Math.min(100, (allocationStats.longUsd / Math.max(totalEquity, 1)) * 100)}%` }}
                    title={`多头敞口 ${formatUsd(allocationStats.longUsd)}`}
                  />
                )}
                {allocationStats.shortUsd > 0 && (
                  <div
                    className="h-full bg-bear transition-all duration-300"
                    style={{ width: `${Math.min(100, (allocationStats.shortUsd / Math.max(totalEquity, 1)) * 100)}%` }}
                    title={`空头敞口 ${formatUsd(allocationStats.shortUsd)}`}
                  />
                )}
                <div
                  className="h-full bg-border-hover/70 transition-all duration-300"
                  style={{ width: `${allocationStats.freePct}%` }}
                  title={`空闲可用 ${allocationStats.freePct.toFixed(1)}%`}
                />
              </div>

              <div className="mt-3 grid grid-cols-3 gap-2 font-mono text-[10.5px]">
                <div className={cn("border border-border bg-surface px-2.5 py-2", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                  <div className="text-[9.5px] text-text-3">可用现金</div>
                  <div className="mt-0.5 font-bold text-text tnum">{allocationStats.freePct.toFixed(0)}%</div>
                </div>
                <div className={cn("border border-border bg-surface px-2.5 py-2", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                  <div className="text-[9.5px] text-text-3">净多空敞口</div>
                  <div
                    className={cn(
                      "mt-0.5 font-bold tnum",
                      allocationStats.netExposurePct > 0
                        ? "text-bull"
                        : allocationStats.netExposurePct < 0
                          ? "text-bear"
                          : "text-text"
                    )}
                  >
                    {allocationStats.netExposurePct > 0 ? "+" : ""}
                    {allocationStats.netExposurePct.toFixed(1)}%
                  </div>
                </div>
                <div className={cn("border border-border bg-surface px-2.5 py-2", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                  <div className="text-[9.5px] text-text-3">日亏安全垫</div>
                  <div
                    className={cn(
                      "mt-0.5 font-bold tnum",
                      dailyLossRemainingPct <= dailyLossLimit * 0.25 ? "text-bear" : "text-bull"
                    )}
                  >
                    {dailyLossRemainingPct.toFixed(1)}%
                  </div>
                </div>
              </div>
            </VoltCard>

            {/* 4. ACTIVE STRATEGIES OR COMPACT QUANT ARCHETYPES */}
            <VoltCard className="p-4">
              <div className="mb-3 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <VoltCardTitle icon={deployments.length > 0 ? <Cpu /> : <Flame />}>
                    {deployments.length > 0 ? "在跑策略引擎" : "策略范式快启"}
                  </VoltCardTitle>
                  <span
                    className={cn(
                      "border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] font-semibold text-text-2 tnum",
                      badgeRadius
                    )}
                  >
                    {activeDepCount}/{deployments.length}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <ClickSpark sparkColor={accentHex} sparkCount={8} sparkRadius={16}>
                    <Link to="/factory?action=new" className="no-underline">
                      <VoltButton size="sm" variant="accent" icon={<Plus />}>
                        新建
                      </VoltButton>
                    </Link>
                  </ClickSpark>
                  <Link to="/factory" className="no-underline">
                    <VoltButton size="sm" variant="secondary" icon={<SlidersHorizontal />}>
                      工坊
                    </VoltButton>
                  </Link>
                </div>
              </div>

              {depsLoading ? (
                <div className="py-8 text-center font-mono text-[12px] text-text-3">正在同步托管策略…</div>
              ) : deployments.length === 0 ? (
                <div className="space-y-2">
                  {QUANT_STRATEGY_ARCHETYPES.map((arch) => {
                    const spotColor =
                      arch.tone === "bull" ? "#3df584" : arch.tone === "info" ? "#38bdf8" : accentHex;
                    const tagClass =
                      arch.tone === "bull"
                        ? "bg-bull-soft text-bull border-bull/25"
                        : arch.tone === "info"
                          ? "bg-info/15 text-info border-info/25"
                          : "bg-accent-soft text-accent-text border-accent/25";
                    return (
                      <SpotlightCard
                        key={arch.id}
                        spotlightColor={spotColor}
                        intensity={0.1}
                        spotlightSize={170}
                        borderGlow={0.45}
                        className={cn("!p-3 !shadow-none", isCyber ? "!rounded-[5px]" : "!rounded-[9px]")}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="truncate font-display text-[13px] font-bold text-text">
                                {arch.title}
                              </span>
                              <span
                                className={cn(
                                  "shrink-0 border px-1.5 py-0.2 font-mono text-[9px] font-bold",
                                  badgeRadius,
                                  tagClass
                                )}
                              >
                                {arch.tag}
                              </span>
                            </div>
                            <div className="mt-0.5 font-mono text-[10px] text-text-3">
                              {arch.subtitle} · {arch.meta}
                            </div>
                          </div>

                          <button
                            type="button"
                            onClick={() => triggerCopilotPrompt(arch.prompt)}
                            className={cn(
                              "inline-flex shrink-0 cursor-pointer items-center gap-1 border border-accent/35 bg-accent-soft px-2.5 py-1 font-mono text-[10px] font-bold text-accent-text transition hover:bg-accent hover:text-on-accent",
                              badgeRadius
                            )}
                          >
                            <Play className="size-2.5 fill-current" />
                            <span>模拟</span>
                          </button>
                        </div>
                      </SpotlightCard>
                    );
                  })}
                </div>
              ) : (
                <div className="max-h-[430px] flex flex-col gap-2 overflow-y-auto pr-0.5">
                  {deployments.map((d) => {
                    const running = d.status === "active";
                    const posStats = openPosStatsByDepId.get(d.id);
                    const depKey = `dep:${d.id}`;
                    const isFilteringThis = activeStrategyFilter === depKey;
                    return (
                      <SpotlightCard
                        key={d.id}
                        spotlightColor={running ? "#3df584" : accentHex}
                        intensity={running ? 0.1 : 0.06}
                        spotlightSize={180}
                        borderGlow={isFilteringThis ? 0.75 : running ? 0.45 : 0.3}
                        className={cn(
                          "!p-2.5 !shadow-none",
                          isCyber ? "!rounded-[5px]" : "!rounded-[9px]",
                          isFilteringThis && "ring-1 ring-accent/70",
                        )}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <StatusMark
                                status={running ? "running" : "pending"}
                                size={12}
                                color={running ? "#3df584" : "#71717a"}
                                doneColor="#3df584"
                                spinDuration={2600}
                              />
                              <span className="truncate font-display text-[12.5px] font-bold text-text">
                                #{d.id} {d.name}
                              </span>
                              <span
                                className={cn(
                                  "shrink-0 px-1 py-0.2 font-mono text-[9px] font-bold uppercase",
                                  badgeRadius,
                                  d.execution_mode === "live"
                                    ? "bg-bear-soft text-bear"
                                    : "bg-accent-soft text-accent-text"
                                )}
                              >
                                {d.execution_mode}
                              </span>
                            </div>
                            <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                              {d.timeframe} · SL -{d.stop_loss_pct}% · TP +{d.take_profit_pct}% · R {d.risk_per_trade_pct}%
                            </div>
                          </div>

                          <div className="shrink-0 text-right font-mono">
                            {(() => {
                              const depPnl = d.total_pnl ?? d.realized_pnl;
                              return (
                                <div
                                  className={cn(
                                    "text-[12px] font-extrabold tnum",
                                    depPnl >= 0 ? "text-bull" : "text-bear"
                                  )}
                                >
                                  {formatSignedUsd(depPnl)}
                                </div>
                              );
                            })()}
                            <div className="text-[9.5px] text-text-3">
                              {d.total_orders} 笔{posStats ? ` · ${posStats.count} 仓` : ""}
                            </div>
                          </div>
                        </div>

                        <div className="mt-2 flex items-center justify-between border-t border-border/60 pt-1.5">
                          <div className="flex items-center gap-2">
                            <SquishSwitch
                              checked={running}
                              disabled={controlDeployment.isPending}
                              width={36}
                              height={18}
                              radius={9}
                              trackColor="#26262c"
                              trackOnColor="#3df584"
                              thumbColor="#e4e4e7"
                              thumbOnColor="#0a0a0c"
                              ariaLabel={running ? `暂停策略 ${d.name}` : `启动策略 ${d.name}`}
                              onChange={(nextOn) =>
                                controlDeployment.mutate(
                                  { id: d.id, action: nextOn ? "resume" : "pause" },
                                  {
                                    onSuccess: () =>
                                      notify(
                                        nextOn ? "策略已启动" : "策略已暂停",
                                        `${d.name} 状态已更新`,
                                        nextOn ? "bull" : "amber"
                                      ),
                                  }
                                )
                              }
                            />
                            <button
                              type="button"
                              disabled={controlDeployment.isPending}
                              onClick={() =>
                                controlDeployment.mutate(
                                  { id: d.id, action: "run-now" },
                                  {
                                    onSuccess: () =>
                                      notify("已触发即时评估", `${d.name} 已执行一次信号检查`, "amber"),
                                  }
                                )
                              }
                              className="inline-flex cursor-pointer items-center gap-1 font-mono text-[10.5px] text-text-3 transition hover:text-text"
                            >
                              <RefreshCw className="size-3" />
                              <span>扫描</span>
                            </button>
                            {posStats && posStats.count > 0 && (
                              <button
                                type="button"
                                onClick={() => {
                                  setDetailTab("positions");
                                  setPosStrategyFilter((cur) => (cur === depKey ? "all" : depKey));
                                }}
                                className={cn(
                                  "inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold transition",
                                  isFilteringThis
                                    ? "bg-accent text-on-accent"
                                    : "bg-surface text-text-2 hover:text-text",
                                )}
                              >
                                <Filter className="size-2.5" />
                                <span>{isFilteringThis ? "查看全部" : `看 ${posStats.count} 仓`}</span>
                              </button>
                            )}
                          </div>

                          <Link
                            to="/factory"
                            className="inline-flex items-center gap-0.5 font-mono text-[10.5px] font-semibold text-text-3 no-underline transition hover:text-accent-text"
                          >
                            <span>调参</span>
                            <ArrowUpRight className="size-3" />
                          </Link>
                        </div>
                      </SpotlightCard>
                    );
                  })}
                </div>
              )}
            </VoltCard>

            {/* 5. FMZ-STYLE LIVE ENGINE PULSE & DECISION FEED */}
            <VoltCard className="p-4">
              <div className="mb-2.5 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <VoltCardTitle icon={<Terminal />}>引擎实时决策流</VoltCardTitle>
                  <span className="inline-flex items-center gap-1 font-mono text-[9.5px] font-bold text-bull">
                    <Radio className="size-3 animate-pulse" />
                    <span>LIVE</span>
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setPulseTick((n) => n + 1)}
                  title="手动刷新引擎脉冲"
                  className="inline-flex cursor-pointer items-center gap-1 font-mono text-[10px] text-text-3 transition hover:text-text"
                >
                  <RefreshCw className="size-3" />
                  <span>刷新</span>
                </button>
              </div>

              <div
                className={cn(
                  "divide-y divide-border/55 border border-border bg-surface font-mono text-[10.5px]",
                  isCyber ? "rounded-[4px]" : "rounded-[8px]"
                )}
              >
                {engineEvents.map((ev) => (
                  <div key={ev.id} className="flex items-start gap-2 px-3 py-2 leading-snug">
                    <span className="mt-0.5 shrink-0 text-[9.5px] text-text-3 tnum">{ev.time}</span>
                    <span
                      className={cn(
                        "mt-0.5 shrink-0 px-1 py-0.2 text-[8.5px] font-bold",
                        badgeRadius,
                        ev.tone === "bull"
                          ? "bg-bull-soft text-bull"
                          : ev.tone === "bear"
                            ? "bg-bear-soft text-bear"
                            : ev.tone === "warn"
                              ? "bg-warn/15 text-warn"
                              : "bg-info/15 text-info"
                      )}
                    >
                      {ev.tag}
                    </span>
                    <span className="text-text-2">{ev.text}</span>
                  </div>
                ))}
              </div>

              <Link
                to="/risk"
                className="mt-3 flex items-center justify-between border border-border bg-surface px-3 py-2 font-mono text-[11px] text-text-2 no-underline transition hover:border-border-hover hover:text-text"
                style={{ borderRadius: isCyber ? 4 : 8 }}
              >
                <span className="flex items-center gap-1.5">
                  {newEntriesBlocked ? (
                    <ShieldAlert className="size-3.5 text-bear" />
                  ) : (
                    <ShieldCheck className="size-3.5 text-bull" />
                  )}
                  <span>风控压力测试与红线调节</span>
                </span>
                <ArrowUpRight className="size-3.5 text-text-3" />
              </Link>
            </VoltCard>
          </div>
        </div>
      </div>
    </div>
  );
}
