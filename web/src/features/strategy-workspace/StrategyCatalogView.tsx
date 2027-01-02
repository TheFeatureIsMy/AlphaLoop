import { useEffect, useMemo, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import {
  Archive,
  ArrowDownUp,
  Copy,
  Cpu,
  LayoutGrid,
  List,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Sparkles,
  Star,
  Trash2,
} from "lucide-react";
import { api } from "@/lib/api";
import { formatDrawdownPct, formatSignedCurrency, formatSignedPct, formatStatusCn, signedTone } from "@/lib/format";
import { countPassedReadinessSummary } from "@/lib/readinessStatus";
import { statusTone } from "@/lib/statusTone";
import type { ReadinessCheck } from "@/lib/types";
import { useStrategyDeployments, type StrategyDeploymentItem } from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";
import { EmptyState } from "@/components/shell/EmptyState";
import { VoltButton } from "@/components/shell/VoltButton";
import type { StrategyCardBrief } from "./StrategyCardGrid";
import { useStrategyPrefs } from "./useStrategyPrefs";

function signedTextClass(value: number | null | undefined, decimals: number): string {
  const tone = signedTone(value, decimals);
  return tone === "bull" ? "text-bull" : tone === "bear" ? "text-bear" : "text-text-2";
}

interface WorkspaceSummary {
  versions?: Array<{
    version_no?: number;
    created_at?: string;
    rule_dsl?: {
      timeframe?: string;
      engine_profile?: string;
      symbols?: string[];
      universe?: { market_id?: string; mode?: string; top_k?: number };
      metadata?: { description?: string; tags?: string[] };
    };
  }>;
  recent_backtests?: Array<{
    id?: number;
    status?: string | null;
    total_return?: number | null;
    sharpe_ratio?: number | null;
    max_drawdown?: number | null;
    win_rate?: number | null;
    win_rate_unit_ambiguous?: boolean;
    result?: { universe_mode?: unknown };
  }>;
  readiness?: {
    checks?: ReadinessCheck[];
    passed_count?: number;
    total?: number;
  };
}

type MarketFilter = "all" | "a_share" | "us_stock" | "hk_stock" | "crypto";
type StatusFilter = "all" | "starred" | "backtested" | "draft" | "archived";
type SortKey = "default" | "return" | "sharpe" | "drawdown" | "winrate" | "name";

const MARKET_LABEL: Record<MarketFilter, string> = {
  all: "全部市场",
  a_share: "A股",
  us_stock: "美股",
  hk_stock: "港股",
  crypto: "Crypto",
};

function inferMarket(ws?: WorkspaceSummary): Exclude<MarketFilter, "all"> {
  const dsl = ws?.versions?.[0]?.rule_dsl;
  const mkt = dsl?.universe?.market_id;
  if (mkt === "a_share" || mkt === "us_stock" || mkt === "hk_stock" || mkt === "crypto") return mkt;
  const firstSym = String(dsl?.symbols?.[0] ?? "").toUpperCase();
  if (firstSym.endsWith(".SH") || firstSym.endsWith(".SZ") || firstSym.endsWith(".BJ")) return "a_share";
  if (firstSym.endsWith(".HK")) return "hk_stock";
  if (firstSym.includes("/") || firstSym.endsWith("USDT")) return "crypto";
  if (/^[A-Z]{1,5}$/.test(firstSym)) return "us_stock";
  return "crypto";
}

/** Backtest win rates are persisted as PERCENT (0–100) — a genuine 0.5% must never be rescaled to 50%. */
function normalizeWinRate(raw: number | null | undefined): number | null {
  if (raw == null || !Number.isFinite(Number(raw))) return null;
  return Number(raw);
}

/** A stored win rate in (0, 1] that the run's own trades cannot resolve to percent or fraction. */
const WIN_RATE_UNIT_UNKNOWN_HINT =
  "该回测记录的胜率单位无法判定（历史记录可能按 0–1 的比例存储），因此不展示数值";

type MetricAvailability = {
  wsLoading: boolean;
  wsError: boolean;
  backtestCount: number;
  completedCount: number;
  newestRunStatus: string | null;
  hasLiveDep: boolean;
};

/** A dash has to say why it is a dash, so every missing metric carries a reachable reason. */
function missingMetricHint(r: MetricAvailability, label: string, alsoFromLive = false): string {
  if (r.wsLoading) return "工作区数据同步中，指标尚未返回";
  if (r.wsError) return "工作区数据加载失败，指标不可用";
  if (r.backtestCount === 0) {
    return alsoFromLive && r.hasLiveDep
      ? `该策略尚无回测记录，模拟运行也未记录${label}`
      : `该策略尚无回测记录，${label}不可用`;
  }
  if (r.completedCount === 0) {
    return `该策略的回测尚未完成（最近一次：${formatStatusCn(r.newestRunStatus ?? "unknown")}），${label}不可用`;
  }
  return alsoFromLive && r.hasLiveDep
    ? `最近一次已完成回测未记录${label}，模拟运行也未记录`
    : `最近一次已完成回测未记录${label}`;
}

/**
 * 全铺满高密度策略总表（轻松支撑 50~200+ 策略的检索、星标置顶、多维筛选与指标横向排序对比）
 */
export function StrategyCatalogView({
  strategies,
  activeStrategyId,
  onOpenStrategy,
  onOpenCanvas,
  onNewStrategy,
  onOpenAI,
  onDuplicateStrategy,
  onRenameStrategy,
  onArchiveStrategy,
  onDeleteStrategy,
}: {
  strategies: StrategyCardBrief[];
  activeStrategyId: string | null;
  onOpenStrategy: (id: string) => void;
  onOpenCanvas: (id: string) => void;
  onNewStrategy: () => void;
  onOpenAI: () => void;
  onDuplicateStrategy: (s: StrategyCardBrief) => void;
  onRenameStrategy: (s: StrategyCardBrief) => void;
  onArchiveStrategy: (s: StrategyCardBrief) => void;
  onDeleteStrategy: (s: StrategyCardBrief) => void;
}) {
  const { isStarred, toggleStar } = useStrategyPrefs();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [marketFilter, setMarketFilter] = useState<MarketFilter>("all");
  const [sortKey, setSortKey] = useState<SortKey>("default");
  const [sortDesc, setSortDesc] = useState(true);
  const [viewMode, setViewMode] = useState<"table" | "cards">("table");
  const [openRowMenuId, setOpenRowMenuId] = useState<string | null>(null);

  useEffect(() => {
    if (!openRowMenuId) return;
    const onDocDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target?.closest("[data-row-menu]")) setOpenRowMenuId(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenRowMenuId(null);
    };
    document.addEventListener("mousedown", onDocDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [openRowMenuId]);

  const { data: deploymentsData } = useStrategyDeployments();
  const depByStrategyId = useMemo(() => {
    const map = new Map<string, StrategyDeploymentItem[]>();
    for (const d of deploymentsData?.deployments ?? []) {
      if (!d.strategy_id) continue;
      const arr = map.get(d.strategy_id) ?? [];
      arr.push(d);
      map.set(d.strategy_id, arr);
    }
    return map;
  }, [deploymentsData]);

  // One request per strategy would open the whole catalog at once; load in chunks so a
  // 200-strategy catalog never fires 200 parallel requests. Queued rows stay "同步中…".
  const WORKSPACE_CHUNK = 20;
  const [loadedCount, setLoadedCount] = useState(WORKSPACE_CHUNK);
  const wsQueries = useQueries({
    queries: strategies.map((s, i) => ({
      queryKey: ["strategies", s.id, "workspace"],
      queryFn: () => api.get<WorkspaceSummary>(`/api/v2/strategies/${s.id}/workspace`),
      staleTime: 60_000,
      enabled: i < loadedCount,
    })),
  });

  useEffect(() => {
    if (loadedCount >= strategies.length) return;
    if (wsQueries.slice(0, loadedCount).some((q) => q.isPending)) return;
    setLoadedCount((count) => Math.min(strategies.length, count + WORKSPACE_CHUNK));
  }, [wsQueries, loadedCount, strategies.length]);

  const rows = useMemo(() => {
    return strategies.map((s, idx) => {
      const qState = wsQueries[idx];
      const ws = qState?.data;
      const wsLoading = Boolean(qState?.isPending);
      const wsError = Boolean(qState?.isError);
      const latestVer = ws?.versions?.[0];
      const backtests = ws?.recent_backtests ?? [];
      // Only a completed run carries metrics; a pending, running or failed one has none, so
      // the newest completed run is the only one that can describe backtested performance.
      const latestBt = backtests.find((b) => b.status === "completed") ?? null;
      const completedCount = backtests.filter((b) => b.status === "completed").length;
      const marketId = inferMarket(ws);
      const isUniverse = Boolean(latestBt?.result?.universe_mode);
      const readiness = countPassedReadinessSummary(ws?.readiness);
      const dsl = latestVer?.rule_dsl;
      const dslProfile = typeof dsl?.engine_profile === "string" ? dsl.engine_profile : null;
      const allDeps = deploymentsData?.deployments ?? [];
      const linkedDeps = (() => {
        const direct = depByStrategyId.get(s.id) ?? [];
        if (direct.length > 0) return direct;
        return allDeps.filter(
          (d) =>
            !d.strategy_id &&
            (d.name === s.name ||
              (dslProfile != null && d.engine_profile === dslProfile)),
        );
      })();
      const activeDep = linkedDeps.find((d) => d.status === "active") ?? null;
      const pausedDep = linkedDeps.find((d) => d.status === "paused") ?? null;
      const liveDep = activeDep ?? pausedDep;
      const isApex = dsl?.engine_profile === "apex_512_monster_4h";
      const isAdaptiveDna = dsl?.engine_profile === "adaptive_dna_v3_1h";
      const isDynamic =
        isApex ||
        isAdaptiveDna ||
        dsl?.universe?.mode === "dynamic_screener" ||
        dsl?.universe?.mode === "scanner_replay";
      const dnaEngineCount = Array.isArray((dsl as { adaptive_dna_config?: { engines?: unknown[] } } | null)?.adaptive_dna_config?.engines)
        ? ((dsl as { adaptive_dna_config?: { engines?: unknown[] } }).adaptive_dna_config?.engines?.length ?? 7)
        : 7;
      const universeLabel = isAdaptiveDna
        ? `全币安 514 纯加密永续 · 自进化 ${dnaEngineCount} 引擎`
        : isApex
          ? "全币安 500+ USDT 永续 · 动态扫描"
          : isDynamic
            ? dsl?.universe?.top_k
              ? `全市场动态扫描 Top ${dsl.universe.top_k}`
              : "全市场动态扫描"
          : null;
      // Only the paper ledger is aggregated server-side, so a broker/live deployment's
      // `total_pnl` is realized-only and must not be presented as a total return.
      const liveDepPnlKnown = liveDep != null && liveDep.total_pnl_known !== false;
      const liveDepPnl =
        liveDep != null
          ? Number(liveDepPnlKnown ? (liveDep.total_pnl ?? liveDep.realized_pnl ?? 0) : (liveDep.realized_pnl ?? 0))
          : null;
      const liveDepReturnPct =
        liveDep != null && liveDepPnl != null && Number(liveDep.capital_budget) > 0
          ? (liveDepPnl / Number(liveDep.capital_budget)) * 100
          : null;
      // A stored win rate in (0, 1] is either a genuine sub-1% reading or a legacy fraction the
      // run's own trades cannot decide between; such a value must not be printed, and the live
      // deployment must not silently stand in for it.
      const btWinAmbiguous = latestBt?.win_rate_unit_ambiguous === true;
      const effectiveWinRate = btWinAmbiguous
        ? null
        : normalizeWinRate(latestBt?.win_rate) ??
          (liveDep?.win_rate != null ? Number(liveDep.win_rate) : null);
      return {
        strategy: s,
        wsLoading,
        wsError,
        refetchWs: () => void qState?.refetch(),
        starred: isStarred(s.id),
        marketId,
        timeframe: latestVer?.rule_dsl?.timeframe ?? "1d",
        symbols: latestVer?.rule_dsl?.symbols ?? [],
        universeLabel,
        activeDep,
        pausedDep,
        liveDepPnl,
        liveDepReturnPct,
        liveDepPnlKnown,
        description: latestVer?.rule_dsl?.metadata?.description ?? "",
        versionNo: latestVer?.version_no ?? 1,
        backtestCount: backtests.length,
        completedCount,
        newestRunStatus: backtests[0]?.status ?? null,
        hasLiveDep: liveDep != null,
        totalReturn: latestBt?.total_return != null ? Number(latestBt.total_return) : null,
        sharpe: latestBt?.sharpe_ratio != null ? Number(latestBt.sharpe_ratio) : null,
        maxDrawdown: latestBt?.max_drawdown != null ? Number(latestBt.max_drawdown) : null,
        winRate: effectiveWinRate,
        winRateAmbiguous: btWinAmbiguous,
        readinessPassed: readiness.passed,
        readinessTotal: readiness.total,
        readinessKnown: readiness.known,
      };
    });
  }, [strategies, wsQueries, isStarred, depByStrategyId, deploymentsData]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = rows.filter((r) => {
      if (statusFilter === "starred" && !r.starred) return false;
      if (statusFilter === "backtested" && r.completedCount === 0) return false;
      if (statusFilter === "draft" && r.strategy.status !== "draft") return false;
      if (statusFilter === "archived" && r.strategy.status !== "archived") return false;
      if (statusFilter !== "archived" && r.strategy.status === "archived") return false;
      if (marketFilter !== "all" && r.marketId !== marketFilter) return false;
      if (!q) return true;
      return (
        r.strategy.name.toLowerCase().includes(q) ||
        r.symbols.some((sym) => sym.toLowerCase().includes(q)) ||
        r.description.toLowerCase().includes(q)
      );
    });

    const numCmp = (a: number | null, b: number | null, desc: boolean) => {
      if (a == null && b == null) return 0;
      if (a == null) return 1;
      if (b == null) return -1;
      return desc ? b - a : a - b;
    };

    return [...list].sort((a, b) => {
      if (sortKey === "default") {
        if (a.starred !== b.starred) return a.starred ? -1 : 1;
        return numCmp(a.totalReturn, b.totalReturn, true);
      }
      if (sortKey === "return") return numCmp(a.totalReturn, b.totalReturn, sortDesc);
      if (sortKey === "sharpe") return numCmp(a.sharpe, b.sharpe, sortDesc);
      if (sortKey === "drawdown") {
        const da = a.maxDrawdown != null ? Math.abs(a.maxDrawdown) : null;
        const db = b.maxDrawdown != null ? Math.abs(b.maxDrawdown) : null;
        return numCmp(da, db, !sortDesc); // smaller drawdown first by default
      }
      if (sortKey === "winrate") return numCmp(a.winRate, b.winRate, sortDesc);
      return sortDesc
        ? b.strategy.name.localeCompare(a.strategy.name, "zh-CN")
        : a.strategy.name.localeCompare(b.strategy.name, "zh-CN");
    });
  }, [rows, search, statusFilter, marketFilter, sortKey, sortDesc]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortDesc((v) => !v);
    else {
      setSortKey(key);
      setSortDesc(true);
    }
  };

  const starredCount = rows.filter((r) => r.starred && r.strategy.status !== "archived").length;
  const backtestedCount = rows.filter((r) => r.completedCount > 0 && r.strategy.status !== "archived").length;
  const archivedCount = rows.filter((r) => r.strategy.status === "archived").length;

  return (
    <div className="quant-canvas flex min-h-0 flex-1 flex-col overflow-hidden">
      {/* Top Filter & Sort Control Bar */}
      <div className="quant-topbar shrink-0 space-y-3 px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="font-display text-[19px] font-bold tracking-tight text-text">
              全部策略库
              <span className="tnum ml-2 font-mono text-[13px] font-medium text-text-3">
                {filtered.length} / {strategies.length}
              </span>
            </h1>
            <p className="mt-0.5 text-[12.5px] text-text-3">
              按收益、夏普或最大回撤横向对比筛选；星标主力策略会同步置顶到顶部快捷切换器（快捷键 ⌘J）。
            </p>
          </div>
        </div>

        {/* Search + Status + Market + Sort + View Mode */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 font-sans">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-text-3" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜索策略名称、标的或标签…"
                className="h-8.5 w-full rounded-full border border-border bg-surface pl-8.5 pr-3 text-[12.5px] text-text placeholder:text-text-3 focus:border-accent focus:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
              />
            </div>

            {/* Status Filter Pills */}
            <div className="flex flex-wrap items-center gap-0.5 rounded-full border border-border bg-surface p-[3px] text-[12px]">
              {(
                [
                  { id: "all", label: "全部（不含归档）" },
                  { id: "starred", label: `★ 星标 (${starredCount})` },
                  { id: "backtested", label: `已回测 (${backtestedCount})` },
                  { id: "draft", label: "草稿" },
                  ...(archivedCount > 0 ? [{ id: "archived" as const, label: `已归档 (${archivedCount})` }] : []),
                ] as Array<{ id: StatusFilter; label: string }>
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setStatusFilter(tab.id)}
                  className={cn(
                    "rounded-full px-2.5 py-1 font-medium transition-colors",
                    statusFilter === tab.id
                      ? "bg-card font-semibold text-text shadow-card"
                      : "text-text-2 hover:text-text",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Market Filter */}
            <select
              aria-label="按市场筛选"
              value={marketFilter}
              onChange={(e) => setMarketFilter(e.target.value as MarketFilter)}
              className="h-8.5 cursor-pointer rounded-full border border-border bg-card px-3 text-[12px] font-medium text-text focus:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
            >
              {(Object.keys(MARKET_LABEL) as MarketFilter[]).map((k) => (
                <option key={k} value={k}>
                  {MARKET_LABEL[k]}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2">
            <div className="inline-flex h-8.5 items-center gap-1.5 rounded-full border border-border bg-card px-3 text-[12px] focus-within:ring-2 focus-within:ring-accent">
              <ArrowDownUp className="size-3 text-text-3" />
              <select
                aria-label="策略排序方式"
                value={sortKey}
                onChange={(e) => {
                  setSortKey(e.target.value as SortKey);
                  setSortDesc(true);
                }}
                className="h-full cursor-pointer bg-transparent font-medium text-text focus:outline-none"
              >
                <option value="default">星标 + 收益优先</option>
                <option value="return">累计收益</option>
                <option value="sharpe">夏普比率</option>
                <option value="drawdown">最大回撤最小</option>
                <option value="winrate">交易胜率</option>
                <option value="name">策略名称</option>
              </select>
            </div>

            <div className="flex rounded-full border border-border bg-surface p-[3px]" role="group" aria-label="策略列表视图切换">
              <button
                type="button"
                aria-pressed={viewMode === "table"}
                aria-label="高密度表格视图"
                onClick={() => setViewMode("table")}
                title="高密度表格视图"
                className={cn(
                  "grid size-7 place-items-center rounded-full transition-colors",
                  viewMode === "table" ? "bg-card text-text shadow-card" : "text-text-3 hover:text-text",
                )}
              >
                <List className="size-3.5" />
              </button>
              <button
                type="button"
                aria-pressed={viewMode === "cards"}
                aria-label="卡片对比视图"
                onClick={() => setViewMode("cards")}
                title="卡片对比视图"
                className={cn(
                  "grid size-7 place-items-center rounded-full transition-colors",
                  viewMode === "cards" ? "bg-card text-text shadow-card" : "text-text-3 hover:text-text",
                )}
              >
                <LayoutGrid className="size-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Main Scrollable Content: Full-Bleed Table OR Responsive Card Grid */}
      <div className="min-h-0 flex-1 overflow-auto [scroll-padding-top:44px]">
        {filtered.length === 0 ? (
          <div className="p-10">
            <EmptyState
              compact
              icon={<Search />}
              title="没有符合条件的策略"
              description="试试清空筛选条件，或直接新建 / 用 AI 共创一条新策略。"
              action={
                <VoltButton
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setSearch("");
                    setStatusFilter("all");
                    setMarketFilter("all");
                  }}
                >
                  重置筛选
                </VoltButton>
              }
            />
          </div>
        ) : viewMode === "table" ? (
          <table className="w-full border-collapse text-left">
            <thead className="sticky top-0 z-10 border-b border-border bg-surface/90 backdrop-blur">
              <tr className="text-[11.5px] font-semibold text-text-3">
                <th className="w-10 py-2.5 pl-6 pr-2" />
                <th className="py-2.5 pr-3">
                  <button type="button" onClick={() => toggleSort("name")} className="hover:text-text">
                    策略名称与标的
                  </button>
                </th>
                <th className="px-3 py-2.5">市场 / 周期</th>
                <th className="px-3 py-2.5">状态</th>
                <th className="px-3 py-2.5 text-right">
                  <button type="button" onClick={() => toggleSort("return")} className="hover:text-text">
                    累计收益
                  </button>
                </th>
                <th className="px-3 py-2.5 text-right">
                  <button type="button" onClick={() => toggleSort("sharpe")} className="hover:text-text">
                    夏普比率
                  </button>
                </th>
                <th className="px-3 py-2.5 text-right">
                  <button type="button" onClick={() => toggleSort("drawdown")} className="hover:text-text">
                    最大回撤
                  </button>
                </th>
                <th className="px-3 py-2.5 text-right">
                  <button type="button" onClick={() => toggleSort("winrate")} className="hover:text-text">
                    胜率
                  </button>
                </th>
                <th className="px-3 py-2.5 text-right">准入</th>
                <th className="py-2.5 pl-3 pr-6 text-right">快捷操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/70">
              {filtered.map((r) => {
                const isActive = r.strategy.id === activeStrategyId;
                const tone = statusTone(r.strategy.status);
                return (
                  <tr
                    key={r.strategy.id}
                    tabIndex={0}
                    onClick={() => onOpenStrategy(r.strategy.id)}
                    onKeyDown={(e) => {
                      if (e.target !== e.currentTarget) return;
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onOpenStrategy(r.strategy.id);
                      }
                    }}
                    className={cn(
                      "group cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent",
                      isActive ? "bg-accent-soft/45" : "hover:bg-surface/65",
                    )}
                  >
                    <td className="py-3 pl-6 pr-2">
                      <button
                        type="button"
                        aria-label={r.starred ? "取消星标" : "星标置顶"}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleStar(r.strategy.id);
                        }}
                        className={cn(
                          "grid size-7 place-items-center rounded-lg transition-colors",
                          r.starred ? "text-warn" : "text-text-3 opacity-40 hover:opacity-100 group-hover:opacity-80",
                        )}
                      >
                        <Star className={cn("size-4", r.starred && "fill-current")} />
                      </button>
                    </td>
                    <td className="max-w-[340px] py-3 pr-3">
                      <div className="flex items-center gap-2">
                        <span className="truncate font-display text-[13.5px] font-bold text-text group-hover:text-accent-text">
                          {r.strategy.name}
                        </span>
                        <span className="shrink-0 rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] font-semibold text-text-3">
                          v{r.versionNo}
                        </span>
                      </div>
                      <div className="mt-0.5 truncate font-mono text-[11px] text-text-3">
                        {r.universeLabel
                          ? r.universeLabel
                          : r.symbols.length > 0
                            ? `${r.symbols.slice(0, 4).join(", ")}${r.symbols.length > 4 ? ` 等 ${r.symbols.length} 只` : ""}`
                            : "未配置标的"}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <span className="rounded-full border border-border bg-surface px-2 py-0.5 text-[11px] font-medium text-text-2">
                        {MARKET_LABEL[r.marketId]} · {r.timeframe}
                      </span>
                    </td>
                    <td className="px-3 py-3">
                      {r.activeDep ? (
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-bull/35 bg-bull-soft px-2.5 py-0.5 text-[11px] font-semibold text-bull">
                          <span className="size-1.5 animate-pulse rounded-full bg-bull" />
                          模拟运行中 (#{r.activeDep.id})
                        </span>
                      ) : r.pausedDep ? (
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-warn/35 bg-warn/12 px-2.5 py-0.5 text-[11px] font-semibold text-warn">
                          <span className="size-1.5 rounded-full bg-warn" />
                          模拟已暂停 (#{r.pausedDep.id})
                        </span>
                      ) : (
                        <span
                          className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
                          style={{
                            color: tone,
                            background: `color-mix(in srgb, ${tone} 12%, transparent)`,
                          }}
                        >
                          <span className="size-1.5 rounded-full" style={{ background: tone }} />
                          {formatStatusCn(r.strategy.status)}
                        </span>
                      )}
                    </td>
                    <td className="tnum px-3 py-3 text-right font-mono text-[13px] font-bold">
                      {r.wsLoading ? (
                        <span className="font-normal text-text-3">同步中…</span>
                      ) : r.wsError ? (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            r.refetchWs();
                          }}
                          className="font-normal text-bear underline decoration-dotted underline-offset-2 hover:opacity-80"
                        >
                          加载失败·重试
                        </button>
                      ) : r.totalReturn != null ? (
                        <span
                          className={signedTextClass(r.totalReturn, 2)}
                          title={
                            r.newestRunStatus !== "completed"
                              ? `取自最近一次已完成回测；更新的回测${formatStatusCn(r.newestRunStatus ?? "unknown")}`
                              : undefined
                          }
                        >
                          {formatSignedPct(r.totalReturn, 2)}
                        </span>
                      ) : r.liveDepReturnPct != null ? (
                        <span
                          className={signedTextClass(r.liveDepReturnPct, 2)}
                          title={
                            r.liveDepPnlKnown
                              ? `模拟盘累计收益率（累计盈亏 ${formatSignedCurrency(r.liveDepPnl)}）`
                              : `仅已实现收益率（已实现盈亏 ${formatSignedCurrency(r.liveDepPnl)}）；该部署的浮动盈亏未纳入统计`
                          }
                        >
                          {formatSignedPct(r.liveDepReturnPct, 2)}
                          {!r.liveDepPnlKnown && <span className="ml-1 font-normal text-text-3">已实现</span>}
                        </span>
                      ) : (
                        <span className="font-normal text-text-3" title={missingMetricHint(r, "收益率")}>
                          {r.backtestCount === 0 ? "未回测" : "无有效回测"}
                        </span>
                      )}
                    </td>
                    <td
                      className="tnum px-3 py-3 text-right font-mono text-[12.5px] font-semibold text-text"
                      title={r.sharpe == null ? missingMetricHint(r, "夏普比率") : undefined}
                    >
                      {r.sharpe != null ? r.sharpe.toFixed(2) : "—"}
                    </td>
                    <td
                      className={cn(
                        "tnum px-3 py-3 text-right font-mono text-[12.5px] font-semibold",
                        r.maxDrawdown == null
                          ? "text-text-3"
                          : signedTone(-Math.abs(r.maxDrawdown), 1) === "bear"
                            ? "text-bear"
                            : "text-text-2"
                      )}
                      title={r.maxDrawdown == null ? missingMetricHint(r, "最大回撤") : undefined}
                    >
                      {formatDrawdownPct(r.maxDrawdown, 1)}
                    </td>
                    <td
                      className="tnum px-3 py-3 text-right font-mono text-[12.5px] text-text-2"
                      title={
                        r.winRate == null
                          ? r.winRateAmbiguous
                            ? WIN_RATE_UNIT_UNKNOWN_HINT
                            : missingMetricHint(r, "胜率", true)
                          : undefined
                      }
                    >
                      {r.winRate != null ? `${r.winRate.toFixed(1)}%` : "—"}
                    </td>
                    <td className="tnum px-3 py-3 text-right font-mono text-[12px] text-text-2">
                      {r.readinessKnown ? `${r.readinessPassed}/${r.readinessTotal}` : "—"}
                    </td>
                    <td className="py-3 pl-3 pr-6 text-right" onClick={(e) => e.stopPropagation()}>
                      <div data-row-menu className="relative inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => onOpenCanvas(r.strategy.id)}
                          title="打开 16 节点画布"
                          className="inline-flex h-8 items-center gap-1 rounded-full border border-border bg-card px-2.5 text-[11.5px] font-medium text-text-2 hover:border-border-hover hover:text-text"
                        >
                          <Cpu className="size-3" />
                          画布
                        </button>
                        <button
                          type="button"
                          aria-expanded={openRowMenuId === r.strategy.id}
                          aria-label={`更多操作 ${r.strategy.name}`}
                          onClick={() =>
                            setOpenRowMenuId((cur) => (cur === r.strategy.id ? null : r.strategy.id))
                          }
                          className="grid size-8 place-items-center rounded-full border border-border bg-card text-text-2 hover:border-border-hover hover:bg-surface hover:text-text"
                        >
                          <MoreHorizontal className="size-3.5" />
                        </button>
                        {openRowMenuId === r.strategy.id && (
                          <div
                            role="menu"
                            className="absolute right-0 top-full z-50 mt-1 w-36 overflow-hidden rounded-xl border border-border-hover bg-popover p-1 text-left shadow-modal"
                          >
                            <button
                              type="button"
                              role="menuitem"
                              onClick={() => {
                                setOpenRowMenuId(null);
                                onDuplicateStrategy(r.strategy);
                              }}
                              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
                            >
                              <Copy className="size-3.5 text-text-3" />
                              克隆副本
                            </button>
                            <button
                              type="button"
                              role="menuitem"
                              onClick={() => {
                                setOpenRowMenuId(null);
                                onRenameStrategy(r.strategy);
                              }}
                              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
                            >
                              <Pencil className="size-3.5 text-text-3" />
                              重命名
                            </button>
                            {r.strategy.status !== "archived" && (
                              <button
                                type="button"
                                role="menuitem"
                                onClick={() => {
                                  setOpenRowMenuId(null);
                                  onArchiveStrategy(r.strategy);
                                }}
                                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
                              >
                                <Archive className="size-3.5 text-text-3" />
                                归档
                              </button>
                            )}
                            <div className="my-1 h-px bg-border" />
                            <button
                              type="button"
                              role="menuitem"
                              onClick={() => {
                                setOpenRowMenuId(null);
                                onDeleteStrategy(r.strategy);
                              }}
                              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-bear hover:bg-bear-soft"
                            >
                              <Trash2 className="size-3.5" />
                              删除
                            </button>
                          </div>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <div className="grid grid-cols-1 gap-4 p-6 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {filtered.map((r) => {
              const tone = statusTone(r.strategy.status);
              return (
                <div
                  key={r.strategy.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpenStrategy(r.strategy.id)}
                  onKeyDown={(e) => {
                    if (e.target !== e.currentTarget) return;
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenStrategy(r.strategy.id);
                    }
                  }}
                  className="group flex cursor-pointer flex-col justify-between gap-4 rounded-2xl border border-border bg-card p-5 shadow-card transition-all hover:border-border-hover hover:shadow-elevated"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-surface px-1.5 py-0.5 text-[11px] font-medium text-text-2">
                            {MARKET_LABEL[r.marketId]} · {r.timeframe}
                          </span>
                          {r.activeDep ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-bull-soft px-2 py-0.5 text-[11px] font-semibold text-bull">
                              <span className="size-1.5 animate-pulse rounded-full bg-bull" />
                              模拟运行中
                            </span>
                          ) : r.pausedDep ? (
                            <span className="rounded-full bg-warn/12 px-2 py-0.5 text-[11px] font-semibold text-warn">
                              模拟已暂停
                            </span>
                          ) : (
                            <span
                              className="rounded-full px-2 py-0.5 text-[11px] font-semibold"
                              style={{ color: tone, background: `color-mix(in srgb, ${tone} 12%, transparent)` }}
                            >
                              {formatStatusCn(r.strategy.status)}
                            </span>
                          )}
                        </div>
                        <div className="mt-2 truncate font-display text-[15px] font-bold text-text group-hover:text-accent-text">
                          {r.strategy.name}
                        </div>
                      </div>
                      <button
                        type="button"
                        aria-label={r.starred ? "取消星标" : "星标置顶"}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleStar(r.strategy.id);
                        }}
                        className={cn("grid size-7 shrink-0 place-items-center rounded-lg", r.starred ? "text-warn" : "text-text-3 hover:text-text")}
                      >
                        <Star className={cn("size-4", r.starred && "fill-current")} />
                      </button>
                    </div>

                    <div className="mt-4 grid grid-cols-3 gap-2 rounded-xl bg-surface/65 p-3">
                      <div>
                        <div className="text-[11px] text-text-3">收益</div>
                        <div
                          className={cn(
                            "tnum font-mono text-[14px] font-bold",
                            r.totalReturn == null ? "text-text-3" : signedTextClass(r.totalReturn, 1)
                          )}
                          title={
                            r.totalReturn == null
                              ? missingMetricHint(r, "收益率")
                              : r.newestRunStatus !== "completed"
                                ? `取自最近一次已完成回测；更新的回测${formatStatusCn(r.newestRunStatus ?? "unknown")}`
                                : undefined
                          }
                        >
                          {r.totalReturn != null ? formatSignedPct(r.totalReturn, 1) : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-text-3">夏普</div>
                        <div
                          className={cn(
                            "tnum font-mono text-[14px] font-bold",
                            r.sharpe == null ? "text-text-3" : "text-text"
                          )}
                          title={r.sharpe == null ? missingMetricHint(r, "夏普比率") : undefined}
                        >
                          {r.sharpe != null ? r.sharpe.toFixed(2) : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] text-text-3">回撤</div>
                        <div
                          className={cn(
                            "tnum font-mono text-[14px] font-bold",
                            r.maxDrawdown == null
                              ? "text-text-3"
                              : signedTone(-Math.abs(r.maxDrawdown), 1) === "bear"
                                ? "text-bear"
                                : "text-text-2"
                          )}
                          title={r.maxDrawdown == null ? missingMetricHint(r, "最大回撤") : undefined}
                        >
                          {formatDrawdownPct(r.maxDrawdown, 1)}
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center justify-between border-t border-border pt-3 text-[11.5px] text-text-3">
                    <span className="tnum font-mono">v{r.versionNo} · 准入 {r.readinessKnown ? `${r.readinessPassed}/${r.readinessTotal}` : "未确认"}</span>
                    <span className="font-semibold text-accent-text">进入研究 →</span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
