import type { RiskGuard } from "./types";

/**
 * `emergency_locked` is tri-state on the wire: `true` / `false` / `null`. `null` means the
 * firewall state could not be read, and an unloaded payload is `undefined` — neither may be
 * collapsed into "not locked", or the UI claims a clear guard it never confirmed.
 */
export type EntryLockState = "blocked" | "clear" | "unknown";

/** The only account states that permit new entries; every other value means the firewall rejects orders. */
const PERMISSIVE_ACCOUNT_STATES = new Set(["allow", "normal"]);

export function isAccountStateBlocked(accountState: string | null | undefined): boolean {
  const s = String(accountState ?? "").trim().toLowerCase();
  return s.length > 0 && !PERMISSIVE_ACCOUNT_STATES.has(s);
}

export function hasBlockingReasonCode(reasonCodes: string[] | null | undefined): boolean {
  return (reasonCodes ?? []).some((c) => {
    const s = String(c ?? "").toLowerCase();
    return s.includes("block") || s.includes("kill_switch");
  });
}

/**
 * The single definition of "new entries are blocked". Every surface that reports an entry lock must
 * call this, or two pages can disagree about the same account.
 */
export function entryLockState({
  emergencyLocked,
  activeLockCount,
  externalBlocked,
  accountState,
  reasonCodes,
}: {
  emergencyLocked: boolean | null | undefined;
  activeLockCount?: number | null;
  externalBlocked?: boolean | null;
  accountState?: string | null;
  reasonCodes?: string[] | null;
}): EntryLockState {
  if (
    externalBlocked === true ||
    (activeLockCount ?? 0) > 0 ||
    emergencyLocked === true ||
    isAccountStateBlocked(accountState) ||
    hasBlockingReasonCode(reasonCodes)
  ) {
    return "blocked";
  }
  return emergencyLocked === false ? "clear" : "unknown";
}

/** Highest share of any guard budget already consumed, in 0..100. Null when nothing is measurable. */
export function guardConsumptionPct(guards: RiskGuard[] | null | undefined): number | null {
  const ratios = (guards ?? [])
    .filter((g) => g.current_value != null && Number.isFinite(g.current_value) && g.limit_value > 0)
    .map((g) => (g.current_value as number) / g.limit_value);
  if (ratios.length === 0) return null;
  return Math.max(0, ...ratios) * 100;
}

// Loss guards are fractions of account equity; the consecutive-loss guard is a trade count.
const FRACTION_GUARD_KEYS = new Set(["daily_loss", "weekly_loss"]);

function guardNumber(value: number | null, asFraction: boolean): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return asFraction ? `${(value * 100).toFixed(2)}%` : `${Math.round(value)}`;
}

export function formatGuardReading(guard: RiskGuard): string {
  const asFraction = FRACTION_GUARD_KEYS.has(guard.key);
  const limit = guardNumber(guard.limit_value, asFraction);
  return `当前 ${guardNumber(guard.current_value, asFraction)} / 上限 ${limit}${asFraction ? "" : " 笔"}`;
}

export function formatGuardPair(guard: RiskGuard): string {
  const asFraction = FRACTION_GUARD_KEYS.has(guard.key);
  const limit = guardNumber(guard.limit_value, asFraction);
  return `${guardNumber(guard.current_value, asFraction)} / ${limit}${asFraction ? "" : " 笔"}`;
}

export function guardStatusLabel(status: string | null | undefined): string {
  const s = String(status ?? "").toLowerCase();
  if (s === "healthy" || s === "ok" || s === "normal") return "安全";
  if (s === "warning") return "接近上限";
  if (s === "unavailable" || s === "unknown") return "不可测";
  return status || "未知";
}

export function isGuardHealthy(status: string | null | undefined): boolean {
  const s = String(status ?? "").toLowerCase();
  return s === "healthy" || s === "ok" || s === "normal";
}

export function isGuardMeasurable(guard: RiskGuard): boolean {
  return String(guard.status ?? "").toLowerCase() !== "unavailable" && guard.current_value != null;
}

/**
 * A budget may only be displayed by a surface that can see it enforced. When any guard is
 * unmeasurable the firewall enforces none of them, so a dollar or percentage figure would
 * advertise a limit that nothing checks.
 */
export function isBudgetVerified(guards: RiskGuard[] | null | undefined): boolean {
  return (guards?.length ?? 0) > 0 && (guards as RiskGuard[]).every(isGuardMeasurable);
}

