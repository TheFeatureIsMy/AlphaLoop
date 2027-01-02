import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Cpu,
  Flame,
  Layers,
  Menu,
  Play,
  Plus,
  RefreshCw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  TrendingDown,
  TrendingUp,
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
import { DailyDecisionCardWidget } from "./DailyDecisionCardWidget";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton, voltButtonClass } from "@/components/shell/VoltButton";
import { VoltCard, VoltCardTitle } from "@/components/shell/VoltCard";
import { ACCOUNT_MODES, useActiveContext, type AccountModeId } from "@/lib/activeContext";
import { useAppMode } from "@/lib/appMode";
import { useCopilotState } from "@/lib/copilotHooks";
import {
  accountEquity,
  dailyLossRemainingPct as dailyLossRemainingPctOf,
  measuredLatencyMs,
} from "@/lib/dashboard";
import {
  formatDrawdownPct,
  formatExitReasonCn,
  formatOrderStatusCn,
  formatOrderTypeCn,
  formatPct,
  formatPrice,
  formatRunModeCn,
  formatSideLabelCn,
  formatSignedCurrency,
  formatSignedPct,
  formatSourceTypeCn,
  isMarketOrderType,
  isStaleMark,
  signedTone,
} from "@/lib/format";
import { entryLockState, isBudgetVerified } from "@/lib/guardState";
import { PAPER_PNL_SPLIT_HINT, splitPaperPnl } from "@/lib/paperPnl";
import {
  useCancelOrder,
  useClosePaperSignal,
  useClosePosition,
  useCurrentUser,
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
  const signed = formatSignedCurrency(v, "$", 2);
  return signed.startsWith("+") ? signed.slice(1) : signed;
}

function formatSignedUsd(v: number | null | undefined): string {
  return formatSignedCurrency(v, "$", 2);
}

/** Price leg vs. the fees-and-funding remainder of a simulated position's unrealized PnL. */
function PaperPnlSplitLine({
  side,
  entryPrice,
  currentPrice,
  sizeUsdt,
  pnlUsdt,
}: {
  side: string;
  entryPrice: unknown;
  currentPrice: unknown;
  sizeUsdt: unknown;
  pnlUsdt: unknown;
}) {
  const split = splitPaperPnl({ side, entryPrice, currentPrice, sizeUsdt, pnlUsdt });
  if (!split) return null;
  return (
    <div className="text-[10.5px] font-normal leading-tight text-text-3" title={PAPER_PNL_SPLIT_HINT}>
      <div className="whitespace-nowrap">价差 {formatSignedUsd(split.pricePnl)}</div>
      <div className="whitespace-nowrap">费/资金 {formatSignedUsd(split.feesAndFunding)}</div>
    </div>
  );
}

/** A price of 0 or a missing field means "unknown", never a tradable quote. */
function priceOrDash(v: number | null | undefined, symbol?: string): string {
  return v != null && Number.isFinite(v) && v > 0 ? formatPrice(v, symbol) : "—";
}

