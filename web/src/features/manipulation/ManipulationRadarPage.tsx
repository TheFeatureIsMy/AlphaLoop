import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fetchWsTicket } from "@/lib/api";
import {
  useManipulationAlerts,
  useManipulationCaseDetail,
  useManipulationCases,
  useManipulationScores,
  useManipulationSignals,
  useManipulationTrainingStats,
  useMarketSnapshot,
  usePromoteScannerHit,
  usePushManipulationSignal,
  useRunMarketScan,
  useScannerHits,
  useTrainManipulationModel,
} from "@/lib/hooks";
import { getSectorMeta, symbolMatchesMarket, useMarketScope } from "@/lib/market";
import { useThesisStore } from "@/lib/thesisStore";
import { useToast } from "@/lib/toast";
import type {
  ManipulationCaseSummary,
  MarketBreadthSummary,
  ScannerHitItem,
  SectorHeatmapEntry,
} from "@/lib/types";
import { useZenMode } from "@/lib/zen";
import { apiUrl } from "@/shared/config";
import { componentScorePct, isHighRiskLevel, mergeLiveRows, normalizeStageKey } from "./radarHelpers";
import { RadarCaseDrawer, RadarCreateModal, RadarWatchlistModal } from "./RadarModalsAndDrawers";
import { RadarReplayStage } from "./RadarReplayStage";
import { RadarSuspectMatrix } from "./RadarSuspectMatrix";
import { RadarTopBar, type RadarViewMode } from "./RadarTopBar";
import { RadarVerdictTicket } from "./RadarVerdictTicket";

