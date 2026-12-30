import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowUpRight,
  Lock,
  OctagonAlert,
  RotateCcw,
  Save,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Unlock,
} from "lucide-react";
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
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";

export default function LiteRiskCenterPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { isCyber } = useTheme();
  const { setAppMode, triggerCopilotPrompt } = useAppMode();

  const { data: riskOverview } = useRiskOverview();
  const { data: riskRules, isLoading: rulesLoading } = useRiskRules();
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

  return (
    <>
      <div className="mx-auto flex w-full max-w-[1360px] flex-1 flex-col gap-5 px-4 py-5 pb-24 lg:px-6">
        {/* ── 1. UNIFIED RISK FIREWALL MASTER HERO ── */}
        <VoltCard voltBorder circuit spotlight className="p-5">
          <div className="flex flex-col justify-between gap-5 lg:flex-row lg:items-center">
            <div className="min-w-0 space-y-2">
              <div className="flex items-center gap-2">
                <span className={newEntriesBlocked ? "volt-led" : "volt-led-bull"} />
                <span className="volt-eyebrow">ACCOUNT RISK FIREWALL · UNIFIED CONTROL</span>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <h1 className="font-display text-[24px] font-extrabold tracking-tight text-text">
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
                    {newEntriesBlocked ? `活跃锁 ${Math.max(1, activeLocks.length)} 项` : "入场许可正常"}
                  </span>
                </span>
              </div>
              <p className="max-w-2xl text-[12.5px] leading-relaxed text-text-2">
                全局账户防火墙在系统底层统一拦截超限开仓、连亏失控与极端回撤。你可在此直接调整核心 4 项红线，或随时交给右下角 AI 管家审批变更。
              </p>
            </div>

            {/* Master Controls */}
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <VoltButton
                size="md"
                variant={newEntriesBlocked ? "primary" : "secondary"}
                icon={newEntriesBlocked ? <Unlock /> : <Lock />}
                loading={blockEntries.isPending || unblockEntries.isPending}
                onClick={() => void handleToggleBlock()}
              >
                {newEntriesBlocked ? "解除禁止开新仓" : "禁止开新仓"}
              </VoltButton>

              <VoltButton
                size="md"
                variant="danger"
                icon={<OctagonAlert />}
                onClick={() => setShowEmergency(true)}
              >
                紧急停止熔断
              </VoltButton>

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
        </VoltCard>

        {/* ── 2. CORE 4 RISK THRESHOLDS (SINGLE COHESIVE PANEL) ── */}
        <VoltCard className="p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <VoltCardTitle icon={<Shield />}>核心风控红线（租户全局生效）</VoltCardTitle>
              <p className="mt-1 text-[12px] text-text-3">
                触发任一红线后自动熔断新开仓，已开持仓继续受止损保护。
              </p>
            </div>

            <div className="flex items-center gap-2">
              {dirty && (
                <VoltButton size="sm" variant="ghost" icon={<RotateCcw />} onClick={handleResetDraft}>
                  重置
                </VoltButton>
              )}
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
                hint: "策略连续止损达到该次数时暂停自动入场",
                onChange: (v: number) => {
                  setConsecLosses(Math.round(v));
                  setDirty(true);
                },
              },
            ].map((item) => {
              const pct = Math.min(100, Math.max(4, ((item.value - item.min) / (item.max - item.min)) * 100));
              return (
                <div
                  key={item.code}
                  className={cn("border border-border bg-surface/65 p-4", fieldBoxRadius)}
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
                          "w-20 border border-border bg-card px-2.5 py-1 text-right font-mono text-[14px] font-extrabold text-accent-text tnum focus:border-accent focus:outline-none",
                          isCyber ? "rounded-[2px]" : "rounded-[7px]"
                        )}
                      />
                      <span className="font-mono text-[12px] font-semibold text-text-3">
                        {item.unit}
                      </span>
                    </div>
                  </div>

                  <div className="mt-3.5">
                    <input
                      type="range"
                      min={item.min}
                      max={item.max}
                      step={item.step}
                      value={item.value}
                      onChange={(e) => item.onChange(Number(e.target.value))}
                      className="h-1.5 w-full cursor-pointer accent-[var(--accent)]"
                    />
                    <div className="volt-bar mt-1.5">
                      <i className="volt-bar-fill" style={{ width: `${pct}%` }} />
                    </div>
                  </div>

                  <p className="mt-2 text-[11.5px] text-text-3">{item.hint}</p>
                </div>
              );
            })}
          </div>
        </VoltCard>

        {/* ── 3. LIVE PROTECTION TELEMETRY & PRO ESCALATION ── */}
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
              <span className="flex items-center gap-2">
                <span className="volt-led-bull" />
                <span>所有账户级防火墙与止损防线均处于正常绿灯状态，无活跃熔断锁。</span>
              </span>
              <span className="text-[11px] text-bull">OK</span>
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
                    <div className="min-w-0">
                      <div className="truncate font-semibold text-text">{g.label}</div>
                      <div className="text-[10px] text-text-3 tnum">
                        当前 {g.current_value} / 上限 {g.limit_value}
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
                  <span className="truncate font-semibold">
                    {String(lk.reason || lk.lock_type || "MANUAL_BLOCK")}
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
