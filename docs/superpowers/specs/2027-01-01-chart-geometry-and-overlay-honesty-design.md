# Chart geometry & overlay honesty (2027-01-01)

Status: Implemented in the working tree (not committed)

Extends `2027-01-01-web-live-data-polish-design.md` (W9) and
`2027-01-01-risk-data-honesty-design.md` (D1–D13).

Scope: every lightweight-charts surface — `DeskChart`, `ChainReplay` (the 成交溯源 drawer on
`/trade`), `EquityChartV5`, `TradeReplayDrawer`, `RadarReplayStage` — plus the trade-trace
drawer's own status rows.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, `STARTER_TEMPLATES`, and the `volume_ratio` computation. No strategy
definition, rule, parameter or copy changes in this spec. `macos-app/**` is not edited.

---

## 1. Findings

| # | Surface | Defect | Class |
|---|---------|--------|-------|
| C1 | every chart | The newest time label was drawn half-cut at the plot edge (`2027:` instead of `2027年`) because a corner tick is centred on the canvas edge, and a bar-count right offset collapsed once bars were a few pixels wide — 4 bars ≈ 8px at 2px/bar. | Display |
| C2 | `DeskChart`, `ChainReplay` | A price-line **title** is drawn inside the plot, flush against the price axis, so `当前监控价 2.5825` covered the newest bars — the ones a trader reads. | Display |
| C3 | `DeskChart`, `ChainReplay` | `timeScale().scrollToRealTime()` ignores `rightOffsetPixels` and animates to `rightOffset` (0), pushing the newest bar and its label into the price axis. Measured: gap **11.2px** after the call vs **50.5px** before it. The library already anchors a streaming append without any call. | Display |
| C4 | every chart | Axis tick labels came from the library default and therefore from the **browser locale** — an en-US client printed `25 / Jan / 2027` for a Chinese terminal. | Display |
| C5 | every chart | The **crosshair** time label used a different formatter from the axis, printing `01 1月 '27` next to an axis reading `2027年`, and also followed the browser locale. | Display |
| C6 | `ChainReplay` | The chart was created in an effect keyed on `node` while the data effect depended only on props. On mount `node` is null, so the data effect bailed out on the null series; `setNode` then re-ran only the create effect. **A chart that mounted with data already available drew nothing** — no candles, no price axis, no time axis. Invisible to `tsc`, invisible to E2E, invisible on the page until the drawer was opened. | **Data** |
| C7 | `ChainReplay` | The four status rows were drawn over the plot at `right-8`, covering the price-scale labels and the newest bars. | Display |
| C8 | `ChainReplay` | An explicit last-price line duplicated the series' own last-value line, producing two axis labels at the same price. | Display |
| C9 | `ChainReplay` | With the strategy board answering `503`, the UI still claimed facts: eyebrow `LIVE · RUNNING · 5分`, rows `未过线` / `模拟撮合` / `无委托`. An unavailable source was rendered as a measured state. | **Data** |
| C10 | `ChainReplay` | `/api/v2/trace/live` publishes **5m only**, but its RSI, decision text and signal markers were applied to whatever timeframe the user selected — a 5m signal was snapped onto a 15m bar. | **Data** |
| C11 | `ChainReplay` | The candles query used `staleTime: Infinity`, so a "live" chart never re-read its series; only the last bar was patched by the tick. | **Data** |
| C12 | `ChainReplay` | `applyTick` appended a synthetic bar for **any** future `bar_time`. A book that is behind, or a skewed clock, therefore drew a fabricated gap with a flat zero-volume bar in it. | **Data** |
| C13 | `ChainReplay` | The HUD pair was taken from the strategy board (or hardcoded), not from the series actually drawn. | Display |
| C14 | `DeskChart` (symbol drawer) | lightweight-charts **stacks** price-line axis labels that would collide, so a label can sit far from its own line, and each label paints over the regular axis ticks beneath it. With 5 structure zones the drawer drew 13 labels: `52000.00` and `47800.00` were half-covered and two labels claimed prices that belonged to no visible line. | Display |
| C15 | `DeskChart` | The legend rendered **one chip per price line**. Ten zone edges share four names, so the drawer drew 12 chips of which only 4 identified anything, and the legend wrapped to three rows over the top of the plot. | Display |
| C16 | `SymbolChartDrawer` | The subtitle claimed `蓝实线 = 模拟入场 · 箭头 = 异动阶段`. The entry line is lime (`#d8ff3d`, cyber `#00ff9d`) and the markers are drawn by the library in the theme's up/down colours — the caption named a colour the code never draws. | Display |

