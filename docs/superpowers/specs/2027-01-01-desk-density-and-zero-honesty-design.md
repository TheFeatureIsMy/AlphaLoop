# Desk density & zero-honesty polish (2027-01-01)

Supersedes: nothing. Extends `2027-01-01-web-terminal-polish-design.md` (W1–W4) and
`2027-01-01-risk-data-honesty-design.md` (D1–D11).

Scope: the full-route sweep of all 10 Pro routes and 3 Lite routes at 1440×900.
Every item below is backed by a captured screenshot in `/tmp/alphaloop-shots/`.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, and the `volume_ratio` computation. No strategy definition,
rule, parameter or copy changes in this spec.

---

## 1. Findings

| # | Route | Defect | Class |
|---|-------|--------|-------|
| W6-1 | `/desk` | The first-run onboarding banner is ~240px tall and full width, so the core `全市场 · 因子机会池` table starts at y≈640 — below the fold at 1440×900. | IA |
| W6-2 | sidebar (all routes) | The paper-account card renders `可用 $100,000` on the left and a bare `$0.00` on the right with **no label**. An unlabeled figure cannot be read. | Display |
| W6-3 | `/ai-engine` | `一键初始化 9 席编队` appears twice — left rail (y≈248) and right pane header (y≈207) — both bound to the same `handleSyncPresets`. | IA |
| W6-4 | `/trade?tab=review` | With exactly one equity snapshot the chart renders a ~220px void containing a single dot and `区间 $100,000 — $100,000`. A one-point series is not a curve. | Display |
| W6-5 | `/trade?tab=review` | Header stats use `sum?.x ?? 0`, so before the payload lands the panel shows `$0 / +$0.00 / 0.00% / 0.0%`. Fabricated zeros. | **Data** |
| W6-6 | `/trade?tab=review` | `胜率 0.0% (0 笔)` — with zero closed trades the win rate is undefined, not 0%. Reads as "every trade lost". | **Data** |
| W6-7 | `/trade?tab=review` | `回撤 0.00%` is painted `text-bear`. A zero drawdown is not a loss. | Display |
| W6-8 | `/trade` | `当前浮动盈亏 +$0.00` and `已实现盈亏 (0 笔) +$0.00` are painted `text-bull` with a `+` sign. A zero PnL is neither a gain nor a loss. | Display |
| W6-9 | `/trade` | The chart legend labels the hovered candle's open→close move `涨跌`, directly under a `24h 最高 / 最低 / 振幅` block. The scope is ambiguous. | Display |
| W6-10 | `/research` | `开始研究` is disabled with no stated reason. | Interaction |

Explicitly **not** defects, verified during the sweep:

- `/settings` `Antigravity CLI ('agv') 租户授权` banner — a real product feature
  (`AntigravityAuthModal.tsx`, `appMode.tsx`, `FloatingMascotCopilot.tsx`). Untouched.
- The copilot orb overlapping page content — the orb is draggable and its position is
  user-controlled. A floating FAB overlapping content is inherent to the pattern.
- `量比(估) ≥8.0x` on `/radar` — `web/src/lib/volumeRatio.ts` already marks the clamp with
  `≥` and carries the estimate label plus a hint tooltip on every surface. The underlying
  computation is frozen.
- `/knowledge` empty panes — each pane's empty state explains itself.
- `/radar` single intraday candle — a dev-environment artifact (no live intraday feed);
  the chart honestly renders the one bar it has.

---

## 2. W6-1 — first-run banner becomes a compact setup strip

Exchange products surface activation with a thin strip, not a full-width wall. The banner
keeps every step and every CTA, but collapses to one row by default.

- **Compact (default):** one row, ~52px. Key icon, `完成 1 步解锁全部 AI 功能`, a `n/4`
  progress count, one chip per step (done / pending / primary), the primary CTA, `展开详情`,
  and `收起引导`.
