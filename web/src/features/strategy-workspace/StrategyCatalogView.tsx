import { useEffect, useMemo, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import {
  Archive,
  ArrowDownUp,
  ArrowRight,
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
import { formatStatusCn } from "@/lib/format";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import { statusTone } from "@/lib/statusTone";
import type { ReadinessCheck } from "@/lib/types";
import { useStrategyDeployments, type StrategyDeploymentItem } from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";
import { EmptyState } from "@/components/shell/EmptyState";
import { VoltButton } from "@/components/shell/VoltButton";
import type { StrategyCardBrief } from "./StrategyCardGrid";
import { briefToneClasses, parseStrategyBrief } from "./strategyBrief";
import { useStrategyPrefs } from "./useStrategyPrefs";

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
    total_return?: number | null;
    sharpe_ratio?: number | null;
    max_drawdown?: number | null;
    win_rate?: number | null;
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

function normalizeWinRate(raw: number | null | undefined, isUniverse: boolean): number | null {
  if (raw == null || !Number.isFinite(Number(raw))) return null;
  const n = Number(raw);
  return !isUniverse && n > 0 && n <= 1 ? n * 100 : n;
}

/**
 * 策略工坊卡片画廊（纯卡片展示，结构化呈现由来 / 怎么赚 / 定位与实时表现）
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

  const wsQueries = useQueries({
    queries: strategies.map((s) => ({
      queryKey: ["strategies", s.id, "workspace"],
      queryFn: () => api.get<WorkspaceSummary>(`/api/v2/strategies/${s.id}/workspace`),
      staleTime: 60_000,
    })),
  });

  const rows = useMemo(() => {
    return strategies.map((s, idx) => {
      const qState = wsQueries[idx];
      const ws = qState?.data;
      const wsLoading = Boolean(qState?.isLoading);
      const wsError = Boolean(qState?.isError);
      const latestVer = ws?.versions?.[0];
      const latestBt = ws?.recent_backtests?.[0];
      const marketId = inferMarket(ws);
      const isUniverse = Boolean(latestBt?.result?.universe_mode);
      const readinessChecks = Array.isArray(ws?.readiness?.checks) ? ws?.readiness?.checks : undefined;
      const readiness = readinessChecks
        ? countPassedReadinessChecks(readinessChecks)
        : {
            passed: Number(ws?.readiness?.passed_count ?? 0),
            total: Number(ws?.readiness?.total ?? 11),
          };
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
      const isHfBandit = dsl?.engine_profile === "hf_3e_bandit_15m";
      const isDynamic =
        isApex ||
        isAdaptiveDna ||
        isHfBandit ||
        dsl?.universe?.mode === "dynamic_screener" ||
        dsl?.universe?.mode === "scanner_replay";
      const dnaEngineCount = Array.isArray(
        (dsl as { adaptive_dna_config?: { engines?: unknown[] } } | null)?.adaptive_dna_config?.engines,
      )
        ? ((dsl as { adaptive_dna_config?: { engines?: unknown[] } }).adaptive_dna_config?.engines?.length ?? 7)
        : 7;
      const universeLabel = isHfBandit
        ? "全币安 $30M+ 流动性永续 · 3引擎自进化高频"
        : isAdaptiveDna
          ? `全币安 514 纯加密永续 · 自进化 ${dnaEngineCount} 引擎`
          : isApex
            ? "全币安 500+ USDT 永续 · 动态扫描"
            : isDynamic
              ? dsl?.universe?.top_k
                ? `全市场动态扫描 Top ${dsl.universe.top_k}`
                : "全市场动态扫描"
              : null;
      const liveDepPnl = liveDep != null ? Number(liveDep.total_pnl ?? liveDep.realized_pnl ?? 0) : null;
      const liveDepBudget = liveDep != null ? Number(liveDep.capital_budget ?? 0) : null;
      const liveDepReturnPct =
        liveDep != null && liveDepPnl != null && liveDepBudget != null && liveDepBudget > 0
          ? (liveDepPnl / liveDepBudget) * 100
          : null;
      const effectiveWinRate =
        normalizeWinRate(latestBt?.win_rate, isUniverse) ??
        (liveDep?.win_rate != null ? Number(liveDep.win_rate) : null);
      const description =
        latestVer?.rule_dsl?.metadata?.description ||
        ((s as unknown as { description?: string }).description ?? "");
      const briefSections = parseStrategyBrief(description);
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
        universeLabel,
        activeDep,
        pausedDep,
        liveDep,
        liveDepPnl,
        liveDepBudget,
        liveDepReturnPct,
        description,
        briefSections,
        versionNo: latestVer?.version_no ?? 1,
        backtestCount: ws?.recent_backtests?.length ?? 0,
        totalReturn,
        rankReturn: totalReturn ?? liveDepReturnPct,
        sharpe: latestBt?.sharpe_ratio != null ? Number(latestBt.sharpe_ratio) : null,
        maxDrawdown: latestBt?.max_drawdown != null ? Number(latestBt.max_drawdown) : null,
        winRate: effectiveWinRate,
        readinessPassed: readiness.passed,
        readinessTotal: readiness.total,
      };
    });
  }, [strategies, wsQueries, isStarred, depByStrategyId, deploymentsData]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = rows.filter((r) => {
      if (statusFilter === "running" && !r.activeDep) return false;
      if (statusFilter === "starred" && !r.starred) return false;
      if (statusFilter === "backtested" && r.backtestCount === 0) return false;
      if (statusFilter === "draft" && (r.strategy.status !== "draft" || r.activeDep)) return false;
      if (statusFilter === "archived" && r.strategy.status !== "archived") return false;
      if (statusFilter !== "archived" && r.strategy.status === "archived") return false;
      if (marketFilter !== "all" && r.marketId !== marketFilter) return false;
      if (!q) return true;
      return (
        r.strategy.name.toLowerCase().includes(q) ||
        r.symbols.some((sym) => sym.toLowerCase().includes(q)) ||
        (r.universeLabel?.toLowerCase().includes(q) ?? false) ||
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
  const backtestedCount = rows.filter((r) => r.backtestCount > 0 && r.strategy.status !== "archived").length;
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
              卡片化对比每个策略的由来、盈利逻辑与实时表现；星标主力策略会同步置顶到顶部快捷切换器（⌘J）。
            </p>
          </div>
        </div>

        {/* Search + Status + Market + Sort */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 font-sans">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-text-3" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜索策略名称、标的或说明…"
                className="h-8.5 w-full rounded-full border border-border bg-surface pl-8.5 pr-3 text-[12.5px] text-text placeholder:text-text-3 focus:border-accent focus:bg-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
              />
            </div>

            {/* Status Filter Pills */}
            <div className="flex flex-wrap items-center gap-0.5 rounded-full border border-border bg-surface p-[3px] text-[12px]">
              {(
                [
                  { id: "all", label: "活跃全部" },
                  ...(runningCount > 0 ? [{ id: "running" as const, label: `运行中 (${runningCount})` }] : []),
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
                    "cursor-pointer rounded-full px-2.5 py-1 font-medium transition-colors",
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
                onChange={(e) => setSortKey(e.target.value as SortKey)}
                className="cursor-pointer bg-transparent font-medium text-text focus:outline-none"
              >
                <option value="default">星标 + 运行与收益优先</option>
                <option value="return">累计收益 / 实时盈亏</option>
                <option value="sharpe">夏普比率</option>
                <option value="drawdown">最大回撤最小</option>
                <option value="winrate">交易胜率</option>
                <option value="name">策略名称</option>
              </select>
            </div>
          </div>
        </div>
      </div>

      {/* Pure Card Gallery */}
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
          <div className="grid grid-cols-1 gap-4 p-6 md:grid-cols-2 2xl:grid-cols-3">
            {filtered.map((r) => {
              const isActive = r.strategy.id === activeStrategyId;
              const tone = statusTone(r.strategy.status);
              const briefExpanded = Boolean(expandedBriefIds[r.strategy.id]);
              const hasLongBrief =
                r.description.length > 105 || r.briefSections.some((sec) => sec.body.length > 42);
              const hasBacktest = r.totalReturn != null;
              const hasLiveDep = r.liveDep != null;
              const scopeLine = r.universeLabel
                ? r.universeLabel
                : r.symbols.length > 0
                  ? `${r.symbols.slice(0, 4).join(", ")}${r.symbols.length > 4 ? ` 等 ${r.symbols.length} 只` : ""}`
                  : "未配置标的";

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
                    "group relative flex cursor-pointer flex-col justify-between gap-4 rounded-2xl border bg-card p-5 transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                    isActive
                      ? "border-accent/60 bg-accent-soft/15 shadow-elevated"
                      : "border-border shadow-card hover:border-border-hover hover:shadow-elevated",
                  )}
                >
                  {/* Top Meta + Title + Structured Briefing */}
                  <div className="space-y-3.5">
                    {/* Row 1: Status + Market/TF + Actions */}
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {r.activeDep ? (
                          <span className="inline-flex items-center gap-1.5 rounded-full border border-bull/30 bg-bull-soft px-2.5 py-0.5 text-[11px] font-semibold text-bull">
                            <span className="size-1.5 animate-pulse rounded-full bg-bull" />
                            模拟运行中 #{r.activeDep.id}
                          </span>
                        ) : r.pausedDep ? (
                          <span className="inline-flex items-center gap-1.5 rounded-full border border-warn/30 bg-warn/12 px-2.5 py-0.5 text-[11px] font-semibold text-warn">
                            <span className="size-1.5 rounded-full bg-warn" />
                            模拟已暂停 #{r.pausedDep.id}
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

                        <span className="rounded-full border border-border bg-surface px-2 py-0.5 font-mono text-[11px] font-medium text-text-2">
                          {MARKET_LABEL[r.marketId]} · {r.timeframe}
                        </span>
                        <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-text-3">
                          v{r.versionNo}
                        </span>
                      </div>

                      <div
                        data-row-menu
                        className="relative flex shrink-0 items-center gap-1"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          aria-label={r.starred ? "取消星标" : "星标置顶"}
                          onClick={() => toggleStar(r.strategy.id)}
                          className={cn(
                            "grid size-7 cursor-pointer place-items-center rounded-lg transition-colors",
                            r.starred
                              ? "text-warn"
                              : "text-text-3 opacity-60 hover:bg-surface hover:text-text hover:opacity-100",
                          )}
                        >
                          <Star className={cn("size-4", r.starred && "fill-current")} />
                        </button>
                        <button
                          type="button"
                          aria-expanded={openRowMenuId === r.strategy.id}
                          aria-label={`更多操作 ${r.strategy.name}`}
                          onClick={() =>
                            setOpenRowMenuId((cur) => (cur === r.strategy.id ? null : r.strategy.id))
                          }
                          className="grid size-7 cursor-pointer place-items-center rounded-lg text-text-3 transition-colors hover:bg-surface hover:text-text"
                        >
                          <MoreHorizontal className="size-4" />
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
                              className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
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
                              className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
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
                                className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-text hover:bg-surface"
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
                              className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-bear hover:bg-bear-soft"
                            >
                              <Trash2 className="size-3.5" />
                              删除
                            </button>
                          </div>
                        )}
                      </div>
                    </div>

                    {/* Row 2: Title & Universe Scope */}
                    <div>
                      <h2 className="font-display text-[15.5px] font-bold leading-snug tracking-tight text-text transition-colors group-hover:text-accent-text">
                        {r.strategy.name}
                      </h2>
                      <div className="mt-1 truncate font-mono text-[11px] text-text-3">
                        {scopeLine}
                      </div>
                    </div>

                    {/* Row 3: Structured Plain-Language Briefing */}
                    {r.briefSections.length > 0 && (
                      <div className="space-y-2 border-t border-border/60 pt-3">
                        {r.briefSections.map((sec) => (
                          <div
                            key={sec.key}
                            className="grid grid-cols-[50px_1fr] items-start gap-2"
                          >
                            <span
                              className={cn(
                                "mt-[2px] inline-flex items-center justify-center rounded border px-1.5 py-[1px] text-[10.5px] font-semibold leading-tight",
                                briefToneClasses(sec.tone),
                              )}
                            >
                              {sec.shortLabel}
                            </span>
                            <p
                              className={cn(
                                "text-[12.5px] leading-[1.55] text-text-2",
                                !briefExpanded && "line-clamp-2",
                              )}
                            >
                              {sec.body}
                            </p>
                          </div>
                        ))}
                        {hasLongBrief && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setExpandedBriefIds((prev) => ({
                                ...prev,
                                [r.strategy.id]: !prev[r.strategy.id],
                              }));
                            }}
                            className="inline-flex cursor-pointer items-center gap-1 pl-[58px] text-[11px] font-medium text-text-3 transition-colors hover:text-accent-text"
                          >
                            {briefExpanded ? (
                              <>
                                <span>收起说明</span>
                                <ChevronUp className="size-3" />
                              </>
                            ) : (
                              <>
                                <span>展开完整说明</span>
                                <ChevronDown className="size-3" />
                              </>
                            )}
                          </button>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Bottom Performance Strip + Footer */}
                  <div className="space-y-3">
                    <div className="grid grid-cols-4 gap-2 border-t border-border/60 pt-3">
                      {/* Metric 1: Return or Live Paper PnL */}
                      <div>
                        <div className="text-[10.5px] text-text-3">
                          {hasBacktest ? "回测收益" : hasLiveDep ? "模拟盈亏" : "累计收益"}
                        </div>
                        <div className="tnum mt-0.5 font-mono text-[13.5px] font-bold">
                          {r.wsLoading ? (
                            <span className="font-normal text-text-3">…</span>
                          ) : r.wsError ? (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                r.refetchWs();
                              }}
                              className="cursor-pointer font-normal text-bear underline decoration-dotted"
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
                            <span className="font-normal text-text-3">—</span>
                          )}
                        </div>
                      </div>

                      {/* Metric 2: Win Rate */}
                      <div>
                        <div className="text-[10.5px] text-text-3">胜率</div>
                        <div className="tnum mt-0.5 font-mono text-[13.5px] font-bold text-text">
                          {r.winRate != null ? `${r.winRate.toFixed(1)}%` : "—"}
                        </div>
                      </div>

                      {/* Metric 3: Sharpe OR Live Orders */}
                      <div>
                        <div className="text-[10.5px] text-text-3">
                          {r.sharpe != null ? "夏普" : hasLiveDep ? "已成交" : "夏普"}
                        </div>
                        <div className="tnum mt-0.5 font-mono text-[13.5px] font-bold text-text">
                          {r.sharpe != null
                            ? r.sharpe.toFixed(2)
                            : hasLiveDep
                              ? `${r.liveDep!.total_orders} 笔`
                              : "—"}
                        </div>
                      </div>

                      {/* Metric 4: Max Drawdown OR Capital Budget */}
                      <div>
                        <div className="text-[10.5px] text-text-3">
                          {r.maxDrawdown != null ? "回撤" : hasLiveDep ? "本金" : "回撤"}
                        </div>
                        <div
                          className={cn(
                            "tnum mt-0.5 font-mono text-[13.5px] font-bold",
                            r.maxDrawdown != null ? "text-bear" : "text-text-2",
                          )}
                        >
                          {r.maxDrawdown != null
                            ? `${r.maxDrawdown.toFixed(1)}%`
                            : r.liveDepBudget != null && r.liveDepBudget > 0
                              ? `$${r.liveDepBudget.toLocaleString("en-US", { maximumFractionDigits: 0 })}`
                              : "—"}
                        </div>
                      </div>
                    </div>

                    {/* Footer Action Bar */}
                    <div className="flex items-center justify-between border-t border-border/60 pt-2.5 text-[11.5px]">
                      <span className="tnum font-mono text-text-3">
                        准入 {r.readinessPassed}/{r.readinessTotal}
                      </span>
                      <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          onClick={() => onOpenCanvas(r.strategy.id)}
                          className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-full border border-border bg-surface px-2.5 text-[11.5px] font-medium text-text-2 transition-colors hover:border-border-hover hover:text-text"
                        >
                          <Cpu className="size-3" />
                          画布
                        </button>
                        <button
                          type="button"
                          onClick={() => onOpenStrategy(r.strategy.id)}
                          className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-full px-2 text-[11.5px] font-semibold text-accent-text transition-colors hover:bg-accent-soft"
                        >
                          <span>进入研究</span>
                          <ArrowRight className="size-3" />
                        </button>
                      </div>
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
