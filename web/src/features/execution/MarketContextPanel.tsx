import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { DeskChart, type DeskCandle } from "@/components/desk/DeskChart";
import { MarketSidePanel } from "@/components/desk/MarketSidePanel";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltCard } from "@/components/shell/VoltCard";
import { useActiveContext } from "@/lib/activeContext";
import { api } from "@/lib/api";
import { formatPrice, formatSignedPct, formatVolume } from "@/lib/format";
import { isTickFresh, type LiveTick } from "@/lib/useMarketStream";
import { cn } from "@/lib/utils";

const TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1d"] as const;
type Timeframe = (typeof TIMEFRAMES)[number];

const DEFAULT_TIMEFRAME: Timeframe = "15m";
const CANDLE_LIMIT = 300;
const DAY_SECONDS = 86_400;

function resolveTimeframe(raw: string | null): Timeframe {
  return (TIMEFRAMES as readonly string[]).includes(raw ?? "") ? (raw as Timeframe) : DEFAULT_TIMEFRAME;
}

function barClock(timeSec: number): string {
  const at = new Date(timeSec * 1000);
  return Number.isNaN(at.getTime()) ? "未知时间" : at.toLocaleTimeString("zh-CN", { hour12: false });
}

/**
 * Quote + candlestick context for the symbol the order ticket trades. It reads `activeSymbol`,
 * which the ticket publishes to, so the chart and the ticket can never name different symbols.
 */
