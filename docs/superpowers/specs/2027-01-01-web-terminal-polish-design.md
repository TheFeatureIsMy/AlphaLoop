# Web Terminal Polish — Exchange-Grade Layout, Empty States & Chrome (2027-01-01)

Status: Implemented in the working tree (not committed)
Scope: `web/` only. Backend, `macos-app/**`, and all strategy definitions are out of scope.

## 1. Context

The product already has a coherent VOLT terminal language (dark surface, accent lime, mono numerics,
`VoltCard` / `VoltButton` / `StatusMark` primitives). A full visual sweep of every Pro and Lite route at
1440×900 shows the remaining gap to an OKX/Binance-class terminal is **not** the component library — it is
four concrete structural problems:

| # | Problem | Evidence |
|---|---------|----------|
| P1 | **Floating chrome overlaps primary actions.** The 62px AI copilot orb is pinned bottom-right on every route and covers the order ticket's primary CTA on `/trade` and the last row of the engine-status list on `/`. | `pro_trade.png` — orb sits on top of `市价模拟开多`; `pro_.png` — orb covers the 引擎状态快照 tail. |
| P2 | **Dead space where market context belongs.** `/trade` is a 2-column layout (`1.65fr` + `370px`). With an empty ledger the left column ends at ~55% of the viewport height and the rest is an empty dotted field. There is no chart, no quote header, and no price reference next to the ticket. | `pro_trade.png` — void from y≈545 to the fold. |
| P3 | **First-run states collapse the information architecture.** `/factory` renders a single centred 320px block in a 1210×810 void; `/ai-engine` renders an unstyled one-line hint plus a button floating at the top of an empty panel. Neither explains what the surface will contain. | `pro_factory.png`, `pro_ai-engine.png`. |
| P4 | **Two names for the same dimension, and a missing one.** The `/radar` 4-metric strip prints `A · 量价扫损 / B · 盘口假墙 / C · 筹码集中 / E · 费率挤压`, while the pentagon legend next to it prints `A 量价 / B 盘口 / C 链上 / D 舆情 / E 合约`. `D_social` is absent from the strip entirely, so a "五维" model is presented as four metrics labelled A/B/C/E. | `RadarReplayStage.tsx:1150-1170` vs `radarHelpers.ts:5-11`. |

One smaller item was checked in the same sweep and **closed without a change**:

- The `/desk` opportunity table's last column (`操作`) is clipped at its card edge, but the table is
  already inside `.matrix-scroll overflow-x-auto`, so the column is reachable by horizontal scroll.
  A clipped-but-scrollable column is a minor affordance gap, not a data or layout defect, and is left
  out of scope.

> Correction: the ticker tape's partially faded leading glyph is **not** a defect — `.volt-tape-track`
> is an infinite marquee (`volt-tape-scroll`, 42s) inside a `mask-image` edge fade, so partial glyphs at
> the edges are the intended presentation. No change is made there.

## 2. Goals

1. No floating chrome may cover an interactive control or a data row on any route.
2. `/trade` must show market context (live quote + candlestick chart + timeframe) for the symbol in the
   order ticket, in the space that is currently empty.
3. Every first-run state must explain the surface it stands in for and offer the next action, without
   occupying more than the space it needs.
4. Any dimension label shown in more than one place must come from one source of truth.

### Non-goals

- No change to any strategy definition, DSL rule, parameter, preset, or strategy description copy.
- No backend endpoint, schema, or migration change.
- No design-token re-platforming (typography / radius / hex convergence is deferred to a separate spec).
- No order-book or depth ladder — no backend endpoint exists for it; adding one is out of scope.

## 3. Design principles

- **Zero-as-unknown.** A value that could not be measured renders `—`, never `0`, `false`, or a healthy
  label. This is already enforced by `web/src/lib/guardState.ts` and must hold for every new surface.
- **One source of truth per label.** If two panels describe the same thing, they must read the same
  constant, not two literals that happen to agree today.
- **Chrome yields to content.** Global overlays must measure the content they would cover and move.
- **Empty is a state, not a void.** An empty state shows what will appear, why it is empty, and the one
  next action — sized to its content, not to the viewport.

