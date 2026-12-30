import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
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

type DetailTab = "positions" | "orders" | "fills";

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

function MiniEquityChart({ points }: { points: number[] }) {
  if (points.length < 2) {
    return (
      <div className="flex h-[102px] items-center justify-center rounded-xl border border-dashed border-border/80 bg-surface/40 font-mono text-[11px] text-text-3">
        策略产生首笔结算后将自动绘制实时净值曲线
      </div>
    );
  }
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = Math.max(max - min, 1);
  const w = 640;
  const h = 102;
  const padY = 10;
  const coords = points.map((v, idx) => {
    const x = (idx / (points.length - 1)) * w;
    const y = h - padY - ((v - min) / span) * (h - padY * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const rising = points[points.length - 1] >= points[0];
  const stroke = rising ? "var(--bull)" : "var(--bear)";
  const areaD = `M 0,${h} L ${coords.join(" L ")} L ${w},${h} Z`;
  const lineD = `M ${coords.join(" L ")}`;

  return (
    <div className="relative h-[102px] w-full overflow-hidden rounded-xl border border-border/70 bg-surface/35 px-1 pt-1">
      <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="h-full w-full">
        <defs>
          <linearGradient id="cockpitEqFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={stroke} stopOpacity="0.22" />
            <stop offset="100%" stopColor={stroke} stopOpacity="0.0" />
          </linearGradient>
        </defs>
        <path d={areaD} fill="url(#cockpitEqFill)" />
        <path d={lineD} fill="none" stroke={stroke} strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
  );
}

export default function AILiteCockpitPage() {
  const { notify } = useToast();
  const { isPro, setAppMode, setCopilotOpen, triggerCopilotPrompt } = useAppMode();
  const { accountMode, setAccountMode } = useActiveContext();

  const [detailTab, setDetailTab] = useState<DetailTab>("positions");

  const isPaper = accountMode === "paper";
  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";

  // Live unified data queries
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

  // Mutations
  const controlDeployment = useControlDeployment();
  const closePaper = useClosePaperSignal();
  const closeLivePosition = useClosePosition();
  const cancelLiveOrder = useCancelOrder();

  const deployments = deploymentsResp?.deployments ?? [];
  const activeDepCount = deployments.filter((d) => d.status === "active").length;
  const pendingApprovalCount = copilotState?.pending_actions.length ?? 0;

  // Unified KPI values
  const totalEquity = isPaper
    ? paperAccount?.equity ?? journalOverview?.summary.paper_equity_usd ?? 100000
    : dashboard?.account?.equity ?? journalOverview?.summary.broker_equity_usd ?? 0;

  const totalPnl = isPaper
    ? paperAccount?.total_pnl ?? journalOverview?.summary.total_realized_pnl_usd ?? 0
    : journalOverview?.summary.daily_pnl_usd ??
      ((dashboard?.account?.equity ?? 0) * (dashboard?.account?.today_pnl_pct ?? 0)) / 100;

  const unrealizedPnl = isPaper
    ? paperAccount?.unrealized_pnl ?? 0
    : (ordersPosResp?.positions ?? []).reduce((acc, p) => acc + (p.unrealized_pnl ?? 0), 0);

  const winRate = isPaper
    ? paperAccount?.win_rate_pct ?? journalOverview?.summary.win_rate_pct ?? null
    : journalOverview?.summary.win_rate_pct ?? null;

  const maxDrawdown = journalOverview?.summary.drawdown_pct ?? 0;
  const newEntriesBlocked = Boolean(
    copilotState?.risk_summary.new_entries_blocked ||
      (riskOverview?.active_locks?.length ?? 0) > 0 ||
      riskOverview?.emergency_locked
  );

  // Equity curve points
  const chartPoints = useMemo(() => {
    const jPoints = (journalOverview?.equity_curve ?? [])
      .map((p) => (isPaper ? p.paper_equity_usd : p.total_equity_usd))
      .filter((v) => Number.isFinite(v) && v > 0);
    if (jPoints.length >= 2) return jPoints;
    return (eqCurve ?? []).map((p) => p.value).filter((v) => Number.isFinite(v) && v > 0);
  }, [journalOverview, eqCurve, isPaper]);

  // Unified Positions, Open Orders, Fills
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

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-bg">
      {/* Slim Header ONLY in Pro mode (Lite mode uses global LiteTopNav) */}
      {isPro && (
        <header className="quant-topbar sticky top-0 z-30 flex h-[52px] shrink-0 items-center justify-between gap-3 px-4 lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent("alphaloop:open-mobile-nav"))}
              aria-label="打开导航菜单"
              className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-text-2 hover:bg-surface hover:text-text lg:hidden"
            >
              <Menu className="size-4" />
            </button>
            <Sparkles className="size-4 shrink-0 text-accent-text" />
            <h1 className="truncate font-display text-[15px] font-extrabold tracking-tight text-text">
              AI 驾驶舱 · 收益与持仓
            </h1>
            <span className="hidden rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] font-semibold text-text-2 sm:inline-flex">
              PRO 专业版
            </span>
          </div>

          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-border bg-card p-0.5 font-mono text-[11px]">
              <button
                type="button"
                onClick={() => setAccountMode("paper")}
                className={cn(
                  "rounded-md px-2.5 py-1 font-semibold transition",
                  isPaper ? "bg-accent text-on-accent" : "text-text-2 hover:text-text"
                )}
              >
                模拟盘
              </button>
              <button
                type="button"
                onClick={() => setAccountMode("live")}
                className={cn(
                  "rounded-md px-2.5 py-1 font-semibold transition",
                  !isPaper ? "bg-bull/20 text-bull" : "text-text-2 hover:text-text"
                )}
              >
                实盘
              </button>
            </div>

            <Link
              to="/risk"
              className={cn(
                "hidden items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] font-semibold no-underline transition md:inline-flex",
                newEntriesBlocked
                  ? "border-bear/45 bg-bear-soft text-bear"
                  : "border-bull/35 bg-bull-soft text-bull"
              )}
            >
              {newEntriesBlocked ? <ShieldAlert className="size-3.5" /> : <ShieldCheck className="size-3.5" />}
              <span>{newEntriesBlocked ? "已禁止开新仓" : "风控护栏正常"}</span>
            </Link>

            <button
              type="button"
              onClick={() => setAppMode("lite")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1 text-[11.5px] font-semibold text-text-2 transition hover:border-accent/50 hover:text-accent-text"
            >
              <Layers className="size-3.5" />
              <span>切回 Lite 极简版</span>
            </button>
          </div>
        </header>
      )}

      {/* Full-Bleed Clean Quant Dashboard (No Top AI Prompt Box Clutter) */}
      <div className="mx-auto flex w-full max-w-[1340px] flex-1 flex-col gap-5 px-4 py-5 pb-24 lg:px-6">
        {/* ── 1. QUANTITATIVE PNL & EQUITY HERO ── */}
        <section className="grid gap-4 lg:grid-cols-12">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:col-span-7">
            <div className="rounded-2xl border border-border bg-card p-4 shadow-card">
              <div className="text-[11px] font-medium text-text-3">
                {isPaper ? "模拟盘总权益" : "实盘账户净值"}
              </div>
              <div className="mt-1.5 font-mono text-[22px] font-extrabold tracking-tight text-text tnum">
                {formatUsd(totalEquity)}
              </div>
              <div className="mt-1.5 font-mono text-[11px] text-text-3">
                浮盈亏{" "}
                <span className={cn("font-semibold", unrealizedPnl >= 0 ? "text-bull" : "text-bear")}>
                  {formatSignedUsd(unrealizedPnl)}
                </span>
              </div>
            </div>

            <div className="rounded-2xl border border-border bg-card p-4 shadow-card">
              <div className="text-[11px] font-medium text-text-3">
                {isPaper ? "模拟盘总盈亏" : "今日盈亏"}
              </div>
              <div
                className={cn(
                  "mt-1.5 font-mono text-[22px] font-extrabold tracking-tight tnum",
                  totalPnl >= 0 ? "text-bull" : "text-bear"
                )}
              >
                {formatSignedUsd(totalPnl)}
              </div>
              <div className="mt-1.5 font-mono text-[11px] text-text-3">
                已实现{" "}
                <span className="text-text-2">
                  {formatSignedUsd(
                    paperAccount?.realized_pnl ?? journalOverview?.summary.total_realized_pnl_usd ?? 0
                  )}
                </span>
              </div>
            </div>

            <div className="rounded-2xl border border-border bg-card p-4 shadow-card">
              <div className="text-[11px] font-medium text-text-3">运行中策略 / 持仓</div>
              <div className="mt-1.5 font-mono text-[22px] font-extrabold tracking-tight text-text tnum">
                {activeDepCount}{" "}
                <span className="text-[13px] font-semibold text-text-3">/ {deployments.length}</span>
              </div>
              <div className="mt-1.5 font-mono text-[11px] text-text-3">
                持仓 <strong className="text-text">{openPositions.length}</strong> · 挂单{" "}
                <strong className="text-text">{openOrders.length}</strong>
              </div>
            </div>

            <div className="rounded-2xl border border-border bg-card p-4 shadow-card">
              <div className="text-[11px] font-medium text-text-3">胜率 / 当前回撤</div>
              <div className="mt-1.5 font-mono text-[22px] font-extrabold tracking-tight text-text tnum">
                {winRate != null ? `${winRate.toFixed(1)}%` : "--"}
              </div>
              <div className="mt-1.5 font-mono text-[11px] text-text-3">
                回撤{" "}
                <span className={maxDrawdown > 5 ? "text-bear" : "text-bull"}>
                  {maxDrawdown.toFixed(2)}%
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-col justify-between rounded-2xl border border-border bg-card p-4 shadow-card lg:col-span-5">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-[12.5px] font-bold text-text">
                <TrendingUp className="size-3.5 text-accent-text" />
                <span>资金净值走势</span>
              </span>
              <div className="flex items-center gap-2">
                <span className="font-mono text-[10.5px] text-text-3">
                  {isPaper ? "PAPER LEDGER" : "LIVE ACCOUNT"}
                </span>
                <button
                  type="button"
                  onClick={() => setCopilotOpen(true)}
                  className="inline-flex items-center gap-1 rounded-full border border-accent/45 bg-accent-soft px-2.5 py-0.5 font-mono text-[10.5px] font-semibold text-accent-text transition hover:opacity-90"
                >
                  <Sparkles className="size-3" />
                  <span>
                    {pendingApprovalCount > 0 ? `AI 待审批 (${pendingApprovalCount})` : "唤醒 AI 管家"}
                  </span>
                </button>
              </div>
            </div>
            <MiniEquityChart points={chartPoints} />
          </div>
        </section>

        {/* ── 2. RUNNING STRATEGIES PANEL ── */}
        <section className="rounded-2xl border border-border bg-card p-4 shadow-card">
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Cpu className="size-4 text-accent-text" />
              <h2 className="text-[14px] font-bold text-text">在跑策略实况</h2>
              <span className="rounded-full border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] text-text-2">
                运行中 {activeDepCount} / 总计 {deployments.length}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  triggerCopilotPrompt("帮我生成一个 SOL 1h 趋势突破策略，止损 2.5%，并启动模拟盘")
                }
                className="inline-flex items-center gap-1 rounded-lg border border-accent/45 bg-accent-soft px-2.5 py-1 text-[11.5px] font-semibold text-accent-text transition hover:opacity-90"
              >
                <Sparkles className="size-3.5" />
                <span>AI 一键新建并运行</span>
              </button>
              <Link
                to="/factory"
                className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1 text-[11.5px] font-medium text-text-2 no-underline hover:text-text"
              >
                <SlidersHorizontal className="size-3.5" />
                <span>策略工坊手动配置</span>
              </Link>
            </div>
          </div>

          {depsLoading ? (
            <div className="py-8 text-center font-mono text-[12px] text-text-3">加载托管策略列表…</div>
          ) : deployments.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2.5 rounded-xl border border-dashed border-border py-9 text-center">
              <p className="text-[13px] font-medium text-text-2">当前还没有部署运行中的量化策略</p>
              <p className="text-[11.5px] text-text-3">
                点击右下角 Q 版 AI 管家直接对话生成并启动模拟盘，或前往策略工坊手动搭建
              </p>
              <button
                type="button"
                onClick={() => setCopilotOpen(true)}
                className="mt-1 inline-flex items-center gap-1.5 rounded-lg bg-accent px-3.5 py-1.5 text-[12px] font-bold text-on-accent transition hover:bg-accent-light"
              >
                <Sparkles className="size-3.5" />
                <span>唤醒 AI 管家生成策略</span>
              </button>
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {deployments.map((d) => {
                const running = d.status === "active";
                return (
                  <div
                    key={d.id}
                    className={cn(
                      "flex flex-col justify-between rounded-xl border p-3.5 transition",
                      running ? "border-bull/35 bg-surface/55" : "border-border bg-surface/25"
                    )}
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span
                              className={cn(
                                "size-2 shrink-0 rounded-full",
                                running ? "bg-bull animate-pulse" : "bg-text-3"
                              )}
                            />
                            <span className="truncate text-[13px] font-bold text-text">{d.name}</span>
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                            <span className="rounded bg-card px-1.5 py-0.5 text-text-2">
                              {d.symbols.join(", ") || "--"}
                            </span>
                            <span>{d.timeframe}</span>
                            <span
                              className={cn(
                                "rounded px-1.5 py-0.5 font-semibold uppercase",
                                d.execution_mode === "live"
                                  ? "bg-bear-soft text-bear"
                                  : "bg-accent-soft text-accent-text"
                              )}
                            >
                              {d.execution_mode}
                            </span>
                          </div>
                        </div>

                        <div className="text-right font-mono">
                          <div
                            className={cn(
                              "text-[13px] font-extrabold tnum",
                              d.realized_pnl >= 0 ? "text-bull" : "text-bear"
                            )}
                          >
                            {formatSignedUsd(d.realized_pnl)}
                          </div>
                          <div className="text-[10px] text-text-3">{d.total_orders} 笔成交</div>
                        </div>
                      </div>

                      <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-lg border border-border/60 bg-card/60 px-2.5 py-1.5 font-mono text-[10.5px]">
                        <div>
                          <span className="text-text-3">止损</span>
                          <div className="font-semibold text-bear">-{d.stop_loss_pct}%</div>
                        </div>
                        <div>
                          <span className="text-text-3">止盈</span>
                          <div className="font-semibold text-bull">+{d.take_profit_pct}%</div>
                        </div>
                        <div>
                          <span className="text-text-3">单笔风险</span>
                          <div className="font-semibold text-text">{d.risk_per_trade_pct}%</div>
                        </div>
                      </div>
                    </div>

                    <div className="mt-3 flex items-center justify-between gap-2 border-t border-border/60 pt-2.5">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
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
                          className={cn(
                            "inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-semibold transition",
                            running
                              ? "border-warn/40 bg-warn/10 text-warn hover:bg-warn/20"
                              : "border-bull/40 bg-bull-soft text-bull hover:opacity-90"
                          )}
                        >
                          {running ? <Pause className="size-3" /> : <Play className="size-3" />}
                          <span>{running ? "暂停" : "启动"}</span>
                        </button>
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
                          className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-1 text-[11px] text-text-2 hover:text-text"
                          title="立即执行一次策略信号评估"
                        >
                          <RefreshCw className="size-3" />
                          <span>立即扫描</span>
                        </button>
                      </div>

                      <Link
                        to="/factory"
                        className="font-mono text-[10.5px] font-semibold text-text-3 no-underline hover:text-accent-text"
                      >
                        手动调参 →
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* ── 3. LIVE TRADING DETAILS: POSITIONS / OPEN ORDERS / TRADE FILLS ── */}
        <section className="rounded-2xl border border-border bg-card p-4 shadow-card">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 text-[12px]">
              {(
                [
                  { id: "positions", label: "当前持仓", count: openPositions.length },
                  { id: "orders", label: "当前挂单", count: openOrders.length },
                  { id: "fills", label: "成交明细", count: recentFills.length },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setDetailTab(tab.id)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-semibold transition",
                    detailTab === tab.id
                      ? "bg-card text-accent-text shadow-sm"
                      : "text-text-2 hover:text-text"
                  )}
                >
                  <span>{tab.label}</span>
                  <span className="rounded bg-surface px-1.5 py-0.2 font-mono text-[10px] text-text-3">
                    {tab.count}
                  </span>
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2 font-mono text-[11px] text-text-3">
              <Activity className="size-3.5 text-accent-text" />
              <span>数据源：{isPaper ? "统一模拟盘账本" : "实盘经纪商同步"}</span>
              <Link
                to="/risk"
                className="ml-2 inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2 py-1 text-text-2 no-underline hover:text-text"
              >
                <Shield className="size-3" />
                <span>风控中心</span>
              </Link>
            </div>
          </div>

          {/* Tab 1: Current Positions */}
          {detailTab === "positions" && (
            <div className="overflow-x-auto">
              {openPositions.length === 0 ? (
                <div className="py-10 text-center font-mono text-[12px] text-text-3">
                  当前无持仓（策略触发信号或手动下单后将在此实时显示浮盈与止损保护）
                </div>
              ) : (
                <table className="w-full border-collapse text-left font-mono text-[12px]">
                  <thead>
                    <tr className="border-b border-border text-[10.5px] text-text-3">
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
                      <tr key={pos.id} className="hover:bg-surface/40">
                        <td className="py-2.5 pr-3 font-bold text-text">{pos.symbol}</td>
                        <td className="py-2.5 pr-3">
                          <span
                            className={cn(
                              "mr-1.5 rounded px-1.5 py-0.5 text-[10px] font-bold",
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
                          <button
                            type="button"
                            onClick={() => {
                              if (pos.kind === "paper") {
                                closePaper.mutate(
                                  { signalId: pos.signalId, reason: "cockpit_manual_close" },
                                  {
                                    onSuccess: () =>
                                      notify("已平仓", `${pos.symbol} 模拟持仓已结算`, "bull"),
                                  }
                                );
                              } else {
                                closeLivePosition.mutate(pos.id, {
                                  onSuccess: () =>
                                    notify("已提交平仓", `${pos.symbol} 平仓指令已下发`, "bull"),
                                });
                              }
                            }}
                            className="rounded-md border border-bear/40 bg-bear-soft px-2 py-0.5 text-[11px] font-semibold text-bear hover:opacity-90"
                          >
                            平仓
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {/* Tab 2: Open Orders */}
          {detailTab === "orders" && (
            <div className="overflow-x-auto">
              {openOrders.length === 0 ? (
                <div className="py-10 text-center font-mono text-[12px] text-text-3">
                  当前无未成交挂单
                </div>
              ) : (
                <table className="w-full border-collapse text-left font-mono text-[12px]">
                  <thead>
                    <tr className="border-b border-border text-[10.5px] text-text-3">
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
                      <tr key={o.id} className="hover:bg-surface/40">
                        <td className="py-2.5 pr-3 font-bold text-text">{o.symbol}</td>
                        <td className="py-2.5 pr-3">
                          <span
                            className={cn(
                              "mr-1.5 rounded px-1.5 py-0.5 text-[10px] font-bold",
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
                          <button
                            type="button"
                            onClick={() => {
                              if (o.kind === "paper") {
                                closePaper.mutate(
                                  { signalId: o.signalId, reason: "cockpit_cancel_order" },
                                  {
                                    onSuccess: () =>
                                      notify("已撤单", `${o.symbol} 模拟挂单已撤销`, "amber"),
                                  }
                                );
                              } else {
                                cancelLiveOrder.mutate(o.id, {
                                  onSuccess: () =>
                                    notify("已提交撤单", `${o.symbol} 挂单撤销请求已发送`, "amber"),
                                });
                              }
                            }}
                            className="rounded-md border border-border bg-surface px-2 py-0.5 text-[11px] font-semibold text-text-2 hover:border-bear/45 hover:text-bear"
                          >
                            撤单
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {/* Tab 3: Trade Fills */}
          {detailTab === "fills" && (
            <div className="overflow-x-auto">
              {recentFills.length === 0 ? (
                <div className="py-10 text-center font-mono text-[12px] text-text-3">
                  暂无已结算成交明细
                </div>
              ) : (
                <table className="w-full border-collapse text-left font-mono text-[12px]">
                  <thead>
                    <tr className="border-b border-border text-[10.5px] text-text-3">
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
                      <tr key={f.id} className="hover:bg-surface/40">
                        <td className="py-2.5 pr-3 font-bold text-text">{f.symbol}</td>
                        <td className="py-2.5 pr-3">
                          <span
                            className={cn(
                              "mr-1.5 rounded px-1.5 py-0.5 text-[10px] font-bold",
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
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
