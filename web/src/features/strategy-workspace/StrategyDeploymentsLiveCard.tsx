import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Clock,
  Pause,
  Play,
  Radar,
  RefreshCcw,
  Square,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { usePaperSignalPositions } from "@/lib/hooks";
import { useToast } from "@/lib/toast";
import {
  useControlDeployment,
  useStrategyDeployments,
  type StrategyDeploymentItem,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";
import { formatSignedCurrency, formatSignedPct, isStaleMark, numOrNull, signedTone } from "@/lib/format";

function formatDeploymentUniverse(d: StrategyDeploymentItem): string {
  if (d.engine_profile === "adaptive_dna_v3_1h") {
    const st = (d.sidecar_metadata?.adaptive_dna_state ?? null) as Record<string, unknown> | null;
    const reg = typeof st?.macro_regime === "string" ? ` · ${st.macro_regime}` : "";
    return `全币安 550+ 纯加密永续 · Adaptive DNA v3${reg}`;
  }
  if (d.engine_profile === "apex_512_monster_4h") {
    return "全币安 500+ USDT 永续 · APEX 引擎";
  }
  if (d.universe_mode === "dynamic_screener" || d.universe_mode === "scanner_replay") {
    return d.universe_top_k ? `全市场动态扫描 Top ${d.universe_top_k}` : "全市场动态扫描";
  }
  if (Array.isArray(d.symbols) && d.symbols.length > 0) {
    return d.symbols.length > 3
      ? `${d.symbols.slice(0, 3).join(" / ")} 等 ${d.symbols.length} 只`
      : d.symbols.join(" / ");
  }
  return "全市场动态扫描";
}

function formatEvalTime(iso?: string | null): string {
  if (!iso) return "等待首次巡检";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

function statusMeta(status: StrategyDeploymentItem["status"]): {
  label: string;
  pillClass: string;
  dotClass: string;
  pulse: boolean;
} {
  if (status === "active") {
    return {
      label: "运行中",
      pillClass: "border-bull/35 bg-bull-soft text-bull",
      dotClass: "bg-bull",
      pulse: true,
    };
  }
  if (status === "paused") {
    return {
      label: "已暂停",
      pillClass: "border-warn/35 bg-warn/12 text-warn",
      dotClass: "bg-warn",
      pulse: false,
    };
  }
  return {
    label: "已停止",
    pillClass: "border-border bg-surface text-text-3",
    dotClass: "bg-text-3",
    pulse: false,
  };
}

function StopDeploymentButton({
  confirming,
  disabled,
  onConfirm,
}: {
  confirming: boolean;
  disabled: boolean;
  onConfirm: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onConfirm}
      aria-label={confirming ? "再次点击确认停止托管" : "停止托管"}
      className={cn(
        "inline-flex h-7 items-center gap-1 rounded-lg border px-2.5 text-[11px] font-semibold transition disabled:opacity-50",
        confirming ? "border-bear bg-bear text-on-bear" : "border-border bg-card text-bear hover:bg-bear-soft",
      )}
    >
      <Square className="size-3" />
      {confirming ? "确认停止" : "停止"}
    </button>
  );
}

/**
 * Unified live view of Managed Strategy Deployments (`strategy_deployments`) +
 * their live open positions (`deployment:<id>`), embedded directly inside
 * Strategy Studio's "模拟运行" tab and Runs Ledger's "模拟" tab so the
 * Strategy → Backtest → Paper Deployment → Execution Center lifecycle stays continuous.
 */
export function StrategyDeploymentsLiveCard({
  strategyId,
  showAll = false,
  compact = false,
}: {
  strategyId?: string;
  showAll?: boolean;
  compact?: boolean;
}) {
  const { notify } = useToast();
  const { data: depData, isLoading: depsLoading } = useStrategyDeployments();
  const { data: openPosData } = usePaperSignalPositions("open");
  const controlDep = useControlDeployment();
  const [confirmStopId, setConfirmStopId] = useState<number | null>(null);

  useEffect(() => {
    if (confirmStopId == null) return;
    const t = window.setTimeout(() => setConfirmStopId(null), 4000);
    return () => window.clearTimeout(t);
  }, [confirmStopId]);

  const deployments = useMemo(() => {
    const all = depData?.deployments ?? [];
    if (showAll) return all;
    if (!strategyId) return [];
    return all.filter((d) => d.strategy_id === strategyId);
  }, [depData, strategyId, showAll]);

  const positionsByDepId = useMemo(() => {
    const map = new Map<number, NonNullable<typeof openPosData>["positions"]>();
    for (const p of openPosData?.positions ?? []) {
      const src = String(p.source_type ?? "");
      if (!src.startsWith("deployment:")) continue;
      const did = Number(src.split(":")[1]);
      if (!Number.isFinite(did)) continue;
      const arr = map.get(did) ?? [];
      arr.push(p);
      map.set(did, arr);
    }
    return map;
  }, [openPosData]);

  if (depsLoading && deployments.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-surface/50 px-3.5 py-3 text-[12px] text-text-3">
        正在同步托管模拟盘状态…
      </div>
    );
  }

  if (deployments.length === 0) {
    return null;
  }

  const runAction = (dep: StrategyDeploymentItem, action: "pause" | "resume" | "stop" | "run-now") => {
    const labelMap = {
      pause: "已暂停托管",
      resume: "已恢复托管",
      stop: "已停止托管",
      "run-now": "已完成即时巡检",
    };
    controlDep.mutate(
      { id: dep.id, action },
      {
        onSuccess: (res) => {
          const sig = res?.deployment?.last_signal;
          notify(
            labelMap[action],
            sig ? `#${dep.id} · ${sig.slice(0, 72)}` : `#${dep.id} ${dep.name}`,
            action === "pause" || action === "stop" ? "amber" : "bull",
          );
        },
        onError: (e) => notify("操作失败", e instanceof Error ? e.message : "请重试", "bear"),
      },
    );
  };

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[12px] font-bold text-text">
          <Radar className="size-3.5 text-bull" />
          <span>{showAll ? `托管模拟运行 (${deployments.length})` : `正在运行的托管实例 (${deployments.length})`}</span>
        </div>
        <Link
          to="/trade?tab=deployments"
          className="inline-flex items-center gap-1 text-[11px] font-semibold text-accent-text hover:underline"
        >
          交易中心托管
          <ArrowRight className="size-3" />
        </Link>
      </div>

      {deployments.map((dep) => {
        const st = statusMeta(dep.status);
        const openPositions = positionsByDepId.get(dep.id) ?? [];
        const unrealKnown = openPositions.every((p) => numOrNull(p.pnl_usdt) != null);
        const unrealPnl = unrealKnown
          ? openPositions.reduce((acc, p) => acc + Number(p.pnl_usdt), 0)
          : null;
        const unrealTone = signedTone(unrealPnl);
        const anyStale = openPositions.some((p) => isStaleMark(p.price_age_s));
        // Only paper deployments write to the paper ledger; a broker/live deployment's rows here
        // are simply absent, so an empty list is not a measurement of "no open positions".
        const ledgerKnown = dep.unrealized_pnl_known !== false;
        const realizedPnl = numOrNull(dep.realized_pnl);
        const realizedTone = signedTone(realizedPnl);
        const budget = numOrNull(dep.capital_budget);
        const totalOrders = numOrNull(dep.total_orders);
        const modeLabel =
          dep.execution_mode === "live"
            ? "实盘"
            : dep.execution_mode === "broker_demo"
            ? "券商模拟"
            : "模拟盘";

        return (
          <div
            key={dep.id}
            className="space-y-2.5 rounded-xl border border-bull/25 bg-surface/75 p-3.5 shadow-card"
          >
            {/* Header */}
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[11px] font-bold text-text-3">#{dep.id}</span>
                  <span className="truncate text-[12.5px] font-bold text-text">{dep.name}</span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                  <span className="rounded bg-card px-1.5 py-0.5 text-accent-text">
                    {formatDeploymentUniverse(dep)}
                  </span>
                  <span>{dep.timeframe}</span>
                  <span>·</span>
                  <span>{dep.broker_provider.toUpperCase()} {modeLabel}</span>
                </div>
              </div>
              <span
                className={cn(
                  "inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold",
                  st.pillClass,
                )}
              >
                <span className={cn("size-1.5 rounded-full", st.dotClass, st.pulse && "animate-pulse")} />
                {st.label}
              </span>
            </div>

            {/* 4 Live KPIs */}
            <div className={cn("grid gap-1.5", compact ? "grid-cols-2" : "grid-cols-2 sm:grid-cols-4")}>
              <div className="rounded-lg border border-border bg-card px-2.5 py-1.5">
                <div className="text-[10px] text-text-3">托管预算</div>
                <div className="tnum mt-0.5 font-mono text-[12.5px] font-bold text-text">
                  {budget == null
                    ? "—"
                    : `$${budget.toLocaleString("en-US", { maximumFractionDigits: 2 })}`}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-card px-2.5 py-1.5">
                <div className="text-[10px] text-text-3">在途持仓 / 浮盈</div>
                <div
                  className="tnum mt-0.5 font-mono text-[12.5px] font-bold text-text"
                  title={ledgerKnown ? undefined : "该部署的持仓不在模拟账本内，未统计"}
                >
                  {ledgerKnown ? openPositions.length : "—"}/{dep.max_open_positions}
                  {openPositions.length > 0 && (
                    <span
                      className={cn(
                        "ml-1 text-[11px]",
                        anyStale
                          ? "text-text-3"
                          : unrealTone === "bull"
                            ? "text-bull"
                            : unrealTone === "bear"
                              ? "text-bear"
                              : "text-text-2",
                      )}
                      title={anyStale ? "部分持仓现价未刷新，浮盈基于最近一次估值" : undefined}
                    >
                      ({formatSignedCurrency(unrealPnl)})
                    </span>
                  )}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-card px-2.5 py-1.5">
                <div className="text-[10px] text-text-3">累计下单</div>
                <div className="tnum mt-0.5 font-mono text-[12.5px] font-bold text-text">
                  {totalOrders == null ? "—" : `${totalOrders} 笔`}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-card px-2.5 py-1.5">
                <div className="text-[10px] text-text-3">已实现盈亏</div>
                <div
                  className={cn(
                    "tnum mt-0.5 font-mono text-[12.5px] font-bold",
                    realizedTone === "bull" ? "text-bull" : realizedTone === "bear" ? "text-bear" : "text-text-2",
                  )}
                >
                  {formatSignedCurrency(realizedPnl)}
                </div>
              </div>
            </div>

            {/* Latest Signal & Evaluation Timestamp */}
            <div className="space-y-1 rounded-lg border border-border/70 bg-card/80 px-2.5 py-2 text-[11px]">
              <div className="flex items-center justify-between gap-2 font-mono text-[10.5px] text-text-3">
                <span className="inline-flex items-center gap-1">
                  <Clock className="size-3" />
                  最近巡检：{formatEvalTime(dep.last_evaluated_at)}
                </span>
                <span>SL -{dep.stop_loss_pct}%</span>
              </div>
              {dep.last_signal ? (
                <div className="break-words font-mono text-[11px] leading-relaxed text-text-2">
                  最新信号：{dep.last_signal}
                </div>
              ) : (
                <div className="text-text-3">已接入后台自动巡检，等待满足入场条件后自动发单。</div>
              )}
              {dep.last_error && (
                <div className="flex items-start gap-1.5 text-bear">
                  <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                  <span className="break-words font-mono text-[10.5px]">{dep.last_error}</span>
                </div>
              )}
            </div>

            {/* Live Open Positions for this deployment */}
            {openPositions.length > 0 && (
              <div className="space-y-1">
                <div className="text-[10.5px] font-semibold text-text-3">
                  当前持仓 ({openPositions.length})
                </div>
                <div className="max-h-[140px] space-y-1 overflow-y-auto pr-0.5">
                  {openPositions.map((p) => {
                    const pnlPct = numOrNull(p.pnl_pct);
                    const pnlUsdt = numOrNull(p.pnl_usdt);
                    const sizeUsdt = numOrNull(p.size_usdt);
                    const isLong = String(p.side ?? "long").toLowerCase() === "long";
                    const stale = isStaleMark(p.price_age_s);
                    const tone = signedTone(pnlUsdt);
                    return (
                      <div
                        key={p.id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-card px-2.5 py-1.5 font-mono text-[11px]"
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          {isLong ? (
                            <TrendingUp className="size-3 shrink-0 text-bull" />
                          ) : (
                            <TrendingDown className="size-3 shrink-0 text-bear" />
                          )}
                          <span className="truncate font-semibold text-text">{p.symbol}</span>
                          <span
                            className={cn(
                              "rounded px-1 py-0.2 text-[10px] font-semibold",
                              isLong ? "bg-bull-soft text-bull" : "bg-bear-soft text-bear",
                            )}
                          >
                            {isLong ? "多" : "空"}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          <span className="tnum text-[10.5px] text-text-3">
                            {sizeUsdt == null ? "—" : `$${sizeUsdt.toFixed(0)}`}
                          </span>
                          <span
                            className={cn(
                              "tnum font-bold",
                              stale
                                ? "text-text-3"
                                : tone === "bull"
                                  ? "text-bull"
                                  : tone === "bear"
                                    ? "text-bear"
                                    : "text-text-2",
                            )}
                            title={stale ? "该盈亏基于未刷新的现价" : undefined}
                          >
                            {formatSignedPct(pnlPct)} ({formatSignedCurrency(pnlUsdt)})
                            {stale && (
                              <span className="ml-1 rounded bg-warn/15 px-1 py-0.2 text-[10px] font-semibold text-warn">
                                滞后
                              </span>
                            )}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Quick Controls */}
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {dep.status === "active" && (
                <>
                  <button
                    type="button"
                    disabled={controlDep.isPending}
                    onClick={() => runAction(dep, "run-now")}
                    className="inline-flex h-7 items-center gap-1 rounded-lg border border-accent/35 bg-accent-soft px-2.5 text-[11px] font-semibold text-accent-text hover:bg-accent hover:text-on-accent disabled:opacity-50"
                  >
                    <RefreshCcw className={cn("size-3", controlDep.isPending && "animate-spin")} />
                    立即巡检
                  </button>
                  <button
                    type="button"
                    disabled={controlDep.isPending}
                    onClick={() => runAction(dep, "pause")}
                    className="inline-flex h-7 items-center gap-1 rounded-lg border border-border bg-card px-2.5 text-[11px] font-semibold text-text-2 hover:text-text disabled:opacity-50"
                  >
                    <Pause className="size-3" />
                    暂停
                  </button>
                  <StopDeploymentButton
                    confirming={confirmStopId === dep.id}
                    disabled={controlDep.isPending}
                    onConfirm={() => {
                      if (confirmStopId !== dep.id) {
                        setConfirmStopId(dep.id);
                        return;
                      }
                      setConfirmStopId(null);
                      runAction(dep, "stop");
                    }}
                  />
                </>
              )}
              {dep.status === "paused" && (
                <>
                  <button
                    type="button"
                    disabled={controlDep.isPending}
                    onClick={() => runAction(dep, "resume")}
                    className="inline-flex h-7 items-center gap-1 rounded-lg border border-bull/40 bg-bull-soft px-2.5 text-[11px] font-semibold text-bull hover:opacity-90 disabled:opacity-50"
                  >
                    <Play className="size-3" />
                    恢复运行
                  </button>
                  <StopDeploymentButton
                    confirming={confirmStopId === dep.id}
                    disabled={controlDep.isPending}
                    onConfirm={() => {
                      if (confirmStopId !== dep.id) {
                        setConfirmStopId(dep.id);
                        return;
                      }
                      setConfirmStopId(null);
                      runAction(dep, "stop");
                    }}
                  />
                </>
              )}
              {dep.status === "stopped" && (
                <button
                  type="button"
                  disabled={controlDep.isPending}
                  onClick={() => runAction(dep, "resume")}
                  className="inline-flex h-7 items-center gap-1 rounded-lg border border-bull/40 bg-bull-soft px-2.5 text-[11px] font-semibold text-bull hover:opacity-90 disabled:opacity-50"
                >
                  <Play className="size-3" />
                  重新启动
                </button>
              )}
            </div>
            {confirmStopId === dep.id && (
              <div className="text-[11px] text-bear">
                停止后不再自动巡检与发单，再次点击「确认停止」生效。
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