## 4. Workstreams

### W1 — Copilot orb collision avoidance (P1)

`FloatingMascotCopilot` already persists a drag position in `localStorage` and clamps it to the viewport.
It does not know about page content.

- Add a declarative opt-out: any element may set `data-fab-avoid` to mark a region the orb must not cover.
- On route change, on resize, and on a `ResizeObserver`/`MutationObserver` tick, the orb recomputes a
  default anchor. If its rect intersects any `[data-fab-avoid]` rect, it moves to the nearest free
  anchor (above the region, else left of it), then clamps to the viewport.
- A user-dragged position is respected until the route changes; the stored position is re-validated
  against the new route's avoid regions and only moved if it collides.
- Mark the `/trade` order ticket's action block and the cockpit engine-status card as avoid regions.

Acceptance: at 1440×900 and 1280×800, on every Pro and Lite route, the orb's bounding box intersects no
`[data-fab-avoid]` element and no `button`, `a`, or `input` inside one.

**As implemented.** `FloatingMascotCopilot.tsx` measures every `[data-fab-avoid]` rect, and if the
clamped preferred position overlaps one (12px gap) it picks the nearest free candidate — above the
region, left of it, or above-left — then re-clamps to the viewport; it re-measures on route change,
resize, and page mutation. Two regions are marked: the `/trade` order ticket card
(`V3ExecutionToolsPanel.tsx:278`) and the cockpit engine-status card
(`AILiteCockpitPage.tsx:1945`). The draft's "user-dragged position is respected until the route
changes" was kept as-is: a stored position is re-validated against the new route's regions.

**Superseded by a stronger rule.** The declarative opt-in was the wrong shape: two marked regions
cannot protect the hundreds of controls on nine routes, and on `/radar` the orb still sat on top of the
whole `注入组合` button. The rule is now *"a floating element must never cover an actionable
control"*, enforced without any per-page opt-in:

- `collectAvoidRects` measures every `[data-fab-avoid]` region **and** every element matching
  `FAB_CONTROL_SELECTOR` (`button`, `a[href]`, `input`, `select`, `textarea`, `[role=button]`,
  `[role=tab]`, `[role=menuitem]`, `[role=switch]`, `[role=checkbox]`), skipping the orb's own
  subtree (`[data-fab-self]`), zero-size rects, off-viewport rects and `pointer-events: none`.
- `coveredFraction` scores a candidate by the sum over rects of `min(1, coveredArea / rectArea)`,
  with each rect inflated by `FAB_AVOID_GAP / 2`. Minimising a fraction rather than requiring zero
  means a 2px sliver on the edge of a large card no longer forces a relocation. *(Superseded below —
  a sliver now costs real harm.)*
- `resolveFabPosition` keeps the anchor when its score is 0, otherwise searches a 12px grid inside
  `FAB_SEARCH_RADIUS = 320` of the anchor and takes the strictly-least-harmful cell, tie-broken by
  distance. Bounding the search is what keeps the orb from teleporting into the middle of the page.
- The user's chosen anchor (`homePos`, persisted on drag) is separated from the resolved position
  (`fabPos`), so the orb returns home whenever the anchor is free, and a 450ms cooldown stops it
  flickering between two near-equal cells.

**Superseded again — strict harm, a wide fallback, and the orb's own pill.** The fraction-only score
still let the orb graze a control's edge, which reads as a covered button to a user. The scoring and
search are now:

- **Any overlap costs real harm.** `coveredFraction` adds `1 + min(1, covered / area)` per rect that
  is touched at all, so no amount of grazing is ever "free": a clean spot always beats an overlapping
  one, and among overlapping spots the orb still prefers grazing a big surface over swallowing a
  small control.
- **Distance only breaks ties.** A candidate scores `harm + dist / FAB_DISTANCE_PENALTY_DIVISOR`
  (`1500`), so any clean spot within 1500px outranks any spot that hides something, and the orb still
  takes the nearest clean spot.
