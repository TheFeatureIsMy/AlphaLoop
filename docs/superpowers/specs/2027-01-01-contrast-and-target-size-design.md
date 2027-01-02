# Muted-label contrast and touch-target size (2027-01-01)

Status: Implemented in the working tree (not committed)

Extends `2027-01-01-readiness-gate-honesty-design.md`. Scope: legibility and pointer-target
geometry measured by `/tmp/alphaloop-verify/page-audit.mjs` over the Pro routes at 1440 px.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, `STARTER_TEMPLATES`, the `volume_ratio` computation, and
`macos-app/**`.

---

## 1. C1 — muted labels were below WCAG AA on every surface

`--text-3` was `#71717a`. Measured against the app's own surfaces it rendered at 3.48–4.05:1,
below the 4.5:1 AA threshold for normal text, on every surface it is used on. The audit found
~70 muted labels per route in this state — market/quote captions, unit suffixes (`USD`),
`模拟账户权益`, `组合净盈亏`, sidebar section eyebrows, and the ticker-tape captions.

`--text-3` is now `#86868f` in both theme blocks (`web/src/index.css`):

| surface | old | new |
| --- | --- | --- |
| `--card` `#111216` | 3.87 | 5.19 |
| `--surface` `#0b0c0f` | 4.05 | 5.42 |
| `--side-glass` `#0d0e12` | 3.99 | 5.35 |
| `--surface-2` `#181a21` | 3.60 | 4.82 |
| `--surface-elevated` `#171920` | 3.63 | 4.87 |
| `--popover` `#16161c` | 3.73 | 4.99 |
| `--surface-hover` `#1b1d25` | 3.48 | 4.66 |

Every surface now clears AA, and the hierarchy is preserved: `--text-2` (`#a1a1aa`) still reads
6.56–7.63:1, so tertiary text remains visibly subordinate to secondary text.

`--text-3` is also used as a fill for inactive status dots and progress tracks
(`bg-text-3`, `bg-text-3/35`, `bg-text-3/60`); the brighter value makes an "inactive" dot
easier to distinguish from a rendering artefact.

## 2. C2 — pointer targets below 22 px

`QuantPortfolioHero` rendered these controls at 17–18 px tall:

- the sector-rotation leader-symbol button (`601012.SH`, `TSLA`, `01810.HK`, …) — 26–59 × 17 px
- the `全部 N` / `收起` toggle — 39 × 17 px
- `AI 分析板块 →` and `重置`
- the `绑定实盘 →` link — 62 × 18 px
- the `实盘 ↗` link in the slot meter row

Each now carries `inline-flex min-h-[22px] items-center`, so the hit area is at least 22 px tall
without changing the type size or the card density.

## 3. C3 — the audit's own false positives

Two findings the sweep reported are not defects, and the audit now separates them so they stop
masking real ones:

- `offscreenRight` was dominated by `.volt-tape-track`, the marquee track, which is intentionally
  wider than the viewport inside an `overflow: hidden` rail.
- `overlaps` was dominated by the sidebar logo box over ticker-tape items that scroll *behind* the
  opaque sidebar. Bounding-box intersection is not visual overlap.
- `clipped` was the sidebar account name, truncated with `text-overflow: ellipsis` by design.

The audit now derives an accessible name from `aria-label` → `aria-labelledby` → `title` →
descendant text, skips `aria-hidden` subtrees, and reports `tinyControls` (geometry) separately
from `unlabeled` (missing accessible name).

## 4. C4 — a brand monogram must be readable on its own plate

`SymbolIcon` paints a deterministic monogram on a plate tinted 22% from the brand colour
(`MONOGRAM_PLATE_MIX`, `web/src/components/shell/symbolIconUtils.ts`). Several official brand colours
are near-black — XRP `#23292F`, ADA `#0033AD` — so the monogram was invisible on the dark terminal.
`readableMonogramColor()` lifts the colour toward white until it clears 4.5:1 against its own plate,
and measures candidates on the **8-bit** values the browser actually paints: a candidate that clears
the threshold only before rounding renders a hair under it.
Test: `web/src/components/shell/__tests__/symbolIconUtils.test.ts`.

## 5. C5 — a pinned column needs an opaque plate, and a wide column must earn its slot

`OpportunityMatrixPanel` pins its 操作 column with `position: sticky; right: 0` over a horizontally
scrolling table, so the primary action stays reachable without a scroll. Without an opaque
background the scrolled cells showed through the pinned actions; `.sticky-actions` now paints
`--card` (plus the hover, selected and cyber variants), a hairline on its left edge, and a soft
shadow that signals content continues beneath it — all without shifting the layout.
`.col-wide` (板块) is hidden below a 1000 px container: it is the widest and least load-bearing
column, and below that width it would sit half-covered behind the pinned plate.

## 6. C6 — a link that looks like a button must be one

`voltButtonClass()` is exported from `VoltButton` so a `<Link>` carries the button's exact geometry,
padding and focus ring instead of an approximated `className` copy that drifts as the button changes.
Used by the cockpit's empty-state CTAs, `BacktestSimulationPage` and `LiveIgnitionDrawer`.

## 7. C7 — the dense-row floor, and an anchored ladder

The depth ladder's rows are a fixed `h-[20px]` — the dense-row floor, one step below the 22 px
pointer-target rule, because a ladder row is a dense read-out with a click-to-fill affordance rather
than a primary control — and `MarketContextPanel` reserves `h-[484px]` so ten levels per side plus
the ladder's own header and mid block fit without a scrollbar. The asks are bottom-anchored with
`mt-auto` on an inner wrapper rather than `justify-end` on the scroll container: `justify-end` would
push any overflow above the scroll origin, where it is clipped and unreachable.

## 8. Convention

A muted label is still text: it must clear 4.5:1 on every surface it can land on, including a
brand-tinted plate. A control that a pointer must hit is at least 22 px on its short axis, and a
dense data row may go to 20 px. A pinned column is opaque, or it is not pinned. A decorative marquee
or an opaque overlapping layer is not a layout defect.

Verification: re-run of `page-audit.mjs` (Pro, 1440 px) over `/`, `/desk`, `/factory`, `/trade`,
`/radar`, `/research`.
