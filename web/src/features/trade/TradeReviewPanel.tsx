import { lazy, Suspense, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BookOpenCheck,
  Camera,
  Grid3x3,
  Sparkles,
} from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { EmptyState } from "@/components/shell/EmptyState";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useActiveContext } from "@/lib/activeContext";
import { formatPrice } from "@/lib/format";
import { useToast } from "@/lib/toast";
import {
  useCaptureEquitySnapshot,
  useJournalOverview,
  useUpsertJournalEntry,
  type JournalOverviewResponse,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";

const FailureClusteringPage = lazy(() =>
  import("@/features/growth").then((m) => ({ default: m.FailureClusteringPage }))
);

const SETUP_TAGS = ["趋势突破", "均值回归", "AI多智体催化", "因子截面轮动", "反操纵反手", "支撑位低吸"];
const MISTAKE_TAGS = ["追高入场", "逆势扛单", "提前止盈", "未按计划止损", "过度杠杆", "相关性重仓"];

export interface ReviewableTradeInput {
  trade_ref: string;
  account_mode: string;
  symbol: string;
  side: string;
  entry_price: number;
  exit_price?: number | null;
  pnl_usd: number;
  pnl_pct: number;
  r_multiple?: number | null;
  mfe_pct?: number | null;
  mae_pct?: number | null;
  setup_tag?: string | null;
  mistake_tags?: string[];
  notes?: string;
}

/**
 * Reusable Trade Review & Tagging Modal (used in both Execution History and Review Workbench).
 */
export function TradeReviewModal({
  trade,
  onClose,
}: {
  trade: ReviewableTradeInput;
  onClose: () => void;
}) {
  const { notify } = useToast();
  const upsertEntry = useUpsertJournalEntry();

  const [setupTag, setSetupTag] = useState(trade.setup_tag ?? "");
  const [mistakeTags, setMistakeTags] = useState<string[]>(trade.mistake_tags ?? []);
  const [mfePct, setMfePct] = useState(trade.mfe_pct != null ? String(trade.mfe_pct) : "");
  const [maePct, setMaePct] = useState(trade.mae_pct != null ? String(trade.mae_pct) : "");
  const [notes, setNotes] = useState(trade.notes ?? "");

  const saveReview = () => {
    upsertEntry.mutate(
      {
        trade_ref: trade.trade_ref,
        account_mode: (trade.account_mode as "paper" | "broker_demo" | "live") || "paper",
        symbol: trade.symbol,
        side: trade.side,
        entry_price: trade.entry_price,
        exit_price: trade.exit_price ?? undefined,
        pnl_usd: trade.pnl_usd,
        pnl_pct: trade.pnl_pct,
        r_multiple: trade.r_multiple ?? undefined,
        mfe_pct: mfePct !== "" ? Number(mfePct) : undefined,
        mae_pct: maePct !== "" ? Number(maePct) : undefined,
        setup_tag: setupTag || undefined,
        mistake_tags: mistakeTags,
        notes,
      },
      {
        onSuccess: () => {
          onClose();
          notify("复盘记录已保存", `${trade.symbol} 形态标签与复盘笔记已写入账本`, "bull");
        },
        onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  return (
    <ObsidianModal
      open
      onClose={onClose}
      maxWidth="max-w-[540px]"
      eyebrow="TRADE REVIEW · 交易复盘批注"
      title={`复盘批注 · ${trade.symbol}`}
      subtitle={`盈亏 ${trade.pnl_usd >= 0 ? "+" : ""}$${trade.pnl_usd.toFixed(2)} (${trade.pnl_pct >= 0 ? "+" : ""}${trade.pnl_pct.toFixed(2)}%)`}
      footer={
        <>
          <VoltButton variant="secondary" onClick={onClose}>
            取消
          </VoltButton>
          <VoltButton variant="primary" loading={upsertEntry.isPending} onClick={saveReview}>
            保存复盘记录
          </VoltButton>
        </>
      }
    >
      <div className="space-y-4 text-[12.5px]">
        <div>
          <div className="mb-1.5 font-mono text-[11px] text-text-3">交易形态标签 (Setup)</div>
          <div className="flex flex-wrap gap-1.5">
            {SETUP_TAGS.map((tag) => (
              <button
                key={tag}
                type="button"
                onClick={() => setSetupTag(setupTag === tag ? "" : tag)}
                className={cn(
                  "rounded-lg border px-2.5 py-1 text-[11.5px] transition",
                  setupTag === tag
                    ? "border-accent bg-accent-soft font-semibold text-accent-text"
                    : "border-border bg-surface text-text-2 hover:text-text"
                )}
              >
                {tag}
              </button>
            ))}
          </div>
        </div>

        <div>
          <div className="mb-1.5 font-mono text-[11px] text-text-3">执行错因标签（可多选）</div>
          <div className="flex flex-wrap gap-1.5">
            {MISTAKE_TAGS.map((tag) => {
              const active = mistakeTags.includes(tag);
              return (
                <button
                  key={tag}
                  type="button"
                  onClick={() =>
                    setMistakeTags((prev) =>
                      prev.includes(tag) ? prev.filter((x) => x !== tag) : [...prev, tag]
                    )
                  }
                  className={cn(
                    "rounded-lg border px-2.5 py-1 text-[11.5px] transition",
                    active
                      ? "border-danger bg-danger-soft font-semibold text-danger"
                      : "border-border bg-surface text-text-2 hover:text-text"
                  )}
                >
                  {tag}
                </button>
              );
            })}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1 block font-mono text-[11px] text-text-3">最大浮盈 MFE (%)</label>
            <input
              type="number"
              step="0.1"
              value={mfePct}
              onChange={(e) => setMfePct(e.target.value)}
              placeholder="如 8.5"
              className="h-9 w-full rounded-xl border border-border bg-surface px-3 font-mono text-text"
            />
          </div>
          <div>
            <label className="mb-1 block font-mono text-[11px] text-text-3">最大浮亏 MAE (%)</label>
            <input
              type="number"
              step="0.1"
              value={maePct}
              onChange={(e) => setMaePct(e.target.value)}
              placeholder="如 -2.1"
              className="h-9 w-full rounded-xl border border-border bg-surface px-3 font-mono text-text"
            />
          </div>
        </div>

        <div>
          <label className="mb-1 block font-mono text-[11px] text-text-3">交易复盘笔记</label>
          <textarea
            rows={3}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="记录入场逻辑、情绪波动与下次改进纪律…"
            className="w-full rounded-xl border border-border bg-surface p-3 text-text focus:border-accent"
          />
        </div>
      </div>
    </ObsidianModal>
  );
}

/**
 * 30D Open-Position Correlation Risk Matrix (relocated into Risk Cockpit next to correlation_threshold rule).
 */
export function CorrelationMatrixCard() {
  const { data: overview } = useJournalOverview("all");
  const corr = overview?.correlation;

  return (
    <VoltCard className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <div>
          <div className="font-display text-[13.5px] font-bold text-text">持仓相关性风控矩阵 (30D)</div>
          <div className="text-[11.5px] text-text-3">
            实时监测在跑持仓的收益相关性，识别隐性同向重仓（警戒阈值 |ρ| ≥ {(corr?.threshold ?? 0.75).toFixed(2)}）
          </div>
        </div>
        <Activity className="size-4 shrink-0 text-accent-text" />
      </div>

      {corr && corr.high_correlation_pairs.length > 0 && (
        <div className="mb-3 flex items-start gap-2 rounded-xl border border-warn/40 bg-warn/10 px-3 py-2 text-[12px] text-warn">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div>
            发现 {corr.high_correlation_pairs.length} 组高相关持仓：
            {corr.high_correlation_pairs
              .slice(0, 3)
              .map((p) => `${p.a}×${p.b} (${p.correlation.toFixed(2)})`)
              .join("、")}
          </div>
        </div>
      )}

      {!corr || corr.symbols.length < 2 ? (
        <div className="rounded-xl border border-dashed border-border p-5 text-center text-[12px] text-text-3">
          当前在跑持仓少于 2 只，无需计算相关性矩阵；开仓多只标的时将自动生成 30D 相关性热图。
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse font-mono text-[11px]">
            <thead>
              <tr>
                <th className="p-1.5 text-left text-text-3">标的</th>
                {corr.symbols.map((s) => (
                  <th key={s} className="p-1.5 text-center text-text-3">
                    {s.replace("/USDT", "")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {corr.symbols.map((sa, i) => (
                <tr key={sa}>
                  <td className="p-1.5 font-semibold text-text">{sa.replace("/USDT", "")}</td>
                  {corr.matrix[i]?.map((val, j) => {
                    const high = i !== j && Math.abs(val) >= corr.threshold;
                    return (
                      <td
                        key={`${i}-${j}`}
                        className={cn(
                          "tnum border border-border/40 p-1.5 text-center",
                          i === j
                            ? "bg-surface text-text-3"
                            : high
                            ? "bg-danger-soft font-bold text-danger"
                            : val > 0.4
                            ? "bg-warn/12 text-warn"
                            : "bg-card text-text-2"
                        )}
                      >
                        {val.toFixed(2)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </VoltCard>
  );
}

function EquitySvgChart({
  points,
}: {
  points: Array<{ date: string; total_equity_usd: number }>;
}) {
  if (points.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-border text-[12px] text-text-3">
        暂无每日净值快照，点击右上角「立即快照净值」记录今日账户净值
      </div>
    );
  }
  const vals = points.map((p) => p.total_equity_usd);
  const minV = Math.min(...vals);
  const maxV = Math.max(...vals);
  const span = Math.max(1, maxV - minV);
  const W = 640;
  const H = 160;
  const pad = 16;
  const coords = points.map((p, i) => {
    const x =
      points.length === 1
        ? W / 2
        : pad + (i / (points.length - 1)) * (W - pad * 2);
    const y = H - pad - ((p.total_equity_usd - minV) / span) * (H - pad * 2);
    return { x, y, ...p };
  });
  const pathD = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const areaD = `${pathD} L${coords[coords.length - 1].x.toFixed(1)},${H - pad} L${coords[0].x.toFixed(1)},${H - pad} Z`;

  return (
    <div className="w-full overflow-hidden rounded-xl border border-border bg-surface/50 p-3">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-40 w-full">
        <defs>
          <linearGradient id="v3EqGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.32" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.02" />
          </linearGradient>
        </defs>
        <path d={areaD} fill="url(#v3EqGrad)" />
        <path d={pathD} fill="none" stroke="var(--accent)" strokeWidth="2.2" strokeLinecap="round" />
        {coords.map((c) => (
          <circle key={c.date} cx={c.x} cy={c.y} r="3" fill="var(--accent)" />
        ))}
      </svg>
      <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-text-3">
        <span>{points[0]?.date}</span>
        <span>
          区间 ${minV.toLocaleString(undefined, { maximumFractionDigits: 0 })} – $
          {maxV.toLocaleString(undefined, { maximumFractionDigits: 0 })}
        </span>
        <span>{points[points.length - 1]?.date}</span>
      </div>
    </div>
  );
}

/**
 * Tab 2 of Trade Center (/trade?tab=review):
 * Pure Post-Trade Performance & Review Workbench (Equity Curve, Calendar PnL, Source Expectancy, Tagged Trade Journal, Failure Clustering).
 */
export function TradeReviewPanel({
  subSection,
  onChangeSubSection,
}: {
  subSection: "journal" | "failures";
  onChangeSubSection: (next: "journal" | "failures") => void;
}) {
  const { accountMode } = useActiveContext();
  const { notify } = useToast();
  const [modeFilter, setModeFilter] = useState<"all" | "paper" | "broker_demo" | "live">(() =>
    accountMode === "paper" ? "paper" : "all"
  );

  useEffect(() => {
    setModeFilter(accountMode === "paper" ? "paper" : accountMode === "live" ? "live" : "all");
  }, [accountMode]);

  const { data: overview, isLoading } = useJournalOverview(modeFilter);
  const captureSnap = useCaptureEquitySnapshot();
  const [editingTrade, setEditingTrade] = useState<JournalOverviewResponse["trades"][number] | null>(null);

  const sum = overview?.summary;

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      {/* Sub-navigation Ribbon: Net Value & Journal | Failure Clustering + Account Filter + Snapshot */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-card px-4 py-3 shadow-card">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <BookOpenCheck className="size-4 text-accent-text" />
            <span className="text-[13px] font-semibold text-text">绩效与复盘</span>
          </div>
          <span className="hidden h-4 w-px bg-border sm:block" aria-hidden="true" />
          <SpringPillTabs
            size="sm"
            value={subSection}
            onChange={(id) => onChangeSubSection(id as "journal" | "failures")}
            items={[
              { id: "journal", label: "净值与复盘日志", icon: BookOpenCheck },
              { id: "failures", label: "亏损聚类诊断", icon: Grid3x3 },
            ]}
          />
        </div>

        {subSection === "journal" && (
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-0.5 rounded-lg border border-border bg-surface p-0.5 font-mono text-[11px]">
              {(
                [
                  { id: "all", label: "全部域" },
                  { id: "paper", label: "模拟账本" },
                  { id: "live", label: "实盘" },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setModeFilter(m.id)}
                  className={cn(
                    "rounded px-2.5 py-1 transition",
                    modeFilter === m.id ? "bg-card font-bold text-text shadow-sm" : "text-text-3 hover:text-text"
                  )}
                >
                  {m.label}
                </button>
              ))}
            </div>

            <VoltButton
              size="sm"
              variant="secondary"
              loading={captureSnap.isPending}
              onClick={() =>
                captureSnap.mutate(undefined, {
                  onSuccess: () => notify("今日净值快照已记录", "已汇总直连券商与模拟账本 USD 权益", "bull"),
                  onError: (e) => notify("快照失败", e instanceof Error ? e.message : "请重试", "bear"),
                })
              }
            >
              <Camera className="size-3.5" /> 立即快照净值
            </VoltButton>
          </div>
        )}
      </div>

      {subSection === "failures" ? (
        <Suspense
          fallback={
            <div className="py-16 text-center text-[12.5px] text-text-3">加载亏损聚类诊断…</div>
          }
        >
          <FailureClusteringPage />
        </Suspense>
      ) : (
        <>
          {/* Compact Post-Trade Summary Line + Equity Curve & Calendar Heatmap */}
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            <VoltCard className="p-5 xl:col-span-7">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-display text-[14px] font-bold text-text">多市场统一净值曲线 (USD)</div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-2.5 font-mono text-[11px] text-text-3">
                    <span>
                      统一净值{" "}
                      <strong className="tnum text-text">
                        ${(sum?.total_equity_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                      </strong>
                    </span>
                    <span>·</span>
                    <span>
                      当日{" "}
                      <strong className={cn("tnum", (sum?.daily_pnl_usd ?? 0) >= 0 ? "text-bull" : "text-bear")}>
                        {(sum?.daily_pnl_usd ?? 0) >= 0 ? "+" : ""}$
                        {(sum?.daily_pnl_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                      </strong>
                    </span>
                    <span>·</span>
                    <span>
                      回撤 <strong className="tnum text-bear">{(sum?.drawdown_pct ?? 0).toFixed(2)}%</strong>
                    </span>
                  </div>
                </div>
                {sum?.breakdown && (
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(sum.breakdown).map(([k, v]) => (
                      <span
                        key={k}
                        className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] text-text-2"
                      >
                        {k.toUpperCase()}: ${Number(v).toLocaleString()}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <EquitySvgChart points={overview?.equity_curve ?? []} />
            </VoltCard>

            <VoltCard className="p-5 xl:col-span-5">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <div className="font-display text-[14px] font-bold text-text">日历盈亏热力图</div>
                  <div className="text-[11.5px] text-text-3">按结算日聚合净盈亏，快速定位连亏与爆发日</div>
                </div>
                <div className="tnum font-mono text-[11.5px] text-text-2">
                  胜率 <strong className="text-accent-text">{(sum?.win_rate_pct ?? 0).toFixed(1)}%</strong> ({sum?.closed_trades ?? 0} 笔)
                </div>
              </div>
              {(overview?.calendar_pnl ?? []).length === 0 ? (
                <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-border text-[12px] text-text-3">
                  平仓交易结算后自动生成日历盈亏矩阵
                </div>
              ) : (
                <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
                  {(overview?.calendar_pnl ?? []).slice(-16).map((day) => {
                    const pos = day.pnl_usd >= 0;
                    return (
                      <div
                        key={day.date}
                        className={cn(
                          "rounded-xl border px-2.5 py-2 font-mono",
                          pos
                            ? "border-bull/35 bg-bull-soft/60 text-bull"
                            : "border-bear/35 bg-bear-soft/60 text-bear"
                        )}
                      >
                        <div className="text-[10px] opacity-80">{day.date.slice(5)}</div>
                        <div className="tnum mt-0.5 text-[12.5px] font-bold">
                          {pos ? "+" : ""}${day.pnl_usd.toFixed(0)}
                        </div>
                        <div className="text-[10px] opacity-75">
                          {day.wins}/{day.trades} 胜
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </VoltCard>
          </div>

          {/* Signal Source Expectancy Leaderboard */}
          <VoltCard className="p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="size-4 text-accent-text" />
                <div>
                  <div className="font-display text-[14px] font-bold text-text">信号源期望值榜 (Expectancy)</div>
                  <div className="text-[11.5px] text-text-3">
                    真实已结算胜率 × 均盈 − 败率 × 均亏，持续淘汰负期望信号源
                  </div>
                </div>
              </div>
              <Link
                to="/research?tab=signals"
                className="inline-flex items-center gap-1 font-mono text-[11.5px] text-accent-text hover:underline"
              >
                前往深度投研 · 信号池 <ArrowUpRight className="size-3.5" />
              </Link>
            </div>
            {(overview?.source_expectancy ?? []).length === 0 ? (
              <div className="rounded-xl border border-dashed border-border p-6 text-center text-[12px] text-text-3">
                暂无已结算信号战绩数据
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-mono text-[11.5px]">
                  <thead className="border-b border-border text-[10.5px] uppercase text-text-3">
                    <tr>
                      <th className="py-2 pr-2">来源</th>
                      <th className="px-2 py-2 text-right">笔数</th>
                      <th className="px-2 py-2 text-right">胜率</th>
                      <th className="px-2 py-2 text-right">均盈 / 均亏</th>
                      <th className="px-2 py-2 text-right">期望值/笔</th>
                      <th className="py-2 pl-2 text-right">累计盈亏</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {(overview?.source_expectancy ?? []).map((s) => (
                      <tr key={s.source}>
                        <td className="py-2 pr-2 font-sans font-semibold text-text">{s.source}</td>
                        <td className="tnum px-2 py-2 text-right text-text-2">{s.trades}</td>
                        <td className="tnum px-2 py-2 text-right text-text">{s.win_rate_pct.toFixed(1)}%</td>
                        <td className="tnum px-2 py-2 text-right text-text-3">
                          <span className="text-bull">+${s.avg_win_usd.toFixed(0)}</span> /{" "}
                          <span className="text-bear">-${Math.abs(s.avg_loss_usd).toFixed(0)}</span>
                        </td>
                        <td
                          className={cn(
                            "tnum px-2 py-2 text-right font-semibold",
                            s.expectancy_usd >= 0 ? "text-bull" : "text-bear"
                          )}
                        >
                          {s.expectancy_usd >= 0 ? "+" : ""}${s.expectancy_usd.toFixed(2)}
                        </td>
                        <td
                          className={cn(
                            "tnum py-2 pl-2 text-right font-bold",
                            s.total_pnl_usd >= 0 ? "text-bull" : "text-bear"
                          )}
                        >
                          {s.total_pnl_usd >= 0 ? "+" : ""}${s.total_pnl_usd.toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </VoltCard>

          {/* Tagged Post-Trade Review Journal */}
          <VoltCard className="overflow-hidden p-0">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3">
              <div className="font-display text-[14px] font-bold text-text">
                交易复盘日志 ({overview?.trades.length ?? 0})
              </div>
              <span className="font-mono text-[11px] text-text-3">
                已实现累计{" "}
                <strong className={cn("tnum", (sum?.total_realized_pnl_usd ?? 0) >= 0 ? "text-bull" : "text-bear")}>
                  {(sum?.total_realized_pnl_usd ?? 0) >= 0 ? "+" : ""}$
                  {(sum?.total_realized_pnl_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                </strong>
              </span>
            </div>
            {isLoading ? (
              <div className="p-8 text-center text-[12.5px] text-text-3">加载交易日志…</div>
            ) : (overview?.trades ?? []).length === 0 ? (
              <EmptyState
                compact
                icon={<BookOpenCheck />}
                title="暂无已平仓复盘记录"
                description="平仓任意模拟或实盘持仓后，记录将自动进入此处供标注策略形态、MFE/MAE 与错因。"
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[12px]">
                  <thead className="border-b border-border bg-surface/50 font-mono text-[10.5px] uppercase text-text-3">
                    <tr>
                      <th className="px-4 py-2.5">标的</th>
                      <th className="px-2 py-2.5">账户 / 方向</th>
                      <th className="px-2 py-2.5 text-right">进场 → 出场</th>
                      <th className="px-2 py-2.5 text-right">盈亏 / R倍数</th>
                      <th className="px-2 py-2.5">形态与错因标签</th>
                      <th className="px-4 py-2.5 text-right">复盘</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {(overview?.trades ?? []).map((t) => (
                      <tr key={t.trade_ref} className="hover:bg-surface/40">
                        <td className="px-4 py-2.5">
                          <div className="flex items-center gap-2 font-mono font-bold text-text">
                            <SymbolIcon symbol={t.symbol} size={18} />
                            <span>{t.symbol}</span>
                          </div>
                        </td>
                        <td className="px-2 py-2.5 font-mono text-[11px]">
                          <span className="rounded bg-surface px-1.5 py-0.5 text-text-3">{t.account_mode}</span>{" "}
                          <span className={t.side === "short" ? "text-bear" : "text-bull"}>
                            {t.side === "short" ? "做空" : "做多"}
                          </span>
                        </td>
                        <td className="tnum px-2 py-2.5 text-right font-mono text-[11.5px] text-text-2">
                          {formatPrice(t.entry_price, t.symbol)} →{" "}
                          {t.exit_price != null ? formatPrice(t.exit_price, t.symbol) : "—"}
                        </td>
                        <td className="tnum px-2 py-2.5 text-right font-mono">
                          <div className={cn("font-bold", t.pnl_usd >= 0 ? "text-bull" : "text-bear")}>
                            {t.pnl_usd >= 0 ? "+" : ""}${t.pnl_usd.toFixed(2)} ({t.pnl_pct >= 0 ? "+" : ""}
                            {t.pnl_pct.toFixed(2)}%)
                          </div>
                          {t.r_multiple != null && (
                            <div className="text-[10.5px] text-text-3">{t.r_multiple.toFixed(2)}R</div>
                          )}
                        </td>
                        <td className="px-2 py-2.5">
                          <div className="flex flex-wrap gap-1">
                            {t.setup_tag && (
                              <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[10.5px] font-semibold text-accent-text">
                                {t.setup_tag}
                              </span>
                            )}
                            {(t.mistake_tags ?? []).map((mt) => (
                              <span
                                key={mt}
                                className="rounded bg-danger-soft px-1.5 py-0.5 text-[10.5px] font-medium text-danger"
                              >
                                {mt}
                              </span>
                            ))}
                            {!t.setup_tag && (t.mistake_tags ?? []).length === 0 && (
                              <span className="text-[11px] text-text-3">未标注</span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <VoltButton size="sm" variant="secondary" onClick={() => setEditingTrade(t)}>
                            复盘批注
                          </VoltButton>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </VoltCard>
        </>
      )}

      {editingTrade && (
        <TradeReviewModal trade={editingTrade} onClose={() => setEditingTrade(null)} />
      )}
    </div>
  );
}
