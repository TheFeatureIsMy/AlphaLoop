import { formatStatusCn } from "@/lib/format";
import type { ReadinessCheck } from "@/lib/types";

const PASS_STATUSES = new Set(["healthy", "pass", "passed", "ok", "ready"]);

export function isReadinessCheckPassed(status?: string | null): boolean {
  if (!status) return false;
  return PASS_STATUSES.has(status.toLowerCase());
}

export interface ReadinessCounts {
  passed: number;
  total: number;
  pct: number;
  /** False when no gate list has been returned: the counts are unknown, never a measured zero. */
  known: boolean;
}

const UNKNOWN_COUNTS: ReadinessCounts = { passed: 0, total: 0, pct: 0, known: false };

export function countPassedReadinessChecks(checks: ReadinessCheck[] | undefined): ReadinessCounts {
  const list = Array.isArray(checks) ? checks : [];
  if (list.length === 0) return { ...UNKNOWN_COUNTS };
  const passed = list.filter((c) => isReadinessCheckPassed(c.status)).length;
  const total = list.length;
  return { passed, total, pct: Math.min(100, Math.round((passed / total) * 100)), known: true };
}

/**
 * Workspace payloads carry either a gate list or a `passed_count` / `total` pair. When neither is
 * present the counts are unknown, so the caller renders an unknown state instead of "0 / 11".
 */
export function countPassedReadinessSummary(summary: unknown): ReadinessCounts {
  const s = summary as { checks?: unknown; passed_count?: unknown; total?: unknown } | null | undefined;
  if (Array.isArray(s?.checks)) return countPassedReadinessChecks(s.checks as ReadinessCheck[]);
  const total = Number(s?.total);
  const passed = Number(s?.passed_count);
  if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(passed) || passed < 0) {
    return { ...UNKNOWN_COUNTS };
  }
  return { passed, total, pct: Math.min(100, Math.round((passed / total) * 100)), known: true };
}

/** "5 / 11" when the gate list is known; an explicit unknown marker otherwise. */
export function formatReadinessCounts(counts: ReadinessCounts): string {
  return counts.known ? `${counts.passed} / ${counts.total}` : "— / —";
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * A gate's `value` is a machine token — a strategy UUID, `draft`, `none`, `unconfigured`. A UUID
 * identifies nothing the operator can act on, so it is dropped and the caller falls back to the
 * localized status.
 */
export function readableCheckValue(value: string | null | undefined): string | null {
  if (!value) return null;
  const v = value.trim();
  if (!v || UUID_RE.test(v)) return null;
  const configured = /^configured \((\d+)\/(\d+) active\)$/i.exec(v);
  if (configured) return `已配置（${configured[1]}/${configured[2]} 可用）`;
  return formatStatusCn(v);
}

export type ReadinessTone = "bull" | "accent" | "warn" | "muted";

export interface ReadinessBadge {
  label: string;
  tone: ReadinessTone;
}

const LADDER_TONES: Record<string, ReadinessTone> = {
  not_live: "muted",
  needs_config: "warn",
  needs_validation: "warn",
  paper_passed: "accent",
  ready_for_live: "bull",
};

const TONE_CLASS: Record<ReadinessTone, string> = {
  bull: "bg-bull-soft text-bull",
  accent: "bg-accent-soft text-accent-text",
  warn: "bg-warn/12 text-warn",
  muted: "bg-surface text-text-3",
};

export function readinessToneClass(tone: ReadinessTone): string {
  return TONE_CLASS[tone];
}

/** The ladder rung as a display label; an unrecognised rung is unknown, never a raw enum. */
export function readinessLadderLabel(grand: string | null | undefined): string {
  const key = String(grand ?? "").trim();
  return key in LADDER_TONES ? formatStatusCn(key) : "未确认";
}

/**
 * The badge must never disagree with the permission the API grants. `state` is a legacy token
 * (`NOT_READY | PAPER_ONLY | LIVE_SMALL_READY | LIVE_READY`) that never equals `"READY"`, and
 * "every check passed" is not "live may start": a risk lock or an unavailable emergency stop
 * blocks the start while the ladder still reads `ready_for_live`.
 */
export function readinessBadge(
  data: { grand_status?: string | null; can_start_live_small?: boolean | null } | null | undefined,
): ReadinessBadge {
  if (!data) return { label: "未确认", tone: "muted" };
  const grand = String(data.grand_status ?? "").trim();
  const tone = LADDER_TONES[grand];
  if (!tone) return { label: "未确认", tone: "muted" };
  if (grand === "ready_for_live" && !data.can_start_live_small) {
    return { label: "可实盘 · 暂不可启动", tone: "warn" };
  }
  return { label: readinessLadderLabel(grand), tone };
}
