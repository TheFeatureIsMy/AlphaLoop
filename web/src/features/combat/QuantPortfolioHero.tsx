import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  ArrowUpRight,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { AnimatedNumber } from "@/components/clarity/MotionPrimitives";
import {
  BreadthTugBar,
  InteractiveEquityCurve,
  RingGauge,
  SegmentedSlotMeter,
} from "@/components/clarity/FinancialPrimitives";
import {
  ACCOUNT_BASE_CURRENCY,
  ACCOUNT_BASE_CURRENCY_CODE,
  formatDrawdownPct,
  formatPct,
  formatRunModeCn,
  formatSignedCurrency,
  formatSignedPct,
  formatVolume,
  signedTone,
} from "@/lib/format";
import type { AccountModeId } from "@/lib/activeContext";
import type { MarketScopeId } from "@/lib/market";
import type { PaperBrokerAccount } from "@/lib/v3Hooks";
import type {
  EquityPoint,
  ExecutionCenterResponse,
  MarketBreadthSummary,
  PaperSignalPosition,
  RiskOverviewResponse,
  SectorHeatmapEntry,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const STARTER_IDEAS = [
  "放量突破 20 日均线分批买，回撤 5% 止损",
  "周线超跌 RSI 低吸反弹，盈利 12% 分批止盈",
  "多周期顺势突破，自动避开高操纵风险标的",
];

export interface QuantPortfolioHeroProps {
  accountMode?: AccountModeId;
  paperAccount?: PaperBrokerAccount;
  market: MarketScopeId;
  scopeLabel: string;
  marketCcy: string;
  /** Null when no live balance was read — never render that as $0.00. */
  equity: number | null;
  equityCurve: EquityPoint[];
  totalPnl: number | null;
  sharpe: number | null;
  maxDrawdownPct: number | null;
  /** Null when the live feed could not be read — never render that as 0 open positions. */
  openLivePositionsCount: number | null;
  openPapers: PaperSignalPosition[];
  /** "loading"/"error" until the paper ledger answers — an unknown count must never render as 0. */
  papersStatus: "loading" | "error" | "ready";
  avgPaperWin: number | null;
  execution?: ExecutionCenterResponse;
  riskOverview?: RiskOverviewResponse;
  breadth?: MarketBreadthSummary;
  sectorHeatmap: SectorHeatmapEntry[];
  marketLoading?: boolean;
  localSector: string;
  onSelectSector: (sectorId: string) => void;
  onSelectSymbol: (sym: string) => void;
  onJumpAI: (target: string) => void;
  onLaunchIdea: (idea: string) => void;
}

export function QuantPortfolioHero({
  accountMode = "paper",
  paperAccount,
  market,
  scopeLabel,
  marketCcy,
  equity,
  equityCurve,
  totalPnl,
  sharpe,
  maxDrawdownPct,
  openLivePositionsCount,
  openPapers,
  papersStatus,
  avgPaperWin,
  execution,
  riskOverview,
  breadth,
  sectorHeatmap,
  marketLoading = false,
  localSector,
  onSelectSector,
  onSelectSymbol,
  onJumpAI,
  onLaunchIdea,
}: QuantPortfolioHeroProps) {
  const [ideaDraft, setIdeaDraft] = useState("");
  const [showAllSectors, setShowAllSectors] = useState(false);

  const submitIdea = (override?: string) => {
    const text = (override ?? ideaDraft).trim();
    onLaunchIdea(text);
    if (!override) setIdeaDraft("");
  };

  const runningSessions = execution?.sessions ?? [];
  const totalSlots = 6;
  const liveSlotsUnknown = openLivePositionsCount == null;
  const papersUnknown = papersStatus !== "ready";
  const slotsUnknown = liveSlotsUnknown || papersUnknown;
  const usedSlots = Math.min(
    totalSlots,
    (openLivePositionsCount ?? 0) + (papersUnknown ? 0 : openPapers.length),
  );
  const riskLocked = riskOverview?.emergency_locked === true;
  const riskState = riskOverview?.state?.toLowerCase() ?? null;
  const riskKnown = riskOverview != null && riskOverview.emergency_locked != null;
  const riskHealthy =
    riskKnown && !riskLocked && (riskState === "normal" || riskState === "ok" || riskState === "healthy");
  // Entries are allowed but no guard could be evaluated: not a warning, not healthy either.
  const riskUnverified = riskKnown && !riskLocked && riskState === "unknown";

  const isPaperMode = accountMode === "paper";
  const accountScopeLabel =
    accountMode === "live" ? "实盘" : accountMode === "broker_demo" ? "券商模拟" : "模拟";
  const hasPaperActivity =
    papersUnknown ||
    openPapers.length > 0 ||
    (paperAccount?.open_count ?? 0) > 0 ||
    (paperAccount?.pending_count ?? 0) > 0 ||
    (paperAccount?.closed_count ?? 0) > 0;
  const hasLiveAccount =
    !isPaperMode && (equity != null || (openLivePositionsCount ?? 0) > 0 || equityCurve.length >= 2);
  const paperEquity: number | null = paperAccount?.equity ?? null;
  const paperTotalPnl: number | null = paperAccount?.total_pnl ?? null;
  const paperCash: number | null = paperAccount?.cash ?? paperEquity;
  const paperPendingCount = paperAccount?.pending_count ?? 0;
  const effectivePaperWin = paperAccount?.win_rate_pct ?? (avgPaperWin != null && avgPaperWin > 0 ? avgPaperWin : null);
  // The KPI endpoint answers with a zeroed payload when the trade database is unreachable, so an
  // unknown PnL means the whole KPI block is unknown — never that PnL was measured at zero.
  const kpiUnknownReason = totalPnl == null ? `${accountScopeLabel}成交数据源不可用或同步中，指标不可用` : null;

  // Never substitute neutral placeholders for missing breadth: an empty or unloaded
  // scan must render as unknown, not as a fake "50% / +0.00% / 0 up · 0 down" reading.
  const advanceRatio = breadth?.advance_ratio_pct ?? null;
  const breadthView =
    breadth != null && breadth.total > 0 && advanceRatio != null
      ? {
          ok: true as const,
          advRatio: advanceRatio,
          avgChg: breadth.avg_change_pct,
          advancers: breadth.advancers,
          decliners: breadth.decliners,
          unknown: breadth.unknown ?? 0,
          volume: breadth.total_volume_24h,
          tone:
            advanceRatio >= 62
              ? ("bull" as const)
              : advanceRatio <= 38
              ? ("bear" as const)
              : ("flat" as const),
          label:
            advanceRatio >= 62
              ? "偏多强势"
              : advanceRatio <= 38
              ? "偏空走弱"
              : "震荡分化",
        }
      : {
          ok: false as const,
          label: marketLoading ? "加载中…" : "暂无市场数据",
        };

  return (
    <section className="grid shrink-0 grid-cols-1 gap-4 px-5 pt-5 pb-1 lg:px-6 xl:grid-cols-[minmax(0,1.28fr)_minmax(0,1fr)]">
      {/* LEFT HERO CARD: Live Equity OR Paper Summary OR Clean Quant Idea Launchpad (Zero $0.00 Cold-Start Clutter!) */}
      <div className="quant-card flex flex-col justify-between gap-4 rounded-2xl px-6 py-5 font-sans">
        {hasLiveAccount ? (
          <>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1.5">
                <div className="flex items-center gap-2.5 text-[12px] text-text-3">
                  <span className="font-medium text-text-2">量化组合净值</span>
                  <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-3">
                    {ACCOUNT_BASE_CURRENCY_CODE} 基准
                  </span>
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 text-[11.5px] font-medium",
                      riskHealthy
                        ? "text-bull"
                        : riskLocked
                          ? "text-bear"
                          : riskUnverified || !riskKnown
                            ? "text-text-3"
                            : "text-warn"
                    )}
                  >
                    {riskHealthy ? <ShieldCheck className="size-3.5" /> : <ShieldAlert className="size-3.5" />}
                    {riskLocked
                      ? "风控已锁定"
                      : riskHealthy
                        ? "风控正常"
                        : riskUnverified
                          ? "风控未校验"
                          : riskKnown
                            ? "风控预警"
                            : "风控待确认"}
                  </span>
                </div>

                <div className="flex flex-wrap items-baseline gap-3">
                  {equity != null ? (
                    <AnimatedNumber
                      value={equity}
                      prefix={ACCOUNT_BASE_CURRENCY}
                      decimals={2}
                      formatLocale
                      className="font-display text-[36px] font-bold leading-none tracking-[-0.04em] text-text"
                    />
                  ) : (
                    <span
                      className="font-display text-[36px] font-bold leading-none tracking-[-0.04em] text-text-3"
                      title={`${accountScopeLabel}账户余额未同步：连接交易所或等待余额同步完成后显示净值`}
                    >
                      —
                    </span>
                  )}
                  <span
                    className={cn(
                      "tnum font-mono text-[13px] font-semibold",
                      totalPnl == null ? "text-text-3" : totalPnl >= 0 ? "text-bull" : "text-bear"
                    )}
                    title={kpiUnknownReason ?? undefined}
                  >
                    {totalPnl == null
                      ? "— 盈亏"
                      : `${formatSignedCurrency(totalPnl, ACCOUNT_BASE_CURRENCY, 2)} 盈亏`}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-6 pt-1">
                <div>
                  <div className="text-[11px] text-text-3">夏普比率</div>
                  <div
                    className={cn(
                      "tnum mt-0.5 font-mono text-[15px] font-semibold",
                      sharpe == null ? "text-text-3" : "text-text"
                    )}
                    title={sharpe == null ? (kpiUnknownReason ?? "已平仓收益样本不足，无法计算夏普比率") : undefined}
                  >
                    {sharpe == null ? "—" : sharpe.toFixed(2)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-text-3">最大回撤</div>
                  <div
                    className={cn(
                      "tnum mt-0.5 font-mono text-[15px] font-semibold",
                      maxDrawdownPct == null
                        ? "text-text-3"
                        : signedTone(-Math.abs(maxDrawdownPct), 1) === "bear"
                          ? "text-bear"
                          : "text-text-2"
                    )}
                    title={maxDrawdownPct == null ? (kpiUnknownReason ?? "缺少真实起始资金，回撤百分比无定义") : undefined}
                  >
                    {formatDrawdownPct(maxDrawdownPct, 1)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-text-3">模拟胜率</div>
                  <div
                    className={cn(
                      "tnum mt-0.5 font-mono text-[15px] font-semibold",
                      avgPaperWin == null ? "text-text-3" : avgPaperWin >= 50 ? "text-bull" : "text-text"
                    )}
                    title={avgPaperWin == null ? "尚无已平仓的模拟信号，胜率不可用" : undefined}
                  >
                    {avgPaperWin == null ? "待结算" : formatPct(avgPaperWin, 0)}
                  </div>
                </div>
              </div>
            </div>

            {equityCurve.length >= 2 && (
              <InteractiveEquityCurve points={equityCurve} height={48} currencyPrefix={ACCOUNT_BASE_CURRENCY} />
            )}
          </>
        ) : hasPaperActivity ? (
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2.5 text-[12px] text-text-3">
                <span className="font-medium text-text-2">模拟账本净值（免真钱演练）</span>
                <span
                  className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] text-accent-text"
                  title={papersUnknown ? "模拟持仓读取中或读取失败，持仓数量未知" : undefined}
                >
                  {papersUnknown ? "— 持仓" : `${openPapers.length} 持仓`}
                  {paperPendingCount > 0 ? ` · ${paperPendingCount} 限价挂单` : ""}
                </span>
                <Link
                  to="/settings?tab=connections"
                  className="inline-flex min-h-6 pointer-coarse:min-h-9 items-center text-text-3 hover:text-accent-text hover:underline"
                >
                  绑定实盘 →
                </Link>
              </div>
              <div className="flex flex-wrap items-baseline gap-3">
                {paperEquity != null ? (
                  <AnimatedNumber
                    value={paperEquity}
                    prefix="$"
                    decimals={2}
                    formatLocale
                    className="font-display text-[34px] font-bold leading-none tracking-[-0.04em] text-text"
                  />
                ) : (
                  <div className="h-[34px] w-36 animate-pulse rounded bg-surface-2" />
                )}
                {paperTotalPnl != null && (
                  <span
                    className={cn(
                      "tnum font-mono text-[13px] font-semibold",
                      paperTotalPnl >= 0 ? "text-bull" : "text-bear"
                    )}
                  >
                    {formatSignedCurrency(paperTotalPnl, "$", 2)} 累计盈亏
                  </span>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
              <div className="flex items-center gap-5">
                <div>
                  <div className="text-[11px] text-text-3">可用余额</div>
                  <div className="tnum mt-0.5 font-mono text-[14px] font-semibold text-text">
                    {paperCash != null
                      ? `$${paperCash.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                      : "--"}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-text-3">模拟胜率</div>
                  <div
                    className={cn(
                      "tnum mt-0.5 font-mono text-[14px] font-semibold",
                      (effectivePaperWin ?? 0) >= 50 ? "text-bull" : "text-text"
                    )}
                  >
                    {effectivePaperWin != null ? formatPct(effectivePaperWin, 0) : "待结算"}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-text-3">风控保护</div>
                  <div
                    className={cn(
                      "mt-0.5 text-[13px] font-semibold",
                      riskHealthy
                        ? "text-bull"
                        : riskUnverified || !riskKnown
                          ? "text-text-3"
                          : "text-warn"
                    )}
                  >
                    {riskHealthy ? "正常守护" : riskUnverified ? "未校验" : riskKnown ? "需关注" : "待确认"}
                  </div>
                </div>
              </div>
              <Link
                to="/trade?tab=execution&desk=positions"
                className="inline-flex items-center gap-1 rounded-full border border-accent/35 bg-accent-soft/45 px-3 py-1 text-[12px] font-semibold text-accent-text transition hover:bg-accent hover:text-on-accent"
              >
                <span>管理模拟账本与挂单</span>
                <ArrowUpRight className="size-3.5" />
              </Link>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <span className="inline-flex items-center gap-1.5 font-medium text-text-2">
                <ShieldCheck className="size-3.5 text-bull" />
                {paperEquity != null
                  ? `模拟账本就绪（当前 $${paperEquity.toLocaleString(undefined, { maximumFractionDigits: 0 })}）· 反操纵风控守护中`
                  : "模拟账本同步中… · 反操纵风控守护中"}
              </span>
              <div className="flex items-center gap-3">
                <Link to="/trade?tab=execution&desk=positions" className="inline-flex min-h-[24px] items-center text-[12px] font-medium text-accent-text hover:underline">
                  打开交易台 →
                </Link>
                <Link to="/settings?tab=connections" className="inline-flex min-h-[24px] items-center text-[12px] text-text-3 hover:text-text hover:underline">
                  连接实盘
                </Link>
              </div>
            </div>
            <h2 className="font-display text-[22px] font-bold tracking-[-0.025em] text-text">
              输入你的交易想法，一键生成可回测的量化策略
            </h2>
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {STARTER_IDEAS.map((idea) => (
                <button
                  key={idea}
                  type="button"
                  onClick={() => submitIdea(idea)}
                  className="quant-well rounded-full px-3 py-1 text-[11.5px] text-text-2 transition hover:bg-surface-hover hover:text-text"
                >
                  {idea}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Bottom Interactive Strip: Running Sessions OR Borderless Idea Input */}
        {runningSessions.length > 0 ? (
          <div className="quant-well flex flex-wrap items-center justify-between gap-3 rounded-xl px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-text">
                <span className="size-2 rounded-full bg-bull" />
                运行中 <span className="tnum font-mono">{runningSessions.length}</span>
              </span>
              <div className="flex flex-wrap gap-1.5">
                {runningSessions.slice(0, 3).map((s, idx) => (
                  <Link
                    key={s.run_id || `${s.strategy_name || s.symbol}-${idx}`}
                    to="/trade?tab=execution"
                    className="inline-flex items-center gap-1.5 rounded-full bg-card px-2.5 py-0.5 text-[11.5px] text-text-2 transition hover:text-text"
                  >
                    <span className="font-medium text-text">{s.strategy_name || s.symbol}</span>
                    <span className="text-accent-text">{formatRunModeCn(s.mode)}</span>
                  </Link>
                ))}
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div
                className="flex items-center gap-2"
                title={
                  slotsUnknown
                    ? `${liveSlotsUnknown ? "实盘持仓读取失败" : ""}${
                        liveSlotsUnknown && papersUnknown ? "，" : ""
                      }${papersUnknown ? "模拟持仓读取失败" : ""}，槽位占用为下限`
                    : undefined
                }
              >
                <span className="tnum font-mono text-[11px] text-text-3">
                  {usedSlots}
                  {slotsUnknown ? "+" : ""}/{totalSlots}
                </span>
                <SegmentedSlotMeter filled={usedSlots} total={totalSlots} tone="accent" className="w-16" />
              </div>
              <Link
                to="/trade"
                className="inline-flex min-h-6 pointer-coarse:min-h-9 items-center gap-0.5 text-[12px] font-medium text-text-2 hover:text-text"
              >
                实盘 <ArrowUpRight className="size-3.5" />
              </Link>
              <button
                type="button"
                onClick={() => submitIdea("")}
                className="inline-flex h-7 items-center gap-1 rounded-full bg-accent-soft px-3 text-[11.5px] font-semibold text-accent-text transition hover:bg-accent hover:text-on-accent"
              >
                <Sparkles className="size-3" /> AI 写策略
              </button>
            </div>
          </div>
        ) : (
          <div className="quant-well flex flex-wrap items-center gap-2 rounded-full p-1.5 pl-4 focus-within:ring-2 focus-within:ring-accent/45">
            <Sparkles className="size-3.5 shrink-0 text-accent-text" aria-hidden="true" />
            <input
              value={ideaDraft}
              onChange={(e) => setIdeaDraft(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && submitIdea()}
              aria-label="输入交易逻辑让 AI 生成策略"
              placeholder="描述你的交易逻辑，回车直接让 AI 生成策略与回测…"
              className="min-w-[180px] flex-1 bg-transparent py-1 text-[12.5px] text-text placeholder:text-text-3 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => submitIdea()}
              className="quant-btn-primary inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-4 text-[12px] font-semibold"
            >
              <span>生成策略</span>
              <ArrowRight className="size-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* RIGHT HERO CARD: Serene Market Temperature & Borderless Sector Rotation Tiles */}
      <div className="quant-card flex flex-col justify-between gap-4 rounded-2xl px-6 py-5 font-sans">
        <div className="flex items-center gap-4">
          {breadthView.ok ? (
            <RingGauge
              value={breadthView.advRatio}
              size={48}
              strokeWidth={4}
              tone={breadthView.advRatio >= 50 ? "bull" : "bear"}
              label={`${Math.round(breadthView.advRatio)}%`}
            />
          ) : (
            <RingGauge value={null} size={48} strokeWidth={4} tone="accent" />
          )}
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-display text-[13.5px] font-semibold text-text">
                  市场温度 · {scopeLabel}
                </span>
                <span
                  className={cn(
                    "text-[11.5px] font-semibold",
                    !breadthView.ok
                      ? "text-text-3"
                      : breadthView.tone === "bull"
                      ? "text-bull"
                      : breadthView.tone === "bear"
                      ? "text-bear"
                      : "text-text-3"
                  )}
                >
                  {breadthView.label}
                </span>
              </div>
              <span
                className={cn(
                  "tnum font-mono text-[12.5px] font-semibold",
                  !breadthView.ok || breadthView.avgChg == null
                    ? "text-text-3"
                    : breadthView.avgChg >= 0
                    ? "text-bull"
                    : "text-bear"
                )}
                title={breadthView.ok && breadthView.avgChg == null ? "市场宽度数据未返回平均涨跌幅" : undefined}
              >
                {breadthView.ok ? formatSignedPct(breadthView.avgChg) : "—"}
              </span>
            </div>
            {breadthView.ok ? (
              <>
                <BreadthTugBar advRatioPct={breadthView.advRatio} height={4} />
                <div className="tnum flex items-center justify-between text-[11.5px] text-text-3">
                  <span
                    title={
                      breadthView.unknown > 0
                        ? `另有 ${breadthView.unknown} 只标的未公布 24h 涨跌幅，未计入涨跌家数`
                        : undefined
                    }
                  >
                    <span className="font-mono font-medium text-bull">{breadthView.advancers}</span> 涨 ·{" "}
                    <span className="font-mono font-medium text-bear">{breadthView.decliners}</span> 跌
                    {breadthView.unknown > 0 && (
                      <>
                        {" · "}
                        <span className="font-mono font-medium text-text-3">{breadthView.unknown}</span> 未知
                      </>
                    )}
                  </span>
                  <span>
                    24h 成交{" "}
                    <span
                      className="font-mono text-text-2"
                      title={
                        formatVolume(breadthView.volume, marketCcy) === "—"
                          ? "24h 成交额未知：数据未返回，或跨市场成交额不可加总（计价货币不同）"
                          : undefined
                      }
                    >
                      {formatVolume(breadthView.volume, marketCcy)}
                    </span>
                  </span>
                </div>
              </>
            ) : (
              <div className="flex h-[4px] w-full rounded-[4px] bg-surface-2" aria-hidden />
            )}
          </div>
        </div>

        {/* Borderless Soft-Tinted Sector Rotation Tiles */}
        {sectorHeatmap.length > 0 ? (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-[11.5px]">
              <span className="text-text-3">资金轮动（点击筛选）</span>
              <div className="flex items-center gap-3">
                {localSector !== "all" && (
                  <>
                    <button
                      type="button"
                      onClick={() => onJumpAI(`SECTOR:${localSector}`)}
                      className="inline-flex min-h-6 pointer-coarse:min-h-9 items-center font-medium text-accent-text hover:underline"
                    >
                      AI 分析板块 →
                    </button>
                    <button
                      type="button"
                      onClick={() => onSelectSector("all")}
                      className="inline-flex min-h-6 pointer-coarse:min-h-9 items-center text-text-3 hover:text-text"
                    >
                      重置
                    </button>
                  </>
                )}
                {sectorHeatmap.length > 6 && (
                  <button
                    type="button"
                    onClick={() => setShowAllSectors((v) => !v)}
                    className="inline-flex min-h-6 pointer-coarse:min-h-9 items-center font-medium text-text-2 hover:text-text"
                  >
                    {showAllSectors ? "收起" : `全部 ${sectorHeatmap.length}`}
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {(showAllSectors ? sectorHeatmap : sectorHeatmap.slice(0, 6)).map((sec) => {
                const active = localSector === sec.sector_id;
                const avgKnown = sec.avg_change_known !== false;
                const heatPct = avgKnown
                  ? Math.round(Math.min(14, Math.max(4, Math.abs(sec.avg_change_pct) * 2.2)))
                  : 0;
                const lead = sec.leaders?.[0];
                const mktTag =
                  sec.market_id === "a_share"
                    ? "A"
                    : sec.market_id === "us_stock"
                    ? "美"
                    : sec.market_id === "hk_stock"
                    ? "港"
                    : "币";

                return (
                  <div
                    key={sec.sector_id}
                    style={{
                      // A sector that rounds to 0% carries no direction, so it must not be tinted
                      // bull or bear; an unmeasured average has no heat at all.
                      background: active
                        ? undefined
                        : !avgKnown || signedTone(sec.avg_change_pct, 1) === "flat"
                          ? undefined
                          : signedTone(sec.avg_change_pct, 1) === "bull"
                            ? `color-mix(in srgb, var(--bull) ${heatPct}%, transparent)`
                            : `color-mix(in srgb, var(--bear) ${heatPct}%, transparent)`,
                    }}
                    className={cn(
                      "flex flex-col justify-between rounded-xl px-3 py-2 text-left transition-colors",
                      active
                        ? "bg-accent-soft ring-1 ring-accent/50"
                        : "hover:ring-1 hover:ring-border-hover"
                    )}
                  >
                    <button
                      type="button"
                      aria-pressed={active}
                      onClick={() => onSelectSector(active ? "all" : sec.sector_id)}
                      className="flex min-h-6 w-full flex-1 items-start justify-between gap-1 text-left pointer-coarse:min-h-11"
                    >
                      <span
                        className="line-clamp-2 break-words text-[12px] font-medium leading-tight text-text"
                        title={sec.sector_name}
                      >
                        {market === "all" && (
                          <span className="mr-1 text-[11px] text-text-3">{mktTag}</span>
                        )}
                        {sec.sector_name}
                      </span>
                      <span
                        className={cn(
                          "tnum shrink-0 font-mono text-[11.5px] font-semibold",
                          !avgKnown
                            ? "text-text-3"
                            : signedTone(sec.avg_change_pct, 1) === "bull"
                              ? "text-bull"
                              : signedTone(sec.avg_change_pct, 1) === "bear"
                                ? "text-bear"
                                : "text-text-2"
                        )}
                        title={!avgKnown ? "该板块成分均未公布 24h 涨跌幅" : undefined}
                      >
                        {avgKnown ? formatSignedPct(sec.avg_change_pct, 1) : "—"}
                      </span>
                    </button>
                    {(sec.advancers != null || sec.decliners != null || lead) && (
                      <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-text-3">
                        <span
                          title={
                            sec.unknown
                              ? `另有 ${sec.unknown} 只成分未公布 24h 涨跌幅，未计入涨跌家数`
                              : undefined
                          }
                        >
                          {sec.advancers != null || sec.decliners != null
                            ? `${sec.advancers ?? 0}↑ ${sec.decliners ?? 0}↓`
                            : `${sec.count ?? 0} 只`}
                        </span>
                        {lead && (
                          <button
                            type="button"
                            onClick={() => onSelectSymbol(lead.symbol)}
                            className="inline-flex min-h-6 pointer-coarse:min-h-9 min-w-[26px] items-center justify-center truncate text-text-2 hover:text-accent-text hover:underline"
                            title={`点击查看 ${lead.symbol} K 线与结构`}
                          >
                            {lead.symbol.replace("/USDT", "")}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ) : marketLoading ? (
          <div role="status" aria-busy="true" className="space-y-2.5">
            <div className="flex items-center justify-between text-[11.5px] text-text-3">
              <span className="inline-flex items-center gap-1.5">
                <span className="size-1.5 animate-pulse rounded-full bg-accent" />
                正在同步全市场行情与资金轮动…
              </span>
              <span className="font-mono text-[10.5px] text-text-3">LIVE</span>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {Array.from({ length: 6 }, (_, i) => (
                <div
                  key={`sec-sk-${i}`}
                  className="space-y-2 rounded-xl border border-border/50 bg-surface/60 px-3 py-2.5"
                  style={{ opacity: Math.max(0.45, 1 - i * 0.08) }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="h-3 w-16 animate-pulse rounded bg-card" />
                    <div className="h-3 w-10 animate-pulse rounded bg-card" />
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <div className="h-2.5 w-12 animate-pulse rounded bg-card/80" />
                    <div className="h-2.5 w-10 animate-pulse rounded bg-card/80" />
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="quant-well flex items-center justify-between rounded-xl px-4 py-3 text-[12px] text-text-3">
            <span>正在同步全市场资金轮动…</span>
          </div>
        )}
      </div>
    </section>
  );
}
