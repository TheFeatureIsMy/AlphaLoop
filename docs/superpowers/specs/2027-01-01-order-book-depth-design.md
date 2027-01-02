# Order-book depth ladder (2027-01-01)

Extends `2027-01-01-web-terminal-polish-design.md` (W1–W4) and
`2027-01-01-desk-density-and-zero-honesty-design.md` (W6-1..W6-10).

Scope: the one signature element an exchange terminal is judged by that `/trade` still lacks —
a live L2 order book beside the chart.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, and the `volume_ratio` computation. No strategy definition,
rule, parameter or copy changes in this spec. `macos-app/**` is owned by another session.

---

## 1. Finding

| # | Route | Defect | Class |
|---|-------|--------|-------|
| W7-1 | `/trade` | The trading terminal shows a quote, a candle chart and an order ticket, but **no order book**. A user cannot see resting liquidity at any price, so the ticket's limit price is chosen blind. OKX and Binance both put the book next to the chart as a primary surface. | IA |
| W7-2 | `/trade` | Placing a live book beside the chart exposed that `/api/v2/trace/candles` cached crypto klines for 30s while the book refreshes every 2s, so the bar close and the book mid visibly disagreed (measured: `49,228.98` vs `49,211.135`). Fetched back-to-back from Binance the two agree to `0.01`, so the gap was staleness, not a wrong number — but a 45s-old chart next to a live book invites misreading. | Freshness |
| W7-5 | `/trade` | At a fine tick the size and cumulative cells ran into each other (`0.000000120.00000012`), a three-level book stretched three rows across the whole panel, and the chart legend printed over the price axis. | Legibility |

### 1.1 What already exists (verified, not assumed)

- `backend/app/services/manipulation/live_adapters.py:192` `LiveOrderbookAdapter` fetches **real**
  keyless L2 depth via `ex.fetch_order_book(symbol, limit=20)` on binance → okx → bitget
  (`:219-241`), but `_analyze_orderbook_levels` (`:114`) collapses it to ten aggregates and the
  raw `bids`/`asks` are **discarded**. No router exposes depth.
- `backend/app/services/manipulation/orderbook_adapter.py:34` `MockOrderbookAdapter` builds levels
  from `random.uniform(...)` — **synthetic**. `backend/app/services/providers/categories/market_data/orderbook.py:19`
  `OrderbookProvider` is a **ping-only stub** despite its docstring.
  **Neither may be used as a data source for a user-facing surface.**

**Consequence:** the gap is plumbing only. Real depth is reachable without inventing anything.

---

## 2. Non-negotiable honesty rules

1. **Levels are never synthesized.** Every `[price, size]` pair rendered must have come from a
   venue response. No interpolation, no padding to fill `limit`, no fallback ladder.
2. **Unavailable is a state, not an empty book.** When no venue answers, the response carries
   `state: "data_source_unavailable"` plus `reason_codes`, and every derived number is `null`.
   An empty `bids`/`asks` array under `state: "healthy"` would read as "no liquidity" — which is a
   different and false claim.
3. **`as_of` is our fetch time, and is labelled as such.** Binance's `lastUpdateId` is a monotonic
   sequence number, **not** a timestamp; it is exposed as `book_sequence` and never formatted as a
   time. Presenting a sequence id as a clock is a fabricated time.
4. **A crossed book is reported, not smoothed.** If `best_bid >= best_ask` the response carries
   `reason_codes: ["book_crossed"]`; the UI must not silently display the negative spread as a
   normal one.
5. **Equity symbols have no L2 source.** They return `state: "data_source_unavailable"` with
   `reason_codes: ["equity_depth_unsupported"]`. No proxy ladder from the candle feed.
6. **A size that rounds to zero must not be printed as zero.** Quantity decimals are derived from
   the smallest non-zero size in the book so `0.00011 BTC` never renders as `0.00`.
7. **No printed number may be a rounded neighbour of the value it stands for.** `minDigits` aligns
   a column; it is never a rounding ceiling. A level resting at `0.000001234` printed as
   `0.00000123` claims liquidity at a price that is not in the book, and a `4e-9` spread printed at
   the tick precision prints `0.00` and claims a free market. Prices, sizes, cumulative depth and
   the spread are therefore formatted with a **floor** of `minDigits` and a **ceiling** high enough
   that the printed text parses back to the number the venue sent.
8. **A picked price is the price that was read.** Clicking a level fills the order ticket with
   `level.price` — the same value the row prints — never a re-derived, re-rounded or re-quoted
   number. The ticket may not adjust it to a tick size, a symbol's precision or a rounding mode.

---

## 2.1 W7-3 — the book is an input, not a picture

| # | Route | Defect | Class |
|---|-------|--------|-------|
| W7-3 | `/trade` | The ladder shipped as read-only. A book you cannot click is decoration: the limit price still has to be typed by hand, so the resting liquidity the panel works to surface never reaches the order. Both OKX and Binance fill the ticket from the book. | Interaction |
| W7-4 | `/trade` | Row prices, sizes and the spread were printed at a fixed decimal floor/cap. At a tick finer than the derived precision a level rendered at its **rounded neighbour**, and a sub-tick spread rendered as `0.00` — two numbers that describe a market that does not exist. | Data honesty |