export function MarketContextPanel({
  ticksBySymbol,
  onPickPrice,
}: {
  ticksBySymbol: Record<string, LiveTick>;
  /** Hands a clicked depth level to whoever owns the order ticket. */
  onPickPrice?: (symbol: string, price: number) => void;
}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const { activeSymbol } = useActiveContext();

  const symbol = (activeSymbol || "BTC/USDT").trim().toUpperCase();
  const timeframe = resolveTimeframe(searchParams.get("tf"));

  const candlesQ = useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["trade", "candles", symbol, timeframe],
    queryFn: () =>
      api.get<{ candles: DeskCandle[] }>(
        `/api/v2/trace/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&limit=${CANDLE_LIMIT}`
      ),
    staleTime: 10_000,
    retry: false,
    refetchInterval: 10_000,
  });

  // `keepPreviousData` keeps the previous key's bars on screen while the new key loads; rendering
  // them would attribute another symbol or timeframe's prices to this one.
  const candles = candlesQ.isPlaceholderData ? [] : (candlesQ.data?.candles ?? []);
  const hasCandles = candles.length > 0;

  const liveTick = ticksBySymbol[symbol];
  const tickFresh = isTickFresh(liveTick);
  const lastPrice = tickFresh ? liveTick.price : null;
  const change24h = tickFresh ? liveTick.change_24h_pct : null;
  const turnover24h = tickFresh ? liveTick.volume : null;

  // A 24h high/low is only knowable when the loaded window really spans 24h.
  const dayHighLow = useMemo(() => {
    if (candles.length === 0) return null;
    const first = candles[0];
    const last = candles[candles.length - 1];
    if (last.time - first.time < DAY_SECONDS) return null;
    const cutoff = last.time - DAY_SECONDS;
    let high = -Infinity;
    let low = Infinity;
    for (const c of candles) {
      if (c.time < cutoff) continue;
      if (c.high > high) high = c.high;
      if (c.low < low) low = c.low;
    }
    if (!Number.isFinite(high) || !Number.isFinite(low)) return null;
    return { high, low };
  }, [candles]);

  const setTimeframe = (next: Timeframe) => {
    const p = new URLSearchParams(searchParams);
    p.set("tf", next);
    setSearchParams(p, { replace: true });
  };

  const quoteState = tickFresh ? "live" : liveTick ? "stale" : "absent";
  // Without a fresh tick the header used to print "—" next to "暂无报价" while the chart below
  // drew the last close and the ladder showed a book mid — the same page claiming a price both
  // exists and does not. The last bar's close is a real traded price, so it is shown as what it
  // is: a snapshot, never as a live quote.
  const lastCandle = candles.length > 0 ? candles[candles.length - 1] : null;
  const snapshotPrice = lastCandle ? lastCandle.close : null;
  const snapshotUsed = lastPrice == null && snapshotPrice != null;
  const snapshotAt = lastCandle ? barClock(lastCandle.time) : null;
  const displayPrice = lastPrice ?? snapshotPrice;
  const quoteHint =
    quoteState === "live"
      ? undefined
      : snapshotUsed
      ? `无实时报价，显示最近一根 K 线的收盘价（该 K 线起始于 ${snapshotAt}）`
      : quoteState === "stale"
      ? "报价缓存已过期，未采用该价格"
      : "该标的暂无报价缓存";
  const dayHighLowHint =
    dayHighLow != null
      ? undefined
      : hasCandles
      ? "当前 K 线窗口不足 24 小时，24h 高低不可测"
      : "K 线尚未返回，24h 高低不可测";

  return (
    <VoltCard className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-surface/40 px-4 py-3">
        <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1.5">
          <span className="flex items-center gap-2">
            <SymbolIcon symbol={symbol} />
            <span className="font-mono text-[14px] font-bold text-text">{symbol}</span>
          </span>

          <span
            className={cn(
              "tnum font-display text-[20px] font-bold leading-none",
              lastPrice != null ? "text-text" : snapshotUsed ? "text-text-2" : "text-text-3"
            )}
            title={quoteHint}
          >
            {formatPrice(displayPrice, symbol)}
          </span>

          {change24h != null && (
            <span
              className={cn(
                "tnum font-mono text-[12.5px] font-semibold",
                change24h >= 0 ? "text-bull" : "text-bear"
              )}
            >
              {formatSignedPct(change24h)}
            </span>
          )}

          <span
            className={cn(
              "rounded-full px-2 py-0.5 font-mono text-[10.5px] font-semibold",
              quoteState === "live"
                ? "bg-bull-soft text-bull"
                : "bg-warn/10 text-warn"
            )}
          >
            {quoteState === "live"
              ? "实时报价"
              : snapshotUsed
                ? "收盘快照"
                : quoteState === "stale"
                  ? "报价滞后"
                  : "暂无报价"}
          </span>
        </div>

        <SpringPillTabs
          size="sm"
          value={timeframe}
          onChange={setTimeframe}
          items={TIMEFRAMES.map((tf) => ({ id: tf, label: tf }))}
        />
      </div>

      <div className="grid grid-cols-2 gap-3 border-b border-border px-4 py-2.5 sm:grid-cols-4">
        {[
          { k: "24h 最高", v: formatPrice(dayHighLow?.high ?? null, symbol), hint: dayHighLowHint },
          { k: "24h 最低", v: formatPrice(dayHighLow?.low ?? null, symbol), hint: dayHighLowHint },
          {
            k: "24h 振幅",
            v:
              dayHighLow == null || dayHighLow.low <= 0
                ? "—"
                : `${(((dayHighLow.high - dayHighLow.low) / dayHighLow.low) * 100).toFixed(2)}%`,
            hint:
              dayHighLow == null
                ? dayHighLowHint
                : dayHighLow.low <= 0
                ? "24h 最低价为 0，振幅无定义"
                : undefined,
          },
          { k: "24h 成交额", v: formatVolume(turnover24h), hint: quoteHint },
        ].map((it) => (
          <div key={it.k}>
            <div className="text-[11px] text-text-3">{it.k}</div>
            <div className="tnum mt-0.5 font-mono text-[12.5px] font-semibold text-text" title={it.hint}>
              {it.v}
            </div>
          </div>
        ))}
      </div>

      {hasCandles && dayHighLow == null && (
        <div className="border-b border-border px-4 py-1.5 text-[11px] text-text-3">
          当前 K 线窗口不足 24 小时，24h 高低不可测。
        </div>
      )}

      {hasCandles ? (
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_264px]">
          {/*
            532px is the floor: it fits ten 20px levels per side plus the book/tape tab row, the
            panel's own source header, the column header and the mid block. Below it the best ask
            and the worst bid fall below the fold of their own scroll areas. Taller viewports give
            the chart the room below the fold instead of leaving it at a fixed height.
          */}
          <div className="h-[clamp(532px,calc(100vh-368px),820px)]">
            <DeskChart
              candles={candles}
              volume
              seriesKey={`${symbol}:${timeframe}`}
            />
          </div>
          <div className="h-[clamp(532px,calc(100vh-368px),820px)]">
            <MarketSidePanel
              symbol={symbol}
              lastPrice={lastPrice}
              change24h={change24h}
              onPickPrice={onPickPrice}
            />
          </div>
        </div>
      ) : (
        <div className="px-4 py-6 text-center text-[12.5px] text-text-3">
          {candlesQ.isPlaceholderData || candlesQ.isPending
            ? "正在加载 K 线…"
            : candlesQ.isError
              ? "K 线数据源暂不可用，无法绘制该标的走势。"
              : "暂无 K 线数据。"}
        </div>
      )}
    </VoltCard>
  );
}
