import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  OctagonAlert,
  RotateCcw,
  Save,
  Shield,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  Zap,
} from "lucide-react";
import HoldButton from "@/components/HoldButton";
import SloshGauge from "@/components/SloshGauge";
import SpotlightCard from "@/components/SpotlightCard";
import SquishSwitch from "@/components/SquishSwitch";
import StatusMark from "@/components/StatusMark";
import WakeSlider from "@/components/WakeSlider";
import ClickSpark from "@/components/reactbits/ClickSpark/ClickSpark";
import { EmergencyStopDialog } from "@/components/shell/EmergencyStopDialog";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard, VoltCardTitle } from "@/components/shell/VoltCard";
import { useAppMode } from "@/lib/appMode";
import { accountEquity } from "@/lib/dashboard";
import { formatPct } from "@/lib/format";
import {
  entryLockReasonLabel,
  entryLockState,
  formatGuardReading,
  guardStatusLabel,
  isBudgetVerified,
  isGuardHealthy,
  isGuardMeasurable,
  staleSnapshotAgeLabel,
} from "@/lib/guardState";
import { useCopilotState } from "@/lib/copilotHooks";
import {
  useBlockNewEntries,
  useDashboard,
  useOrdersPositions,
  usePaperSignalPositions,
  useRiskOverview,
  useRiskRules,
  useUnblockNewEntries,
  useUpdateRiskRules,
} from "@/lib/hooks";
import { useJournalOverview, usePaperBrokerAccount } from "@/lib/v3Hooks";
import { useActiveContext } from "@/lib/activeContext";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";

const STRESS_PRESETS = [
  { label: "正常 (0%)", shock: 0 },
  { label: "常规回撤 (-4%)", shock: 4 },
  { label: "急跌插针 (-8%)", shock: 8 },
  { label: "黑天鹅 (-16%)", shock: 16 },
] as const;

function formatUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const magnitude = Math.abs(v);
  const sign = magnitude < 0.5 ? "" : v < 0 ? "-" : "";
  return `${sign}$${magnitude.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })}`;
}