- **Two search radii.** The near search is 320px on a 12px grid; only when it finds no zero-harm cell
  does a wide search run — 720px on a 24px grid — and the better of the two wins on the same score.
  Candidate rects are pre-filtered to those within `FAB_SEARCH_RADIUS_WIDE + FAB_SIZE` of the anchor,
  which bounds the work on a page with hundreds of controls. The wide radius has to reach the nearest
  free gap on the densest route: on `/settings` at 1440×1000 the whole bottom-right region is a grid of
  clickable cards (no clean cell exists for x ≥ 1160 or y ≥ 648) and the closest clean cell is 569px
  from the anchor, so a 560px cap left the orb grazing a card's corner. The cost of that reach is
  accepted: on such a route the orb parks over the nearest free gap — mid-page on `/settings` — rather
  than covering a control, and it returns to its corner the moment the corner is free again.
- **The orb's own expanded pill is part of its shape.** `pillRef`'s rect is passed into
  `resolveFabPosition` as an extra `RelRect`, so an open copilot pill cannot cover a control either —
  only the 62px circle used to be measured.
- **A third opt-in region.** The order ticket's notional / required-margin / estimated-liquidation
  summary block (`V3ExecutionToolsPanel.tsx:591`) is `data-fab-avoid`: it is data, not a control, so
  the automatic selector cannot see it, and it sits directly above the submit button where the orb
  lands. The ticket card itself (`V3ExecutionToolsPanel.tsx:319`) and the cockpit engine-status card
  (`AILiteCockpitPage.tsx:1945`) remain marked.
- **More re-measure triggers.** Besides route change, resize and a body `MutationObserver`, the orb
  now re-resolves on scroll (capture phase) and on three post-settle timers (400 / 1200 / 3000 ms),
  because async data shifts the layout after the route settles.

Verified in a browser on every route at **1440×1000 and 1280×800** — 10 Pro routes (the 9 nav routes
plus `/risk`) and the 4 Lite routes: each reports zero touched controls and zero touched
`[data-fab-avoid]` regions, measured with the resolver's own rules (same selector, same 6px inflation,
orb shape de-duplicated). The earlier "3 routes cover at most 4% of one large control's edge" result is
superseded. Two earlier attempts were **reverted** and are recorded
here so they are not retried: an unbounded whole-viewport search (the orb landed mid-page over body
text on `/settings` *while nearer clean cells existed*) and label avoidance via `TreeWalker` (labels are
everywhere, so the orb wandered and coverage got worse). The wide search that replaced them differs in
exactly that respect — it widens only when the corner region has **no** clean cell at all, and then
takes the nearest one.

### W2 — `/trade` market context panel (P2)

Add a `MarketContextPanel` above the positions card in the left column of
`ExecutionCenterPage`'s `xl:grid-cols-[minmax(0,1.65fr)_370px]` layout.

- **Quote header**: symbol, last price from `useMarketTickStream` gated by `isTickFresh`, 24h change,
  24h high/low/turnover. A stale or absent tick renders `—` with a `报价滞后` / `暂无报价` marker — never
  the last known price presented as live.
- **Chart**: `DeskChart` fed by `/api/v2/trace/candles?symbol=&timeframe=&limit=`, with a last-price line
  when a fresh tick exists.
- **Timeframe switch**: `1m / 5m / 15m / 1h / 4h / 1d`, persisted in the URL (`?tf=`) so a reload keeps it.
- **Symbol binding**: the panel reads the same symbol as `QuickOrderTicketCard` (URL `?symbol=` →
  `activeSymbol` → `BTC/USDT`), so the chart and the ticket can never disagree.
- Empty/failure states: no candles → compact "暂无 K 线数据" row, not a full-height void.

Acceptance: with an empty ledger at 1440×900, `/trade` has no empty region taller than 120px below the
positions card; the chart and the ticket show the same symbol.

**As implemented** (`features/execution/MarketContextPanel.tsx`):

- The symbol comes from `useActiveContext().activeSymbol` — the same value the ticket publishes to —
  so the chart and the ticket cannot name different symbols.
- The timeframe lives in the URL (`?tf=`, default `15m`, 300 bars, 15s refetch).
- `keepPreviousData` is on, but the previous key's bars are **not** rendered while the new key loads:
  showing them would attribute another symbol's or timeframe's prices to this one.
