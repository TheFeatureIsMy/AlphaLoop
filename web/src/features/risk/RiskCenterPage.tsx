import { useEffect, useRef, useState } from "react";
import { Shield, ShieldAlert, Zap } from "lucide-react";
import { EmptyState } from "@/components/shell/EmptyState";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { WorkbenchFrame } from "@/components/shell/WorkbenchSection";
import { FadeIn } from "@/components/effects/FadeIn";
import { AnimatedNumber } from "@/components/clarity/MotionPrimitives";
import { CorrelationMatrixCard } from "@/features/trade/TradeReviewPanel";
import { useActiveContext } from "@/lib/activeContext";
import { dailyLossRemainingPct } from "@/lib/dashboard";
import {
  useDashboard,
  useRiskOverview,
  useRiskRules,
  useStopProtection,
  useUpdateRiskRules,
} from "@/lib/hooks";
import { formatStatusCn } from "@/lib/format";
import {
  entryLockReasonLabel,
  entryLockState,
  guardConsumptionPct,
  formatGuardPair,
  isBudgetVerified,
  isGuardMeasurable,
  staleSnapshotAgeLabel,
} from "@/lib/guardState";
import { useCopilotState } from "@/lib/copilotHooks";
import { useJournalOverview } from "@/lib/v3Hooks";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

const fmt2 = (v: number) =>
  v.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function guardTone(status: string): string {
  const k = status.toLowerCase();
  if (k === "healthy" || k === "ok" || k === "normal") return "var(--bull)";
  if (k === "warning") return "var(--warn)";
  // An unmeasurable guard is a gap in telemetry, not a loss; painting it red would claim a
  // breach nobody measured.
  if (k === "unavailable" || k === "unknown" || k === "unmeasured") return "var(--text-3)";
  return "var(--bear)";
}

/** `on` = the defense is verified and quiet, `off` = it is engaged or has a gap, `unknown` = unmeasured, `na` = nothing to check. */
type TierState = "on" | "off" | "unknown" | "na";

interface RiskFormState {
  daily_loss_limit: string;
  weekly_loss_limit: string;
  consecutive_losses_limit: string;
  max_drawdown: string;
  correlation_threshold: string;
  kill_switch_active: boolean;
}

const RISK_FIELDS: {
  key: keyof Omit<RiskFormState, "kill_switch_active">;
  label: string;
  unit: string;
  hint: string;
  step: number;
  max?: number;
}[] = [
  // A percentage is stored as a fraction, so a value above 100 would come back 100x
  // smaller than what was typed — the cap keeps the saved number and the enforced one equal.
  { key: "daily_loss_limit", label: "日亏损限制", unit: "%", hint: "单日累计亏损达到该百分比即锁定开仓", step: 0.5, max: 100 },
  { key: "weekly_loss_limit", label: "周亏损限制", unit: "%", hint: "单周累计亏损达到该百分比即锁定开仓", step: 1, max: 100 },
  { key: "consecutive_losses_limit", label: "连续亏损限制", unit: "次", hint: "连续亏损次数达到该值触发保护", step: 1 },
  { key: "max_drawdown", label: "最大回撤限制", unit: "%", hint: "仅记录：防火墙不校验该值，不会因权益回撤拦截开仓", step: 1, max: 100 },
  {
    key: "correlation_threshold",
    label: "相关性阈值",
    unit: "",
    hint: "在跑持仓的 30 日收益相关性达到该值时，在相关性矩阵中标红提示（仅提示，不拦截开仓）",
    step: 0.05,
    max: 1,
  },
];

function toDisplayPct(v: number | undefined, isPctField: boolean): string {
  const n = Number(v ?? 0);
  if (!isPctField) return String(n);
  return String(Number(n.toFixed(2)));
}

/** A threshold the firewall can enforce; anything else must never be written. */
function parseThreshold(raw: string, integer: boolean, max?: number): number | null {
  const text = raw.trim();
  if (text === "") return null;
  const n = Number(text);
  if (!Number.isFinite(n) || n <= 0) return null;
  if (integer && !Number.isInteger(n)) return null;
  if (max != null && n > max) return null;
  return n;
}

