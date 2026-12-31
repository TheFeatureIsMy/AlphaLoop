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

function formatUsd(v: number): string {
  const sign = v < 0 ? "-" : "";
  return `${sign}$${Math.abs(v).toLocaleString("en-US", {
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
    setDailyLoss(Number(riskRules.daily_loss_limit ?? 5));
    setWeeklyLoss(Number(riskRules.weekly_loss_limit ?? 12));
    setMaxDrawdown(Number(riskRules.max_drawdown ?? 15));
    setConsecLosses(Number(riskRules.consecutive_losses_limit ?? 5));
    setDirty(false);
  }, [riskRules]);

  const activeLocks = riskOverview?.active_locks ?? [];
  const emergencyLocked = Boolean(riskOverview?.emergency_locked);
  const newEntriesBlocked = emergencyLocked || activeLocks.length > 0;
  const guards = riskOverview?.guards ?? [];

  const realEquity: number | null = isPaper
    ? (paperAccount?.equity ?? journalOverview?.summary.paper_equity_usd ?? null)
    : (dashboard?.account?.equity ?? journalOverview?.summary.broker_equity_usd ?? null);
  const equityLoading =
    realEquity == null && (isPaper ? paperLoading || journalLoading : dashLoading || journalLoading);
  const equityError =
    realEquity == null && (isPaper ? paperError || journalError : journalError || riskError);
  const equityErrorMsg =
    paperErrObj instanceof Error ? paperErrObj.message : "请检查网络或后端服务连接";
  const totalEquity = realEquity ?? 0;

  const exposureUsd = useMemo(() => {
    if (isPaper) {
      return (paperOpenResp?.positions ?? []).reduce((s, p) => s + (p.size_usdt ?? 0), 0);
    }
    return (ordersPosResp?.positions ?? []).reduce(
      (s, p) => s + Math.abs((p.quantity ?? 0) * (p.current_price ?? 0)),
      0
    );
  }, [isPaper, paperOpenResp, ordersPosResp]);

  const exposurePct = totalEquity > 0 ? (exposureUsd / totalEquity) * 100 : 0;

  const currentDd = Math.max(0, Math.abs(Number(journalOverview?.summary.drawdown_pct ?? 0)));
  const peakEquityEst = currentDd < 99.9 ? totalEquity / Math.max(0.001, 1 - currentDd / 100) : totalEquity;
  const simulatedLossUsd = totalEquity * (stressShockPct / 100);
  const projectedEquity = Math.max(0, totalEquity - simulatedLossUsd);
  const projectedDd = peakEquityEst > 0 ? ((peakEquityEst - projectedEquity) / peakEquityEst) * 100 : 0;

  const dailyBudgetUsd = totalEquity * (dailyLoss / 100);
  const weeklyBudgetUsd = totalEquity * (weeklyLoss / 100);
  const maxDdBudgetUsd = peakEquityEst * (maxDrawdown / 100);
  const remainingMaxDdUsd = Math.max(0, (peakEquityEst * (maxDrawdown - currentDd)) / 100);

  // Stress-test breach detection
  const breachDaily = stressShockPct > 0 && stressShockPct >= dailyLoss;
  const breachWeekly = stressShockPct > 0 && stressShockPct >= weeklyLoss;
  const breachMaxDd = stressShockPct > 0 && projectedDd >= maxDrawdown;

  const effectiveHeadroomPct = Math.round(
    Math.max(
      0,
      Math.min(100, ((maxDrawdown - projectedDd) / Math.max(maxDrawdown, 1)) * 100)
    )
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
        await unblockEntries.mutateAsync();
        notify("已解除开仓锁定", "账户恢复正常入场权限", "bull");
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
    setDailyLoss(Number(riskRules.daily_loss_limit ?? 5));
    setWeeklyLoss(Number(riskRules.weekly_loss_limit ?? 12));
    setMaxDrawdown(Number(riskRules.max_drawdown ?? 15));
    setConsecLosses(Number(riskRules.consecutive_losses_limit ?? 5));
    setDirty(false);
  };

  const fieldBoxRadius = isCyber ? "rounded-[4px]" : "rounded-[10px]";
  const badgeRadius = isCyber ? "rounded-[2px]" : "rounded-[6px]";
  const accentHex = isCyber ? "#00ff9d" : "#d8ff3d";
  const gaugeLiquid =
    emergencyLocked || breachMaxDd || effectiveHeadroomPct < 25
      ? "#ff4d6d"
      : breachDaily || effectiveHeadroomPct < 55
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
                <SloshGauge
                  value={newEntriesBlocked ? 0 : effectiveHeadroomPct}
                  liquidColor={gaugeLiquid}
                  glassColor="#15171c"
                  width={68}
                  height={102}
                  radius={14}
                  ticks={3}
                  unit="%"
                  ariaLabel="风控安全余量"
                />
                <span className="font-mono text-[9.5px] font-semibold uppercase tracking-wider text-text-3">
                  {stressShockPct > 0 ? "推演余量" : "安全余量"}
                </span>
              </div>

              <div className="min-w-0 space-y-2">
                <div className="flex items-center gap-2">
                  <StatusMark
                    status={
                      emergencyLocked || breachMaxDd
                        ? "failed"
                        : newEntriesBlocked || breachDaily
                          ? "pending"
                          : "done"
                    }
                    size={15}
                    doneColor="#3df584"
                    errorColor="#ff4d6d"
                    color="#ffb84d"
                  />
                  <span className="volt-eyebrow">ACCOUNT RISK FIREWALL · REAL-TIME BUDGET</span>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="font-display text-[22px] font-extrabold tracking-tight text-text">
                    {emergencyLocked
                      ? "账户已紧急熔断锁定"
                      : newEntriesBlocked
                        ? "已开启「禁止开新仓」保护"
                        : "风控护栏正常运行"}
                  </h1>
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 border px-2 py-0.5 font-mono text-[10.5px] font-bold",
                      badgeRadius,
                      newEntriesBlocked
                        ? "border-bear/45 bg-bear-soft text-bear"
                        : "border-bull/35 bg-bull-soft text-bull"
                    )}
                  >
                    {newEntriesBlocked ? (
                      <ShieldAlert className="size-3" />
                    ) : (
                      <ShieldCheck className="size-3" />
                    )}
                    <span>
                      {newEntriesBlocked
                        ? `活跃锁 ${Math.max(1, activeLocks.length)} 项`
                        : `回撤 ${currentDd.toFixed(1)}% / ${maxDrawdown}%`}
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
                          : "未触红线"}
                      </span>
                      <RotateCcw className="size-3" />
                    </button>
                  )}
                </div>

                {/* Real Dollar Risk Budgets Strip (Hyperliquid / Institutional Standard) */}
                <div className="grid grid-cols-2 gap-2 pt-1 font-mono text-[11px] sm:grid-cols-4">
                  <div className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}>
                    <div className="text-[9.5px] text-text-3">今日熔断额度</div>
                    <div className="mt-0.5 font-bold text-text tnum">
                      {equityLoading ? (
                        <span className="inline-block h-3.5 w-14 animate-pulse rounded bg-surface-2 align-middle" />
                      ) : realEquity == null ? (
                        "--"
                      ) : (
                        formatUsd(dailyBudgetUsd)
                      )}
                    </div>
                  </div>
                  <div className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}>
                    <div className="text-[9.5px] text-text-3">最大回撤余量</div>
                    <div className="mt-0.5 font-bold text-bull tnum">
                      {equityLoading ? (
                        <span className="inline-block h-3.5 w-14 animate-pulse rounded bg-surface-2 align-middle" />
                      ) : realEquity == null ? (
                        "--"
                      ) : (
                        formatUsd(remainingMaxDdUsd)
                      )}
                    </div>
                  </div>
                  <div className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}>
                    <div className="text-[9.5px] text-text-3">当前名义敞口</div>
                    <div className="mt-0.5 font-bold text-text tnum">
                      {formatUsd(exposureUsd)}{" "}
                      <span className="text-[9.5px] text-text-3">
                        ({realEquity != null ? `${exposurePct.toFixed(0)}%` : "--"})
                      </span>
                    </div>
                  </div>
                  <div className={cn("border border-border bg-surface px-2.5 py-1.5", isCyber ? "rounded-[3px]" : "rounded-[7px]")}>
                    <div className="text-[9.5px] text-text-3">活跃熔断锁</div>
                    <div
                      className={cn(
                        "mt-0.5 font-bold tnum",
                        activeLocks.length > 0 || emergencyLocked ? "text-bear" : "text-bull"
                      )}
                    >
                      {emergencyLocked ? "EMERGENCY" : `${activeLocks.length} 项`}
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Right: Hardware-grade SquishSwitch + HoldButton */}
            <div className="flex shrink-0 flex-wrap items-center gap-3">
              <div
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
                    {newEntriesBlocked ? "已锁定入场" : "允许新信号"}
                  </span>
                </div>
                <SquishSwitch
                  checked={newEntriesBlocked}
                  disabled={blockEntries.isPending || unblockEntries.isPending}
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
                <span className="text-text-2">模拟组合瞬时冲击幅度</span>
                <strong className={cn("text-[14px] tnum", stressShockPct > 0 ? "text-bear" : "text-text")}>
                  -{stressShockPct.toFixed(1)}% ({formatUsd(-simulatedLossUsd)})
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
                <span>基准净值 {realEquity != null ? formatUsd(realEquity) : equityLoading ? "同步中…" : "--"}</span>
                <span>推演后净值 {formatUsd(projectedEquity)}</span>
              </div>
            </div>

            {/* 3-Stage Cascading Defense Chain */}
            <div className="grid gap-2.5 sm:grid-cols-3 lg:col-span-7">
              {[
                {
                  step: "L1 · 日亏红线",
                  limit: `-${dailyLoss}%`,
                  triggered: breachDaily,
                  action: breachDaily ? "已击穿 → 自动禁开当日新仓" : "安全 · 未触发",
                  tone: "warn" as const,
                },
                {
                  step: "L2 · 周亏冷静期",
                  limit: `-${weeklyLoss}%`,
                  triggered: breachWeekly,
                  action: breachWeekly ? "已击穿 → 暂停策略并进入冷静期" : "安全 · 未触发",
                  tone: "warn" as const,
                },
                {
                  step: "L3 · 最大回撤总闸",
                  limit: `-${maxDrawdown}%`,
                  triggered: breachMaxDd,
                  action: breachMaxDd ? "已击穿 → 触发全局防火墙总锁" : "安全 · 未触发",
                  tone: "bear" as const,
                },
              ].map((layer) => (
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
                        : "text-bull"
                    )}
                  >
                    {layer.triggered ? (
                      <AlertTriangle className="size-3.5 shrink-0" />
                    ) : (
                      <ShieldCheck className="size-3.5 shrink-0" />
                    )}
                    <span className="truncate">{layer.action}</span>
                  </div>
                </div>
              ))}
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
                  usdLabel: `≈ ${formatUsd(-dailyBudgetUsd)} / 日`,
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
                  usdLabel: `≈ ${formatUsd(-weeklyBudgetUsd)} / 周`,
                  breached: breachWeekly,
                  color: "#38bdf8",
                  hint: "自然周累计回撤触发后暂停新开仓进入冷静期",
                  onChange: (v: number) => {
                    setWeeklyLoss(v);
                    setDirty(true);
                  },
                },
                {
                  label: "账户最大回撤红线",
                  code: "MAX_DRAWDOWN_LIMIT",
                  value: maxDrawdown,
                  min: 2,
                  max: 50,
                  step: 0.5,
                  unit: "%",
                  usdLabel: `≈ ${formatUsd(-maxDdBudgetUsd)} 峰值回撤`,
                  breached: breachMaxDd,
                  color: "#ff4d6d",
                  hint: "从权益高点回落超过该值时触发全局防火墙保护",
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
                          <span className={cn("bg-bear-soft px-1.5 py-0.2 font-mono text-[9px] font-bold text-bear", badgeRadius)}>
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
              <span className="font-mono text-[10px] font-bold text-bull">
                {guards.length > 0 ? `${guards.length} GUARDS` : "ALL CLEAR"}
              </span>
            </div>

            {guards.length === 0 && activeLocks.length === 0 ? (
              <div
                className={cn(
                  "flex items-start gap-2.5 border border-border bg-surface px-3.5 py-3 font-mono text-[11.5px] text-text-2",
                  fieldBoxRadius
                )}
              >
                <StatusMark status="done" size={15} doneColor="#3df584" />
                <div className="leading-relaxed">
                  <div className="font-semibold text-text">所有防火墙与止损防线绿灯</div>
                  <div className="mt-0.5 text-[10.5px] text-text-3">
                    当前无活跃熔断锁。策略信号下单前均会经过底层账户风控强校验。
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
                    <span className="shrink-0 font-bold uppercase">LOCKED</span>
                  </div>
                ))}

                {guards.map((g, idx) => {
                  const ok = ["ok", "normal", "healthy"].includes(String(g.status || "").toLowerCase());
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
                          status={ok ? "done" : "failed"}
                          size={14}
                          doneColor="#3df584"
                          errorColor="#ffb84d"
                        />
                        <div className="min-w-0">
                          <div className="truncate font-semibold text-text">{g.label}</div>
                          <div className="text-[10px] text-text-3 tnum">
                            当前 {g.current_value} / 上限 {g.limit_value}
                          </div>
                        </div>
                      </div>
                      <span className={cn("shrink-0 font-bold uppercase", ok ? "text-bull" : "text-warn")}>
                        {g.status}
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
