import { useState } from "react";
import { BarChart3, Sparkles, TrendingUp, Wand2 } from "lucide-react";
import CountUp from "@/components/CountUp";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { FadeIn } from "@/components/effects/FadeIn";
import {
  useCreateDailyReview,
  useGenerateCandidateFromReport,
  useGrowthReports,
  useShapFeatures,
  useSignalValidity,
} from "@/lib/hooks";
import { useToast } from "@/lib/toast";
import { formatSignedCurrency, formatSignedPct, numOrNull, signedTone } from "@/lib/format";
import { cn } from "@/lib/utils";

const fmt2 = (v: number) =>
  v.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const NO_TRADES_HINT = "复盘区间内没有已平仓交易";
const LEGACY_UNIT_HINT = "该报告生成于百分比口径统一之前，百分比与盈亏比口径不可比；重新生成复盘即可获得可信数值";

export default function GrowthReviewPage() {
  const { notify } = useToast();
  const { data: reports } = useGrowthReports();
  const { data: shap } = useShapFeatures();
  const { data: validity } = useSignalValidity();
  const createReview = useCreateDailyReview();
  const generateCand = useGenerateCandidateFromReport();
  const [msg, setMsg] = useState("");

  const handleGenerate = () => {
    setMsg("");
    createReview.mutate(7, {
      onSuccess: () => {
        setMsg("每日复盘已生成");
        notify("成长复盘已生成", "近 7 日交易归因分析已写入列表", "bull");
      },
      onError: (e) => {
        const m = e instanceof Error ? e.message : "生成失败";
        setMsg(m);
        notify("生成失败", m, "bear");
      },
    });
  };

  const shapState = typeof shap?.state === "string" ? shap.state : null;
  const shapList = Array.isArray(shap?.features) ? (shap.features as Array<Record<string, unknown>>) : [];

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <FadeIn index={0}>
        <PageHeader
          eyebrow="GROWTH REVIEW"
          title="成长复盘"
          subtitle="每日复盘与运行复盘报告 · SHAP 归因与信号有效性追踪"
          trailing={
            <VoltButton size="sm" variant="primary" onClick={handleGenerate} disabled={createReview.isPending}>
              <Sparkles className="size-3.5" />
              {createReview.isPending ? "生成中…" : "生成每日复盘"}
            </VoltButton>
          }
        />
      </FadeIn>

      {msg && (
        <FadeIn index={1}>
          <div className="rounded-xl bg-accent-soft px-3.5 py-2 text-[12px] font-medium text-accent-text">{msg}</div>
        </FadeIn>
      )}

      <FadeIn index={2}>
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
          <VoltCard className="p-5">
            <div className="mb-3 flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <BarChart3 className="size-4 text-accent-text" />
              SHAP 特征贡献归因
            </div>
            {shapList.length === 0 ? (
              <div className="text-xs text-text-3">
                {shapState === "data_source_unavailable"
                  ? "SHAP 归因服务当前不可用，特征贡献权重暂无数据。"
                  : "积累交易并运行归因后，特征贡献权重将显示在这里。"}
              </div>
            ) : (
              <div className="space-y-2">
                {shapList.slice(0, 5).map((f, i) => {
                  const weight = numOrNull(f.importance ?? f.value);
                  return (
                    <div key={i} className="flex items-center justify-between font-mono text-xs">
                      <span className="text-text-2">{String(f.feature ?? f.name ?? `feature_${i}`)}</span>
                      <span className="text-accent-text">{weight == null ? "—" : weight.toFixed(3)}</span>
                    </div>
                  );
                })}
              </div>
            )}
          </VoltCard>

          <VoltCard className="p-5">
            <div className="mb-3 flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <TrendingUp className="size-4 text-bull" />
              信号来源有效性统计
            </div>
            <div className="grid grid-cols-3 gap-3 text-xs">
              {(() => {
                const v = validity as
                  | {
                      sources?: Array<{ name?: string; accuracy?: number; total?: number }>;
                      state?: string;
                    }
                  | undefined;
                // `data_source_unavailable` means the query failed, so the counts are
                // unknown rather than zero.
                const unavailable = v?.state === "data_source_unavailable";
                const sources = Array.isArray(v?.sources) ? v.sources : [];
                const scored = sources.filter(
                  (s) =>
                    typeof s.accuracy === "number" &&
                    Number.isFinite(s.accuracy) &&
                    Number(s.total ?? 0) > 0,
                );
                const totalSample = scored.reduce((acc, s) => acc + Number(s.total ?? 0), 0);
                const weightedHits = scored.reduce(
                  (acc, s) => acc + Number(s.accuracy) * Number(s.total ?? 0),
                  0,
                );
                const avgAcc = totalSample > 0 ? weightedHits / totalSample : null;
                const unknownHint = unavailable
                  ? "信号有效性数据源不可用"
                  : "还没有已判定结果的信号，命中率无定义";
                return (
                  <>
                    <div>
                      <div className="font-mono text-[11px] text-text-3">总样本</div>
                      <div
                        className={cn(
                          "tnum mt-1 font-display text-[18px] font-bold",
                          unavailable ? "text-text-3" : "text-text",
                        )}
                        title={unavailable ? unknownHint : undefined}
                      >
                        {unavailable ? "—" : totalSample}
                      </div>
                    </div>
                    <div>
                      <div className="font-mono text-[11px] text-text-3">综合命中率</div>
                      <div
                        className={cn(
                          "tnum mt-1 font-display text-[18px] font-bold",
                          avgAcc == null ? "text-text-3" : "text-bull",
                        )}
                        title={avgAcc == null ? unknownHint : undefined}
                      >
                        {avgAcc == null ? "—" : `${(avgAcc * 100).toFixed(1)}%`}
                      </div>
                    </div>
                    <div>
                      <div className="font-mono text-[11px] text-text-3">信号源数</div>
                      <div
                        className={cn(
                          "tnum mt-1 font-display text-[18px] font-bold",
                          unavailable ? "text-text-3" : "text-accent-text",
                        )}
                        title={unavailable ? unknownHint : undefined}
                      >
                        {unavailable ? "—" : sources.length}
                      </div>
                    </div>
                  </>
                );
              })()}
            </div>
          </VoltCard>
        </div>
      </FadeIn>

      <FadeIn index={3}>
        {(reports ?? []).length === 0 ? (
          <VoltCard className="flex flex-col items-center gap-3 py-16">
            <TrendingUp className="size-8 text-accent-text" />
            <div className="text-[15px] font-semibold text-text">暂无复盘报告</div>
            <div className="text-[13px] text-text-2">完成交易运行后，复盘引擎会在这里生成报告。也可以手动生成一份近 7 日的复盘。</div>
            <VoltButton size="sm" variant="primary" onClick={handleGenerate} disabled={createReview.isPending}>
              <Sparkles className="size-3.5" />
              {createReview.isPending ? "生成中…" : "生成每日复盘"}
            </VoltButton>
          </VoltCard>
        ) : (
          <div className="space-y-3.5">
            {reports!.map((r, idx) => {
              const m = r.metrics;
              // A report that never recorded its trade count must not read as "no trades".
              const tradesKnown = m.total_trades != null;
              const hasTrades = m.total_trades != null && m.total_trades > 0;
              const noTradesHint = tradesKnown && !hasTrades ? NO_TRADES_HINT : undefined;
              const legacyUnit = m.pct_unit !== "percentage_points";
              const pnl = m.total_pnl ?? 0;
              const pnlTone = signedTone(pnl);
              // The ledger keeps six decimals, so a total below the displayed precision must print
              // its measured magnitude instead of animating into a signed zero.
              const pnlAnimates = Math.abs(pnl) >= 0.005;
              return (
                <VoltCard
                  key={r.id}
                  className={cn(
                    "p-5",
                    idx === 0 && hasTrades && pnlTone === "bull" && "border-bull/35",
                    idx === 0 && hasTrades && pnlTone === "bear" && "border-bear/35",
                  )}
                >
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="rounded-full bg-accent-soft px-2.5 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                      {r.report_type}
                    </span>
                    {legacyUnit && (
                      <span
                        className="rounded-full border border-warn/35 bg-warn/10 px-2.5 py-0.5 font-mono text-[11px] text-warn"
                        title={LEGACY_UNIT_HINT}
                      >
                        旧口径报告
                      </span>
                    )}
                    <span className="font-mono text-[11px] text-text-3">
                      {r.period_start ? new Date(r.period_start).toLocaleDateString("zh-CN") : "—"}
                      {" → "}
                      {r.period_end ? new Date(r.period_end).toLocaleDateString("zh-CN") : "—"}
                    </span>
                    {m.total_pnl == null ? (
                      <span
                        className="tnum ml-auto font-display text-[20px] font-bold text-text-3"
                        title="报告未记录总盈亏"
                      >
                        —
                      </span>
                    ) : (
                      <span
                        className={cn(
                          "tnum ml-auto font-display text-[20px] font-bold",
                          !hasTrades
                            ? "text-text-3"
                            : pnlTone === "bull"
                              ? "text-bull"
                              : pnlTone === "bear"
                                ? "text-bear"
                                : "text-text-2",
                        )}
                        title={noTradesHint}
                      >
                        {pnlAnimates ? (
                          <>
                            {pnlTone === "bull" ? "+" : ""}
                            <CountUp to={pnl} from={0} decimals={2} />
                          </>
                        ) : (
                          formatSignedCurrency(pnl)
                        )}
                      </span>
                    )}
                    <VoltButton
                      size="sm"
                      variant="secondary"
                      icon={<Wand2 />}
                      disabled={generateCand.isPending || legacyUnit}
                      title={legacyUnit ? LEGACY_UNIT_HINT : undefined}
                      onClick={() =>
                        generateCand.mutate(r.id, {
                          onSuccess: () => notify("优化候选已生成", "请前往「策略优化」查看候选 DSL", "bull"),
                          onError: (e) => notify("生成候选失败", e instanceof Error ? e.message : "请确认报告状态", "bear"),
                        })
                      }
                    >
                      生成优化候选
                    </VoltButton>
                  </div>
                  <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-6">
                    {[
                      { k: "总交易", v: tradesKnown ? `${m.total_trades}` : "—", hint: undefined },
                      {
                        k: "胜率",
                        v: hasTrades && m.win_rate != null ? `${fmt2(m.win_rate * 100)}%` : "—",
                        hint: noTradesHint,
                      },
                      {
                        k: "盈亏比",
                        v: legacyUnit || m.profit_factor == null ? "—" : fmt2(m.profit_factor),
                        hint: legacyUnit
                          ? LEGACY_UNIT_HINT
                          : m.profit_factor == null
                            ? "区间内没有亏损交易，盈亏比无定义"
                            : undefined,
                      },
                      {
                        k: "胜负笔数",
                        v: m.win_count != null && m.loss_count != null ? `${m.win_count} / ${m.loss_count}` : "—",
                        hint: undefined,
                      },
                      {
                        k: "最佳单笔",
                        v: !legacyUnit && hasTrades && m.best_trade_pct != null ? formatSignedPct(m.best_trade_pct) : "—",
                        hint: legacyUnit ? LEGACY_UNIT_HINT : noTradesHint,
                      },
                      {
                        k: "最差单笔",
                        v: !legacyUnit && hasTrades && m.worst_trade_pct != null ? formatSignedPct(m.worst_trade_pct) : "—",
                        hint: legacyUnit ? LEGACY_UNIT_HINT : noTradesHint,
                      },
                    ].map((it) => (
                      <div key={it.k}>
                        <div className="font-mono text-[11px] uppercase tracking-[0.06em] text-text-3">{it.k}</div>
                        <div
                          className={cn(
                            "tnum mt-0.5 font-display text-[16px] font-bold",
                            it.v === "—" ? "text-text-3" : "text-text",
                          )}
                          title={it.hint}
                        >
                          {it.v}
                        </div>
                      </div>
                    ))}
                  </div>
                </VoltCard>
              );
            })}
          </div>
        )}
      </FadeIn>
    </div>
  );
}