function RiskParamsSection() {
  const { notify } = useToast();
  const { data: rules } = useRiskRules();
  const update = useUpdateRiskRules();
  const { data: corrOverview } = useJournalOverview("all");
  const [form, setForm] = useState<RiskFormState | null>(null);
  const [saved, setSaved] = useState(false);
  const [confirmOff, setConfirmOff] = useState(false);
  // The kill switch persists on its own, so its refetch must not discard threshold edits.
  const editedRef = useRef(false);

  useEffect(() => {
    if (!rules) return;
    const fromRules: RiskFormState = {
      daily_loss_limit: toDisplayPct(rules.daily_loss_limit, true),
      weekly_loss_limit: toDisplayPct(rules.weekly_loss_limit, true),
      consecutive_losses_limit: String(rules.consecutive_losses_limit ?? 0),
      max_drawdown: toDisplayPct(rules.max_drawdown, true),
      correlation_threshold: String(rules.correlation_threshold ?? 0),
      kill_switch_active: Boolean(rules.kill_switch?.active),
    };
    setForm((prev) => (prev && editedRef.current ? { ...prev, kill_switch_active: fromRules.kill_switch_active } : fromRules));
  }, [rules]);

  useEffect(() => {
    if (!confirmOff) return;
    const t = window.setTimeout(() => setConfirmOff(false), 4000);
    return () => window.clearTimeout(t);
  }, [confirmOff]);

  if (!rules || !form) {
    return (
      <VoltCard className="space-y-3 p-5">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-10 animate-pulse rounded-lg bg-surface" style={{ opacity: 1 - i * 0.15 }} />
        ))}
      </VoltCard>
    );
  }

  const dirty =
    form.daily_loss_limit !== toDisplayPct(rules.daily_loss_limit, true) ||
    form.weekly_loss_limit !== toDisplayPct(rules.weekly_loss_limit, true) ||
    form.consecutive_losses_limit !== String(rules.consecutive_losses_limit ?? 0) ||
    form.max_drawdown !== toDisplayPct(rules.max_drawdown, true) ||
    form.correlation_threshold !== String(rules.correlation_threshold ?? 0);

  const parsed = {
    daily_loss_limit: parseThreshold(form.daily_loss_limit, false, 100),
    weekly_loss_limit: parseThreshold(form.weekly_loss_limit, false, 100),
    consecutive_losses_limit: parseThreshold(form.consecutive_losses_limit, true),
    max_drawdown: parseThreshold(form.max_drawdown, false, 100),
    correlation_threshold: parseThreshold(form.correlation_threshold, false, 1),
  };
  const invalidKeys = RISK_FIELDS.filter((f) => parsed[f.key] === null).map((f) => f.key);
  const enforced = rules.enforced;
  const enforcedMismatch =
    enforced != null &&
    (Math.abs(enforced.daily_loss_limit - rules.daily_loss_limit) > 1e-9 ||
      Math.abs(enforced.weekly_loss_limit - rules.weekly_loss_limit) > 1e-9 ||
      enforced.consecutive_losses_limit !== rules.consecutive_losses_limit);
  // |ρ| never exceeds 1, so a stored threshold outside (0, 1] can never be crossed; the
  // matrix falls back to the default and says so.
  const corrOutOfRange = !(rules.correlation_threshold > 0 && rules.correlation_threshold <= 1);
  const effectiveCorrThreshold = corrOverview?.correlation?.threshold;

  const save = () => {
    if (invalidKeys.length > 0) {
      notify("阈值未填写正确", "所有阈值都必须为正数，未保存任何修改", "bear");
      return;
    }
    setSaved(false);
    update.mutate(
      {
        daily_loss_limit: parsed.daily_loss_limit as number,
        weekly_loss_limit: parsed.weekly_loss_limit as number,
        consecutive_losses_limit: parsed.consecutive_losses_limit as number,
        max_drawdown: parsed.max_drawdown as number,
        correlation_threshold: parsed.correlation_threshold as number,
      },
      {
        onSuccess: () => {
          editedRef.current = false;
          setSaved(true);
          notify("风控阈值已更新", "新门禁规则已实时生效", "bull");
          window.setTimeout(() => setSaved(false), 2000);
        },
        onError: (e) => notify("保存风控规则失败", e instanceof Error ? e.message : "请检查权限或参数", "bear"),
      },
    );
  };

  // An emergency control must not wait behind an unrelated Save button.
  const toggleKillSwitch = (next: boolean) => {
    setForm((f) => (f ? { ...f, kill_switch_active: next } : f));
    update.mutate(
      { kill_switch_active: next },
      {
        onSuccess: () =>
          notify(
            next ? "Kill Switch 已激活" : "Kill Switch 已解除",
            next ? "所有新开仓意图已被拦截" : "新开仓已恢复，请确认账户风险",
            next ? "bull" : "amber",
          ),
        onError: (e) => {
          setForm((f) => (f ? { ...f, kill_switch_active: !next } : f));
          notify("Kill Switch 切换失败", e instanceof Error ? e.message : "请检查权限", "bear");
        },
      },
    );
  };

  return (
    <VoltCard className="p-5">
      <div className="flex items-center justify-between border-b border-border pb-3">
        <div className="text-[13px] font-semibold text-text">风控门禁阈值（实时生效）</div>
        <VoltButton
          size="sm"
          variant={saved ? "secondary" : "primary"}
          disabled={!dirty || invalidKeys.length > 0 || update.isPending}
          onClick={save}
        >
          {update.isPending ? "保存中…" : saved ? "已保存" : "保存修改"}
        </VoltButton>
      </div>
      {enforcedMismatch && enforced && (
        <div className="mt-3 rounded-xl border border-warn/40 bg-warn/10 px-3 py-2 text-[12px] leading-relaxed text-warn">
          已保存的阈值无效（必须为正数），系统当前按默认值执行：日亏 {Number(enforced.daily_loss_limit.toFixed(2))}% · 周亏{" "}
          {Number(enforced.weekly_loss_limit.toFixed(2))}% · 连亏 {enforced.consecutive_losses_limit} 次。请修正后重新保存。
        </div>
      )}
      {corrOutOfRange && (
        <div className="mt-3 rounded-xl border border-warn/40 bg-warn/10 px-3 py-2 text-[12px] leading-relaxed text-warn">
          已保存的相关性阈值超出 0–1 区间（|ρ| 不会超过 1），相关性矩阵当前按默认值
          {effectiveCorrThreshold != null ? ` ${effectiveCorrThreshold.toFixed(2)} ` : ""}判定高相关。请修正后重新保存。
        </div>
      )}
      <div className="mt-4 space-y-3.5">
        {RISK_FIELDS.map((f) => {
          const invalid = invalidKeys.includes(f.key);
          return (
            <div key={f.key} className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium text-text">{f.label}</div>
                <div className="mt-0.5 text-[11.5px] text-text-3">{f.hint}</div>
                {invalid && (
                  <div className="mt-0.5 text-[11.5px] text-bear">
                    {f.max != null
                      ? `必须大于 0 且不超过 ${f.max}${f.unit}`
                      : f.key === "consecutive_losses_limit"
                        ? "必须为正整数"
                        : "必须为正数"}
                  </div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <input
                  type="number"
                  step={f.step}
                  min={f.key === "consecutive_losses_limit" ? 1 : undefined}
                  max={f.max}
                  aria-invalid={invalid}
                  value={form[f.key]}
                  onChange={(e) => {
                    editedRef.current = true;
                    setForm({ ...form, [f.key]: e.target.value });
                  }}
                  className={cn(
                    "tnum w-24 rounded-xl border bg-surface px-3 py-1.5 text-right font-mono text-[13px] font-semibold text-text focus:bg-card",
                    invalid ? "border-bear focus:border-bear" : "border-border focus:border-accent"
                  )}
                />
                {f.unit && <span className="w-5 text-[12px] text-text-3">{f.unit}</span>}
              </div>
            </div>
          );
        })}
        <div className="flex items-center justify-between border-t border-border pt-3.5">
          <div>
            <div className="text-[13px] font-medium text-text">Kill Switch</div>
            <div className="mt-0.5 text-[11.5px] text-text-3">
              {confirmOff
                ? "再次点击确认解除，解除后新开仓立即恢复"
                : "激活后立即拦截所有新开仓意图（切换即生效，无需保存）"}
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={form.kill_switch_active}
            aria-busy={update.isPending}
            aria-label="Kill Switch 紧急熔断开关"
            disabled={update.isPending}
            onClick={() => {
              if (form.kill_switch_active && !confirmOff) {
                setConfirmOff(true);
                return;
              }
              setConfirmOff(false);
              toggleKillSwitch(!form.kill_switch_active);
            }}
            className={cn(
              "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors disabled:opacity-60",
              form.kill_switch_active
                ? "border-danger bg-danger"
                : "border-border bg-surface"
            )}
          >
            <span
              className={cn(
                "inline-block size-4 rounded-full bg-white shadow-sm transition-transform",
                form.kill_switch_active ? "translate-x-5" : "translate-x-1"
              )}
            />
          </button>
        </div>
      </div>
    </VoltCard>
  );
}

export default function RiskCenterPage() {
  const { data } = useRiskOverview();
  const { data: dash } = useDashboard();
  const { accountMode } = useActiveContext();
  const journalMode = accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";
  const { data: journal } = useJournalOverview(journalMode, { includeCorrelation: false });

  const dailyLeft = dailyLossRemainingPct(dash);
  const guards = data?.guards ?? [];
  const exposure = guardConsumptionPct(guards);
  // A drawdown needs a measured peak: the ledger flags an unmeasured one instead of publishing 0.
  const portfolioDrawdownPct =
    journal?.summary.drawdown_known === false ? null : journal?.summary.max_drawdown_pct ?? null;
  const warnGuardCount = guards.filter((g) => g.status !== "healthy" && g.status !== "normal").length;

  const { data: copilotState } = useCopilotState();
  const lockState = entryLockState({
    emergencyLocked: data?.emergency_locked,
    activeLockCount: data?.active_locks?.length,
    externalBlocked: copilotState?.risk_summary.new_entries_blocked,
    accountState: data?.account_state,
    reasonCodes: data?.reason_codes,
  });
  // Entries refused without an operator lock: a guard that failed closed or a breached limit.
  const guardLocked = lockState === "blocked" && (data?.active_locks.length ?? 0) === 0;
  const lockReason = data?.reason_codes?.length
    ? entryLockReasonLabel(data.reason_codes[0])
    : copilotState?.risk_summary.new_entries_blocked === true
      ? "AI 副驾已禁止开新仓"
      : "防火墙拒绝开仓";

  // L1/L3 must come from their own telemetry. Inferring them from the account state would claim
  // a per-trade stop or a correlation mutex that this page never measured.
  const { data: stops } = useStopProtection();
  const { data: corrOverview } = useJournalOverview("all");
  const correlation = corrOverview?.correlation;
  const unprotectedPositions = (stops?.positions ?? []).filter(
    (p) => p.stops.exchange_protective_stop == null,
  ).length;
  const l1State: TierState =
    stops == null || stops.state === "data_source_unavailable"
      ? "unknown"
      : stops.state !== "healthy" || unprotectedPositions > 0
        ? "off"
        : "on";
  const l3State: TierState =
    correlation == null
      ? "unknown"
      : // An empty pair list only means "no correlated positions" when a matrix exists.
        correlation.measured === false || correlation.matrix.length < 2
        ? correlation.state === "insufficient_positions"
          ? "na"
          : "unknown"
        : correlation.high_correlation_pairs.length > 0
          ? "off"
          : "on";

  const exposureTone =
    exposure == null ? "var(--text-3)" : exposure >= 85 ? "var(--bear)" : exposure >= 50 ? "var(--warn)" : "var(--bull)";
  // Entries are permitted while no guard can be evaluated: the configured loss limits are
  // then not enforced at all, which the operator must be told rather than left to infer
  // from three "不可测" chips.
  const limitsUnenforced =
    lockState === "clear" && (data?.guards?.length ?? 0) > 0 && !isBudgetVerified(data?.guards);

  return (
    <WorkbenchFrame>
      {/* 风险水位 + 纵深防线矩阵 */}
      <FadeIn index={1}>
        <div className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-2">
          <VoltCard className="flex h-full flex-col justify-between p-5">
            <div>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-surface px-3 py-1 text-[11.5px] font-semibold text-text-2">
                <span className="size-1.5 rounded-full" style={{ background: exposureTone }} />
                全局风险水位
              </span>
              <div className="mt-4 flex items-baseline gap-1.5">
                {exposure == null ? (
                  <span className="font-display text-[26px] font-bold leading-none tracking-[-0.02em] text-text-2">
                    不可测
                  </span>
                ) : (
                  <>
                    <AnimatedNumber
                      value={exposure}
                      decimals={0}
                      className="font-display text-[42px] font-bold leading-none tracking-[-0.03em] text-text"
                    />
                    <span className="font-display text-[18px] font-semibold text-text-3">%</span>
                  </>
                )}
              </div>
              {exposure == null && (
                <p className="mt-2 text-[11.5px] leading-relaxed text-text-3">
                  {guards.length === 0
                    ? "风控总览尚未返回防线读数，水位无法计算。"
                    : "所有防线暂无可用读数，水位无法计算；不可测不等于安全。"}
                </p>
              )}
            </div>
            <div className="mt-5">
              <div className="h-2.5 overflow-hidden rounded-full bg-surface">
                <div
                  className="h-full rounded-full transition-[width] duration-500"
                  style={{ width: `${Math.min(exposure ?? 0, 100)}%`, background: exposureTone }}
                />
              </div>
              <div className="mt-1.5 flex font-mono text-[11px] text-text-3">
                <span className="w-1/3">0% 安全</span>
                <span className="w-1/3 text-center">50% 关注</span>
                <span className="w-1/3 text-right font-semibold text-warn">85% 触发</span>
              </div>
            </div>
          </VoltCard>

          <VoltCard className="h-full p-5">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-text">
              <Shield className="size-4 text-accent-text" />
              L1–L4 纵深防线与核心水位
            </div>
            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[
                {
                  lv: "L1",
                  name: "单笔止损",
                  state: l1State,
                  note:
                    l1State === "unknown"
                      ? "待确认"
                      : unprotectedPositions > 0
                        ? `${unprotectedPositions} 笔无保护止损`
                        : stops?.state === "healthy"
                          ? "止损已挂"
                          : "止损存在偏差",
                  hint: "每个持仓是否都已挂上交易所保护止损",
                },
                {
                  lv: "L2",
                  name: "日/周熔断",
                  state: (dailyLeft == null ? "unknown" : dailyLeft > 10 ? "on" : "off") as TierState,
                  note: dailyLeft == null ? "待确认" : `日损余量 ${dailyLeft.toFixed(1)}%`,
                  hint: "按当日已实现盈亏折算的日亏预算余量",
                },
                {
                  lv: "L3",
                  name: "相关性监测",
                  state: l3State,
                  note:
                    l3State === "unknown"
                      ? "待确认"
                      : l3State === "na"
                        ? "持仓不足 2 只"
                        : `${correlation?.high_correlation_pairs.length ?? 0} 组高相关`,
                  hint: "在跑持仓中是否存在超过阈值的同向高相关组合；仅检测提示，不拦截开仓",
                },
                {
                  lv: "L4",
                  name: "总闸门",
                  state: (lockState === "clear" ? "on" : lockState === "blocked" ? "off" : "unknown") as TierState,
                  note:
                    lockState === "clear"
                      ? "允许开仓"
                      : lockState === "blocked"
                        ? "已拦截"
                        : "待确认",
                  hint: "防火墙当前是否允许新开仓",
                },
              ].map((tier) => (
                <div
                  key={tier.lv}
                  title={tier.hint}
                  className={cn(
                    "flex flex-col gap-0.5 rounded-xl border px-3 py-2",
                    tier.state === "on"
                      ? "border-bull/30 bg-bull-soft/60 text-bull"
                      : tier.state === "off"
                        ? "border-bear/35 bg-bear-soft text-bear"
                        : tier.state === "na"
                          ? "border-border bg-surface text-text-3"
                          : "border-warn/35 bg-warn/10 text-warn",
                  )}
                >
                  <div className="flex items-center justify-between font-mono text-[11px] font-bold">
                    <span>{tier.lv}</span>
                    <span
                      className={cn(
                        "size-1.5 rounded-full",
                        tier.state === "on"
                          ? "bg-bull"
                          : tier.state === "off"
                            ? "bg-bear"
                            : tier.state === "na"
                              ? "bg-text-3"
                              : "bg-warn",
                      )}
                    />
                  </div>
                  <span className="truncate text-[11px] text-text-2">{tier.name}</span>
                  <span
                    className={cn(
                      "truncate font-mono text-[10px]",
                      tier.state === "on"
                        ? "text-bull"
                        : tier.state === "off"
                          ? "text-bear"
                          : tier.state === "na"
                            ? "text-text-3"
                            : "text-warn",
                    )}
                  >
                    {tier.note}
                  </span>
                </div>
              ))}
            </div>
            <div className="mt-4 grid grid-cols-2 gap-3 border-t border-border pt-4 sm:grid-cols-4">
              {[
                {
                  k: "组合最大回撤",
                  v:
                    portfolioDrawdownPct == null
                      ? "—"
                      : Math.abs(portfolioDrawdownPct) < 0.005
                        ? "0.00%"
                        : `-${fmt2(Math.abs(portfolioDrawdownPct))}%`,
                  c:
                    portfolioDrawdownPct == null || Math.abs(portfolioDrawdownPct) < 0.005
                      ? "var(--text-3)"
                      : "var(--bear)",
                  hint: portfolioDrawdownPct == null ? "账本未测得组合回撤峰值" : undefined,
                },
                {
                  k: "距日损熔断",
                  v: dailyLeft == null ? "—" : `${fmt2(dailyLeft)}%`,
                  c: dailyLeft == null ? "var(--text-3)" : dailyLeft < 30 ? "var(--warn)" : "var(--text)",
                  hint: dailyLeft == null ? "风控日损预算未配置或不可用" : undefined,
                },
                {
                  k: "活跃锁 / 拦截",
                  v:
                    data == null
                      ? "—"
                      : guardLocked && data.active_locks.length === 0
                        ? "拦截中"
                        : `${data.active_locks.length}`,
                  c:
                    data == null
                      ? "var(--text-3)"
                      : guardLocked || data.active_locks.length > 0
                        ? "var(--bear)"
                        : "var(--text)",
                  hint: data == null ? "风控总览不可用" : undefined,
                },
                {
                  k: "守卫告警",
                  v: data == null ? "—" : `${warnGuardCount}`,
                  c: data == null || warnGuardCount === 0 ? "var(--text-3)" : "var(--warn)",
                  hint: data == null ? "风控总览不可用" : undefined,
                },
              ].map((it) => (
                <div key={it.k}>
                  <div className="text-[11px] text-text-3">{it.k}</div>
                  <div
                    className="tnum mt-0.5 font-display text-[18px] font-bold"
                    style={{ color: it.c }}
                    title={it.hint}
                  >
                    {it.v}
                  </div>
                </div>
              ))}
            </div>
          </VoltCard>
        </div>
      </FadeIn>

      {/* 风控守卫网格 */}
      <FadeIn index={2}>
        <VoltCard className="p-5">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-text">
            <ShieldAlert className="size-4 text-accent-text" />
            风控守卫维度 ({data == null ? "不可用" : data.guards.length})
          </div>
          {limitsUnenforced && (
            <div className="mt-3 rounded-xl border border-warn/35 bg-warn/10 px-3.5 py-2.5">
              <div className="text-[12.5px] font-semibold text-warn">亏损限额当前未生效</div>
              <div className="mt-0.5 text-[11.5px] text-text-2">
                该账户没有已实现盈亏数据源，防火墙无法校验日亏损、周亏损与连续亏损上限；新开仓不受这三项限额约束，仅受手动封锁与熔断开关约束。
              </div>
            </div>
          )}
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(data?.guards ?? []).map((g) => {
              const measurable = isGuardMeasurable(g);
              const used = measurable && g.limit_value > 0 ? Math.min((g.current_value as number) / g.limit_value, 1) : null;
              const tone = guardTone(g.status);
              return (
                <div key={g.key} className="rounded-xl border border-border bg-surface/60 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-semibold text-text">
                      {g.label || (g as unknown as { name?: string }).name || g.key}
                    </span>
                    <span
                      className="rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
                      style={{ color: tone, background: `color-mix(in srgb, ${tone} 12%, transparent)` }}
                    >
                      {formatStatusCn(g.status)}
                    </span>
                  </div>
                  <div className="tnum mt-2 font-mono text-[13px] text-text-2">{formatGuardPair(g)}</div>
                  <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-card">
                    <div
                      className="h-full rounded-full transition-[width] duration-500"
                      style={{ width: `${used == null ? 0 : used * 100}%`, background: tone }}
                    />
                  </div>
                  {used == null && (
                    <div className="mt-1.5 text-[11px] text-text-3">该防线暂无可用读数，水位不可测。</div>
                  )}
                </div>
              );
            })}
            {(data?.guards ?? []).length === 0 && (
              <div className="col-span-full">
                <EmptyState
                  compact
                  icon={<Shield />}
                  title={data == null ? "守卫水位待确认" : "暂无守卫数据"}
                  description={
                    data == null
                      ? "风控总览尚未返回，守卫水位无法确认。"
                      : "风控引擎未配置任何守卫维度。"
                  }
                />
              </div>
            )}
          </div>
        </VoltCard>
      </FadeIn>

      {/* 拦截事件流 + 门禁参数微调 */}
      <FadeIn index={3}>
        <div className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-2">
          <VoltCard className="h-full p-5">
            <div className="flex items-center gap-2 border-b border-border pb-3 text-[13px] font-semibold text-text">
              <Zap className="size-4 text-accent-text" />
              活跃风控拦截 ({data == null ? "不可用" : data.active_locks.length + (guardLocked ? 1 : 0)})
            </div>
            {(data?.active_locks ?? []).length === 0 ? (
              <div className="mt-3 space-y-2">
                {guardLocked && (
                  <div className="rounded-xl border border-bear/35 bg-bear-soft px-3.5 py-2.5">
                    <div className="text-[12.5px] font-semibold text-bear">防火墙拒绝新开仓</div>
                    <div className="mt-0.5 text-[11.5px] text-text-2">
                      {lockReason}
                      {staleSnapshotAgeLabel(data?.reason_codes?.[0], data?.state_age_s)}
                      。未产生锁定事件，但准入被拒绝；数据恢复同步后防火墙会重新校验。
                    </div>
                  </div>
                )}
                <EmptyState
                  compact
                  icon={<Shield />}
                  title={
                    data == null
                      ? "拦截状态待确认"
                      : lockState === "unknown"
                        ? "拦截状态待确认"
                        : "当前无锁定事件"
                  }
                  description={
                    data == null
                      ? "风控总览尚未返回，无法确认是否存在活跃锁定。"
                      : lockState === "unknown"
                        ? "防火墙状态未能读取，无法确认是否存在活跃锁定。"
                        : "未检测到手动封锁或熔断锁。"
                  }
                />
              </div>
            ) : (
              <div className="mt-3 space-y-2">
                {data!.active_locks.map((l, i) => {
                  const rec = l as Record<string, unknown>;
                  const name = rec.strategy ?? rec.rule ?? rec.type ?? `拦截 #${i + 1}`;
                  const reason = rec.reason ?? rec.message ?? "触发风控限制";
                  return (
                    <div key={i} className="rounded-xl border border-bear/25 bg-bear-soft px-3.5 py-2.5">
                      <div className="text-[12.5px] font-semibold text-bear">{String(name)}</div>
                      <div className="mt-0.5 text-[11.5px] text-text-2">{String(reason)}</div>
                    </div>
                  );
                })}
              </div>
            )}
          </VoltCard>

          <RiskParamsSection />
        </div>
      </FadeIn>

      {/* 持仓相关性风控矩阵 (30D) — 与上方相关性阈值规则同屏联动 */}
      <FadeIn index={4}>
        <CorrelationMatrixCard />
      </FadeIn>
    </WorkbenchFrame>
  );
}