### 2.1.1 Wiring

`ExecutionCenterPage` owns one `pickedLevel` (`{ seq, symbol, price }`) and hands it to both sides:

- `MarketContextPanel` → `DepthLadder` receives `onPickPrice(symbol, price)`.
- `QuickOrderTicketCard` receives `pickedLevel` and applies it **once**, in an effect keyed on
  `seq`. `seq` matters: re-rendering must not re-apply a pick, and two clicks on the same price
  must both register.
- The row picks on **pointer-down**, not on click. Pressing a row also blurs the ticket's symbol
  box, which commits a typed symbol and remounts the ladder — by click time the row under the
  cursor no longer exists and the gesture is silently swallowed. `onClick` stays for keyboard
  activation, guarded by a per-row flag so a pointer gesture does not pick twice.
- Applying a pick sets `orderType = "limit"` and `limitPrice = String(price)`. `String()` is the
  shortest round-trip representation of the double, so the ticket's price is the venue's price.

### 2.1.2 Guards

- **Symbol guard.** The ladder is drawn for `activeSymbol`; the ticket's symbol box is editable and
  commits on blur/Enter. In the window where the two differ, a pick belongs to a symbol the ticket
  is not trading. Filling it would attribute one market's price to another, so the ticket refuses
  and says so. Pressing the row is what commits the typed symbol, so this is the ordinary outcome
  of clicking the book with a half-typed symbol: the market switches and the pick is refused with
  an explanation, instead of the row vanishing under the cursor and the click doing nothing.
  The pick is consumed either way — a later symbol change must never retroactively fill a price
  the user did not choose for that symbol.
- **No retroactive fill.** A consumed pick is never re-applied when the ticket's symbol, side or
  quantity changes afterwards.
- **Stale books stay clickable but stay labelled.** A book older than 12s already renders `滞后`;
  the row is still the venue's own level, so the click is honest. The header warning is what makes
  it honest, not a disabled control.
- **A crossed book stays clickable.** Its levels are real resting quotes and the middle band says
  the book is crossed.

### 2.1.3 Read-only use

`onPickPrice` is optional. Without it the rows render as `div`s, so the ladder can be embedded as a
pure display surface without shipping dead buttons.

---

## 2.2 W7-5 — the ladder must stay readable at any magnitude

- **A column has a width budget.** A number wider than its column falls back to the shortest
  round-trip exponential (`1.235e-10`) instead of being truncated into its neighbour: a truncated
  number misstates the level, an exponential does not. Budgets are 14 characters for the price and
  10 for size and cumulative, inside a 264px ladder.
- **Rows have a maximum height.** A row grows to at most 20px and shrinks when the book is deep,
  so a three-level book renders three normal rows beside the spread band instead of three 130px
  slabs.
- **The legend stops before the price scale.** `DeskChart`'s legend is inset 84px from the right
  edge, so it wraps instead of printing over the axis labels.

---

## 3. Backend

New `backend/app/routers/depth.py`, registered in `app/main.py`:

```
GET /api/v2/markets/depth?symbol=BTC/USDT&limit=20
```

`/api/v2/markets` is unused today (the existing markets router is `/api/markets` and ends in a
`/{market_id}` catch-all), so the new prefix cannot collide.

### 3.1 Response

```json
{
  "symbol": "BTC/USDT",
  "state": "healthy",
  "reason_codes": [],
  "venue": "binance",
  "as_of": "2027-01-01T21:00:00+00:00",
  "book_sequence": 106360538689,
  "bids": [{ "price": 49257.51, "size": 5.98755, "cumulative": 5.98755 }],
  "asks": [{ "price": 49257.52, "size": 5.8687, "cumulative": 5.8687 }],
  "best_bid": 49257.51,
  "best_ask": 49257.52,
  "mid": 49257.515,
  "spread": 0.01,
  "spread_pct": 0.00002
}
```

- `limit` is clamped to `[5, 50]`; the default is `20`.
- Levels are sorted server-side — **bids descending, asks ascending** — regardless of what the
  venue returned, so the UI can never depend on a venue's ordering.
- `cumulative` is the running sum from the best level outward, computed once on the server.
- **Derived quantities are computed in decimal, not float.** `cumulative`, `spread`, `mid` and
  `spread_pct` are accumulated from `Decimal(repr(x))` of each parsed venue number, so the payload
  carries the venue's own decimal. Float arithmetic publishes `4.000000000000089e-09` for a `4e-09`
  spread and `3.5999999999999994e-07` for a `3.6e-07` cumulative — numbers the venue never sent,
  which a client that prints what it received (§2.7) would show to the user.
- A level whose price or size parses to a non-finite number is dropped. `1e999` parses to `inf`,
  passes a `> 0` test, and then poisons every derived number in the book.
- `spread`, `spread_pct` and `mid` are `null` unless **both** sides are non-empty. They are never
  `0` as a stand-in for "unknown".
