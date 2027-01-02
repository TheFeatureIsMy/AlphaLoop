import { useEffect, useMemo, useState } from "react";
import { useActiveContext, type AccountModeId } from "@/lib/activeContext";
import {
  dailyLossRemainingPct,
  measuredLatencyMs,
  runtimeCounts,
} from "@/lib/dashboard";
import { ACCOUNT_BASE_CURRENCY, ACCOUNT_BASE_CURRENCY_CODE, formatPct, formatSignedPct } from "@/lib/format";
import { globalRiskState, type GlobalRiskState } from "@/lib/guardState";
import { useDashboard, useGlobalStatus, useLiveReadiness } from "@/lib/hooks";
import { MARKET_LIST, useMarketScope } from "@/lib/market";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import { useActiveAccountEquity, useJournalOverview } from "@/lib/v3Hooks";
import { useZenMode } from "@/lib/zen";
import { useTheme } from "@/theme/ThemeProvider";
import { cn } from "@/lib/utils";

interface TapeSegment {
  id: string;
  label: string;
  value: string;
  tone?: "up" | "down" | "volt" | "warn" | "muted";
  /** Why the value is unknown. The ribbon is aria-hidden, so a title is the only channel. */
  hint?: string;
}

/** Names the account the equity figure belongs to, so the tape never implies a live balance in paper mode. */
const EQUITY_LABEL: Record<AccountModeId, string> = {
  paper: "模拟净值",
  broker_demo: "券商净值",
  live: "实盘净值",
};

/** Trading-channel health from persisted provider configs; never a claim about the quotes. */
const CHANNEL_SEGMENT: Record<string, { value: string; tone: TapeSegment["tone"] }> = {
  ok: { value: "已连通", tone: "up" },
  degraded: { value: "降级", tone: "warn" },
  error: { value: "异常", tone: "down" },
  unconfigured: { value: "未接入", tone: "muted" },
  unknown: { value: "未确认", tone: "muted" },
};

/**
 * Authentic VOLT Electric Scrolling Telemetry & Market Ribbon.
 * Streams real live BFF status, readiness gate, risk budget, and portfolio state
 * without fabricating mock prices when exchange feeds are offline.
 */
