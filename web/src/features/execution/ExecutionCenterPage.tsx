import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bell,
  Building2,
  Clock,
  Cpu,
  History,
  ListOrdered,
  Lock,
  Package,
  RefreshCw,
  RotateCcw,
  Send,
  Shield,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { ChainReplay } from "@/components/trace/ChainReplay";
import { EmptyState } from "@/components/shell/EmptyState";
import { ObsidianDrawer } from "@/components/shell/ObsidianDrawer";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { Skeleton } from "@/components/shell/Skeleton";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { FadeIn } from "@/components/effects/FadeIn";
import { TradeReviewModal, type ReviewableTradeInput } from "@/features/trade/TradeReviewPanel";
import { CrossMarketNautilusHub } from "./CrossMarketNautilusHub";
import { MarketContextPanel } from "./MarketContextPanel";
import { ManagedDeploymentsPanel, QuickOrderTicketCard, type PickedLevel } from "./V3ExecutionToolsPanel";
import {
  useBrokerOverview,
  useBrokerStatus,
  useCancelAllOrders,
  useCancelBrokerOrder,
  useCancelOrder,
  useClosePaperSignal,
  useClosePosition,
  useDashboard,
  useExecutionCenter,
  useForceCloseAllPositions,
  useLiveReadiness,
  useOrdersPositions,
  usePaperSignalPositions,
  useRefreshPaperPositions,
  useRiskOverview,
  useSendSignalDigest,
  useUpdateSignalPushConfig,
} from "@/lib/hooks";
import { usePaperBrokerAccount, useResetPaperAccount, useStrategyDeployments } from "@/lib/v3Hooks";
import { ACCOUNT_MODES, useActiveContext, type AccountModeId } from "@/lib/activeContext";
import type { BrokerPositionSummary, PositionResponse, SignalPushConfig } from "@/lib/types";
import { ApiError } from "@/lib/api";
import { accountEquity } from "@/lib/dashboard";
import {
  ACCOUNT_BASE_CURRENCY,
  ACCOUNT_BASE_CURRENCY_CODE,
  formatExitReasonCn,
  formatOrderStatusCn,
  formatOrderTypeCn,
  formatPct,
  formatPrice,
  formatRunModeCn,
  formatSignedCurrency,
  formatSignedPct,
  formatStatusCn,
  isStaleMark,
  numOrNull,
  signedTone,
} from "@/lib/format";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import { useToast } from "@/lib/toast";
import { useMarketTickStream } from "@/lib/useMarketStream";
import { cn } from "@/lib/utils";

const CHANNEL_LABELS: Record<string, string> = {
  bark: "Bark (iPhone)",
  wecom: "企业微信",
  dingtalk: "钉钉",
  telegram: "Telegram",
  webhook: "Webhook",
  discord: "Discord",
  wxpusher: "个人微信",
  email: "邮件",
};

const PUSH_MODE_LABELS: Record<string, string> = {
  instant: "每次出信号立即推送",
  daily: "每日定时汇总推送",
  instant_and_daily: "实时 + 每日定时汇总",
  off: "已暂停推送",
};

const REASON_LABELS: Record<string, string> = {
  direct_broker_active: "直连交易所 API 通道运行正常（OKX / 券商直连）",
  freqtrade_status_error: "Freqtrade 执行容器尚未启动（当前直连交易所与本地模拟盘均不受影响）",
  freqtrade_unavailable: "Freqtrade 托管容器待机中，直连交易所与 Paper 模拟盘正常运行",
  data_source_unavailable: "行情数据源待接入或离线基准运行中",
  exchange_unreachable: "交易所连接待响应，请检查网络或 API 密钥",
};

function reasonText(codes: string[]): string {
  return codes.map((c) => REASON_LABELS[c] ?? c).join("；");
}

function formatSideCn(side: string): { label: string; tone: string } {
  const k = side.toLowerCase();
  if (k === "long" || k === "buy") return { label: "做多", tone: "bg-bull-soft text-bull" };
  if (k === "short" || k === "sell") return { label: "做空", tone: "bg-bear-soft text-bear" };
  return { label: side, tone: "bg-surface text-text-2" };
}

const fmt2 = (v: number) =>
  v.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Sign glyph for a `signedTone` result; `flat` carries no sign at all. */
const signFor = (tone: "bull" | "bear" | "flat") =>
  tone === "bull" ? "+" : tone === "bear" ? "-" : "";

const CURRENCY_PREFIX: Record<string, string> = {
  USD: "$",
  USDT: "$",
  USDC: "$",
  HKD: "HK$",
  CNY: "¥",
  CNH: "¥",
  RMB: "¥",
};

/** null = no currency code, so no prefix may be invented for the amount. */
function currencyPrefix(code: string | null | undefined): string | null {
  const key = (code ?? "").trim().toUpperCase();
  if (!key) return null;
  return CURRENCY_PREFIX[key] ?? `${key} `;
}

interface CcyAmount {
  ccy: string | null;
  value: number | null;
}

interface CcyTotal {
  ccy: string | null;
  value: number | null;
}

/** Accounts and positions span USD / HKD / CNY, so amounts are only ever summed inside one currency. */
function sumByCurrency(rows: CcyAmount[]): CcyTotal[] {
  const acc = new Map<string | null, { sum: number; unknown: boolean }>();
  for (const row of rows) {
    const cur = acc.get(row.ccy) ?? { sum: 0, unknown: false };
    if (row.value == null || !Number.isFinite(row.value)) cur.unknown = true;
    else cur.sum += row.value;
    acc.set(row.ccy, cur);
  }
  return [...acc.entries()].map(([ccy, cur]) => ({ ccy, value: cur.unknown ? null : cur.sum }));
}

function quoteCurrencyOf(symbol: string): string | null {
  const s = symbol.trim().toUpperCase();
  const slash = s.lastIndexOf("/");
  if (slash < 0) return null;
  return s.slice(slash + 1).split(":")[0] || null;
}

/**
 * Notional exposure of a broker holding. The entry price is a cost basis, not a market value, so
 * it is never substituted for a missing mark: a provider that returns neither market value nor
 * last price leaves the exposure unknown.
 */
function brokerNotional(p: BrokerPositionSummary): number | null {
  const marketValue = numOrNull(p.market_value);
  if (marketValue != null) return Math.abs(marketValue);
  const price = numOrNull(p.current_price);
  const qty = numOrNull(p.qty);
  if (price == null || qty == null || price <= 0) return null;
  return Math.abs(price * qty);
}

/** Same rule for a Freqtrade position: without a live mark there is no exposure to report. */
function positionNotional(p: PositionResponse): number | null {
  if (p.current_price_known === false) return null;
  const price = numOrNull(p.current_price);
  const qty = numOrNull(p.quantity);
  if (price == null || qty == null || price <= 0) return null;
  return Math.abs(price * qty);
}

function CcyTotals({
  totals,
  signed = false,
  decimals = 2,
  className,
}: {
  totals: CcyTotal[];
  signed?: boolean;
  decimals?: number;
  className?: string;
}) {
  if (totals.length === 0) return <span className="text-text-3">—</span>;
  return (
    <span className={cn("flex flex-col items-start", className)}>
      {totals.map((t, idx) => {
        const prefix = currencyPrefix(t.ccy);
        if (t.value == null || prefix == null) {
          return (
            <span key={idx} className="text-text-3">
              —
            </span>
          );
        }
        if (signed) {
          // A value that rounds to zero at this precision is flat, never a gain or a loss, and
          // must never print as "+$0.00" or "-$0.00".
          const tone = signedTone(t.value, decimals);
          return (
            <span
              key={idx}
              className={tone === "bull" ? "text-bull" : tone === "bear" ? "text-bear" : "text-text-2"}
            >
              {formatSignedCurrency(t.value, prefix, decimals)}
            </span>
          );
        }
        return (
          <span key={idx}>
            {prefix}
            {t.value.toLocaleString("zh-CN", {
              minimumFractionDigits: decimals,
              maximumFractionDigits: decimals,
            })}
          </span>
        );
      })}
    </span>
  );
}

type DeskTabId = "positions" | "orders" | "history" | "deployments";

function normalizeDeskParam(raw: string | null): DeskTabId | null {
  if (!raw) return null;
  if (raw === "paper" || raw === "positions") return "positions";
  if (raw === "orders") return "orders";
  if (raw === "history") return "history";
  if (raw === "sessions" || raw === "deployments") return "deployments";
  return null;
}