- Cached for **2 seconds** per `(symbol, limit)`. A 30-second cache would present a stale book as
  live; the venue snapshot is only as good as its age.

### 3.3 W7-2 — chart freshness beside a live book

`/api/v2/trace/candles` cached crypto klines for 30s. The trade page now polls it every 10s, so
worst-case staleness was 45s. The crypto TTL is now **10s** (`_KLINE_TTL_CRYPTO_S`); equities keep
30s (`_KLINE_TTL_EQUITY_S`) because they are never shown next to a book and their upstream is a
heavier public endpoint. Worst case is now 20s.

A bar close and a book mid remain different quantities — one is the last trade of a 15m bar, the
other the midpoint of resting quotes — so they will still differ during a move. The chart's time
axis carries the bar time, and the middle band of the ladder labels which quantity it prints.

### 3.2 Venue chain

Public, keyless, in order: Binance `/api/v3/depth`, Bitget `/api/v2/spot/market/orderbook`,
OKX `/api/v5/market/books`. `venue` names the venue that actually answered, so the UI can
attribute the book instead of implying a single canonical market.

Verified reachable from this environment: Binance. Bitget resets the connection and OKX times out
here, which is exactly why the chain exists and why the unavailable state must be honest.

---

## 4. Web

New `web/src/components/desk/DepthLadder.tsx`, rendered inside `MarketContextPanel` beside
`DeskChart` in a `xl:grid-cols-[minmax(0,1fr)_264px]` row. The order ticket keeps the right rail;
the book does not displace it.

- Header: `盘口 · {venue}` and `抓取于 HH:MM:SS` — the fetch time, labelled.
- Columns: `价格` / `数量` / `累计`, in the pair's quote and base units.
- Asks descend from the top so the **best ask sits directly above the spread row**; bids descend
  from the spread row downward. This is the Binance/OKX convention.
- The middle band shows the **last price already displayed in the panel header** — one source of
  truth — labelled `最新成交` and coloured by `signedTone(change24h)`. When the ticker stream is not
  running it falls back to the book `mid`, labelled `买卖中间价` and printed one decimal beyond the
  tick. An unlabelled number here would be ambiguous: at a 2-decimal tick the mid of a `0.01`
  spread rounds onto the ask price, so printing it as if it were the last price would look like the
  ask had been mistaken for the mid.
- Depth bars share **one maximum across both sides**, so a bar reads as "cumulative depth relative
  to the deeper side" and the bid/ask imbalance is visible at a glance. Per-side normalisation was
  implemented first and rejected: when the top level holds ~99% of a side's displayed depth (as it
  does on `BTC/USDT`), both sides render as full-width walls and the imbalance disappears.
- Bar colours use `bg-bull` / `bg-bear`, which the theme already swaps for CN 红涨绿跌 polarity —
  no polarity branch in the component.
- Unavailable / crossed / stale each render an explicit statement. No empty ladder is ever drawn.
- Quantity decimals come from the smallest non-zero size in the rendered book (§2.6), and every
  numeric cell is printed with a decimal **floor** for alignment and a ceiling high enough that
  nothing is ever rounded (§2.7).
- Spread percent uses adaptive precision (`ratioDecimals`) so a `0.00002%` spread never prints as
  `0.00%` and claims the book is free of spread. The absolute spread follows §2.7 for the same
  reason.
- With `onPickPrice` supplied, each row is a `button` labelled `填入限价 {price}`; without it, each
  row is a `div` (§2.1.3). A clickable row shows a hover surface and a focus ring, and its printed
  price is the exact value the click passes to the ticket (§2.8).
- Column budgets and the row-height cap are §2.2: a cell that would overrun its column prints the
  shortest round-trip exponential, and a row never grows past 20px.

---

## 5. Verification

1. `cd web && npx tsc -b --force` — clean.
2. `npm run build` — clean.
3. Playwright on `/trade`: the ladder must show either real levels with a named venue, or the
   unavailable statement. Assert the absence of any ladder rendered with `state` unavailable, and
   the absence of a `0.00` quantity for a non-zero level.
4. `curl` the route directly and assert `state` / `reason_codes` / null-derived-number behaviour
   for a delisted symbol and for an equity symbol.
5. Playwright click-to-fill: click one ladder row and assert the ticket switched to `限价挂单` and
   its limit price equals the **exact** level price — never a rounded or re-derived one. Click a row
   while the ticket's symbol box names a different symbol and assert nothing is filled.
6. Assert no printed number is a rounded neighbour: parse each rendered price/size cell back to a
   number and compare it to the level it stands for.
7. Assert legibility (§2.2): no two cells in a row overlap, no cell overruns its row, no row is
   taller than 20px, and a book whose cells exceed the column budget prints exponentials that
   parse back to the level.
8. Frozen-path audit: `git diff --stat` shows no change under `freqtrade/**`, no strategy engine,
   preset, DSL or strategy-copy file, and no `volume_ratio` computation.

## 6. iOS handoff

None. The new route is additive; no existing response shape changes, so no Swift decoding is
affected.
