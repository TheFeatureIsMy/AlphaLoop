import type { DashboardResponse } from "@/lib/types";

/**
 * Every reading in `/api/overview/dashboard` carries a `*_known` flag. A numeric field whose flag
 * is false is a placeholder the server had to send so that strict clients (the shared Swift
 * models) can still decode — it is not a measurement, and rendering it would claim a figure
 * nobody measured.
 */
export const DASHBOARD_UNAVAILABLE_STATE = "data_source_unavailable";

function usable(dashboard: DashboardResponse | null | undefined): dashboard is DashboardResponse {
  return !!dashboard && dashboard.state !== DASHBOARD_UNAVAILABLE_STATE;
}

export function isDashboardUsable(dashboard: DashboardResponse | null | undefined): boolean {
  return usable(dashboard);
}

/** True only when a balance read actually happened. */
export function isDashboardAccountKnown(dashboard: DashboardResponse | null | undefined): boolean {
  return usable(dashboard) && dashboard.account.equity_known === true;
}

/** Live account equity from the freqtrade balance, or null when unknown. */
export function accountEquity(dashboard: DashboardResponse | null | undefined): number | null {
  if (!isDashboardAccountKnown(dashboard)) return null;
  const value = (dashboard as DashboardResponse).account.equity;
  return Number.isFinite(value) ? value : null;
}

/** Remaining share (0-100) of the daily loss budget, or null when unknown. */
export function dailyLossRemainingPct(dashboard: DashboardResponse | null | undefined): number | null {
  if (!usable(dashboard) || dashboard.risk.daily_loss_remaining_known !== true) return null;
  const value = dashboard.risk.daily_loss_remaining_pct;
  return Number.isFinite(value) ? value : null;
}

/** Remaining share (0-100) of the weekly loss budget, or null when unknown. */
export function weeklyLossRemainingPct(dashboard: DashboardResponse | null | undefined): number | null {
  if (!usable(dashboard) || dashboard.risk.weekly_loss_remaining_known !== true) return null;
  const value = dashboard.risk.weekly_loss_remaining_pct;
  return Number.isFinite(value) ? value : null;
}

/** Engine and position counts, or null when they could not be read. */
export function runtimeCounts(
  dashboard: DashboardResponse | null | undefined,
): {
  running: number;
  open: number;
  runningLive: number;
  runningPaper: number;
  openLive: number;
  openPaper: number;
  /** The position count is a lower bound: a container dry-run's trades are not in this database. */
  openPartial: boolean;
} | null {
  if (!usable(dashboard) || dashboard.runtime.counts_known !== true) return null;
  const {
    running_strategies: running,
    open_positions: open,
    running_live: runningLive,
    running_paper: runningPaper,
    open_live: openLive,
    open_paper: openPaper,
  } = dashboard.runtime;
  if (!Number.isFinite(running) || !Number.isFinite(open)) return null;
  const split = (value: number | undefined) => (Number.isFinite(value) ? (value as number) : 0);
  return {
    running,
    open,
    runningLive: split(runningLive),
    runningPaper: split(runningPaper),
    openLive: split(openLive),
    openPaper: split(openPaper),
    openPartial: dashboard.runtime.open_positions_partial === true,
  };
}

/** Latency probes use -1 as "not measured"; never render that as a millisecond figure. */
export function measuredLatencyMs(value: number | null | undefined): number | null {
  return value != null && Number.isFinite(value) && value >= 0 ? value : null;
}
