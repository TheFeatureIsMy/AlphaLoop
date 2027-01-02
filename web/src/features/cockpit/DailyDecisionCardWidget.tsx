import { useState } from "react";
import {
  Bell,
  CheckCircle2,
  RefreshCw,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard, VoltCardTitle } from "@/components/shell/VoltCard";
import { formatPrice, formatSignedPct, signedTone } from "@/lib/format";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import {
  useDailyCardConfig,
  useDailyDecisionCard,
  usePushDailyCard,
  useUpdateDailyCardConfig,
} from "@/lib/v3Hooks";

const ACTION_BADGE: Record<string, { label: string; cls: string }> = {
  BULL_MOMENTUM: { label: "强势动量", cls: "bg-bull-soft text-bull" },
  OVERSOLD_WATCH: { label: "超卖观察", cls: "bg-info/15 text-info" },
  OVERBOUGHT_WATCH: { label: "超买警戒", cls: "bg-warn/15 text-warn" },
  BEAR_PRESSURE: { label: "下行承压", cls: "bg-bear-soft text-bear" },
  NEUTRAL: { label: "区间震荡", cls: "bg-surface text-text-3" },
  DATA_UNAVAILABLE: { label: "行情离线", cls: "bg-surface text-text-3" },
};

export function DailyDecisionCardWidget() {
  const { notify } = useToast();
  const { data: card, isFetching, refetch } = useDailyDecisionCard();
  const { data: cfg } = useDailyCardConfig();
  const updateCfg = useUpdateDailyCardConfig();
  const pushCard = usePushDailyCard();

  const [editing, setEditing] = useState(false);
  const [symbolsInput, setSymbolsInput] = useState("");
  const [dailyTime, setDailyTime] = useState("08:30");
  const [channel, setChannel] = useState("");
  const [enabled, setEnabled] = useState(false);

  const openEditor = () => {
    setSymbolsInput((cfg?.symbols ?? ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA", "SPY"]).join(", "));
    setDailyTime(cfg?.daily_time_utc8 ?? "08:30");
    setChannel(cfg?.push_channel ?? "");
    setEnabled(Boolean(cfg?.enabled));
    setEditing((v) => !v);
  };

  const handleSave = () => {
    const syms = symbolsInput
      .split(/[,，\s]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    updateCfg.mutate(
      {
        enabled,
        symbols: syms.length > 0 ? syms : undefined,
        daily_time_utc8: dailyTime,
        push_channel: channel,
      },
      {
        onSuccess: () => {
          setEditing(false);
          notify("每日决策看板配置已保存", `自选 ${syms.length} 个标的 · ${dailyTime} UTC+8`, "bull");
        },
        onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const handlePush = () => {
    pushCard.mutate(
      {},
      {
        onSuccess: (res) =>
          notify("已推送每日决策看板", `${res.date_utc8} 看板已发送至配置的推送通道`, "bull"),
        onError: (e) => notify("推送失败", e instanceof Error ? e.message : "请检查通知渠道配置", "bear"),
      }
    );
  };

  return (
    <VoltCard className="space-y-3 p-4" data-fab-avoid>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <VoltCardTitle icon={<Sparkles />}>每日决策看板</VoltCardTitle>
          {card?.date_utc8 && (
            <span className="font-mono text-[10px] text-text-3 tnum">{card.date_utc8}</span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={openEditor}
            className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-border bg-surface px-2 py-1 font-mono text-[10.5px] text-text-2 transition hover:text-text"
          >
            <Settings2 className="size-3" />
            <span>自选/定时</span>
          </button>
          <button
            type="button"
            onClick={() => void refetch()}
            disabled={isFetching}
            className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-border bg-surface px-2 py-1 font-mono text-[10.5px] text-text-2 transition hover:text-text disabled:opacity-60"
          >
            <RefreshCw className={cn("size-3", isFetching && "animate-spin")} />
            <span>刷新</span>
          </button>
          <VoltButton size="sm" variant="secondary" loading={pushCard.isPending} onClick={handlePush}>
            <Send className="size-3" /> 立即推送
          </VoltButton>
        </div>
      </div>

      {editing && (
        <div className="space-y-2.5 rounded-xl border border-border bg-surface/70 p-3 text-[11.5px]">
          <div>
            <label className="mb-1 block font-mono text-[10px] text-text-3">自选标的（逗号分隔，支持加密/美股/外汇）</label>
            <input
              value={symbolsInput}
              onChange={(e) => setSymbolsInput(e.target.value)}
              className="w-full rounded-lg border border-border bg-card px-2.5 py-1.5 font-mono text-[11.5px] text-text"
              placeholder="BTC/USDT, ETH/USDT, NVDA, SPY, EUR/USD"
            />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="mb-1 block font-mono text-[10px] text-text-3">定时 (UTC+8)</label>
              <input
                value={dailyTime}
                onChange={(e) => setDailyTime(e.target.value)}
                className="w-full rounded-lg border border-border bg-card px-2 py-1.5 font-mono text-[11.5px] text-text"
                placeholder="08:30"
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] text-text-3">主推送渠道</label>
              <select
                value={channel}
                onChange={(e) => setChannel(e.target.value)}
                className="w-full rounded-lg border border-border bg-card px-2 py-1.5 font-mono text-[11.5px] text-text"
              >
                <option value="">全部已启用渠道</option>
                <option value="telegram">Telegram</option>
                <option value="bark">Bark (iOS)</option>
                <option value="dingtalk">钉钉</option>
                <option value="wecom">企业微信</option>
              </select>
            </div>
            <div className="flex items-end">
              <label className="flex cursor-pointer items-center gap-1.5 pb-1.5 font-mono text-[11px] text-text-2">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                />
                <span>每日自动推送</span>
              </label>
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <VoltButton size="sm" variant="secondary" onClick={() => setEditing(false)}>
              取消
            </VoltButton>
            <VoltButton size="sm" variant="primary" loading={updateCfg.isPending} onClick={handleSave}>
              <CheckCircle2 className="size-3" /> 保存配置
            </VoltButton>
          </div>
        </div>
      )}

      {card && (
        <>
          <div
            className={cn(
              "flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-[11.5px] font-semibold",
              card.risk_pulse.firewall_blocked
                ? "border-bear/40 bg-bear-soft text-bear"
                : "border-border bg-surface text-text"
            )}
          >
            <span className="flex items-center gap-1.5">
              {card.risk_pulse.firewall_blocked ? (
                <ShieldAlert className="size-3.5 shrink-0" />
              ) : (
                <ShieldCheck className="size-3.5 shrink-0 text-bull" />
              )}
              <span>{card.headline}</span>
            </span>
            <span className="tnum shrink-0 font-mono text-[10.5px] text-text-3">
              门禁 {card.risk_pulse.overfitting_gates_passed} 通过 / {card.risk_pulse.overfitting_gates_blocked} 阻断
            </span>
          </div>

          <div className="divide-y divide-border/50 rounded-lg border border-border bg-surface/50 font-mono text-[11px]">
            {card.watchlist.map((w) => {
              const badge = ACTION_BADGE[w.action_tag] ?? ACTION_BADGE.NEUTRAL;
              return (
                <div key={w.symbol} className="flex items-center justify-between gap-2 px-3 py-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-text">{w.symbol}</span>
                      <span className={cn("rounded px-1.5 py-0.5 text-[9.5px] font-semibold", badge.cls)}>
                        {badge.label}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-[10px] text-text-3">{w.summary}</div>
                  </div>
                  <div className="tnum shrink-0 text-right">
                    <div className="font-bold text-text">{w.available && w.price != null ? formatPrice(w.price) : "—"}</div>
                    <div
                      className={cn(
                        "text-[10px]",
                        w.change_pct_24h == null
                          ? "text-text-3"
                          : signedTone(w.change_pct_24h, 2) === "bull"
                            ? "text-bull"
                            : signedTone(w.change_pct_24h, 2) === "bear"
                              ? "text-bear"
                              : "text-text-3"
                      )}
                    >
                      {w.change_pct_24h == null ? "—" : formatSignedPct(w.change_pct_24h, 2)}
                      {w.rsi_14 != null ? ` · RSI ${w.rsi_14.toFixed(0)}` : ""}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {card.polymarket_radar.actionable_count > 0 && (
            <div className="rounded-lg border border-accent/30 bg-accent-soft/20 px-3 py-2 font-mono text-[11px]">
              <div className="flex items-center justify-between font-semibold text-accent-text">
                <span className="flex items-center gap-1">
                  <Bell className="size-3" /> Polymarket 偏差雷达（{card.polymarket_radar.actionable_count} 个机会）
                </span>
                <span className="tnum">总建议 ${card.polymarket_radar.total_proposed_notional_usd.toFixed(0)}</span>
              </div>
            </div>
          )}

          <div className="flex items-center justify-between font-mono text-[10.5px] text-text-3">
            <span>
              托管运行：{card.risk_pulse.active_deployments}（Nautilus {card.risk_pulse.nautilus_active_deployments}）
            </span>
            <span className="tnum">
              24h 账本：{card.portfolio_digest.trades_24h} 笔 ·{" "}
              {card.portfolio_digest.realized_pnl_24h_usd >= 0 ? "+" : ""}$
              {card.portfolio_digest.realized_pnl_24h_usd.toFixed(2)}
            </span>
          </div>
        </>
      )}
    </VoltCard>
  );
}