export default function ExecutionCenterPage({
  onJumpTab,
}: {
  onJumpTab?: (target: "execution" | "review" | "risk" | "ops" | "readiness" | "reconcile") => void;
}) {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { notify } = useToast();
  const { accountMode, setAccountMode } = useActiveContext();
  const { ticksBySymbol } = useMarketTickStream(true);

  const { data, isLoading, error: execError } = useExecutionCenter();
  const { data: dashboard } = useDashboard();
  const { data: ordersData, error: ordersError } = useOrdersPositions();
  const { data: paperData, isLoading: paperLoading } = usePaperSignalPositions(undefined, true);
  const {
    data: paperAccount,
    isLoading: paperAccountLoading,
    isError: paperAccountError,
    error: paperAccountErrObj,
    refetch: refetchPaperAccount,
  } = usePaperBrokerAccount();
  const { data: depData } = useStrategyDeployments();
  const { data: riskOverview } = useRiskOverview();
  const { data: readinessData } = useLiveReadiness({});
  const { data: brokerStatus } = useBrokerStatus();
  const hasConfiguredBroker = (brokerStatus?.brokers ?? []).some((b) => b.configured);
  const { data: brokerOverview, error: brokerOverviewError } = useBrokerOverview(hasConfiguredBroker);

  const cancelBrokerOrder = useCancelBrokerOrder();
  const cancelOrder = useCancelOrder();
  const closePos = useClosePosition();
  const closePaperMut = useClosePaperSignal();
  const refreshPaperMut = useRefreshPaperPositions();
  const resetPaperMut = useResetPaperAccount();
  const cancelAll = useCancelAllOrders();
  const forceCloseAll = useForceCloseAllPositions();
  const updateSignalPush = useUpdateSignalPushConfig();
  const sendDigest = useSendSignalDigest();

  const urlDesk = normalizeDeskParam(searchParams.get("desk"));
  const [deskTab, setDeskTab] = useState<DeskTabId>(() => urlDesk ?? "positions");
  const [historyFilter, setHistoryFilter] = useState<"all" | "closed" | "cancelled">("all");
  const [armedPaperId, setArmedPaperId] = useState<string | null>(null);
  const [armedPosId, setArmedPosId] = useState<string | null>(null);
  const [armedOrderId, setArmedOrderId] = useState<string | null>(null);
  const [armedPaperOrderId, setArmedPaperOrderId] = useState<string | null>(null);
  const [armedBrokerOrderId, setArmedBrokerOrderId] = useState<string | null>(null);
  const [traceOpen, setTraceOpen] = useState(false);
  const [confirmBulk, setConfirmBulk] = useState<"cancel_all" | "force_close_all" | null>(null);
  const [showPushModal, setShowPushModal] = useState(false);
  const [pushDraft, setPushDraft] = useState<SignalPushConfig | null>(null);

  // The order book and the ticket are siblings, so the page carries a clicked level between them.
  const [pickedLevel, setPickedLevel] = useState<PickedLevel | null>(null);
  const handlePickPrice = (symbol: string, price: number) =>
    setPickedLevel((prev) => ({ seq: (prev?.seq ?? 0) + 1, symbol, price }));

  // Paper capital reset / adjust modal
  const [showResetModal, setShowResetModal] = useState(false);
  const [resetCapitalDraft, setResetCapitalDraft] = useState("");
  const [resetClearHistory, setResetClearHistory] = useState(false);
  const [reviewingTrade, setReviewingTrade] = useState<ReviewableTradeInput | null>(null);

  useEffect(() => {
    if (urlDesk) {
      setDeskTab(urlDesk);
    }
  }, [urlDesk]);

  // A destructive confirmation must not stay armed while the trader looks away.
  useEffect(() => {
    if (
      armedPaperId == null &&
      armedPosId == null &&
      armedOrderId == null &&
      armedPaperOrderId == null &&
      armedBrokerOrderId == null
    ) {
      return;
    }
    const timer = window.setTimeout(() => {
      setArmedPaperId(null);
      setArmedPosId(null);
      setArmedOrderId(null);
      setArmedPaperOrderId(null);
      setArmedBrokerOrderId(null);
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [armedPaperId, armedPosId, armedOrderId, armedPaperOrderId, armedBrokerOrderId]);

  const handleSelectDeskTab = (next: DeskTabId) => {
    setDeskTab(next);
    const p = new URLSearchParams(searchParams);
    p.set("desk", next);
    setSearchParams(p, { replace: true });
  };

  const isPaperMode = accountMode === "paper";
  // The non-paper branch serves both broker_demo and live; naming it 实盘 would claim real money.
  const scopeLabel = accountMode === "live" ? "实盘" : accountMode === "broker_demo" ? "券商模拟" : "模拟";
  const executionRestricted = execError instanceof ApiError && execError.status === 403;
  // A refused read (403) leaves the container book unread, which is not the same as an empty book:
  // a tenant trader can start a dry-run on the shared container and still be denied the read. Any
  // failure (403, 503, network) must never render as "no positions".
  const isUnprovisioned = (e: unknown) => e instanceof ApiError && e.status === 403;
  const liveFeedUnprovisioned =
    !isPaperMode && (isUnprovisioned(ordersError) || isUnprovisioned(brokerOverviewError));
  const liveFeedUnknown =
    !isPaperMode &&
    ((ordersData == null && ordersError != null && !isUnprovisioned(ordersError)) ||
      (brokerOverviewError != null && !isUnprovisioned(brokerOverviewError)));
  const directBrokerMode =
    data?.freqtrade_heartbeat === "direct_broker" ||
    Boolean(data?.reason_codes?.includes("direct_broker_active")) ||
    (hasConfiguredBroker && (brokerOverview?.accounts?.length ?? 0) > 0);
  const healthy = data?.state === "running" || data?.state === "healthy" || directBrokerMode;
  const sandboxStandby =
    executionRestricted ||
    (!healthy &&
      (data?.state === "degraded" ||
        data?.state === "unhealthy" ||
        data?.freqtrade_heartbeat === "unavailable" ||
        Boolean(data?.reason_codes?.some((c) => c.includes("freqtrade")))));

  const positions = ordersData?.positions ?? [];
  const orders = ordersData?.orders ?? [];
  const brokerPositions = brokerOverview?.positions ?? [];
  const brokerOrders = brokerOverview?.orders ?? [];
  // With Freqtrade offline the BFF replays the broker holdings it just pulled into `positions` /
  // `orders`. Those are the same holdings as the overview rows below, which also carry the
  // provider, so the replayed copies must not be drawn or summed a second time. Until the overview
  // lands they are the only holdings on screen, so they stay.
  const bffReplaysBroker = (ordersData?.reason_codes ?? []).includes("direct_broker_active");
  const replayIsDuplicate = bffReplaysBroker && (brokerPositions.length > 0 || brokerOrders.length > 0);
  const livePositions = replayIsDuplicate ? [] : positions;
  const liveOrders = replayIsDuplicate ? [] : orders;
  // Each batch action acts on exactly one source: Freqtrade while it answers, otherwise every
  // connected broker. The label must count the rows it will really touch.
  const closablePositions = bffReplaysBroker ? brokerPositions : positions;
  const cancellableOrders = bffReplaysBroker ? brokerOrders : orders;
  const sessions = data?.sessions ?? [];
  const deploymentsCount = depData?.deployments?.length ?? 0;

  // Split Paper Ledger cleanly by real lifecycle status
  const allPaperRows = paperData?.positions ?? [];
  const openPaperPositions = useMemo(
    () => allPaperRows.filter((p) => p.status === "open"),
    [allPaperRows]
  );
  const pendingPaperOrders = useMemo(
    () => allPaperRows.filter((p) => p.status === "pending"),
    [allPaperRows]
  );
  const closedPaperTrades = useMemo(
    () => allPaperRows.filter((p) => p.status === "closed"),
    [allPaperRows]
  );
  const cancelledPaperOrders = useMemo(
    () => allPaperRows.filter((p) => p.status === "cancelled"),
    [allPaperRows]
  );
  const historyPaperRows = useMemo(() => {
    if (historyFilter === "closed") return closedPaperTrades;
    if (historyFilter === "cancelled") return cancelledPaperOrders;
    return allPaperRows.filter((p) => p.status === "closed" || p.status === "cancelled");
  }, [allPaperRows, closedPaperTrades, cancelledPaperOrders, historyFilter]);

  // Paper stop-loss & take-profit conditional protection triggers
  const paperTriggerOrders = useMemo(() => {
    const out: Array<{
      id: string;
      signalId: string;
      symbol: string;
      kind: "take_profit" | "stop_loss";
      triggerPrice: number;
      currentPrice: number;
      stale: boolean;
      sizeUsdt: number;
      openedAt: string | null;
    }> = [];
    for (const p of openPaperPositions) {
      const stale = isStaleMark(p.price_age_s);
      if (p.take_profit != null && p.take_profit > 0) {
        out.push({
          id: `${p.id}-tp`,
          signalId: p.signal_id,
          symbol: p.symbol,
          kind: "take_profit",
          triggerPrice: p.take_profit,
          currentPrice: p.current_price || p.entry_price,
          stale,
          sizeUsdt: p.size_usdt,
          openedAt: p.opened_at,
        });
      }
      if (p.stop_loss != null && p.stop_loss > 0) {
        out.push({
          id: `${p.id}-sl`,
          signalId: p.signal_id,
          symbol: p.symbol,
          kind: "stop_loss",
          triggerPrice: p.stop_loss,
          currentPrice: p.current_price || p.entry_price,
          stale,
          sizeUsdt: p.size_usdt,
          openedAt: p.opened_at,
        });
      }
    }
    return out;
  }, [openPaperPositions]);

  // Aggregated Live / Broker Assets
  const totalLivePositions = livePositions.length + brokerPositions.length;
  const liveAccounts = brokerOverview?.accounts ?? [];
  // A provider may expose several accounts; an ambiguous provider currency stays unknown.
  const providerCcy = useMemo(() => {
    const map = new Map<string, string | null>();
    for (const a of brokerOverview?.accounts ?? []) {
      const ccy = (a.currency ?? "").trim().toUpperCase() || null;
      const prev = map.get(a.provider);
      map.set(a.provider, prev === undefined || prev === ccy ? ccy : null);
    }
    return map;
  }, [brokerOverview?.accounts]);

  const liveEquityTotals: CcyTotal[] =
    liveAccounts.length > 0
      ? sumByCurrency(liveAccounts.map((a) => ({ ccy: (a.currency ?? "").trim().toUpperCase() || null, value: a.equity })))
      : (() => {
          const eq = accountEquity(dashboard);
          return eq == null ? [] : [{ ccy: ACCOUNT_BASE_CURRENCY_CODE, value: eq }];
        })();
  const liveCashTotals = sumByCurrency(
    liveAccounts.map((a) => ({ ccy: (a.currency ?? "").trim().toUpperCase() || null, value: a.cash }))
  );
  const liveUnrealizedTotals = sumByCurrency([
    ...livePositions.map((p) => ({
      ccy: quoteCurrencyOf(p.symbol),
      value: p.unrealized_pnl_known === false ? null : p.unrealized_pnl,
    })),
    ...brokerPositions.map((p) => ({ ccy: providerCcy.get(p.provider) ?? null, value: p.unrealized_pnl })),
  ]);
  const liveNotionalTotals = sumByCurrency([
    ...livePositions.map((p) => ({ ccy: quoteCurrencyOf(p.symbol), value: positionNotional(p) })),
    ...brokerPositions.map((p) => ({ ccy: providerCcy.get(p.provider) ?? null, value: brokerNotional(p) })),
  ]);

  // Mode-aware top banner metrics (never fabricate $100,000 before real data arrives)
  const paperPrefix = currencyPrefix(paperAccount?.currency) ?? ACCOUNT_BASE_CURRENCY;
  const paperEquity: number | null = paperAccount?.equity ?? null;
  const paperCash: number | null = paperAccount?.cash ?? paperAccount?.equity ?? null;
  const paperUsedMargin = paperAccount?.used_margin ?? 0;
  const paperFrozenMargin = paperAccount?.frozen_margin ?? 0;
  const paperUnrealized: number | null =
    paperAccount?.unrealized_pnl ??
    (paperData ? openPaperPositions.reduce((s, p) => s + (p.pnl_usdt ?? 0), 0) : null);
  const paperRealized: number | null =
    paperAccount?.realized_pnl ??
    (paperData ? closedPaperTrades.reduce((s, p) => s + (p.pnl_usdt ?? 0), 0) : null);
  const paperWinRate = paperAccount?.win_rate_pct ?? null;

  const activePositionsCount = isPaperMode ? openPaperPositions.length : totalLivePositions;
  const activeOrdersCount = isPaperMode
    ? pendingPaperOrders.length + paperTriggerOrders.length
    : liveOrders.length + brokerOrders.length;
  const totalHistoryCount = closedPaperTrades.length + cancelledPaperOrders.length;

  const { passed: passedChecks, total: totalChecks, known: readinessKnown } = countPassedReadinessChecks(
    readinessData?.checks ?? []
  );

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      {/* 1. TOP LAYER: Mode-Aware Account Assets & P&L Banner (Above the Fold) */}
      <FadeIn index={0}>
        <VoltCard className="overflow-hidden p-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
            <div className="flex flex-wrap items-center gap-2.5">
              {/* Inline Account Mode Switcher synced with Sidebar */}
              <div
                role="group"
                aria-label="交易账户域"
                className="inline-flex max-w-full items-center gap-0.5 rounded-lg border border-border bg-surface p-0.5 font-mono text-[11px]"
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
                        "whitespace-nowrap rounded-md px-2.5 py-1 font-semibold transition",
                        active
                          ? m === "live"
                            ? "bg-danger text-white"
                            : m === "broker_demo"
                            ? "bg-warn/20 text-warn"
                            : "bg-accent-soft text-accent-text"
                          : "text-text-3 hover:text-text"
                      )}
                    >
                      <span className="sm:hidden">{ACCOUNT_MODES[m].shortLabel}</span>
                      <span className="hidden sm:inline">{ACCOUNT_MODES[m].label}</span>
                    </button>
                  );
                })}
              </div>

              <span
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold",
                  isPaperMode
                    ? "border-accent/35 bg-accent-soft text-accent-text"
                    : healthy
                    ? "border-bull/35 bg-bull-soft text-bull"
                    : sandboxStandby
                    ? "border-accent/35 bg-accent-soft text-accent-text"
                    : "border-bear/35 bg-bear-soft text-bear"
                )}
              >
                <span
                  className="size-1.5 rounded-full"
                  style={{
                    background: isPaperMode
                      ? "var(--accent)"
                      : healthy
                      ? "var(--bull)"
                      : sandboxStandby
                      ? "var(--accent)"
                      : "var(--bear)",
                  }}
                />
                {isPaperMode
                  ? paperAccount?.starting_equity != null
                    ? `统一模拟账本 · 初始 $${paperAccount.starting_equity.toLocaleString()}`
                    : paperAccountError
                      ? "统一模拟账本 · 账户数据获取失败"
                      : "统一模拟账本 · 同步中…"
                  : executionRestricted
                  ? "未开通执行容器"
                  : directBrokerMode
                  ? `直连在线 · ${(brokerOverview?.accounts?.[0]?.provider ?? brokerStatus?.market_routes?.crypto?.provider_name ?? "API").toUpperCase()}`
                  : healthy
                  ? "执行引擎在线"
                  : "直连/沙盒待机"}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {isPaperMode && (
                <>
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    icon={<RefreshCw className={cn(refreshPaperMut.isPending && "animate-spin")} />}
                    disabled={refreshPaperMut.isPending}
                    onClick={() =>
                      refreshPaperMut.mutate(undefined, {
                        onSuccess: (r) =>
                          notify(
                            "模拟行情与挂单已刷新",
                            `持仓 ${r.open} · 限价成交 ${r.filled ?? 0} · 止盈/止损结算 ${r.closed}`,
                            "bull"
                          ),
                        onError: (e) => notify("刷新失败", e instanceof Error ? e.message : "请重试", "bear"),
                      })
                    }
                  >
                    刷新行情与撮合
                  </VoltButton>
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    icon={<RotateCcw />}
                    onClick={() => {
                      setResetCapitalDraft(
                        paperAccount?.starting_equity != null
                          ? String(Math.round(paperAccount.starting_equity))
                          : ""
                      );
                      setResetClearHistory(false);
                      setShowResetModal(true);
                    }}
                  >
                    调整 / 重置本金
                  </VoltButton>
                </>
              )}
              <VoltButton size="sm" variant="secondary" icon={<Activity />} onClick={() => setTraceOpen(true)}>
                成交溯源
              </VoltButton>
              <VoltButton
                size="sm"
                variant="secondary"
                icon={<ArrowRight />}
                onClick={() => navigate("/factory?view=evolve")}
              >
                归因进化
              </VoltButton>
            </div>
          </div>

          {isPaperMode && paperAccountError && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bear/35 bg-bear-soft/45 px-3.5 py-2 text-[12px]">
              <div className="flex items-center gap-2 text-bear">
                <AlertTriangle className="size-4 shrink-0" />
                <span>
                  模拟账本权益获取失败：
                  {paperAccountErrObj instanceof Error ? paperAccountErrObj.message : "请检查网络或后端状态"}
                </span>
              </div>
              <VoltButton size="sm" variant="secondary" icon={<RefreshCw />} onClick={() => void refetchPaperAccount()}>
                重新加载
              </VoltButton>
            </div>
          )}

          {/* 5-Column Account Equity & P&L Telemetry Strip */}
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <div className="rounded-xl border border-border bg-surface/55 px-3.5 py-2.5">
              <div className="text-[11px] text-text-3">
                {isPaperMode ? "模拟总资产净值" : `${scopeLabel}总权益（按币种）`}
              </div>
              <div className="tnum mt-1 font-display text-[19px] font-bold tracking-tight text-text">
                {isPaperMode ? (
                  paperAccountLoading && paperEquity == null ? (
                    <div className="h-[22px] w-24 animate-pulse rounded bg-surface-2" />
                  ) : paperEquity == null ? (
                    <span className="font-mono text-[14px] text-bear">获取失败</span>
                  ) : (
                    <>
                      {paperPrefix}
                      {fmt2(paperEquity)}
                    </>
                  )
                ) : (
                  <CcyTotals totals={liveEquityTotals} className="font-mono text-[15px]" />
                )}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-surface/55 px-3.5 py-2.5">
              <div className="text-[11px] text-text-3">可用余额 / 购买力</div>
              <div className="tnum mt-1 font-mono text-[16px] font-bold text-text">
                {isPaperMode ? (
                  paperAccountLoading && paperCash == null ? (
                    <div className="h-[20px] w-20 animate-pulse rounded bg-surface-2" />
                  ) : paperCash == null ? (
                    <span className="text-text-3">—</span>
                  ) : (
                    <>
                      {paperPrefix}
                      {fmt2(paperCash)}
                    </>
                  )
                ) : (
                  <CcyTotals totals={liveCashTotals} />
                )}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-surface/55 px-3.5 py-2.5">
              <div className="text-[11px] text-text-3">
                {isPaperMode ? "已用保证金 / 挂单冻结" : "名义敞口（非保证金）"}
              </div>
              <div className="tnum mt-1 font-mono text-[14px] font-semibold text-text">
                {isPaperMode ? (
                  paperAccountLoading && paperEquity == null ? (
                    <div className="h-[18px] w-16 animate-pulse rounded bg-surface-2" />
                  ) : paperEquity == null ? (
                    <span className="text-text-3">—</span>
                  ) : (
                    <>
                      {paperPrefix}
                      {paperUsedMargin.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}
                      {paperFrozenMargin > 0 && (
                        <span className="ml-1.5 text-[11.5px] text-warn">
                          + 冻 {paperPrefix}
                          {paperFrozenMargin.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}
                        </span>
                      )}
                    </>
                  )
                ) : (
                  <CcyTotals totals={liveNotionalTotals} decimals={0} />
                )}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-surface/55 px-3.5 py-2.5">
              <div className="text-[11px] text-text-3">当前浮动盈亏</div>
              {isPaperMode ? (
                <div
                  className={cn(
                    "tnum mt-1 font-mono text-[16px] font-bold",
                    paperUnrealized == null
                      ? "text-text-3"
                      : signedTone(paperUnrealized) === "bull"
                        ? "text-bull"
                        : signedTone(paperUnrealized) === "bear"
                          ? "text-bear"
                          : "text-text-2"
                  )}
                >
                  {paperUnrealized == null ? (
                    "—"
                  ) : (
                    <>
                      {signFor(signedTone(paperUnrealized))}
                      {paperPrefix}
                      {fmt2(Math.abs(paperUnrealized))}
                    </>
                  )}
                </div>
              ) : (
                <CcyTotals totals={liveUnrealizedTotals} signed className="mt-1 text-[16px] font-bold" />
              )}
            </div>

            <div className="rounded-xl border border-border bg-surface/55 px-3.5 py-2.5">
              <div className="text-[11px] text-text-3">
                {isPaperMode ? `已实现盈亏 (${closedPaperTrades.length} 笔)` : `${scopeLabel}风控准入`}
              </div>
              {isPaperMode ? (
                <div className="tnum mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 font-mono text-[16px] font-bold">
                  {paperRealized == null ? (
                    <span className="text-text-3" title="账本尚未返回已实现盈亏">
                      —
                    </span>
                  ) : (
                    <span
                      className={
                        signedTone(paperRealized) === "bull"
                          ? "text-bull"
                          : signedTone(paperRealized) === "bear"
                            ? "text-bear"
                            : "text-text-2"
                      }
                    >
                      {signFor(signedTone(paperRealized))}
                      {paperPrefix}
                      {fmt2(Math.abs(paperRealized))}
                    </span>
                  )}
                  {paperWinRate != null && (
                    <span className="whitespace-nowrap text-[11.5px] font-semibold text-accent-text">
                      胜率 {formatPct(paperWinRate, 0)}
                    </span>
                  )}
                </div>
              ) : (
                <div className="tnum mt-1 font-mono text-[16px] font-bold text-accent-text">
                  {readinessKnown ? `${passedChecks} / ${totalChecks} 通过` : "门禁未确认"}
                </div>
              )}
            </div>
          </div>
        </VoltCard>
      </FadeIn>

      {executionRestricted && (
        <FadeIn index={0}>
          <div className="flex items-center gap-3 rounded-xl border border-warn/30 bg-warn/10 px-4 py-3">
            <Lock className="size-4 shrink-0 text-warn" />
            <div className="min-w-0">
              <div className="text-[12.5px] font-semibold text-text">当前账号未开通执行容器</div>
              <div className="mt-0.5 text-[12px] text-text-2">
                执行容器状态接口返回 403：全局执行通道仅对平台管理员开放，租户需启用「专属执行档案」。这不是引擎待机或故障，但也意味着无法确认执行容器内是否有持仓或委托；模拟账本、行情与下单面板不受影响。
              </div>
            </div>
          </div>
        </FadeIn>
      )}

      {!isPaperMode && !healthy && data && !sandboxStandby && (
        <FadeIn index={0}>
          <div className="flex items-center gap-3 rounded-xl border border-warn/30 bg-warn/10 px-4 py-3">
            <AlertTriangle className="size-4 shrink-0 text-warn" />
            <div className="min-w-0">
              <div className="text-[12.5px] font-semibold text-text">{scopeLabel}执行容器状态异常</div>
              {data.reason_codes.length > 0 && (
                <div className="mt-0.5 text-[12px] text-text-2">{reasonText(data.reason_codes)}</div>
              )}
            </div>
          </div>
        </FadeIn>
      )}

      {/* 2. MAIN 2/3 + 1/3 TRADING TERMINAL LAYOUT */}
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1.65fr)_370px]">
        {/* LEFT 2/3: market context for the ticket's symbol + main ledger (4 Focused Tabs) */}
        <FadeIn index={1} className="min-w-0 space-y-4">
          <MarketContextPanel ticksBySymbol={ticksBySymbol} onPickPrice={handlePickPrice} />
          <VoltCard className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-surface/40 px-4 py-3">
              <SpringPillTabs
                size="sm"
                value={deskTab}
                onChange={(id) => handleSelectDeskTab(id as DeskTabId)}
                items={[
                  {
                    id: "positions",
                    label: `当前持仓 (${scopeLabel})`,
                    badge: activePositionsCount > 0 ? activePositionsCount : undefined,
                    icon: Package,
                  },
                  {
                    id: "orders",
                    label: "当前委托 / 挂单",
                    badge: activeOrdersCount > 0 ? activeOrdersCount : undefined,
                    icon: ListOrdered,
                  },
                  {
                    id: "history",
                    label: "成交与盈亏明细",
                    badge: totalHistoryCount > 0 ? totalHistoryCount : undefined,
                    icon: History,
                  },
                  {
                    id: "deployments",
                    label: "策略托管",
                    badge: deploymentsCount + sessions.length > 0 ? deploymentsCount + sessions.length : undefined,
                    icon: Cpu,
                  },
                ]}
              />

              {!isPaperMode && (deskTab === "positions" || deskTab === "orders") && (
                <div className="flex flex-wrap items-center gap-2">
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    disabled={cancellableOrders.length === 0 || cancelAll.isPending}
                    onClick={() => setConfirmBulk("cancel_all")}
                  >
                    全撤挂单 ({cancellableOrders.length})
                  </VoltButton>
                  <VoltButton
                    size="sm"
                    variant="danger"
                    disabled={closablePositions.length === 0 || forceCloseAll.isPending}
                    onClick={() => setConfirmBulk("force_close_all")}
                  >
                    全部强平 ({closablePositions.length})
                  </VoltButton>
                </div>
              )}
            </div>

            {/* TAB 1: CURRENT POSITIONS (Mode-Aware) */}
            {deskTab === "positions" ? (
              isPaperMode ? (
                paperLoading && allPaperRows.length === 0 ? (
                  <div className="space-y-2.5 p-5">
                    {Array.from({ length: 4 }, (_, i) => (
                      <Skeleton key={i} className="h-10 w-full" />
                    ))}
                  </div>
                ) : openPaperPositions.length === 0 ? (
                  <EmptyState
                    compact
                    icon={<Package />}
                    title="模拟账本当前空仓"
                    description={
                      pendingPaperOrders.length > 0
                        ? `当前有 ${pendingPaperOrders.length} 笔限价挂单正在等待价格触发，可前往「当前委托 / 挂单」查看或撤单。`
                        : "可在右侧「快速下单」直接市价/限价开仓，或在首页「盘面与机会」点击「+模拟」快速入场。"
                    }
                    action={
                      pendingPaperOrders.length > 0 ? (
                        <VoltButton size="sm" variant="primary" onClick={() => handleSelectDeskTab("orders")}>
                          查看 {pendingPaperOrders.length} 笔限价挂单
                        </VoltButton>
                      ) : (
                        <VoltButton size="sm" variant="primary" onClick={() => navigate("/")}>
                          前往盘面挑选标的
                        </VoltButton>
                      )
                    }
                  />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border bg-surface/35 text-left text-[11px] font-medium text-text-3">
                          <th className="px-4 py-2.5">标的</th>
                          <th className="px-3 py-2.5">方向</th>
                          <th className="px-3 py-2.5 text-right">名义仓位</th>
                          <th className="px-3 py-2.5 text-right">入场价</th>
                          <th className="px-3 py-2.5 text-right">最新现价</th>
                          <th className="px-3 py-2.5 text-right">浮动盈亏</th>
                          <th className="px-3 py-2.5 text-right">止损 / 止盈线</th>
                          <th className="px-4 py-2.5 text-right">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {openPaperPositions.map((p) => {
                          const side = formatSideCn(p.side);
                          const armed = armedPaperId === p.id;
                          const pnlTone = signedTone(p.pnl_usdt);
                          const staleMark = isStaleMark(p.price_age_s);
                          return (
                            <tr key={p.id} className="border-b border-border/50 last:border-0 hover:bg-surface/55">
                              <td className="px-4 py-3 font-mono font-semibold text-text">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={p.symbol} size="sm" />
                                  <span>{p.symbol}</span>
                                </div>
                              </td>
                              <td className="whitespace-nowrap px-3 py-3">
                                <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold", side.tone)}>
                                  {side.label}
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text-2">
                                ${(p.size_usdt ?? 0).toLocaleString("zh-CN", { maximumFractionDigits: 0 })}
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text-2">
                                {formatPrice(p.entry_price, p.symbol)}
                              </td>
                              <td className="tnum whitespace-nowrap px-3 py-3 text-right font-mono text-text">
                                {formatPrice(p.current_price || p.entry_price, p.symbol)}
                                {staleMark && (
                                  <span
                                    className="ml-1.5 rounded bg-warn/15 px-1 py-0.5 align-middle text-[10px] font-semibold text-warn"
                                    title={`现价已 ${Math.max(1, Math.round((p.price_age_s ?? 0) / 60))} 分钟未刷新，显示最近一次估值`}
                                  >
                                    滞后
                                  </span>
                                )}
                              </td>
                              <td
                                className={cn(
                                  "tnum whitespace-nowrap px-3 py-3 text-right font-mono font-semibold",
                                  staleMark
                                    ? "text-text-3"
                                    : pnlTone === "bull"
                                      ? "text-bull"
                                      : pnlTone === "bear"
                                        ? "text-bear"
                                        : "text-text-2"
                                )}
                                title={staleMark ? "该盈亏基于未刷新的现价" : undefined}
                              >
                                {formatSignedCurrency(p.pnl_usdt)}
                                <span className="ml-1 text-[11px] opacity-80">({formatSignedPct(p.pnl_pct)})</span>
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-[11.5px] leading-tight">
                                <span className="block text-bear">
                                  {p.stop_loss ? formatPrice(p.stop_loss, p.symbol) : "—"}
                                </span>
                                <span className="block text-bull">
                                  {p.take_profit ? formatPrice(p.take_profit, p.symbol) : "—"}
                                </span>
                              </td>
                              <td className="px-4 py-3 text-right">
                                {armed ? (
                                  <div className="inline-flex items-center gap-1.5">
                                    <VoltButton
                                      size="sm"
                                      variant="danger"
                                      disabled={closePaperMut.isPending}
                                      onClick={() => {
                                        setArmedPaperId(null);
                                        closePaperMut.mutate(
                                          { signalId: p.signal_id },
                                          {
                                            onSuccess: () =>
                                              notify("模拟仓已平仓结算", `${p.symbol} 盈亏已记入成交明细`, "bull"),
                                            onError: (e) =>
                                              notify("结算失败", e instanceof Error ? e.message : "请重试", "bear"),
                                          }
                                        );
                                      }}
                                    >
                                      确认平仓
                                    </VoltButton>
                                    <button
                                      type="button"
                                      onClick={() => setArmedPaperId(null)}
                                      className="text-[11.5px] text-text-3 hover:text-text"
                                    >
                                      取消
                                    </button>
                                  </div>
                                ) : (
                                  <VoltButton size="sm" variant="secondary" onClick={() => setArmedPaperId(p.id)}>
                                    平仓
                                  </VoltButton>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )
              ) : isLoading ? (
                <div className="space-y-2.5 p-5">
                  {Array.from({ length: 4 }, (_, i) => (
                    <Skeleton key={i} className="h-10 w-full" />
                  ))}
                </div>
              ) : totalLivePositions === 0 ? (
                <EmptyState
                  compact
                  icon={liveFeedUnprovisioned ? <Lock /> : liveFeedUnknown ? <AlertTriangle /> : <Package />}
                  title={
                    liveFeedUnprovisioned
                      ? "执行容器持仓无法读取"
                      : liveFeedUnknown
                      ? "实盘持仓读取失败，无法确认是否空仓"
                      : "当前无实盘 / 券商持仓"
                  }
                  description={
                    liveFeedUnprovisioned
                      ? "当前账号无权读取执行容器账本（403），此处空白不代表空仓；直连券商 / 交易所当前无持仓。"
                      : liveFeedUnknown
                      ? "执行通道没有返回持仓数据，请检查连接后重试；此处空白不代表空仓。"
                      : openPaperPositions.length > 0
                      ? `你当前在「模拟账本」有 ${openPaperPositions.length} 笔持仓；可点击顶部切换至模拟账本查看，或在右侧提交直连委托。`
                      : "绑定交易所或券商实盘通道并开仓后，实时持仓、未实现盈亏与止盈止损水位会同步显示在此。"
                  }
                  action={
                    openPaperPositions.length > 0 ? (
                      <VoltButton size="sm" variant="primary" onClick={() => setAccountMode("paper")}>
                        切到模拟账本 ({openPaperPositions.length} 仓)
                      </VoltButton>
                    ) : undefined
                  }
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[13px]">
                    <thead>
                      <tr className="border-b border-border bg-surface/35 text-left text-[11px] font-medium text-text-3">
                        <th className="px-4 py-2.5">标的</th>
                        <th className="px-3 py-2.5">方向</th>
                        <th className="px-3 py-2.5 text-right">数量</th>
                        <th className="px-3 py-2.5 text-right">入场均价</th>
                        <th className="px-3 py-2.5 text-right">最新现价</th>
                        <th className="px-3 py-2.5 text-right">未实现盈亏</th>
                        <th className="px-3 py-2.5 text-right">止损 / 止盈</th>
                        <th className="px-4 py-2.5 text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {livePositions.map((p) => {
                        const armed = armedPosId === p.id;
                        const side = formatSideCn(p.side);
                        const priceKnown = p.current_price_known !== false;
                        const upnl = p.unrealized_pnl_known === false ? null : p.unrealized_pnl;
                        const upnlPct = p.unrealized_pnl_pct_known === false ? null : p.unrealized_pnl_pct;
                        const upnlTone = signedTone(upnl);
                        return (
                          <tr
                            key={p.id}
                            className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                          >
                            <td className="px-4 py-3 font-mono font-semibold text-text">
                              <div className="flex items-center gap-2">
                                <SymbolIcon symbol={p.symbol} size="sm" />
                                <span>{p.symbol}</span>
                              </div>
                            </td>
                            <td className="px-3 py-3">
                              <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", side.tone)}>
                                {side.label}
                              </span>
                            </td>
                            <td className="tnum px-3 py-3 text-right font-mono text-text">{p.quantity}</td>
                            <td className="tnum px-3 py-3 text-right font-mono text-text-2">
                              {formatPrice(p.avg_entry_price, p.symbol)}
                            </td>
                            <td
                              className="tnum px-3 py-3 text-right font-mono text-text"
                              title={priceKnown ? undefined : "该持仓未返回最新价"}
                            >
                              {priceKnown ? formatPrice(p.current_price, p.symbol) : "—"}
                            </td>
                            <td
                              className={cn(
                                "tnum px-3 py-3 text-right font-mono font-semibold",
                                upnlTone === "bull" ? "text-bull" : upnlTone === "bear" ? "text-bear" : "text-text-2"
                              )}
                              title={upnl == null ? "该持仓未返回未实现盈亏" : undefined}
                            >
                              {formatSignedCurrency(upnl, "", 2)}
                              {upnl != null && upnlPct != null && (
                                <span className="ml-1 text-[11px] opacity-80">({fmt2(upnlPct)}%)</span>
                              )}
                            </td>
                            <td className="tnum px-3 py-3 text-right font-mono text-[12px] text-text-3">
                              {p.stop_loss ? formatPrice(p.stop_loss, p.symbol) : "—"} /{" "}
                              {p.take_profit ? formatPrice(p.take_profit, p.symbol) : "—"}
                            </td>
                            <td className="px-4 py-3 text-right">
                              {armed ? (
                                <div className="inline-flex items-center gap-1.5">
                                  <VoltButton
                                    size="sm"
                                    variant="danger"
                                    disabled={closePos.isPending}
                                    onClick={() => {
                                      setArmedPosId(null);
                                      closePos.mutate(p.id, {
                                        onSuccess: () => notify("平仓指令已提交", `${p.symbol} 已发送市价平仓`, "amber"),
                                        onError: (e) =>
                                          notify("平仓失败", e instanceof Error ? e.message : "请重试", "bear"),
                                      });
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
                                <VoltButton size="sm" variant="secondary" onClick={() => setArmedPosId(p.id)}>
                                  平仓
                                </VoltButton>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                      {brokerPositions.map((bp) => {
                        const upnl = numOrNull(bp.unrealized_pnl);
                        const upnlTone = signedTone(upnl);
                        const side = formatSideCn(bp.side);
                        return (
                          <tr
                            key={`bp-${bp.provider}-${bp.symbol}`}
                            className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                          >
                            <td className="px-4 py-3 font-mono font-semibold text-text">
                              <div className="flex items-center gap-2">
                                <SymbolIcon symbol={bp.symbol} size="sm" />
                                <span>{bp.symbol}</span>
                                <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] font-medium text-text-3">
                                  {bp.provider.toUpperCase()}
                                </span>
                              </div>
                            </td>
                            <td className="px-3 py-3">
                              <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", side.tone)}>
                                {side.label}
                              </span>
                            </td>
                            <td className="tnum px-3 py-3 text-right font-mono text-text">{bp.qty}</td>
                            <td className="tnum px-3 py-3 text-right font-mono text-text-2">
                              {formatPrice(bp.avg_entry_price, bp.symbol)}
                            </td>
                            <td
                              className="tnum px-3 py-3 text-right font-mono text-text"
                              title={bp.current_price == null ? "该券商未返回最新价" : undefined}
                            >
                              {formatPrice(bp.current_price, bp.symbol)}
                            </td>
                            <td
                              className={cn(
                                "tnum px-3 py-3 text-right font-mono font-semibold",
                                upnlTone === "bull" ? "text-bull" : upnlTone === "bear" ? "text-bear" : "text-text-2"
                              )}
                              title={upnl == null ? "该券商未返回未实现盈亏" : undefined}
                            >
                              {formatSignedCurrency(upnl, "", 2)}
                            </td>
                            <td className="tnum px-3 py-3 text-right font-mono text-[12px] text-text-3">—</td>
                            <td className="px-4 py-3 text-right font-mono text-[11px] text-text-3">直连券商</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )
            ) : deskTab === "orders" ? (
              /* TAB 2: OPEN / PENDING ORDERS & CONDITIONAL TRIGGERS */
              activeOrdersCount === 0 ? (
                <EmptyState
                  compact
                  icon={liveFeedUnprovisioned ? <Lock /> : liveFeedUnknown ? <AlertTriangle /> : <Clock />}
                  title={
                    isPaperMode
                      ? "当前无模拟限价挂单或条件触发单"
                      : liveFeedUnprovisioned
                      ? "执行容器委托无法读取"
                      : liveFeedUnknown
                      ? "委托读取失败，无法确认是否有挂单"
                      : "当前无未成交委托"
                  }
                  description={
                    isPaperMode
                      ? "在右侧「快速下单」选择「限价挂单」并输入低于现价(做多)或高于现价(做空)的价格，挂单会留在此处等待触发并支持随时撤单。"
                      : liveFeedUnprovisioned
                      ? "当前账号无权读取执行容器委托（403），此处空白不代表没有挂单；直连券商 / 交易所当前无挂单。"
                      : liveFeedUnknown
                      ? "执行通道没有返回委托数据，请检查连接后重试；此处空白不代表没有挂单。"
                      : "直连交易所或券商的未成交限价挂单会统一列在此处，支持一键撤单。"
                  }
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[13px]">
                    <thead>
                      <tr className="border-b border-border bg-surface/35 text-left text-[11px] font-medium text-text-3">
                        <th className="px-4 py-2.5">标的 / 通道</th>
                        <th className="px-3 py-2.5">方向</th>
                        <th className="px-3 py-2.5">类型</th>
                        <th className="px-3 py-2.5 text-right">规模 / 数量</th>
                        <th className="px-3 py-2.5 text-right">委托 / 触发价</th>
                        <th className="px-3 py-2.5">状态</th>
                        <th className="px-3 py-2.5">时间</th>
                        <th className="px-4 py-2.5 text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {/* Paper Pending Limit Orders (Real Cancellable Resting Orders) */}
                      {isPaperMode &&
                        pendingPaperOrders.map((po) => {
                          const side = formatSideCn(po.side);
                          const refPx = po.current_price || po.entry_price;
                          const distPct = refPx > 0 ? ((po.entry_price - refPx) / refPx) * 100 : 0;
                          return (
                            <tr
                              key={po.id}
                              className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                            >
                              <td className="px-4 py-3 font-mono font-semibold text-text">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={po.symbol} size="sm" />
                                  <span>{po.symbol}</span>
                                  <span className="rounded bg-warn/15 px-1.5 py-0.5 text-[10px] font-semibold text-warn">
                                    模拟限价单
                                  </span>
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", side.tone)}>
                                  {side.label}
                                </span>
                              </td>
                              <td className="px-3 py-3 text-[12px] text-text-2">限价挂单</td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                ${(po.size_usdt ?? 0).toLocaleString("zh-CN", { maximumFractionDigits: 0 })}
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                {formatPrice(po.entry_price, po.symbol)}
                                {Math.abs(distPct) > 0.01 && (
                                  <span className="ml-1 text-[10.5px] text-text-3">
                                    ({formatSignedPct(distPct, 1)})
                                  </span>
                                )}
                              </td>
                              <td className="px-3 py-3">
                                <span className="rounded-full bg-warn/15 px-2.5 py-0.5 text-[11px] font-semibold text-warn">
                                  挂单等待成交
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 font-mono text-[11.5px] text-text-3">
                                {po.opened_at ? new Date(po.opened_at).toLocaleString("zh-CN", { hour12: false }) : "—"}
                              </td>
                              <td className="px-4 py-3 text-right">
                                {armedPaperOrderId === `paper-${po.id}` ? (
                                  <div className="inline-flex items-center gap-1.5">
                                    <VoltButton
                                      size="sm"
                                      variant="danger"
                                      disabled={cancelBrokerOrder.isPending}
                                      onClick={() => {
                                        setArmedPaperOrderId(null);
                                        cancelBrokerOrder.mutate(
                                          { provider_name: "paper", order_id: `paper-${po.id}`, symbol: po.symbol },
                                          {
                                            onSuccess: () =>
                                              notify("模拟限价挂单已撤销", `${po.symbol} 冻结资金已释放`, "amber"),
                                            onError: (e) =>
                                              notify("撤单失败", e instanceof Error ? e.message : "请重试", "bear"),
                                          }
                                        );
                                      }}
                                    >
                                      确认撤单
                                    </VoltButton>
                                    <button
                                      type="button"
                                      onClick={() => setArmedPaperOrderId(null)}
                                      className="text-[11.5px] text-text-3 hover:text-text"
                                    >
                                      取消
                                    </button>
                                  </div>
                                ) : (
                                  <VoltButton
                                    size="sm"
                                    variant="secondary"
                                    onClick={() => setArmedPaperOrderId(`paper-${po.id}`)}
                                  >
                                    撤单
                                  </VoltButton>
                                )}
                              </td>
                            </tr>
                          );
                        })}

                      {/* Paper Active SL/TP Conditional Triggers */}
                      {isPaperMode &&
                        paperTriggerOrders.map((po) => {
                          const isTp = po.kind === "take_profit";
                          const distPct =
                            po.currentPrice > 0 ? ((po.triggerPrice - po.currentPrice) / po.currentPrice) * 100 : 0;
                          return (
                            <tr
                              key={po.id}
                              className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                            >
                              <td className="px-4 py-3 font-mono font-semibold text-text">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={po.symbol} size="sm" />
                                  <span>{po.symbol}</span>
                                  <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[10px] font-semibold text-accent-text">
                                    持仓条件单
                                  </span>
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <span
                                  className={cn(
                                    "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                                    isTp ? "bg-bull-soft text-bull" : "bg-bear-soft text-bear"
                                  )}
                                >
                                  {isTp ? "止盈平仓" : "止损保护"}
                                </span>
                              </td>
                              <td className="px-3 py-3 text-[12px] text-text-2">{isTp ? "条件止盈" : "条件止损"}</td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text-2">
                                ${(po.sizeUsdt ?? 0).toLocaleString("zh-CN", { maximumFractionDigits: 0 })}
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                {formatPrice(po.triggerPrice, po.symbol)}
                                <span
                                  className={cn("ml-1 text-[10.5px]", po.stale ? "text-warn" : "text-text-3")}
                                  title={po.stale ? "距离基于未刷新的现价，仅供参考" : undefined}
                                >
                                  ({formatSignedPct(distPct, 1)})
                                </span>
                              </td>
                              <td className="px-3 py-3">
                                <span className="rounded-full bg-accent-soft px-2.5 py-0.5 text-[11px] font-semibold text-accent-text">
                                  盯盘保护中
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 font-mono text-[11.5px] text-text-3">
                                {po.openedAt ? new Date(po.openedAt).toLocaleString("zh-CN", { hour12: false }) : "—"}
                              </td>
                              <td className="px-4 py-3 text-right">
                                <button
                                  type="button"
                                  onClick={() => handleSelectDeskTab("positions")}
                                  className="font-mono text-[11.5px] text-accent-text hover:underline"
                                >
                                  查看持仓
                                </button>
                              </td>
                            </tr>
                          );
                        })}

                      {/* Live / Broker Open Orders */}
                      {!isPaperMode &&
                        liveOrders.map((o) => {
                          const armed = armedOrderId === o.id;
                          const side = formatSideCn(o.side);
                          return (
                            <tr
                              key={o.id}
                              className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                            >
                              <td className="px-4 py-3 font-mono font-semibold text-text">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={o.symbol} size="sm" />
                                  <span>{o.symbol}</span>
                                  <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] font-medium text-text-3">
                                    实盘引擎
                                  </span>
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", side.tone)}>
                                  {side.label}
                                </span>
                              </td>
                              <td className="px-3 py-3 text-[12px] text-text-2">{formatOrderTypeCn(o.type)}</td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">{o.quantity}</td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                {o.price ? formatPrice(o.price, o.symbol) : "市价"}
                              </td>
                              <td className="px-3 py-3">
                                <span className="rounded-full bg-warn/12 px-2.5 py-0.5 text-[11px] font-semibold text-warn">
                                  {formatOrderStatusCn(o.status)}
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 font-mono text-[11.5px] text-text-3">
                                {o.created_at ? new Date(o.created_at).toLocaleString("zh-CN", { hour12: false }) : "—"}
                              </td>
                              <td className="px-4 py-3 text-right">
                                {armed ? (
                                  <div className="inline-flex items-center gap-1.5">
                                    <VoltButton
                                      size="sm"
                                      variant="danger"
                                      disabled={cancelOrder.isPending}
                                      onClick={() => {
                                        setArmedOrderId(null);
                                        cancelOrder.mutate(o.id, {
                                          onSuccess: (res) => {
                                            if (res?.status === "failed") {
                                              notify("撤单失败", `${o.symbol} 通道返回撤单失败`, "bear");
                                              return;
                                            }
                                            notify("撤单已提交", `${o.symbol} 委托已撤回`, "amber");
                                          },
                                          onError: (e) =>
                                            notify("撤单失败", e instanceof Error ? e.message : "请重试", "bear"),
                                        });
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
                                  <VoltButton size="sm" variant="secondary" onClick={() => setArmedOrderId(o.id)}>
                                    撤单
                                  </VoltButton>
                                )}
                              </td>
                            </tr>
                          );
                        })}

                      {!isPaperMode &&
                        brokerOrders.map((ord) => {
                          const side = formatSideCn(ord.side);
                          const canCancel = [
                            "new",
                            "accepted",
                            "submitted",
                            "open",
                            "live",
                            "pending_new",
                            "partially_filled",
                          ].includes(ord.status.toLowerCase());
                          return (
                            <tr
                              key={`bo-${ord.provider}-${ord.order_id}`}
                              className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                            >
                              <td className="px-4 py-3 font-mono font-semibold text-text">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={ord.symbol} size="sm" />
                                  <span>{ord.symbol}</span>
                                  <span className="rounded bg-warn/15 px-1.5 py-0.5 text-[10px] font-medium text-warn">
                                    {ord.provider.toUpperCase()}
                                  </span>
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", side.tone)}>
                                  {side.label}
                                </span>
                              </td>
                              <td className="px-3 py-3 text-[12px] text-text-2">{formatOrderTypeCn(ord.order_type)}</td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                {ord.filled_qty}/{ord.qty}
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                {ord.limit_price ? formatPrice(ord.limit_price, ord.symbol) : "市价"}
                              </td>
                              <td className="px-3 py-3">
                                <span className="rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-semibold text-text-2">
                                  {formatOrderStatusCn(ord.status)}
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 font-mono text-[11.5px] text-text-3">
                                {ord.submitted_at
                                  ? new Date(ord.submitted_at).toLocaleString("zh-CN", { hour12: false })
                                  : "—"}
                              </td>
                              <td className="px-4 py-3 text-right">
                                {canCancel ? (
                                  armedBrokerOrderId === `${ord.provider}:${ord.order_id}` ? (
                                    <div className="inline-flex items-center gap-1.5">
                                      <VoltButton
                                        size="sm"
                                        variant="danger"
                                        disabled={cancelBrokerOrder.isPending}
                                        onClick={() => {
                                          setArmedBrokerOrderId(null);
                                          cancelBrokerOrder.mutate(
                                            { provider_name: ord.provider, order_id: ord.order_id, symbol: ord.symbol },
                                            {
                                              onSuccess: () =>
                                                notify("委托已撤销", `${ord.symbol} #${ord.order_id}`, "amber"),
                                              onError: (e) =>
                                                notify("撤单失败", e instanceof Error ? e.message : "请重试", "bear"),
                                            }
                                          );
                                        }}
                                      >
                                        确认撤单
                                      </VoltButton>
                                      <button
                                        type="button"
                                        onClick={() => setArmedBrokerOrderId(null)}
                                        className="text-[11.5px] text-text-3 hover:text-text"
                                      >
                                        取消
                                      </button>
                                    </div>
                                  ) : (
                                    <VoltButton
                                      size="sm"
                                      variant="secondary"
                                      onClick={() => setArmedBrokerOrderId(`${ord.provider}:${ord.order_id}`)}
                                    >
                                      撤单
                                    </VoltButton>
                                  )
                                ) : (
                                  <span className="text-[11px] text-text-3">—</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                    </tbody>
                  </table>
                </div>
              )
            ) : deskTab === "history" ? (
              /* TAB 3: FILL, SETTLEMENT & CANCELLED HISTORY */
              <div className="space-y-3 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 text-[12px]">
                    {(
                      [
                        { id: "all", label: `全部记录 (${totalHistoryCount})` },
                        { id: "closed", label: `已平仓结算 (${closedPaperTrades.length})` },
                        { id: "cancelled", label: `已撤单 (${cancelledPaperOrders.length})` },
                      ] as const
                    ).map((f) => (
                      <button
                        key={f.id}
                        type="button"
                        onClick={() => setHistoryFilter(f.id)}
                        className={cn(
                          "rounded-md px-3 py-1 font-medium transition",
                          historyFilter === f.id ? "bg-card text-text shadow-sm" : "text-text-3 hover:text-text"
                        )}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={() => onJumpTab?.("review")}
                    className="font-mono text-[11.5px] text-accent-text hover:underline"
                  >
                    前往绩效与复盘（净值曲线 / 日历热力图） →
                  </button>
                </div>

                {historyPaperRows.length === 0 ? (
                  <EmptyState
                    compact
                    icon={<History />}
                    title="暂无成交结算或撤单记录"
                    description="手动平仓结算、触发止盈/止损平仓，或撤销限价挂单后，完整历史明细会沉淀在此处。"
                  />
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-border">
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border bg-surface/40 text-left text-[11px] font-medium text-text-3">
                          <th className="px-4 py-2.5">标的</th>
                          <th className="px-3 py-2.5">方向</th>
                          <th className="px-3 py-2.5 text-right">委托 / 入场价</th>
                          <th className="px-3 py-2.5 text-right">成交平仓价</th>
                          <th className="px-3 py-2.5 text-right">已实现盈亏</th>
                          <th className="px-3 py-2.5">状态 / 原因</th>
                          <th className="px-3 py-2.5 text-right">完成时间</th>
                          <th className="px-4 py-2.5 text-right">复盘</th>
                        </tr>
                      </thead>
                      <tbody>
                        {historyPaperRows.map((p) => {
                          const side = formatSideCn(p.side);
                          const isCancelled = p.status === "cancelled";
                          const pnlPos = (p.pnl_usdt ?? 0) >= 0;
                          return (
                            <tr key={p.id} className="border-b border-border/50 last:border-0 hover:bg-surface/55">
                              <td className="px-4 py-3 font-mono font-semibold text-text">
                                <div className="flex items-center gap-2">
                                  <SymbolIcon symbol={p.symbol} size="sm" />
                                  <span>{p.symbol}</span>
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold", side.tone)}>
                                  {side.label}
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text-2">
                                {formatPrice(p.entry_price, p.symbol)}
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">
                                {isCancelled ? "—" : formatPrice(p.exit_price ?? p.current_price, p.symbol)}
                              </td>
                              <td
                                className={cn(
                                  "tnum px-3 py-3 text-right font-mono font-semibold",
                                  isCancelled ? "text-text-3" : pnlPos ? "text-bull" : "text-bear"
                                )}
                              >
                                {isCancelled ? (
                                  "—"
                                ) : (
                                  <>
                                    {formatSignedCurrency(p.pnl_usdt ?? 0)}
                                    <span className="ml-1 text-[11px] opacity-80">
                                      ({formatSignedPct(p.pnl_pct ?? 0)})
                                    </span>
                                  </>
                                )}
                              </td>
                              <td className="px-3 py-3 text-[12px] text-text-2">
                                {isCancelled ? (
                                  <span className="rounded-full bg-surface-2 px-2 py-0.5 text-[11px] text-text-3">
                                    已撤单
                                  </span>
                                ) : (
                                  formatExitReasonCn(p.exit_reason ?? "manual_close")
                                )}
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-[11.5px] text-text-3">
                                {p.closed_at ? new Date(p.closed_at).toLocaleString("zh-CN", { hour12: false }) : "—"}
                              </td>
                              <td className="px-4 py-3 text-right">
                                {isCancelled ? (
                                  <span className="text-[11px] text-text-3">—</span>
                                ) : (
                                  <VoltButton
                                    size="sm"
                                    variant="secondary"
                                    onClick={() =>
                                      setReviewingTrade({
                                        trade_ref: `paper:${p.id}`,
                                        account_mode: "paper",
                                        symbol: p.symbol,
                                        side: p.side,
                                        entry_price: p.entry_price,
                                        exit_price: p.exit_price ?? p.current_price,
                                        pnl_usd: p.pnl_usdt ?? 0,
                                        pnl_pct: p.pnl_pct ?? 0,
                                      })
                                    }
                                  >
                                    记复盘
                                  </VoltButton>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ) : (
              /* TAB 4: MANAGED STRATEGY DEPLOYMENTS + LEGACY SESSIONS */
              <div className="space-y-5 p-4">
                <ManagedDeploymentsPanel />
                <CrossMarketNautilusHub />

                {sessions.length > 0 && (
                  <div className="space-y-2 border-t border-border pt-4">
                    <div className="font-mono text-[11.5px] font-semibold text-text-2">
                      引擎运行会话 ({sessions.length})
                    </div>
                    <div className="overflow-x-auto rounded-xl border border-border">
                      <table className="w-full text-[13px]">
                        <thead>
                          <tr className="border-b border-border bg-surface/35 text-left text-[11px] font-medium text-text-3">
                            <th className="px-4 py-2.5">策略名称</th>
                            <th className="px-3 py-2.5">模式</th>
                            <th className="px-3 py-2.5">标的</th>
                            <th className="px-3 py-2.5">状态</th>
                            <th className="px-3 py-2.5 text-right">持仓</th>
                            <th className="px-3 py-2.5 text-right">挂单</th>
                            <th className="px-4 py-2.5 text-right">最近心跳</th>
                          </tr>
                        </thead>
                        <tbody>
                          {sessions.map((s) => (
                            <tr
                              key={s.run_id}
                              className="border-b border-border/50 transition-colors last:border-0 hover:bg-surface/60"
                            >
                              <td className="px-4 py-3 font-semibold text-text">
                                {s.strategy_name || s.run_id.slice(0, 8)}
                              </td>
                              <td className="px-3 py-3">
                                <span className="rounded-md bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent-text">
                                  {formatRunModeCn(s.mode)}
                                </span>
                              </td>
                              <td className="px-3 py-3 font-mono text-text-2">{s.symbol}</td>
                              <td className="px-3 py-3">
                                <span
                                  className={cn(
                                    "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                                    s.status === "running" ? "bg-bull-soft text-bull" : "bg-surface text-text-3"
                                  )}
                                >
                                  {formatStatusCn(s.status)}
                                </span>
                              </td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">{s.open_positions}</td>
                              <td className="tnum px-3 py-3 text-right font-mono text-text">{s.pending_orders}</td>
                              <td className="tnum px-4 py-3 text-right font-mono text-[11.5px] text-text-3">
                                {s.last_heartbeat
                                  ? new Date(s.last_heartbeat).toLocaleTimeString("zh-CN", { hour12: false })
                                  : "—"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            )}
          </VoltCard>
        </FadeIn>

        {/* RIGHT 1/3 RAIL: Quick Order Ticket + Risk Governance + Multi-Market Routing */}
        <FadeIn index={2} className="xl:self-stretch">
          {/* Height budget: 30px ticker tape + 52px status bar + 16px sticky gap + 16px bottom gap.
              Any taller and the pinned submit bar of the ticket lands below the window edge. */}
          <div className="space-y-4 xl:sticky xl:top-[68px] xl:max-h-[calc(100vh-114px)] xl:overflow-y-auto">
            {/* 1. Unified Quick Order Ticket (Market/Limit + Collapsible R-Multiple Sizer) */}
            <QuickOrderTicketCard
              ticksBySymbol={ticksBySymbol}
              pickedLevel={pickedLevel}
              onOrderPlaced={(status) => handleSelectDeskTab(status === "pending" ? "orders" : "positions")}
            />

            {/* 2. Compact Readiness & Firewall Summary */}
            <VoltCard className="p-3.5">
              <div className="grid grid-cols-2 gap-2.5">
                <button
                  type="button"
                  onClick={() => onJumpTab?.("readiness")}
                  className="rounded-xl border border-border bg-surface/60 p-3 text-left transition-colors hover:border-accent/45 hover:bg-surface"
                >
                  <div className="flex items-center justify-between text-[11px] font-medium text-text-3">
                    <span>实盘准入门禁</span>
                    <ShieldCheck className="size-3.5 text-accent-text" />
                  </div>
                  <div className="tnum mt-1 font-display text-[18px] font-bold text-text">
                    {readinessKnown ? (
                      <>
                        {passedChecks}
                        <span className="text-[11.5px] font-medium text-text-3"> / {totalChecks}</span>
                      </>
                    ) : (
                      "—"
                    )}
                  </div>
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-card">
                    <div
                      className="h-full rounded-full bg-accent transition-[width] duration-300"
                      style={{
                        width: `${readinessKnown ? Math.min(100, Math.round((passedChecks / totalChecks) * 100)) : 0}%`,
                      }}
                    />
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => onJumpTab?.("risk")}
                  className="rounded-xl border border-border bg-surface/60 p-3 text-left transition-colors hover:border-accent/45 hover:bg-surface"
                >
                  <div className="flex items-center justify-between text-[11px] font-medium text-text-3">
                    <span>风控防火墙</span>
                    <Shield className="size-3.5 text-accent-text" />
                  </div>
                  <div
                    className={cn(
                      "mt-1 font-display text-[16px] font-bold",
                      riskOverview == null || riskOverview.emergency_locked == null
                        ? "text-text-3"
                        : riskOverview.emergency_locked
                          ? "text-bear"
                          : riskOverview.state === "normal"
                            ? "text-bull"
                            : riskOverview.state === "unknown"
                              ? "text-text-3"
                              : "text-warn"
                    )}
                  >
                    {riskOverview == null || riskOverview.emergency_locked == null
                      ? "待确认"
                      : riskOverview.emergency_locked
                        ? "紧急锁定"
                        : riskOverview.state === "normal"
                          ? "运行正常"
                          : riskOverview.state === "unknown"
                            ? "防线未校验"
                            : "已限流"}
                  </div>
                  <div className="mt-1 font-mono text-[10.5px] text-text-3">
                    活跃锁 {riskOverview ? riskOverview.active_locks.length : "—"} · 守卫{" "}
                    {riskOverview ? riskOverview.guards.length : "—"}
                  </div>
                </button>
              </div>
            </VoltCard>

            {/* 3. Multi-Market Auto vs Signal-Push Routing Card */}
            <VoltCard className="overflow-hidden">
              <div className="flex items-center justify-between gap-2 border-b border-border bg-surface/40 px-4 py-3">
                <div className="flex items-center gap-2">
                  <Building2 className="size-4 text-accent-text" />
                  <span className="text-[13px] font-semibold text-text">多市场自动路由与推送</span>
                </div>
                <VoltButton
                  size="sm"
                  variant="secondary"
                  onClick={() => navigate("/settings?tab=connections&group=trade")}
                >
                  配置通道
                </VoltButton>
              </div>

              <div className="space-y-3 p-4">
                <div className="grid grid-cols-2 gap-2">
                  {(
                    brokerStatus?.market_capabilities ?? [
                      {
                        market_id: "crypto",
                        label: "加密货币",
                        auto_trade_supported: true,
                        has_auto_broker: false,
                        active_mode: "signal_push",
                        mode_label: "可开通自动交易 · 当前推送",
                        summary: "个人支持 Binance / OKX / Bybit API 全自动交易",
                      },
                      {
                        market_id: "us_stock",
                        label: "美股",
                        auto_trade_supported: true,
                        has_auto_broker: Boolean(brokerStatus?.market_routes?.us_stock),
                        active_mode: brokerStatus?.market_routes?.us_stock ? "auto_broker" : "signal_push",
                        mode_label: brokerStatus?.market_routes?.us_stock ? "已接自动通道" : "支持 Alpaca 自动 / 推送",
                        summary: "个人支持 Alpaca 免费模拟/实盘 API 自动量化",
                      },
                      {
                        market_id: "hk_stock",
                        label: "港股",
                        auto_trade_supported: true,
                        has_auto_broker: Boolean(brokerStatus?.market_routes?.hk_stock),
                        active_mode: brokerStatus?.market_routes?.hk_stock ? "auto_broker" : "signal_push",
                        mode_label: brokerStatus?.market_routes?.hk_stock ? "已接自动通道" : "需富途 OpenD / 推送",
                        summary: "需富途 OpenAPI，未绑定时自动推送挂单指令",
                      },
                      {
                        market_id: "a_share",
                        label: "A 股",
                        auto_trade_supported: false,
                        has_auto_broker: false,
                        active_mode: "signal_push",
                        mode_label: "仅信号 + 挂单推送",
                        summary: "A 股不支持普通个人云端直连实盘，自动推送挂单信息",
                      },
                    ]
                  ).map((cap) => {
                    const route = cap.auto_trade_supported
                      ? brokerStatus?.market_routes?.[cap.market_id]
                      : null;
                    const isAuto = cap.auto_trade_supported && (cap.has_auto_broker || Boolean(route));
                    const isPushOnly = !cap.auto_trade_supported;
                    return (
                      <div
                        key={cap.market_id}
                        title={cap.summary}
                        className={cn(
                          "rounded-lg border px-2.5 py-2",
                          isAuto
                            ? "border-bull/30 bg-bull-soft/40"
                            : isPushOnly
                            ? "border-accent/30 bg-accent-soft/35"
                            : "border-border bg-surface/60"
                        )}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-[11px] font-medium text-text-2">{cap.label}</span>
                          <span
                            className={cn(
                              "rounded px-1 py-0.5 font-mono text-[10px] font-semibold",
                              isAuto
                                ? "bg-bull-soft text-bull"
                                : isPushOnly
                                ? "bg-accent-soft text-accent-text"
                                : "bg-card text-text-3"
                            )}
                          >
                            {isAuto ? "自动" : isPushOnly ? "推送" : "可自动"}
                          </span>
                        </div>
                        <div
                          className={cn(
                            "mt-1 truncate font-mono text-[10.5px]",
                            isAuto ? "font-semibold text-bull" : isPushOnly ? "text-accent-text" : "text-text-3"
                          )}
                        >
                          {route
                            ? `${route.provider_name} (${formatRunModeCn(route.mode)})`
                            : isAuto
                            ? "API 已就绪"
                            : isPushOnly
                            ? "推送挂单指令"
                            : "未绑实盘 · 走推送"}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Signal & Manual Order Ticket Push Strip */}
                <div className="space-y-2 rounded-xl border border-accent/25 bg-surface/70 p-3">
                  <div className="flex items-center gap-1.5 text-[12px] font-semibold text-text">
                    <Bell className="size-3.5 shrink-0 text-accent-text" />
                    <span>A 股 / 未绑实盘 → 挂单推送</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-text-3">
                    {brokerStatus?.signal_push?.enabled
                      ? `${PUSH_MODE_LABELS[brokerStatus.signal_push.mode] ?? brokerStatus.signal_push.mode} · 每日 ${brokerStatus.signal_push.daily_time_utc8}`
                      : "当前已暂停外部挂单推送，仅记录站内消息。"}
                  </p>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {(brokerStatus?.notification_channels?.filter((c) => c.ready).length ?? 0) > 0 ? (
                      (
                        (brokerStatus?.signal_push?.channels?.length
                          ? brokerStatus.signal_push.channels
                          : brokerStatus?.notification_channels
                              ?.filter((c) => c.ready)
                              .map((c) => c.provider_name)) ?? []
                      ).map((ch) => (
                        <span
                          key={ch}
                          className="rounded-full border border-bull/30 bg-bull-soft px-2 py-0.5 font-mono text-[10.5px] font-medium text-bull"
                        >
                          {CHANNEL_LABELS[ch] ?? ch}
                        </span>
                      ))
                    ) : (
                      <button
                        type="button"
                        onClick={() => navigate("/settings?tab=connections&group=notify")}
                        className="inline-flex min-h-[24px] items-center rounded-full border border-warn/40 bg-warn/10 px-2.5 py-0.5 font-mono text-[10.5px] font-medium text-warn hover:bg-warn/20"
                      >
                        去绑定企微 / 钉钉 / Telegram →
                      </button>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-2 pt-0.5">
                    <VoltButton
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setPushDraft(
                          brokerStatus?.signal_push ?? {
                            enabled: true,
                            mode: "instant_and_daily",
                            daily_time_utc8: "09:15",
                            channels: [],
                            markets: ["a_share", "hk_stock", "us_stock", "crypto"],
                            only_when_no_auto_broker: true,
                            default_order_amount_cny: 10000,
                            default_order_amount_usd: 1000,
                            last_daily_sent_date: null,
                          }
                        );
                        setShowPushModal(true);
                      }}
                    >
                      通知设置
                    </VoltButton>
                    <VoltButton
                      size="sm"
                      variant="primary"
                      icon={<Send className="size-3" />}
                      disabled={sendDigest.isPending}
                      onClick={() =>
                        sendDigest.mutate(
                          { hours: 24 },
                          {
                            onSuccess: (res) =>
                              notify(
                                res.sent ? "今日挂单清单已推送" : "已生成站内挂单清单",
                                res.sent
                                  ? `共汇总 ${res.ticket_count} 条信号并送达外部通知渠道`
                                  : `共汇总 ${res.ticket_count} 条信号（已写入站内通知）`,
                                res.sent ? "bull" : "amber"
                              ),
                            onError: (e) =>
                              notify("推送失败", e instanceof Error ? e.message : "请重试", "bear"),
                          }
                        )
                      }
                    >
                      {sendDigest.isPending ? "发送中…" : "发今日挂单"}
                    </VoltButton>
                  </div>
                </div>

                {/* Direct Broker Accounts Snapshot (when connected) */}
                {(brokerOverview?.accounts?.length ?? 0) > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-medium text-text-3">直连交易所 / 券商账户</div>
                    {brokerOverview!.accounts.map((acc) => (
                      <div
                        key={`${acc.provider}-${acc.account_id}`}
                        className="flex items-center justify-between gap-2 rounded-lg border border-border bg-surface/50 px-3 py-2 font-mono text-[11.5px]"
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="font-semibold uppercase text-text">{acc.provider}</span>
                          <span
                            className={cn(
                              "rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase",
                              acc.mode === "live" ? "bg-bull-soft text-bull" : "bg-accent-soft text-accent-text"
                            )}
                          >
                            {acc.mode === "live" ? "LIVE" : "DEMO"}
                          </span>
                        </div>
                        <span className="tnum shrink-0 font-semibold text-text">
                          {acc.currency} {acc.equity.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                {(brokerOverview?.errors ?? []).map((er) => (
                  <div key={er.provider} className="rounded-lg bg-warn/10 px-3 py-2 text-[11.5px] text-warn">
                    {er.provider}：{er.error}
                  </div>
                ))}
              </div>
            </VoltCard>
          </div>
        </FadeIn>
      </div>

      {/* Paper Account Capital Adjust / Reset Modal */}
      {showResetModal && (
        <ObsidianModal
          open
          onClose={() => setShowResetModal(false)}
          tone="amber"
          maxWidth="max-w-[440px]"
          eyebrow="PAPER ACCOUNT · 模拟资金管理"
          title="调整或重置模拟账本本金"
          subtitle="自定义模拟初始资金规模，用于按真实个人资金量演练仓位管理与风险控制。"
          footer={
            <>
              <VoltButton size="sm" variant="secondary" onClick={() => setShowResetModal(false)}>
                取消
              </VoltButton>
              <VoltButton
                size="sm"
                variant={resetClearHistory ? "danger" : "primary"}
                loading={resetPaperMut.isPending}
                onClick={() => {
                  const amount = Number(resetCapitalDraft);
                  if (!Number.isFinite(amount) || amount < 100) {
                    notify("请输入有效本金", "模拟初始本金需 ≥ $100", "amber");
                    return;
                  }
                  resetPaperMut.mutate(
                    { starting_equity: amount, clear_positions: resetClearHistory },
                    {
                      onSuccess: (res) => {
                        setShowResetModal(false);
                        notify(
                          resetClearHistory ? "模拟账本已彻底重置" : "模拟初始本金已更新",
                          `当前总权益 $${fmt2(res.equity)}${
                            resetClearHistory ? `（已清空 ${res.cleared_count ?? 0} 条记录）` : ""
                          }`,
                          "bull"
                        );
                      },
                      onError: (e) => notify("操作失败", e instanceof Error ? e.message : "请重试", "bear"),
                    }
                  );
                }}
              >
                {resetClearHistory ? "确认清空并重置" : "保存本金设置"}
              </VoltButton>
            </>
          }
        >
          <div className="space-y-3.5 text-[12.5px]">
            <div>
              <label className="mb-1.5 block font-mono text-[11px] text-text-3">模拟初始本金 (USD)</label>
              <input
                type="number"
                min={100}
                step={1000}
                value={resetCapitalDraft}
                onChange={(e) => setResetCapitalDraft(e.target.value)}
                className="tnum h-9 w-full rounded-xl border border-border bg-surface px-3 font-mono text-[14px] font-bold text-text focus:border-accent"
              />
              <div className="mt-2 flex flex-wrap gap-1.5">
                {[1000, 10000, 50000, 100000, 500000].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setResetCapitalDraft(String(preset))}
                    className="rounded-lg border border-border bg-surface px-2.5 py-1 font-mono text-[11px] text-text-2 hover:border-accent/50 hover:text-text"
                  >
                    ${preset.toLocaleString()}
                  </button>
                ))}
              </div>
            </div>

            <label className="flex cursor-pointer items-start justify-between gap-3 rounded-xl border border-danger/30 bg-danger/5 px-3 py-2.5">
              <div className="min-w-0">
                <div className="text-[12px] font-semibold text-text">同时清空所有模拟持仓、挂单与成交历史</div>
                <div className="mt-0.5 text-[11px] text-text-3">
                  勾选后将删除当前租户的全部模拟记录，从 0 重新开始统计盈亏与胜率。
                </div>
              </div>
              <input
                type="checkbox"
                checked={resetClearHistory}
                onChange={(e) => setResetClearHistory(e.target.checked)}
                className="mt-1 size-4 shrink-0 accent-danger"
              />
            </label>
          </div>
        </ObsidianModal>
      )}

      {/* Signal & Manual Order Ticket Push Settings Modal */}
      {showPushModal && pushDraft && (
        <ObsidianModal
          open
          onClose={() => setShowPushModal(false)}
          tone="amber"
          maxWidth="max-w-[540px]"
          eyebrow="SIGNAL-TO-MANUAL · 信号与挂单指令推送"
          title="配置不支持自动下单市场的通知方式"
          subtitle="A 股（及未绑实盘的港/美/加密市场）出信号时，自动计算建议限价、整百股数与止损止盈并推送给您手动挂单。"
          footer={
            <>
              <VoltButton size="sm" variant="secondary" onClick={() => setShowPushModal(false)}>
                取消
              </VoltButton>
              <VoltButton
                size="sm"
                variant="primary"
                disabled={updateSignalPush.isPending}
                onClick={() =>
                  updateSignalPush.mutate(pushDraft, {
                    onSuccess: () => {
                      notify("推送设置已保存", "后续新信号与每日盘前挂单清单将按此规则发送", "bull");
                      setShowPushModal(false);
                    },
                    onError: (e) =>
                      notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
                  })
                }
              >
                {updateSignalPush.isPending ? "保存中…" : "保存推送规则"}
              </VoltButton>
            </>
          }
        >
          <div className="space-y-4 text-[12.5px]">
            <div>
              <div className="mb-1.5 font-mono text-[11px] text-text-3">1. 推送时机</div>
              <div className="grid grid-cols-2 gap-2">
                {(
                  [
                    { id: "instant_and_daily", label: "实时 + 每日定时汇总", desc: "出信号立刻推，每天盘前再汇总一次" },
                    { id: "instant", label: "每次出信号立即推送", desc: "适合盘中紧跟挂单" },
                    { id: "daily", label: "仅每日定时汇总", desc: "适合每天盘前统一挂单不打扰" },
                    { id: "off", label: "暂停外部推送", desc: "仅在站内信号中心查看" },
                  ] as const
                ).map((opt) => {
                  const active = pushDraft.mode === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() =>
                        setPushDraft((prev) =>
                          prev ? { ...prev, mode: opt.id, enabled: opt.id !== "off" } : prev
                        )
                      }
                      className={cn(
                        "rounded-xl border p-2.5 text-left transition",
                        active
                          ? "border-accent bg-accent-soft/60 text-text"
                          : "border-border bg-surface text-text-2 hover:border-border-hover"
                      )}
                    >
                      <div className="font-semibold">{opt.label}</div>
                      <div className="mt-0.5 text-[11px] text-text-3">{opt.desc}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <span className="font-mono text-[11px] text-text-3">2. 接收通知方式（留空默认发往所有已绑定渠道）</span>
                <button
                  type="button"
                  onClick={() => {
                    setShowPushModal(false);
                    navigate("/settings?tab=connections&group=notify");
                  }}
                  className="font-mono text-[11px] text-accent-text hover:underline"
                >
                  去绑定新通道 →
                </button>
              </div>
              {(brokerStatus?.notification_channels?.length ?? 0) === 0 ? (
                <div className="rounded-xl border border-warn/35 bg-warn/10 px-3 py-2.5 text-[11.5px] text-warn">
                  您尚未配置任何外部通知渠道（企业微信 / 钉钉 / Telegram / Webhook）。请先点击右上角「去绑定新通道」。
                </div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {brokerStatus!.notification_channels!.map((ch) => {
                    const selected = pushDraft.channels.includes(ch.provider_name);
                    return (
                      <button
                        key={ch.id}
                        type="button"
                        onClick={() =>
                          setPushDraft((prev) => {
                            if (!prev) return prev;
                            const exists = prev.channels.includes(ch.provider_name);
                            return {
                              ...prev,
                              channels: exists
                                ? prev.channels.filter((x) => x !== ch.provider_name)
                                : [...prev.channels, ch.provider_name],
                            };
                          })
                        }
                        className={cn(
                          "rounded-lg border px-3 py-1.5 font-mono text-[11.5px] transition",
                          selected
                            ? "border-accent bg-accent-soft font-semibold text-accent-text"
                            : "border-border bg-surface text-text-2 hover:text-text"
                        )}
                      >
                        {CHANNEL_LABELS[ch.provider_name] ?? ch.provider_name}
                        {!ch.ready && " (未填密钥)"}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <span className="mb-1.5 block font-mono text-[11px] text-text-3">3. 每日汇总时间（北京时间）</span>
                <input
                  type="time"
                  value={pushDraft.daily_time_utc8}
                  onChange={(e) =>
                    setPushDraft((prev) => (prev ? { ...prev, daily_time_utc8: e.target.value || "09:15" } : prev))
                  }
                  className="rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[12px] text-text focus:border-accent"
                />
              </div>

              <div>
                <span className="mb-1.5 block font-mono text-[11px] text-text-3">4. 推送覆盖市场</span>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    { id: "a_share", label: "A 股" },
                    { id: "hk_stock", label: "港股" },
                    { id: "us_stock", label: "美股" },
                    { id: "crypto", label: "Crypto" },
                  ].map((m) => {
                    const active = pushDraft.markets.includes(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() =>
                          setPushDraft((prev) => {
                            if (!prev) return prev;
                            const next = active
                              ? prev.markets.filter((x) => x !== m.id)
                              : [...prev.markets, m.id];
                            return { ...prev, markets: next.length ? next : ["a_share"] };
                          })
                        }
                        className={cn(
                          "rounded-lg border px-2.5 py-1 font-mono text-[11px] transition",
                          active
                            ? "border-accent bg-accent-soft font-semibold text-accent-text"
                            : "border-border bg-surface text-text-3 hover:text-text"
                        )}
                      >
                        {m.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </ObsidianModal>
      )}

      {/* Bulk Action Confirmation Modal */}
      {confirmBulk && (
        <ObsidianModal
          open
          onClose={() => setConfirmBulk(null)}
          tone="danger"
          maxWidth="max-w-[420px]"
          title={
            <span className="flex items-center gap-2">
              {confirmBulk === "force_close_all" ? (
                <AlertTriangle className="size-5 text-bear" />
              ) : (
                <XCircle className="size-5 text-warn" />
              )}
              {confirmBulk === "force_close_all" ? "确认全部强平？" : "确认撤销全部挂单？"}
            </span>
          }
          subtitle={
            confirmBulk === "force_close_all"
              ? `将向交易所发送 ${closablePositions.length} 笔持仓的市价强平指令，无法撤回。`
              : `将撤销当前全部 ${cancellableOrders.length} 笔未成交挂单。`
          }
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setConfirmBulk(null)}>
                取消
              </VoltButton>
              <VoltButton
                variant="danger"
                disabled={cancelAll.isPending || forceCloseAll.isPending}
                onClick={() => {
                  const action = confirmBulk;
                  setConfirmBulk(null);
                  if (action === "cancel_all") {
                    cancelAll.mutate(undefined, {
                      onSuccess: (res) => {
                        if (res?.status === "failed") {
                          notify("全撤失败", "通道返回批量撤单失败，请检查交易所连接", "bear");
                          return;
                        }
                        notify("已撤销全部挂单", `共撤回 ${res?.affected_count ?? 0} 笔委托`, "amber");
                      },
                      onError: (e) => notify("全撤失败", e instanceof Error ? e.message : "请重试", "bear"),
                    });
                  } else {
                    forceCloseAll.mutate(undefined, {
                      onSuccess: (res) => {
                        if (res?.status === "failed") {
                          notify("强平失败", "通道返回强平失败，请检查交易所连接", "bear");
                          return;
                        }
                        notify("全部强平已触发", `已送出 ${res?.affected_count ?? 0} 笔平仓指令`, "bear");
                      },
                      onError: (e) => notify("强平失败", e instanceof Error ? e.message : "请重试", "bear"),
                    });
                  }
                }}
              >
                {confirmBulk === "force_close_all" ? "确认全部强平" : "确认全部撤单"}
              </VoltButton>
            </>
          }
        >
          <p className="text-[13px] leading-relaxed text-text-2">
            请再次核对当前账户状态；执行结果将通过命令总线和对账系统实时回写。
          </p>
        </ObsidianModal>
      )}

      {/* In-Place Trade Review Modal */}
      {reviewingTrade && (
        <TradeReviewModal trade={reviewingTrade} onClose={() => setReviewingTrade(null)} />
      )}

      {/* Trade Trace Replay Drawer */}
      {traceOpen && (
        <ObsidianDrawer
          open
          onClose={() => setTraceOpen(false)}
          maxWidth="max-w-[820px]"
          eyebrow="TRADE TRACE REPLAY"
          title="决策与成交全链路回放"
          subtitle="K 线信号触发 → 风控门禁判定 → 订单簿与持仓执行还原"
        >
          <ChainReplay />
        </ObsidianDrawer>
      )}
    </div>
  );
}
