import { useEffect, useMemo, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import {
  Archive,
  ArrowDownUp,
  ChevronDown,
  ChevronUp,
  Copy,
  Cpu,
  MoreHorizontal,
  Pencil,
  Search,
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
import { getPrimaryBriefSummary, parseStrategyBrief } from "./strategyBrief";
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
type StatusFilter = "all" | "running" | "starred" | "backtested" | "draft" | "archived";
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
 * 策略工坊紧凑卡片墙（3~4列高扫视密度，默认 175px 紧凑高度，按需展开 由来 / 怎么赚 / 定位）
 */
export function StrategyCatalogView({
  strategies,
  activeStrategyId,
  onOpenStrategy,
  onOpenCanvas,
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
  const [openRowMenuId, setOpenRowMenuId] = useState<string | null>(null);
  const [expandedBriefIds, setExpandedBriefIds] = useState<Record<string, boolean>>({});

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
      // Only the paper ledger is aggregated server-side, so a broker/live deployment's
      // `total_pnl` is realized-only and must not be presented as a total return.
      const liveDepPnlKnown = liveDep != null && liveDep.total_pnl_known !== false;
      const liveDepPnl =
        liveDep != null
          ? Number(liveDepPnlKnown ? (liveDep.total_pnl ?? liveDep.realized_pnl ?? 0) : (liveDep.realized_pnl ?? 0))
          : null;
      const liveDepBudget = liveDep != null ? Number(liveDep.capital_budget ?? 0) : null;
      const liveDepReturnPct =
        liveDep != null && liveDepPnl != null && liveDepBudget != null && liveDepBudget > 0
          ? (liveDepPnl / liveDepBudget) * 100
          : null;
      // A stored win rate in (0, 1] is either a genuine sub-1% reading or a legacy fraction the
      // run's own trades cannot decide between; such a value must not be printed, and the live
      // deployment must not silently stand in for it.
      const btWinAmbiguous = latestBt?.win_rate_unit_ambiguous === true;
      const effectiveWinRate = btWinAmbiguous
        ? null
        : normalizeWinRate(latestBt?.win_rate) ??
          (liveDep?.win_rate != null ? Number(liveDep.win_rate) : null);
      const description =
        latestVer?.rule_dsl?.metadata?.description ||
        ((s as unknown as { description?: string }).description ?? "");
      const briefSections = parseStrategyBrief(description);
      const primarySummary = getPrimaryBriefSummary(briefSections);
      const totalReturn = latestBt?.total_return != null ? Number(latestBt.total_return) : null;
      return {
        strategy: s,
        wsLoading,
        wsError,
        refetchWs: () => void qState?.refetch(),
        starred: isStarred(s.id),
        marketId,
        timeframe: latestVer?.rule_dsl?.timeframe ?? liveDep?.timeframe ?? "1d",
        symbols: latestVer?.rule_dsl?.symbols ?? [],
        activeDep,
        pausedDep,
        liveDep,
        liveDepPnl,
        liveDepBudget,
        liveDepReturnPct,
        liveDepPnlKnown,
        description,
        briefSections,
        primarySummary,
        versionNo: latestVer?.version_no ?? 1,
        backtestCount: backtests.length,
        completedCount,
        newestRunStatus: backtests[0]?.status ?? null,
        hasLiveDep: liveDep != null,
        totalReturn,
        rankReturn: totalReturn ?? liveDepReturnPct,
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
      if (statusFilter === "running" && !r.activeDep) return false;
      if (statusFilter === "starred" && !r.starred) return false;
      if (statusFilter === "backtested" && r.completedCount === 0) return false;
      if (statusFilter === "draft" && (r.strategy.status !== "draft" || r.activeDep)) return false;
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
        if (Boolean(a.activeDep) !== Boolean(b.activeDep)) return a.activeDep ? -1 : 1;
        return numCmp(a.rankReturn, b.rankReturn, true);
      }
      if (sortKey === "return") return numCmp(a.rankReturn, b.rankReturn, true);
      if (sortKey === "sharpe") return numCmp(a.sharpe, b.sharpe, true);
      if (sortKey === "drawdown") {
        const da = a.maxDrawdown != null ? Math.abs(a.maxDrawdown) : null;
        const db = b.maxDrawdown != null ? Math.abs(b.maxDrawdown) : null;
        return numCmp(da, db, false);
      }
      if (sortKey === "winrate") return numCmp(a.winRate, b.winRate, true);
      return a.strategy.name.localeCompare(b.strategy.name, "zh-CN");
    });
  }, [rows, search, statusFilter, marketFilter, sortKey]);

  const runningCount = rows.filter((r) => Boolean(r.activeDep) && r.strategy.status !== "archived").length;
  const starredCount = rows.filter((r) => r.starred && r.strategy.status !== "archived").length;
  const backtestedCount = rows.filter((r) => r.completedCount > 0 && r.strategy.status !== "archived").length;
  const archivedCount = rows.filter((r) => r.strategy.status === "archived").length;

  return (
    <div className="quant-canvas flex min-h-0 flex-1 flex-col overflow-hidden">
      {/* Compact Top Control Bar */}
      <div className="quant-topbar shrink-0 space-y-2.5 px-5 py-3.5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="flex items-baseline gap-2.5">
            <h1 className="font-display text-[17px] font-bold tracking-tight text-text">
              全部策略库
            </h1>
            <span className="tnum font-mono text-[12px] text-text-3">
              {filtered.length} / {strategies.length}
            </span>
          </div>
          <span className="text-[12px] text-text-3">
            点卡片进研究画布 · 点右下角「说明」展开由来与定位
          </span>
        </div>

        {/* Search + Filter Pills + Market + Sort */}
        <div className="flex flex-wrap items-center justify-between gap-2 font-sans">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-56">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-text-3" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜策略名或说明…"
                className="h-8 w-full rounded-lg border border-border bg-surface pl-8 pr-2.5 text-[12px] text-text placeholder:text-text-3 focus:border-accent focus:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
              />
            </div>

            <div className="flex flex-wrap items-center gap-0.5 rounded-lg border border-border bg-surface p-[2px] text-[12px]">
              {(
                [
                  { id: "all", label: "全部" },
                  ...(runningCount > 0 ? [{ id: "running" as const, label: `运行中 (${runningCount})` }] : []),
                  { id: "starred", label: `★ 星标 (${starredCount})` },
                  { id: "backtested", label: `已回测 (${backtestedCount})` },
                  { id: "draft", label: "草稿" },
                  ...(archivedCount > 0 ? [{ id: "archived" as const, label: `归档 (${archivedCount})` }] : []),
                ] as Array<{ id: StatusFilter; label: string }>
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setStatusFilter(tab.id)}
                  className={cn(
                    "cursor-pointer rounded-md px-2.5 py-1 font-medium transition-colors",
                    statusFilter === tab.id
                      ? "bg-card font-semibold text-text shadow-card"
                      : "text-text-2 hover:text-text",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <select
              aria-label="按市场筛选"
              value={marketFilter}
              onChange={(e) => setMarketFilter(e.target.value as MarketFilter)}
              className="h-8 cursor-pointer rounded-lg border border-border bg-card px-2.5 text-[12px] font-medium text-text focus:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
            >
              {(Object.keys(MARKET_LABEL) as MarketFilter[]).map((k) => (
                <option key={k} value={k}>
                  {MARKET_LABEL[k]}
                </option>
              ))}
            </select>
          </div>

          <div className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 text-[12px] focus-within:ring-2 focus-within:ring-accent">
            <ArrowDownUp className="size-3 text-text-3" />
            <select
              aria-label="策略排序方式"
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value as SortKey)}
              className="cursor-pointer bg-transparent font-medium text-text focus:outline-none"
            >
              <option value="default">星标 + 运行与收益</option>
              <option value="return">累计收益 / 盈亏</option>
              <option value="sharpe">夏普比率</option>
              <option value="drawdown">回撤最小</option>
              <option value="winrate">胜率最高</option>
              <option value="name">策略名称</option>
            </select>
          </div>
        </div>
      </div>

      {/* High-Density Compact Card Grid (3-4 columns, ~175px tall per card) */}
      <div className="min-h-0 flex-1 overflow-auto">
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
        ) : (
          <div className="grid grid-cols-1 items-start gap-3 p-5 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
            {filtered.map((r) => {
              const isActive = r.strategy.id === activeStrategyId;
              const tone = statusTone(r.strategy.status);
              const isExpanded = Boolean(expandedBriefIds[r.strategy.id]);
              const hasBacktest = r.totalReturn != null;
              const hasLiveDep = r.liveDep != null;
              const hasStructuredBrief = r.briefSections.length > 1 || r.primarySummary.length > 52;

              return (
                <article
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
                  className={cn(
                    "group relative flex cursor-pointer flex-col gap-2.5 rounded-xl border bg-card p-3.5 transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                    isActive
                      ? "border-accent/60 bg-accent-soft/15"
                      : "border-border hover:border-border-hover hover:bg-surface/40",
                  )}
                >
                  {/* Row 1: Status Dot + Name + Star & Menu */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      {r.activeDep ? (
                        <span
                          className="size-2 shrink-0 rounded-full bg-bull"
                          title={`模拟运行中 #${r.activeDep.id}`}
                        />
                      ) : r.pausedDep ? (
                        <span
                          className="size-2 shrink-0 rounded-full bg-warn"
                          title={`模拟已暂停 #${r.pausedDep.id}`}
                        />
                      ) : (
                        <span
                          className="size-2 shrink-0 rounded-full"
                          style={{ background: tone }}
                          title={formatStatusCn(r.strategy.status)}
                        />
                      )}
                      <h2
                        className="truncate text-[13.5px] font-semibold tracking-tight text-text transition-colors group-hover:text-accent-text"
                        title={r.strategy.name}
                      >
                        {r.strategy.name}
                      </h2>
                    </div>

                    <div
                      data-row-menu
                      className="relative flex shrink-0 items-center gap-0.5"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        aria-label={r.starred ? "取消星标" : "星标置顶"}
                        onClick={() => toggleStar(r.strategy.id)}
                        className={cn(
                          "grid size-6 cursor-pointer place-items-center rounded-md transition-colors",
                          r.starred
                            ? "text-warn"
                            : "text-text-3 opacity-45 hover:bg-surface hover:text-text hover:opacity-100 group-hover:opacity-80",
                        )}
                      >
                        <Star className={cn("size-3.5", r.starred && "fill-current")} />
                      </button>
                      <button
                        type="button"
                        aria-expanded={openRowMenuId === r.strategy.id}
                        aria-label={`更多操作 ${r.strategy.name}`}
                        onClick={() =>
                          setOpenRowMenuId((cur) => (cur === r.strategy.id ? null : r.strategy.id))
                        }
                        className="grid size-6 cursor-pointer place-items-center rounded-md text-text-3 opacity-55 transition-colors hover:bg-surface hover:text-text hover:opacity-100 group-hover:opacity-90"
                      >
                        <MoreHorizontal className="size-3.5" />
                      </button>

                      {openRowMenuId === r.strategy.id && (
                        <div
                          role="menu"
                          className="absolute right-0 top-full z-50 mt-1 w-32 overflow-hidden rounded-lg border border-border-hover bg-popover p-1 text-left shadow-modal"
                        >
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              setOpenRowMenuId(null);
                              onDuplicateStrategy(r.strategy);
                            }}
                            className="flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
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
                            className="flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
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
                              className="flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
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
                            className="flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[12px] font-medium text-bear hover:bg-bear-soft"
                          >
                            <Trash2 className="size-3.5" />
                            删除
                          </button>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Row 2: Single Focal Performance Line (Hero Number + Compact Inline Stats) */}
                  <div className="flex items-baseline justify-between gap-2">
                    <div className="flex items-baseline gap-2 min-w-0">
                      <span className="tnum font-mono text-[18px] font-bold leading-none tracking-tight">
                        {r.wsLoading ? (
                          <span className="text-[13px] font-normal text-text-3">同步中…</span>
                        ) : r.wsError ? (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              r.refetchWs();
                            }}
                            className="cursor-pointer text-[12px] font-normal text-bear underline decoration-dotted"
                          >
                            重试
                          </button>
                        ) : hasBacktest ? (
                          <span className={r.totalReturn! >= 0 ? "text-bull" : "text-bear"}>
                            {r.totalReturn! >= 0 ? "+" : ""}
                            {r.totalReturn!.toFixed(1)}%
                          </span>
                        ) : r.liveDepPnl != null ? (
                          <span className={r.liveDepPnl >= 0 ? "text-bull" : "text-bear"}>
                            {r.liveDepPnl >= 0 ? "+$" : "-$"}
                            {Math.abs(r.liveDepPnl).toFixed(2)}
                          </span>
                        ) : (
                          <span className="text-[14px] font-normal text-text-3">未回测</span>
                        )}
                      </span>
                      {r.activeDep && (
                        <span className="shrink-0 font-mono text-[11px] font-medium text-bull">
                          运行 #{r.activeDep.id}
                        </span>
                      )}
                      {!r.activeDep && r.pausedDep && (
                        <span className="shrink-0 font-mono text-[11px] font-medium text-warn">
                          暂停 #{r.pausedDep.id}
                        </span>
                      )}
                    </div>

                    <div className="tnum flex shrink-0 items-center gap-2 font-mono text-[11px] text-text-3">
                      {r.winRate != null && (
                        <span>胜 {r.winRate.toFixed(0)}%</span>
                      )}
                      {r.sharpe != null ? (
                        <span>夏普 {r.sharpe.toFixed(1)}</span>
                      ) : hasLiveDep ? (
                        <span>{r.liveDep!.total_orders} 笔</span>
                      ) : null}
                      {r.maxDrawdown != null && (
                        <span className="text-bear">{r.maxDrawdown.toFixed(1)}%</span>
                      )}
                    </div>
                  </div>

                  {/* Row 3: Calm 2-line Plain-Language Summary (Expandable on demand) */}
                  {r.primarySummary && !isExpanded && (
                    <p className="line-clamp-2 min-h-[34px] text-[12px] leading-[1.45] text-text-2">
                      {r.primarySummary}
                    </p>
                  )}

                  {isExpanded && r.briefSections.length > 0 && (
                    <div
                      className="space-y-1.5 rounded-lg border border-border/70 bg-surface/65 p-2.5 text-[11.5px] leading-[1.5]"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {r.briefSections.map((sec) => (
                        <div key={sec.key} className="text-text-2">
                          <span className="mr-1.5 font-semibold text-text">
                            {sec.shortLabel}：
                          </span>
                          <span>{sec.body}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Row 4: Quiet Single-Line Footer */}
                  <div className="flex items-center justify-between gap-2 border-t border-border/50 pt-2 text-[11px] text-text-3">
                    <span className="tnum truncate font-mono">
                      {MARKET_LABEL[r.marketId]} · {r.timeframe}
                      {r.liveDepBudget && r.liveDepBudget > 0
                        ? ` · $${r.liveDepBudget.toLocaleString("en-US", { maximumFractionDigits: 0 })}`
                        : ` · v${r.versionNo}`}
                    </span>

                    <div className="flex shrink-0 items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                      {hasStructuredBrief && (
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedBriefIds((prev) => ({
                              ...prev,
                              [r.strategy.id]: !prev[r.strategy.id],
                            }))
                          }
                          className="inline-flex h-6 cursor-pointer items-center gap-0.5 rounded-md px-1.5 text-[11px] font-medium text-text-2 transition-colors hover:bg-surface hover:text-text"
                        >
                          <span>{isExpanded ? "收起" : "说明"}</span>
                          {isExpanded ? (
                            <ChevronUp className="size-3" />
                          ) : (
                            <ChevronDown className="size-3" />
                          )}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => onOpenCanvas(r.strategy.id)}
                        className="inline-flex h-6 cursor-pointer items-center gap-1 rounded-md border border-border/80 bg-surface/60 px-2 text-[11px] font-medium text-text-2 transition-colors hover:border-border-hover hover:text-text"
                      >
                        <Cpu className="size-3" />
                        <span>画布</span>
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