- **Expanded:** the current four-card grid, unchanged.
- The expand/collapse choice persists in `localStorage` under
  `alphaloop_onboarding_expanded_v1`, so a user who expands it does not get it re-collapsed
  on every load. Dismissal stays on `alphaloop_onboarding_dismissed_v1`.
- Auto-hide on `hasLlm` is unchanged.

Reclaims ~185px, which puts the opportunity pool above the fold at 1440×900.

## 3. W6-2 — label the sidebar PnL

`可用 $100,000` gains a matching `盈亏 $0.00` label on the right. No value semantics change.

## 4. W6-3 — one primary CTA on `/ai-engine`

The left-rail CTA is removed; the right-pane header CTA stays, because it sits next to the
sentence that explains what initialization does. The rail keeps its heading and description.
The top-bar `同步 9 席 V5 编队` is a distinct sync action and stays.

## 5. W6-4 — a one-point series is not a curve

`EquitySvgChart` gains a third state. With `points.length === 1` it renders an explicit
notice naming the single snapshot's date and equity and stating that a second snapshot is
required, instead of a 220px void with a dot. The `length === 0` state is unchanged.

## 6. W6-5 / W6-6 / W6-7 — no fabricated zeros in the review header

Every stat reads from `sum` and renders `—` when `sum` is absent:

- `统一净值` → `—`
- `当日` → `—`, and neutral tone unless the value is a real gain or loss
- `回撤` → `—`; a real `0.00%` renders in the neutral tone, never `text-bear`
- `胜率` → `—` when `closed_trades` is 0 or the summary is absent; the `(n 笔)` count stays

A value that rounds to zero at the displayed precision is **flat**, never a gain or a loss.
`formatSignedCurrency` already implements this for the sign; W6-7/W6-8 extend it to colour
via a shared `signedTone()` in `web/src/lib/format.ts`:

```ts
export function signedTone(value: number | null | undefined, decimals = 2): "bull" | "bear" | "flat"
```

`flat` maps to `text-text-2`. Unknown (`null`) also maps to `text-text-3` at the call site.

## 7. W6-8 — zero PnL is flat on `/trade`

`当前浮动盈亏` and `已实现盈亏` use `signedTone()`. A genuine `0.00` renders `$0.00` in the
neutral tone with no `+`; an unknown value still renders `—`.

## 8. W6-9 — scope the candle legend

`涨跌` → `本根涨跌` in `DeskChart`'s `LEGEND_FIELDS`, so the per-candle move cannot be read
as the 24h move printed directly above it.

## 9. W6-10 — a disabled button states its reason

When the composer is empty the button reads `请先输入问题` instead of `开始研究`, so the
disabled state is self-explanatory without a tooltip. `busy` and `resolveTarget.isPending`
labels are unchanged.

## 10. W6-11 — a non-zero amount is never printed as zero

| # | Route | Defect | Class |
|---|-------|--------|-------|
| W6-11 | `/trade` | The order ticket printed `名义价值 / 所需保证金` and the sizer's `1R 风险预算` / `名义价值` through `toLocaleString()` with a 2–3 decimal cap, so a `1.238e-8` notional rendered as `$0` and a sub-cent liquidation price rendered as `$0`. A non-zero amount displayed as zero is a false claim about the order's size. | Data honesty |

`web/src/lib/format.ts` gains `formatAmount(value, prefix, decimals)` and `formatPct(value, decimals)`:

- At or above the base precision the money convention applies — `decimals` places.
- Below it the **full decimal expansion** is printed (`maximumFractionDigits: 20`), so the text
  still parses back to the value it stands for; past 20 decimals it falls back to the shortest
  round-trip exponential. A non-zero amount can therefore never print as zero.
- `formatVolume` reuses it for sub-1 turnovers, which previously printed `$0.00`.

Applied in `V3ExecutionToolsPanel.tsx` to the notional, the margin, the sizer's risk budget and
notional, the reward/risk ratio (`0.00R` claimed there is no reward), and the deployment chips'
`回撤` and `7d广度`. The liquidation price uses `formatPrice`, which already derives precision from
the symbol's magnitude. The ticket's paired `名义价值 / 所需保证金` line became two rows: a long
value wrapped the label mid-word and pushed the pair onto three lines.