export function VoltTickerTape() {
  const { zenMode } = useZenMode();
  const { isCyber } = useTheme();
  const { market } = useMarketScope();
  const activeMarket = MARKET_LIST.find((m) => m.id === market) ?? MARKET_LIST[0];
  const { data: dashboard } = useDashboard();
  const { data: status } = useGlobalStatus();
  const { data: readiness } = useLiveReadiness();
  const { accountMode } = useActiveContext();
  const journalMode = accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";
  const { data: journal } = useJournalOverview(journalMode, { includeCorrelation: false });
  const { equity: eq } = useActiveAccountEquity();
  const [clock, setClock] = useState(() => {
    const d = new Date();
    return {
      hh: String(d.getHours()).padStart(2, "0"),
      mm: String(d.getMinutes()).padStart(2, "0"),
      ss: String(d.getSeconds()).padStart(2, "0"),
    };
  });

  useEffect(() => {
    if (!isCyber) return;
    const id = window.setInterval(() => {
      const d = new Date();
      setClock({
        hh: String(d.getHours()).padStart(2, "0"),
        mm: String(d.getMinutes()).padStart(2, "0"),
        ss: String(d.getSeconds()).padStart(2, "0"),
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [isCyber]);

  const segments = useMemo<TapeSegment[]>(() => {
    const { passed, total, known } = countPassedReadinessChecks(readiness?.checks);
    const liveReady = Boolean(readiness?.can_start_live_small);
    // No default: an absent state is "unknown", never a claim that the defence line is normal.
    const riskState = globalRiskState(status?.risk_state ?? dashboard?.risk?.global_state);
    const channelState = (status?.exchange_state ?? dashboard?.system?.exchange_state ?? "unknown").toLowerCase();
    const fastTrackMs = measuredLatencyMs(dashboard?.system?.fast_track_latency_ms);
    const redisMs = measuredLatencyMs(dashboard?.system?.redis_rtt_ms);
    const dailyLeft = dailyLossRemainingPct(dashboard);
    const counts = runtimeCounts(dashboard);

    // Today's return comes from the journal ledger: daily PnL over the equity at the start of
    // the day, because the journal is the only source that carries both figures.
    const dailyPnlUsd =
      journal?.summary.daily_pnl_known === false ? null : journal?.summary.daily_pnl_usd ?? null;
    const equityUsd =
      journal?.summary.total_equity_known === false ? null : journal?.summary.total_equity_usd ?? null;
    const todayReturnPct =
      dailyPnlUsd != null && equityUsd != null && equityUsd - dailyPnlUsd > 0
        ? (dailyPnlUsd / (equityUsd - dailyPnlUsd)) * 100
        : null;

    const riskSegment: Record<GlobalRiskState, { value: string; tone: TapeSegment["tone"] }> = {
      normal: { value: "防线正常", tone: "up" },
      restricted: { value: "已限流", tone: "warn" },
      blocked: { value: "已拦截", tone: "down" },
      unknown: { value: "未确认", tone: "muted" },
    };

    // The quote feed is reported by the server, not inferred from the trading
    // channel: quotes stream even when no provider is configured for execution.
    const marketDataState = status?.market_data_state ?? "unknown";
    const quoteAge = status?.market_data_age_s == null ? "" : ` · ${Math.max(0, Math.round(status.market_data_age_s))}s`;
    const marketDataSegment: { value: string; tone: TapeSegment["tone"] } =
      marketDataState === "live"
        ? { value: `实时${quoteAge}`, tone: "up" }
        : marketDataState === "stale"
        ? { value: `滞后${quoteAge}`, tone: "warn" }
        : marketDataState === "unavailable"
        ? { value: "无实时报价", tone: "warn" }
        : { value: "未确认", tone: "muted" };

    const list: TapeSegment[] = [
      {
        id: "scope",
        label: "市场",
        value: activeMarket.shortLabel,
        tone: "volt",
      },
      {
        id: "gate",
        label: "准入",
        value: !known
          ? "未确认"
          : liveReady
            ? `可小仓实盘 · ${passed}/${total}`
            : `模拟观察 · ${passed}/${total}`,
        tone: !known ? "muted" : liveReady ? "up" : "volt",
        hint: !known ? "准入状态未知：门禁核验尚未返回" : undefined,
      },
      {
        id: "market-data",
        label: "行情",
        value: marketDataSegment.value,
        tone: marketDataSegment.tone,
      },
      {
        id: "channel",
        label: "交易通道",
        value: CHANNEL_SEGMENT[channelState]?.value ?? CHANNEL_SEGMENT.unknown.value,
        tone: CHANNEL_SEGMENT[channelState]?.tone ?? CHANNEL_SEGMENT.unknown.tone,
      },
      {
        id: "risk",
        label: "风控",
        value: riskSegment[riskState].value,
        tone: riskSegment[riskState].tone,
      },
      {
        id: "equity",
        label: `${EQUITY_LABEL[accountMode]}(${ACCOUNT_BASE_CURRENCY_CODE})`,
        value:
          eq == null
            ? "—"
            : `${ACCOUNT_BASE_CURRENCY}${eq.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
        tone: "muted",
        hint: eq == null ? "账户净值未知：账本尚未返回该账户的权益" : undefined,
      },
      {
        id: "pnl",
        label: "今日",
        value: todayReturnPct == null ? "—" : formatSignedPct(todayReturnPct),
        tone: todayReturnPct == null || todayReturnPct === 0 ? "muted" : todayReturnPct > 0 ? "up" : "down",
        hint: todayReturnPct == null ? "今日收益未知：缺少当日盈亏或期初权益" : undefined,
      },
      {
        id: "runtime",
        label: "引擎",
        value: counts == null ? "—" : `${counts.running} 运行 · ${counts.open}${counts.openPartial ? "+" : ""} 持仓`,
        tone: counts == null ? "muted" : counts.running > 0 ? "volt" : "muted",
        hint:
          counts == null
            ? "引擎与持仓数量未知：运行状态未能读取"
            : counts.openPartial
              ? `持仓数为下限：模拟容器内的持仓不在本库统计内（实盘 ${counts.openLive} · 模拟 ${counts.openPaper}）`
              : `实盘引擎 ${counts.runningLive} · 模拟引擎 ${counts.runningPaper}；实盘持仓 ${counts.openLive} · 模拟持仓 ${counts.openPaper}`,
      },
      {
        id: "budget",
        label: "日损余量",
        value: dailyLeft == null ? "—" : formatPct(dailyLeft, 0),
        tone: dailyLeft == null ? "muted" : dailyLeft < 30 ? "warn" : "up",
        hint: dailyLeft == null ? "日损余量未知：风控日损预算未配置或不可用" : undefined,
      },
      {
        id: "latency",
        label: "快车道",
        value: fastTrackMs != null ? `${Math.round(fastTrackMs)}ms` : "未测",
        tone: "volt",
      },
      {
        id: "redis",
        label: "缓存",
        value: redisMs != null ? `${Math.round(redisMs)}ms` : "未测",
        tone: "muted",
      },
    ];
    return list;
  }, [market, activeMarket.shortLabel, readiness, dashboard, status, journal, eq, accountMode]);

  if (zenMode) return null;

  const toneCls = (tone?: TapeSegment["tone"]) =>
    tone === "up"
      ? "text-bull"
      : tone === "down"
      ? "text-bear"
      : tone === "volt"
      ? "text-accent-text"
      : tone === "warn"
      ? "text-warn"
      : "text-text";

  const renderPass = (prefix: string) =>
    segments.map((seg) => (
      <span key={`${prefix}-${seg.id}`} className="inline-flex items-center gap-1.5">
        <span className="text-[11px] tracking-[0.04em] text-text-3">{seg.label}</span>
        <strong
          className={cn("tnum text-[11px] font-semibold", toneCls(seg.tone))}
          title={seg.hint}
        >
          {seg.value}
        </strong>
        <span className="ml-2 text-text-3">·</span>
      </span>
    ));

  return (
    <div className="relative shrink-0">
      {/* The edge fade belongs to the scrolling telemetry only: masking the clock too would fade
          its last 20px away. */}
      <div
        className="volt-tape select-none"
        style={{
          maskImage:
            "linear-gradient(to right, transparent, black 20px, black calc(100% - 20px), transparent)",
          WebkitMaskImage:
            "linear-gradient(to right, transparent, black 20px, black calc(100% - 20px), transparent)",
        }}
        aria-hidden="true"
      >
        <div className="volt-tape-track">
          {renderPass("a")}
          {/* The second pass only exists to make the loop seamless; with motion off it would push
              half the telemetry out of reach, so reduced-motion CSS drops it. */}
          <div className="volt-tape-dup contents">{renderPass("b")}</div>
        </div>
      </div>
      {isCyber && (
        <div className="absolute right-0 top-0 bottom-0 flex items-center gap-2 border-l border-border bg-[#0c0c0e]/95 px-3 font-mono text-[11px] text-accent-text/85 backdrop-blur-md">
          <span className="volt-led" />
          <span className="tnum tracking-[0.08em]">
            {clock.hh}
            <span className="cyber-blink">:</span>
            {clock.mm}
            <span className="cyber-blink">:</span>
            {clock.ss}
          </span>
        </div>
      )}
    </div>
  );
}
