import { lazy, Suspense, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  BellRing,
  BookOpenCheck,
  Camera,
  Check,
  Grid3x3,
  Menu,
  Play,
  Plus,
  Radio,
  Sparkles,
  Trash2,
} from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { EmptyState } from "@/components/shell/EmptyState";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { WorkbenchEmbedProvider } from "@/components/shell/WorkbenchSection";
import { useActiveContext } from "@/lib/activeContext";
import { formatPrice } from "@/lib/format";
import { useToast } from "@/lib/toast";
import {
  useCaptureEquitySnapshot,
  useCreatePriceAlert,
  useDeletePriceAlert,
  useEvaluatePriceAlert,
  useJournalOverview,
  usePriceAlerts,
  useUpdatePriceAlert,
  useUpsertJournalEntry,
  type PriceAlertRuleItem,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";
import { useUrlTab } from "./WorkbenchTabs";

const SignalCenterPage = lazy(() =>
  import("@/features/signal-center").then((m) => ({ default: m.SignalCenterPage }))
);
const FailureClusteringPage = lazy(() =>
  import("@/features/growth").then((m) => ({ default: m.FailureClusteringPage }))
);

const TABS = ["overview", "signals", "alerts", "failures"] as const;
type JournalTabId = (typeof TABS)[number];

const SETUP_TAGS = ["趋势突破", "均值回归", "AI多智体催化", "因子截面轮动", "反操纵反手", "支撑位低吸"];
const MISTAKE_TAGS = ["追高入场", "逆势扛单", "提前止盈", "未按计划止损", "过度杠杆", "相关性重仓"];

const ALERT_CONDITIONS: Array<{ id: PriceAlertRuleItem["condition_type"]; label: string; unit: string }> = [
  { id: "price_above", label: "价格突破上限 (>)", unit: "" },
  { id: "price_below", label: "价格跌破下限 (<)", unit: "" },
  { id: "change_pct_above", label: "24h 涨幅超过 (%)", unit: "%" },
  { id: "change_pct_below", label: "24h 跌幅超过 (%)", unit: "%" },
  { id: "rsi_below", label: "RSI(14) 超卖低于", unit: "" },
  { id: "rsi_above", label: "RSI(14) 超买高于", unit: "" },
  { id: "drawdown_above", label: "账户回撤超过 (%)", unit: "%" },
];

const ALERT_CHANNELS = [
  { id: "inbox", label: "站内通知" },
  { id: "dingtalk", label: "钉钉" },
  { id: "wecom", label: "企业微信" },
  { id: "wxpusher", label: "WxPusher" },
  { id: "telegram", label: "Telegram" },
];

function EquitySvgChart({
  points,
}: {
  points: Array<{ date: string; total_equity_usd: number }>;
}) {
  if (points.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-border text-[12px] text-text-3">
        暂无每日净值快照，点击右上角「立即快照」记录今日账户净值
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

function AlertsTabSection({ initialSymbol }: { initialSymbol: string }) {
  const { notify } = useToast();
  const { data } = usePriceAlerts();
  const createAlert = useCreatePriceAlert();
  const updateAlert = useUpdatePriceAlert();
  const evalAlert = useEvaluatePriceAlert();
  const delAlert = useDeletePriceAlert();

  const [symbol, setSymbol] = useState(initialSymbol);
  const [cond, setCond] = useState<PriceAlertRuleItem["condition_type"]>("price_above");
  const [threshold, setThreshold] = useState("");
  const [note, setNote] = useState("");
  const [channels, setChannels] = useState<string[]>(["inbox", "dingtalk"]);

  useEffect(() => {
    if (initialSymbol) setSymbol(initialSymbol);
  }, [initialSymbol]);

  const toggleChannel = (id: string) => {
    setChannels((prev) =>
      prev.includes(id) ? (prev.length > 1 ? prev.filter((c) => c !== id) : prev) : [...prev, id]
    );
  };

  const handleCreate = () => {
    const num = Number(threshold);
    if (!symbol.trim() || !Number.isFinite(num)) {
      notify("请填写有效标的与阈值", "例如 BTC/USDT 突破 70000 或 RSI 低于 30", "amber");
      return;
    }
    createAlert.mutate(
      {
        symbol: symbol.trim().toUpperCase(),
        condition_type: cond,
        threshold: num,
        channels,
        note: note.trim(),
      },
      {
        onSuccess: () => {
          setThreshold("");
          setNote("");
          notify("告警规则已激活", `${symbol.trim().toUpperCase()} 将每 30 秒后台实时巡检`, "bull");
        },
        onError: (e) => notify("创建失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const alerts = data?.alerts ?? [];

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <VoltCard className="p-5">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <div className="font-display text-[15px] font-bold text-text">新建价格 / 指标 / 回撤实时告警</div>
            <div className="mt-0.5 text-[12px] text-text-3">
              由后台告警守护进程每 30 秒通过共享行情总线评估，触发即自动推送至钉钉 / 企微 / WxPusher / Telegram
            </div>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-3">
            <label className="mb-1 block font-mono text-[11px] text-text-3">监控标的</label>
            <input
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              placeholder="BTC/USDT / NVDA / 600519.SH"
              className="h-9 w-full rounded-xl border border-border bg-surface px-3 font-mono text-[12.5px] uppercase text-text focus:border-accent"
            />
          </div>
          <div className="md:col-span-3">
            <label className="mb-1 block font-mono text-[11px] text-text-3">触发条件</label>
            <select
              value={cond}
              onChange={(e) => setCond(e.target.value as PriceAlertRuleItem["condition_type"])}
              className="h-9 w-full rounded-xl border border-border bg-surface px-2.5 text-[12.5px] text-text focus:border-accent"
            >
              {ALERT_CONDITIONS.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-2">
            <label className="mb-1 block font-mono text-[11px] text-text-3">阈值</label>
            <input
              type="number"
              step="any"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              placeholder="例如 70000"
              className="tnum h-9 w-full rounded-xl border border-border bg-surface px-3 font-mono text-[12.5px] text-text focus:border-accent"
            />
          </div>
          <div className="md:col-span-4">
            <label className="mb-1 block font-mono text-[11px] text-text-3">触发备注</label>
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="如：跌破前低准备减仓"
              className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-[12.5px] text-text focus:border-accent"
            />
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[11px] text-text-3">推送通道：</span>
            {ALERT_CHANNELS.map((ch) => {
              const on = channels.includes(ch.id);
              return (
                <button
                  key={ch.id}
                  type="button"
                  onClick={() => toggleChannel(ch.id)}
                  className={cn(
                    "inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11.5px] font-medium transition",
                    on
                      ? "border-accent/50 bg-accent-soft text-accent-text"
                      : "border-border bg-surface text-text-3 hover:text-text"
                  )}
                >
                  {on && <Check className="size-3" />}
                  {ch.label}
                </button>
              );
            })}
          </div>
          <VoltButton size="sm" variant="primary" loading={createAlert.isPending} onClick={handleCreate}>
            <Plus className="size-3.5" /> 添加实时告警
          </VoltButton>
        </div>
      </VoltCard>

      <VoltCard className="overflow-hidden p-0">
        <div className="border-b border-border px-5 py-3 font-mono text-[11.5px] font-semibold uppercase tracking-wider text-text-2">
          已配置告警规则 ({alerts.length})
        </div>
        {alerts.length === 0 ? (
          <EmptyState
            compact
            icon={<BellRing />}
            title="暂无实时价格/指标告警"
            description="在上方添加一条突破、超卖或账户回撤告警，触线即推送到钉钉/企微/WxPusher。"
          />
        ) : (
          <div className="divide-y divide-border">
            {alerts.map((al) => {
              const condMeta = ALERT_CONDITIONS.find((c) => c.id === al.condition_type);
              return (
                <div key={al.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                  <div className="flex min-w-0 items-center gap-3">
                    <SymbolIcon symbol={al.symbol} size={22} />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[13px] font-bold text-text">{al.symbol}</span>
                        <span className="rounded bg-surface px-2 py-0.5 font-mono text-[11px] text-accent-text">
                          {condMeta?.label ?? al.condition_type} {al.threshold}
                          {condMeta?.unit ?? ""}
                        </span>
                        {al.last_observed_value != null && (
                          <span className="tnum font-mono text-[11px] text-text-3">
                            最近观测 {al.last_observed_value}
                          </span>
                        )}
                        {al.trigger_count > 0 && (
                          <span className="rounded-full bg-warn/15 px-2 py-0.5 font-mono text-[10.5px] font-semibold text-warn">
                            已触发 {al.trigger_count} 次
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11.5px] text-text-3">
                        <span>通道：{(al.channels ?? []).join(" / ")}</span>
                        {al.note && <span>· {al.note}</span>}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <VoltButton
                      size="sm"
                      variant="secondary"
                      loading={evalAlert.isPending}
                      onClick={() =>
                        evalAlert.mutate(al.id, {
                          onSuccess: (res) =>
                            notify(
                              res.result.triggered ? "告警条件已触发并推送" : "当前未达触发阈值",
                              `观测值：${res.result.observed ?? "—"} (${res.result.reason ?? "正常检测"})`,
                              res.result.triggered ? "amber" : "bull"
                            ),
                          onError: (e) => notify("检测失败", e instanceof Error ? e.message : "请重试", "bear"),
                        })
                      }
                    >
                      <Play className="size-3" /> 立即检测
                    </VoltButton>
                    <VoltButton
                      size="sm"
                      variant="ghost"
                      onClick={() => updateAlert.mutate({ id: al.id, enabled: !al.enabled })}
                    >
                      {al.enabled ? "暂停" : "启用"}
                    </VoltButton>
                    <button
                      type="button"
                      onClick={() => delAlert.mutate(al.id)}
                      aria-label="删除告警"
                      className="inline-flex size-8 items-center justify-center rounded-lg text-text-3 hover:bg-danger-soft hover:text-danger"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </VoltCard>
    </div>
  );
}

export default function JournalWorkbenchPage() {
  const [searchParams] = useSearchParams();
  const [tab, setTab] = useUrlTab<JournalTabId>("overview", TABS);
  const { activeSymbol, accountMode } = useActiveContext();
  const { notify } = useToast();

  const [modeFilter, setModeFilter] = useState<"all" | "paper" | "broker_demo" | "live">("all");
  const { data: overview, isLoading } = useJournalOverview(modeFilter);
  const captureSnap = useCaptureEquitySnapshot();
  const upsertEntry = useUpsertJournalEntry();

  const [editingTrade, setEditingTrade] = useState<NonNullable<typeof overview>["trades"][number] | null>(null);
  const [setupTag, setSetupTag] = useState("");
  const [mistakeTags, setMistakeTags] = useState<string[]>([]);
  const [mfePct, setMfePct] = useState("");
  const [maePct, setMaePct] = useState("");
  const [notes, setNotes] = useState("");

  const symbolParam = searchParams.get("symbol") || activeSymbol;

  const openReviewModal = (t: NonNullable<typeof overview>["trades"][number]) => {
    setEditingTrade(t);
    setSetupTag(t.setup_tag ?? "");
    setMistakeTags(t.mistake_tags ?? []);
    setMfePct(t.mfe_pct != null ? String(t.mfe_pct) : "");
    setMaePct(t.mae_pct != null ? String(t.mae_pct) : "");
    setNotes(t.notes ?? "");
  };

  const saveReview = () => {
    if (!editingTrade) return;
    upsertEntry.mutate(
      {
        trade_ref: editingTrade.trade_ref,
        account_mode: (editingTrade.account_mode as "paper" | "broker_demo" | "live") || "paper",
        symbol: editingTrade.symbol,
        side: editingTrade.side,
        entry_price: editingTrade.entry_price,
        exit_price: editingTrade.exit_price ?? undefined,
        pnl_usd: editingTrade.pnl_usd,
        pnl_pct: editingTrade.pnl_pct,
        r_multiple: editingTrade.r_multiple ?? undefined,
        mfe_pct: mfePct !== "" ? Number(mfePct) : undefined,
        mae_pct: maePct !== "" ? Number(maePct) : undefined,
        setup_tag: setupTag || undefined,
        mistake_tags: mistakeTags,
        notes,
      },
      {
        onSuccess: () => {
          setEditingTrade(null);
          notify("复盘记录已保存", `${editingTrade.symbol} 标签与笔记已写入交易日志`, "bull");
        },
        onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const sum = overview?.summary;
  const corr = overview?.correlation;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Dedicated Top Bar */}
      <header className="quant-topbar sticky top-0 z-30 flex h-[52px] shrink-0 items-center justify-between gap-3 px-4 lg:grid lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] lg:px-6">
        <div className="flex min-w-0 items-center gap-2.5 justify-self-start">
          <button
            type="button"
            onClick={() => window.dispatchEvent(new CustomEvent("alphaloop:open-mobile-nav"))}
            aria-label="打开导航菜单"
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-text-2 hover:bg-surface hover:text-text lg:hidden"
          >
            <Menu className="size-4" />
          </button>
          <h1 className="shrink-0 whitespace-nowrap font-display text-[15.5px] font-extrabold tracking-tight text-text">
            战绩与复盘
          </h1>
          <span className="hidden rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] text-text-3 xl:inline">
            当前域：{accountMode === "live" ? "实盘" : accountMode === "broker_demo" ? "券商模拟" : "模拟账本"}
          </span>
        </div>

        <div className="flex min-w-0 items-center overflow-x-auto justify-self-center">
          <SpringPillTabs
            size="sm"
            value={tab}
            onChange={(next) => setTab(next as JournalTabId)}
            items={[
              { id: "overview", label: "净值与交易日志", icon: BookOpenCheck },
              { id: "signals", label: "信号与胜率榜", icon: Radio },
              { id: "alerts", label: "实时推送告警", icon: BellRing },
              { id: "failures", label: "失败聚类复盘", icon: Grid3x3 },
            ]}
          />
        </div>

        <div className="hidden shrink-0 items-center justify-end gap-2 justify-self-end sm:flex">
          {tab === "overview" && (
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
          )}
        </div>
      </header>

      <WorkbenchEmbedProvider>
        <Suspense
          fallback={
            <div className="flex flex-1 items-center justify-center py-20 text-[12.5px] text-text-3">
              加载战绩复盘模块…
            </div>
          }
        >
          {tab === "overview" && (
            <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
              {/* Top 4 Unified KPI Cards */}
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <VoltCard className="p-4">
                  <div className="font-mono text-[11px] uppercase text-text-3">统一折算净值 (USD)</div>
                  <div className="tnum mt-1 font-display text-[24px] font-bold text-text">
                    ${(sum?.total_equity_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                  </div>
                  <div className="mt-1 font-mono text-[11px] text-text-3">
                    实盘 ${(sum?.broker_equity_usd ?? 0).toLocaleString()} · 模拟 $
                    {(sum?.paper_equity_usd ?? 0).toLocaleString()}
                  </div>
                </VoltCard>
                <VoltCard className="p-4">
                  <div className="font-mono text-[11px] uppercase text-text-3">当日净值变动</div>
                  <div
                    className={cn(
                      "tnum mt-1 font-display text-[24px] font-bold",
                      (sum?.daily_pnl_usd ?? 0) >= 0 ? "text-bull" : "text-bear"
                    )}
                  >
                    {(sum?.daily_pnl_usd ?? 0) >= 0 ? "+" : ""}$
                    {(sum?.daily_pnl_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                  </div>
                  <div className="mt-1 font-mono text-[11px] text-text-3">
                    当前回撤 {(sum?.drawdown_pct ?? 0).toFixed(2)}%
                  </div>
                </VoltCard>
                <VoltCard className="p-4">
                  <div className="font-mono text-[11px] uppercase text-text-3">已平仓胜率</div>
                  <div className="tnum mt-1 font-display text-[24px] font-bold text-accent-text">
                    {(sum?.win_rate_pct ?? 0).toFixed(1)}%
                  </div>
                  <div className="mt-1 font-mono text-[11px] text-text-3">
                    共 {sum?.closed_trades ?? 0} 笔已结算复盘交易
                  </div>
                </VoltCard>
                <VoltCard className="p-4">
                  <div className="font-mono text-[11px] uppercase text-text-3">累计已实现盈亏</div>
                  <div
                    className={cn(
                      "tnum mt-1 font-display text-[24px] font-bold",
                      (sum?.total_realized_pnl_usd ?? 0) >= 0 ? "text-bull" : "text-bear"
                    )}
                  >
                    {(sum?.total_realized_pnl_usd ?? 0) >= 0 ? "+" : ""}$
                    {(sum?.total_realized_pnl_usd ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}
                  </div>
                  <div className="mt-1 font-mono text-[11px] text-text-3">跨通道归因统计</div>
                </VoltCard>
              </div>

              {/* Equity Curve + Calendar PnL Heatmap */}
              <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
                <VoltCard className="p-5 xl:col-span-7">
                  <div className="mb-3 flex items-center justify-between">
                    <div>
                      <div className="font-display text-[14px] font-bold text-text">多市场统一净值曲线 (USD)</div>
                      <div className="text-[11.5px] text-text-3">
                        按日聚合 OKX / Alpaca / 富途与统一 Paper 模拟账本权益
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

              {/* Open-Position Correlation Matrix + Source Expectancy */}
              <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
                <VoltCard className="p-5 xl:col-span-6">
                  <div className="mb-3 flex items-center justify-between">
                    <div>
                      <div className="font-display text-[14px] font-bold text-text">持仓相关性风控矩阵 (30D)</div>
                      <div className="text-[11.5px] text-text-3">
                        识别隐性同向重仓（警戒阈值 |ρ| ≥ {(corr?.threshold ?? 0.75).toFixed(2)}）
                      </div>
                    </div>
                    <Activity className="size-4 text-accent-text" />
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
                    <div className="rounded-xl border border-dashed border-border p-6 text-center text-[12px] text-text-3">
                      当前在跑持仓少于 2 只，无需计算相关性矩阵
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

                <VoltCard className="p-5 xl:col-span-6">
                  <div className="mb-3 flex items-center justify-between">
                    <div>
                      <div className="font-display text-[14px] font-bold text-text">信号源期望值榜 (Expectancy)</div>
                      <div className="text-[11.5px] text-text-3">
                        真实已结算胜率 × 均盈 − 败率 × 均亏，淘汰负期望信号源
                      </div>
                    </div>
                    <Sparkles className="size-4 text-accent-text" />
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
              </div>

              {/* Unified Closed Trade Journal Table */}
              <VoltCard className="overflow-hidden p-0">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3">
                  <div className="font-display text-[14px] font-bold text-text">
                    交易复盘日志 ({overview?.trades.length ?? 0})
                  </div>
                  <div className="flex items-center gap-1 rounded-lg border border-border bg-surface p-0.5 font-mono text-[11px]">
                    {(["all", "paper", "live"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => setModeFilter(m)}
                        className={cn(
                          "rounded px-2.5 py-1 transition",
                          modeFilter === m ? "bg-card font-bold text-text" : "text-text-3 hover:text-text"
                        )}
                      >
                        {m === "all" ? "全部" : m === "paper" ? "模拟账本" : "实盘"}
                      </button>
                    ))}
                  </div>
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
                              <VoltButton size="sm" variant="secondary" onClick={() => openReviewModal(t)}>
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
            </div>
          )}

          {tab === "signals" && (
            <div className="space-y-4 pb-6">
              <SignalCenterPage />
            </div>
          )}

          {tab === "alerts" && <AlertsTabSection initialSymbol={symbolParam} />}

          {tab === "failures" && (
            <div className="space-y-4 pb-6">
              <FailureClusteringPage />
            </div>
          )}
        </Suspense>
      </WorkbenchEmbedProvider>

      {/* Trade Journal Tagging & Notes Modal */}
      {editingTrade && (
        <ObsidianModal
          open
          onClose={() => setEditingTrade(null)}
          maxWidth="max-w-[540px]"
          title={`复盘批注 · ${editingTrade.symbol}`}
          subtitle={`盈亏 ${editingTrade.pnl_usd >= 0 ? "+" : ""}$${editingTrade.pnl_usd.toFixed(2)} (${editingTrade.pnl_pct.toFixed(2)}%)`}
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setEditingTrade(null)}>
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
      )}
    </div>
  );
}