## 2. C1–C3 — the newest bar and its label must be whole

`rightPriceScale.entireTextOnly: true` keeps a corner price tick whole; `timeScale.fixLeftEdge: true`
lets the library pull the first time label into view. The right inset is expressed in **pixels**
(`rightOffsetPixels: 48`) because a bar-count offset collapses as soon as bars are a few pixels
wide.

Price lines are created with `title: ""` and `axisLabelVisible: pl.axisLabel !== false`: the axis keeps
the value, the name moves into the legend (`DeskChart`) or the HUD (`ChainReplay`). A line whose price
is already printed elsewhere opts out of the axis label — see §9. Verified in the browser:
`/radar` newest candle sits 50–51px from the price scale, stable over 24s of live appends.

`scrollToRealTime()` is no longer called anywhere. Deterministic library test
(`rightOffsetPixels: 48`, `fixLeftEdge: true`, 100 bars):

| step | gap to price axis |
|------|-------------------|
| after `fitContent()` | 50.48px |
| after a streaming append (no call) | 50.48px |
| after a sliding window (no call) | 50.48px |
| after zoom via `applyOptions({barSpacing: 20})` | 59.00px |
| **after `scrollToRealTime()`** | **11.02px** |
| after re-applying `rightOffsetPixels` | 59.00px |

## 3. C4–C5 — chart time labels never depend on the browser locale

`lib/format.ts` owns both labels:

- `formatChartTickMark(time, tickMarkType)` — `N年` / `N月` / `N日` / `HH:mm` / `HH:mm:ss`,
  reading UTC components the way the library does. Returns `null` for a time shape it does not own
  so the library default is used instead of a guess.
- `formatChartCrosshairTime(time)` — `2027-01-01 09:30` (`:ss` only when the bar carries seconds),
  date-only for a business-day or `YYYY-MM-DD` shape, `""` for a shape it does not own.

Both are wired through `localization.timeFormatter` / `timeScale.tickMarkFormatter` on
`DeskChart`, `ChainReplay` and `EquityChartV5`. Measured in the browser: desk crosshair
`2026-12-30 21:45`, drawer crosshair `2026-12-31 22:35`, both beside an axis reading `29日 / 30日 /
2027年`.

## 4. C6 — a chart that mounts with data must draw it

`PriceChart` now bumps an `epoch` state when the chart instance is created, and the data and
callout effects depend on it — the same guard `DeskChart` already had. Before: the drawer's pane
carried no candles and no axis at all. After: ink 42 783px, newest candle 52px from the price
scale, both axes labelled.

The general rule this adds to the honesty set: **an effect that fills an imperative instance must
depend on the instance's readiness, not only on its props.**

## 5. C7–C8 — nothing is drawn over the price scale

The status rows moved out of the plot into a footer strip below it
(`section` → chart area `flex-1` + `footer`). Measured: `paneBottom 751` < `footerTop 780`. The
explicit last-price line was deleted; the series' own last-value line and axis label remain, so the
axis shows one label per price.

## 6. C9–C13 — the trace drawer states only what it measured

- **C9** — with no board, the eyebrow reads `5分 行情 · 策略状态未知`, the note reads
  `策略看板离线，状态未知`, and all four rows read `—`. No row claims a decision, an execution
  venue or an order state it did not receive.
