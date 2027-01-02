import { useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Ban,
  FileClock,
  Radio,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import { EmptyState } from "@/components/shell/EmptyState";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { formatPct, formatSignedPct, signedTone } from "@/lib/format";
import type {
  ManipulationAlertItem,
  ManipulationCaseSummary,
  ManipulationScore,
  ScannerHitItem,
} from "@/lib/types";
import { cn } from "@/lib/utils";
import { VOLUME_RATIO_HINT, VOLUME_RATIO_LABEL, formatVolumeRatio, volumeRatioCap } from "@/lib/volumeRatio";
import type { RadarViewMode } from "./RadarTopBar";
import {
  componentScorePct,
  formatDirectionCn,
  formatManipulationTypeCn,
  formatStageCn,
  FSM_STAGES,
  isCaseClosed,
  mergeLiveRows,
  normalizePct,
} from "./radarHelpers";

export interface RadarSuspectMatrixProps {
  viewMode: RadarViewMode;
  marketShortLabel: string;
  radarSector: string;
  radarSectorName?: string;
  onSelectSector: (sectorId: string) => void;
  byStage: Record<string, number>;
  stageFilter: string;
  onSelectStage: (stageKey: string) => void;
  totalCasesCount: number;
  caseStatusFilter: "all" | "active" | "resolved";
  onChangeCaseStatusFilter: (val: "all" | "active" | "resolved") => void;
  marketHits: ScannerHitItem[];
  scoreList: ManipulationScore[];
  filteredCases: ManipulationCaseSummary[];
  loading?: boolean;
  casesLoading?: boolean;
  scopedAlerts: ManipulationAlertItem[];
  activeTargetSymbol: string;
  selectedCaseId: string | null;
  excludedSymbols: string[];
  onSelectSymbol: (symbol: string) => void;
  onSelectCase: (caseItem: ManipulationCaseSummary) => void;
  onOpenCaseDrawer: (caseId: string) => void;
  onToggleExcludeSymbol: (symbol: string) => void;
  onOpenHistoricalScan: () => void;
}

/** 5-bar inline forensic fingerprint (A–E); `null` = unknown sub-score (flat stub, never a height). */
function MiniFingerprintBars({ bars, muted = false }: { bars: Array<number | null>; muted?: boolean }) {
  return (
    <div className="flex h-4 items-end gap-[2px]" aria-hidden="true">
      {bars.map((v, i) => {
        if (v === null) {
          return <span key={i} className="h-[2px] w-[3px] rounded-full bg-text-3/25" />;
        }
        const clamped = Math.max(14, Math.min(100, Math.round(v)));
        const tone = muted
          ? "bg-text-3/30"
          : clamped >= 70
          ? "bg-bear"
          : clamped >= 45
          ? "bg-warn"
          : "bg-bull/65";
        return (
          <span
            key={i}
            className={cn("w-[3px] rounded-full transition-all", tone)}
            style={{ height: `${Math.max(20, clamped)}%` }}
          />
        );
      })}
    </div>
  );
}

function barsFromScore(scoreObj?: ManipulationScore): Array<number | null> {
  if (!scoreObj) return [null, null, null, null, null];
  // Persisted sub-scores are 0..100 — render as delivered, never rescale into another unit. A
  // component nobody could measure is persisted as 0, so it stays null (an empty bar, not a calm one).
  const dq = scoreObj.data_quality;
  return [
    componentScorePct(scoreObj.stop_hunt_score, dq, "stop_hunt"),
    componentScorePct(scoreObj.liquidity_trap_score, dq, "liquidity_trap"),
    componentScorePct(scoreObj.holder_concentration_score, dq, "holder_concentration", "layer_c"),
    componentScorePct(scoreObj.pump_dump_score, dq, "pump_dump"),
    componentScorePct(scoreObj.funding_squeeze_score, dq, "funding_squeeze", "layer_e"),
  ];
}

function fmtShortDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${mm}-${dd} ${hh}:${mi}`;
}

export function RadarSuspectMatrix({
  viewMode,
  marketShortLabel,
  radarSector,
  radarSectorName,
  onSelectSector,
  byStage,
  stageFilter,
  onSelectStage,
  totalCasesCount,
  caseStatusFilter,
  onChangeCaseStatusFilter,
  marketHits,
  scoreList,
  filteredCases,
  loading = false,
  casesLoading = false,
  scopedAlerts,
  activeTargetSymbol,
  selectedCaseId,
  excludedSymbols,
  onSelectSymbol,
  onSelectCase,
  onOpenCaseDrawer,
  onToggleExcludeSymbol,
  onOpenHistoricalScan,
}: RadarSuspectMatrixProps) {
  const [liveSubTab, setLiveSubTab] = useState<"tape" | "alerts">("tape");
  const [keyword, setKeyword] = useState("");
  const excludedSet = useMemo(() => new Set(excludedSymbols), [excludedSymbols]);

  const q = keyword.trim().toLowerCase();

  // The ordering lives in `mergeLiveRows` so the detail panel's default target is drawn from the same
  // sequence the list renders — a symbol the list never shows must not be the panel's default.
  const liveRows = useMemo(() => {
    const merged = mergeLiveRows(marketHits, scoreList);
    if (!q) return merged;
    return merged.filter(
      (r) => r.symbol.toLowerCase().includes(q) || (r.sectorName ?? "").toLowerCase().includes(q)
    );
  }, [marketHits, scoreList, q]);

  const visibleCases = useMemo(() => {
    return filteredCases.filter((c) => {
      if (caseStatusFilter === "active" && isCaseClosed(c.lifecycle_stage)) return false;
      if (caseStatusFilter === "resolved" && !isCaseClosed(c.lifecycle_stage)) return false;
      if (!q) return true;
      return (
        c.symbol.toLowerCase().includes(q) ||
        c.manipulation_type.toLowerCase().includes(q) ||
        formatManipulationTypeCn(c.manipulation_type).includes(q) ||
        formatStageCn(c.lifecycle_stage).includes(q)
      );
    });
  }, [filteredCases, caseStatusFilter, q]);

  const visibleAlerts = useMemo(() => {
    if (!q) return scopedAlerts;
    return scopedAlerts.filter((a) => {
      const text = `${a.symbol ?? ""} ${a.title ?? ""} ${a.message ?? ""} ${a.detail ?? ""}`.toLowerCase();
      return text.includes(q);
    });
  }, [scopedAlerts, q]);

  return (
    <aside className="quant-card flex min-h-0 flex-col overflow-hidden rounded-2xl xl:h-full">
      {/* Header Search + Mode-Specific Controls */}
      <div className="space-y-2.5 border-b border-border px-3.5 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-text">
            {viewMode === "live" ? (
              <>
                <Radio className="size-3.5 text-bull" />
                <span>实时盘面监控 · {marketShortLabel}</span>
              </>
            ) : (
              <>
                <FileClock className="size-3.5 text-accent-text" />
                <span>操纵案例档案 · {marketShortLabel}</span>
              </>
            )}
          </div>
          {radarSector !== "all" && (
            <button
              type="button"
              onClick={() => onSelectSector("all")}
              className="inline-flex items-center gap-1 rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-medium text-accent-text hover:opacity-85"
            >
              <span>{radarSectorName ?? radarSector}</span>
              <X className="size-3" />
            </button>
          )}
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-text-3" />
          <input
            type="search"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder={viewMode === "live" ? `搜索 ${marketShortLabel} 实时标的…` : "搜索案例标的或手法…"}
            aria-label={viewMode === "live" ? "搜索实时监控标的" : "搜索历史操纵案例"}
            className="h-9 w-full rounded-full border border-border bg-surface pl-8.5 pr-3 text-[12.5px] text-text placeholder:text-text-3 transition focus:border-accent focus:bg-card"
          />
        </div>

        {viewMode === "live" ? (
          <div className="inline-flex w-full items-center gap-0.5 rounded-full border border-border bg-surface p-0.5" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={liveSubTab === "tape"}
              onClick={() => setLiveSubTab("tape")}
              className={cn(
                "flex flex-1 items-center justify-center gap-1 rounded-full px-2.5 py-1 text-[11.5px] font-medium transition",
                liveSubTab === "tape"
                  ? "bg-card font-semibold text-text shadow-card"
                  : "text-text-2 hover:text-text"
              )}
            >
              <Radio className="size-3 text-accent-text" />
              <span>实时标的 ({liveRows.length})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={liveSubTab === "alerts"}
              onClick={() => setLiveSubTab("alerts")}
              className={cn(
                "flex flex-1 items-center justify-center gap-1 rounded-full px-2.5 py-1 text-[11.5px] font-medium transition",
                liveSubTab === "alerts"
                  ? "bg-card font-semibold text-text shadow-card"
                  : "text-text-2 hover:text-text"
              )}
            >
              <Activity className="size-3 text-warn" />
              <span>实时告警 ({visibleAlerts.length})</span>
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            {/* Case Status Filter */}
            <div className="inline-flex w-full items-center gap-0.5 rounded-full border border-border bg-surface p-0.5">
              {(
                [
                  { id: "all", label: `全部 (${casesLoading ? "—" : totalCasesCount})` },
                  { id: "active", label: "进行中" },
                  { id: "resolved", label: "已结案" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  aria-pressed={caseStatusFilter === opt.id}
                  onClick={() => onChangeCaseStatusFilter(opt.id)}
                  className={cn(
                    "flex-1 rounded-full px-2 py-1 text-[11px] font-medium transition",
                    caseStatusFilter === opt.id
                      ? "bg-card font-semibold text-text shadow-card"
                      : "text-text-2 hover:text-text"
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            {/* Stage Filter Pills — ONLY shown in Historical/Active Case Archive */}
            <div className="flex flex-wrap items-center gap-1" role="group" aria-label="按操盘阶段筛选案例">
              <button
                type="button"
                aria-pressed={stageFilter === "all"}
                onClick={() => onSelectStage("all")}
                className={cn(
                  "rounded-full px-2 py-0.5 text-[11px] font-medium transition",
                  stageFilter === "all"
                    ? "bg-ink-cta font-semibold text-on-ink-cta"
                    : "bg-surface text-text-2 hover:text-text"
                )}
              >
                全阶段
              </button>
              {FSM_STAGES.map((st) => {
                const count = st.aliases.reduce((acc, alias) => acc + Number(byStage[alias] ?? 0), 0);
                const active = stageFilter === st.key;
                return (
                  <button
                    key={st.key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => onSelectStage(active ? "all" : st.key)}
                    className={cn(
                      "tnum rounded-full px-2 py-0.5 text-[11px] font-medium transition",
                      active
                        ? "bg-accent font-semibold text-on-accent"
                        : count > 0
                        ? "bg-bull-soft text-bull hover:opacity-85"
                        : "bg-surface text-text-3 hover:text-text"
                    )}
                  >
                    {st.label}
                    {count > 0 ? ` ${count}` : ""}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Scrollable Body */}
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {viewMode === "live" ? (
          liveSubTab === "tape" ? (
            loading && liveRows.length === 0 ? (
              <div role="status" aria-busy="true" className="space-y-2 p-1.5">
                <div className="flex items-center gap-2 rounded-xl border border-accent/25 bg-accent-soft/30 px-3 py-2 text-[11.5px] text-accent-text">
                  <span className="size-2 animate-ping rounded-full bg-accent" />
                  <span>正在扫描全市场异动与识庄评分…</span>
                </div>
                {Array.from({ length: 7 }, (_, i) => (
                  <div
                    key={`radar-sk-${i}`}
                    className="flex items-center gap-2.5 rounded-xl border border-border/40 bg-surface/50 px-2.5 py-2.5"
                    style={{ opacity: Math.max(0.35, 1 - i * 0.1) }}
                  >
                    <div className="size-2 shrink-0 animate-pulse rounded-full bg-card" />
                    <div className="size-6 shrink-0 animate-pulse rounded-full bg-card" />
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="h-3.5 w-24 animate-pulse rounded bg-card" />
                      <div className="h-2.5 w-16 animate-pulse rounded bg-card/80" />
                    </div>
                    <div className="h-5 w-10 animate-pulse rounded-full bg-card" />
                  </div>
                ))}
              </div>
            ) : liveRows.length === 0 ? (
              <EmptyState
                compact
                icon={<Radio />}
                title="等待实时扫盘"
                description="点击右上「全市场扫盘」拉取最新行情与盘面监控评分。"
              />
            ) : (
              <div className="space-y-1">
                {liveRows.map((row) => {
                  const focused = row.symbol === activeTargetSymbol;
                  const isExcluded = excludedSet.has(row.symbol);
                  const isUnscored = row.score === null;
                  const isAlert = row.score !== null && row.score >= 65;
                  const isWatch = !isAlert && row.score !== null && row.score >= 40;
                  const bars = barsFromScore(row.scoreObj);
                  // All-null bars carry no reading at all; the badge already says 未评分, so the stub
                  // only steals width from the symbol.
                  const hasFingerprint = bars.some((b) => b !== null);

                  return (
                    <div
                      key={row.symbol}
                      tabIndex={0}
                      onClick={() => onSelectSymbol(row.symbol)}
                      onKeyDown={(e) => {
                        if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                          e.preventDefault();
                          onSelectSymbol(row.symbol);
                        }
                      }}
                      className={cn(
                        "group flex cursor-pointer items-center gap-2 rounded-xl px-2 py-2.5 transition-colors",
                        focused ? "bg-accent-soft/80 ring-1 ring-accent/30" : "hover:bg-surface"
                      )}
                    >
                      <span
                        className={cn(
                          "size-2 shrink-0 rounded-full",
                          isExcluded
                            ? "bg-warn"
                            : isAlert
                            ? "bg-bear"
                            : isWatch
                            ? "bg-warn"
                            : isUnscored
                            ? "bg-text-3"
                            : "bg-bull"
                        )}
                      />

                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <SymbolIcon symbol={row.symbol} size="sm" />
                          <span
                            title={row.symbol}
                            className={cn(
                              "truncate font-mono text-[13px] font-semibold",
                              focused ? "text-accent-text" : "text-text"
                            )}
                          >
                            {row.symbol}
                          </span>
                          {row.change24h !== null && (
                            <span
                              className={cn(
                                "tnum shrink-0 font-mono text-[11px] font-semibold",
                                signedTone(row.change24h, 1) === "bull"
                                  ? "text-bull"
                                  : signedTone(row.change24h, 1) === "bear"
                                    ? "text-bear"
                                    : "text-text-2"
                              )}
                            >
                              {formatSignedPct(row.change24h, 1)}
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1 truncate text-[11px] text-text-3">
                          <span title={row.sectorName || undefined} className="truncate">
                            {row.sectorName || formatDirectionCn(row.direction)}
                          </span>
                          {row.volumeRatio != null && (
                            <>
                              <span>·</span>
                              <span title={VOLUME_RATIO_HINT} className="tnum shrink-0 font-mono">
                                {VOLUME_RATIO_LABEL} {formatVolumeRatio(row.volumeRatio, 1, volumeRatioCap(row.marketId))}
                              </span>
                            </>
                          )}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        {hasFingerprint && (
                          <MiniFingerprintBars bars={bars} muted={row.score !== null && row.score < 20} />
                        )}
                        <span
                          className={cn(
                            "rounded-full px-2 py-0.5 text-[11px] font-semibold",
                            isAlert
                              ? "bg-bear-soft text-bear"
                              : isWatch
                              ? "bg-warn/15 text-warn"
                              : isUnscored
                              ? "bg-surface text-text-3"
                              : "bg-bull-soft text-bull"
                          )}
                        >
                          {isAlert ? `${row.score} 高危` : isWatch ? `${row.score} 观察` : isUnscored ? "未评分" : "平稳"}
                        </span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleExcludeSymbol(row.symbol);
                          }}
                          aria-label={isExcluded ? `解除隔离 ${row.symbol}` : `隔离高危标的 ${row.symbol}`}
                          title={isExcluded ? "已加入防骗炮黑名单（点击解除）" : "加入防骗炮黑名单"}
                          className={cn(
                            "inline-flex size-7 items-center justify-center rounded-lg border transition",
                            isExcluded
                              ? "border-warn/50 bg-warn/15 text-warn"
                              : "border-transparent text-text-3 opacity-60 hover:border-border hover:bg-card hover:text-warn group-hover:opacity-100"
                          )}
                        >
                          {isExcluded ? <ShieldCheck className="size-3.5" /> : <Ban className="size-3.5" />}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )
          ) : visibleAlerts.length === 0 ? (
            <div className="px-4 py-10 text-center text-[12.5px] text-text-3">
              当前盘面平稳，暂无实时操控告警推送。
            </div>
          ) : (
            <div className="space-y-1">
              {visibleAlerts.slice(0, 16).map((a, idx) => {
                const title = a.title ?? a.message ?? a.manipulation_type ?? a.alert_type ?? "异常波动";
                const stageLabel = a.lifecycle_stage ? formatStageCn(a.lifecycle_stage) : "实时告警";
                return (
                  <button
                    key={a.id ?? idx}
                    type="button"
                    onClick={() => {
                      if (a.symbol) onSelectSymbol(a.symbol);
                      if (a.case_id) onOpenCaseDrawer(a.case_id);
                    }}
                    className="flex w-full items-start justify-between gap-2 rounded-xl px-3 py-2.5 text-left transition hover:bg-surface"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5 text-[12.5px]">
                        <AlertTriangle className="size-3.5 shrink-0 text-warn" />
                        {a.symbol && <span className="font-mono font-semibold text-text">{a.symbol}</span>}
                        <span className="truncate font-medium text-text">{title}</span>
                      </div>
                      {a.detail && (
                        <div className="mt-0.5 line-clamp-2 text-[11px] text-text-2">{a.detail}</div>
                      )}
                    </div>
                    <span className="shrink-0 rounded-full bg-surface px-2 py-0.5 text-[11px] font-medium text-accent-text">
                      {stageLabel}
                    </span>
                  </button>
                );
              })}
            </div>
          )
        ) : casesLoading && visibleCases.length === 0 ? (
          <div role="status" aria-busy="true" className="space-y-2 p-1.5">
            {Array.from({ length: 5 }, (_, i) => (
              <div
                key={`case-sk-${i}`}
                className="space-y-2 rounded-xl border border-border/40 bg-surface/50 p-3"
                style={{ opacity: Math.max(0.4, 1 - i * 0.12) }}
              >
                <div className="flex items-center justify-between">
                  <div className="h-3.5 w-24 animate-pulse rounded bg-card" />
                  <div className="h-4 w-14 animate-pulse rounded-full bg-card" />
                </div>
                <div className="h-2.5 w-40 animate-pulse rounded bg-card/80" />
              </div>
            ))}
          </div>
        ) : visibleCases.length === 0 ? (
          <EmptyState
            compact
            icon={<FileClock />}
            title="暂无已立案的操纵案例"
            description="历史操纵案例由系统识别确认或主动回溯历史 K 线生成。正常波动的标的不会被强行归类为操纵案例。"
            action={
              <VoltButton size="sm" variant="primary" onClick={onOpenHistoricalScan}>
                回溯历史 K 线建案
              </VoltButton>
            }
          />
        ) : (
          <div className="space-y-1.5">
            {visibleCases.map((c) => {
              const selected = c.id === selectedCaseId;
              const resolved = isCaseClosed(c.lifecycle_stage);
              const confPct = Math.round(normalizePct(c.confidence));
              const typeLabel = formatManipulationTypeCn(c.manipulation_type);
              return (
                <div
                  key={c.id}
                  tabIndex={0}
                  onClick={() => onSelectCase(c)}
                  onKeyDown={(e) => {
                    if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                      e.preventDefault();
                      onSelectCase(c);
                    }
                  }}
                  className={cn(
                    "group flex cursor-pointer flex-col gap-1.5 rounded-xl border px-3 py-2.5 transition-colors",
                    selected
                      ? "border-accent/40 bg-accent-soft/75"
                      : "border-transparent hover:border-border hover:bg-surface"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <FileClock className={cn("size-3.5 shrink-0", resolved ? "text-text-3" : "text-bear")} />
                      <span
                        className={cn(
                          "truncate font-mono text-[13px] font-bold",
                          selected ? "text-accent-text" : "text-text"
                        )}
                      >
                        {c.symbol}
                      </span>
                      <span
                        className={cn(
                          "shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold",
                          resolved ? "bg-surface text-text-2" : "bg-bear-soft text-bear"
                        )}
                      >
                        {resolved ? "历史结案" : "活跃作案"}
                      </span>
                    </div>

                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenCaseDrawer(c.id);
                      }}
                      aria-label={`打开 ${c.symbol} 深度裁决卷宗`}
                      title="完整卷宗抽屉"
                      className="inline-flex size-6 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-text-2 transition hover:border-accent/50 hover:text-accent-text"
                    >
                      <ArrowRight className="size-3" />
                    </button>
                  </div>

                  <div className="flex items-center justify-between gap-2 text-[11.5px]">
                    <span className="truncate font-medium text-text-2">
                      {typeLabel} · {formatStageCn(c.lifecycle_stage)}
                    </span>
                    <span className="tnum shrink-0 font-mono font-semibold text-accent-text">
                      置信 {confPct}%
                    </span>
                  </div>

                  <div className="tnum font-mono text-[11px] text-text-3">
                    立案 {fmtShortDate(c.created_at)}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
      {/* Subtle Keyboard Stepping Footer */}
      <div className="hidden items-center justify-between border-t border-border bg-surface/40 px-3.5 py-2 text-[11px] text-text-3 xl:flex">
        <span>快捷切标的</span>
        <span className="font-mono text-text-2">Alt + ↑ / ↓</span>
      </div>
    </aside>
  );
}