`src/lib/__tests__/format.test.ts` covers both helpers. Two expectations in that file were stale
against the implemented `significantPriceDigits` / `formatVolume` — they asserted the
pre-rewrite precision `$0.00012` and `$2.50B` — and were updated to the implemented rule.

---

## 11. W6-12 — no text below 10px anywhere in the web client

| # | Route | Defect | Class |
|---|-------|--------|-------|
| W6-12 | `/`, `/trade`, `/ai-engine`, `/risk` (Lite), depth ladder | A multi-viewport sweep at 1280×720 and 1920×1080 measured computed font sizes of `8.5px`, `9px` and `9.5px` on 35 elements (12 on `/`, 11 on `/trade`, 7 on Lite `/risk`, plus the depth ladder, the copilot, the onboarding strip and the execution panel). | Typography |

No exchange terminal prints a data figure at 9px: at 1280×720 the labels were legible only on a
retina panel, and the numeric columns they sit in are exactly the ones that must be read
correctly. Every `text-[8.5px]` / `text-[9px]` / `text-[9.5px]` was raised to `text-[10px]`, which
is the smallest step already present in the type scale (`.volt-eyebrow` is 11px), so nothing was
promoted to a size the system does not already use.

Touched: `DepthLadder.tsx` (6), `AILiteCockpitPage.tsx` (12), `LiteRiskCenterPage.tsx` (7),
`FloatingMascotCopilot.tsx` (3), `ExecutionCenterPage.tsx` (2), `FirstRunOnboardingBanner.tsx`,
`StrategyStudioView.tsx`, `V3RobustnessAndDeployPanel.tsx`, `StrategyDeploymentsLiveCard.tsx`,
`VoltPopoverMenu.tsx`. In the three strategy-workspace files the change is a font-size class only —
no strategy copy, rule, parameter or description string was touched.

## 12. W6-13 — a truncated label must keep its full value reachable

| # | Route | Defect | Class |
|---|-------|--------|-------|
| W6-13 | `/ai-engine` | At 1280×720 seven seat-preset names in the left rail were clipped by `truncate` with no `title`, so the full role name was unreachable — the rail is the only place those names appear. | Interaction |

The preset card's label now wraps to two lines (`line-clamp-2`) and carries `title={p.label}`; the
mono slug underneath keeps `truncate` plus its own `title`. The sweep that found this asserts the
invariant generally: **any element whose `scrollWidth` exceeds its `clientWidth` must have a
`title` on itself or an ancestor.**

## 13. Verification

- `cd web && npx tsc -b --force` — clean.
- `cd web && npm run build` — clean.
- `cd web && npm run test:unit` — 30 passed, 0 failed.
- Playwright re-capture of `/desk`, `/ai-engine`, `/trade`, `/trade?tab=review`, `/research`
  at 1440×900; assert no `pageerror`, no `console` error, no `requestfailed`.
- Multi-viewport sweep (Pro `/`, `/trade`, `/ai-engine` and Lite `/`, `/factory`, `/risk`,
  `/settings` at 1280×720; Pro `/trade` and Lite `/`, `/risk` at 1920×1080) asserting:
  no computed font size below 10px, no clipped element without a reachable `title`, no element
  whose right edge exceeds the viewport, no horizontal page overflow, and no outage banner.
- `/desk`: the opportunity-pool table header must be above y=900 in the compact state.
- `/trade?tab=review`: with one snapshot the chart region must contain the notice text and
  must not contain an `<svg>`; the header must not contain `0.0%` win rate while
  `closed_trades` is 0.
- `/trade`: with a fresh paper account, the two PnL tiles must not contain `+$0.00`.
- Frozen-path audit: `git diff --name-only -- freqtrade/` empty; the ten frozen backend
  strategy files and `app/domain/dsl.py` unchanged.

## 14. iOS handoff (no `macos-app/**` edit)

None. No backend response shape changes in this spec.