- **C10** — `board = data && data.timeframe === tf ? data : null`. RSI, decision, strategy text,
  open trades and signal markers all come from `board`. On another timeframe the markers are not
  drawn, the rows read `—` and the note says `策略看板只提供 5分`. Markers are matched by exact bar
  time; the old slot-snapping (which could move a signal onto a neighbouring bar) is gone.
- **C11** — the candles query is `staleTime: 30_000`, `refetchInterval: 60_000`, and a refetch
  replaces the series instead of merging a possibly stale tick close over a fresher exchange bar.
- **C12** — `applyTick(candles, tick, seconds)` appends a bar only when
  `tick.bar_time - last.time === seconds`. A tick stamped further ahead (stale book, skewed clock)
  is ignored by the series rather than drawn as a fabricated gap.
- **C13** — the HUD pair comes from the candles response's `symbol`, i.e. the series actually
  drawn.

## 7. Verification

- `web/src/lib/__tests__/format.test.ts` — crosshair formatter: numeric, date-only string,
  business-day, and the shapes it must refuse. `npm run test:unit` → **38 passed, 0 failed**.
- `npx tsc -b --force`, `npm run build`, `npm run test:e2e` (4 passed) clean.
- Browser probes against the dev stack (1440×900):
  - drawer 5m: `rows: 信号— 判断— 执行— 下单—`, eyebrow `5分 行情 · 策略状态未知`,
    HUD `BTC / USDT 49,224.78`, pane 690×630, newest candle 52px from the price scale,
    `footerTop 780 > paneBottom 751`.
  - drawer 15m: eyebrow `15分 行情 · 策略状态未知`, chart redrawn, no markers.
  - crosshair labels on `/trade` desk chart and drawer: `2026-12-30 21:45` / `2026-12-31 22:35`.
  - `/radar`: newest candle 50–51px from the price scale, stable over 24s; legend chips
    `区间高点 / 区间低点 / 当前监控价` with correct colour and dash style.

## 8. Deferred

- The TradingView attribution logo is left enabled in `ChainReplay` (the library default) even
  though it overlaps the oldest volume bars; removing an attribution is a licensing decision, not
  a layout one.
- `EquityChartV5` uses `fixRightEdge: true`, so its newest label cannot clip, but it also cannot
  scroll past the last bar. Not changed here.

## 9. C14–C16 — an axis label must sit on its own line, and a legend must identify something

`DeskPriceLine` gained `axisLabel?: boolean`; `DeskChart` passes
`axisLabelVisible: pl.axisLabel !== false`. `CombatTerminalPage` marks the ten structure-zone edges
`axisLabel: false`, because the zone table under the chart already prints each band as
`price_bottom — price_top`; the entry and stop lines keep their labels, since the drawer prints
those prices nowhere else.

Two rules this adds to the honesty set:

- **A price-line axis label the library stacks away from its own line, and which paints over the
  axis ticks, must not be drawn for a line whose price is listed elsewhere.**
- **A legend chip that repeats a name identifies nothing.** `DeskChart` now renders one chip per
  distinct `title | color | style` instead of one per line.

`SymbolChartDrawer`'s subtitle names only the colours the code actually draws and points at the
legend for the rest:

```
红虚线 = 买方支撑 · 绿虚线 = 卖方压力 · 入场/止损与异动标记见图中图例   (CN polarity)
绿虚线 = 买方支撑 · 红虚线 = 卖方压力 · 入场/止损与异动标记见图中图例   (default)
```

Measured in the browser after the change (`/desk?drawer=chart&symbol=BTC/USDT`, 1440×900 @2x):
legend container `[834,361,497,23]` with 12 children (was `[834,361,497,36]` with 18), reading
`开 高 低 收 本根涨跌 量` on one row and `支撑上沿 / 支撑下沿 / 压力上沿 / 压力下沿 / 模拟入场 /
模拟止损` on the second; the price axis carries only the series' own last-value label plus the
entry and stop labels, and every regular tick (`52500.00 … 47500.00`) is readable again.
