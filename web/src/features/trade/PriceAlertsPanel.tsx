import { useEffect, useState } from "react";
import { BellRing, Check, Play, Plus, Trash2 } from "lucide-react";
import { EmptyState } from "@/components/shell/EmptyState";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useToast } from "@/lib/toast";
import {
  useCreatePriceAlert,
  useDeletePriceAlert,
  useEvaluatePriceAlert,
  usePriceAlerts,
  useUpdatePriceAlert,
  type PriceAlertRuleItem,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";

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
  { id: "bark", label: "Bark (iPhone)" },
  { id: "dingtalk", label: "钉钉" },
  { id: "wecom", label: "企业微信" },
  { id: "wxpusher", label: "WxPusher" },
  { id: "telegram", label: "Telegram" },
];

/**
 * Real-Time Price / Indicator / Drawdown Push Alerts Panel
 * (now cleanly unified inside Trade Center -> Risk & Alerts).
 */
export function PriceAlertsPanel({ initialSymbol }: { initialSymbol: string }) {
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
  const [channels, setChannels] = useState<string[]>(["inbox", "bark"]);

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
          已配置价格与回撤告警 ({alerts.length})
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