- The quote header is tri-state — `实时报价` / `报价滞后` / `暂无报价` — and every quote figure
  (last price, 24h change, 24h turnover) is read only from a tick that passes `isTickFresh`.
- 24h high/low/amplitude are computed **only** when the loaded window really spans 24h; otherwise they
  render `—` with an explicit "当前 K 线窗口不足 24 小时，24h 高低不可测" line. A 300-bar 1m window is
  5h, so this is the normal case at short timeframes and must not be presented as a 24h range.
- Deviation from the draft: no last-price line is drawn on the chart. `DeskChart` takes candles, volume
  and a series key only; adding an overlay would mean extending the chart primitive, which is outside
  this spec's scope. The live last price is already in the quote header directly above the chart.

### W3 — First-run states (P3)

**`/factory`** — replace the full-viewport empty state with a two-part first-run surface:
1. A compact hero: what the workshop produces, and the three entry actions that already exist
   (`新建策略`, `AI 生成策略`, `浏览蓝图库`).
2. A blueprint gallery: the same preset cards the blueprint library renders, presented as previewable
   starting points. Cards must be real presets read from the existing source — no invented strategy
   data, and no edits to any preset.

**`/ai-engine`** — replace the unstyled hint with a role roster preview: the 9 standard roles as a card
grid in their not-yet-initialised state, each showing its responsibility, plus the existing
`一键初始化 9 席编队` action. The right-hand detail pane keeps its "select a role" state but is sized to
the roster instead of the viewport.

Acceptance: neither route has an empty region taller than 200px at 1440×900; every action on both
routes is the action that already exists today.

**As implemented.** `/factory` (`StrategyWorkspacePage.tsx`) opens with a compact hero plus a
`策略蓝图库` gallery whose cards are the real presets, cloned — never edited — by the existing action.
`/ai-engine` (`AgentPlatformPage.tsx`) shows the role roster in its not-yet-initialised state. Its
primary action reads `一键初始化标准编队` while the preset count is unknown and
`一键初始化 {n} 席编队` once it is known, so the page never states a headcount it has not loaded.

### W4 — `/radar` dimension consistency (P4)

- Delete the four hand-written labels in the metric strip and render all five `LAYER_LABELS` entries.
- Resolve each strip value through the same `layerValues` array the pentagon uses, so the strip and the
  pentagon cannot disagree.
- Keep the per-dimension hint bands, keyed by layer key.
- `E_cross_market` is labelled `E 合约` by `LAYER_LABELS`; the strip must use that label, not
  `费率挤压`.

Acceptance: the strip shows exactly A/B/C/D/E with the same labels and the same numbers as the pentagon
legend.

**As implemented.** `RadarReplayStage.tsx` derives one `layerValues` array from
`Object.entries(LAYER_LABELS)` and feeds both the pentagon and the metric strip from it, so the two
cannot drift. The reading bands stay keyed by layer key.

## 5. Verification

- `npx tsc -b --force` clean.
- `npm run build` clean.
- Playwright screenshots of every Pro and Lite route at 1440×900, re-captured after the change, compared
  against the evidence images in §1.
- No strategy definition is touched. `git diff --stat` must show no path under
  `freqtrade/user_data/strategies/**`, and none of `adaptive_dna_v3_engine.py`,
  `apex_monster_engine.py`, `macro_donchian_cta_engine.py`, `market_neutral_mom_engine.py`,
  `strategy_presets.py`, `workshop_preset_seed.py`, `shadow_strategy_generator.py`,
  `shadow_strategy_validation.py`, or `live_dsl_runner.py` under `backend/app/services/`. The
  blueprint gallery in W3 reads the existing presets and clones them; it edits none of them.

## 6. Rollout order

W1 → W4 → W2 → W3. W1 and W4 are low-risk and unblock the screenshots needed to judge W2/W3.

A W5 (chrome / table overflow) was drafted and then **removed rather than implemented**: both of its
problems turned out not to be defects. The ticker tape's clipped leading glyph is the intended
`mask-image` edge fade of an infinite marquee, and the `/desk` table's clipped `操作` column is
reachable by horizontal scroll inside `.matrix-scroll`. Both are recorded in §1.
