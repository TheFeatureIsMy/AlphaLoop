import { useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import {
  clockTime,
  exactNumber,
  formatPrice,
  signedTone,
  significantPriceDigits,
  smallestSizeDecimals,
} from "@/lib/format";
import { cn } from "@/lib/utils";

export interface DepthLevel {
  price: number;
  size: number;
  cumulative: number;
}

export interface DepthResponse {
  symbol: string;
  state: string;
  reason_codes: string[];
  venue: string | null;
  as_of: string;
  venue_ts: string | null;
  book_sequence: number | null;
  bids: DepthLevel[];
  asks: DepthLevel[];
  best_bid: number | null;
  best_ask: number | null;
  mid: number | null;
  spread: number | null;
  spread_pct: number | null;
}

const LEVELS = 10;
const REFETCH_MS = 3000;
/** Older than this and the book is labelled stale rather than presented as live. */
const STALE_AFTER_S = 12;
export const DEPTH_STALE_AFTER_S = STALE_AFTER_S;

/**
 * The book query, shared by the ladder and the order ticket so both read one response and one
 * freshness rule. `enabled` lets a caller that only needs the book as a fallback keep it off.
 */
export function useDepthBook(symbol: string, enabled = true) {
  return useQuery({
    // No `keepPreviousData`: another symbol's resting liquidity must never be shown under this one.
    queryKey: ["trade", "depth", symbol],
    queryFn: () =>
      api.get<DepthResponse>(
        `/api/v2/markets/depth?symbol=${encodeURIComponent(symbol)}&limit=${LEVELS}`
      ),
    staleTime: 2000,
    retry: false,
    refetchInterval: REFETCH_MS,
    enabled: enabled && symbol.length > 0,
  });
}
/**
 * Column budgets in characters. A number wider than its column runs into its neighbour, and a
 * number truncated to fit would misstate the level, so `exact` falls back to the shortest
 * round-trip exponential rather than doing either.
 */
const PRICE_CHARS = 14;
const SIZE_CHARS = 10;

const VENUE_LABEL: Record<string, string> = {
  binance: "Binance",
  bitget: "Bitget",
  okx: "OKX",
};

const REASON_TEXT: Record<string, string> = {
  equity_depth_unsupported: "该标的没有可用的 L2 盘口数据源。",
  depth_source_unavailable: "三家公开盘口源均未应答，盘口不可测。",
  book_incomplete: "盘口缺少买或卖一侧，无法展示。",
  symbol_required: "未指定标的。",
};

/**
 * Decimals that keep two significant digits of a small ratio. A 0.00002% spread printed at two
 * decimals would read as "0.00%" and claim the book is free of spread.
 */
function ratioDecimals(value: number): number {
  if (!Number.isFinite(value) || value === 0) return 2;
  return Math.min(6, Math.max(2, 1 - Math.floor(Math.log10(Math.abs(value)))));
}

function splitPair(symbol: string): { base: string; quote: string } | null {
  const parts = symbol.split("/");
  if (parts.length !== 2 || !parts[0] || !parts[1]) return null;
  return { base: parts[0], quote: parts[1] };
}

function Row({
  level,
  side,
  maxCumulative,
  priceDigits,
  sizeDigitsValue,
  onPick,
}: {
  level: DepthLevel;
  side: "bid" | "ask";
  maxCumulative: number;
  priceDigits: number;
  sizeDigitsValue: number;
  onPick?: () => void;
}) {
  const share = maxCumulative > 0 ? Math.min(1, level.cumulative / maxCumulative) : 0;
  const price = exactNumber(level.price, priceDigits, PRICE_CHARS);
  // The pick is taken on pointer-down, not on click: pressing the row also blurs the ticket's
  // symbol box, which commits a typed symbol and remounts this ladder, so by click time the row
  // under the cursor is gone and the gesture is silently swallowed.
  const picked = useRef(false);
  const cells = (
    <>
      <div
        aria-hidden
        style={{ width: `${share * 100}%` }}
        className={cn(
          "pointer-events-none absolute inset-y-0 right-0",
          side === "bid" ? "bg-bull/12" : "bg-bear/12"
        )}
      />
      <span
        className={cn(
          "relative w-[42%] text-left",
          side === "bid" ? "text-bull" : "text-bear"
        )}
      >
        {price}
      </span>
      <span className="relative w-[29%] text-right text-text-2">
        {exactNumber(level.size, sizeDigitsValue, SIZE_CHARS)}
      </span>
      <span className="relative w-[29%] text-right text-text-3">
        {exactNumber(level.cumulative, sizeDigitsValue, SIZE_CHARS)}
      </span>
    </>
  );
  const layout =
    "relative flex h-[20px] shrink-0 items-center px-2 font-mono text-[10.5px] leading-none tnum pointer-coarse:h-[28px]";

  // Without a handler the ladder is a display surface, so it must not ship dead buttons.
  if (!onPick) return <div className={layout}>{cells}</div>;

  return (
    <button
      type="button"
      data-dense="orderbook"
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
 * Live L2 order book beside the chart. Every rendered level came from a venue response; when no
 * venue answers, the panel states that instead of drawing an empty ladder that would read as
 * "no liquidity".
 *
 * `lastPrice` is the same quote the panel header already shows, so the middle row can never
 * disagree with it. Depth bars share one maximum across both sides: a book whose top level holds
 * almost all the depth would otherwise render as two full-width walls, hiding the imbalance.
 *
 * `onPickPrice` turns each row into a control. It receives the level's own price, which is also
 * the price the row prints — the caller must fill it verbatim.
 */
export function DepthLadder({
  symbol,
  lastPrice,
  change24h,
  onPickPrice,
}: {
  symbol: string;
  lastPrice: number | null;
  change24h: number | null;
  onPickPrice?: (symbol: string, price: number) => void;
}) {
  const depthQ = useDepthBook(symbol);

  const pair = splitPair(symbol);
  const book = depthQ.data;
  const healthy = book?.state === "healthy";
  const asks = healthy ? book.asks.slice(0, LEVELS) : [];
  const bids = healthy ? book.bids.slice(0, LEVELS) : [];
  const maxCumulative = Math.max(
    asks.length ? asks[asks.length - 1].cumulative : 0,
    bids.length ? bids[bids.length - 1].cumulative : 0
  );
  const priceDigits = significantPriceDigits(book?.best_bid ?? 0);
  const sizeDigitsValue = smallestSizeDecimals([...asks, ...bids].map((level) => level.size));
  const crossed = book?.reason_codes?.includes("book_crossed") ?? false;
  const fetchedAt = clockTime(book?.as_of ?? null);
  const venueAt = clockTime(book?.venue_ts ?? null);
  const ageS = book ? (Date.now() - new Date(book.as_of).getTime()) / 1000 : null;
  const stale = ageS != null && Number.isFinite(ageS) && ageS > STALE_AFTER_S;
  const pickLevel = onPickPrice
    ? (price: number) => () => onPickPrice(symbol, price)
    : undefined;

  const header = (
    <div className="flex items-center justify-between gap-2 border-b border-border px-2 py-1.5">
      <span className="rounded bg-surface px-1 py-0.5 font-mono text-[10px] font-semibold text-text-3">
        {book?.venue ? (VENUE_LABEL[book.venue] ?? book.venue) : "—"}
      </span>
      {fetchedAt && (
        <span className={cn("tnum font-mono text-[10px]", stale ? "text-warn" : "text-text-3")}>
          {stale ? "滞后 · " : "抓取于 "}
          {fetchedAt}
        </span>
      )}
    </div>
  );

  if (depthQ.isPending) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <div className="grid flex-1 place-items-center px-3 text-center text-[11px] text-text-3">
          正在读取盘口…
        </div>
      </div>
    );
  }

  if (!healthy) {
    const reason = book?.reason_codes?.[0];
    return (
      <div className="flex h-full min-h-0 flex-col">
        <div className="grid flex-1 place-items-center px-3 text-center">
          <div>
            <div className="text-[11.5px] font-semibold text-text-2">盘口不可用</div>
            <div className="mt-1 text-[10.5px] leading-relaxed text-text-3">
              {depthQ.isError
                ? "盘口接口请求失败。"
                : (reason && REASON_TEXT[reason]) ?? "盘口数据源暂不可用。"}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {header}

      <div className="flex items-center px-2 py-1 font-mono text-[10px] leading-none text-text-3">
        <span className="w-[42%]">价格{pair ? `(${pair.quote})` : ""}</span>
        <span className="w-[29%] text-right">数量{pair ? `(${pair.base})` : ""}</span>
        <span className="w-[29%] text-right">累计{pair ? `(${pair.base})` : ""}</span>
      </div>

      {/*
        `mt-auto` on an inner wrapper bottom-anchors the asks when there is spare room, so the best
        ask stays next to the mid row. `justify-end` on the scroll container itself would instead
        push any overflow above the scroll origin, where it is clipped and unreachable.
      */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <div className="mt-auto flex flex-col">
          {[...asks].reverse().map((level) => (
            <Row
              key={`a-${level.price}`}
              level={level}
              side="ask"
              maxCumulative={maxCumulative}
              priceDigits={priceDigits}
              sizeDigitsValue={sizeDigitsValue}
              onPick={pickLevel?.(level.price)}
            />
          ))}
        </div>
      </div>

      <div className="border-y border-border bg-surface/50 px-2 py-1">
        <div className="flex items-baseline gap-1.5 font-mono leading-none tnum">
          <span className="text-[10px] text-text-3">{lastPrice != null ? "最新成交" : "买卖中间价"}</span>
          <span
            className={cn(
              "text-[11px] font-semibold",
              lastPrice == null
                ? "text-text-2"
                : signedTone(change24h) === "bull"
                  ? "text-bull"
                  : signedTone(change24h) === "bear"
                    ? "text-bear"
                    : "text-text"
            )}
          >
            {lastPrice != null
              ? formatPrice(lastPrice, symbol, { withPrefix: false })
              : book.mid != null
                // One decimal beyond the tick, so the mid can never be read as the bid or the ask.
                ? exactNumber(book.mid, priceDigits + 1)
                : "—"}
          </span>
        </div>
        <div
          className={cn(
            "mt-1 font-mono text-[10px] leading-none tnum",
            crossed ? "text-warn" : "text-text-3"
          )}
        >
          {crossed
            ? "盘口交叉：最优买价 ≥ 最优卖价"
            : book.spread == null || book.spread_pct == null
              ? "价差 —"
              : `价差 ${exactNumber(book.spread, priceDigits)} · ${book.spread_pct.toFixed(
                  ratioDecimals(book.spread_pct)
                )}%`}
        </div>
        {venueAt && venueAt !== fetchedAt && (
          <div className="mt-0.5 font-mono text-[10px] leading-none text-text-3">
            交易所撮合时间 {venueAt}
          </div>
        )}
      </div>

      <div className="flex min-h-0 flex-1 flex-col justify-start overflow-y-auto">
        {bids.map((level) => (
          <Row
            key={`b-${level.price}`}
            level={level}
            side="bid"
            maxCumulative={maxCumulative}
            priceDigits={priceDigits}
            sizeDigitsValue={sizeDigitsValue}
            onPick={pickLevel?.(level.price)}
          />
        ))}
      </div>
    </div>
  );
}
