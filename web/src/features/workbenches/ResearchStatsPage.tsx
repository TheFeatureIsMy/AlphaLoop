import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Award } from "lucide-react";
import CountUp from "@/components/CountUp";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { WorkbenchEmbedProvider } from "@/components/shell/WorkbenchSection";
import { formatExitReasonCn, formatPrice, formatSignedCurrency, formatSignedPct, formatSourceTypeCn, signedTone } from "@/lib/format";
import {
  useAdminProviders,
  useAutoDiscoverSignals,
  useClosePaperSignal,
  usePaperSignalPositions,
  useRefreshPaperPositions,
  useSignalSourceStats,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import { useToast } from "@/lib/toast";
import { useZenMode } from "@/lib/zen";
import { cn } from "@/lib/utils";
import { ResearchTopBar, type ResearchTabId } from "./ResearchTopBar";
import { useUrlTab } from "./WorkbenchTabs";

const SignalCenterPage = lazy(() =>
  import("@/features/signal-center").then((m) => ({ default: m.SignalCenterPage }))
);
const AIResearchRoomPage = lazy(() =>
  import("@/features/ai-studio").then((m) => ({ default: m.AIResearchRoomPage }))
);
const FactorLabPanel = lazy(() =>
  import("@/features/ai-studio/FactorRagSubViews").then((m) => ({ default: m.FactorLabPanel }))
);
const RagWorkspacePanel = lazy(() =>
  import("@/features/ai-studio/FactorRagSubViews").then((m) => ({ default: m.RagWorkspacePanel }))
);
const AgentPlatformPage = lazy(() =>
  import("@/features/agent-platform").then((m) => ({ default: m.AgentPlatformPage }))
);
const MarketSentimentPage = lazy(() =>
  import("@/features/sentiment").then((m) => ({ default: m.MarketSentimentPage }))
);

const TABS: readonly ResearchTabId[] = ["signals", "ai", "factors", "rag", "agents", "sentiment"] as const;

function ResearchLoader() {
  return (
    <div className="flex flex-1 items-center justify-center py-20">
      <div className="flex items-center gap-2 rounded-full border border-border bg-card px-4 py-2 text-[12.5px] font-medium text-text-2 shadow-card">
        <span className="size-2 animate-pulse rounded-full bg-accent" />
        <span>加载投研工作区…</span>
      </div>
    </div>
  );
}

function RowsSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-2.5 py-1" aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-8 w-full animate-pulse rounded-lg bg-surface-2" />
      ))}
    </div>
  );
}

