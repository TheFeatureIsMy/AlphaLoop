import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Background,
  BackgroundVariant,
  Controls,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Download,
  ExternalLink,
  Eye,
  FileCode2,
  FilePlus2,
  FileText,
  FlaskConical,
  Network,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { EmptyState } from "@/components/shell/EmptyState";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { api } from "@/lib/api";
import { formatSignedNumber, formatSignedPct, signedTone } from "@/lib/format";
import {
  useCreateRagNote,
  useDeleteRagDocument,
  useFactorList,
  useQlibStatus,
  useRagDocumentDetail,
  useRagGenerate,
  useRagGraph,
  useRagKnowledge,
  useRagSearch,
  useRunFactorResearch,
  useRunQlibAlpha158Rank,
  useSyncRagReflections,
  useUploadRagDocument,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import { useTheme } from "@/theme/ThemeProvider";
import { useToast } from "@/lib/toast";
import type { QlibAlpha158RankResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

const FACTOR_PERIODS = [
  { id: "1M", label: "近 1 月" },
  { id: "3M", label: "近 3 月" },
  { id: "6M", label: "近 6 月" },
  { id: "1Y", label: "近 1 年" },
] as const;

const QLIB_HORIZONS = [
  { days: 3, label: "未来 3 日" },
  { days: 5, label: "未来 5 日" },
  { days: 10, label: "未来 10 日" },
] as const;

const FACTOR_CATEGORIES = [
  { id: "all", label: "全部" },
  { id: "qlib_alpha158", label: "Qlib Alpha158" },
  { id: "momentum", label: "动量" },
  { id: "volatility", label: "波动" },
  { id: "volume", label: "量价" },
  { id: "technical", label: "技术/回归" },
] as const;

const NOTE_CATEGORIES = [
  { id: "playbook", label: "交易纪律 / Playbook" },
  { id: "thesis", label: "标的研判备忘" },
  { id: "reflection", label: "复盘教训" },
] as const;

const CRYPTO_FALLBACK_UNIVERSE = [
  "BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT",
  "DOGE/USDT", "AVAX/USDT", "LINK/USDT", "SUI/USDT", "ARB/USDT",
  "OP/USDT", "APT/USDT",
];

function isKnownMetric(val: unknown): boolean {
  if (typeof val === "number") return Number.isFinite(val);
  if (typeof val === "string" && val.trim() !== "") return Number.isFinite(Number(val));
  return false;
}

function fmtMetric(val: unknown, suffix = ""): string {
  if (!isKnownMetric(val)) return "—";
  return `${Number(val).toFixed(3)}${suffix}`;
}

export function FactorLabPanel({
  onAnalyzeSymbol,
}: {
  onAnalyzeSymbol?: (symbol: string) => void;
} = {}) {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { market, meta, sectors } = useMarketScope();
  const { data: factors, isLoading } = useFactorList();
  const { data: qlibStatus } = useQlibStatus();
  const runFactor = useRunFactorResearch();
  const runQlib = useRunQlibAlpha158Rank();

  const [selectedFactor, setSelectedFactor] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [period, setPeriod] = useState<string>("6M");
  const [qlibForwardDays, setQlibForwardDays] = useState<number>(5);
  const [showRawJson, setShowRawJson] = useState(false);

  const defaultUniverseStr = useMemo(() => {
    const pool = Array.from(
      new Set([
        ...meta.watchSymbols,
        ...sectors.flatMap((s) => s.tickers),
        ...(market === "crypto" || market === "all" ? CRYPTO_FALLBACK_UNIVERSE : []),
      ])
    ).slice(0, 12);
    return pool.join(", ");
  }, [market, meta.watchSymbols, sectors]);

  const [universe, setUniverse] = useState(defaultUniverseStr);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [qlibResult, setQlibResult] = useState<QlibAlpha158RankResponse | null>(null);

  useEffect(() => {
    setUniverse(defaultUniverseStr);
    setQlibResult(null);
    setResult(null);
  }, [defaultUniverseStr]);

  const list = factors ?? [];
  const filteredFactors = useMemo(() => {
    if (categoryFilter === "all") return list;
    if (categoryFilter === "technical") {
      return list.filter((f) => f.category === "technical" || f.category === "mean_reversion");
    }
    return list.filter((f) => f.category === categoryFilter);
  }, [categoryFilter, list]);

  const activeFactor = selectedFactor || list[0]?.name || "alpha158_rsv20";
  const assetList = universe
    .split(/[\s,，;；]+/)
    .map((s) => s.trim())
    .filter(Boolean);

  const metricsObj = (
    (result?.metrics && typeof result.metrics === "object" ? result.metrics : result) ?? null
  ) as Record<string, unknown> | null;
  const resultStatus = String(result?.status ?? "").toLowerCase();
  const factorErrorText = result?.error ?? metricsObj?.error;
  const isInsufficient = resultStatus === "insufficient_data" || Boolean(factorErrorText);

  const metricRows = [
    { label: "IC 均值", raw: metricsObj?.ic_mean ?? metricsObj?.mean_ic ?? metricsObj?.ic, pct: false },
    { label: "Rank IC", raw: metricsObj?.rank_ic ?? metricsObj?.rank_ic_mean, pct: false },
    { label: "IR / Sharpe", raw: metricsObj?.ic_ir ?? metricsObj?.sharpe ?? metricsObj?.long_short_sharpe, pct: false },
    { label: "多空收益", raw: metricsObj?.long_short_return, pct: true },
  ].map((m) => {
    const known = isKnownMetric(m.raw);
    return {
      label: m.label,
      known,
      value: !known ? "—" : m.pct ? `${(Number(m.raw) * 100).toFixed(2)}%` : fmtMetric(m.raw),
    };
  });

  return (
    <div className="space-y-4">
      {/* Qlib Alpha158 + LightGBM Multi-Factor Cross-Sectional Engine */}
      <VoltCard className="space-y-4 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <Cpu className="size-4 text-accent-text" />
              <span>Qlib Alpha158 + LightGBM 多因子截面选股引擎</span>
              <span className="rounded-full border border-accent/35 bg-accent-soft px-2 py-0.5 text-[10.5px] font-semibold text-accent-text">
                {qlibStatus?.engine === "qlib_alpha158_lightgbm"
                  ? `LightGBM · ${qlibStatus.alpha158_feature_count} 特征`
                  : "Alpha158 截面引擎就绪"}
              </span>
            </div>
            <p className="mt-1 text-[12px] text-text-2">
              按时间严格 70/30 切分训练与样本外验证（零前视偏差），自动融合 10 个 Qlib Alpha158 核心量价因子与动量/波动特征，支持 Crypto / A股 / 港股 / 美股 截面打分。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-0.5 rounded-full border border-border bg-surface p-0.5">
              {QLIB_HORIZONS.map((h) => (
                <button
                  key={h.days}
                  type="button"
                  onClick={() => setQlibForwardDays(h.days)}
                  className={cn(
                    "rounded-full px-2.5 py-1 text-[11.5px] font-medium transition",
                    qlibForwardDays === h.days
                      ? "bg-card font-semibold text-text shadow-card"
                      : "text-text-2 hover:text-text"
                  )}
                >
                  {h.label}
                </button>
              ))}
            </div>
            <VoltButton
              size="sm"
              variant="primary"
              disabled={runQlib.isPending || assetList.length < 4}
              onClick={() => {
                runQlib.mutate(
                  {
                    universe: assetList,
                    market: market === "all" ? "crypto" : market,
                    period: period === "1M" ? "3M" : period,
                    forward_days: qlibForwardDays,
                    train_ratio: 0.7,
                  },
                  {
                    onSuccess: (res) => {
                      setQlibResult(res);
                      if (res.status !== "ok") {
                        notify("Qlib 截面样本不足", res.message || "请检查资产池或扩大窗口", "amber");
                      } else {
                        notify(
                          "Qlib Alpha158 选股完成",
                          `${res.universe_size ?? assetList.length} 只标的已完成样本外 Rank IC 检定`,
                          "bull"
                        );
                      }
                    },
                    onError: (e) =>
                      notify("Qlib 引擎运行失败", e instanceof Error ? e.message : "请求失败", "bear"),
                  }
                );
              }}
            >
              <Sparkles className="size-3.5" />
              {runQlib.isPending ? "LightGBM 训练与打分中…" : "运行 Qlib Alpha158 截面打分"}
            </VoltButton>
          </div>
        </div>

        {qlibResult && (
          <div className="space-y-4 rounded-xl border border-border bg-surface p-4">
            {qlibResult.status !== "ok" ? (
              <div className="rounded-lg border border-warn/35 bg-warn/10 px-3 py-2 text-xs text-warn">
                {qlibResult.message || "有效日线样本不足，建议至少包含 4 只以上标的并选择 6M/1Y 窗口。"}
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5">
                  {[
                    {
                      label: "样本外 Rank IC",
                      value: fmtMetric(qlibResult.metrics?.rank_ic_mean),
                      tone:
                        qlibResult.metrics?.rank_ic_mean == null
                          ? "text-text-3"
                          : qlibResult.metrics.rank_ic_mean > 0.04
                            ? "text-bull"
                            : "text-text",
                    },
                    {
                      label: "样本外 IC / IR",
                      value: `${fmtMetric(qlibResult.metrics?.ic_mean)} / ${fmtMetric(qlibResult.metrics?.ic_ir)}`,
                      tone:
                        qlibResult.metrics?.ic_mean == null && qlibResult.metrics?.ic_ir == null
                          ? "text-text-3"
                          : "text-text",
                    },
                    {
                      label: "多空累计收益",
                      value:
                        qlibResult.metrics?.long_short_return != null
                          ? formatSignedPct(qlibResult.metrics.long_short_return * 100, 2)
                          : "—",
                      tone:
                        qlibResult.metrics?.long_short_return == null
                          ? "text-text-3"
                          : signedTone(qlibResult.metrics.long_short_return * 100, 2) === "bull"
                            ? "text-bull"
                            : signedTone(qlibResult.metrics.long_short_return * 100, 2) === "bear"
                              ? "text-bear"
                              : "text-text-2",
                    },
                    {
                      label: "多空夏普",
                      value: fmtMetric(qlibResult.metrics?.long_short_sharpe),
                      tone: qlibResult.metrics?.long_short_sharpe == null ? "text-text-3" : "text-text",
                    },
                    {
                      label: "训练 / 样本外",
                      value: `${qlibResult.train_days ?? 0}d / ${qlibResult.test_days ?? 0}d`,
                      tone: "text-text-2",
                    },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg border border-border bg-card p-2.5">
                      <div className="font-mono text-[10.5px] text-text-3">{item.label}</div>
                      <div className={cn("tnum mt-0.5 font-mono text-[13.5px] font-bold", item.tone)}>
                        {item.value}
                      </div>
                    </div>
                  ))}
                </div>

                <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.45fr_1fr]">
                  {/* Ranked Assets Table */}
                  <div className="overflow-x-auto rounded-lg border border-border bg-card">
                    <table className="w-full text-left text-[12px]">
                      <thead className="border-b border-border bg-surface/60 font-mono text-[10.5px] uppercase text-text-3">
                        <tr>
                          <th className="px-3 py-2">#</th>
                          <th className="px-3 py-2">标的</th>
                          <th className="px-3 py-2 text-right">预期收益</th>
                          <th className="px-3 py-2 text-right">Z-Score</th>
                          <th className="px-3 py-2 text-right">20日涨跌</th>
                          <th className="px-3 py-2 text-center">截面信号</th>
                          <th className="px-3 py-2 text-right">推演</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {(qlibResult.rankings ?? []).map((row) => (
                          <tr key={row.symbol} className="hover:bg-surface/40">
                            <td className="tnum px-3 py-2 font-mono text-text-3">{row.rank}</td>
                            <td className="px-3 py-2 font-mono font-semibold text-text">
                              {row.symbol}
                              <span className="ml-1.5 text-[10.5px] font-normal text-text-3">
                                {row.last_close}
                              </span>
                            </td>
                            <td
                              className={cn(
                                "tnum px-3 py-2 text-right font-mono font-semibold",
                                signedTone(row.predicted_return_pct, 2) === "bull"
                                  ? "text-bull"
                                  : signedTone(row.predicted_return_pct, 2) === "bear"
                                    ? "text-bear"
                                    : "text-text-2"
                              )}
                            >
                              {formatSignedPct(row.predicted_return_pct, 2)}
                            </td>
                            <td className="tnum px-3 py-2 text-right font-mono text-text-2">
                              {formatSignedNumber(row.z_score, 2)}
                            </td>
                            <td
                              className={cn(
                                "tnum px-3 py-2 text-right font-mono",
                                signedTone(row.ret_20d_pct, 1) === "bull"
                                  ? "text-bull"
                                  : signedTone(row.ret_20d_pct, 1) === "bear"
                                    ? "text-bear"
                                    : "text-text-2"
                              )}
                            >
                              {formatSignedPct(row.ret_20d_pct, 1)}
                            </td>
                            <td className="px-3 py-2 text-center">
                              <span
                                className={cn(
                                  "inline-block rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold",
                                  row.signal === "OVERWEIGHT"
                                    ? "bg-bull-soft text-bull"
                                    : row.signal === "UNDERWEIGHT"
                                    ? "bg-bear-soft text-bear"
                                    : "bg-surface text-text-2"
                                )}
                              >
                                {row.signal === "OVERWEIGHT"
                                  ? "超配做多"
                                  : row.signal === "UNDERWEIGHT"
                                  ? "低配回避"
                                  : "中性观望"}
                              </span>
                            </td>
                            <td className="px-3 py-2 text-right">
                              <button
                                type="button"
                                onClick={() => {
                                  if (onAnalyzeSymbol) {
                                    onAnalyzeSymbol(row.symbol);
                                  } else {
                                    navigate(`/research?tab=ai&symbol=${encodeURIComponent(row.symbol)}`);
                                  }
                                }}
                                className="inline-flex items-center gap-0.5 font-mono text-[11px] text-accent-text hover:underline"
                              >
                                辩论
                                <ArrowUpRight className="size-3" />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* Feature Importances */}
                  <div className="space-y-2.5 rounded-lg border border-border bg-card p-3.5">
                    <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.05em] text-text-2">
                      Alpha158 模型特征权重 Top 8
                    </div>
                    <div className="space-y-2">
                      {(qlibResult.feature_importances ?? []).map((fi) => (
                        <div key={fi.feature} className="space-y-1">
                          <div className="flex items-center justify-between text-[11.5px]">
                            <span className="truncate font-mono font-medium text-text" title={fi.description}>
                              {fi.feature}
                            </span>
                            <span className="tnum font-mono text-text-2">{fi.importance_pct.toFixed(1)}%</span>
                          </div>
                          <div className="h-1.5 overflow-hidden rounded-full bg-surface">
                            <div
                              className="h-full rounded-full bg-accent"
                              style={{ width: `${Math.min(100, Math.max(4, fi.importance_pct * 2.4))}%` }}
                            />
                          </div>
                          <div className="text-[10.5px] text-text-3">{fi.description}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </>
            )}
          </div>
        )}
      </VoltCard>

      {/* Single-Factor Registry & IC Evaluator */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.2fr_1fr]">
        <VoltCard className="p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <FlaskConical className="size-4 text-accent-text" />
              系统因子库 ({filteredFactors.length}/{list.length})
            </div>
            <div className="flex flex-wrap gap-1">
              {FACTOR_CATEGORIES.map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setCategoryFilter(cat.id)}
                  className={cn(
                    "rounded-full border px-2.5 py-0.5 text-[11px] transition",
                    categoryFilter === cat.id
                      ? "border-accent bg-accent-soft font-semibold text-accent-text"
                      : "border-border bg-surface text-text-2 hover:text-text"
                  )}
                >
                  {cat.label}
                </button>
              ))}
            </div>
          </div>
          {isLoading ? (
            <div className="flex justify-center py-12">
              <div className="flex items-center gap-2 rounded-full border border-border bg-surface px-4 py-2 text-[12px] text-text-2">
                <span className="size-2 animate-pulse rounded-full bg-accent" />
                <span>加载因子库…</span>
              </div>
            </div>
          ) : filteredFactors.length === 0 ? (
            <EmptyState compact icon={<FlaskConical />} title="暂无可用因子" description="后端 Factor Registry 加载后将在这里展示。" />
          ) : (
            <div className="grid max-h-[460px] grid-cols-1 gap-2.5 overflow-y-auto pr-1 sm:grid-cols-2">
              {filteredFactors.map((f) => {
                const active = activeFactor === f.name;
                const isAlpha158 = f.category === "qlib_alpha158";
                return (
                  <button
                    key={f.name}
                    type="button"
                    onClick={() => setSelectedFactor(f.name)}
                    className={cn(
                      "w-full rounded-xl border p-3 text-left transition",
                      active
                        ? "border-accent bg-accent-soft/60 shadow-card"
                        : "border-border bg-card hover:border-border-hover hover:bg-surface"
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[12.5px] font-bold text-text">{f.name}</span>
                      <span
                        className={cn(
                          "rounded-full border px-2 py-0.5 font-mono text-[10.5px]",
                          isAlpha158
                            ? "border-accent/40 bg-accent-soft text-accent-text"
                            : "border-border bg-surface text-text-2"
                        )}
                      >
                        {isAlpha158 ? "Alpha158" : f.category}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11.5px] text-text-2">{f.description || "量化因子检测"}</p>
                  </button>
                );
              })}
            </div>
          )}
        </VoltCard>

        <VoltCard className="space-y-4 p-5">
          <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
            单因子截面回测与 IC 检定
          </div>
          <div>
            <label className="mb-1.5 block font-mono text-[11px] uppercase tracking-[0.06em] text-text-3">
              选中因子
            </label>
            <div className="rounded-xl border border-accent/35 bg-accent-soft px-3.5 py-2 font-mono text-[13px] font-semibold text-accent-text">
              {activeFactor}
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between font-mono text-[11px] uppercase tracking-[0.06em] text-text-3">
              <span>评估窗口</span>
              <span>{period}</span>
            </div>
            <div className="inline-flex items-center gap-0.5 rounded-full border border-border bg-surface p-0.5">
              {FACTOR_PERIODS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setPeriod(p.id)}
                  className={cn(
                    "rounded-full px-3 py-1 text-xs font-medium transition",
                    period === p.id ? "bg-card font-semibold text-text shadow-card" : "text-text-2 hover:text-text"
                  )}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between font-mono text-[11px] uppercase tracking-[0.06em] text-text-3">
              <span>截面资产池（供单因子 & Qlib 共用，逗号分隔）</span>
              <span className={assetList.length >= 10 ? "text-bull" : "text-warn"}>{assetList.length} 只</span>
            </div>
            <textarea
              rows={3}
              value={universe}
              onChange={(e) => setUniverse(e.target.value)}
              className="w-full rounded-xl border border-border bg-surface px-3 py-2 font-mono text-[12px] text-text focus:border-accent"
            />
          </div>

          <VoltButton
            size="md"
            variant="primary"
            className="w-full"
            disabled={runFactor.isPending || assetList.length === 0}
            onClick={() => {
              setShowRawJson(false);
              runFactor.mutate(
                {
                  universe: assetList,
                  factor_name: activeFactor,
                  period,
                  forward_days: 5,
                  market: market === "all" ? "crypto" : market,
                },
                {
                  onSuccess: (res) => {
                    setResult(res);
                    const st = String(res.status ?? "").toLowerCase();
                    if (st === "insufficient_data" || res.error) {
                      notify(
                        "样本或行情不足",
                        String(res.message ?? res.detail ?? res.error ?? "截面标的不足或缺少历史 K 线"),
                        "amber"
                      );
                    } else {
                      notify("因子评估完成", `${activeFactor} (${period}) 已完成统计检定`, "bull");
                    }
                  },
                  onError: (e) => notify("因子评估失败", e instanceof Error ? e.message : "请求失败", "bear"),
                }
              );
            }}
          >
            {runFactor.isPending ? "计算 IC / 分层收益…" : "运行单因子 IC 评估"}
          </VoltButton>

          {result && (
            <div className="space-y-3 rounded-xl border border-border bg-surface p-3.5">
              {isInsufficient ? (
                <div className="rounded-lg border border-warn/35 bg-warn/10 px-3 py-2 text-xs text-warn">
                  {String(result.message ?? result.detail ?? factorErrorText ?? "当前资产池或历史样本不足，无法计算有效截面 IC。")}
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                  {metricRows.map((m) => (
                    <div key={m.label} className="rounded-lg border border-border bg-card p-2.5">
                      <div className="font-mono text-[11px] text-text-3">{m.label}</div>
                      <div
                        className={cn(
                          "tnum mt-0.5 font-mono text-sm font-bold",
                          m.known ? "text-text" : "text-text-3",
                        )}
                      >
                        {m.value}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <button
                type="button"
                onClick={() => setShowRawJson((v) => !v)}
                className="inline-flex items-center gap-1 font-mono text-[11px] text-text-3 hover:text-text"
              >
                {showRawJson ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
                {showRawJson ? "收起原始回执" : "展开原始统计回执 (JSON)"}
              </button>
              {showRawJson && (
                <pre className="max-h-[220px] overflow-auto rounded-lg border border-border bg-card p-3 font-mono text-[11px] text-text-2">
                  {JSON.stringify(result, null, 2)}
                </pre>
              )}
            </div>
          )}
        </VoltCard>
      </div>
    </div>
  );
}

export function RagWorkspacePanel() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { market } = useMarketScope();
  const { isDark } = useTheme();
  const ragTheme: "dark" | "light" = isDark ? "dark" : "light";
  const { data: docs, isLoading } = useRagKnowledge();
  const uploadDoc = useUploadRagDocument();
  const createNote = useCreateRagNote();
  const deleteDoc = useDeleteRagDocument();
  const syncReflections = useSyncRagReflections();
  const search = useRagSearch();
  const generate = useRagGenerate();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [query, setQuery] = useState("");
  const [prompt, setPrompt] = useState("");
  const [hits, setHits] = useState<Array<Record<string, unknown>>>([]);
  const [generated, setGenerated] = useState<Record<string, unknown> | null>(null);
  const [ragView, setRagView] = useState<"docs" | "graph" | "synth">("docs");
  const [selectedDocId, setSelectedDocId] = useState<number | string | null>(null);
  const [previewMode, setPreviewMode] = useState<"html" | "markdown" | "chunks">("html");
  const [copiedMd, setCopiedMd] = useState(false);

  const { data: docDetail, isLoading: detailLoading } = useRagDocumentDetail(selectedDocId, ragTheme);
  const { data: graphData, isLoading: graphLoading } = useRagGraph();

  const handleDownloadDoc = async (fmt: "html" | "md") => {
    if (!docDetail) return;
    try {
      const content =
        fmt === "html" && docDetail.html_content
          ? docDetail.html_content
          : fmt === "md" && (docDetail.markdown_content || docDetail.full_text)
          ? docDetail.markdown_content || docDetail.full_text
          : await api.getText(`/api/rag/knowledge/${docDetail.id}/export?format=${fmt}&theme=${ragTheme}`);
      const blob = new Blob([content], {
        type: fmt === "html" ? "text/html;charset=utf-8" : "text/markdown;charset=utf-8",
      });
      const base = docDetail.filename.replace(/\.[^.]+$/, "");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${base}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      notify("文档已下载", `${base}.${fmt}`, "bull");
    } catch (err) {
      notify("导出失败", err instanceof Error ? err.message : "请重试", "bear");
    }
  };

  const handleOpenHtmlNewTab = () => {
    if (!docDetail?.html_content) return;
    const blob = new Blob([docDetail.html_content], { type: "text/html;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener,noreferrer");
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };

  const handleCopyMarkdown = async () => {
    const md = docDetail?.markdown_content || docDetail?.full_text || "";
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      setCopiedMd(true);
      window.setTimeout(() => setCopiedMd(false), 1800);
      notify("已复制 Markdown", "可直接粘贴至 Notion / Obsidian / 文档工具", "bull");
    } catch {
      notify("复制失败", "请手动选择复制", "amber");
    }
  };

  useEffect(() => {
    if (selectedDocId === null && (docs?.length ?? 0) > 0) {
      setSelectedDocId(docs![0].id);
    } else if (selectedDocId !== null && docs && !docs.some((d) => String(d.id) === String(selectedDocId))) {
      setSelectedDocId(docs[0]?.id ?? null);
    }
  }, [docs, selectedDocId]);

  const flowGraph = useMemo(() => {
    const rawNodes = graphData?.nodes ?? [];
    const rawEdges = graphData?.edges ?? [];
    const docNodes = rawNodes.filter((n) => n.type === "document");
    const symNodes = rawNodes.filter((n) => n.type === "symbol");
    const kwNodes = rawNodes.filter((n) => n.type === "concept");

    const rfNodes: Node[] = [];
    docNodes.forEach((n, idx) => {
      rfNodes.push({
        id: n.id,
        position: { x: 24, y: idx * 86 + 20 },
        data: { label: `📄 ${n.label.slice(0, 26)}${n.label.length > 26 ? "…" : ""} (${n.meta ?? ""})` },
        style: {
          background: "var(--card)",
          color: "var(--text)",
          border: "1px solid var(--accent)",
          borderRadius: 10,
          fontSize: 12,
          padding: "8px 12px",
          width: 240,
          cursor: "pointer",
        },
      });
    });
    symNodes.forEach((n, idx) => {
      rfNodes.push({
        id: n.id,
        position: { x: 350, y: idx * 78 + 24 },
        data: { label: `🎯 ${n.label} · ${n.meta ?? ""}` },
        style: {
          background: "rgba(0,168,107,0.12)",
          color: "var(--bull)",
          border: "1px solid rgba(0,168,107,0.45)",
          borderRadius: 999,
          fontSize: 11.5,
          fontWeight: 600,
          padding: "6px 14px",
        },
      });
    });
    kwNodes.forEach((n, idx) => {
      rfNodes.push({
        id: n.id,
        position: { x: 620, y: idx * 74 + 24 },
        data: { label: `# ${n.label} · ${n.meta ?? ""}` },
        style: {
          background: "rgba(167,139,250,0.12)",
          color: "var(--text)",
          border: "1px solid rgba(167,139,250,0.4)",
          borderRadius: 10,
          fontSize: 11.5,
          padding: "6px 12px",
        },
      });
    });

    const rfEdges: Edge[] = rawEdges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      animated: e.relation === "覆盖标的",
      style: {
        stroke: e.relation === "覆盖标的" ? "rgba(0,168,107,0.6)" : "rgba(167,139,250,0.45)",
        strokeWidth: 1.5,
      },
    }));
    return { nodes: rfNodes, edges: rfEdges };
  }, [graphData]);

  // Inline note composer
  const [showNoteForm, setShowNoteForm] = useState(false);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteCategory, setNoteCategory] = useState("playbook");
  const [noteContent, setNoteContent] = useState("");

  const runSearch = () => {
    if (!query.trim() || search.isPending) return;
    search.mutate(
      { query: query.trim(), top_k: 5 },
      {
        onSuccess: (res) => setHits(res.results ?? []),
        onError: (e) => notify("检索失败", e instanceof Error ? e.message : "请检查连接", "bear"),
      }
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/25 bg-accent-soft/30 px-4 py-2.5 text-[12px]">
        <div className="flex flex-wrap items-center gap-2 text-text">
          <span className="rounded-full bg-accent px-2 py-0.5 font-mono text-[10.5px] font-bold text-black">
            RAG v2 · BM25 + 知识图谱
          </span>
          <span>
            支持文档全文与切片预览、文档↔标的↔主题关联图谱，实时挂载至多智体投研（<code className="font-mono text-accent-text">search_rag_knowledge</code>）。
          </span>
        </div>

        <div className="inline-flex items-center rounded-lg border border-border bg-surface p-0.5 text-[12px]">
          {[
            { id: "docs" as const, label: "文档与全文预览", icon: Eye },
            { id: "graph" as const, label: "知识关联图谱", icon: Network },
            { id: "synth" as const, label: "RAG 策略合成", icon: Sparkles },
          ].map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setRagView(item.id)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition",
                  ragView === item.id ? "bg-card text-text shadow-sm" : "text-text-2 hover:text-text"
                )}
              >
                <Icon className="size-3.5" />
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {ragView === "graph" && (
        <VoltCard className="space-y-3 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <Network className="size-4 text-accent-text" />
                知识库实体与文档关联图谱（点击左侧文档节点可直达全文预览）
              </div>
              <p className="mt-1 text-[12px] text-text-3">
                自动提取文档中涉及的股票/币种标的与跨文档共享主题，直观展示研报、财报笔记与复盘沉淀之间的脉络。
              </p>
            </div>
            {graphData?.stats && (
              <div className="flex items-center gap-2 font-mono text-[11.5px]">
                <span className="rounded-md border border-accent/35 bg-accent-soft/30 px-2 py-0.5 text-accent-text">
                  文档 {graphData.stats.documents}
                </span>
                <span className="rounded-md border border-bull/35 bg-bull-soft/20 px-2 py-0.5 text-bull">
                  关联标的 {graphData.stats.symbols}
                </span>
                <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-text-2">
                  共享主题 {graphData.stats.concepts}
                </span>
              </div>
            )}
          </div>
          {graphLoading ? (
            <div className="py-16 text-center text-xs text-text-3">正在构建知识关联图谱…</div>
          ) : flowGraph.nodes.length === 0 ? (
            <EmptyState
              compact
              icon={<Network />}
              title="暂无可关联的知识节点"
              description="上传研报、新建笔记或点击「同步投研复盘」后，系统会自动构建文档、标的与主题关联图谱。"
            />
          ) : (
            <div className="h-[520px] w-full overflow-hidden rounded-xl border border-border bg-bg">
              <ReactFlow
                nodes={flowGraph.nodes}
                edges={flowGraph.edges}
                fitView
                onNodeClick={(_, node) => {
                  if (node.id.startsWith("doc:")) {
                    const idNum = Number(node.id.slice(4));
                    if (Number.isFinite(idNum)) {
                      setSelectedDocId(idNum);
                      setRagView("docs");
                    }
                  }
                }}
              >
                <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="rgba(148,163,184,0.22)" />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
          )}
        </VoltCard>
      )}

      {ragView === "synth" && (
        <VoltCard className="mx-auto max-w-[820px] space-y-4 p-5">
          <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
            <Sparkles className="size-4 text-accent-text" />
            RAG 上下文策略合成与安全审计
          </div>
          <textarea
            rows={4}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="描述想结合知识库研报生成的交易逻辑，例如：基于 1H OB 突破与 FVG 回踩的顺势防守策略…"
            className="w-full rounded-xl border border-border bg-surface p-3.5 text-[13px] text-text focus:border-accent"
          />
          <VoltButton
            size="md"
            variant="primary"
            className="w-full"
            disabled={!prompt.trim() || generate.isPending}
            onClick={() =>
              generate.mutate(
                { prompt: prompt.trim(), risk_level: "medium", market: market === "all" ? "crypto" : market },
                {
                  onSuccess: (res) => {
                    setGenerated(res);
                    notify("RAG 策略合成完成", "已完成安全规则扫描", "bull");
                  },
                  onError: (e) => notify("合成失败", e instanceof Error ? e.message : "请检查模型配置", "bear"),
                }
              )
            }
          >
            {generate.isPending ? "结合知识库生成中…" : "生成并运行安全审计"}
          </VoltButton>

          {generated && (
            <div className="space-y-2 rounded-xl border border-border bg-surface p-3.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-bold text-text">安全扫描状态</span>
                <span
                  className={cn(
                    "rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold",
                    String(generated.safety_status) === "safe" || String(generated.safety_status) === "pass"
                      ? "bg-bull-soft text-bull"
                      : "bg-warn/15 text-warn"
                  )}
                >
                  {String(generated.safety_status ?? "CHECKED")}
                </span>
              </div>
              {generated.explanation != null && <p className="text-text-2">{String(generated.explanation)}</p>}
              <pre className="max-h-[260px] overflow-auto rounded-lg border border-border bg-card p-2.5 font-mono text-[11px] text-text">
                {String(generated.code ?? "")}
              </pre>
            </div>
          )}
        </VoltCard>
      )}

      {ragView === "docs" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <VoltCard className="space-y-4 p-5 lg:col-span-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <BookOpen className="size-4 text-accent-text" />
                投研知识库文档 ({(docs ?? []).length})
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".txt,.md,.html,.htm,.pdf,.csv,.json"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    uploadDoc.mutate(file, {
                      onSuccess: (res) =>
                        notify(
                          "研报已入库",
                          `${file.name} 已切分 ${String(res.chunks_created ?? "")} 段并建好 BM25 索引`,
                          "bull"
                        ),
                      onError: (err) => notify("上传失败", err instanceof Error ? err.message : "请重试", "bear"),
                    });
                    e.target.value = "";
                  }}
                />
                <VoltButton
                  size="sm"
                  variant="secondary"
                  disabled={syncReflections.isPending}
                  onClick={() =>
                    syncReflections.mutate(15, {
                      onSuccess: (res) => {
                        if ((res.synced ?? 0) > 0) {
                          notify("投研复盘已沉淀", `已将最近 ${res.synced} 份投研结论与风控警示写入知识库`, "bull");
                        } else {
                          notify("暂无历史投研报告", res.message || "先运行一次 AI 多智体推演即可同步", "amber");
                        }
                      },
                      onError: (err) => notify("同步失败", err instanceof Error ? err.message : "请重试", "bear"),
                    })
                  }
                >
                  <RefreshCw className={cn("size-3.5", syncReflections.isPending && "animate-spin")} />
                  同步复盘
                </VoltButton>
                <VoltButton size="sm" variant="secondary" onClick={() => setShowNoteForm((v) => !v)}>
                  <FilePlus2 className="size-3.5" />
                  新建笔记
                </VoltButton>
                <VoltButton
                  size="sm"
                  variant="primary"
                  disabled={uploadDoc.isPending}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Upload className="size-3.5" />
                  {uploadDoc.isPending ? "索引中…" : "上传"}
                </VoltButton>
              </div>
            </div>

            {showNoteForm && (
              <div className="space-y-3 rounded-xl border border-accent/35 bg-surface p-3.5">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[11px] font-semibold uppercase text-accent-text">
                    新建私有交易纪律 / 研判笔记
                  </span>
                  <select
                    value={noteCategory}
                    onChange={(e) => setNoteCategory(e.target.value)}
                    className="rounded-lg border border-border bg-card px-2 py-1 text-[11.5px] text-text"
                  >
                    {NOTE_CATEGORIES.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </div>
                <input
                  value={noteTitle}
                  onChange={(e) => setNoteTitle(e.target.value)}
                  placeholder="笔记标题，例如：极端行情减仓与止损铁律"
                  className="w-full rounded-lg border border-border bg-card px-3 py-1.5 text-[12.5px] text-text focus:border-accent"
                />
                <textarea
                  rows={4}
                  value={noteContent}
                  onChange={(e) => setNoteContent(e.target.value)}
                  placeholder="输入你的交易规则、宏观备忘或踩坑复盘（支持 Markdown 标题分段）…"
                  className="w-full rounded-lg border border-border bg-card p-2.5 text-[12.5px] text-text focus:border-accent"
                />
                <div className="flex justify-end gap-2">
                  <VoltButton size="sm" variant="secondary" onClick={() => setShowNoteForm(false)}>
                    取消
                  </VoltButton>
                  <VoltButton
                    size="sm"
                    variant="primary"
                    disabled={!noteTitle.trim() || noteContent.trim().length < 5 || createNote.isPending}
                    onClick={() =>
                      createNote.mutate(
                        { title: noteTitle.trim(), content: noteContent.trim(), category: noteCategory },
                        {
                          onSuccess: () => {
                            notify("笔记已入库", "已切分索引并可供多智体辩论实时检索", "bull");
                            setNoteTitle("");
                            setNoteContent("");
                            setShowNoteForm(false);
                          },
                          onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
                        }
                      )
                    }
                  >
                    {createNote.isPending ? "入库中…" : "保存并建立索引"}
                  </VoltButton>
                </div>
              </div>
            )}

            <div className="flex gap-2">
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") runSearch();
                }}
                placeholder="BM25 中英混合检索研究笔记、财报摘要…"
                className="flex-1 rounded-xl border border-border bg-surface px-3.5 py-2 text-[12.5px] text-text focus:border-accent"
              />
              <VoltButton size="sm" disabled={!query.trim() || search.isPending} onClick={runSearch}>
                <Search className="size-3.5" /> 检索
              </VoltButton>
            </div>

            {hits.length > 0 && (
              <div className="space-y-2 rounded-xl border border-accent/25 bg-accent-soft/40 p-3">
                <div className="font-mono text-[11px] font-semibold text-accent-text">BM25 检索命中 ({hits.length})</div>
                {hits.map((h, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => {
                      if (h.doc_id) setSelectedDocId(Number(h.doc_id));
                    }}
                    className="block w-full rounded-lg border border-border bg-card p-2.5 text-left text-xs text-text-2 transition hover:border-accent/45"
                  >
                    <div className="flex justify-between font-mono text-[11px] text-text-3">
                      <span className="truncate font-semibold text-text">{String(h.filename ?? "doc")}</span>
                      <span className="shrink-0 text-bull">BM25 {String(h.relevance ?? "—")}</span>
                    </div>
                    <p className="mt-1 line-clamp-2 whitespace-pre-line">{String(h.content ?? "")}</p>
                  </button>
                ))}
              </div>
            )}

            {isLoading ? (
              <div className="py-8 text-center text-xs text-text-3">加载知识库…</div>
            ) : (docs ?? []).length === 0 ? (
              <EmptyState
                compact
                icon={<BookOpen />}
                title="知识库为空"
                description="上传 PDF / Markdown 研报、新建私有交易纪律，或一键同步历史投研复盘。"
              />
            ) : (
              <div className="max-h-[480px] divide-y divide-border overflow-y-auto rounded-xl border border-border bg-surface">
                {docs!.map((d) => {
                  const selected = String(selectedDocId) === String(d.id);
                  return (
                    <div
                      key={String(d.id)}
                      onClick={() => setSelectedDocId(d.id)}
                      className={cn(
                        "flex cursor-pointer items-start justify-between gap-3 px-4 py-3 text-xs transition",
                        selected ? "bg-accent-soft/35" : "hover:bg-card/60"
                      )}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className={cn("truncate font-medium", selected ? "text-accent-text" : "text-text")}>
                            {d.filename}
                          </span>
                          <span className="shrink-0 rounded-full border border-border bg-card px-2 py-0.5 font-mono text-[10px] text-text-3">
                            {d.chunks ?? d.chunks_count ?? d.concepts ?? 0} 段
                          </span>
                        </div>
                        {d.preview && <p className="mt-1 line-clamp-1 text-[11px] text-text-3">{d.preview}</p>}
                      </div>
                      <button
                        type="button"
                        title="删除文档"
                        disabled={deleteDoc.isPending}
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteDoc.mutate(d.id, {
                            onSuccess: () => notify("已删除", `${d.filename} 已移出知识库`, "bull"),
                            onError: (err) => notify("删除失败", err instanceof Error ? err.message : "请重试", "bear"),
                          });
                        }}
                        className="shrink-0 rounded-lg p-1 text-text-3 transition hover:bg-bear-soft hover:text-bear"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </VoltCard>

          {/* Right 7 Cols: Live Full Document Preview, Chunk Inspector & Related Documents */}
          <VoltCard className="flex flex-col space-y-4 p-5 lg:col-span-7">
            {!selectedDocId ? (
              <div className="flex flex-1 flex-col items-center justify-center py-20 text-center text-[13px] text-text-3">
                <Eye className="mb-2 size-6 opacity-60" />
                <span>点击左侧任意文档，在此预览全文、切片关键词与关联文档</span>
              </div>
            ) : detailLoading ? (
              <div className="py-20 text-center text-xs text-text-3">正在加载文档全文与关联关系…</div>
            ) : docDetail ? (
              <>
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border pb-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="truncate font-display text-[16px] font-bold text-text">{docDetail.filename}</h3>
                      {docDetail.is_research_report && (
                        <span className="shrink-0 rounded-full border border-accent/40 bg-accent-soft px-2 py-0.5 font-mono text-[10px] font-semibold text-accent-text">
                          研报归档 · HTML / MD
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-text-3">
                      <span>{docDetail.chunk_count} 个语义切片</span>
                      {docDetail.source_run_id != null && (
                        <button
                          type="button"
                          onClick={() => navigate(`/research?runId=${docDetail.source_run_id}`)}
                          className="inline-flex items-center gap-0.5 text-accent-text hover:underline"
                        >
                          打开原研报 #{docDetail.source_run_id}
                          <ArrowUpRight className="size-3" />
                        </button>
                      )}
                      {docDetail.symbols.map((sym) => (
                        <span
                          key={sym}
                          className="rounded border border-bull/35 bg-bull-soft/20 px-1.5 py-0.5 text-[10.5px] font-semibold text-bull"
                        >
                          {sym}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 text-[11.5px]">
                      <button
                        type="button"
                        onClick={() => setPreviewMode("html")}
                        className={cn(
                          "inline-flex items-center gap-1 rounded-md px-2.5 py-1 transition",
                          previewMode === "html" ? "bg-card font-semibold text-text" : "text-text-3 hover:text-text"
                        )}
                      >
                        <FileCode2 className="size-3" />
                        HTML 研报预览
                      </button>
                      <button
                        type="button"
                        onClick={() => setPreviewMode("markdown")}
                        className={cn(
                          "inline-flex items-center gap-1 rounded-md px-2.5 py-1 transition",
                          previewMode === "markdown" ? "bg-card font-semibold text-text" : "text-text-3 hover:text-text"
                        )}
                      >
                        <FileText className="size-3" />
                        Markdown
                      </button>
                      <button
                        type="button"
                        onClick={() => setPreviewMode("chunks")}
                        className={cn(
                          "rounded-md px-2.5 py-1 transition",
                          previewMode === "chunks" ? "bg-card font-semibold text-text" : "text-text-3 hover:text-text"
                        )}
                      >
                        切片 ({docDetail.chunks.length})
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleDownloadDoc("html")}
                      className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 font-mono text-[11px] text-text-2 transition hover:border-accent/45 hover:text-accent-text"
                      title="下载同页样式独立 HTML 文件"
                    >
                      <Download className="size-3" />
                      .html
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDownloadDoc("md")}
                      className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 font-mono text-[11px] text-text-2 transition hover:border-accent/45 hover:text-accent-text"
                      title="下载 Markdown 文件"
                    >
                      <Download className="size-3" />
                      .md
                    </button>
                  </div>
                </div>

                {docDetail.top_keywords.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-text-3">核心主题词：</span>
                    {docDetail.top_keywords.slice(0, 10).map((kw) => (
                      <span
                        key={kw}
                        className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] text-text-2"
                      >
                        #{kw}
                      </span>
                    ))}
                  </div>
                )}

                {previewMode === "html" ? (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-[11px] text-text-3">
                      <span>与深度投研页面样式一致的 HTML 预览视图</span>
                      {docDetail.html_content && (
                        <button
                          type="button"
                          onClick={handleOpenHtmlNewTab}
                          className="inline-flex items-center gap-1 font-medium text-accent-text hover:underline"
                        >
                          <ExternalLink className="size-3" />
                          新标签全屏预览
                        </button>
                      )}
                    </div>
                    <iframe
                      title={`HTML 预览 - ${docDetail.filename}`}
                      srcDoc={docDetail.html_content || "<p>暂无 HTML 预览内容</p>"}
                      sandbox="allow-same-origin"
                      className="h-[520px] w-full rounded-xl border border-border bg-bg"
                    />
                  </div>
                ) : previewMode === "markdown" ? (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-[11px] text-text-3">
                      <span>完整 Markdown 源码（支持直接复制到 Notion / Obsidian）</span>
                      <button
                        type="button"
                        onClick={() => void handleCopyMarkdown()}
                        className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2 py-0.5 text-[11px] text-text-2 hover:border-accent/45 hover:text-accent-text"
                      >
                        {copiedMd ? <Check className="size-3 text-bull" /> : <Copy className="size-3" />}
                        {copiedMd ? "已复制" : "复制 Markdown"}
                      </button>
                    </div>
                    <pre className="max-h-[520px] overflow-y-auto rounded-xl border border-border bg-surface/50 p-4 font-mono text-[12.5px] leading-[1.75] whitespace-pre-wrap text-text-2">
                      {docDetail.markdown_content || docDetail.full_text || "（文档内容为空）"}
                    </pre>
                  </div>
                ) : (
                  <div className="max-h-[380px] space-y-2.5 overflow-y-auto pr-1">
                    {docDetail.chunks.map((ch) => (
                      <div key={ch.id} className="rounded-xl border border-border bg-surface/50 p-3 text-xs">
                        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1 font-mono text-[10.5px] text-text-3">
                          <span className="font-semibold text-accent-text">切片 #{ch.chunk_index + 1}</span>
                          <div className="flex flex-wrap gap-1">
                            {ch.keywords.slice(0, 5).map((kw) => (
                              <span key={kw} className="rounded bg-card px-1.5 py-0.5 text-[10px] text-text-2">
                                {kw}
                              </span>
                            ))}
                          </div>
                        </div>
                        <p className="whitespace-pre-wrap leading-[1.65] text-text-2">{ch.content}</p>
                      </div>
                    ))}
                  </div>
                )}

                {docDetail.related_documents.length > 0 && (
                  <div className="space-y-2 border-t border-border pt-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[11.5px] font-semibold text-text-2">
                        关联文档（按共享标的与主题自动关联）
                      </span>
                      <button
                        type="button"
                        onClick={() => setRagView("graph")}
                        className="font-mono text-[11px] text-accent-text hover:underline"
                      >
                        在图谱中查看 →
                      </button>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {docDetail.related_documents.map((rel) => (
                        <button
                          key={rel.id}
                          type="button"
                          onClick={() => setSelectedDocId(rel.id)}
                          className="rounded-lg border border-border bg-surface/70 px-2.5 py-1.5 text-left text-[11.5px] transition hover:border-accent/45"
                        >
                          <div className="font-medium text-text">{rel.filename}</div>
                          <div className="mt-0.5 font-mono text-[10px] text-text-3">
                            {[...rel.shared_symbols, ...rel.shared_keywords].slice(0, 3).join(" · ")}
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </>
            ) : null}
          </VoltCard>
        </div>
      )}
    </div>
  );
}