/** Firewall reason codes that refuse new entries. An unmapped code is shown verbatim, never guessed. */
const ENTRY_LOCK_REASON_LABELS: Record<string, string> = {
  manual_block_active: "已手动禁止开新仓",
  kill_switch_active: "账户熔断开关已触发",
  account_equity_unavailable: "账户权益未同步，亏损预算无法校验",
  daily_pnl_unavailable: "当日已实现盈亏未同步，日亏预算无法校验",
  weekly_pnl_unavailable: "本周已实现盈亏未同步，周亏预算无法校验",
  consecutive_losses_unavailable: "连续亏损次数未同步，连亏上限无法校验",
  risk_state_stale: "风控读数已过期，亏损预算无法校验",
  risk_policy_unavailable: "风控限额读取失败，无法确认应执行的上限",
  account_risk_unverified: "该账户从未上报已实现盈亏，亏损预算无法校验",
  daily_loss_limit_reached: "已达单日最大亏损上限",
  weekly_loss_limit_reached: "已达每周最大亏损上限",
  consecutive_loss_limit_reached: "已达连续亏损熔断笔数",
};

export function entryLockReasonLabel(code: string | null | undefined): string {
  const s = String(code ?? "").trim();
  if (!s) return "原因未返回";
  return ENTRY_LOCK_REASON_LABELS[s.toLowerCase()] ?? s;
}

/** Non-firewall codes the global status probe publishes next to the firewall ones. */
const SYSTEM_EVENT_REASON_LABELS: Record<string, string> = {
  redis_degraded_in_memory: "Redis 不可用，运行时状态已降级为进程内存",
  fast_track_unavailable: "快车道延迟探测失败",
  freqtrade_unavailable: "Freqtrade 托管通道未连接",
};

/** Global status event label. An unmapped code is shown verbatim, never guessed. */
export function globalEventReasonLabel(code: string | null | undefined): string {
  const s = String(code ?? "").trim();
  if (!s) return "原因未返回";
  const key = s.toLowerCase();
  return SYSTEM_EVENT_REASON_LABELS[key] ?? ENTRY_LOCK_REASON_LABELS[key] ?? s;
}

/** Where an operator can act on a global event: infrastructure codes are fixed in settings, not in risk. */
export function globalEventActionHref(code: string | null | undefined): string {
  const key = String(code ?? "").trim().toLowerCase();
  return key in SYSTEM_EVENT_REASON_LABELS ? "/settings?tab=connections" : "/trade?tab=risk";
}

/**
 * How old a refused snapshot is, or "" when the refusal is not about staleness. The firewall
 * drops a snapshot it cannot prove recent, so the operator needs the age to tell "the sync is
 * slow" apart from "the sync has been down for hours".
 */
export function staleSnapshotAgeLabel(
  code: string | null | undefined,
  stateAgeS: number | null | undefined,
): string {
  if (String(code ?? "").trim().toLowerCase() !== "risk_state_stale") return "";
  if (stateAgeS == null || !Number.isFinite(stateAgeS)) return "（读数无时间戳）";
  if (stateAgeS < 60) return "（读数刚刚过期）";
  if (stateAgeS < 3600) return `（读数来自 ${Math.round(stateAgeS / 60)} 分钟前）`;
  return `（读数来自 ${(stateAgeS / 3600).toFixed(1)} 小时前）`;
}

export type GlobalRiskState = "normal" | "restricted" | "blocked" | "unknown";

const NORMAL_RISK_STATES = new Set(["normal", "allow", "healthy", "ok"]);
const RESTRICTED_RISK_STATES = new Set(["restricted", "warning"]);
const UNKNOWN_RISK_STATES = new Set(["", "unknown", "data_source_unavailable"]);

/**
 * The single classification of a global risk state. An absent or unreadable state is
 * "unknown" — never "normal", or a surface claims a clear guard nobody confirmed.
 */
export function globalRiskState(raw: string | null | undefined): GlobalRiskState {
  const s = String(raw ?? "").trim().toLowerCase();
  if (UNKNOWN_RISK_STATES.has(s)) return "unknown";
  if (NORMAL_RISK_STATES.has(s)) return "normal";
  if (RESTRICTED_RISK_STATES.has(s)) return "restricted";
  return "blocked";
}
