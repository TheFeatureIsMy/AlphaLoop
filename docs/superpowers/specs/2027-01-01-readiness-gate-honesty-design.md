# Readiness gate honesty (2027-01-01)

Status: Implemented in the working tree (not committed)

Extends `2027-01-01-risk-data-honesty-design.md` (D1–D13) and
`2027-01-01-percent-unit-honesty-design.md`.

Scope: every surface that renders the live-readiness gate list (`/api/overview/live-readiness`
and the per-strategy workspace summary) — counts, statuses, gate values, blockers and warnings.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, `STARTER_TEMPLATES`, and the `volume_ratio` computation.
`macos-app/**` is not edited and no backend response shape changed: iOS decodes `value`,
`status` and `checks` as non-optional, so the fix is entirely in how the web renders them.

---

## 1. R1 — a fabricated denominator

`web/src/lib/readinessStatus.ts:16` computed `const total = list.length || 11;`. When the API had
not returned a check list — loading, or an error — every surface rendered `0 / 11` and `0%`,
claiming that eleven gates existed and that none had passed. The same fabrication appeared as
`totalChecks || 11` (`ExecutionCenterPage.tsx:733,1666,1672`), as `?? 11` on the workspace
summary (`StrategyCatalogView`, `StrategyStudioView`, `StrategyWorkspacePage`) and as hardcoded
"11 项" copy in six more places.

The API does return exactly eleven named checks (`live_readiness_service.py:147-247`), so the
hardcoded number agreed *while the response was present*; it lied in every other state, and it
would have lied permanently if a twelfth gate were ever added.

`countPassedReadinessChecks` now returns `{ passed, total, pct, known }` with `total = list.length`
and `known = total > 0`. `countPassedReadinessSummary` normalises the workspace shape (a check
list, or a `passed_count` / `total` pair) and returns `known: false` when neither is present.
Every consumer renders an explicit unknown state — `— / —`, `未确认`, `门禁未确认`,
`硬门禁状态未返回` — and no progress bar is filled from an unknown count.
`formatReadinessCounts` is the single formatter for the `passed / total` string.

## 2. R2 — the blocker list disagreed with itself

`LiveIgnitionDrawer.tsx:144` titled the block `当前阻断原因 (6)` while `:146` rendered
`.slice(0, 5)`: the sixth reason (`Freqtrade 未连接`) was never shown, and the API's two
`warnings` (`exchange_degraded`, `risk_state_unrecorded`) were never rendered at all. All
blockers now render, and warnings get their own block.

## 3. R3 — a raw enum reached the badge

`ReadinessDrawer.tsx:123` rendered `formatStatusCn(data?.grand_status)`, and `not_live` is not in
`STATUS_CN`, so the badge printed the enum. The five-level ladder
(`not_live | needs_config | needs_validation | paper_passed | ready_for_live`) is now mapped, and
the badge renders `未确认` while the response is absent.

## 4. R4 — machine tokens rendered as gate values

A gate's `value` is a machine token: a strategy UUID, `draft`, `none`, `unconfigured`,
`unconfigured (optional)`, `configured (2/3 active)`. `ReadinessDrawer.tsx:149` preferred
`c.value` over the localized status, so 策略选择 showed a bare UUID and four other rows showed raw
English. `readableCheckValue` (`readinessStatus.ts`) drops a UUID and localizes the known
vocabulary, falling back to `formatStatusCn(c.status)`; `LiveReadinessPage.CheckRow` uses the same
helper.

## 5. R5 — a group header that repeated its only row

`ReadinessDrawer` printed the group header `运行模式` above the single row also labelled
`运行模式`. The header is now omitted when no row in the group carries a different name.

## 6. R6 — a badge that could never agree with the API

`ReadinessDrawer.tsx:55` computed `const ready = data?.state === "READY"` and
`LiveReadinessPage.tsx:135` computed `data?.state === "READY" || checks.every(passed)`. The legacy
`state` vocabulary is `NOT_READY | PAPER_ONLY | LIVE_SMALL_READY | LIVE_READY`
(`live_readiness_service.py:854-861`) — `"READY"` is never produced, so the drawer badge was
pinned to red and never showed 满足实盘准入. The page's second clause was worse: "every check
passed" is not "live may start" — a risk lock or an unavailable emergency stop blocks the start
while the ladder still reads `ready_for_live`, and `paper_passed` passes every check while
`can_start_live_small` is false.

`readinessBadge(data)` (`readinessStatus.ts`) now derives the badge from the authority the API
grants: `grand_status` for the rung, `can_start_live_small` for the permission. A ladder at
`ready_for_live` with the permission withheld renders `可实盘 · 暂不可启动` in warn tone instead of
claiming the start is allowed; an unrecognised rung renders `未确认`, never the raw enum
(`readinessLadderLabel`). Tones follow the ladder — bull / accent / warn / muted — so a fresh
account's 未实盘 is no longer painted as a failure.

The page's 总状态 line claimed 全部达标后才可启动小仓实盘. The enforced rule is
`grand_status == "ready_for_live"` **and** no `emergency_stop_unavailable` / `risk_locked`
blocker (`live_readiness_service.py:282-285`), and a warning-level gate does not hold the ladder
back — the copy now states the rule that is actually enforced.

## 7. R7 — the last fabricated denominator

`StrategyCardGrid.tsx:66` still read `Number(readiness?.total ?? 11)`, so a strategy card whose
workspace payload had not arrived rendered `0/11` and a 4%-filled bar. It now uses
`countPassedReadinessSummary` and renders `—/—` with an empty bar while the payload is absent.
The card grid also carried its own `GRAND_LABEL` map (`not_live: "未就绪"`) that disagreed with
`STATUS_CN` (`not_live: "未实盘"`) — the same enum rendered as two different states across
surfaces. Both now read `readinessLadderLabel`.

## 8. R8 — a passing gate that hid its measurement

`LiveIgnitionDrawer` rendered a green check and the gate label for a passing row, so 运行模式 and
风控配置 claimed "ok" without saying what was measured. Passing rows now print the localized gate
value (`小仓实盘中`, `已配置`); failing rows keep their reason and 去处理 action.

## 9. Convention

An unavailable measurement is unknown, never a measured zero; a machine token is not a display
value; a badge must never claim a permission the API withholds.

Tests: `web/src/lib/__tests__/readinessStatus.test.ts` (7 cases) — `npm run test:unit` → 43 passed,
`npx tsc -b --force` clean, `npm run build` exit 0.

Browser verification (`/tmp/alphaloop-verify/readiness-verify.mjs`, 66 assertions) against a live
backend: every blocker and warning renders, the score matches the API, no raw token or bare UUID
reaches the DOM, and with the readiness endpoint blocked every surface renders the unknown state
without a fabricated `0 / 11` or `0%`.