export default function ResearchStatsPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { zenMode } = useZenMode();
  const [tab, setTab] = useUrlTab<ResearchTabId>("ai", TABS);
  const [confirmCloseId, setConfirmCloseId] = useState<string | null>(null);
  const { market } = useMarketScope();

  // Seamless redirect for legacy AI Engine / RAG bookmarks promoted to top-level sidebar
  useEffect(() => {
    if (tab === "agents") {
      navigate("/ai-engine", { replace: true });
    } else if (tab === "rag") {
      navigate("/knowledge", { replace: true });
    }
  }, [tab, navigate]);
  const statsQuery = useSignalSourceStats();
  const stats = statsQuery.data;
  const statsFailed = statsQuery.isError;
  const statsPending = statsQuery.isPending;
  const paperQuery = usePaperSignalPositions(undefined, false);
  const paperResp = paperQuery.data;
  const paperFailed = paperQuery.isError;
  const paperPending = paperQuery.isPending;
  const { data: providers } = useAdminProviders();
  const closePaper = useClosePaperSignal();
  const refreshPaper = useRefreshPaperPositions();
  const autoDiscover = useAutoDiscoverSignals();

  const openPositionsCount = useMemo(
    () => (paperResp?.positions ?? []).filter((p) => p.status === "open").length,
    [paperResp]
  );
  // A pending or failed read proves nothing about the counts, so the surfaces print "—".
  const paperKnown = !paperPending && !paperFailed;
  const statsKnown = !statsPending && !statsFailed;

  const llmSummary = useMemo(() => {
    const llms = (providers ?? []).filter((p) => String(p.category) === "llm");
    const primary = llms.find((p) => p.enabled !== false && String(p.status) === "active") ?? llms[0];
    if (!primary) return { label: null as string | null, healthy: false, error: null as string | null };
    const st = String(primary.status ?? "");
    return {
      label: String(primary.provider_name ?? primary.name ?? ""),
      healthy: primary.enabled !== false && st === "active",
      error: primary.last_error ? String(primary.last_error) : null,
    };
  }, [providers]);

  const handleRefreshPaper = () => {
    refreshPaper.mutate(undefined, {
      onSuccess: (r) =>
        notify("模拟盯盘已刷新", `在跑 ${r.open} · 更新 ${r.updated} · 自动平仓 ${r.closed}`, "bull"),
      onError: (e) => notify("刷新失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  const handleAutoDiscover = () => {
    autoDiscover.mutate(
      { market, open_paper: true, max_signals: 5 },
      {
        onSuccess: (r) =>
          notify(
            r.created_count > 0 ? "信号已入池并开启模拟盯盘" : "暂无新增异动信号",
            r.created_count > 0
              ? `新入池 ${r.created_count} 条信号 · 已自动建模拟仓 ${r.paper_opened} 笔`
              : "近期异动信号已在跟踪列表中，可点击「盯盘刷新」更新盈亏",
            r.created_count > 0 ? "bull" : "amber"
          ),
        onError: (e) => notify("扫描入池失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ResearchTopBar
        activeTab={tab}
        onChangeTab={setTab}
        totalPositions={statsKnown ? stats?.total_positions ?? null : null}
        openPositions={paperKnown ? openPositionsCount : null}
        refreshingPaper={refreshPaper.isPending}
        onRefreshPaper={handleRefreshPaper}
        discoveringSignals={autoDiscover.isPending}
        onAutoDiscoverSignals={handleAutoDiscover}
        activeLlmLabel={llmSummary.label}
        activeLlmHealthy={llmSummary.healthy}
        activeLlmError={llmSummary.error}
      />

      <WorkbenchEmbedProvider>
        <Suspense fallback={<ResearchLoader />}>
          {tab === "signals" && (
            <div className="pb-6">
              {!zenMode && (
                <div className="w-full px-4 pt-4 lg:px-6">
                  <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
                    {/* Left: Signal Source Real Paper Scoreboard */}
                    <VoltCard className="p-4">
                      <div className="mb-3 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                          <Award className="size-4 text-accent-text" />
                          <span>信号源 Paper 真实胜率榜</span>
                        </div>
                        <span className="tnum font-mono text-[11px] text-text-3">
                          {statsFailed ? (
                            "统计读取失败"
                          ) : !statsKnown || stats == null ? (
                            "总跟踪 —"
                          ) : (
                            <>
                              总跟踪 <CountUp to={stats.total_positions} from={0} /> 笔
                            </>
                          )}
                        </span>
                      </div>
                      {statsFailed ? (
                        <div className="rounded-xl border border-dashed border-border bg-surface/60 px-4 py-6 text-center text-[12.5px] text-text-2">
                          信号源统计读取失败，暂时无法确认各信号源的跟踪笔数与胜率。
                        </div>
                      ) : !statsKnown || stats == null ? (
                        <RowsSkeleton rows={3} />
                      ) : stats.sources.length === 0 ? (
                        <div className="rounded-xl border border-dashed border-border bg-surface/60 px-4 py-6 text-center text-[12.5px] text-text-2">
                          暂无模拟观察记录，点击下方任意信号开启「模拟观察」即可累计各信号源真实胜率与盈亏归因。
                        </div>
                      ) : (
                        <div className="divide-y divide-border/70">
                          {stats!.sources.map((s) => {
                            const winPct = Math.min(100, Math.max(0, s.win_rate_pct));
                            return (
                              <div key={s.source_type} className="flex items-center justify-between gap-4 py-2.5">
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="truncate text-[13px] font-semibold text-text">
                                      {formatSourceTypeCn(s.source_type)}
                                    </span>
                                    <span className="tnum shrink-0 font-mono text-[11px] text-text-3">
                                      总 {s.total} · 在跑 {s.open} · 已平 {s.closed}
                                    </span>
                                  </div>
                                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
                                    <div
                                      className="h-full rounded-full bg-accent transition-all duration-300"
                                      style={{ width: `${Math.max(4, winPct)}%` }}
                                    />
                                  </div>
                                </div>
                                <div className="tnum shrink-0 text-right font-mono text-[12px]">
                                  <div className="font-semibold text-accent-text">
                                    胜率 {s.win_rate_pct.toFixed(1)}%
                                  </div>
                                  <div
                                    className={
                                      signedTone(s.total_pnl_usdt) === "bull"
                                        ? "text-bull"
                                        : signedTone(s.total_pnl_usdt) === "bear"
                                          ? "text-bear"
                                          : "text-text-2"
                                    }
                                  >
                                    {formatSignedCurrency(s.total_pnl_usdt)}
                                  </div>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </VoltCard>

                    {/* Right: Live Paper Positions Watch */}
                    <VoltCard className="p-4">
                      <div className="mb-3 flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                          信号模拟持仓明细 ({paperKnown ? paperResp?.positions.length ?? 0 : "—"})
                        </span>
                        <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-text-3">
                          <span
                            className={cn(
                              "size-2 rounded-full",
                              paperKnown && openPositionsCount > 0 ? "bg-bull" : "bg-text-3"
                            )}
                          />
                          <span>在跑 {paperKnown ? openPositionsCount : "—"} 笔</span>
                        </span>
                      </div>
                      {paperFailed ? (
                        <div className="rounded-xl border border-dashed border-border bg-surface/60 px-4 py-6 text-center text-[12.5px] text-text-2">
                          模拟持仓读取失败，暂时无法确认在跑的模拟仓位。
                        </div>
                      ) : !paperKnown ? (
                        <RowsSkeleton rows={3} />
                      ) : (paperResp?.positions ?? []).length === 0 ? (
                        <div className="rounded-xl border border-dashed border-border bg-surface/60 px-4 py-6 text-center text-[12.5px] text-text-2">
                          尚无模拟建仓，可在作战终端或下方信号中枢中开启 72h 零资金模拟观察。
                        </div>
                      ) : (
                        <div className="max-h-[220px] divide-y divide-border/70 overflow-y-auto font-mono text-[12px]">
                          {paperResp!.positions.slice(0, 12).map((p) => (
                            <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                              <div className="flex min-w-0 items-center">
                                <SymbolIcon symbol={p.symbol} size="sm" className="mr-2" />
                                <span className="font-semibold text-text">{p.symbol}</span>
                                <span
                                  className={cn(
                                    "ml-2 rounded px-1.5 py-0.5 text-[11px] font-semibold",
                                    p.side.toLowerCase() === "short"
                                      ? "bg-bear-soft text-bear"
                                      : "bg-bull-soft text-bull"
                                  )}
                                >
                                  {p.side.toLowerCase() === "short" ? "做空" : "做多"}
                                </span>
                                <span className="tnum ml-2 text-[11.5px] text-text-3">
                                  @ {formatPrice(p.entry_price, p.symbol)}
                                </span>
                              </div>
                              <div className="flex items-center gap-2">
                                <span
                                  className={cn(
                                    "tnum font-semibold",
                                    signedTone(p.pnl_pct, 2) === "bull"
                                      ? "text-bull"
                                      : signedTone(p.pnl_pct, 2) === "bear"
                                        ? "text-bear"
                                        : "text-text-2"
                                  )}
                                >
                                  {formatSignedPct(p.pnl_pct, 2)}
                                </span>
                                {p.status === "open" ? (
                                  confirmCloseId === p.id ? (
                                    <div className="flex items-center gap-1">
                                      <VoltButton size="sm" variant="ghost" onClick={() => setConfirmCloseId(null)}>
                                        取消
                                      </VoltButton>
                                      <VoltButton
                                        size="sm"
                                        variant="danger"
                                        disabled={closePaper.isPending}
                                        onClick={() =>
                                          closePaper.mutate(
                                            { signalId: p.signal_id },
                                            {
                                              onSuccess: () => {
                                                setConfirmCloseId(null);
                                                notify("模拟持仓已结算", `${p.symbol} 胜率统计已同步更新`, "bull");
                                              },
                                              onError: (e) =>
                                                notify("平仓失败", e instanceof Error ? e.message : "请重试", "bear"),
                                            }
                                          )
                                        }
                                      >
                                        确认平仓
                                      </VoltButton>
                                    </div>
                                  ) : (
                                    <VoltButton size="sm" variant="secondary" onClick={() => setConfirmCloseId(p.id)}>
                                      平仓
                                    </VoltButton>
                                  )
                                ) : (
                                  <span className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] text-text-2">
                                    {p.exit_reason ? formatExitReasonCn(p.exit_reason) : "已平仓"}
                                  </span>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </VoltCard>
                  </div>
                </div>
              )}
              <SignalCenterPage />
            </div>
          )}

          {tab === "ai" && (
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <AIResearchRoomPage />
            </div>
          )}

          {tab === "factors" && (
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 lg:px-6">
              <FactorLabPanel
                onAnalyzeSymbol={(sym) => {
                  if (sym) {
                    navigate(`/research?tab=ai&symbol=${encodeURIComponent(sym)}`);
                  } else {
                    setTab("ai");
                  }
                }}
              />
            </div>
          )}

          {tab === "rag" && (
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 lg:px-6">
              <RagWorkspacePanel />
            </div>
          )}

          {tab === "agents" && (
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <AgentPlatformPage />
            </div>
          )}

          {tab === "sentiment" && (
            <div className="space-y-4 pb-6">
              <MarketSentimentPage />
            </div>
          )}
        </Suspense>
      </WorkbenchEmbedProvider>
    </div>
  );
}