function pnlTone(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "text-text-3";
  const tone = signedTone(v);
  return tone === "bull" ? "text-bull" : tone === "bear" ? "text-bear" : "text-text-2";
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
  const days = range === "7D" ? 7 : range === "30D" ? 30 : 90;
  const parsed = series.map((pt) => Date.parse(pt.date));
  // A point-count slice would silently span months while labelled "7D"; without
  // parseable dates the honest answer is the whole series.
  if (parsed.some((t) => !Number.isFinite(t))) return series;
  const cutoff = parsed[parsed.length - 1] - days * 86_400_000;
  const sliced = series.filter((_, i) => parsed[i] >= cutoff);
  return sliced.length > 0 ? sliced : series;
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
  currentDrawdownPct: number | null;
  maxDrawdownPct: number | null;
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
            "relative flex h-[236px] flex-col justify-between overflow-hidden border border-border bg-surface px-4 py-3",
            isCyber ? "rounded-[4px]" : "rounded-[10px]"
          )}
        >
          <div className="pointer-events-none absolute inset-0" aria-hidden="true">
            <div className="absolute inset-x-0 top-[14%] border-t border-border/40" />
            <div className="absolute inset-x-0 top-[32%] border-t border-border/25" />
            <div className="absolute inset-x-0 top-[50%] border-t border-border/40" />
            <div className="absolute inset-x-0 top-[68%] border-t border-border/25" />
            <div className="absolute inset-x-0 top-[86%] border-t border-border/40" />
            <div className="absolute inset-y-0 left-[20%] border-l border-border/25" />
            <div className="absolute inset-y-0 left-[40%] border-l border-border/25" />
            <div className="absolute inset-y-0 left-[60%] border-l border-border/25" />
            <div className="absolute inset-y-0 left-[80%] border-l border-border/25" />
          </div>

          <div className="pointer-events-none relative z-10 flex items-center justify-between font-mono text-[10px] text-text-3">
            <span className="inline-flex items-center gap-1.5">
              <i className="inline-block h-0.5 w-2.5 bg-text-3/50" />
              组合净值
            </span>
            <span className="inline-flex items-center gap-1.5">
              <RefreshCw className="size-3 animate-spin text-accent-text" />
              正在拉取真实账户净值曲线…
            </span>
          </div>

          <div className="relative z-10 flex flex-col items-center gap-2" aria-hidden="true">
            <div className="h-2 w-44 animate-pulse rounded-full bg-surface-2" />
            <div className="h-2 w-60 animate-pulse rounded-full bg-surface-2/70" />
          </div>

          <div className="pointer-events-none relative z-10 flex items-center justify-between font-mono text-[10px] text-text-3">
            <span className="tnum">—</span>
            <div className="flex items-center gap-4">
              <span>T-0</span>
              <span>NOW</span>
            </div>
          </div>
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
            <span className="text-text-3 tnum">{hasBase ? fmtK(targetUp) : "—"}</span>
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
              {hasBase ? `回撤参考线 (-${maxDrawdownLimit}% · ${fmtK(riskFloor)})` : `回撤参考线 (-${maxDrawdownLimit}%)`}
            </span>
            <div className="flex items-center gap-4 text-text-3">
              <span>T-0</span>
              <span>NOW</span>
              <span className="tnum">{hasBase ? fmtK(riskFloor) : "—"}</span>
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
              <span>水下回撤 · 同步副图</span>
            </span>
            <span className="text-text-2 tnum">
              当前 {formatDrawdownPct(currentDrawdownPct)} · 参考线 -{maxDrawdownLimit}%
            </span>
          </div>
          <div className="relative my-1 h-px w-full bg-bull/45" />
          <div className="flex items-center justify-between font-mono text-[10px] text-text-3 tnum">
            <span>0.0% 峰值水位</span>
            <span className="text-bear/75">-{maxDrawdownLimit}.0% 参考线（不拦截开仓）</span>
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
          <span className="flex items-center gap-1.5 rounded bg-card/90 px-1.5 py-0.5 text-text-3">
            <TrendingDown className="size-3 text-bear" />
            <span>水下回撤</span>
          </span>
          <div className="flex items-center gap-3 rounded bg-card/90 px-1.5 py-0.5 tnum">
            <span className="text-text-3">
              当前 <strong className="text-text-2">{formatDrawdownPct(currentDrawdownPct)}</strong>
            </span>
            <span className="text-text-3">
              最深 <strong className="text-bear">{formatDrawdownPct(maxDrawdownPct)}</strong>
            </span>
            <span className="hidden text-text-3 sm:inline">参考线 -{maxDrawdownLimit}%</span>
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
  const [snapshotRefreshing, setSnapshotRefreshing] = useState(false);
  const [armedPosId, setArmedPosId] = useState<string | null>(null);
  const [armedOrderId, setArmedOrderId] = useState<string | null>(null);

  // A destructive confirmation must not stay armed while the trader looks away.
  useEffect(() => {
    if (armedPosId == null && armedOrderId == null) return;
    const timer = window.setTimeout(() => {
      setArmedPosId(null);
      setArmedOrderId(null);
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [armedPosId, armedOrderId]);

  const isPaper = accountMode === "paper";
  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";
  // broker_demo is broker money but not real money; a paper/live binary renders it as 实盘.
  const accountScopeLabel =
    effectiveAccountMode === "live" ? "实盘" : effectiveAccountMode === "broker_demo" ? "券商模拟" : "模拟";

  const { data: copilotState } = useCopilotState();
  const {
    data: paperAccount,
    isLoading: paperAccountLoading,
    isError: paperAccountIsError,
    error: paperAccountErr,
    refetch: refetchPaperAccount,
    dataUpdatedAt: paperAccountAt,
  } = usePaperBrokerAccount();
  const {
    data: dashboard,
    isLoading: dashboardLoading,
    isError: dashboardIsError,
    error: dashboardErr,
    refetch: refetchDashboard,
    dataUpdatedAt: dashboardAt,
  } = useDashboard();
  const { data: globalStatus, refetch: refetchGlobalStatus } = useGlobalStatus();
  const { data: readiness } = useLiveReadiness();
  const { data: currentUser } = useCurrentUser();
  // /api/dashboard/equity-curve reads the shared, non-tenant-scoped Freqtrade database and is
  // platform-admin only, so a tenant request would 403 on every poll.
  const { data: eqCurve } = useEquityCurve(!isPaper && currentUser?.is_superuser === true);
  const {
    data: journalOverview,
    isLoading: journalLoading,
    isError: journalIsError,
    error: journalErr,
    refetch: refetchJournal,
    dataUpdatedAt: journalAt,
  } = useJournalOverview(effectiveAccountMode, { includeCorrelation: false });
  const {
    data: deploymentsResp,
    isLoading: depsLoading,
    refetch: refetchDeployments,
  } = useStrategyDeployments();
  const {
    data: paperOpenResp,
    refetch: refetchPaperOpen,
    dataUpdatedAt: paperOpenAt,
  } = usePaperSignalPositions("open");
  const { data: paperPendingResp, refetch: refetchPaperPending } = usePaperSignalPositions("pending");
  const { data: paperClosedResp } = usePaperSignalPositions("closed", false, detailTab === "deals");
  const {
    data: ordersPosResp,
    refetch: refetchOrdersPos,
    dataUpdatedAt: ordersPosAt,
  } = useOrdersPositions(!isPaper);
  const {
    data: riskOverview,
    refetch: refetchRisk,
    dataUpdatedAt: riskAt,
  } = useRiskOverview();

  const controlDeployment = useControlDeployment();
  const closePaper = useClosePaperSignal();
  const closeLivePosition = useClosePosition();
  const cancelLiveOrder = useCancelOrder();

  const snapshotAt = Math.max(
    paperAccountAt ?? 0,
    dashboardAt ?? 0,
    journalAt ?? 0,
    riskAt ?? 0,
    paperOpenAt ?? 0,
    ordersPosAt ?? 0
  );
  const snapshotTimeLabel =
    snapshotAt > 0
      ? `数据 ${new Date(snapshotAt).toLocaleTimeString("zh-CN", {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: false,
        })}`
      : "数据未同步";

  const refreshSnapshot = async () => {
    setSnapshotRefreshing(true);
    try {
      await Promise.allSettled([
        refetchPaperAccount(),
        refetchDashboard(),
        refetchJournal(),
        refetchRisk(),
        refetchGlobalStatus(),
        refetchDeployments(),
        refetchPaperOpen(),
        refetchPaperPending(),
        refetchOrdersPos(),
      ]);
    } finally {
      setSnapshotRefreshing(false);
    }
  };

  const deployments = deploymentsResp?.deployments ?? [];
  const activeDepCount = deployments.filter((d) => d.status === "active").length;
  const pendingApprovalCount = copilotState?.pending_actions.length ?? 0;

  const journalSummary = journalOverview?.summary;

  const realEquity: number | null = isPaper
    ? (paperAccount?.equity ?? journalSummary?.paper_equity_usd ?? null)
    : (accountEquity(dashboard) ??
      (journalSummary != null && journalSummary.broker_equity_known !== false
        ? journalSummary.broker_equity_usd
        : null));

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
    ? paperAccount?.total_pnl ?? journalSummary?.total_realized_pnl_usd ?? null
    : journalSummary != null && journalSummary.daily_pnl_known !== false
      ? journalSummary.daily_pnl_usd
      : null;

  const realizedPnl: number | null = isPaper
    ? paperAccount?.realized_pnl ?? journalSummary?.total_realized_pnl_usd ?? null
    : journalSummary != null && journalSummary.total_realized_pnl_known !== false
      ? journalSummary.total_realized_pnl_usd
      : null;

  // An empty book only proves "flat" while the broker read succeeded: a failed read must
  // never render as a calm, position-free account.
  const liveFeedKnown = isPaper || ordersPosResp?.state === "healthy";

  const unrealizedPnl: number | null = !liveFeedKnown
    ? null
    : isPaper
      ? paperAccount?.unrealized_pnl ?? null
      : ordersPosResp != null
        ? (() => {
            const rows = ordersPosResp.positions ?? [];
            // One position without a broker P&L makes the total unknown, never a smaller number.
            if (rows.some((p) => p.unrealized_pnl_known === false || !Number.isFinite(p.unrealized_pnl))) return null;
            return rows.reduce((acc, p) => acc + p.unrealized_pnl, 0);
          })()
        : null;

  const paperClosedTrades = paperAccount?.closed_count ?? null;
  const journalClosedTrades = journalOverview?.summary.closed_trades ?? null;
  // A win rate over zero settled trades is undefined, not 0%.
  const realWinRate = isPaper
    ? (paperClosedTrades != null && paperClosedTrades > 0 ? paperAccount?.win_rate_pct ?? null : null) ??
      (journalClosedTrades != null && journalClosedTrades > 0
        ? journalOverview?.summary.win_rate_pct ?? null
        : null)
    : journalClosedTrades != null && journalClosedTrades > 0
      ? journalOverview?.summary.win_rate_pct ?? null
      : null;

  const totalTrades = journalOverview?.summary.closed_trades ?? 0;
  const maxDrawdownLimit = copilotState?.risk_summary.max_drawdown ?? 15;
  // The limit the firewall actually enforces, read from its own guard. The copilot summary is
  // a different source and can disagree with what blocks an order.
  const enforcedDailyLossLimitPct: number | null = (() => {
    const limit = riskOverview?.guards?.find((g) => g.key === "daily_loss")?.limit_value;
    return limit != null && Number.isFinite(limit) && limit > 0 ? limit * 100 : null;
  })();
  const budgetVerified = isBudgetVerified(riskOverview?.guards);
  const dailyLossRemainingPct = dailyLossRemainingPctOf(dashboard);

  const lockState = entryLockState({
    emergencyLocked: riskOverview?.emergency_locked,
    activeLockCount: riskOverview?.active_locks?.length,
    externalBlocked: copilotState?.risk_summary.new_entries_blocked,
    accountState: riskOverview?.account_state,
    reasonCodes: riskOverview?.reason_codes,
  });
  const newEntriesBlocked = lockState === "blocked";
  const lockUnknown = lockState === "unknown";

  const readinessCounts = countPassedReadinessChecks(readiness?.checks);
  const exchangeOk =
    (globalStatus?.exchange_state ?? dashboard?.system?.exchange_state ?? "").toLowerCase() === "ok";
  const fastTrackMs = measuredLatencyMs(dashboard?.system?.fast_track_latency_ms);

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

  const journalDrawdownRaw = journalSummary?.drawdown_pct;
  const journalDrawdownKnown = journalSummary != null && journalSummary.drawdown_known !== false;
  const realCurrentDrawdown: number | null =
    journalDrawdownKnown && journalDrawdownRaw != null && Number.isFinite(Number(journalDrawdownRaw))
      ? Math.max(0, Math.abs(Number(journalDrawdownRaw)))
      : null;
  const journalMaxDdRaw = journalSummary?.max_drawdown_pct;
  const realJournalMaxDd: number | null =
    journalDrawdownKnown && journalMaxDdRaw != null && Number.isFinite(Number(journalMaxDdRaw))
      ? Math.max(0, Math.abs(Number(journalMaxDdRaw)))
      : null;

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
  const availableCash: number | null = isPaper ? (paperAccount?.cash ?? null) : null;
  const totalPnl = realPnl ?? 0;
  const returnPct =
    realEquity != null && realEquity > 0 && realPnl != null
      ? (realPnl / Math.max(realEquity - realPnl, 1)) * 100
      : null;

  const realCurveMaxDd = useMemo<number | null>(() => {
    if (realChartSeries.length < 2) return null;
    const u = computeUnderwaterSeries(realChartSeries);
    return Math.abs(Math.min(...u.map((x) => x.value), 0));
  }, [realChartSeries]);

  const drawdownKnown =
    realCurrentDrawdown != null || realJournalMaxDd != null || realCurveMaxDd != null;
  const maxDrawdown: number | null = drawdownKnown
    ? Math.max(realCurrentDrawdown ?? 0, realJournalMaxDd ?? 0, realCurveMaxDd ?? 0)
    : null;
  const currentDrawdown = realCurrentDrawdown;
  const winRate = realWinRate;

  const safetyHeadroomPct: number | null =
    currentDrawdown == null
      ? null
      : Math.round(
          Math.max(
            0,
            Math.min(100, ((maxDrawdownLimit - currentDrawdown) / Math.max(maxDrawdownLimit, 1)) * 100)
          )
        );

  const openPositions = useMemo(() => {
    if (isPaper) {
      return (paperOpenResp?.positions ?? []).map((p) => ({
        id: p.id,
        signalId: p.signal_id,
        symbol: p.symbol,
        side: p.side.toUpperCase(),
        source: formatSourceTypeCn(p.source_type || "paper"),
        entryPrice: p.entry_price,
        currentPrice: p.current_price,
        notionalUsd: p.size_usdt,
        sizeLabel: formatUsd(p.size_usdt),
        pnl: p.pnl_usdt,
        pnlPct: p.pnl_pct,
        sl: p.stop_loss,
        tp: p.take_profit,
        stale: isStaleMark(p.price_age_s),
        kind: "paper" as const,
      }));
    }
    return (ordersPosResp?.positions ?? []).map((p) => {
      const priceKnown = p.current_price_known !== false && Number.isFinite(p.current_price) && p.current_price > 0;
      return {
        id: p.id,
        signalId: p.id,
        symbol: p.symbol,
        side: p.side.toUpperCase(),
        // The account decides the wording: broker_demo money is broker money but not real money.
        source: formatRunModeCn(effectiveAccountMode),
        entryPrice: p.avg_entry_price,
        currentPrice: priceKnown ? p.current_price : null,
        // A cost basis is not a market value: without a mark there is no notional to report.
        notionalUsd: priceKnown ? Math.abs(p.quantity * p.current_price) : null,
        sizeLabel: `${p.quantity}`,
        pnl: p.unrealized_pnl_known === false ? null : p.unrealized_pnl,
        pnlPct: p.unrealized_pnl_pct_known === false ? null : p.unrealized_pnl_pct,
        sl: p.stop_loss,
        tp: p.take_profit,
        stale: false,
        kind: "live" as const,
      };
    });
  }, [isPaper, paperOpenResp, ordersPosResp, effectiveAccountMode]);

  const openOrders = useMemo(() => {
    if (isPaper) {
      return (paperPendingResp?.positions ?? []).map((o) => ({
        id: o.id,
        signalId: o.signal_id,
        symbol: o.symbol,
        side: o.side.toUpperCase(),
        type: "限价 / 条件",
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
        price: o.price,
        qtyLabel: `${o.quantity}`,
        status: o.status,
        createdAt: o.created_at,
        kind: "live" as const,
      }));
  }, [isPaper, paperPendingResp, ordersPosResp]);

  const recentDeals = useMemo(() => {
    const journalRows = (journalOverview?.trades ?? []).map((t) => ({
      id: t.trade_ref,
      symbol: t.symbol,
      side: t.side.toUpperCase(),
      source: formatSourceTypeCn(t.source_type || t.account_mode),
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
      source: formatSourceTypeCn(p.source_type || "paper"),
      entryPrice: p.entry_price,
      exitPrice: p.exit_price,
      pnl: p.pnl_usdt,
      pnlPct: p.pnl_pct,
      reason: p.exit_reason || "closed",
      time: p.closed_at,
    }));
  }, [journalOverview, paperClosedResp]);

  const profitFactor = useMemo(() => {
    let grossWin = 0;
    let grossLoss = 0;
    for (const f of recentDeals) {
      if (f.pnl > 0) grossWin += f.pnl;
      else if (f.pnl < 0) grossLoss += Math.abs(f.pnl);
    }
    // Gross profit over zero gross loss is undefined. Returning grossWin here printed a
    // USD amount as a profit factor and marked it healthy whenever it exceeded 1.5.
    return grossLoss > 0 ? grossWin / grossLoss : null;
  }, [recentDeals]);

  /** Bitsgap-style Capital Allocation & Hyperliquid Net Exposure */
  const allocationStats = useMemo(() => {
    const notional = (p: { notionalUsd: number | null }) =>
      p.notionalUsd != null && Number.isFinite(p.notionalUsd) ? p.notionalUsd : 0;
    // One position without a mark price makes every exposure total unknown, never smaller,
    // and an unread book makes all of them unknown rather than zero.
    const allKnown = liveFeedKnown && openPositions.every((p) => p.notionalUsd != null && Number.isFinite(p.notionalUsd));
    const deployedUsd = allKnown ? openPositions.reduce((sum, p) => sum + notional(p), 0) : null;
    const longUsd = allKnown
      ? openPositions.filter((p) => p.side === "LONG" || p.side === "BUY").reduce((sum, p) => sum + notional(p), 0)
      : null;
    const shortUsd = allKnown
      ? openPositions.filter((p) => p.side === "SHORT" || p.side === "SELL").reduce((sum, p) => sum + notional(p), 0)
      : null;
    // Ratios against an unknown equity would be fabricated numbers, so they stay null.
    const equityKnown = realEquity != null && realEquity > 0;
    const base = equityKnown ? realEquity : 1;
    const utilPct = equityKnown && deployedUsd != null ? Math.min(100, (deployedUsd / base) * 100) : null;
    const netExposurePct =
      equityKnown && longUsd != null && shortUsd != null ? ((longUsd - shortUsd) / base) * 100 : null;
    const freePct = utilPct == null ? null : Math.max(0, 100 - utilPct);
    return { deployedUsd, longUsd, shortUsd, utilPct, netExposurePct, freePct, equityKnown };
  }, [openPositions, realEquity, totalEquity, liveFeedKnown]);

  /**
   * Engine state snapshot. Every line is derived from a fetched payload — no
   * synthesized timestamps and no "live" claim, because the backend exposes no
   * decision-event stream to render.
   */
  const engineSnapshot = useMemo(() => {
    const items: Array<{
      id: string;
      tag: "RISK" | "ENGINE" | "STRATEGY" | "EXEC";
      tone: "bull" | "warn" | "bear" | "info";
      text: string;
    }> = [];

    const activeLocks = riskOverview?.active_locks?.length ?? 0;
    items.push({
      id: "risk",
      tag: "RISK",
      tone: newEntriesBlocked ? "bear" : lockUnknown ? "warn" : "bull",
      text: newEntriesBlocked
        ? riskOverview != null
          ? `风控拦截生效中 · 活跃锁 ${activeLocks} 项`
          : "风控拦截生效中 · 锁定明细未加载"
        : lockUnknown
          ? "风控状态待确认 · 防火墙锁定状态尚未返回"
          : `防线无活跃锁 · 日亏预算剩余 ${
              dailyLossRemainingPct == null ? "—" : `${dailyLossRemainingPct.toFixed(1)}%`
            } · 回撤预算剩余 ${safetyHeadroomPct == null ? "—" : `${safetyHeadroomPct}%`}`,
    });

    const latency = fastTrackMs;
    const latencyLabel = latency == null ? "延迟未测" : `延迟 ${Math.round(latency)}ms`;
    items.push({
      id: "engine",
      tag: "ENGINE",
      tone: isPaper || exchangeOk ? "info" : "warn",
      text: isPaper
        ? `模拟撮合通道 · ${latencyLabel}`
        : exchangeOk
          ? `${accountScopeLabel}通道已连通 · ${latencyLabel}`
          : `${accountScopeLabel}通道未连通 · 状态 ${
              (globalStatus?.exchange_state ?? dashboard?.system?.exchange_state ?? "unknown").toString()
            }`,
    });

    const top = deployments.find((d) => d.status === "active");
    items.push({
      id: "strategy",
      tag: "STRATEGY",
      tone: activeDepCount > 0 ? "bull" : "info",
      text:
        activeDepCount > 0
          ? `运行中部署 ${activeDepCount} 套${
              top ? ` · ${top.name}${top.timeframe ? ` (${top.timeframe})` : ""}` : ""
            }`
          : "当前无运行中部署",
    });

    const pos = openPositions[0];
    const deal = recentDeals[0];
    if (pos) {
      items.push({
        id: `pos-${pos.id}`,
        tag: "EXEC",
        tone: pos.pnl == null ? "info" : pos.pnl >= 0 ? "bull" : "bear",
        text: `持仓 ${pos.symbol} ${formatSideLabelCn(pos.side)} · 浮动盈亏 ${formatSignedUsd(pos.pnl)}`,
      });
    } else if (deal) {
      items.push({
        id: `deal-${deal.id}`,
        tag: "EXEC",
        tone: deal.pnl == null ? "info" : deal.pnl >= 0 ? "bull" : "bear",
        text: `最近结算 ${deal.symbol} ${formatSideLabelCn(deal.side)} · ${formatSignedUsd(deal.pnl)}（${formatExitReasonCn(deal.reason)}）`,
      });
    } else if (!liveFeedKnown) {
      items.push({
        id: "exec-unknown",
        tag: "EXEC",
        tone: "warn",
        text: "持仓与挂单未获取 · 交易通道未连通或读取失败",
      });
    } else {
      items.push({
        id: "exec-flat",
        tag: "EXEC",
        tone: "info",
        text: `无持仓 · 挂单 ${openOrders.length} · 资金占用 ${
          allocationStats.utilPct == null ? "—" : formatPct(allocationStats.utilPct, 2)
        }`,
      });
    }

    return items;
  }, [
    newEntriesBlocked,
    lockUnknown,
    riskOverview,
    dailyLossRemainingPct,
    safetyHeadroomPct,
    fastTrackMs,
    isPaper,
    accountScopeLabel,
    exchangeOk,
    globalStatus,
    dashboard,
    activeDepCount,
    deployments,
    openPositions,
    recentDeals,
    openOrders.length,
    allocationStats.utilPct,
    liveFeedKnown,
  ]);

  const accentHex = isCyber ? "#00ff9d" : "#d8ff3d";
  const badgeRadius = isCyber ? "rounded-[2px]" : "rounded-[6px]";
  const ddRatio: number | null =
    currentDrawdown == null
      ? null
      : Math.min(100, Math.max(0, (currentDrawdown / Math.max(maxDrawdownLimit, 1)) * 100));
  // A budget may only be shown by a surface that can see it enforced: when the firewall cannot
  // measure a guard it enforces none of them, so a dollar figure would advertise a limit that
  // nothing checks.
  const dailyLossBudgetUsd: number | null =
    budgetVerified && realEquity != null && enforcedDailyLossLimitPct != null
      ? Math.max(0, realEquity * (enforcedDailyLossLimitPct / 100))
      : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Slim Header ONLY in Pro mode (Lite mode uses global LiteTopNav) */}
      {isPro && (
        <header className="quant-topbar sticky top-0 z-30 flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 px-4 py-1.5 lg:px-6">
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

          <div className="flex shrink-0 items-center gap-2">
            <div
              role="group"
              aria-label="全局账户模式"
              className="inline-flex shrink-0 rounded-[8px] border border-border bg-card p-0.5 font-mono text-[11px]"
            >
              {(["paper", "broker_demo", "live"] as AccountModeId[]).map((m) => {
                const active = accountMode === m;
                return (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setAccountMode(m)}
                    title={ACCOUNT_MODES[m].description}
                    className={cn(
                      "whitespace-nowrap rounded-[6px] px-2.5 py-1 font-bold transition",
                      active
                        ? m === "live"
                          ? "bg-danger text-white"
                          : m === "broker_demo"
                            ? "bg-warn/20 text-warn"
                            : "bg-accent text-on-accent"
                        : "text-text-2 hover:text-text"
                    )}
                  >
                    {ACCOUNT_MODES[m].shortLabel}
                  </button>
                );
              })}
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
          <div className="grid grid-cols-2 divide-y divide-border/70 sm:grid-cols-3 xl:grid-cols-6 xl:divide-x xl:divide-y-0">
            {/* Cell 1: Portfolio Equity */}
            <div className="flex flex-col justify-between px-4 py-3">
              <div className="flex items-center justify-between gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                <span>{accountScopeLabel}账户权益</span>
              </div>
              <div className="mt-1.5 flex items-baseline gap-1.5">
                {accountLoading ? (
                  <div className="h-[22px] w-24 animate-pulse rounded bg-surface-2" />
                ) : realEquity == null ? (
                  <span
                    className={cn(
                      "font-mono text-[16px] font-bold",
                      accountErrorMessage ? "text-bear" : "text-text-3"
                    )}
                    title={
                      accountErrorMessage ??
                      (isPaper
                        ? "模拟账本尚未返回权益"
                        : `${accountScopeLabel}账户权益未知：未接入券商账户，或券商余额读取失败`)
                    }
                  >
                    {accountErrorMessage ? "获取失败" : "—"}
                  </span>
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
                  <span className="text-text-3">—</span>
                ) : (
                  <span className={cn("font-bold", pnlTone(returnPct))}>
                    {isPaper ? "累计收益率 " : "今日收益率 "}
                    {formatSignedPct(returnPct)}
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
                <div
                  className="mt-1.5 font-mono text-[16px] font-bold text-text-3"
                  title="账本尚未返回已结算盈亏"
                >
                  —
                </div>
              ) : (
                <div
                  className={cn(
                    "mt-1.5 font-display text-[19px] leading-none font-extrabold tracking-tight tnum",
                    pnlTone(totalPnl)
                  )}
                >
                  {formatSignedUsd(totalPnl)}
                </div>
              )}
              <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[10px] text-text-3 tnum">
                <span className="whitespace-nowrap">浮盈 {formatSignedUsd(unrealizedPnl)}</span>
                <span>·</span>
                <span className="whitespace-nowrap">实结 {formatSignedUsd(realizedPnl)}</span>
              </div>
            </div>

            {/* Cell 3: Win Rate & Profit Factor */}
            <div className="flex flex-col justify-between px-4 py-3">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                胜率 · 盈亏比
              </span>
              <div className="mt-1.5 flex items-baseline gap-2 font-display text-[19px] leading-none font-extrabold tracking-tight text-text tnum">
                <span title={winRate == null ? "还没有已结算回合，胜率无定义" : undefined}>
                  {winRate != null ? `${winRate.toFixed(1)}%` : "—"}
                </span>
                <span
                  className="font-mono text-[11px] font-semibold text-text-3"
                  title={
                    profitFactor == null
                      ? "没有亏损回合，盈亏比无定义"
                      : `按最近 ${recentDeals.length} 笔已结算回合计算`
                  }
                >
                  PF {profitFactor != null ? profitFactor.toFixed(2) : "—"}
                </span>
              </div>
              <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                {`累计结算 ${totalTrades} 笔回合`}
              </div>
            </div>

            {/* Cell 4: Max Drawdown */}
            <div className="flex flex-col justify-between px-4 py-3">
              <div className="flex items-center justify-between gap-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                <span className="whitespace-nowrap">当前回撤</span>
                <span className="whitespace-nowrap text-text-2 tnum">参考线 {maxDrawdownLimit}%</span>
              </div>
              <div className="mt-1.5 flex items-baseline gap-1.5 font-display text-[19px] leading-none font-extrabold tracking-tight text-text tnum">
                <span
                  className={cn(
                    currentDrawdown != null && currentDrawdown > maxDrawdownLimit * 0.6
                      ? "text-bear"
                      : currentDrawdown == null
                        ? "text-text-3"
                        : "text-text"
                  )}
                >
                  {formatDrawdownPct(currentDrawdown)}
                </span>
              </div>
              <div className="mt-1.5 flex items-center gap-2">
                <div className="h-[3px] flex-1 overflow-hidden rounded-full bg-surface-2">
                  <div
                    className="h-full transition-all duration-300"
                    style={{
                      width: `${ddRatio == null ? 0 : Math.max(2, ddRatio)}%`,
                      background:
                        ddRatio == null
                          ? "transparent"
                          : ddRatio > 70
                            ? "#ff4d6d"
                            : ddRatio > 40
                              ? "#ffb84d"
                              : "#3df584",
                    }}
                  />
                </div>
                <span className="font-mono text-[10px] text-text-3 tnum">
                  余量 {safetyHeadroomPct == null ? "—" : `${safetyHeadroomPct}%`}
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
                持仓 {liveFeedKnown ? openPositions.length : "—"} · 挂单{" "}
                {liveFeedKnown ? openOrders.length : "—"} · 利用率{" "}
                {allocationStats.utilPct == null ? "—" : formatPct(allocationStats.utilPct, 2)}
              </div>
            </div>

            {/* Cell 6: Runtime & Risk Guard */}
            <div className="flex flex-col justify-between px-4 py-3">
              <div className="flex items-center justify-between gap-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                <span className="whitespace-nowrap">防火墙状态</span>
                <Link
                  to="/risk"
                  className="inline-flex min-h-[24px] min-w-[24px] items-center whitespace-nowrap text-accent-text no-underline hover:underline"
                >
                  调节
                </Link>
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 font-display text-[15px] leading-none font-extrabold">
                <span
                  className={
                    newEntriesBlocked
                      ? "volt-led-bear"
                      : lockUnknown || !budgetVerified
                        ? "volt-led-warn"
                        : "volt-led-bull"
                  }
                />
                <span
                  className={
                    newEntriesBlocked ? "text-bear" : lockUnknown || !budgetVerified ? "text-warn" : "text-bull"
                  }
                  title={
                    !newEntriesBlocked && !lockUnknown && !budgetVerified
                      ? "护栏未验证：防火墙未能测得日亏/周亏/连亏任一预算，无法确认防线完好"
                      : undefined
                  }
                >
                  {newEntriesBlocked
                    ? "已禁止开新仓"
                    : lockUnknown
                      ? "护栏待确认"
                      : budgetVerified
                        ? "护栏正常"
                        : "护栏未验证"}
                </span>
              </div>
              <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                日亏预算 {dailyLossBudgetUsd != null ? formatUsd(dailyLossBudgetUsd) : "—"} ·{" "}
                {fastTrackMs != null ? `${Math.round(fastTrackMs)}ms` : "延迟未测"}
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
                            "inline-flex min-h-[24px] cursor-pointer items-center px-2 py-0.5 font-semibold transition",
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
                          val: profitFactor != null ? profitFactor.toFixed(2) : "—",
                          ok: profitFactor != null && profitFactor >= 1.5,
                          sub: `近 ${recentDeals.length} 笔 · 目标 > 1.50`,
                          hint: profitFactor == null ? "没有亏损回合，盈亏比无定义" : undefined,
                        },
                        {
                          label: "WIN RATE",
                          title: "胜率",
                          val: winRate != null ? `${winRate.toFixed(1)}%` : "—",
                          ok: winRate != null && winRate >= 50,
                          sub: `${totalTrades} 笔统计`,
                          hint: winRate == null ? "还没有已结算回合，胜率无定义" : undefined,
                        },
                        {
                          label: "MAX DRAWDOWN",
                          title: "最大回撤",
                          val: formatDrawdownPct(maxDrawdown),
                          ok: maxDrawdown != null && maxDrawdown < maxDrawdownLimit * 0.7,
                          sub: `参考线 -${maxDrawdownLimit}%`,
                          hint: maxDrawdown == null ? "净值样本不足，回撤未知" : undefined,
                        },
                        {
                          label: "READINESS",
                          title: "实盘准入",
                          val: readinessCounts.known ? `${readinessCounts.passed}/${readinessCounts.total}` : "未确认",
                          ok: Boolean(readiness?.can_start_live_small),
                          sub: readiness == null ? "核验中" : readiness.can_start_live_small ? "满足小仓实盘" : "建议先模拟验证",
                          hint: readiness == null ? "准入检查尚未返回" : undefined,
                        },
                      ].map((m) => (
                        <div
                          key={m.label}
                          className={cn(
                            "border border-border bg-surface p-3.5",
                            isCyber ? "rounded-[4px]" : "rounded-[10px]"
                          )}
                        >
                          <div className="flex items-center justify-between font-mono text-[10px] text-text-3">
                            <span>{m.label}</span>
                            <StatusMark
                              status={m.ok ? "done" : "pending"}
                              size={12}
                              doneColor="#3df584"
                              color="#71717a"
                            />
                          </div>
                          <div className="mt-1.5 font-display text-[21px] font-extrabold text-text tnum" title={m.hint}>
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
                          ok: lockState === "clear",
                          title: "全局账户防火墙校验",
                          detail: newEntriesBlocked
                            ? "当前存在活跃锁定，自动拦截新开仓"
                            : lockUnknown
                              ? "防火墙锁定状态尚未返回，无法确认是否放行"
                              : `安全余量 ${safetyHeadroomPct == null ? "—" : `${safetyHeadroomPct}%`} · 日亏上限 ${
                                  enforcedDailyLossLimitPct == null
                                    ? "—"
                                    : formatDrawdownPct(enforcedDailyLossLimitPct, 2)
                                }`,
                        },
                        {
                          ok: exchangeOk || isPaper,
                          title: "执行与撮合通道心跳",
                          detail: isPaper
                            ? "Paper 模拟撮合引擎已就绪"
                            : exchangeOk
                              ? `${accountScopeLabel}接口已连通 (${fastTrackMs != null ? `${Math.round(fastTrackMs)}ms` : "延迟未测"})`
                              : `${accountScopeLabel}接口未连通，请在设置页检查凭证`,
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
                    { value: "positions", label: `当前持仓 (${liveFeedKnown ? openPositions.length : "—"})` },
                    { value: "orders", label: `当前挂单 (${liveFeedKnown ? openOrders.length : "—"})` },
                    { value: "deals", label: `策略回合 (${recentDeals.length})` },
                    { value: "logs", label: `引擎快照 (${engineSnapshot.length})` },
                  ]}
                />

                <div className="flex items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                  <Activity className="size-3.5 text-accent-text" />
                  <span>{accountScopeLabel}执行舱</span>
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
                    <table className="w-full min-w-[900px] border-collapse text-left font-mono text-[12px]">
                      <thead>
                        <tr className="whitespace-nowrap border-b border-border bg-surface text-[10px] uppercase tracking-wider text-text-3">
                          <th className="py-2 pl-3 pr-3 font-medium">标的</th>
                          <th className="py-2 pr-3 font-medium">方向 / 策略来源</th>
                          <th className="py-2 pr-3 text-right font-medium">均价 → 现价</th>
                          <th className="py-2 pr-3 text-right font-medium">仓位规模</th>
                          <th className="py-2 pr-3 text-right font-medium">止损 / 止盈</th>
                          <th className="py-2 pr-3 text-right font-medium">未实现盈亏</th>
                          <th className="py-2 pr-3 text-right font-medium">操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/50">
                        {openPositions.length === 0 ? (
                          <tr>
                            <td colSpan={7} className="py-8 text-center text-[11.5px] text-text-3">
                              {liveFeedKnown
                                ? "当前无持仓 · 策略运行并触发信号后，持仓、止损保护与浮盈将实时同步于此"
                                : "持仓未获取 · 交易通道未连通或读取失败，无法确认当前持仓"}
                            </td>
                          </tr>
                        ) : (
                          openPositions.map((pos) => (
                            <tr key={pos.id} className="transition-colors hover:bg-surface/70">
                              <td className="py-2.5 pl-3 pr-3">
                                <div className="flex items-center gap-2 font-bold text-text">
                                  <SymbolIcon symbol={pos.symbol} size="sm" />
                                  <span>{pos.symbol}</span>
                                </div>
                              </td>
                              <td className="whitespace-nowrap py-2.5 pr-3">
                                <span
                                  className={cn(
                                    "mr-1.5 px-1.5 py-0.5 text-[10px] font-bold",
                                    badgeRadius,
                                    pos.side === "LONG" || pos.side === "BUY"
                                      ? "bg-bull-soft text-bull"
                                      : "bg-bear-soft text-bear"
                                  )}
                                >
                                  {formatSideLabelCn(pos.side)}
                                </span>
                                <span className="text-[11px] text-text-3">{pos.source}</span>
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text-2">
                                {priceOrDash(pos.entryPrice, pos.symbol)} →{" "}
                                <strong className={pos.stale ? "text-text-3" : "text-text"}>
                                  {priceOrDash(pos.currentPrice, pos.symbol)}
                                </strong>
                                {pos.stale && (
                                  <span
                                    className={cn(
                                      "ml-1.5 bg-warn/15 px-1 py-0.5 align-middle text-[10px] font-semibold text-warn",
                                      badgeRadius
                                    )}
                                    title="现价未刷新，显示最近一次估值"
                                  >
                                    滞后
                                  </span>
                                )}
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text-2">{pos.sizeLabel}</td>
                              <td className="py-2.5 pr-3 text-right tnum text-[11px] text-text-3">
                                {priceOrDash(pos.sl, pos.symbol)} / {priceOrDash(pos.tp, pos.symbol)}
                              </td>
                              <td
                                className={cn(
                                  "py-2.5 pr-3 text-right font-bold tnum",
                                  pos.stale ? "text-text-3" : pnlTone(pos.pnl)
                                )}
                                title={
                                  pos.stale
                                    ? "该盈亏基于未刷新的现价"
                                    : pos.pnl == null
                                      ? "该持仓未返回未实现盈亏"
                                      : undefined
                                }
                              >
                                {formatSignedUsd(pos.pnl)}{" "}
                                {pos.pnlPct != null && (
                                  <span className="text-[10.5px]">({formatSignedPct(pos.pnlPct, 2)})</span>
                                )}
                                {pos.kind === "paper" && (
                                  <PaperPnlSplitLine
                                    side={pos.side}
                                    entryPrice={pos.entryPrice}
                                    currentPrice={pos.currentPrice}
                                    sizeUsdt={pos.notionalUsd}
                                    pnlUsdt={pos.pnl}
                                  />
                                )}
                              </td>
                              <td className="py-2.5 pr-3 text-right">
                                {armedPosId === pos.id ? (
                                  <div className="inline-flex items-center gap-1.5">
                                    <VoltButton
                                      size="sm"
                                      variant="danger"
                                      disabled={closePaper.isPending || closeLivePosition.isPending}
                                      onClick={() => {
                                        setArmedPosId(null);
                                        if (pos.kind === "paper") {
                                          closePaper.mutate(
                                            { signalId: pos.signalId, reason: "cockpit_manual_close" },
                                            {
                                              onSuccess: () =>
                                                notify("已平仓", `${pos.symbol} 模拟持仓已结算`, "bull"),
                                              onError: (e) =>
                                                notify(
                                                  "平仓失败",
                                                  e instanceof Error ? e.message : "请重试",
                                                  "bear"
                                                ),
                                            }
                                          );
                                        } else {
                                          closeLivePosition.mutate(pos.id, {
                                            onSuccess: () =>
                                              notify("已提交平仓", `${pos.symbol} 平仓指令已下发`, "bull"),
                                            onError: (e) =>
                                              notify(
                                                "平仓失败",
                                                e instanceof Error ? e.message : "请重试",
                                                "bear"
                                              ),
                                          });
                                        }
                                      }}
                                    >
                                      确认平仓
                                    </VoltButton>
                                    <button
                                      type="button"
                                      onClick={() => setArmedPosId(null)}
                                      className="text-[11.5px] text-text-3 hover:text-text"
                                    >
                                      取消
                                    </button>
                                  </div>
                                ) : (
                                  <VoltButton
                                    size="sm"
                                    variant="secondary"
                                    onClick={() => setArmedPosId(pos.id)}
                                  >
                                    平仓
                                  </VoltButton>
                                )}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  )}

                  {detailTab === "orders" && (
                    <table className="w-full min-w-[900px] border-collapse text-left font-mono text-[12px]">
                      <thead>
                        <tr className="whitespace-nowrap border-b border-border bg-surface text-[10px] uppercase tracking-wider text-text-3">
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
                              {liveFeedKnown
                                ? "当前无未成交挂单"
                                : "挂单未获取 · 交易通道未连通或读取失败，无法确认当前挂单"}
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
                                  {formatSideLabelCn(o.side)}
                                </span>
                                <span className="text-[11px] text-text-3">{formatOrderTypeCn(o.type)}</span>
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text">
                                {o.price != null && o.price > 0
                                  ? formatPrice(o.price, o.symbol)
                                  : isMarketOrderType(o.type)
                                    ? "市价"
                                    : "—"}
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text-2">{o.qtyLabel}</td>
                              <td className="py-2.5 pr-3 text-[11px] text-warn">{formatOrderStatusCn(o.status)}</td>
                              <td className="py-2.5 pr-3 text-right">
                                {armedOrderId === o.id ? (
                                  <div className="inline-flex items-center gap-1.5">
                                    <VoltButton
                                      size="sm"
                                      variant="danger"
                                      disabled={closePaper.isPending || cancelLiveOrder.isPending}
                                      onClick={() => {
                                        setArmedOrderId(null);
                                        if (o.kind === "paper") {
                                          closePaper.mutate(
                                            { signalId: o.signalId, reason: "cockpit_cancel_order" },
                                            {
                                              onSuccess: () =>
                                                notify("已撤单", `${o.symbol} 模拟挂单已撤销`, "amber"),
                                              onError: (e) =>
                                                notify(
                                                  "撤单失败",
                                                  e instanceof Error ? e.message : "请重试",
                                                  "bear"
                                                ),
                                            }
                                          );
                                        } else {
                                          cancelLiveOrder.mutate(o.id, {
                                            onSuccess: () =>
                                              notify("已提交撤单", `${o.symbol} 挂单撤销请求已发送`, "amber"),
                                            onError: (e) =>
                                              notify(
                                                "撤单失败",
                                                e instanceof Error ? e.message : "请重试",
                                                "bear"
                                              ),
                                          });
                                        }
                                      }}
                                    >
                                      确认撤单
                                    </VoltButton>
                                    <button
                                      type="button"
                                      onClick={() => setArmedOrderId(null)}
                                      className="text-[11.5px] text-text-3 hover:text-text"
                                    >
                                      取消
                                    </button>
                                  </div>
                                ) : (
                                  <VoltButton
                                    size="sm"
                                    variant="secondary"
                                    onClick={() => setArmedOrderId(o.id)}
                                  >
                                    撤单
                                  </VoltButton>
                                )}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  )}

                  {detailTab === "deals" && (
                    <table className="w-full min-w-[900px] border-collapse text-left font-mono text-[12px]">
                      <thead>
                        <tr className="whitespace-nowrap border-b border-border bg-surface text-[10px] uppercase tracking-wider text-text-3">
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
                              <td className="whitespace-nowrap py-2.5 pr-3">
                                <span
                                  className={cn(
                                    "mr-1.5 px-1.5 py-0.5 text-[10px] font-bold",
                                    badgeRadius,
                                    f.side === "LONG" || f.side === "BUY"
                                      ? "bg-bull-soft text-bull"
                                      : "bg-bear-soft text-bear"
                                  )}
                                >
                                  {formatSideLabelCn(f.side)}
                                </span>
                                <span className="text-[11px] text-text-3">{f.source}</span>
                              </td>
                              <td className="py-2.5 pr-3 text-right tnum text-text-2">
                                {priceOrDash(f.entryPrice, f.symbol)} →{" "}
                                {priceOrDash(f.exitPrice, f.symbol)}
                              </td>
                              <td
                                className={cn(
                                  "py-2.5 pr-3 text-right font-bold tnum",
                                  pnlTone(f.pnl)
                                )}
                              >
                                {formatSignedUsd(f.pnl)}{" "}
                                <span className="text-[10.5px]">({formatSignedPct(f.pnlPct)})</span>
                              </td>
                              <td className="py-2.5 pr-3 text-[11px] text-text-2">{formatExitReasonCn(f.reason)}</td>
                              <td className="py-2.5 pr-3 text-right text-[11px] text-text-3">
                                {f.time
                                  ? new Date(f.time).toLocaleString("zh-CN", {
                                      month: "2-digit",
                                      day: "2-digit",
                                      hour: "2-digit",
                                      minute: "2-digit",
                                    })
                                  : "—"}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  )}

                  {detailTab === "logs" && (
                    <div
                      className={cn(
                        "divide-y divide-border/50 border border-border bg-surface font-mono text-[11.5px]",
                        isCyber ? "rounded-[4px]" : "rounded-[8px]"
                      )}
                    >
                      {engineSnapshot.map((ev) => (
                        <div key={ev.id} className="flex items-center gap-3 px-3.5 py-2.5">
                          <span
                            className={cn(
                              "shrink-0 px-1.5 py-0.2 text-[10px] font-bold",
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
                  敞口占比{" "}
                  {allocationStats.utilPct == null ? "—" : formatPct(allocationStats.utilPct, 2)}
                </span>
              </div>

              {/* Segmented Allocation Bar */}
              <div className="mt-3 flex h-2 w-full overflow-hidden rounded-full bg-surface-2">
                {allocationStats.equityKnown && allocationStats.longUsd != null && allocationStats.longUsd > 0 && (
                  <div
                    className="h-full bg-bull transition-all duration-300"
                    style={{ width: `${Math.min(100, (allocationStats.longUsd / Math.max(totalEquity, 1)) * 100)}%` }}
                    title={`多头敞口 ${formatUsd(allocationStats.longUsd)}`}
                  />
                )}
                {allocationStats.equityKnown && allocationStats.shortUsd != null && allocationStats.shortUsd > 0 && (
                  <div
                    className="h-full bg-bear transition-all duration-300"
                    style={{ width: `${Math.min(100, (allocationStats.shortUsd / Math.max(totalEquity, 1)) * 100)}%` }}
                    title={`空头敞口 ${formatUsd(allocationStats.shortUsd)}`}
                  />
                )}
                {allocationStats.freePct != null && (
                  <div
                    className="h-full bg-border-hover/70 transition-all duration-300"
                    style={{ width: `${allocationStats.freePct}%` }}
                    title={`未占用 ${formatPct(allocationStats.freePct, 2)}`}
                  />
                )}
              </div>

              <div className="risk-tiles mt-3">
                <div className="risk-tiles-grid grid grid-cols-1 gap-2 font-mono text-[10.5px]">
                  <div className={cn("border border-border bg-surface px-2.5 py-2", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                    <div className="whitespace-nowrap text-[10px] text-text-3">
                      {availableCash != null ? "可用现金" : "未占用资金"}
                    </div>
                    <div className="mt-0.5 whitespace-nowrap font-bold text-text tnum" title={allocationStats.freePct == null && availableCash == null ? "权益未知，占用比例无定义" : undefined}>
                      {availableCash != null
                        ? formatUsd(availableCash)
                        : allocationStats.freePct == null
                          ? "—"
                          : formatPct(allocationStats.freePct, 2)}
                    </div>
                  </div>
                <div className={cn("border border-border bg-surface px-2.5 py-2", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                  <div className="whitespace-nowrap text-[10px] text-text-3">净多空敞口</div>
                  <div
                    className={cn(
                      "mt-0.5 whitespace-nowrap font-bold tnum",
                      allocationStats.netExposurePct == null
                        ? "text-text-3"
                        : allocationStats.netExposurePct > 0
                          ? "text-bull"
                          : allocationStats.netExposurePct < 0
                            ? "text-bear"
                            : "text-text"
                    )}
                    title={allocationStats.netExposurePct == null ? "权益未知，净敞口无定义" : undefined}
                  >
                    {allocationStats.netExposurePct == null
                      ? "—"
                      : formatSignedPct(allocationStats.netExposurePct, 2)}
                  </div>
                </div>
                <div className={cn("border border-border bg-surface px-2.5 py-2", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                  <div className="whitespace-nowrap text-[10px] text-text-3">日亏安全垫</div>
                  <div
                    className={cn(
                      "mt-0.5 whitespace-nowrap font-bold tnum",
                      dailyLossRemainingPct == null
                        ? "text-text-3"
                        : dailyLossRemainingPct <= 25
                          ? "text-bear"
                          : "text-bull"
                    )}
                    title={dailyLossRemainingPct == null ? "风控日损预算未配置或不可用" : undefined}
                  >
                    {dailyLossRemainingPct == null ? "—" : `${dailyLossRemainingPct.toFixed(1)}%`}
                  </div>
                </div>
                </div>
              </div>
            </VoltCard>

            {/* 4. ACTIVE STRATEGIES OR COMPACT QUANT ARCHETYPES */}
            <VoltCard className="p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <VoltCardTitle
                    className="whitespace-nowrap"
                    icon={deployments.length > 0 ? <Cpu /> : <Flame />}
                  >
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
                    <Link
                      to="/factory?action=new"
                      className={voltButtonClass({ size: "sm", variant: "accent", className: "no-underline" })}
                    >
                      <Plus className="size-3.5" aria-hidden="true" />
                      新建
                    </Link>
                  </ClickSpark>
                  <Link
                    to="/factory"
                    className={voltButtonClass({ size: "sm", variant: "secondary", className: "no-underline" })}
                  >
                    <SlidersHorizontal className="size-3.5" aria-hidden="true" />
                    工坊
                  </Link>
                </div>
              </div>

              {depsLoading ? (
                <div className="space-y-2.5" role="status" aria-live="polite">
                  <span className="sr-only">正在同步托管策略…</span>
                  {[0, 1, 2].map((row) => (
                    <div
                      key={row}
                      className={cn(
                        "flex items-center justify-between gap-2 border border-border bg-surface px-3 py-3",
                        isCyber ? "rounded-[5px]" : "rounded-[9px]"
                      )}
                    >
                      <div className="min-w-0 space-y-1.5">
                        <div className="h-2.5 w-32 animate-pulse rounded-full bg-surface-2" />
                        <div className="h-2 w-48 animate-pulse rounded-full bg-surface-2/70" />
                      </div>
                      <div className="h-5 w-12 shrink-0 animate-pulse rounded-full bg-surface-2" />
                    </div>
                  ))}
                </div>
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
                                  "shrink-0 border px-1.5 py-0.2 font-mono text-[10px] font-bold",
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
                <div className="flex flex-col gap-2.5">
                  {deployments.map((d) => {
                    const running = d.status === "active";
                    return (
                      <SpotlightCard
                        key={d.id}
                        spotlightColor={running ? "#3df584" : accentHex}
                        intensity={running ? 0.1 : 0.06}
                        spotlightSize={180}
                        borderGlow={running ? 0.45 : 0.3}
                        className={cn("!p-3 !shadow-none", isCyber ? "!rounded-[5px]" : "!rounded-[9px]")}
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
                              <span className="truncate font-display text-[13px] font-bold text-text">
                                {d.name}
                              </span>
                              <span
                                className={cn(
                                  "px-1 py-0.2 font-mono text-[10px] font-bold",
                                  badgeRadius,
                                  d.execution_mode === "live"
                                    ? "bg-bear-soft text-bear"
                                    : d.execution_mode === "broker_demo"
                                      ? "bg-warn/20 text-warn"
                                      : "bg-accent-soft text-accent-text"
                                )}
                              >
                                {formatRunModeCn(d.execution_mode)}
                              </span>
                            </div>
                            <div className="mt-1 font-mono text-[10px] text-text-3 tnum">
                              {d.timeframe} · SL -{d.stop_loss_pct}% · TP +{d.take_profit_pct}% · R {d.risk_per_trade_pct}%
                            </div>
                          </div>

                          <div className="shrink-0 text-right font-mono">
                            {(() => {
                              // Only the paper ledger is aggregated server-side, so a broker/live
                              // deployment's total_pnl covers realized P&L alone.
                              const totalKnown = d.total_pnl_known !== false;
                              const depPnl = totalKnown ? (d.total_pnl ?? d.realized_pnl) : d.realized_pnl;
                              return (
                                <div
                                  className={cn("text-[12.5px] font-extrabold tnum", pnlTone(depPnl))}
                                  title={totalKnown ? undefined : "仅已实现盈亏：该部署的浮动盈亏未纳入统计"}
                                >
                                  {formatSignedUsd(depPnl)}
                                  {!totalKnown && (
                                    <span className="ml-1 text-[10px] font-normal text-text-3">已实现</span>
                                  )}
                                </div>
                              );
                            })()}
                            <div className="text-[10px] text-text-3">{d.total_orders} 笔</div>
                          </div>
                        </div>

                        <div className="mt-2.5 flex items-center justify-between border-t border-border/60 pt-2">
                          <div className="flex items-center gap-2">
                            <SquishSwitch
                              checked={running}
                              disabled={controlDeployment.isPending}
                              width={40}
                              height={20}
                              radius={10}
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

            {/* 4.5 DAILY DECISION CARD (Cross-market Watchlist + Polymarket + Gate Pulse) */}
            <DailyDecisionCardWidget />

            {/* 5. ENGINE STATE SNAPSHOT */}
            <VoltCard className="p-4" data-fab-avoid>
              <div className="mb-2.5 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <VoltCardTitle icon={<Terminal />}>引擎状态快照</VoltCardTitle>
                  <span className="font-mono text-[10px] text-text-3 tnum">
                    {snapshotTimeLabel}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void refreshSnapshot()}
                  disabled={snapshotRefreshing}
                  title="重新拉取快照数据源"
                  className="inline-flex min-h-[24px] cursor-pointer items-center gap-1 whitespace-nowrap font-mono text-[10px] text-text-3 transition hover:text-text disabled:cursor-default disabled:opacity-60"
                >
                  <RefreshCw className={cn("size-3", snapshotRefreshing && "animate-spin")} />
                  <span>{snapshotRefreshing ? "同步中" : "刷新"}</span>
                </button>
              </div>

              <div
                className={cn(
                  "divide-y divide-border/55 border border-border bg-surface font-mono text-[10.5px]",
                  isCyber ? "rounded-[4px]" : "rounded-[8px]"
                )}
              >
                {engineSnapshot.map((ev) => (
                  <div key={ev.id} className="flex items-start gap-2 px-3 py-2 leading-snug">
                    <span
                      className={cn(
                        "mt-0.5 shrink-0 px-1 py-0.2 text-[10px] font-bold",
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