export default function ManipulationRadarPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { notify } = useToast();
  const { zenMode } = useZenMode();
  const { market, meta } = useMarketScope();
  const { demoMode, excludedSymbols, setExcludedSymbols } = useThesisStore();
  const [searchParams, setSearchParams] = useSearchParams();

  const [viewMode, setViewMode] = useState<RadarViewMode>(() =>
    searchParams.get("mode") === "cases" ? "cases" : "live"
  );
  const [radarSector, setRadarSector] = useState<string>("all");
  const radarSectorMeta = getSectorMeta(radarSector);
  const [wsLive, setWsLive] = useState(false);
  const [caseStatusFilter, setCaseStatusFilter] = useState<"all" | "active" | "resolved">("all");

  useEffect(() => {
    let ws: WebSocket | null = null;
    let cancelled = false;
    fetchWsTicket()
      .then((ticket) => {
        if (cancelled) return;
        const httpUrl = apiUrl(`/api/v2/manipulation/stream?ticket=${encodeURIComponent(ticket)}`);
        const wsUrl = httpUrl.startsWith("http")
          ? httpUrl.replace(/^http/, "ws")
          : `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}${httpUrl}`;
        ws = new WebSocket(wsUrl);
        ws.onopen = () => !cancelled && setWsLive(true);
        ws.onclose = () => !cancelled && setWsLive(false);
        ws.onerror = () => !cancelled && setWsLive(false);
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(String(ev.data)) as { type?: string };
            if (
              msg.type === "case_created" ||
              msg.type === "stage_changed" ||
              msg.type === "new_case" ||
              msg.type === "stage_change"
            ) {
              qc.invalidateQueries({ queryKey: ["manipulation"] });
            }
          } catch {
            // ignore non-json frame
          }
        };
      })
      .catch(() => {
        if (!cancelled) setWsLive(false);
      });
    return () => {
      cancelled = true;
      ws?.close();
    };
  }, [qc]);

  const { data: scores, isLoading: scoresLoading } = useManipulationScores();
  // Always load ALL cases (active + historical) so Case Archive mode shows full historical forensics
  const { data: allCases, isLoading: casesLoading } = useManipulationCases(false);
  const { data: alerts } = useManipulationAlerts();
  const { data: signalsData } = useManipulationSignals("conservative");
  const { data: trainingStats } = useManipulationTrainingStats();
  // The endpoint answers `data_source_unavailable` with placeholder zeros; those are not a count.
  const trainingStatsKnown = trainingStats?.state === "healthy";
  const { data: marketHitsResp } = useScannerHits(undefined, 20, market, radarSector);

  // Share the cached market snapshot with Homepage / so navigating / -> /radar is instant!
  const snapshotQ = useMarketSnapshot(market, radarSector, demoMode, {
    limit: 100,
    refetchInterval: 12_000,
  });

  const runMarketSweep = useRunMarketScan();
  const promoteHitMut = usePromoteScannerHit();
  const trainMut = useTrainManipulationModel();
  const pushSignalMut = usePushManipulationSignal();

  const [showCreate, setShowCreate] = useState(() => searchParams.get("create") === "1");
  const [createInitialMode, setCreateInitialMode] = useState<"realtime" | "historical">("realtime");
  const [showWatchlist, setShowWatchlist] = useState(false);
  const [createSymbol, setCreateSymbol] = useState(() => searchParams.get("symbol") || meta.defaultSymbol);
  const [lockedMarketSymbol, setLockedMarketSymbol] = useState<string | null>(
    () => searchParams.get("symbol") || null
  );
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [stageFilter, setStageFilter] = useState<string>("all");
  const [drawerCaseId, setDrawerCaseId] = useState<string | null>(null);

  useEffect(() => {
    setRadarSector("all");
    setCreateSymbol(meta.defaultSymbol);
    if (!searchParams.get("symbol")) {
      setLockedMarketSymbol(null);
    }
    setSelectedCaseId(null);
  }, [market, meta.defaultSymbol]);

  useEffect(() => {
    const sym = searchParams.get("symbol");
    const wantCreate = searchParams.get("create") === "1";
    const modeParam = searchParams.get("mode");
    if (modeParam === "cases" || modeParam === "live") {
      setViewMode(modeParam);
    }
    if (!sym && !wantCreate) return;
    if (sym) {
      setLockedMarketSymbol(sym);
      setCreateSymbol(sym);
    }
    if (wantCreate) {
      setCreateInitialMode("realtime");
      setShowCreate(true);
    }
    const next = new URLSearchParams(searchParams);
    next.delete("create");
    next.delete("symbol");
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams]);

  const handleChangeViewMode = (nextMode: RadarViewMode) => {
    setViewMode(nextMode);
    const p = new URLSearchParams(searchParams);
    p.set("mode", nextMode);
    setSearchParams(p, { replace: true });
  };

  const scoreList = useMemo(
    () => (scores ?? []).filter((s) => market === "all" || symbolMatchesMarket(s.symbol, market)),
    [scores, market]
  );

  const marketHits = useMemo(() => {
    const base =
      marketHitsResp?.items && marketHitsResp.items.length > 0
        ? marketHitsResp.items
        : snapshotQ.data?.items ?? [];
    const seen = new Set<string>();
    const out: ScannerHitItem[] = [];
    for (const h of base) {
      const mktOk = market === "all" || h.market_id === market || symbolMatchesMarket(h.symbol, market);
      const secOk = radarSector === "all" || !h.sector_id || h.sector_id === radarSector;
      if (mktOk && secOk && !seen.has(h.symbol)) {
        seen.add(h.symbol);
        out.push(h);
      }
    }
    return out;
  }, [marketHitsResp, snapshotQ.data, market, radarSector]);

  const radarSectorHeatmap = snapshotQ.data?.sector_heatmap ?? [];

  // Blacklist comes from the backend risk verdict only; a client-side score or volatility
  // heuristic here would fabricate a "high risk" label the backend never issued.
  const highRiskBlacklist = useMemo(
    () => scoreList.filter((s) => isHighRiskLevel(s.risk_level)).map((s) => s.symbol).slice(0, 8),
    [scoreList]
  );

  const scopedCases = useMemo(
    () => (allCases ?? []).filter((c) => market === "all" || symbolMatchesMarket(c.symbol, market)),
    [allCases, market]
  );

  const scopedAlerts = useMemo(
    () =>
      (alerts ?? []).filter((a) => {
        if (market === "all") return true;
        if (typeof a.symbol === "string" && a.symbol.trim()) {
          return symbolMatchesMarket(a.symbol, market);
        }
        return true;
      }),
    [alerts, market]
  );

  const filteredCases = useMemo(() => {
    if (stageFilter === "all") return scopedCases;
    return scopedCases.filter((c) => normalizeStageKey(c.lifecycle_stage) === stageFilter);
  }, [scopedCases, stageFilter]);

  const byStage = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const c of scopedCases) {
      const k = (c.lifecycle_stage ?? "").toLowerCase();
      counts[k] = (counts[k] ?? 0) + 1;
    }
    // Scoped counts only: the overview's by_stage is unfiltered, so falling back to it would
    // show global stage totals next to a market-scoped list that holds none of them.
    return counts;
  }, [scopedCases]);

  // Active case in Cases mode vs linked case in Live mode
  const selectedCase: ManipulationCaseSummary | undefined = useMemo(() => {
    if (viewMode === "cases") {
      if (selectedCaseId) {
        const exact = filteredCases.find((c) => c.id === selectedCaseId);
        if (exact) return exact;
      }
      return filteredCases[0];
    }
    return undefined;
  }, [viewMode, selectedCaseId, filteredCases]);

  // The default target is the first row of the list the user can actually see. `marketHits[0]` was
  // the first *snapshot* row in insertion order — unscored, so it sorted below every scored row and
  // the panel opened on a symbol the list never rendered.
  const liveUniverse = useMemo(() => mergeLiveRows(marketHits, scoreList), [marketHits, scoreList]);

  const liveTargetSymbol = lockedMarketSymbol ?? liveUniverse[0]?.symbol ?? meta.defaultSymbol;

  const activeTargetSymbol =
    viewMode === "cases" ? (selectedCase?.symbol ?? liveTargetSymbol) : liveTargetSymbol;

  // In live mode, only attach a case if that exact symbol currently has an active (non-closed) case
  const linkedCaseForLive = useMemo(
    () =>
      scopedCases.find((c) => {
        if (c.symbol !== liveTargetSymbol) return false;
        const stage = normalizeStageKey(c.lifecycle_stage);
        return stage !== "closed" && stage !== "resolved";
      }),
    [scopedCases, liveTargetSymbol]
  );

  const effectiveCase = viewMode === "cases" ? selectedCase : linkedCaseForLive;
  const { data: stageCaseDetail } = useManipulationCaseDetail(effectiveCase?.id ?? null);

  const lead = scoreList.find((s) => s.symbol === activeTargetSymbol);
  // null = unknown: children must render "—" and a neutral verdict, never a fabricated 0. A scan
  // nobody could measure persists 0 with `assessed: false`, which is unknown, not a calm reading.
  const rawLeadPct = componentScorePct(lead?.manipulation_score, lead?.data_quality, "assessed");
  const leadScorePct = rawLeadPct === null ? null : Math.round(rawLeadPct);
  const activeMarketHit = marketHits.find((h) => h.symbol === activeTargetSymbol);

  const liveAnomalyCount = useMemo(
    () => scoreList.filter((s) => isHighRiskLevel(s.risk_level)).length,
    [scoreList]
  );

  const matchedSymbolSignal = useMemo(() => {
    const list = signalsData?.signals ?? [];
    const exact = list.find((s) => s.symbol === activeTargetSymbol);
    return exact?.signal;
  }, [signalsData, activeTargetSymbol]);

  const mergedBlacklist = useMemo(
    () => Array.from(new Set([...excludedSymbols, ...highRiskBlacklist])),
    [excludedSymbols, highRiskBlacklist]
  );

  const handleSelectSymbol = (sym: string) => {
    setLockedMarketSymbol(sym);
  };

  const handleSelectCase = (caseItem: ManipulationCaseSummary) => {
    setSelectedCaseId(caseItem.id);
    setLockedMarketSymbol(caseItem.symbol);
  };

  // Alt+ArrowUp / Alt+ArrowDown keyboard stepping across active surveillance or case list
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
      const delta = e.key === "ArrowDown" ? 1 : -1;
      if (viewMode === "cases") {
        if (filteredCases.length === 0) return;
        e.preventDefault();
        const curIdx = filteredCases.findIndex((c) => c.id === selectedCase?.id);
        const nextIdx = curIdx < 0 ? 0 : (curIdx + delta + filteredCases.length) % filteredCases.length;
        handleSelectCase(filteredCases[nextIdx]);
      } else {
        const syms = liveUniverse.map((r) => r.symbol);
        if (syms.length === 0) return;
        e.preventDefault();
        const curIdx = syms.indexOf(liveTargetSymbol);
        const nextIdx = curIdx < 0 ? 0 : (curIdx + delta + syms.length) % syms.length;
        setLockedMarketSymbol(syms[nextIdx]);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [viewMode, filteredCases, selectedCase?.id, liveUniverse, liveTargetSymbol]);

  const handleJumpToCase = (caseItem: ManipulationCaseSummary) => {
    setSelectedCaseId(caseItem.id);
    setLockedMarketSymbol(caseItem.symbol);
    handleChangeViewMode("cases");
  };

  const handleOpenCreate = (defaultMode: "realtime" | "historical" = "realtime") => {
    setCreateInitialMode(defaultMode);
    setCreateSymbol(activeTargetSymbol);
    setShowCreate(true);
  };

  const handleToggleExcludeSymbol = (sym: string) => {
    const exists = excludedSymbols.includes(sym);
    const next = exists ? excludedSymbols.filter((s) => s !== sym) : [...excludedSymbols, sym];
    setExcludedSymbols(next);
    notify(
      exists ? `已解除隔离 ${sym}` : `已加入防骗炮黑名单`,
      exists ? `${sym} 恢复正常策略选股权限` : `${sym} 将在策略工坊回测与自动巡检中被自动排除`,
      exists ? "bull" : "amber"
    );
  };

  const handleExportBlacklist = () => {
    if (mergedBlacklist.length === 0) return;
    setExcludedSymbols(mergedBlacklist);
    navigate(
      `/factory?market=${encodeURIComponent(market)}&sector=${encodeURIComponent(radarSector)}&exclude_symbols=${encodeURIComponent(mergedBlacklist.join(","))}`
    );
    notify(
      "已携高危名单前往策略工坊",
      `已隔离 ${mergedBlacklist.length} 只高危标的并注入策略黑名单`,
      "amber"
    );
  };

  const handleFullMarketRadarSweep = () => {
    runMarketSweep.mutate(
      {
        preset_id: "composite",
        market_id: market,
        sector_id: radarSector,
        quote_asset: meta.quoteAsset === "*" ? undefined : meta.quoteAsset,
        min_24h_volume: 10_000_000,
        top_k: 12,
        cooldown_minutes: 0,
        allow_offline_benchmark: demoMode,
      },
      {
        onSuccess: (res) => {
          const first = res.hits[0] ?? res.candidates[0];
          if (first) setLockedMarketSymbol(first.symbol);
          notify(
            `全市场实时扫盘完成 (${meta.shortLabel})`,
            `扫描 ${res.funnel.total_scanned} 标的 → 捕获 ${res.hits.length || res.candidates.length} 个异动目标`,
            "bull"
          );
        },
        onError: (e) => notify("全市场扫盘失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const handleTrainModel = () => {
    trainMut.mutate(undefined, {
      onSuccess: (r) =>
        notify(
          r.trained ? "ML 模型训练完成" : "样本暂不足训练阈值",
          r.trained
            ? `${r.model_type} · ${r.sample_count} 样本已上线推理`
            : `当前仅 ${r.sample_count}/${r.min_samples} 条样本，继续使用规则推理兜底`,
          r.trained ? "bull" : "amber"
        ),
      onError: (e) => notify("ML 训练失败", e instanceof Error ? e.message : "请求异常", "bear"),
    });
  };

  const handleFollowPaper = () => {
    if (effectiveCase?.id) {
      pushSignalMut.mutate(
        { caseId: effectiveCase.id, profile: "aggressive", timeframe: "15m" },
        {
          onSuccess: () => notify("已推入模拟跟单", `${activeTargetSymbol} 案件反制信号已写入模拟队列`, "bull"),
          onError: (e) => notify("跟单触发失败", e instanceof Error ? e.message : "请重试", "bear"),
        }
      );
    } else if (activeMarketHit?.id) {
      promoteHitMut.mutate(
        { hitId: activeMarketHit.id, openPaper: true },
        {
          onSuccess: (r) => notify("已开启模拟跟单", `${r.symbol} 已生成信号并开始零资金模拟验证`, "bull"),
          onError: (e) => notify("触发失败", e instanceof Error ? e.message : "请先扫描生成目标", "bear"),
        }
      );
    } else {
      handleFullMarketRadarSweep();
    }
  };

  const conservativeSignal = stageCaseDetail?.trading_signal?.conservative ?? matchedSymbolSignal;
  const aggressiveSignal = stageCaseDetail?.trading_signal?.aggressive;

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      <RadarTopBar
        viewMode={viewMode}
        onChangeViewMode={handleChangeViewMode}
        liveAnomalyCount={liveAnomalyCount}
        casesCount={scopedCases.length}
        wsLive={wsLive}
        isFetchingSnapshot={snapshotQ.isFetching}
        lastUpdatedAt={snapshotQ.dataUpdatedAt}
        sweeping={runMarketSweep.isPending}
        training={trainMut.isPending}
        sampleCount={trainingStatsKnown ? trainingStats?.total_samples ?? null : null}
        minSamples={trainingStatsKnown ? trainingStats?.ml_model_status?.min_samples ?? null : null}
        blacklistCount={mergedBlacklist.length}
        onRunSweep={handleFullMarketRadarSweep}
        onOpenCreate={handleOpenCreate}
        onOpenWatchlist={() => setShowWatchlist(true)}
        onTrainModel={handleTrainModel}
        onExportBlacklist={handleExportBlacklist}
      />

      <div className="quant-canvas flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto p-3.5 lg:p-4 xl:flex-row xl:overflow-hidden">
        {!zenMode && (
          <div className="w-full shrink-0 xl:h-full xl:w-[344px] 2xl:w-[380px]">
            <RadarSuspectMatrix
              viewMode={viewMode}
              marketShortLabel={meta.shortLabel}
              radarSector={radarSector}
              radarSectorName={radarSectorMeta?.name}
              onSelectSector={setRadarSector}
              byStage={byStage}
              stageFilter={stageFilter}
              onSelectStage={setStageFilter}
              totalCasesCount={scopedCases.length}
              caseStatusFilter={caseStatusFilter}
              onChangeCaseStatusFilter={setCaseStatusFilter}
              marketHits={marketHits}
              scoreList={scoreList}
              filteredCases={filteredCases}
              loading={snapshotQ.isLoading || scoresLoading}
              casesLoading={casesLoading}
              scopedAlerts={scopedAlerts}
              activeTargetSymbol={activeTargetSymbol}
              selectedCaseId={selectedCase?.id ?? null}
              excludedSymbols={excludedSymbols}
              onSelectSymbol={handleSelectSymbol}
              onSelectCase={handleSelectCase}
              onOpenCaseDrawer={(id) => setDrawerCaseId(id)}
              onToggleExcludeSymbol={handleToggleExcludeSymbol}
              onOpenHistoricalScan={() => handleOpenCreate("historical")}
            />
          </div>
        )}

        <RadarReplayStage
          viewMode={viewMode}
          symbol={activeTargetSymbol}
          lead={lead}
          leadScorePct={leadScorePct}
          activeCase={effectiveCase}
          caseDetail={stageCaseDetail}
          activeHit={activeMarketHit}
          sectorHeatmap={radarSectorHeatmap}
          radarSector={radarSector}
          onSelectSector={setRadarSector}
          onOpenCreate={handleOpenCreate}
          onJumpToCase={handleJumpToCase}
        />

        {!zenMode && (
          <RadarVerdictTicket
            viewMode={viewMode}
            symbol={activeTargetSymbol}
            lead={lead}
            leadScorePct={leadScorePct}
            activeCase={effectiveCase}
            caseDetail={stageCaseDetail}
            activeHit={activeMarketHit}
            isExcluded={excludedSymbols.includes(activeTargetSymbol)}
            excludedSymbols={excludedSymbols}
            mergedBlacklist={mergedBlacklist}
            conservativeSignal={conservativeSignal}
            aggressiveSignal={aggressiveSignal}
            counterActionBusy={promoteHitMut.isPending || pushSignalMut.isPending}
            onToggleExclude={handleToggleExcludeSymbol}
            onExportBlacklist={handleExportBlacklist}
            onOpenCaseDetail={(id) => setDrawerCaseId(id)}
            onOpenHistoricalScan={() => handleOpenCreate("historical")}
            onFilterInFactory={() => navigate(`/factory?keyword=${encodeURIComponent(activeTargetSymbol)}`)}
            onFollowPaper={handleFollowPaper}
            onInjectBacktest={() =>
              navigate(`/factory?tab=backtest&universe=1&market=${market}&sector=${radarSector}`)
            }
            onSelectSymbol={handleSelectSymbol}
          />
        )}
      </div>

      {showCreate && (
        <RadarCreateModal
          initialSymbol={createSymbol}
          initialMode={createInitialMode}
          onClose={() => setShowCreate(false)}
        />
      )}
      {showWatchlist && <RadarWatchlistModal onClose={() => setShowWatchlist(false)} />}
      {drawerCaseId && <RadarCaseDrawer caseId={drawerCaseId} onClose={() => setDrawerCaseId(null)} />}
    </div>
  );
}