export default function LiteRiskCenterPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { isCyber } = useTheme();
  const { setAppMode } = useAppMode();
  const { accountMode } = useActiveContext();
  const isPaper = accountMode === "paper";
  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";

  const { data: riskOverview, isError: riskError, refetch: refetchRisk } = useRiskOverview();
  const { data: copilotState } = useCopilotState();
  const { data: riskRules, isLoading: rulesLoading } = useRiskRules();
  const {
    data: journalOverview,
    isLoading: journalLoading,
    isError: journalError,
    refetch: refetchJournal,
  } = useJournalOverview(effectiveAccountMode);
  const {
    data: paperAccount,
    isLoading: paperLoading,
    isError: paperError,
    error: paperErrObj,
    refetch: refetchPaper,
  } = usePaperBrokerAccount();
  const { data: dashboard, isLoading: dashLoading, refetch: refetchDash } = useDashboard();
  const { data: paperOpenResp } = usePaperSignalPositions("open");
  const { data: ordersPosResp } = useOrdersPositions();
  const updateRules = useUpdateRiskRules();
  const blockEntries = useBlockNewEntries();
  const unblockEntries = useUnblockNewEntries();

  const [showEmergency, setShowEmergency] = useState(false);
  const [dailyLoss, setDailyLoss] = useState(5);
  const [weeklyLoss, setWeeklyLoss] = useState(12);
  const [maxDrawdown, setMaxDrawdown] = useState(15);
  const [consecLosses, setConsecLosses] = useState(5);
  const [dirty, setDirty] = useState(false);
  const [stressShockPct, setStressShockPct] = useState(0);

  useEffect(() => {
    if (!riskRules) return;
    // Draft from what the firewall enforces, so a stored-but-unusable threshold (<= 0)
    // is never displayed as the limit in force.
    const inForce = riskRules.enforced;
    setDailyLoss(Number(inForce?.daily_loss_limit ?? riskRules.daily_loss_limit ?? 5));
    setWeeklyLoss(Number(inForce?.weekly_loss_limit ?? riskRules.weekly_loss_limit ?? 12));
    setMaxDrawdown(Number(riskRules.max_drawdown ?? 15));
    setConsecLosses(Number(inForce?.consecutive_losses_limit ?? riskRules.consecutive_losses_limit ?? 5));
    setDirty(false);
  }, [riskRules]);

  const activeLocks = riskOverview?.active_locks ?? [];
  const emergencyLocked = riskOverview?.emergency_locked === true;
  const lockState = entryLockState({
    emergencyLocked: riskOverview?.emergency_locked,
    activeLockCount: riskOverview?.active_locks?.length,
    externalBlocked: copilotState?.risk_summary.new_entries_blocked,
    accountState: riskOverview?.account_state,
    reasonCodes: riskOverview?.reason_codes,
  });
  const newEntriesBlocked = lockState === "blocked";
  // An unread firewall state is not a clear guard — never report it as "running normally".
  const lockUnknown = lockState === "unknown";
  // Only an operator lock (manual block / kill switch) is an operator decision; a guard that failed
  // closed stays blocked until its data source recovers.
  const manualLocked = activeLocks.length > 0;
  const operatorLocked = emergencyLocked || manualLocked;
  const guardLocked = newEntriesBlocked && !operatorLocked;
  // POST /api/risk/unblock clears only the manual block, so the switch must not offer it for a
  // kill switch or a guard that failed closed.
  const unblockableHere = manualLocked;
  const lockReason = entryLockReasonLabel(riskOverview?.reason_codes?.[0]);
  const guards = riskOverview?.guards ?? [];
  // The dollar budgets on this page are derived from this page's equity source. When the firewall
  // cannot measure a guard it enforces none of them, so a dollar figure would advertise a limit
  // that nothing checks.
  const budgetVerified = isBudgetVerified(guards);

  const journalSummary = journalOverview?.summary;
  const realEquity: number | null = isPaper
    ? (paperAccount?.equity ?? journalSummary?.paper_equity_usd ?? null)
    : (accountEquity(dashboard) ??
      (journalSummary != null && journalSummary.broker_equity_known !== false
        ? journalSummary.broker_equity_usd
        : null));
  const equityKnown = realEquity != null;
  const equityLoading =
    realEquity == null && (isPaper ? paperLoading || journalLoading : dashLoading || journalLoading);
  const equityError =
    realEquity == null && (isPaper ? paperError || journalError : journalError || riskError);
  const equityErrorMsg =
    paperErrObj instanceof Error ? paperErrObj.message : "请检查网络或后端服务连接";
  const totalEquity = realEquity ?? 0;

  // Null when the positions payload has not loaded, or when any position's notional cannot be
  // computed: a partial sum would understate a risk figure.
  const exposureUsd: number | null = useMemo(() => {
    if (isPaper) {
      const positions = paperOpenResp?.positions;
      if (positions == null) return null;
      let total = 0;
      for (const p of positions) {
        const notional = Number(p.size_usdt);
        if (!Number.isFinite(notional)) return null;
        total += notional;
      }
      return total;
    }
    const positions = ordersPosResp?.positions;
    // An unread book is not a flat book: a failed broker read must not report zero exposure.
    if (positions == null || ordersPosResp?.state !== "healthy") return null;
    let total = 0;
    for (const p of positions) {
      if (p.current_price_known === false) return null;
      const price = Number(p.current_price);
      // A placeholder mark price would add a fabricated $0 to a risk figure.
      if (!Number.isFinite(price) || price <= 0) return null;
      const notional = Math.abs(Number(p.quantity) * price);
      if (!Number.isFinite(notional)) return null;
      total += notional;
    }
    return total;
  }, [isPaper, paperOpenResp, ordersPosResp]);

  const exposurePct =
    exposureUsd != null && totalEquity > 0 ? (exposureUsd / totalEquity) * 100 : null;

  const journalDrawdown = journalOverview?.summary.drawdown_pct;
  const currentDd: number | null =
    journalOverview != null &&
    journalOverview.summary.drawdown_known !== false &&
    journalDrawdown != null &&
    Number.isFinite(Number(journalDrawdown))
      ? Math.max(0, Math.abs(Number(journalDrawdown)))
      : null;
  const currentDdForMath = currentDd ?? 0;
  const peakEquityEst =
    currentDdForMath < 99.9 ? totalEquity / Math.max(0.001, 1 - currentDdForMath / 100) : totalEquity;
  const stressActive = stressShockPct > 0;
  // A market shock only hits invested capital, so the loss scales with gross position exposure.
  // Unknown exposure means the whole projection is unknown: a shock against a fabricated $0
  // exposure would report "no breach" for a portfolio nobody measured.
  const simulatedLossUsd: number | null =
    exposureUsd != null ? exposureUsd * (stressShockPct / 100) : null;
  const simulatedLossPctOfEquity: number | null =
    simulatedLossUsd != null && totalEquity > 0 ? (simulatedLossUsd / totalEquity) * 100 : null;
  const projectedEquity: number | null =
    simulatedLossUsd != null && equityKnown ? Math.max(0, totalEquity - simulatedLossUsd) : null;
  const projectedDd: number | null =
    projectedEquity != null && peakEquityEst > 0
      ? ((peakEquityEst - projectedEquity) / peakEquityEst) * 100
      : null;
  // A chain step may only claim "not triggered" when the projection it reads actually ran.
  const projectionKnown = simulatedLossPctOfEquity != null && projectedDd != null;

  const dailyBudgetUsd = totalEquity * (dailyLoss / 100);
  const weeklyBudgetUsd = totalEquity * (weeklyLoss / 100);
  const maxDdBudgetUsd = peakEquityEst * (maxDrawdown / 100);
  const remainingMaxDdUsd = Math.max(0, (peakEquityEst * (maxDrawdown - currentDdForMath)) / 100);

  // Stress-test breach detection
  const breachDaily =
    stressActive && simulatedLossPctOfEquity != null && simulatedLossPctOfEquity >= dailyLoss;
  const breachWeekly =
    stressActive && simulatedLossPctOfEquity != null && simulatedLossPctOfEquity >= weeklyLoss;
  const breachMaxDd =
    stressActive && currentDd != null && projectedDd != null && projectedDd >= maxDrawdown;
  const headroomKnown = equityKnown && currentDd != null && budgetVerified && projectedDd != null;

  const effectiveHeadroomPct: number | null =
    projectedDd == null
      ? null
      : Math.round(
          Math.max(0, Math.min(100, ((maxDrawdown - projectedDd) / Math.max(maxDrawdown, 1)) * 100))
        );

  const handleSaveRules = async () => {
    try {
      await updateRules.mutateAsync({
        daily_loss_limit: dailyLoss,
        weekly_loss_limit: weeklyLoss,
        max_drawdown: maxDrawdown,
        consecutive_losses_limit: consecLosses,
      });
      setDirty(false);
      notify(
        "全局风控红线已生效",
        `日亏 ${dailyLoss}% · 周亏 ${weeklyLoss}% · 最大回撤 ${maxDrawdown}% · 连亏 ${consecLosses} 笔`,
        "bull"
      );
    } catch (err) {
      notify("保存失败", err instanceof Error ? err.message : "请稍后重试", "bear");
    }
  };

  const handleToggleBlock = async () => {
    try {
      if (newEntriesBlocked) {
        if (!unblockableHere) return;
        await unblockEntries.mutateAsync();
        notify("已解除手动封锁", "防火墙将按当前账户数据重新校验", "bull");
      } else {
        await blockEntries.mutateAsync();
        notify("已禁止开新仓", "现有持仓止损保护不受影响，持久化生效", "amber");
      }
    } catch (err) {
      notify("操作失败", err instanceof Error ? err.message : "请稍后重试", "bear");
    }
  };

  const handleResetDraft = () => {
    if (!riskRules) return;
    const inForce = riskRules.enforced;
    setDailyLoss(Number(inForce?.daily_loss_limit ?? riskRules.daily_loss_limit ?? 5));
    setWeeklyLoss(Number(inForce?.weekly_loss_limit ?? riskRules.weekly_loss_limit ?? 12));
    setMaxDrawdown(Number(riskRules.max_drawdown ?? 15));
    setConsecLosses(Number(inForce?.consecutive_losses_limit ?? riskRules.consecutive_losses_limit ?? 5));
    setDirty(false);
  };

  const fieldBoxRadius = isCyber ? "rounded-[4px]" : "rounded-[10px]";
  const badgeRadius = isCyber ? "rounded-[2px]" : "rounded-[6px]";
  const accentHex = isCyber ? "#00ff9d" : "#d8ff3d";
  const headroomLabel = headroomKnown
    ? stressShockPct > 0
      ? "推演余量"
      : "安全余量"
    : !equityKnown
      ? "余量待同步"
      : !budgetVerified
        ? "余量待校验"
        : "敞口待同步";
  const gaugeLiquid =
    emergencyLocked || breachMaxDd || (effectiveHeadroomPct != null && effectiveHeadroomPct < 25)
      ? "#ff4d6d"
      : breachDaily || (effectiveHeadroomPct != null && effectiveHeadroomPct < 55)
        ? "#ffb84d"
        : isCyber
          ? "#00ff9d"
          : "#3df584";

  return (
    <>
      <div className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-4 px-4 py-4 pb-24 lg:px-6">
        {equityError && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bear/35 bg-bear-soft/45 px-4 py-2.5 text-[12px]">
            <div className="flex items-center gap-2 text-bear">
              <AlertTriangle className="size-4 shrink-0" />
              <span>账户与风控预算数据获取失败：{equityErrorMsg}</span>
            </div>
            <VoltButton
              size="sm"
              variant="secondary"
              onClick={() => {
                void refetchPaper();
                void refetchJournal();
                void refetchDash();
                void refetchRisk();
              }}
            >
              重新加载
            </VoltButton>
          </div>
        )}

        {/* ── 1. MASTER FIREWALL HEADER: REAL DOLLAR BUDGETS + TACTILE HARDWARE CONTROLS ── */}
        <VoltCard voltBorder={newEntriesBlocked || breachMaxDd} className="w-full overflow-hidden">
          <div className="flex flex-col justify-between gap-5 p-5 lg:flex-row lg:items-center">
            {/* Left: SloshGauge + Master Status */}
            <div className="flex min-w-0 items-center gap-4">
              <div
                className={cn(
                  "hidden shrink-0 flex-col items-center gap-1.5 border border-border bg-surface px-3 py-2 sm:flex",
                  fieldBoxRadius
                )}
              >
                {headroomKnown && effectiveHeadroomPct != null ? (
                  <SloshGauge
                    value={effectiveHeadroomPct}
                    liquidColor={gaugeLiquid}
                    glassColor="#15171c"
                    width={68}
                    height={102}
                    radius={14}
                    ticks={3}
                    unit="%"
                    ariaLabel="风控安全余量"
                  />
                ) : (
                  <div
                    className="grid h-[102px] w-[68px] place-items-center font-mono text-[15px] font-bold text-text-3"
                    aria-label="风控安全余量待同步"
                  >
                    —
                  </div>
                )}
                <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-text-3">
                  {headroomLabel}
                </span>
              </div>

              <div className="min-w-0 space-y-2">
                <div className="flex items-center gap-2">
                  <StatusMark
                    status={
                      emergencyLocked || breachMaxDd || guardLocked
                        ? "failed"
                        : newEntriesBlocked || breachDaily || lockUnknown
                          ? "pending"
                          : "done"
                    }
                    size={15}
                    doneColor="#3df584"
                    errorColor="#ff4d6d"
                    color="#ffb84d"
                  />
                  <span className="volt-eyebrow">账户风控防火墙 · 实时预算</span>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="font-display text-[22px] font-extrabold tracking-tight text-text">
                    {emergencyLocked
                      ? "账户已紧急熔断锁定"
                      : operatorLocked
                        ? "已开启「禁止开新仓」保护"
                        : guardLocked
                          ? "防火墙已拦截新开仓"
                          : lockUnknown
                            ? "风控状态待确认"
                            : !budgetVerified
                              ? "亏损限额未生效"
                              : "风控护栏正常运行"}
                  </h1>
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 border px-2 py-0.5 font-mono text-[10.5px] font-bold",
                      badgeRadius,
                      newEntriesBlocked
                        ? "border-bear/45 bg-bear-soft text-bear"
                        : !budgetVerified
                          ? "border-warn/40 bg-warn/10 text-warn"
                          : "border-bull/35 bg-bull-soft text-bull"
                    )}
                  >
                    {newEntriesBlocked || !budgetVerified ? (
                      <ShieldAlert className="size-3" />
                    ) : (
                      <ShieldCheck className="size-3" />
                    )}
                    <span>
                      {manualLocked
                        ? `活跃锁 ${activeLocks.length} 项`
                        : emergencyLocked
                          ? "熔断开关已触发"
                          : guardLocked
                            ? lockReason
                            : currentDd == null
                              ? `回撤未知 / 红线 ${maxDrawdown}%`
                              : `回撤 ${formatPct(currentDd, 1)} / ${maxDrawdown}%`}
                    </span>
                  </span>
                  {stressShockPct > 0 && (
                    <button
                      type="button"
                      onClick={() => setStressShockPct(0)}
                      title="点击退出压力推演，恢复真实账户视图"
                      className={cn(
                        "inline-flex cursor-pointer items-center gap-1.5 border px-2 py-0.5 font-mono text-[10.5px] font-semibold transition",
                        badgeRadius,
                        breachDaily || breachWeekly || breachMaxDd
                          ? "border-bear/45 bg-bear-soft text-bear hover:bg-bear/20"
                          : "border-warn/40 bg-warn/10 text-warn hover:bg-warn/15"
                      )}
                    >
                      <span>
                        推演冲击 -{stressShockPct}% ·{" "}
                        {breachDaily || breachWeekly || breachMaxDd
                          ? `击穿 ${[breachDaily, breachWeekly, breachMaxDd].filter(Boolean).length} 道红线`
                          : projectionKnown
                            ? "未触红线"
                            : "敞口未同步，无法推演"}
                      </span>
                      <RotateCcw className="size-3" />
                    </button>
                  )}
                </div>

                {guardLocked && (
                  <p className="text-[12px] leading-relaxed text-bear">
                    拦截原因：{lockReason}
                    {staleSnapshotAgeLabel(riskOverview?.reason_codes?.[0], riskOverview?.state_age_s)}
                    。防火墙按「无法校验即拒绝」处理，新开仓会被拒绝；数据恢复同步后防火墙会重新校验。
                    {equityKnown &&
                      !budgetVerified &&
                      ` 本页净值取自${isPaper ? "模拟账户" : "券商账户"}，与风控预算记录不同源，未获防火墙校验的额度不予显示。`}
                  </p>
                )}

                {!guardLocked && !lockUnknown && !budgetVerified && (
                  <p className="text-[12px] leading-relaxed text-warn">
                    该账户没有已实现盈亏数据源，防火墙无法校验日亏损、周亏损与连续亏损上限；新开仓不受这三项限额约束，仅受手动封锁与熔断开关约束。
                  </p>
                )}

                {/* Real Dollar Risk Budgets Strip (Hyperliquid / Institutional Standard) */}
                <div className="grid grid-cols-2 gap-2 pt-1 font-mono text-[11px] sm:grid-cols-4">
                  <div
                    className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}
                    title={!budgetVerified ? "风控预算记录未同步，防火墙无法校验该额度" : undefined}
                  >
                    <div className="text-[10px] text-text-3">今日熔断额度</div>
                    <div className="mt-0.5 font-bold text-text tnum">
                      {equityLoading ? (
                        <span className="inline-block h-3.5 w-14 animate-pulse rounded bg-surface-2 align-middle" />
                      ) : realEquity == null || !budgetVerified ? (
                        "—"
                      ) : (
                        formatUsd(dailyBudgetUsd)
                      )}
                    </div>
                  </div>
                  <div
                    className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}
                    title={!budgetVerified ? "风控预算记录未同步，防火墙无法校验该额度" : undefined}
                  >
                    <div className="text-[10px] text-text-3">最大回撤余量</div>
                    <div
                      className={cn(
                        "mt-0.5 font-bold tnum",
                        realEquity != null && budgetVerified ? "text-bull" : "text-text-3"
                      )}
                    >
                      {equityLoading ? (
                        <span className="inline-block h-3.5 w-14 animate-pulse rounded bg-surface-2 align-middle" />
                      ) : realEquity == null || !budgetVerified ? (
                        "—"
                      ) : (
                        formatUsd(remainingMaxDdUsd)
                      )}
                    </div>
                  </div>
                  <div
                    className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}
                    title={
                      exposureUsd == null
                        ? "持仓名义价值无法计算（持仓数据未同步或字段缺失），不予显示"
                        : undefined
                    }
                  >
                    <div className="text-[10px] text-text-3">当前名义敞口</div>
                    <div
                      className={cn("mt-0.5 font-bold tnum", exposureUsd == null ? "text-text-3" : "text-text")}
                    >
                      {exposureUsd == null ? "—" : formatUsd(exposureUsd)}{" "}
                      <span className="text-[10px] text-text-3">
                        ({exposurePct != null ? formatPct(exposurePct, 0) : "—"})
                      </span>
                    </div>
                  </div>
                  <div className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}>
                    <div className="text-[10px] text-text-3">活跃熔断锁</div>
                    <div
                      className={cn(
                        "mt-0.5 font-bold tnum",
                        activeLocks.length > 0 || emergencyLocked || guardLocked
                          ? "text-bear"
                          : lockUnknown
                            ? "text-warn"
                            : "text-bull"
                      )}
                    >
                      {emergencyLocked
                        ? "EMERGENCY"
                        : guardLocked
                          ? "防火墙拦截"
                          : lockUnknown
                            ? "待确认"
                            : `${activeLocks.length} 项`}
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Right: Hardware-grade SquishSwitch + HoldButton */}
            <div className="flex shrink-0 flex-wrap items-center gap-3">
              <div
                title={
                  guardLocked
                    ? "拦截来自防火墙保护条件，无法在此解除"
                    : newEntriesBlocked && !unblockableHere
                      ? "熔断开关需在紧急控制中恢复，此处无法解除"
                      : undefined
                }
                className={cn(
                  "flex items-center gap-3 border px-3.5 py-2",
                  fieldBoxRadius,
                  newEntriesBlocked
                    ? "border-warn/45 bg-warn/10"
                    : "border-border bg-surface"
                )}
              >
                <div className="flex flex-col">
                  <span className="font-display text-[12px] font-bold text-text">禁止开新仓</span>
                  <span className="font-mono text-[10px] text-text-3">
                    {manualLocked
                      ? "已锁定入场"
                      : emergencyLocked
                        ? "熔断锁定"
                        : guardLocked
                          ? "防火墙拦截中"
                          : lockUnknown
                            ? "待确认"
                            : "允许新信号"}
                  </span>
                </div>
                <SquishSwitch
                  checked={newEntriesBlocked}
                  disabled={
                    blockEntries.isPending ||
                    unblockEntries.isPending ||
                    (newEntriesBlocked && !unblockableHere)
                  }
                  width={52}
                  height={26}
                  radius={13}
                  trackColor="#26262c"
                  trackOnColor="#ff4d6d"
                  thumbColor="#e4e4e7"
                  thumbOnColor="#ffffff"
                  ariaLabel="切换禁止开新仓保护"
                  onChange={() => void handleToggleBlock()}
                />
              </div>

              <HoldButton
                size="sm"
                radius={isCyber ? 4 : 10}
                holdTime={1100}
                backgroundColor="#261217"
                fillColor="#ff4d6d"
                textColor="#fda4af"
                fillTextColor="#ffffff"
                icon={<OctagonAlert className="size-3.5" />}
                doneLabel="打开熔断确认"
                onHold={() => setShowEmergency(true)}
                onTap={() =>
                  notify("请长按触发紧急熔断", "为防误触，请长按红色按钮 1.1 秒打开熔断确认面板", "amber")
                }
              >
                长按紧急熔断
              </HoldButton>
            </div>
          </div>
        </VoltCard>

        {/* ── 2. INTERACTIVE WHAT-IF STRESS-TEST SIMULATOR (INSTITUTIONAL RISK ERGONOMICS) ── */}
        <VoltCard className="p-4 lg:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <VoltCardTitle icon={<Zap />}>What-If 情景压力测试推演</VoltCardTitle>
              <span
                className={cn(
                  "border border-border bg-surface px-2 py-0.5 font-mono text-[10px] text-text-3",
                  badgeRadius
                )}
              >
                纯沙盒推演 · 不影响实盘
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {STRESS_PRESETS.map((preset) => (
                <button
                  key={preset.shock}
                  type="button"
                  onClick={() => setStressShockPct(preset.shock)}
                  className={cn(
                    "cursor-pointer border px-2.5 py-1 font-mono text-[10.5px] font-semibold transition",
                    badgeRadius,
                    stressShockPct === preset.shock
                      ? "border-accent/50 bg-accent-soft text-accent-text"
                      : "border-border bg-surface text-text-3 hover:border-border-hover hover:text-text-2"
                  )}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-4 grid items-center gap-4 lg:grid-cols-12">
            {/* Slider */}
            <div className="lg:col-span-5">
              <div className="mb-1.5 flex items-center justify-between font-mono text-[11px]">
                <span className="text-text-2">模拟持仓瞬时冲击幅度（按名义敞口折算）</span>
                <strong className={cn("text-[14px] tnum", stressShockPct > 0 ? "text-bear" : "text-text")}>
                  {stressShockPct > 0
                    ? `-${stressShockPct.toFixed(1)}% (${simulatedLossUsd == null ? "—" : formatUsd(-simulatedLossUsd)})`
                    : "0.0% (无冲击)"}
                </strong>
              </div>
              <WakeSlider
                value={stressShockPct}
                min={0}
                max={25}
                step={0.5}
                bars={30}
                height={34}
                restHeight={9}
                gap={3}
                fillColor={breachMaxDd ? "#ff4d6d" : breachDaily ? "#ffb84d" : accentHex}
                trackColor="#26262c"
                crestColor="#ffffff"
                ariaLabel="模拟组合瞬时回撤压力测试"
                onChange={setStressShockPct}
              />
              <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-text-3 tnum">
                <span>基准净值 {realEquity != null ? formatUsd(realEquity) : equityLoading ? "同步中…" : "—"}</span>
                <span>推演后净值 {projectedEquity != null ? formatUsd(projectedEquity) : "—"}</span>
              </div>
              {stressActive && exposureUsd == null && (
                <div className="mt-1 font-mono text-[10px] text-text-3">
                  持仓敞口未同步，冲击损益无法推演。
                </div>
              )}
              {stressActive && exposureUsd != null && exposureUsd <= 0 && (
                <div className="mt-1 font-mono text-[10px] text-text-3">
                  当前无持仓敞口，市场冲击不会产生损益。
                </div>
              )}
            </div>

            {/* 3-Stage Cascading Defense Chain */}
            <div className="grid gap-2.5 sm:grid-cols-3 lg:col-span-7">
              {[
                {
                  step: "L1 · 日亏红线",
                  limit: `-${dailyLoss}%`,
                  triggered: breachDaily,
                  action: breachDaily ? "已击穿 → 自动禁开当日新仓" : "推演未触发",
                  tone: "warn" as const,
                },
                {
                  step: "L2 · 周亏冷静期",
                  limit: `-${weeklyLoss}%`,
                  triggered: breachWeekly,
                  action: breachWeekly ? "已击穿 → 暂停策略并进入冷静期" : "推演未触发",
                  tone: "warn" as const,
                },
                {
                  step: "L3 · 最大回撤总闸",
                  limit: `-${maxDrawdown}%`,
                  triggered: breachMaxDd,
                  action: breachMaxDd ? "已击穿 → 触发全局防火墙总锁" : "推演未触发",
                  tone: "bear" as const,
                },
              ].map((layer) => {
                // "推演未触发" is a result, not a fallback: when the projection could not run,
                // claiming no breach would be a verdict on a portfolio nobody measured.
                const unprojectable = stressActive && !projectionKnown && !layer.triggered;
                // With no shock selected nothing is simulated, so no layer has a verdict to report.
                const idle = !stressActive && !layer.triggered;
                const muted = unprojectable || idle;
                return (
                <div
                  key={layer.step}
                  className={cn(
                    "border px-3 py-2.5 font-mono transition-colors",
                    fieldBoxRadius,
                    layer.triggered
                      ? layer.tone === "bear"
                        ? "border-bear/55 bg-bear-soft"
                        : "border-warn/55 bg-warn/10"
                      : "border-border bg-surface"
                  )}
                >
                  <div className="flex items-center justify-between text-[10px]">
                    <span className="font-semibold text-text-2">{layer.step}</span>
                    <span className="text-text-3 tnum">{layer.limit}</span>
                  </div>
                  <div
                    className={cn(
                      "mt-1.5 flex items-center gap-1.5 text-[11px] font-bold",
                      layer.triggered
                        ? layer.tone === "bear"
                          ? "text-bear"
                          : "text-warn"
                        : muted
                          ? "text-text-3"
                          : "text-bull"
                    )}
                    title={
                      unprojectable
                        ? "持仓敞口或账户净值未同步，无法按该冲击幅度推演是否击穿红线。"
                        : idle
                          ? "尚未设定冲击幅度，未进行任何推演；拖动左侧滑杆或点击预设后才会给出判定。"
                          : undefined
                    }
                  >
                    {layer.triggered ? (
                      <AlertTriangle className="size-3.5 shrink-0" />
                    ) : unprojectable ? (
                      <ShieldQuestion className="size-3.5 shrink-0" />
                    ) : idle ? (
                      <Shield className="size-3.5 shrink-0" />
                    ) : (
                      <ShieldCheck className="size-3.5 shrink-0" />
                    )}
                    <span className="truncate">
                      {unprojectable ? "敞口未同步，无法推演" : idle ? "未推演 · 冲击 0%" : layer.action}
                    </span>
                  </div>
                </div>
                );
              })}
            </div>
          </div>
        </VoltCard>

        {/* ── 3. BOTTOM SPLIT: LEFT 8 (4 REDLINE TUNERS WITH DOLLAR CONVERSION) + RIGHT 4 (LIVE GUARDS & LOCKS) ── */}
        <div className="grid items-start gap-4 lg:grid-cols-12">
          {/* Core 4 Risk Rules */}
          <VoltCard className="p-5 lg:col-span-8">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div>
                <VoltCardTitle icon={<Shield />}>核心风控红线（租户全局生效）</VoltCardTitle>
                <p className="mt-1 text-[11.5px] text-text-3">
                  百分比实时折算当前权益对应金额；与上方 What-If 压力测试实时联动高亮击穿项。
                </p>
              </div>

              <div className="flex items-center gap-2">
                {dirty && (
                  <VoltButton size="sm" variant="ghost" icon={<RotateCcw />} onClick={handleResetDraft}>
                    重置
                  </VoltButton>
                )}
                <ClickSpark sparkColor={accentHex} sparkCount={8} sparkRadius={18}>
                  <VoltButton
                    size="sm"
                    variant="accent"
                    icon={<Save />}
                    disabled={!dirty || rulesLoading}
                    loading={updateRules.isPending}
                    onClick={() => void handleSaveRules()}
                  >
                    保存风控红线
                  </VoltButton>
                </ClickSpark>
              </div>
            </div>

            <div className="grid gap-3.5 sm:grid-cols-2">
              {[
                {
                  label: "单日最大亏损上限",
                  code: "DAILY_LOSS_LIMIT",
                  value: dailyLoss,
                  min: 0.5,
                  max: 25,
                  step: 0.5,
                  unit: "%",
                  usdLabel: !budgetVerified
                    ? "金额待校验"
                    : equityKnown
                      ? `≈ ${formatUsd(-dailyBudgetUsd)} / 日`
                      : "金额待同步",
                  breached: breachDaily,
                  color: accentHex,
                  hint: "当日已实现 + 浮亏达到该比例时停止当日新开仓",
                  onChange: (v: number) => {
                    setDailyLoss(v);
                    setDirty(true);
                  },
                },
                {
                  label: "每周最大亏损上限",
                  code: "WEEKLY_LOSS_LIMIT",
                  value: weeklyLoss,
                  min: 1,
                  max: 40,
                  step: 0.5,
                  unit: "%",
                  usdLabel: !budgetVerified
                    ? "金额待校验"
                    : equityKnown
                      ? `≈ ${formatUsd(-weeklyBudgetUsd)} / 周`
                      : "金额待同步",
                  breached: breachWeekly,
                  color: "#38bdf8",
                  hint: "自然周累计回撤触发后暂停新开仓进入冷静期",
                  onChange: (v: number) => {
                    setWeeklyLoss(v);
                    setDirty(true);
                  },
                },
                {
                  label: "账户最大回撤参考线",
                  code: "MAX_DRAWDOWN_LIMIT",
                  value: maxDrawdown,
                  min: 2,
                  max: 50,
                  step: 0.5,
                  unit: "%",
                  usdLabel: !budgetVerified
                    ? "金额待校验"
                    : equityKnown
                      ? `≈ ${formatUsd(-maxDdBudgetUsd)} 峰值回撤`
                      : "金额待同步",
                  breached: breachMaxDd,
                  color: "#ff4d6d",
                  hint: "仅记录与提示：防火墙不校验该值，不会因此拦截开仓",
                  onChange: (v: number) => {
                    setMaxDrawdown(v);
                    setDirty(true);
                  },
                },
                {
                  label: "连续亏损熔断笔数",
                  code: "CONSECUTIVE_LOSS_CAP",
                  value: consecLosses,
                  min: 1,
                  max: 20,
                  step: 1,
                  unit: "笔",
                  usdLabel: "自动熔断连败策略",
                  breached: false,
                  color: "#ffb84d",
                  hint: "策略连续止损达到该次数时暂停自动入场",
                  onChange: (v: number) => {
                    setConsecLosses(Math.round(v));
                    setDirty(true);
                  },
                },
              ].map((item) => (
                <SpotlightCard
                  key={item.code}
                  spotlightColor={item.breached ? "#ff4d6d" : item.color}
                  intensity={item.breached ? 0.14 : 0.08}
                  spotlightSize={200}
                  borderGlow={item.breached ? 0.7 : 0.4}
                  className={cn(
                    "!p-4 !shadow-none transition-colors",
                    isCyber ? "!rounded-[6px]" : "!rounded-[11px]",
                    item.breached && "!border-bear/65"
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="volt-eyebrow">{item.code}</span>
                        {item.breached && (
                          <span className={cn("bg-bear-soft px-1.5 py-0.2 font-mono text-[10px] font-bold text-bear", badgeRadius)}>
                            推演击穿
                          </span>
                        )}
                      </div>
                      <div className="mt-1 font-display text-[13.5px] font-bold text-text">
                        {item.label}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1">
                      <input
                        type="number"
                        value={item.value}
                        min={item.min}
                        max={item.max}
                        step={item.step}
                        onChange={(e) => {
                          const n = Number(e.target.value);
                          if (Number.isFinite(n)) item.onChange(n);
                        }}
                        className={cn(
                          "w-[68px] border border-border bg-bg px-2 py-1 text-right font-mono text-[13.5px] font-extrabold text-accent-text tnum focus:border-accent focus:outline-none",
                          isCyber ? "rounded-[2px]" : "rounded-[7px]"
                        )}
                      />
                      <span className="font-mono text-[11.5px] font-semibold text-text-3">
                        {item.unit}
                      </span>
                    </div>
                  </div>

                  <div className="mt-2.5">
                    <WakeSlider
                      value={item.value}
                      min={item.min}
                      max={item.max}
                      step={item.step}
                      bars={26}
                      height={34}
                      restHeight={9}
                      gap={3}
                      fillColor={item.breached ? "#ff4d6d" : item.color}
                      trackColor="#26262c"
                      crestColor="#ffffff"
                      ariaLabel={item.label}
                      onChange={item.onChange}
                    />
                  </div>

                  <div className="mt-2 flex items-center justify-between gap-2 font-mono text-[10.5px]">
                    <span className="truncate text-text-3">{item.hint}</span>
                    <span className="shrink-0 font-semibold text-text-2 tnum">{item.usdLabel}</span>
                  </div>
                </SpotlightCard>
              ))}
            </div>
          </VoltCard>

          {/* Right Rail: Live Guards + Audit Timeline + Pro Escalation */}
          <VoltCard className="p-5 lg:col-span-4">
            <div className="mb-3.5 flex items-center justify-between gap-2">
              <VoltCardTitle icon={<Activity />}>实时防线遥测</VoltCardTitle>
              <span
                className={cn(
                  "font-mono text-[10px] font-bold",
                  riskOverview == null ? "text-text-3" : "text-bull"
                )}
              >
                {riskOverview == null
                  ? riskError
                    ? "OFFLINE"
                    : "SYNCING"
                  : guards.length > 0
                    ? `${guards.length} 条防线`
                    : "NO DATA"}
              </span>
            </div>

            {riskOverview == null ? (
              <div
                className={cn(
                  "flex items-start gap-2.5 border border-border bg-surface px-3.5 py-3 font-mono text-[11.5px] text-text-2",
                  fieldBoxRadius
                )}
              >
                <StatusMark
                  status={riskError ? "failed" : "pending"}
                  size={15}
                  doneColor="#3df584"
                  errorColor="#ff4d6d"
                  color="#ffb84d"
                />
                <div className="leading-relaxed">
                  <div className="font-semibold text-text">
                    {riskError ? "风控遥测获取失败" : "风控遥测同步中"}
                  </div>
                  <div className="mt-0.5 text-[10.5px] text-text-3">
                    {riskError
                      ? "无法确认防线与熔断锁状态，请稍后重试。"
                      : "正在读取账户防线与熔断锁状态…"}
                  </div>
                </div>
              </div>
            ) : guards.length === 0 && activeLocks.length === 0 ? (
              <div
                className={cn(
                  "flex items-start gap-2.5 border border-border bg-surface px-3.5 py-3 font-mono text-[11.5px] text-text-2",
                  fieldBoxRadius
                )}
              >
                <StatusMark status="pending" size={15} color="#ffb84d" />
                <div className="leading-relaxed">
                  <div className="font-semibold text-text">防线明细未返回</div>
                  <div className="mt-0.5 text-[10.5px] text-text-3">
                    未收到任何防线读数，无法确认护栏余量；请稍后重试或前往 Pro 风控台核对。
                  </div>
                </div>
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {activeLocks.map((lk, idx) => (
                  <div
                    key={`lock-${idx}`}
                    className={cn(
                      "flex items-center justify-between gap-2 border border-bear/45 bg-bear-soft px-3 py-2.5 font-mono text-[11px] text-bear",
                      fieldBoxRadius
                    )}
                  >
                    <span className="flex min-w-0 items-center gap-2 truncate font-semibold">
                      <StatusMark status="failed" size={14} errorColor="#ff4d6d" />
                      <span className="truncate">{String(lk.reason || lk.lock_type || "MANUAL_BLOCK")}</span>
                    </span>
                    <span className="shrink-0 font-bold">已锁定</span>
                  </div>
                ))}

                {guards.map((g, idx) => {
                  const ok = isGuardHealthy(g.status);
                  const measurable = isGuardMeasurable(g);
                  return (
                    <div
                      key={g.key || idx}
                      className={cn(
                        "flex items-center justify-between gap-2 border px-3 py-2.5 font-mono text-[11px]",
                        fieldBoxRadius,
                        ok
                          ? "border-border bg-surface text-text-2"
                          : "border-warn/45 bg-warn/10 text-warn"
                      )}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <StatusMark
                          status={ok ? "done" : measurable ? "failed" : "pending"}
                          size={14}
                          doneColor="#3df584"
                          errorColor="#ffb84d"
                          color="#ffb84d"
                        />
                        <div className="min-w-0">
                          <div className="truncate font-semibold text-text">{g.label}</div>
                          <div className="text-[10px] text-text-3 tnum">{formatGuardReading(g)}</div>
                        </div>
                      </div>
                      <span className={cn("shrink-0 font-bold", ok ? "text-bull" : "text-warn")}>
                        {guardStatusLabel(g.status)}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="mt-4 border-t border-border/70 pt-4">
              <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-text-3">
                高级对账与四层止损矩阵
              </div>
              <VoltButton
                size="sm"
                variant="secondary"
                className="w-full justify-center"
                onClick={() => {
                  setAppMode("pro");
                  navigate("/trade?tab=risk");
                }}
              >
                <span>展开 Pro 四层止损与对账台</span>
                <ArrowUpRight className="size-3.5" />
              </VoltButton>
            </div>
          </VoltCard>
        </div>
      </div>

      {showEmergency && <EmergencyStopDialog onClose={() => setShowEmergency(false)} />}
    </>
  );
}
