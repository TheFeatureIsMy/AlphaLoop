import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  Activity,
  ArrowUpRight,
  Cpu,
  Layers,
  Menu,
  Pause,
  Play,
  RefreshCw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import CountUp from "@/components/CountUp";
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
  useOrdersPositions,
  usePaperSignalPositions,
  useRiskOverview,
} from "@/lib/hooks";
import {
  useControlDeployment,
  useJournalOverview,
  usePaperBrokerAccount,
  useStrategyDeployments,
} from "@/lib/v3Hooks";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";

type DetailTab = "positions" | "orders" | "fills";

const TAB_SPRING = { type: "spring" as const, stiffness: 460, damping: 36 };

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

function TerminalEquityCurve({ points, isCyber }: { points: number[]; isCyber: boolean }) {
  const w = 640;
  const h = 132;
  const padY = 14;

  if (points.length < 2) {
    return (
      <div
        className={cn(
          "relative flex h-[132px] flex-col items-center justify-center overflow-hidden border border-border bg-surface/50 px-4 text-center",
          isCyber ? "rounded-[4px]" : "rounded-[10px]"
        )}
      >
        <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full opacity-25">
          {[32, 66, 100].map((y) => (
            <line key={y} x1="0" y1={y} x2={w} y2={y} stroke="var(--border-hover)" strokeDasharray="3 5" strokeWidth="1" />
          ))}
          <path d={`M 0,88 Q 160,84 320,76 T ${w},66`} fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeDasharray="4 4" />
        </svg>
        <span className="relative z-10 font-mono text-[11px] font-semibold tracking-wide text-text-2">
          AWAITING FIRST SETTLEMENT · 净值曲线就绪
        </span>
        <span className="relative z-10 mt-1 text-[11px] text-text-3">
          策略产生首笔成交或结算后自动绘制实时资金曲线
        </span>
      </div>
    );
  }

  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = Math.max(max - min, 1);
  const pts = points.map((v, idx) => {
    const x = (idx / (points.length - 1)) * w;
    const y = h - padY - ((v - min) / span) * (h - padY * 2);
    return { x, y };
  });
  const coords = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`);
  const last = pts[pts.length - 1];
  const rising = points[points.length - 1] >= points[0];
  const stroke = rising ? "var(--bull)" : "var(--bear)";
  const areaD = `M 0,${h} L ${coords.join(" L ")} L ${w},${h} Z`;
  const lineD = `M ${coords.join(" L ")}`;

  return (
    <div
      className={cn(
        "relative h-[132px] w-full overflow-hidden border border-border bg-surface/45",
        isCyber ? "rounded-[4px]" : "rounded-[10px]"
      )}
    >
      <div className="pointer-events-none absolute top-2 left-2.5 z-10 flex items-center gap-3 font-mono text-[10px] text-text-3">
        <span>H {formatUsd(max)}</span>
        <span>L {formatUsd(min)}</span>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="h-full w-full">
        <defs>
          <linearGradient id="voltCockpitEqFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={stroke} stopOpacity="0.24" />
            <stop offset="100%" stopColor={stroke} stopOpacity="0.0" />
          </linearGradient>
        </defs>
        {[34, 66, 98].map((y) => (
          <line key={y} x1="0" y1={y} x2={w} y2={y} stroke="var(--border)" strokeDasharray="3 5" strokeWidth="1" />
        ))}
        <path d={areaD} fill="url(#voltCockpitEqFill)" />
        <path d={lineD} fill="none" stroke={stroke} strokeWidth="2.2" vectorEffect="non-scaling-stroke" />
        <circle cx={last.x} cy={last.y} r="4.5" fill={stroke} />
        <circle cx={last.x} cy={last.y} r="10" fill={stroke} opacity="0.2" />
      </svg>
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

  const isPaper = accountMode === "paper";
  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";

  const { data: copilotState } = useCopilotState();
  const { data: paperAccount } = usePaperBrokerAccount();
  const { data: dashboard } = useDashboard();
  const { data: eqCurve } = useEquityCurve();
  const { data: journalOverview } = useJournalOverview(effectiveAccountMode);
  const { data: deploymentsResp, isLoading: depsLoading } = useStrategyDeployments();
  const { data: paperOpenResp } = usePaperSignalPositions("open");
  const { data: paperPendingResp } = usePaperSignalPositions("pending");
  const { data: paperClosedResp } = usePaperSignalPositions("closed");
  const { data: ordersPosResp } = useOrdersPositions();
  const { data: riskOverview } = useRiskOverview();

  const controlDeployment = useControlDeployment();
  const closePaper = useClosePaperSignal();
  const closeLivePosition = useClosePosition();
  const cancelLiveOrder = useCancelOrder();

  const deployments = deploymentsResp?.deployments ?? [];
  const activeDepCount = deployments.filter((d) => d.status === "active").length;
  const pendingApprovalCount = copilotState?.pending_actions.length ?? 0;

  const totalEquity = isPaper
    ? paperAccount?.equity ?? journalOverview?.summary.paper_equity_usd ?? 100000
    : dashboard?.account?.equity ?? journalOverview?.summary.broker_equity_usd ?? 0;

  const totalPnl = isPaper
    ? paperAccount?.total_pnl ?? journalOverview?.summary.total_realized_pnl_usd ?? 0
    : journalOverview?.summary.daily_pnl_usd ??
      ((dashboard?.account?.equity ?? 0) * (dashboard?.account?.today_pnl_pct ?? 0)) / 100;

  const realizedPnl =
    paperAccount?.realized_pnl ?? journalOverview?.summary.total_realized_pnl_usd ?? 0;

  const unrealizedPnl = isPaper
    ? paperAccount?.unrealized_pnl ?? 0
    : (ordersPosResp?.positions ?? []).reduce((acc, p) => acc + (p.unrealized_pnl ?? 0), 0);

  const winRate = isPaper
    ? paperAccount?.win_rate_pct ?? journalOverview?.summary.win_rate_pct ?? null
    : journalOverview?.summary.win_rate_pct ?? null;

  const maxDrawdown = journalOverview?.summary.drawdown_pct ?? 0;
  const maxDrawdownLimit = copilotState?.risk_summary.max_drawdown ?? 15;
  const ddMeterPct = Math.min(100, Math.max(4, (maxDrawdown / Math.max(maxDrawdownLimit, 1)) * 100));

  const newEntriesBlocked = Boolean(
    copilotState?.risk_summary.new_entries_blocked ||
      (riskOverview?.active_locks?.length ?? 0) > 0 ||
      riskOverview?.emergency_locked
  );

  const chartPoints = useMemo(() => {
    const jPoints = (journalOverview?.equity_curve ?? [])
      .map((p) => (isPaper ? p.paper_equity_usd : p.total_equity_usd))
      .filter((v) => Number.isFinite(v) && v > 0);
    if (jPoints.length >= 2) return jPoints;
    return (eqCurve ?? []).map((p) => p.value).filter((v) => Number.isFinite(v) && v > 0);
  }, [journalOverview, eqCurve, isPaper]);

  const openPositions = useMemo(() => {
    if (isPaper) {
      return (paperOpenResp?.positions ?? []).map((p) => ({
        id: p.id,
        signalId: p.signal_id,
        symbol: p.symbol,
        side: p.side.toUpperCase(),
        source: p.source_type || "paper",
        entryPrice: p.entry_price,
        currentPrice: p.current_price,
        sizeLabel: formatUsd(p.size_usdt),
        pnl: p.pnl_usdt,
        pnlPct: p.pnl_pct,
        sl: p.stop_loss,
        tp: p.take_profit,
        kind: "paper" as const,
      }));
    }
    return (ordersPosResp?.positions ?? []).map((p) => ({
      id: p.id,
      signalId: p.id,
      symbol: p.symbol,
      side: p.side.toUpperCase(),
      source: "live_broker",
      entryPrice: p.avg_entry_price,
      currentPrice: p.current_price,
      sizeLabel: `${p.quantity}`,
      pnl: p.unrealized_pnl,
      pnlPct: p.unrealized_pnl_pct,
      sl: p.stop_loss,
      tp: p.take_profit,
      kind: "live" as const,
    }));
  }, [isPaper, paperOpenResp, ordersPosResp]);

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

  const recentFills = useMemo(() => {
    const journalRows = (journalOverview?.trades ?? []).map((t) => ({
      id: t.trade_ref,
      symbol: t.symbol,
      side: t.side.toUpperCase(),
      source: t.source_type || t.account_mode,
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
      source: p.source_type || "paper",
      entryPrice: p.entry_price,
      exitPrice: p.exit_price,
      pnl: p.pnl_usdt,
      pnlPct: p.pnl_pct,
      reason: p.exit_reason || "closed",
      time: p.closed_at,
    }));
  }, [journalOverview, paperClosedResp]);

  const badgeRadius = isCyber ? "rounded-[2px]" : "rounded-[6px]";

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
              AI 驾驶舱 · 收益与持仓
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

            <Link
              to="/risk"
              className={cn(
                "hidden items-center gap-1.5 rounded-[8px] border px-2.5 py-1 font-mono text-[11px] font-semibold no-underline transition md:inline-flex",
                newEntriesBlocked
                  ? "border-bear/45 bg-bear-soft text-bear"
                  : "border-border bg-card text-text-2 hover:text-text"
              )}
            >
              {newEntriesBlocked ? <ShieldAlert className="size-3.5 text-bear" /> : <ShieldCheck className="size-3.5 text-bull" />}
              <span>{newEntriesBlocked ? "已禁止开新仓" : "护栏正常"}</span>
            </Link>

            <VoltButton size="sm" variant="secondary" icon={<Layers />} onClick={() => setAppMode("lite")}>
              切回 Lite
            </VoltButton>
          </div>
        </header>
      )}

      {/* Main Content Container */}
      <div className="mx-auto flex w-full max-w-[1360px] flex-1 flex-col gap-5 px-4 py-5 pb-24 lg:px-6">
        {/* ── 1. VOLT / CYBER PORTFOLIO TELEMETRY HERO ── */}
        <VoltCard voltBorder circuit spotlight className="p-5">
          <div className="grid items-center gap-5 lg:grid-cols-12">
            {/* Left: Primary Account Equity + Telemetry Strip */}
            <div className="flex flex-col justify-between gap-4 lg:col-span-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className={newEntriesBlocked ? "volt-led" : "volt-led-bull"} />
                  <span className="volt-eyebrow">
                    {isPaper ? "PORTFOLIO TELEMETRY · PAPER LEDGER" : "PORTFOLIO TELEMETRY · LIVE BROKER"}
                  </span>
                </div>
                <span
                  className={cn(
                    "border px-2 py-0.5 font-mono text-[10.5px] font-bold tnum",
                    badgeRadius,
                    totalPnl >= 0
                      ? "border-bull/35 bg-bull-soft text-bull"
                      : "border-bear/35 bg-bear-soft text-bear"
                  )}
                >
                  {isPaper ? "总盈亏" : "今日"} {formatSignedUsd(totalPnl)}
                </span>
              </div>

              <div className="flex flex-wrap items-baseline gap-2.5">
                <div className="font-display text-[34px] leading-none font-extrabold tracking-tight text-text tnum sm:text-[38px]">
                  <CountUp to={totalEquity} prefix="$" decimals={2} separator="," duration={0.65} />
                </div>
                <span className="font-mono text-[12px] font-semibold tracking-wider text-text-3">
                  USD
                </span>
              </div>

              {/* 3-Column Telemetry Sub-Strip */}
              <div className="grid grid-cols-3 gap-2.5">
                <div className={cn("border border-border bg-surface/70 px-3 py-2.5", isCyber ? "rounded-[4px]" : "rounded-[10px]")}>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-text-3">浮盈 / 已实现</div>
                  <div className={cn("mt-1 font-mono text-[13.5px] font-bold tnum", unrealizedPnl >= 0 ? "text-bull" : "text-bear")}>
                    {formatSignedUsd(unrealizedPnl)}
                  </div>
                  <div className="mt-0.5 font-mono text-[10px] text-text-3 tnum">
                    实结 {formatSignedUsd(realizedPnl)}
                  </div>
                </div>

                <div className={cn("border border-border bg-surface/70 px-3 py-2.5", isCyber ? "rounded-[4px]" : "rounded-[10px]")}>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-text-3">在跑策略 / 持仓</div>
                  <div className="mt-1 font-mono text-[13.5px] font-bold text-text tnum">
                    {activeDepCount} <span className="text-[11px] font-normal text-text-3">/ {deployments.length}</span>
                  </div>
                  <div className="mt-0.5 font-mono text-[10px] text-text-3 tnum">
                    {openPositions.length} 持仓 · {openOrders.length} 挂单
                  </div>
                </div>

                <div className={cn("border border-border bg-surface/70 px-3 py-2.5", isCyber ? "rounded-[4px]" : "rounded-[10px]")}>
                  <div className="flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-text-3">
                    <span>胜率 / 回撤</span>
                    <span className={maxDrawdown > 5 ? "text-bear" : "text-bull"}>
                      {maxDrawdown.toFixed(1)}%
                    </span>
                  </div>
                  <div className="mt-1 font-mono text-[13.5px] font-bold text-text tnum">
                    {winRate != null ? `${winRate.toFixed(1)}%` : "--"}
                  </div>
                  <div className="volt-bar mt-1.5">
                    <i className="volt-bar-fill" style={{ width: `${ddMeterPct}%` }} />
                  </div>
                </div>
              </div>
            </div>

            {/* Right: Live Equity Curve + Quick AI Trigger */}
            <div className="flex flex-col gap-2.5 lg:col-span-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <VoltCardTitle icon={<TrendingUp />}>实时净值曲线</VoltCardTitle>
                <div className="flex items-center gap-2">
                  <VoltButton
                    size="sm"
                    variant={pendingApprovalCount > 0 ? "accent" : "secondary"}
                    icon={<Sparkles />}
                    onClick={() => setCopilotOpen(true)}
                  >
                    {pendingApprovalCount > 0 ? `AI 待审批 (${pendingApprovalCount})` : "唤醒 AI 管家"}
                  </VoltButton>
                </div>
              </div>
              <TerminalEquityCurve points={chartPoints} isCyber={isCyber} />
            </div>
          </div>
        </VoltCard>

        {/* ── 2. RUNNING STRATEGIES MATRIX ── */}
        <VoltCard className="p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <VoltCardTitle icon={<Cpu />}>在跑策略实况</VoltCardTitle>
              <span className={cn("border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] font-semibold text-text-2 tnum", badgeRadius)}>
                ACTIVE {activeDepCount} / {deployments.length}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <VoltButton
                size="sm"
                variant="accent"
                icon={<Sparkles />}
                onClick={() =>
                  triggerCopilotPrompt("帮我生成一个 SOL 1h 趋势突破策略，止损 2.5%，并启动模拟盘")
                }
              >
                AI 一键新建并运行
              </VoltButton>
              <Link to="/factory" className="no-underline">
                <VoltButton size="sm" variant="secondary" icon={<SlidersHorizontal />}>
                  策略工坊
                </VoltButton>
              </Link>
            </div>
          </div>

          {depsLoading ? (
            <div className="py-10 text-center font-mono text-[12px] text-text-3">正在同步托管策略状态…</div>
          ) : deployments.length === 0 ? (
            <div className={cn("flex flex-col items-center justify-center gap-2.5 border border-dashed border-border bg-surface/35 py-10 text-center", isCyber ? "rounded-[4px]" : "rounded-[10px]")}>
              <div className="volt-eyebrow">NO ACTIVE DEPLOYMENTS</div>
              <p className="text-[13px] font-semibold text-text">当前还没有运行中的量化策略</p>
              <p className="max-w-md text-[12px] text-text-3">
                点击右下角 Q 版 AI 管家直接用自然语言生成并运行模拟盘策略，或前往策略工坊手动搭建与回测。
              </p>
              <div className="mt-1 flex items-center gap-2">
                <VoltButton size="sm" variant="accent" icon={<Sparkles />} onClick={() => setCopilotOpen(true)}>
                  让 AI 管家生成策略
                </VoltButton>
                <Link to="/factory" className="no-underline">
                  <VoltButton size="sm" variant="secondary">前往策略工坊</VoltButton>
                </Link>
              </div>
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {deployments.map((d) => {
                const running = d.status === "active";
                const primarySymbol = d.symbols[0] || "BTC/USDT";
                return (
                  <div
                    key={d.id}
                    className={cn(
                      "flex flex-col justify-between border p-3.5 transition-colors",
                      isCyber ? "rounded-[6px]" : "rounded-[12px]",
                      running
                        ? "border-bull/30 bg-surface/75 hover:border-bull/50"
                        : "border-border bg-surface/35 hover:border-border-hover"
                    )}
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2.5">
                          <SymbolIcon symbol={primarySymbol} size="md" />
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className={running ? "volt-led-bull" : "size-1.5 rounded-full bg-text-3"} />
                              <span className="truncate font-display text-[13.5px] font-bold text-text">
                                {d.name}
                              </span>
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                              <span className="text-text-2">{d.symbols.join(", ") || "--"}</span>
                              <span>·</span>
                              <span>{d.timeframe}</span>
                              <span
                                className={cn(
                                  "px-1.5 py-0.2 text-[9.5px] font-bold uppercase",
                                  badgeRadius,
                                  d.execution_mode === "live"
                                    ? "bg-bear-soft text-bear"
                                    : "bg-accent-soft text-accent-text"
                                )}
                              >
                                {d.execution_mode}
                              </span>
                            </div>
                          </div>
                        </div>

                        <div className="shrink-0 text-right font-mono">
                          <div
                            className={cn(
                              "text-[13.5px] font-extrabold tnum",
                              d.realized_pnl >= 0 ? "text-bull" : "text-bear"
                            )}
                          >
                            {formatSignedUsd(d.realized_pnl)}
                          </div>
                          <div className="text-[10px] text-text-3">{d.total_orders} 笔成交</div>
                        </div>
                      </div>

                      <div className={cn("mt-3 grid grid-cols-3 gap-2 border border-border/70 bg-card/70 px-2.5 py-1.5 font-mono text-[10.5px]", isCyber ? "rounded-[3px]" : "rounded-[8px]")}>
                        <div>
                          <span className="text-text-3">止损</span>
                          <div className="font-bold text-bear tnum">-{d.stop_loss_pct}%</div>
                        </div>
                        <div>
                          <span className="text-text-3">止盈</span>
                          <div className="font-bold text-bull tnum">+{d.take_profit_pct}%</div>
                        </div>
                        <div>
                          <span className="text-text-3">单笔风险</span>
                          <div className="font-bold text-text tnum">{d.risk_per_trade_pct}%</div>
                        </div>
                      </div>
                    </div>

                    <div className="mt-3 flex items-center justify-between gap-2 border-t border-border/60 pt-2.5">
                      <div className="flex items-center gap-1.5">
                        <VoltButton
                          size="sm"
                          variant={running ? "secondary" : "primary"}
                          icon={running ? <Pause /> : <Play />}
                          disabled={controlDeployment.isPending}
                          onClick={() =>
                            controlDeployment.mutate(
                              { id: d.id, action: running ? "pause" : "resume" },
                              {
                                onSuccess: () =>
                                  notify(
                                    running ? "策略已暂停" : "策略已启动",
                                    `${d.name} 状态已更新`,
                                    running ? "amber" : "bull"
                                  ),
                              }
                            )
                          }
                        >
                          {running ? "暂停" : "启动"}
                        </VoltButton>
                        <VoltButton
                          size="sm"
                          variant="ghost"
                          icon={<RefreshCw />}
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
                        >
                          扫描
                        </VoltButton>
                      </div>

                      <Link
                        to="/factory"
                        className="inline-flex items-center gap-0.5 font-mono text-[11px] font-semibold text-text-3 no-underline transition hover:text-accent-text"
                      >
                        <span>调参</span>
                        <ArrowUpRight className="size-3" />
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </VoltCard>

        {/* ── 3. UNIFIED LIVE TRADING LEDGER (POSITIONS / ORDERS / FILLS) ── */}
        <VoltCard className="p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className={cn("inline-flex border border-border bg-surface p-1 text-[12px]", isCyber ? "rounded-[4px]" : "rounded-[9px]")}>
              {(
                [
                  { id: "positions", label: "当前持仓", count: openPositions.length },
                  { id: "orders", label: "当前挂单", count: openOrders.length },
                  { id: "fills", label: "成交明细", count: recentFills.length },
                ] as const
              ).map((tab) => {
                const active = detailTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setDetailTab(tab.id)}
                    className={cn(
                      "relative inline-flex cursor-pointer items-center gap-1.5 px-3 py-1 font-display font-bold transition-colors",
                      isCyber ? "rounded-[2px]" : "rounded-[6px]",
                      active ? "text-on-nav-sel" : "text-text-2 hover:text-text"
                    )}
                  >
                    {active && (
                      <motion.span
                        layoutId="cockpit-ledger-tab"
                        transition={TAB_SPRING}
                        className={cn(
                          "absolute inset-0 -z-0 bg-nav-sel shadow-card",
                          isCyber ? "cyber-nav-active rounded-[2px]" : "volt-nav-active rounded-[6px]"
                        )}
                      />
                    )}
                    <span className="relative z-10">{tab.label}</span>
                    <span className="relative z-10 rounded bg-card/80 px-1.5 py-0.2 font-mono text-[10px] text-accent-text tnum">
                      {tab.count}
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-2 font-mono text-[11px] text-text-3">
              <Activity className="size-3.5 text-accent-text" />
              <span>{isPaper ? "UNIFIED PAPER LEDGER" : "LIVE BROKER SYNC"}</span>
              <Link to="/risk" className="ml-1 no-underline">
                <VoltButton size="sm" variant="secondary" icon={<Shield />}>
                  风控中心
                </VoltButton>
              </Link>
            </div>
          </div>

          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={detailTab}
              initial={reduce ? { opacity: 1 } : { opacity: 0, y: 5 }}
              animate={reduce ? { opacity: 1 } : { opacity: 1, y: 0 }}
              exit={reduce ? { opacity: 0 } : { opacity: 0, y: -4 }}
              transition={{ duration: 0.14, ease: [0.16, 1, 0.3, 1] }}
              className="overflow-x-auto"
            >
              {detailTab === "positions" && (
                openPositions.length === 0 ? (
                  <div className="py-10 text-center font-mono text-[12px] text-text-3">
                    当前无持仓 · 策略触发信号或手动下单后将在此实时显示浮盈与止损保护
                  </div>
                ) : (
                  <table className="w-full border-collapse text-left font-mono text-[12px]">
                    <thead>
                      <tr className="border-b border-border text-[10.5px] uppercase tracking-wider text-text-3">
                        <th className="py-2 pr-3 font-medium">标的</th>
                        <th className="py-2 pr-3 font-medium">方向 / 来源</th>
                        <th className="py-2 pr-3 text-right font-medium">均价 → 现价</th>
                        <th className="py-2 pr-3 text-right font-medium">仓位规模</th>
                        <th className="py-2 pr-3 text-right font-medium">止损 / 止盈</th>
                        <th className="py-2 pr-3 text-right font-medium">未实现盈亏</th>
                        <th className="py-2 text-right font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/50">
                      {openPositions.map((pos) => (
                        <tr key={pos.id} className="transition-colors hover:bg-surface/45">
                          <td className="py-2.5 pr-3">
                            <div className="flex items-center gap-2 font-bold text-text">
                              <SymbolIcon symbol={pos.symbol} size="sm" />
                              <span>{pos.symbol}</span>
                            </div>
                          </td>
                          <td className="py-2.5 pr-3">
                            <span
                              className={cn(
                                "mr-1.5 px-1.5 py-0.5 text-[10px] font-bold",
                                badgeRadius,
                                pos.side === "LONG" || pos.side === "BUY"
                                  ? "bg-bull-soft text-bull"
                                  : "bg-bear-soft text-bear"
                              )}
                            >
                              {pos.side}
                            </span>
                            <span className="text-[11px] text-text-3">{pos.source}</span>
                          </td>
                          <td className="py-2.5 pr-3 text-right tnum text-text-2">
                            {pos.entryPrice.toFixed(2)} →{" "}
                            <strong className="text-text">{pos.currentPrice.toFixed(2)}</strong>
                          </td>
                          <td className="py-2.5 pr-3 text-right tnum text-text-2">{pos.sizeLabel}</td>
                          <td className="py-2.5 pr-3 text-right tnum text-[11px] text-text-3">
                            {pos.sl ? pos.sl.toFixed(2) : "--"} / {pos.tp ? pos.tp.toFixed(2) : "--"}
                          </td>
                          <td
                            className={cn(
                              "py-2.5 pr-3 text-right font-bold tnum",
                              pos.pnl >= 0 ? "text-bull" : "text-bear"
                            )}
                          >
                            {formatSignedUsd(pos.pnl)}{" "}
                            <span className="text-[10.5px]">
                              ({pos.pnlPct >= 0 ? "+" : ""}
                              {pos.pnlPct.toFixed(2)}%)
                            </span>
                          </td>
                          <td className="py-2.5 text-right">
                            <VoltButton
                              size="sm"
                              variant="danger"
                              onClick={() => {
                                if (pos.kind === "paper") {
                                  closePaper.mutate(
                                    { signalId: pos.signalId, reason: "cockpit_manual_close" },
                                    { onSuccess: () => notify("已平仓", `${pos.symbol} 模拟持仓已结算`, "bull") }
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
                )
              )}

              {detailTab === "orders" && (
                openOrders.length === 0 ? (
                  <div className="py-10 text-center font-mono text-[12px] text-text-3">
                    当前无未成交挂单
                  </div>
                ) : (
                  <table className="w-full border-collapse text-left font-mono text-[12px]">
                    <thead>
                      <tr className="border-b border-border text-[10.5px] uppercase tracking-wider text-text-3">
                        <th className="py-2 pr-3 font-medium">标的</th>
                        <th className="py-2 pr-3 font-medium">方向 / 类型</th>
                        <th className="py-2 pr-3 text-right font-medium">委托价</th>
                        <th className="py-2 pr-3 text-right font-medium">数量 / 金额</th>
                        <th className="py-2 pr-3 font-medium">状态</th>
                        <th className="py-2 text-right font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/50">
                      {openOrders.map((o) => (
                        <tr key={o.id} className="transition-colors hover:bg-surface/45">
                          <td className="py-2.5 pr-3">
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
                          <td className="py-2.5 text-right">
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
                      ))}
                    </tbody>
                  </table>
                )
              )}

              {detailTab === "fills" && (
                recentFills.length === 0 ? (
                  <div className="py-10 text-center font-mono text-[12px] text-text-3">
                    暂无已结算成交明细
                  </div>
                ) : (
                  <table className="w-full border-collapse text-left font-mono text-[12px]">
                    <thead>
                      <tr className="border-b border-border text-[10.5px] uppercase tracking-wider text-text-3">
                        <th className="py-2 pr-3 font-medium">标的</th>
                        <th className="py-2 pr-3 font-medium">方向 / 策略来源</th>
                        <th className="py-2 pr-3 text-right font-medium">开仓 → 平仓价</th>
                        <th className="py-2 pr-3 text-right font-medium">已实现盈亏</th>
                        <th className="py-2 pr-3 font-medium">结算原因</th>
                        <th className="py-2 text-right font-medium">时间</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/50">
                      {recentFills.map((f) => (
                        <tr key={f.id} className="transition-colors hover:bg-surface/45">
                          <td className="py-2.5 pr-3">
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
                          <td className="py-2.5 text-right text-[11px] text-text-3">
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
                      ))}
                    </tbody>
                  </table>
                )
              )}
            </motion.div>
          </AnimatePresence>
        </VoltCard>
      </div>
    </div>
  );
}
