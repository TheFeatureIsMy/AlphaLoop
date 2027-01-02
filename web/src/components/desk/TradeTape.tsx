import { useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { clockTime, exactNumber, significantPriceDigits, smallestSizeDecimals } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface TradePrint {
  id: string;
  price: number;
  size: number;
  /** The taker's direction — the side that removed resting liquidity. */
  side: "buy" | "sell";
  venue_ts: string;
}

export interface TradesResponse {
  symbol: string;
  state: string;
  reason_codes: string[];
  venue: string | null;
  as_of: string;
  venue_ts: string | null;
  dropped_rows: number;
  trades: TradePrint[];
}

const PRINTS = 40;
const REFETCH_MS = 3000;
/** Older than this and the tape is labelled stale rather than presented as live. */
const STALE_AFTER_S = 12;
/** Column budgets in characters — see `exactNumber` for why a wide number is never truncated. */
const PRICE_CHARS = 14;
const SIZE_CHARS = 10;

const VENUE_LABEL: Record<string, string> = {
  binance: "Binance",
  bitget: "Bitget",
  okx: "OKX",
};

const REASON_TEXT: Record<string, string> = {
  equity_trades_unsupported: "该标的没有可用的逐笔成交数据源。",
  trades_source_unavailable: "公开成交数据源未应答，逐笔成交不可测。",
  trades_incomplete: "数据源返回的成交记录均不可用。",
  symbol_required: "未指定标的。",
};

function splitPair(symbol: string): { base: string; quote: string } | null {
  const parts = symbol.split("/");
  if (parts.length !== 2 || !parts[0] || !parts[1]) return null;
  return { base: parts[0], quote: parts[1] };
}

function Row({
  print,
  priceDigits,
  sizeDigits,
  onPick,
}: {
  print: TradePrint;
  priceDigits: number;
  sizeDigits: number;
  onPick?: () => void;
}) {
  const price = exactNumber(print.price, priceDigits, PRICE_CHARS);
  const at = clockTime(print.venue_ts);
  // The pick is taken on pointer-down, not on click: pressing the row also blurs the ticket's
  // symbol box, which commits a typed symbol and remounts this tape, so by click time the row
  // under the cursor is gone and the gesture is silently swallowed.
  const picked = useRef(false);
  const cells = (
    <>
      <span className={cn("w-[42%] text-left", print.side === "buy" ? "text-bull" : "text-bear")}>
        {price}
      </span>
      <span className="w-[29%] text-right text-text-2">
        {exactNumber(print.size, sizeDigits, SIZE_CHARS)}
      </span>
      <span className="w-[29%] text-right text-text-3">{at ?? "—"}</span>
    </>
  );
  const layout =
    "relative flex h-[20px] shrink-0 items-center px-2 font-mono text-[10.5px] leading-none tnum pointer-coarse:h-[28px]";

  // Without a handler the tape is a display surface, so it must not ship dead buttons.
  if (!onPick) return <div className={layout}>{cells}</div>;

  return (
    <button
      type="button"
      aria-label={`填入限价 ${price}`}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        picked.current = true;
        onPick();
      }}
      onClick={() => {
        // Keyboard activation reaches here without a pointer-down; a pointer gesture already picked.
        if (picked.current) {
          picked.current = false;
          return;
        }
        onPick();
      }}
      className={cn(
        layout,
        "w-full text-left transition-colors hover:bg-surface/70 focus-visible:outline focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent"
      )}
    >
      {cells}
    </button>
  );
}

/**
 * Recent public prints for the traded symbol. Every row is a venue print at the price and size the
 * venue published; when no venue answers, the panel says so instead of drawing an empty tape that
 * would read as "nobody is trading this pair".
 *
 * `onPickPrice` turns each row into a control. It receives the print's own price, which is also the
 * price the row prints — the caller must fill it verbatim.
 */
export function TradeTape({
  symbol,
  onPickPrice,
}: {
  symbol: string;
  onPickPrice?: (symbol: string, price: number) => void;
}) {
  const tradesQ = useQuery({
    // No `keepPreviousData`: another symbol's prints must never be shown under this one.
    queryKey: ["trade", "trades", symbol],
    queryFn: () =>
      api.get<TradesResponse>(
        `/api/v2/markets/trades?symbol=${encodeURIComponent(symbol)}&limit=${PRINTS}`
      ),
    staleTime: 2000,
    retry: false,
    refetchInterval: REFETCH_MS,
  });

  const pair = splitPair(symbol);
  const tape = tradesQ.data;
  const healthy = tape?.state === "healthy";
  const prints = healthy ? tape.trades : [];
  const priceDigits = significantPriceDigits(prints[0]?.price ?? 0);
  const sizeDigits = smallestSizeDecimals(prints.map((p) => p.size));
  const fetchedAt = clockTime(tape?.as_of);
  const ageS = tape ? (Date.now() - new Date(tape.as_of).getTime()) / 1000 : null;
  const stale = ageS != null && Number.isFinite(ageS) && ageS > STALE_AFTER_S;
  const pick = onPickPrice ? (price: number) => () => onPickPrice(symbol, price) : undefined;

  if (tradesQ.isPending) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <div className="grid flex-1 place-items-center px-3 text-center text-[11px] text-text-3">
          正在读取逐笔成交…
        </div>
      </div>
    );
  }

  if (!healthy) {
    const reason = tape?.reason_codes?.[0];
    return (
      <div className="flex h-full min-h-0 flex-col">
        <div className="grid flex-1 place-items-center px-3 text-center">
          <div>
            <div className="text-[11.5px] font-semibold text-text-2">逐笔成交不可用</div>
            <div className="mt-1 text-[10.5px] leading-relaxed text-text-3">
              {tradesQ.isError
                ? "逐笔成交接口请求失败。"
                : (reason && REASON_TEXT[reason]) ?? "逐笔成交数据源暂不可用。"}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-border px-2 py-1.5">
        <span className="rounded bg-surface px-1 py-0.5 font-mono text-[10px] font-semibold text-text-3">
          {tape.venue ? (VENUE_LABEL[tape.venue] ?? tape.venue) : "—"}
        </span>
        {fetchedAt && (
          <span className={cn("tnum font-mono text-[10px]", stale ? "text-warn" : "text-text-3")}>
            {stale ? "滞后 · " : "抓取于 "}
            {fetchedAt}
          </span>
        )}
      </div>

      <div className="flex items-center px-2 py-1 font-mono text-[10px] leading-none text-text-3">
        <span className="w-[42%]">价格{pair ? `(${pair.quote})` : ""}</span>
        <span className="w-[29%] text-right">数量{pair ? `(${pair.base})` : ""}</span>
        <span className="w-[29%] text-right">时间</span>
      </div>

      <div className="flex min-h-0 flex-1 flex-col justify-start overflow-y-auto">
        {prints.map((print) => (
          <Row
            key={print.id}
            print={print}
            priceDigits={priceDigits}
            sizeDigits={sizeDigits}
            onPick={pick?.(print.price)}
          />
        ))}
      </div>

      {tape.dropped_rows > 0 && (
        <div className="border-t border-border px-2 py-1 text-[10px] leading-none text-warn">
          数据源另有 {tape.dropped_rows} 条记录不可用，未展示。
        </div>
      )}
    </div>
  );
}
