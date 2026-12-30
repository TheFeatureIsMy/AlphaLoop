import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowUpRight,
  OctagonAlert,
  RotateCcw,
  Save,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import BorderGlow from "@/components/BorderGlow";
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
  useRiskOverview,
  useRiskRules,
  useUnblockNewEntries,
  useUpdateRiskRules,
} from "@/lib/hooks";
import { useJournalOverview } from "@/lib/v3Hooks";
import { useActiveContext } from "@/lib/activeContext";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";

export default function LiteRiskCenterPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { isCyber } = useTheme();
  const { setAppMode, triggerCopilotPrompt } = useAppMode();
  const { accountMode } = useActiveContext();
  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";

  const { data: riskOverview } = useRiskOverview();
  const { data: riskRules, isLoading: rulesLoading } = useRiskRules();
  const { data: journalOverview } = useJournalOverview(effectiveAccountMode);
  const updateRules = useUpdateRiskRules();
  const blockEntries = useBlockNewEntries();
  const unblockEntries = useUnblockNewEntries();

  const [showEmergency, setShowEmergency] = useState(false);
  const [dailyLoss, setDailyLoss] = useState(5);
  const [weeklyLoss, setWeeklyLoss] = useState(12);
  const [maxDrawdown, setMaxDrawdown] = useState(15);
  const [consecLosses, setConsecLosses] = useState(5);
  const [dirty, setDirty] = useState(false);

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
  const currentDd = Number(journalOverview?.summary.drawdown_pct ?? 0);
  const safetyHeadroomPct = Math.round(
    Math.max(0, Math.min(100, ((maxDrawdown - currentDd) / Math.max(maxDrawdown, 1)) * 100))
  );
  const gaugeLiquid =
    emergencyLocked || safetyHeadroomPct < 25
      ? "#ff4d6d"
      : safetyHeadroomPct < 55
        ? "#ffb84d"
        : isCyber
          ? "#00ff9d"
          : "#3df584";

  return (
    <>
      <div className="mx-auto flex w-full max-w-[1360px] flex-1 flex-col gap-5 px-4 py-5 pb-24 lg:px-6">
        {/* ── 1. UNIFIED RISK FIREWALL MASTER HERO (BORDERGLOW + SLOSHGAUGE + HOLDBUTTON + SQUISHSWITCH) ── */}
        <BorderGlow
          glowColor={newEntriesBlocked ? "350 95 62" : isCyber ? "157 100 50" : "72 100 62"}
          backgroundColor={isCyber ? "#0f1014" : "#121216"}
          borderRadius={isCyber ? 8 : 16}
          glowRadius={36}
          glowIntensity={newEntriesBlocked ? 0.8 : 0.58}
          fillOpacity={0.22}
          colors={
            newEntriesBlocked
              ? ["#ff4d6d", "#ffb84d", "#ef4444"]
              : isCyber
                ? ["#00ff9d", "#38bdf8", "#a855f7"]
                : ["#d8ff3d", "#3df584", "#8b7cff"]
          }
          className="w-full"
        >
          <div className="flex flex-col justify-between gap-6 p-5 lg:flex-row lg:items-center">
            {/* Left: SloshGauge Live Risk Budget + Master Status */}
            <div className="flex min-w-0 items-center gap-5">
              <div className="hidden shrink-0 flex-col items-center gap-1.5 sm:flex">
                <SloshGauge
                  value={newEntriesBlocked ? 0 : safetyHeadroomPct}
                  liquidColor={gaugeLiquid}
                  glassColor="#1a1a20"
                  width={76}
                  height={118}
                  radius={16}
                  ticks={3}
                  unit="%"
                  ariaLabel="风控安全余量"
                />
                <span className="font-mono text-[9.5px] font-semibold uppercase tracking-wider text-text-3">
                  安全余量
                </span>
              </div>

              <div className="min-w-0 space-y-2">
                <div className="flex items-center gap-2">
                  <StatusMark
                    status={emergencyLocked ? "failed" : newEntriesBlocked ? "pending" : "done"}
                    size={16}
                    doneColor="#3df584"
                    errorColor="#ff4d6d"
                    color="#ffb84d"
                  />
                  <span className="volt-eyebrow">ACCOUNT RISK FIREWALL · UNIFIED CONTROL</span>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <h1 className="font-display text-[23px] font-extrabold tracking-tight text-text">
                    {emergencyLocked
                      ? "账户已紧急熔断锁定"
                      : newEntriesBlocked
                        ? "已开启「禁止开新仓」保护"
                        : "风控护栏正常运行"}
                  </h1>
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 border px-2.5 py-0.5 font-mono text-[11px] font-bold",
                      badgeRadius,
                      newEntriesBlocked
                        ? "border-bear/45 bg-bear-soft text-bear"
                        : "border-bull/35 bg-bull-soft text-bull"
                    )}
                  >
                    {newEntriesBlocked ? (
                      <ShieldAlert className="size-3.5" />
                    ) : (
                      <ShieldCheck className="size-3.5" />
                    )}
                    <span>
                      {newEntriesBlocked
                        ? `活跃锁 ${Math.max(1, activeLocks.length)} 项`
                        : `回撤 ${currentDd.toFixed(1)}% / ${maxDrawdown}%`}
                    </span>
                  </span>
                </div>
                <p className="max-w-xl text-[12.5px] leading-relaxed text-text-2">
                  全局账户防火墙在系统底层统一拦截超限开仓、连亏失控与极端回撤。左侧液位计实时映射账户回撤余量，所有修改均持久化生效。
                </p>
              </div>
            </div>

            {/* Right: Tactile SquishSwitch Lock + HoldButton Emergency Stop + AI Audit */}
            <div className="flex shrink-0 flex-wrap items-center gap-3">
              <div
                className={cn(
                  "flex items-center gap-3 border px-3.5 py-2",
                  fieldBoxRadius,
                  newEntriesBlocked
                    ? "border-warn/45 bg-warn/10"
                    : "border-border bg-surface/75"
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
                  width={54}
                  height={28}
                  radius={14}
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

              <VoltButton
                size="md"
                variant="ghost"
                icon={<Sparkles />}
                onClick={() =>
                  triggerCopilotPrompt("帮我检查当前全局风控红线是否合理，并给出更稳健的参数建议")
                }
              >
                AI 风控体检
              </VoltButton>
            </div>
          </div>
        </BorderGlow>

        {/* ── 2. CORE 4 RISK THRESHOLDS (REACTBITS SPOTLIGHTCARD + WAKESLIDER) ── */}
        <VoltCard className="p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <VoltCardTitle icon={<Shield />}>核心风控红线（租户全局生效）</VoltCardTitle>
              <p className="mt-1 text-[12px] text-text-3">
                拖动下方动态波浪滑条或直接键入数值；触发任一红线后自动熔断新开仓，已开持仓继续受止损保护。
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

          <div className="grid gap-4 md:grid-cols-2">
            {[
              {
                label: "单日最大亏损上限",
                code: "DAILY_LOSS_LIMIT",
                value: dailyLoss,
                min: 0.5,
                max: 25,
                step: 0.5,
                unit: "%",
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
                color: "#38bdf8",
                hint: "自然周累计回撤触发后进入冷静期",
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
                color: "#ff4d6d",
                hint: "从权益高点回落超过该值时触发全局保护",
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
                spotlightColor={item.color}
                intensity={0.13}
                spotlightSize={210}
                borderGlow={0.5}
                className={cn("!p-4 !shadow-none", isCyber ? "!rounded-[6px]" : "!rounded-[12px]")}
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="volt-eyebrow">{item.code}</div>
                    <div className="mt-1 font-display text-[14px] font-bold text-text">
                      {item.label}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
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
                        "w-20 border border-border bg-bg/85 px-2.5 py-1 text-right font-mono text-[14px] font-extrabold text-accent-text tnum focus:border-accent focus:outline-none",
                        isCyber ? "rounded-[2px]" : "rounded-[7px]"
                      )}
                    />
                    <span className="font-mono text-[12px] font-semibold text-text-3">
                      {item.unit}
                    </span>
                  </div>
                </div>

                <div className="mt-3">
                  <WakeSlider
                    value={item.value}
                    min={item.min}
                    max={item.max}
                    step={item.step}
                    bars={28}
                    height={38}
                    restHeight={10}
                    gap={3}
                    fillColor={item.color}
                    trackColor="#26262c"
                    crestColor="#ffffff"
                    ariaLabel={item.label}
                    onChange={item.onChange}
                  />
                </div>

                <p className="mt-2 text-[11.5px] text-text-3">{item.hint}</p>
              </SpotlightCard>
            ))}
          </div>
        </VoltCard>

        {/* ── 3. LIVE PROTECTION TELEMETRY & PRO ESCALATION (STATUSMARK) ── */}
        <VoltCard className="p-5">
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
            <VoltCardTitle icon={<ShieldCheck />}>实时防线与熔断状态</VoltCardTitle>
            <VoltButton
              size="sm"
              variant="secondary"
              onClick={() => {
                setAppMode("pro");
                navigate("/trade?tab=risk");
              }}
            >
              <span>展开 Pro 四层止损与对账台</span>
              <ArrowUpRight className="size-3.5" />
            </VoltButton>
          </div>

          {guards.length === 0 && activeLocks.length === 0 ? (
            <div className={cn("flex items-center justify-between border border-border bg-surface/50 px-4 py-3 font-mono text-[12px] text-text-2", fieldBoxRadius)}>
              <span className="flex items-center gap-2.5">
                <StatusMark status="done" size={16} doneColor="#3df584" />
                <span>所有账户级防火墙与止损防线均处于正常绿灯状态，无活跃熔断锁。</span>
              </span>
              <span className="text-[11px] font-bold text-bull">OK</span>
            </div>
          ) : (
            <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
              {guards.map((g, idx) => {
                const ok = String(g.status || "").toLowerCase() === "ok" || String(g.status || "").toLowerCase() === "normal";
                return (
                  <div
                    key={g.key || idx}
                    className={cn(
                      "flex items-center justify-between gap-2 border px-3.5 py-2.5 font-mono text-[11.5px]",
                      fieldBoxRadius,
                      ok
                        ? "border-border bg-surface/55 text-text-2"
                        : "border-warn/45 bg-warn/10 text-warn"
                    )}
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <StatusMark
                        status={ok ? "done" : "failed"}
                        size={15}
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
              {activeLocks.map((lk, idx) => (
                <div
                  key={`lock-${idx}`}
                  className={cn(
                    "flex items-center justify-between gap-2 border border-bear/45 bg-bear-soft px-3.5 py-2.5 font-mono text-[11.5px] text-bear",
                    fieldBoxRadius
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2 truncate font-semibold">
                    <StatusMark status="failed" size={15} errorColor="#ff4d6d" />
                    <span className="truncate">{String(lk.reason || lk.lock_type || "MANUAL_BLOCK")}</span>
                  </span>
                  <span className="shrink-0 font-bold uppercase">LOCKED</span>
                </div>
              ))}
            </div>
          )}
        </VoltCard>
      </div>

      {showEmergency && <EmergencyStopDialog onClose={() => setShowEmergency(false)} />}
    </>
  );
}
