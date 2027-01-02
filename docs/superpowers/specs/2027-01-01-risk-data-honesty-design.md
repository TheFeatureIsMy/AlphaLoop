# Risk Data Honesty — Unverifiable Readings Must Never Render as Verified (2027-01-01)

Status: Implemented in the working tree (not committed)
Scope: `backend/app/services/**`, `backend/app/routers/**`, `backend/app/schemas/**`, `backend/tests/**`,
`web/src/**`. `macos-app/**` is owned by another session and is **not** edited; §7 lists what it must
absorb. No strategy definition, DSL rule, parameter, preset, or strategy copy is touched.

## 1. Context

The risk surfaces had one recurring defect class: a value the system could not verify was rendered as
if it had been. Each instance below was found by reading the enforcement path and the display path
side by side, not by reading either alone.

| # | Defect | Evidence |
|---|--------|----------|
| D1 | **A stale realized snapshot was enforced and displayed as today's.** `AccountRiskFirewall._save_state` writes the record with a 24h TTL and **no timestamp**, so once the only publisher (`TradeSyncLoop`, every 15s) stopped, yesterday's `daily_pnl` kept being compared against today's limit and kept being drawn as today's consumed budget. | `account_risk_firewall.py:246-250`, `:264-326` |
| D2 | **An unreadable trade DB was reported as "no open positions".** `FreqtradeDB._query` returns `[]` when `is_available()` is false, so `StopProtectionService.get_all` returned `state="healthy"` with zero positions — stop protection that was never verified. | `stop_protection_service.py:61-77` |
| D3 | **A dollar budget was displayed that nothing enforced.** The Lite risk page converts the tenant's limits into currency using the page's own equity source, which is not the firewall's record. When a guard is unmeasurable the firewall enforces no budget at all, so the page advertised a limit that did not exist. | `LiteRiskCenterPage.tsx` budget tiles, redlines, gauge |
| D4 | **L1 / L3 defence tiers were inferred from account state.** The Pro risk page derived "per-trade stop armed" and "correlation mutex quiet" from the overall account state, claiming protections it had never measured. | `RiskCenterPage.tsx` tier matrix |
| D5 | **Live readiness read the wrong tenant's record and over-claimed.** `_check_risk_state` read `read_account_risk_state(account_id)` while the firewall writes under `tenant:{id}`, so every tenant saw "风控状态未记录"; and it reported `value="normal"` when all it had established was that the emergency lock was off. | `live_readiness_service.py:1154-1176` |
| D6 | **A deployment could be created that is refused forever.** Order routing treats `broker_provider == "paper" or execution_mode == "paper"` as paper, while the risk gate only runs when `execution_mode != "paper"`. `paper` + `live` therefore routes to the paper broker **and** is gated by a firewall that no paper-side publisher ever satisfies; `okx` + `paper` trades on the paper broker while claiming a real one. | `live_dsl_runner.py:46-47`, `:239`; `v3_platform.py` `DeploymentCreateRequest` |
| D7 | **The limits the UI displayed were not the limits the firewall enforced.** `GET /api/risk/rules` reports `RiskRulesService` thresholds in percent, and `RiskAggregator` built its display policy from them — but every enforcement path (`AccountRiskFirewall()` with no policy, i.e. the four strategy engines, `live_dsl_runner`, `broker_execution_service`, the decision router, the workflow BFF) used the `AccountRiskPolicy` DSL default. A tenant that configured **5% daily / 10% weekly / 3 consecutive losses** was displayed those numbers and blocked at **3% / 8% / 4**. | `account_risk_firewall.py` `check()`; `bff/risk_aggregator.py:_policy_from_rules`; `risk_rules_service.py:30-32`; `domain/dsl.py:385-389` |
| D8 | **The dashboard risk block read a record nothing writes.** `OverviewAggregatorService._fetch_risk` read `global_risk_state` from the runtime store and defaulted every missing field to a permissive value, so the dashboard reported `global_state: "normal"`, no reason codes and a full budget while the firewall was refusing entries. `global_status` separately constructed `AccountRiskFirewall(policy=AccountRiskPolicy())`, so the ticker tape and the risk page could disagree about which limits applied. | `overview_aggregator.py` `_fetch_risk`, `global_status`, `_derive_state`, `_default_risk` |
| D9 | **The cockpit advertised a dollar loss budget from the wrong limit source, ungated.** `dailyLossBudgetUsd` multiplied equity by `copilotState.risk_summary.daily_loss_limit ?? 5` — a third source, neither the displayed rules nor the enforced policy — and rendered it whenever equity was known, including when every guard was unmeasurable and the firewall enforced no budget at all. | `AILiteCockpitPage.tsx:573`, `:898`, `:1133`, `:1298` |
| D10 | **The ticker tape defaulted an absent risk state to "防线正常".** `status?.risk_state ?? dashboard?.risk?.global_state ?? "NORMAL"` reported a healthy defence line while nothing had been read, and mapped every unrecognised value — including the new `unknown` — to "已拦截". | `VoltTickerTape.tsx:72`, `:89-90`, `:115` |
| D11 | **A not-yet-loaded positions payload rendered as "$0 (0%)" exposure, and the stress test then reported "no breach" against it.** `exposureUsd` was `(positions ?? []).reduce(..., 0)`, so an absent or failed payload produced a fabricated zero; the What-If projection, the projected equity, the projected drawdown and all three breach verdicts were then computed from that zero, so a portfolio nobody had measured was declared safe. | `LiteRiskCenterPage.tsx` `exposureUsd` / `simulatedLossUsd` / `projectedEquity` / `projectedDd` / `breach*` |
| D14 | **A backtest slice that was never measured rendered as a zero result.** An empty candle window, a failed backtest run and a run with no closed trade all produced `0.0` metrics, so the robustness panel drew `+0.00%` / `SR 0.00` for combinations nobody had measured, counted them as non-positive cells in the plateau share, and reported a walk-forward efficiency of `1.00` (perfectly efficient) whenever the in-sample Sharpe was too small for the ratio to mean anything. | `backtest_robustness_service.py` `_run_slice`, `_derive_walk_forward`, `_derive_plateau` |
| D15 | **The robustness report never said what was actually backtested.** `resolve_universe_candles` only honours an explicit symbol list of **two or more** symbols; a single-symbol request falls through to the dynamic screener, so asking to backtest `ZZZ/USDT` backtests the top-30 volume universe instead. The response does carry the resolved `symbols`, but the panel rendered none of it — so a verdict about thirty symbols was presented as a verdict about the requested one. | `universe_backtest_service.py:169`, `:247`; `V3RobustnessAndDeployPanel.tsx` report block |
| D27 | **The correlation guard reported "no correlated positions" when it had computed nothing.** Three different situations — fewer than two open positions, unreadable candles, and a matrix that really was computed — produced the same payload, so the Pro risk page drew a green L3 tier reading `0 组高相关`. A flat 30-day series was worse: Pearson correlation is undefined for zero variance and the loop substituted `1.0` / `0.0` for the resulting `NaN`. The threshold itself was fabricated: the service fell back to `0.75` while `RiskRulesService` defaults to `0.9`, and the `include_correlation=false` stub published `0.75` as if it were the tenant's value. | `portfolio_journal_service.py` `compute_open_correlation_matrix`, `get_overview`; `RiskCenterPage.tsx` L3 tier; `TradeReviewPanel.tsx` `CorrelationMatrixCard` |
| D28 | **A percentage limit above 100 was read back 100x smaller.** `PUT /api/risk/rules` stores `value / 100` and `_to_pct` reads a stored fraction above 1 as a percentage, so saving `daily_loss_limit = 150` stored `1.5` and both the page and the firewall enforced **1.5%**. | `risk_bff.py` `RiskRulesUpdateRequest`, `risk_rules_service.py:_to_pct`, `copilot_control_service.py` `update_risk_rules` |

## 2. Principle

**Zero-as-unknown, and unverifiable-as-unknown.** A value that could not be measured renders `—`,
`不可测`, or an explicit reason — never `0`, `false`, `healthy`, `安全`, or a full remaining budget.
This extends to *recency*: a snapshot that cannot be proven to describe the current session is not a
measurement, it is a historical record, and it must not be enforced or displayed as current.

Two corollaries the fixes below depend on:

- **One source of truth per label.** `entryLockState()` in `web/src/lib/guardState.ts` is the only
  definition of "new entries are blocked"; `staleSnapshotAgeLabel()` is the only place that renders a
  snapshot's age. Two panels that describe the same thing read the same constant.
- **A budget may only be displayed by the surface that can see it enforced.** If the firewall cannot
  measure a guard it enforces none of them, so no surface may convert that guard into a currency
  figure, a percentage headroom, or a "safe" verdict.

## 3. Firewall: a snapshot must be provably current (D1)

`AccountRiskFirewall`:

- `publish_realized_state` and `record_trade_result` — the two writers that *measure* — stamp
  `as_of` (epoch seconds). `activate_kill_switch`, `deactivate_kill_switch` and `reset_daily` do not:
  toggling a lock is not a measurement, and letting it refresh `as_of` would launder a stale record.
- `check()` computes `state_age_s`. A record that is undated, or older than `MAX_STATE_AGE_S`
  (600s ≈ 40 publish cycles), has its measured fields dropped to `None` and is refused with the new
  reason code `risk_state_stale`.
- The emergency locks are evaluated **before** the staleness branch: a manual block and a recorded
  kill switch still refuse entries no matter how old the snapshot is. Staleness invalidates
  measurements, never a lock.
- An account with no record at all keeps its previous behaviour (`account_equity_unavailable`); only
  an existing-but-unprovable record is reported as stale.

`RiskAggregator.overview` reports the same reason on all three guards (instead of three different
"unavailable" codes), and adds `state_age_s` to the response (`RiskOverviewResponse.state_age_s`,
additive and optional, so existing Swift decoders are unaffected).

Refusing is the safe direction here: the alternative is allowing entries against a budget that is
either yesterday's or unknown.

## 4. Display honesty (D2–D5)

- **Stop protection (D2).** `StopProtectionService.get_all` returns
  `state="data_source_unavailable"` + `freqtrade_db_unavailable` when the trade DB is unreadable,
  instead of `healthy` with zero positions. Regression tests cover both the unreadable and the
  genuinely-empty case.
- **Budget verification (D3).** The Lite risk page computes
  `budgetVerified = guards.length > 0 && guards.every(isGuardMeasurable)`. When it is false the
  currency tiles render `—` with a tooltip, the redlines render `金额待校验`, the headroom gauge
  renders `—` / `余量待校验`, and the interception paragraph states that the page's equity source is
  not the firewall's budget record.
- **L1 / L3 telemetry (D4).** The Pro risk page reads L1 from `useStopProtection()` (positions whose
  `exchange_protective_stop` is null count as unprotected) and L3 from
  `useJournalOverview("all").correlation.high_correlation_pairs`. A tier with no telemetry is
  `unknown` (`待确认`), never "on". The account state no longer feeds these two tiers.
- **Unknown is visible.** An unmeasurable global risk level renders a visible `不可测` plus the
  sentence "不可测不等于安全", not a dark `—`. A portfolio drawdown of `|x| < 0.005%` renders `0.00%`
  in a neutral colour instead of a red `-0.00%`.
- **Live readiness (D5).** `_check_risk_state` reads
  `AccountRiskFirewall._state_key(account_id, tenant_id)` and reports `value="未锁定"` instead of
  `"normal"`: the check proves the emergency lock is off and nothing else.

## 5. Deployment configuration must be self-consistent (D6)

`DeploymentCreateRequest` rejects, with 422, any combination where
`(broker_provider == "paper") != (execution_mode == "paper")`. Both consistent combinations
(`paper`/`paper`, and a real provider with `broker_demo` or `live`) stay creatable.

**Known limitation.** Rows that already exist with a mismatched combination are not migrated — that
needs a data migration, which this spec does not authorise. Such a deployment stays permanently
refused, and the risk page says so honestly (`account_equity_unavailable` / `risk_state_stale`)
rather than showing a budget.

## 6. Shared equity source

`useActiveAccountEquity()` (`web/src/lib/v3Hooks.ts`) is the single definition of "the account equity
this shell is talking about": paper mode reads `usePaperBrokerAccount().equity`, otherwise
`accountEquity(useDashboard())`. The sidebar, the ticker tape and the risk pages all call it, so the
chrome and the page cannot show two different equities for the same mode.

## 6b. One limit source, and one risk view (D7–D10)

### D7 — enforcement follows the tenant's configured rules

`AccountRiskFirewall` gains two module-level functions and one branch:

- `policy_from_rules(rules)` — the single percent→fraction builder. `RiskAggregator._policy_from_rules`
  now delegates to it, so the displayed policy and the enforced policy are built by the same code.
- `resolve_tenant_policy(tenant_id)` — opens its own session, sets `app.tenant_id` on PostgreSQL, and
  returns the tenant's policy or **`None`** when the rules cannot be read.
- `check()` resolves the tenant policy when the firewall was constructed **without** an explicit
  policy. An explicit policy remains the caller's own contract (aggregators, tests) and is never
  overridden. When resolution fails, `check()` refuses with the new `risk_policy_unavailable` —
  an unreadable limit is not a limit, and falling back to the DSL default would enforce a threshold
  the tenant never configured while every surface displayed the configured one.
- Thresholds outside `AccountRiskPolicy`'s bounds (`max_daily_loss le=0.1`, `max_weekly_loss le=0.2`,
  `max_consecutive_losses le=20`) are enforced **as configured** via `model_construct` and logged,
  never silently clamped — clamping would reintroduce displayed ≠ enforced.

**This is a behaviour change to the live risk gate, and it loosens it for every tenant that has
configured rules.** A tenant on the default 5% / 10% / 3 rules was previously blocked at 3% / 8% / 4;
it is now blocked at the numbers its own risk page displays. The direction was chosen because
`broker_execution_service` already treats the tenant's rules as authoritative for the kill switch, and
because the alternative — changing the *display* to 3% / 8% / 4 — would silently override a
configuration the operator explicitly made. **The user should confirm this direction.**

`AccountRiskPolicy`'s field defaults and the DSL `account_risk_policy` field are **not** changed. The
DSL field remains declared but unread; that is recorded in §9, not fixed here.

### D8 — the dashboard projects the firewall view

`_fetch_risk` now calls `RiskAggregator().overview(...)` — the same view `/api/risk/overview` renders —
and scales each guard's `remaining_pct` (a 0..1 fraction) to the block's 0..100 percentage. `global_status`
uses the same call, so the ticker tape and the risk page cannot disagree. `_derive_state` carries the
firewall's own reason codes and refuses `"healthy"` for a risk block that was never read
(`risk_state_unknown`); `_default_risk()` returns `global_state: "unknown"` with
`risk_state_unavailable` instead of a permissive `"normal"`.

### D9 / D10 — cockpit budget and tape

- The cockpit reads its daily-loss limit from `riskOverview.guards["daily_loss"].limit_value` (the enforced
  limit) instead of the copilot summary, and renders `日亏预算` / `日亏上限` only when
  `isBudgetVerified(riskOverview.guards)` — promoted into `guardState.ts` as the single definition
  shared with the Lite risk page.
- `VoltTickerTape` classifies through the new `globalRiskState()` in `guardState.ts`
  (`normal` / `restricted` / `blocked` / `unknown`) with **no default**: an absent or unreadable state
  renders `未确认`, never `防线正常` and never `已拦截`.
- `ENTRY_LOCK_REASON_LABELS` gains `risk_policy_unavailable`.

## 6c. An unmeasured portfolio cannot be declared safe (D11)

The Lite risk page's What-If panel is a chain: exposure → simulated loss → projected equity →
projected drawdown → three breach verdicts. A single fabricated zero at the head of that chain
turned every downstream verdict into a claim about a portfolio nobody had measured.

- `exposureUsd` is `null` when the positions payload has not loaded **or** when any single
  position's notional is not a finite number — a partial sum would understate a risk figure, so the
  whole figure is unknown rather than approximate.
- `exposurePct`, `simulatedLossUsd`, `simulatedLossPctOfEquity`, `projectedEquity`, `projectedDd`
  and `effectiveHeadroomPct` are all `null` when their input is `null`. `projectionKnown` is the
  single flag the chain reads.
- The three defence steps render a third state — `敞口未同步，无法推演` with a muted
  `ShieldQuestion` — instead of the green `推演未触发`. "Not triggered" is a result, not a fallback.
- The headroom gauge, the `推演冲击` badge, `推演后净值` and the exposure tile all render `—`;
  the exposure tile's percentage and its colour follow the same null.
- A zero that **was** measured is still shown as zero: an empty positions array from a successful
  response is a real `$0 (0%)`, and the "当前无持仓敞口，市场冲击不会产生损益" note still applies.

The headroom gauge previously read `effectiveHeadroomPct < 25` directly, which is `true` for `null`
in JavaScript; both comparisons are now null-guarded, and `headroomKnown` requires a projected
drawdown.

## 6d. Slippage attribution: tenant-scoped and exactly derived (D12)

`slippage_attribution` carried no tenant column, so `GET /attribution/slippage` returned the
platform's last 100 execution-quality rows — signal price, fill price, cost breakdown — to any
authenticated caller. The numbers it did store were rounded into their neighbours.

- **Tenant scope.** Alembic revision `c3d4e5f6a7b8` adds `tenant_id` (nullable, FK to `tenants`,
  indexed), creates policy `tenant_isolation_slippage_attribution` and enables RLS. `POST` stamps
  the caller's tenant and `GET` filters on it, with the same `tenant_id IS NULL`-for-a-tenantless-
  caller rule the attribution reports already use. The response shape is unchanged and no tenant id
  is published. Rows written before the migration keep `tenant_id IS NULL` and are invisible to
  every tenant session; there is no backfill source, because the table stores a bare `trade_id`
  with no foreign key to a tenant-owned row.
- **A percentage of a non-positive price is undefined.** `signal_price` and `filled_price` are
  `gt=0`. `signal_price = 0` previously stored `slippage_pct = 0`, publishing "no slippage" for a
  trade whose slippage cannot be computed; `calculate_slippage` now raises instead of returning 0.
- **Non-finite input is rejected at the boundary.** All five numeric inputs are
  `allow_inf_nan=False`; a NaN price would otherwise poison every derived number in the row.
- **Derived in decimal, never rounded.** `execution_slippage` and `slippage_pct` come from
  `Decimal(repr(x))` arithmetic. Float subtraction published `0.009999999999990905` for a one-cent
  slippage, and `round(x, 8)` / `round(pct, 6)` turned a fine-tick slippage into `0.0` — a claim
  that the fill matched the signal exactly.
- **Audit.** `scripts/audit-tenant-schema.py` now reports `ok slippage_attribution (policies=1)`.
  The same script also failed on a correctly migrated database because
  `platform_telemetry_events` has a `tenant_id` and no RLS; that table is cross-tenant by design —
  written by every request, read only by the superuser-gated `/api/admin/platform/*` observatory —
  so it is now allowlisted with that reason.



## 6e. A non-finite JSON literal is a client error (D13)

`json.loads` accepts bare `NaN` / `Infinity` / `-Infinity`, which are not valid JSON. A body
carrying one had two outcomes and neither was honest: a field that validates non-finite values
stored a number that is not a number, and a field that refuses them failed validation and then
broke the framework's 422 renderer, so a client error was reported as a **500**.

`NonFiniteJsonGuard` (`app/middleware/non_finite_json.py`) is a pure-ASGI middleware that buffers
a JSON request body (≤ 2 MB, `POST`/`PUT`/`PATCH` only) and re-parses it with
`parse_constant=_reject_constant`. A non-finite literal is refused with **422** and a message that
names the token; everything else is replayed to the router untouched, so no endpoint can receive
one regardless of its schema. A declared or undeclared body above the cap is forwarded unbuffered
rather than held in memory; malformed JSON is still the router's own 422. The guard sits inside
CORS (so a browser can read the 422) and outside auth (so a malformed body costs nothing).

## 6f. A slice that could not be measured is not a zero result (D14)

`POST /api/v2/backtest/robustness` reported five numbers for the in-sample slice, five for the
out-of-sample slice and five per parameter-grid cell, regardless of whether anything had been
measured. Three distinct failures all produced the same `0.0`:

- the split left too few candles in a window → the slice was skipped entirely;
- the backtest engine returned `success=False` → the metrics dict was absent;
- the backtest ran but closed no trade → a Sharpe ratio and a win rate over zero trades were
  reported as `0.00` / `0.0%`.

The panel then compounded the error twice: the plateau share counted every unmeasured cell as a
non-positive cell, and `walk_forward_efficiency` fell back to a sentinel `1.0` whenever the
in-sample Sharpe was below the noise floor, so an undefined ratio was rendered as *perfectly
efficient*.

Each slice and each cell now carries an availability contract:

```python
{
  "available": False, "reason": "no_candles_in_window" | "backtest_failed" | "metrics_incomplete",
  "total_return": None, "sharpe_ratio": None, "max_drawdown": None,
  "win_rate": None, "total_trades": None,
}
```

A measured slice sets `available: True`, and a run with no closed trade keeps the two quantities
that are real (a `0.0` return and a `0.0` drawdown — nothing happened) while nulling the two that
are undefined over zero trades (`sharpe_ratio`, `win_rate`) with `reason: "no_trades"`.

`walk_forward_efficiency` is `None` unless the in-sample Sharpe clears `0.2`
(`walk_forward_efficiency_reason`: `sharpe_unavailable` / `in_sample_sharpe_too_low`); a ratio of
two near-zero Sharpe ratios is noise, not an efficiency. `plateau_positive_pct` is computed over the
cells that were actually evaluated and is `None` when none were, with `plateau_cells_evaluated` /
`plateau_cells_total` reported alongside. Two verdicts were added — `DATA_UNAVAILABLE` (a slice
could not be backtested) and `INSUFFICIENT_IS_EDGE` (the in-sample edge is too small for the
out-of-sample decay to mean anything) — and neither can be mistaken for `ROBUST`.

`V3RobustnessAndDeployPanel` renders `—` for every null number, prints the reason in the tile, and
draws an unmeasured heatmap cell as `— / 未测出` rather than a 0% return.

## 6g. A report must say what it measured (D15)

`UniverseBacktestService.resolve_universe_candles` honours an explicit symbol list only when it
contains **two or more** symbols (`universe_backtest_service.py:169`), and returns a loaded universe
only when at least two symbols have candles (`:247`). A single-symbol request therefore falls through
to the dynamic screener pool. Verified live: `POST /api/v2/backtest/robustness` with
`symbols: ["ZZZ/USDT"]` returned a 30-symbol universe.

The response has always carried the resolved `symbols`, `timeframe` and `data_source_mode` — the
panel simply rendered none of them, so the verdict read as a verdict about the symbol the user
asked for. The panel now prints `实际回测标的池 {n} 个：…` (with the full list on `title`),
`周期` and `数据源`, and when the resolved set differs from the requested set it prints a warning
naming both. The engine's substitution behaviour is **not** changed: honouring a one-symbol universe
would mean reworking the universe backtester and would change the numbers every existing
single-symbol strategy reports, which is a product decision, not a correctness fix.

Verified in a browser, not by reading the code. Cloning a starter blueprint and running
`运行 IS/OOS 稳健性检定` on the cloned `Adaptive DNA v4` strategy requested
`BTC/USDT、NVDA、600519.SH、00700.HK、SOL/USDT` and received a 200 whose resolved pool was
`BTC/USDT、600519.SH、SOL/USDT` (NVDA and 00700.HK have no cached candles). The panel rendered
`实际回测标的池 3 个：BTC/USDT、600519.SH、SOL/USDT`, `周期 1h`, `数据源 本地缓存 K 线`, and the
warning `实际回测标的池与请求标的不一致：请求 BTC/USDT、NVDA、600519.SH、00700.HK、SOL/USDT，实际回测上述 3 个标的。`
The same run exercised D14 end to end: `walk_forward_efficiency` came back `null` with
`walk_forward_efficiency_reason: "in_sample_sharpe_too_low"`, the verdict was `INSUFFICIENT_IS_EDGE`,
and the panel printed `WFE 样本外效率 —（样本内夏普 ≤ 0.2，比值无意义）` rather than a ratio of two
near-zero Sharpes.

## 6h. An unknown value is not a direction, and a magnitude is not a sign (D16)

Two display rules that were violated in six places.

**An unknown value must never be painted in a directional colour.** A dash means "not measured"; a
red dash reads as "a loss was measured". `StrategyStudioView.tsx` (Pro tearsheet `最大回撤`),
`StrategyCatalogView.tsx` (table and card `回撤`), `StrategyCardGrid.tsx` (card `最大回撤`) and
`V3ExecutionToolsPanel.tsx` (`预估强平警戒价`) all applied `text-bear` / `text-danger`
unconditionally, so the `—` they print while unmeasured was rendered in loss-red. Each now applies the
directional tone only when a value exists, and the two that have a real reason carry it on `title`.

**A drawdown is a signed quantity and must be printed as one.** `BacktestRun.max_drawdown` is an
absolute magnitude on the primary parse branch (`backtest_runner.py:355`) but was a **negative**
percent on the `strategy_comparison` fallback branch (`backtest_runner.py:343`, which multiplied
Freqtrade's negative ratio straight through). The web client printed the raw value with no sign
normalisation in five places, so the same metric could appear as `12.3%` in one tile and `-12.3%`
in another on the same page — and a delta between two runs from different branches was meaningless.
Every rendering now normalises through `Math.abs` and prints an explicit minus, and the fallback
branch normalises at the source so the column is sign-invariant. `StrategyGroupPanel.tsx` already
received a negative value from `strategy_group_backtest_service` and is normalised the same way for
consistency.

## 6i. A backend `null` must not become a displayed zero (D17)

`GET /api/dashboard/kpis` returns `max_drawdown: null` and `sharpe_ratio: null` when there is no real
starting wallet, with the comment *"these percentages are undefined, not zero"*
(`freqtrade_db.py:176-182`). `CombatTerminalPage.tsx` coerced both with `?? 0`, and
`QuantPortfolioHero.tsx` then printed `最大回撤 0.0%` and `夏普比率 0.00` — the UI asserting a
measured zero where the backend said unknown. Both props are now `number | null`, and the hero renders
`—` in a neutral tone with the reason on `title`. This is the same rule the file already states for
market breadth a few lines above; it was simply not applied to these two tiles.

## 6j. A number's unit and provenance travel with it (D18–D21)

### D18 — every `*_pct` field is percentage points

`ExecutionTrade.profit_pct` stores freqtrade's `profit_ratio` verbatim, and the paper projection in
`GrowthService._get_trades_in_range` divides `PaperSignalPosition.pnl_pct` by 100, so both input paths
deliver a **ratio**. `TradeMetrics.*_pct` are **percentage points**, and `compute_metrics`
(`services/growth/trade_analyzer.py`) converts once — `pct = float(t.profit_pct or 0) * 100.0` — instead
of leaving every consumer to guess. `profit_factor` is gross profit over gross loss **in currency**;
dividing summed percentages instead would weight a 0.5% win on $100 the same as a 0.5% win on $10,000.
With no losing trade the ratio is undefined, so it is `None`, never `0.0`.

### D19 — "drawdown" means the equity-curve drawdown, or it says what it is

`TradeMetrics.max_drawdown_pct` is the **largest single-trade loss**, because no starting equity reaches
`compute_metrics` and a percentage drawdown is undefined there. The field name is kept for persisted
reports and the comment states the meaning; the equity-curve drawdown lives in
`PortfolioJournalService._drawdown_pct_series`. `BacktestRun.max_drawdown` keeps one sign across both
parse branches (a freqtrade `max_drawdown` of `-0.221` is stored as `22.1`), so a consumer never has to
branch on which parser produced the row.

### D20 — an unmeasured current price is never the entry price

`StopProtectionService` used to read prices from freqtrade `/performance`, which carries neither
`current_rate` nor `is_short`, and then fell back to `perf_prices.get(symbol, entry_price)`: every
position displayed its **entry** price as the current price and every position was labelled long. Prices
and side now come from `/status`, matched by `trade_id` (or by pair only when that pair has exactly one
open trade). When no live row matches, `current_price` is `None` and the position carries
`current_price_unavailable` / `side_unverified` instead of a fabricated reading.

### D21 — a run that has not completed has no metrics

`BacktestRun`'s metric columns default to `0`, so a `queued` / `running` / `failed` run holds zeros that
were never measured. `BacktestRunSummary` (`schemas/strategy_workspace.py`) now nulls
`total_return`, `win_rate`, `max_drawdown` and `sharpe_ratio` for any run whose `status` is not
`completed`, so `/api/v2/strategies/{id}/workspace` cannot serve them and no client may print or plot
them. The representative backtest of a strategy is the newest **completed** run, not
`recent_backtests[0]`. `POST /api/v2/backtest` (`BacktestRunV2`) is unchanged and still carries the `0`
defaults, so a client of that endpoint must check `status` itself.

## 6k. An unavailable source is unknown, never a measured zero

`GET /api/dashboard/kpis` answers with a zeroed payload plus
`data_source: { source: "unavailable", available: false }` when the trade database cannot be read
(`services/freqtrade_db.get_kpis`). `CombatTerminalPage` read `total_pnl`, `sharpe_ratio` and
`max_drawdown` straight through, so an unreachable source rendered as a measured `$0.00` PnL in bull
colour and a `0%` paper win rate. The hero now treats `data_source.available === false` as *unknown*
for the whole KPI block: `—` in a neutral tone, with the reason reachable on `title`
("实盘成交数据源不可用或同步中，指标不可用"). The paper win rate is separately `null` — and rendered
`待结算` — while no closed paper signal exists.

## 6l. A chart must not imply variation that does not exist, and must not clip its own axis labels

A constant $100,000 equity curve auto-scaled to a `99999.94 – 100000.06` axis, so the y-axis asserted
moves of ±$0.06 that never happened. `EquityChartV5` now attaches an `autoscaleInfoProvider` to every
series that enforces a minimum visible span — `max(|level| × 0.2%, 10 × the formatter's resolution)`
(1 percentage point in `dd` mode) — and leaves real variation to the library's own scaling. A zoomed
window that is itself flat gets the same floor, because the provider reads the library's visible range.

The same pass exposed a second canvas-only defect: lightweight-charts draws a tick label whose
coordinate falls within half a text height of the plot edge and lets the canvas clip it (a half-cut
`99880.00` on the home chart). All three chart instances (`EquityChartV5`, `DeskChart`, `ChainReplay`)
now set `rightPriceScale.entireTextOnly: true`, which places corner ticks only where the whole label
fits. This class of defect is invisible to a DOM audit — the labels are drawn on canvas — so it must be
checked on a screenshot.

## 6m. A reader must follow the schema it actually reads (D22)

Freqtrade renamed the **persisted** PnL columns of `trades`: `profit` → `close_profit_abs`
(currency) and `profit_ratio` → `close_profit` (ratio), and added `realized_profit`. Verified against
releases 2024.6, 2025.6, 2026.1, 2026.6 and 2026.12 (the latest, which is what `:stable` resolves to):
none of them maps `profit`, `profit_ratio` or `profit_abs`, and none carries a `synonym`,
`deferred` or `column_property` alias. Freqtrade's own `to_json` still emits the **legacy** names
(`profit_ratio`, `profit_abs`) over REST, so every REST reader kept working and only the **direct
SQLite** reader broke — silently, because `docker-compose` pins a floating `:stable` image and the
test suite built its fixture table from the legacy DDL.

`FreqtradeDB` (`services/freqtrade_db.py`) now resolves the columns it reads instead of assuming
them: `PRAGMA table_info(trades)` is read once and cached on the instance (only when the table
really exists, because freqtrade may create it after the first look), and the PnL pair is picked from
the candidate tuples `("close_profit_abs", "profit")` / `("close_profit", "profit_ratio")` with the
modern name winning when a table has both. A schema that resolves to nothing is **unavailable**, not
a crash: `is_available()` is `False`, `source_status()` explains which columns were expected, and
`get_trades` / `get_open_trades` / `get_equity_curve` / `compute_correlations` return empty while
`get_kpis` returns the unavailable payload — never a bare `no such column` 500 from a dashboard
request.

Two labelling defects in the same reader were fixed with it:

* `get_trades` labelled **every** closed trade `SELL` and `get_open_trades` labelled **every** open
  trade `long`. The exit of a short is a buy and its entry is a sell, so both now derive the side
  from `is_short` when that column exists.
* `get_open_trades` emitted `profit_ratio as unrealized_pnl` — a **ratio** in a currency field, and
  for an open trade freqtrade persists no live unrealized PnL under either schema. The field is gone
  from the reader entirely; a caller that needs the live figure reads `/status`.

`GET /api/positions` (`routers/orders.py`) carried the same three defects on its tenant branch — a
ratio in `unrealized_pnl`, a hardcoded `long`, and a fabricated `0.0`. `unrealized_pnl` now stays
numeric `0.0` for decoder compatibility (the shared Swift `Position.unrealizedPnl` is a non-optional
`Double`) and the reason travels in `data_source.detail`, which begins
`unrealized_pnl_unmeasured:` and names `/api/execution/orders-positions` as the endpoint that has the
live figure. `GET /api/orders` is deliberately unchanged: its tenant branch already returns
`profit=None, pnl_pct=None`, so its `detail` stays `None`.

## 6n. A persisted report without a unit marker is legacy (D23)

`TradeMetrics` gained `pct_unit: Optional[Literal["percentage_points"]]`, and `compute_metrics`
stamps it on **both** returns (the empty-trades early return included), so every one of the three
report-creation paths — `create_run_review`, `create_daily_review`, `strategy_performance` — writes
the marker. `GrowthService.generate_candidate` refuses a report whose marker is absent and the router
maps that `ValueError` to **HTTP 400**: a report persisted before the percentage-point conversion may
still hold fractions in its `*_pct` fields, and the suggestion thresholds compare against percentage
points, so reading it would tighten or loosen a strategy on a false basis. The web review page shows
a legacy-unit chip, blanks the unit-dependent tiles and disables the generate button for the same
reason.

## 6o. A guard that has never measured is not a guard; a guard that could measure and stopped is blind (D24)

D7 made the firewall fail closed on an unverifiable loss budget: a snapshot with no `equity`, or an
undated one, refused every entry. That is correct for a publisher that exists and went blind, and
wrong for an account nothing has ever measured. Only `TradeSyncLoop._publish_account_risk_state`
writes realized state, and only for the freqtrade path — broker accounts (`okx`, `alpaca`,
`longport`, `futu`, `qmt_bridge`) have **no** realized-PnL record anywhere in the platform, because
`order_materializer.py` recognises only `FREQTRADE_*` ledger events. The result was that every real
broker order and every `broker_demo` deployment was permanently refused with
`account_equity_unavailable`: a protection that never existed, enforced by refusing to trade.

`check()` now separates the two cases. A record that carries **no** realized figure at all (no
`daily_pnl`, `weekly_pnl` or `consecutive_losses`) is an operator lock, not a measurement — toggling
the kill switch writes exactly such a record — so it is neither stale nor measured: entries are
allowed, the decision carries the new `account_risk_unverified` reason, and every guard input stays
`None`. A record that **does** carry realized figures and cannot be proven recent (`state_age_s` is
`None` or above `MAX_STATE_AGE_S`) is still refused with `risk_state_stale`, because that publisher
exists and went blind, and a blind guard blocks.

The same distinction fixed a latent bug in the D7 change itself: `activate_kill_switch` /
`deactivate_kill_switch` write a lock-only record with no `as_of`, and the old
`stale = raw is not None and (state_age_s is None or ...)` read any undated record as stale, so an
account that had ever toggled the kill switch could never trade again.

`risk_aggregator` reports all three loss guards as `unavailable` under one shared reason —
`risk_state_stale` or `account_risk_unverified`, never three different ones — and the risk page now
states the consequence in words instead of leaving the operator to infer it from three `不可测`
chips: a `亏损限额当前未生效` notice that names the two controls still in force (manual block and the
kill switch). `decision_engine` no longer hardcodes `account_risk_allowed` into a snapshot's reason
codes; it carries the firewall's own code, and reports the remaining daily / weekly budget as `None`
rather than as a full budget.

The rule cuts both ways: **a publisher that cannot measure must say so, not fall silent.**
`TradeSyncLoop._publish_account_risk_state` used to return early when freqtrade's `/balance`
was unreadable, which under the new rule would have turned a real freqtrade account into
"never measured" and allowed entries against an unsized budget. It now publishes the realized
figures it *can* compute from the local ledger with a null equity — the record proves a publisher
is watching, `carries_realized` is true, and `check()` refuses with `account_equity_unavailable`
exactly as before D24. `publish_realized_state` accepts `equity: float | None` for this, and
overwrites a previously known equity rather than keeping a stale one, because a fresher record
must not be allowed to size a budget against an outdated equity.

Two consequences are acknowledged rather than hidden:

* `RuntimeRedisStore._get` falls back to an in-process dict and returns `None` for an absent key, so
  a Redis outage is indistinguishable from "never recorded". During an outage an account whose state
  lives only in Redis is therefore treated as unverified — allowed, with the limits reported as
  unmeasurable on every risk surface. The state is not lost; the next sync tick re-publishes it.
* A freshly created freqtrade tenant has no snapshot for the first `trade_sync_interval_s` (15 s by
  default), so it is unverified rather than blocked for that window.

Both display as `不可测`, never as healthy — which is the point: an unavailable source is unknown, not
a measured zero, and not a green guard either.

## 6p. An unread book is not an empty book, and an unmeasurable firewall is not a normal one (D25–D26)

### D25 — an empty collection is a measurement only when the read succeeded

`GET /api/execution/orders` answers
`{"state": "data_source_unavailable", "reason_codes": ["data_source_unavailable", "ValueError"],
"orders": [], "positions": []}` when the broker read fails (`routers/execution_bff.py:326-397`).
Every consumer read the empty arrays as a real, flat account: the Lite cockpit rendered
`浮盈 $0.00`, `持仓 0 · 挂单 0`, "当前无持仓" and a `$0` exposure in the allocation block, and the Lite
risk page summed `(positions ?? []).reduce(…, 0)` into a zero exposure. A failed read was
indistinguishable from an account with no positions — the one state an operator must never be
shown by accident.

The response shape cannot change: iOS decodes `positions` as non-optional, so a `null` would break
the client. The gate is therefore on `state`.
`liveFeedKnown = isPaper || ordersPosResp?.state === "healthy"` now gates every total derived from
those arrays — unrealized PnL, position and order counts, notional and margin totals, tab labels,
empty-state copy, and the engine snapshot line (`EXEC · 持仓与挂单未获取 · 交易通道未连通或读取失败`).
One position whose own `unrealized_pnl_known` is false, or whose `notionalUsd` is absent, makes the
aggregate unknown rather than smaller, because a partial sum is a wrong sum.

### D25 refinement — a refused read is not a failed read

`security/execution_access.py::get_execution_client` answers **403 "Tenant execution is not
configured"** when the tenant has no `TenantExecutionProfile` that is enabled, `dedicated` and
carries a `freqtrade_url` (and for a request with no tenant at all). Only
`routers/execution_bff.py` depends on it, so only `useExecutionCenter` and `useOrdersPositions`
can fail this way.

A 403 is therefore **not** a gap in the data: the tenant has no execution container, so an empty
book is a fact and "no positions" is the truth. Every other failure (503, network, parse) leaves
the live book genuinely unknown and must never render as a measured zero. The consumers now
classify the two apart instead of treating both as one error:

- `ExecutionCenterPage` — status pill `未开通执行容器` plus an explanatory banner, and a
  three-way positions/orders empty state (`未开通执行容器` / `…读取失败，无法确认…` / real empty).
- `LiveIgnitionDrawer` — `未开通执行容器` or `运行数未确认` instead of `0 个运行中`, and the stop
  control stays reachable while the count is unknown.
- `TradeTopBar` — an unknown live count is published as `n+` (paper positions only), never as a
  total.
- `QuantPortfolioHero` — `openLivePositionsCount: number | null`; an unknown count draws `n+/6`
  with a tooltip instead of `0/6`.

`AutomationPipelineRail` declared `openLivePositionsCount` and never used it; the dead prop was
removed rather than left as a false-precision surface.

### D26 — a firewall that could not measure a guard is not a "normal" firewall

D24 made the firewall fail open for an account nothing has ever measured: `check()` returns
`allowed` with `account_risk_unverified`, and `GET /api/risk/overview` reports `state: "normal"`
next to three `unavailable` guards. Enforcement is deliberately unchanged — this is a display rule —
but the display claimed a defence line nobody had verified: the ticker tape read `风控 正常` and the
cockpit hero read `护栏正常`.

`OverviewAggregatorService._risk_display_state()` now classifies the *view*, never the decision:
`blocked` stays blocked, `normal` requires every guard to be measurable, and anything else is
`unknown` with the guards' own reason codes appended. `global_status()` publishes
`risk_state: "unknown"` and `_fetch_risk()` publishes `global_state: "unknown"`; `account_state`,
`risk_allowed` and `system_state` are untouched, and `_derive_state` already maps a non-normal
`global_state` to a warning dashboard. `web/src/lib/guardState.ts` already mapped `unknown` to
`未确认`, so the tape reads `风控 未确认` and the hero reads `护栏未验证` with a warn LED and a
`title` naming the unmeasured budgets.

Two smaller instances of the same class were fixed alongside it. The Pro risk page rendered
`组合回撤 0.00%` from an ungated `max_drawdown_pct` — now `—`, labelled `组合最大回撤`, because the
ledger flags an unmeasured peak with `drawdown_known: false`. And `_fetch_performance()`
serialized a rounded-away negative return as `-0.0`; `_clean_pct` normalises it to `0.0`.

### D26 completion — the source reports `unknown` too

The projection fix above left the source untouched, so `GET /api/risk/overview` still answered
`state: "normal"` with `reason_codes: []` while all three guards were `unavailable`. Four direct
consumers of that field therefore advertised a defence line nobody had verified — the Pro top bar
(`防火墙正常`), the execution firewall card (`运行正常`), the cockpit hero (`风控正常` / `正常守护`) and
the iOS shield/pulse badges — and disagreed on screen with the ticker tape's `风控 未确认`.

`risk_aggregator` now classifies the display state the way the dashboard does: when `check()` allowed
the account but at least one guard came back `unavailable`, `state` is `"unknown"` and the top-level
`reason_codes` carries the guards' own codes (`account_risk_unverified`). The enforcement decision is
untouched — `account_state`, `available_actions`, `emergency_locked` and `guards` are byte-identical —
and `overview_aggregator.global_status()` now derives `risk_allowed` from `account_state`, so the
fail-open decision still publishes `system_state: PAPER_ONLY` instead of a false `RISK_LOCKED`.

Web consumers render the new value as *not verified*, never as a block or a warning: `TradeTopBar`
and `ExecutionCenterPage` read `防线未校验`, `QuantPortfolioHero` reads `风控未校验` / `未校验`, and both
`LiteTopNav` and `TradeRiskPage` add a `亏损限额未生效` chip when entries are allowed but no budget
guard is measurable.

Verified against the running API and in a browser (1440×900, zero page or console errors):
`/api/risk/overview` → `state: "unknown"`, `account_state: "allow"`,
`reason_codes: ["account_risk_unverified"]`, `emergency_locked: false`, actions
`[("emergency_stop", true), ("block_new_entries", true), ("unblock", false)]`, three guards
`unavailable`; `/api/overview/global-status` → `system_state: PAPER_ONLY`, `risk_state: unknown`.
`backend/tests/test_risk_bff.py`, `test_overview_dashboard.py` and `test_bff_integration.py`:
111 passed.

Two Lite display defects of the same class were fixed in the same pass. The firewall header rendered
`回撤 —% / 15%` (a dash with a dangling unit) when the journal drawdown is unknown; it now reads
`回撤未知 / 红线 15%`. And the What-If chain cards rendered a green `推演未触发` while the projection
they read could not run — `未推演 · 冲击 0%` (muted) when no shock is selected, and
`敞口未同步，无法推演` when a shock is selected but exposure or equity is unknown.

### The rule

An empty list proves emptiness only when the read that produced it succeeded, and a status of
`normal` proves a verified defence line only when every guard behind it was measurable. Neither can
be inferred from the shape of the payload alone.

Tests: `backend/tests/test_overview_dashboard.py::TestUnverifiedFirewallDisplayState` (3 cases) and
`backend/tests/test_journal_drawdown_regime.py` (4 cases, 15 in the file). Verified against the
running API rather than by reading the code: `/api/overview/global-status` returns
`risk_state: "unknown"` with `account_risk_unverified` in `reason_codes`;
`/api/overview/dashboard` returns `risk.global_state: "unknown"` and `account.today_pnl_pct: 0.0`
(was `-0.0`); `/api/execution/orders` still returns `state: "data_source_unavailable"` with empty
arrays. A browser probe over `/`, `/risk` and `/trade?tab=review` found no fabricated `$0.00` or
`0.00%` on any of the three routes and no console or page error, with the cockpit hero reading
`护栏未验证`, the tape reading `风控 未确认` and `/risk` reading `全局风险水位 不可测`.

## 6q. A matrix that was never computed is not a quiet one, and a percentage is not a fraction (D27–D28)

### D27 — the correlation guard reported "no correlated positions" when it had computed nothing

`compute_open_correlation_matrix` answered with the same payload for three different situations:
fewer than two open positions, candles that could not be read, and a matrix that really was computed.
The Pro risk page read `high_correlation_pairs.length === 0` as "L3 quiet" and drew a green tier
reading `0 组高相关`, and `CorrelationMatrixCard` explained an unavailable data source as
"当前在跑持仓少于 2 只". A flat 30-day series was worse: Pearson correlation is undefined for zero
variance, and the loop substituted `1.0` / `0.0` for the resulting `NaN`, so a symbol with no price
movement was reported as perfectly — or not at all — correlated.

The payload now says what happened. `state` is one of `ok | insufficient_positions |
data_source_unavailable | not_requested`, and `measured` is `state === "ok"`, so an empty pair list
never reads as "no risk". Symbols whose returns are not finite or have zero variance are dropped
instead of being reported as uncorrelated; a matrix that still contains a non-finite cell returns
`data_source_unavailable`; no cell is substituted. The threshold is the tenant's own
`correlation_threshold` — a stored value outside `(0, 1]` can never be crossed by `|ρ| ≤ 1`, so the
matrix falls back to the service default and the page says so, and the write path now rejects such a
value.

`RiskRulesService.get_effective` additionally treated a stored `null` (or any non-numeric entry) as a
number and raised, which took `/api/risk/rules`, the risk overview, the journal correlation and the
copilot state down with it. `_stored_number` now falls back to the default for an unusable value.

### D28 — a percentage limit above 100 was read back 100x smaller

`PUT /api/risk/rules` stores `value / 100`, and `_to_pct` reads a stored fraction above 1 as a
percentage. Saving `daily_loss_limit = 150` therefore stored `1.5`, and both `GET /api/risk/rules`
and the firewall enforced **1.5%** — verified against the running API, which answered
`daily_loss_limit: 1.5` with `enforced.daily_loss_limit: 1.5` for a saved 150. The three percentage
limits now validate `0 < v ≤ 100` on both write paths (`RiskRulesUpdateRequest` and the copilot
`update_risk_rules` action), the Pro form caps the field at 100 and refuses to save, and `100`
round-trips as `100.0`.

### The rule

A guard's output must say whether it measured, and a number that crosses a unit boundary on its way
to storage must be bounded so that what is read back equals what was written.

Tests: `backend/tests/test_journal_correlation.py` (8 new cases), `test_risk_bff.py` (3 new cases),
`test_copilot_control.py` (1 new case), `test_risk_rules_service.py` (1 new case). Verified against
the running API and in a browser (1440×1100, zero page or console errors): the journal payload
returns `state: "insufficient_positions", measured: false` with the tenant's own `0.85` threshold,
`state: "not_requested"` for the skipped matrix, and `threshold: 0.9` for a legacy stored `1.5`; the
Pro risk page renders the L3 tier as `相关性监测 · 持仓不足 2 只` (neutral) and never a green
`0 组高相关`, and shows the out-of-range banner naming the effective threshold; `PUT` answers 422 for
`150`, `100.5`, `101`, `0` and `-0.3`, and 200 with `daily_loss_limit: 100.0` for `100`.

## 6r. A writer that cannot be read is not a writer (D29)

### D29 — the trade sync never reached the ledger, so three guards measured nothing

`services/dryrun_sync.py` is the only producer of `FREQTRADE_TRADE_OPENED` /
`FREQTRADE_TRADE_CLOSED` ledger events, and every downstream consumer selects on columns it
never filled:

| consumer | selects on |
| --- | --- |
| `OrderMaterializerService.materialize_for_run` | `strategy_run_id` |
| `TradeSyncLoop._publish_account_risk_state` | `freqtrade_run_id` (join to `FreqtradeRun`) |
| `TradeSyncLoop._check_circuit_breaker` | `strategy_run_id` |

`ExecutionLedgerEvent.strategy_run_id` / `freqtrade_run_id` / `tenant_id` are all nullable and
`LedgerRepository.append` does not fill them, so the events were written with all three `NULL`
and matched nothing. Consequences, all of them wrong numbers rather than missing ones:

- `execution_trades` / `execution_positions` stayed empty for every run, so the book reported
  "no positions" while the venue held some.
- The firewall was published `daily_pnl = 0`, `weekly_pnl = 0`, `consecutive_losses = 0` — a
  measured-looking zero that let entries through a breached daily loss limit (D24's blind spot,
  reached by a different road).
- The circuit breaker could never trip, whatever the realized loss.

Two further defects sat on top of it, in the same code path:

1. **The insert could not succeed at all.** `_write_trade_event` put the raw `dryrun_run_id`
   into `normalized_payload`, a `JSONB` column, and the production caller passes
   `FreqtradeRun.id`, a `uuid.UUID`. `json.dumps` raises `TypeError: Object of type UUID is not
   JSON serializable`, so the `INSERT` failed with a `StatementError` on the first trade of every
   sync — swallowed by the bare `except Exception: logger.exception(...)` in `_sync_single_run`.
   The loop logged and carried on; no row was ever written. The payload field is now `str(...)`.
2. **One venue trade reached the ledger once per run.** `FreqtradeRun.api_base_url` is never
   assigned anywhere in `app/`, so `ft_run.api_base_url or settings.freqtrade_url` is the same
   container for every run of a tenant, and `source_event_id` embeds the run UUID so
   `_event_exists` cannot dedupe across runs. Summing the copies would multiply the account's
   realized loss by the number of runs and trip the breaker on a loss that never happened. Both
   PnL consumers now reduce their event list with `_newest_per_trade` (one event per
   `payload["trade_id"]`, newest by venue time).

`sync_trades` / `_write_trade_event` take keyword-only `strategy_run_id` and `freqtrade_run_id`;
`_sync_single_run` passes `ft_run.strategy_run_id` and `ft_run.id`. `_event_exists` additionally
repairs an orphan on the next sync — the `source_event_id` it was called with already names the
run, so the missing correlation is filled in without touching the event's facts or its
`event_hash` (which does not cover these columns). This is a repair, not a migration: no
historical backfill is performed.

### The rule

A producer that writes a row no consumer can select is indistinguishable from a producer that
never ran, and a JSON column that rejects the value it is given is a silent write failure when
the caller catches broadly. A guard fed by such a writer reports a number that was never
measured, which is worse than reporting nothing.

Tests: `backend/tests/test_dryrun_sync.py` (3 new cases: the event carries its run; an orphan is
correlated on the next sync; a synced trade reaches the materialized book),
`backend/tests/test_trade_sync_loop.py` (1 new case: one trade synced by two runs is counted
once).

### Disclosures

- The subsystem is dormant: nothing in `app/` constructs a `FreqtradeRun`, consistent with the
  403 "Tenant execution is not configured" finding (D25 refinement). The defects were latent,
  not currently producing wrong numbers on screen — but they would all have fired at the moment
  the first run was provisioned.
- Once runs are provisioned, the daily/weekly loss guards and the circuit breaker act on real
  numbers **for the first time** and may trip immediately on losses that already happened.
- Residual: `execution_trades` is unique on `(tenant_id, source_system, source_trade_id)` and
  the materializer's lookup matches that key, so a tenant with several runs reading one container
  still attributes each trade to whichever run materialized it last. Fixing the attribution needs
  `strategy_run_id` in the unique key — a migration, which requires owner approval.

## 6s. An unmeasurable statistic is not a zero (D30)

### D30 — factor research reported `0.0` for statistics that could not be computed

`cross_sectional_ic` and `cross_sectional_rank_ic` correlated a factor cross-section against a
return cross-section for every date with at least `MIN_UNIVERSE_SIZE` assets. When either side was
constant, Pearson and Spearman are undefined — scipy emitted `ConstantInputWarning` and returned
`nan` — and the code recorded the result as `0.0`. `CryptoFactorBackend` and `factor_qlib` did the
same for every derived statistic: `ic_ir` and `long_short_sharpe` when the denominator was zero,
`t_stat` when the beta had no dispersion, `r_squared_mean` on an empty regression, `ic_decay` when
the training IC was zero, and `(0.0, 0.0)` for an empty series.

`0.0` is a real and very common measurement in factor research: it is the answer for a factor that
carries no information. An unmeasured statistic rendered identically is a false statement about the
factor, and — because the fabricated observations entered the series — every aggregate built on
them (`ic_mean`, `ic_std`, the HAC standard deviation, the IC-IR) was dragged toward zero.

Fix: `finite_stat` / `round_stat` in `factor_research.py`; a date whose correlation is undefined is
dropped from the IC series instead of recorded as zero; every unmeasurable statistic is `null`;
the `*_valid` booleans now require a measured value; Fama–MacBeth `t_statistics` values are
`number | null` and significance requires a measured `t_stat`; `out_of_sample_test` and
`factor_decay_analysis` return all-`null` early exits instead of zeros.

Web: `metrics` in `web/src/lib/types.ts` is `number | null`, and `FactorRagSubViews.tsx` renders an
unknown value as an em dash in `text-text-3` in both the Qlib and the single-factor blocks.
`fmtMetric` was also hardened — it coerced anything `Number()` accepts, so `true` printed `1.000`,
`""` printed `0.000` and `[5]` printed `5.000`; it now accepts only finite numbers and numeric
strings.

### The rule

A statistic that could not be computed is unknown, never a measured zero. This matters most where
zero is itself a meaningful, frequently observed result: an IC-IR of `0.0` says the factor adds
nothing, and an unmeasured one must not be allowed to say the same thing.

Tests: `backend/tests/test_factor_research.py` (`test_insufficient_data` now asserts `None` for all
three fields; new `test_constant_cross_section_is_dropped_not_recorded_as_zero`) — 93 passed
together with `tests/test_rag_v2_and_qlib_alpha158.py`.

### Disclosures

- The API contract for these metrics changed from `number` to `number | null`. No Swift file
  references `ic_ir`, `ic_mean` or `long_short_sharpe`, so the iOS/macOS clients are unaffected, but
  any external consumer must treat `null` as unknown rather than coerce it to zero.
- A panel that previously showed `0.000` for an IC-IR or a long-short Sharpe may now show `—`.
- `StubFactorBackend` still fabricates random metrics; it is referenced only by its own deprecation
  warning and by tests, and was left as it is.

## 7. iOS handoff (no `macos-app/**` edit)

1. `/api/risk/overview` may now return `reason_codes: ["risk_state_stale"]` and an extra optional
   `state_age_s`. A snapshot the publisher stopped refreshing is **not** healthy and must not be
   drawn as a normal account.
2. `/api/risk/overview` may now also return `reason_codes: ["risk_policy_unavailable"]` — the
   tenant's configured limits could not be read, so the firewall refuses entries rather than
   enforcing the DSL default. `RiskGuard.limit_value` on that response is the *configured* limit,
   which may fall outside `AccountRiskPolicy`'s bounds; a decoder must not assume `≤ 0.1`.
3. `/api/risk/stop-protection` returns `state: "data_source_unavailable"` with
   `freqtrade_db_unavailable` when the Freqtrade trade DB is unreadable. It previously returned
   `healthy` with zero positions; zero positions is now only returned when the DB really was read.
4. `RiskOverviewResponse` gained one optional field only. The non-optional `Double` fields the iOS
   decoder depends on were **not** made nullable.
5. D12 changes no response shape: `SlippageAttributionResponse` is byte-identical, so
   `SlippageItem` decodes unchanged. `GET /attribution/slippage` is now tenant-scoped, so a client
   that previously saw platform-wide rows now sees only its own tenant's. Separately,
   `APIAttribution.getSlippage()` has no caller anywhere in `macos-app/**` — dead code for the iOS
   session to remove or wire up.
6. `/api/v2/backtest/robustness` numbers are now nullable. `in_sample`, `out_of_sample` and every
   `param_grid.cells[]` entry carry `available` + `reason`, and `walk_forward_efficiency` /
   `plateau_positive_pct` may be `null` (with `walk_forward_efficiency_reason`,
   `plateau_cells_evaluated`, `plateau_cells_total`). Two verdicts were added: `DATA_UNAVAILABLE`
   and `INSUFFICIENT_IS_EDGE`. **No client under `macos-app/**` calls this endpoint today**, so no
   decoder needs to change — but any future one must decode these as optionals.
7. `/api/dashboard/kpis` may return `pnl_change_pct`, `sharpe_ratio` and `max_drawdown` as `null`
   (unknown starting wallet, or too few daily returns for a Sharpe). Swift `DashboardKPIs`
   (`Models/Types.swift`) declares them non-optional `Double` and `DashboardKPIsResponse`
   (`Services/APIOverview.swift`) decodes with `var … = 0` plus custom `CodingKeys`, which throws
   `keyNotFound` / `valueNotFound` for a missing or null key — both must become optionals. Two labels
   on the same payload: `win_rate` is `0` when there are **no** closed trades (no trades is not a 0%
   win rate), and `active_strategies` is the **open-trade count**, not a count of strategies.
8. `/api/positions`: `unrealized_pnl` is **unmeasured** — a numeric `0.0` whose `data_source.detail`
   begins `unrealized_pnl_unmeasured`, with the live figure at `/api/execution/orders-positions`.
   `side` now comes from freqtrade's `is_short`, so a short position is no longer reported as `long`.
9. `/api/risk/stop-protection` positions may carry `current_price: 0.0` with `reason_codes` containing
   `current_price_unavailable` and/or `side_unverified`. The numeric sentinel exists only because the
   shared decoder requires a number; `0.0` must never be drawn as a price.
10. `/api/v2/strategies/{id}/workspace` `recent_backtests[].{total_return,win_rate,max_drawdown,sharpe_ratio}`
    are `null` for any run whose `status` is not `completed` (D21), and the representative backtest is
    the newest **completed** run, not `recent_backtests[0]`. `POST /api/v2/backtest`
    (`BacktestRunV2`) still carries `0` defaults, so a client of that endpoint must check `status`
    itself.
11. Units: `/api/orders` `pnl_pct` and every growth `TradeMetrics.*_pct` are **percentage points**;
    `TradeMetrics.max_drawdown_pct` is the largest single-trade loss, not an equity-curve drawdown;
    `profit_factor` may be `null` (no losing trade); and `pct_unit` may be absent on a legacy growth
    report, which is why a candidate cannot be generated from one.
12. D26 adds a **new string value** to two fields iOS already decodes: `/api/overview/global-status`
    `risk_state` and `/api/overview/dashboard` `risk.global_state` may now be `"unknown"` (alongside
    `normal` / `blocked`), with `account_risk_unverified` in `reason_codes`. A decoder that switches
    exhaustively over the old two values must tolerate it; the enforcement fields (`account_state`,
    `system_state`, `emergency_locked`) are unchanged.
13. D25 changes no response shape: `/api/execution/orders` still returns `positions` and `orders` as
    non-optional arrays. An iOS surface that renders "no positions" from an empty array must first
    check `state === "healthy"` — the same empty arrays are returned with
    `state: "data_source_unavailable"` when the broker read failed.
14. `GET /api/risk/overview` `state` may now be `"unknown"` with
    `reason_codes: ["account_risk_unverified"]` while `account_state` stays `"allow"` (D26
    completion): entries are permitted, but no loss guard could be evaluated. `APIRiskBFF` decodes
    `state` with `decodeIfPresent(…) ?? "normal"`, so no decoder change is needed — only a display
    rule. `IOSShieldView` and `IOSPulseView` currently colour the badge from
    `isEmergencyLocked || isManualBlocked` alone, which would draw `UNKNOWN` in `IOSTheme.riskSafe`;
    an unverified firewall must not be painted green, and `PulseViewModel.riskState`'s
    `?? "normal"` fallback must not be reached while the payload says `unknown`.

## 8. Verification

- `backend/tests/test_account_risk_firewall.py` — stale snapshot refused, undated snapshot treated as
  stale, kill switch survives a stale snapshot, fresh snapshot reports its age; plus
  `TestTenantPolicyUnification`: percent→fraction conversion, unusable-threshold fallback,
  out-of-bounds thresholds honoured, `resolve_tenant_policy` → `None`, a tenant-configured 5% daily
  limit enforced at 5% (not the 3% DSL default), configured consecutive-loss limit enforced,
  `risk_policy_unavailable` when the rules are unreadable, explicit policy never overridden,
  tenant-less `check()` keeps the DSL default.
- `backend/tests/test_risk_bff.py` — every guard unavailable with the single `risk_state_stale`
  reason, `state_age_s` exposed, unblock not offered; stop-protection unreadable vs. empty.
- `backend/tests/test_overview_dashboard.py` — the dashboard risk block projects the firewall guards
  (fraction × 100), an unmeasurable guard stays `None`, the firewall's reason codes are carried, and
  `_derive_state` refuses `"healthy"` for an unverified risk block.
- `backend/tests/test_v3_platform.py` — mismatched `broker_provider` / `execution_mode` rejected 422;
  the robustness suite reports `available` on both slices, nulls `sharpe_ratio` / `win_rate` for a
  zero-trade slice, and reports `plateau_cells_evaluated ≤ plateau_cells_total`.
- `backend/tests/test_backtest_robustness_honesty.py` — an empty out-of-sample window is
  `no_candles_in_window` / `DATA_UNAVAILABLE` (not `0.0`); a failed slice is `backtest_failed` with
  `plateau_positive_pct is None`; a zero-trade run keeps its real return and drawdown but reports no
  Sharpe and no win rate; an undefined walk-forward efficiency is `None` +
  `in_sample_sharpe_too_low` + `INSUFFICIENT_IS_EDGE` rather than a sentinel `1.0`; a measured
  efficiency still computes (`0.8` → `ROBUST`); and the plateau share ignores unevaluated cells
  (`2/4` evaluated → `100.0`).
- D15 verified against the running API, not by reading the code: a single-symbol robustness request
  returns a 30-symbol `symbols` array, and the panel now prints that pool, the timeframe and the data
  source, plus the mismatch warning. `npx tsc -b --force` clean after the change.
- D15 additionally verified in a browser end to end (see §6g for the exact rendered strings):
  cloning a blueprint, switching to `研究与验证`, opening `深度绩效与月度` and clicking
  `运行 IS/OOS 稳健性检定` produced a 200 whose disclosure block, mismatch warning and D14
  unavailable-WFE line all rendered. The robustness panel is **not** reachable from the `/factory`
  gallery or from the canvas mode — a probe that clicks the gallery card and stops there sees no
  panel at all, so any future check must enter the studio first.
- `backend/tests/test_backtest_runner.py::test_strategy_comparison_branch_keeps_drawdown_sign_invariant`
  — the multi-strategy parse branch stores `max_drawdown_pct == 22.1` for a Freqtrade
  `max_drawdown` of `-0.221`, so `BacktestRun.max_drawdown` keeps one sign across both branches.
- D16 verified in a browser by a full-route probe that flags any leaf element whose entire text is a
  dash and whose computed colour is saturated (bull / bear / warn / danger). Before the fix it
  reported `/trade` `预估强平警戒价 (1x)—` in `rgb(255, 77, 109)` and the Pro studio's unmeasured
  `最大回撤—` in loss-red; after the fix all 9 Pro routes, all 4 Lite routes and the three studio
  sub-tabs report `[]`.
- `backend/tests/test_slippage_attribution.py` — tenant A cannot read tenant B's rows, a tenantless
  caller sees only legacy rows, a created row is stamped with the caller's tenant and the response
  carries no tenant id, non-positive prices are 422, non-finite prices never reach the table, a
  one-cent slippage is stored as `0.01`, and a fine-tick slippage is never stored as `0`.
- `backend/tests/test_slippage.py` — exact decimal derivation, `signal_price ≤ 0` and NaN raise,
  fine-tick slippage stays non-zero.
- `backend/tests/test_non_finite_json_guard.py` — a non-finite literal anywhere in a body is 422
  (including in a field no schema declares), a finite body still reaches the endpoint, the token
  inside a string is not a literal, malformed JSON and non-JSON bodies keep the router's own 422,
  and a body above the cap is forwarded both declared and chunked.
- D12 on real PostgreSQL 16 (disposable cluster): the full Alembic chain applies with
  `c3d4e5f6a7b8` in it, `slippage_attribution` reports `relrowsecurity = t` with one policy,
  `downgrade -1` removes the column and `upgrade head` restores it, `scripts/verify-tenant-isolation.sh`
  passes end to end (API + RLS + worker bypass), and `scripts/audit-tenant-schema.py` exits 0 with
  `tenant tables: 63 / RLS enabled: 57`.
- `npx tsc -b --force` and `npm run build` clean; Pro and Lite risk routes screenshotted at 1440×900.
- D11 verified in a browser, not by reading the code: with the paper-positions request aborted, the
  exposure tile renders `当前名义敞口— (—)` (previously `$0 (0%)`), and with the request allowed
  through, an empty positions array still renders the real `$0 (0%)`.
- `backend/tests/test_freqtrade_db.py` — 20 tests. The modern schema reproduces the legacy schema's
  KPIs and equity curve **exactly**, `pnl_pct` stays in percentage points, a closed short is labelled
  with its exit side (`BUY`), an open short is reported as `short` with no `unrealized_pnl` key,
  correlations compute on the modern columns, and an unrecognisable schema reads as **unavailable**
  (`is_available() is False`, an explanatory `detail`, empty readers, `total_pnl 0.0` with `None`
  percentages) instead of raising.
- D22 additionally verified end to end against a **51-column** `trades` table generated from
  freqtrade 2026.12's own `Trade` model (mapped columns parsed out of the downloaded source, read
  only): `is_available: True`, `total_pnl -18100.0`, `win_rate 66.7`, `max_drawdown 40.0`,
  `pnl_change_pct -36.2`, `open_positions 1`; the closed short reported `side 'BUY'`, the open short
  `side 'short'` with no `unrealized_pnl` key; correlations returned `[]` because the two symbols
  shared only one common date.
- `backend/tests/test_growth.py::test_legacy_unit_report_cannot_generate_candidate` — a report whose
  persisted `metrics` lost `pct_unit` is refused with **400** and a `percentage` detail, while the
  same report with the marker still generates a candidate (201).
- `git diff --stat` must show no path under `freqtrade/user_data/strategies/**`, or under
  `backend/app/services/` for `adaptive_dna_v3_engine.py`, `apex_monster_engine.py`,
  `macro_donchian_cta_engine.py`, `market_neutral_mom_engine.py`, `strategy_presets.py`,
  `workshop_preset_seed.py`, `shadow_strategy_generator.py`, `shadow_strategy_validation.py`, or
  `live_dsl_runner.py`.

  `decision_engine.py` **is** modified, and is deliberately not in that list: it is the risk-decision
  snapshot service, not a strategy. Its change is a unit fix — the remaining loss budget was computed
  as `limit - abs(currency_pnl)`, subtracting an absolute currency amount from a fraction-of-equity
  limit, and now converts through equity and returns unknown instead of a full budget.

  The four strategy engines and `live_dsl_runner.py` call `AccountRiskFirewall().check(...)` and are
  therefore *affected* by D7 (they now enforce the tenant's configured limits), but their files are
  **not modified** — the change is in the firewall they call.

- D24 in `backend/tests/test_account_risk_firewall.py` — an account nothing ever recorded is
  `allowed` + `account_risk_unverified` with every guard input `None`; activating **and**
  deactivating the kill switch returns to `account_risk_unverified` rather than to a permanent
  `risk_state_stale`; a snapshot that carries realized figures but a zero `equity` is still refused
  with `account_equity_unavailable`; and a foreign tenant reading another tenant's record sees
  `account_risk_unverified` with `daily_pnl is None`, never a measured `0.0`.
- D24 in `backend/tests/test_risk_bff.py` — an unrecorded account reports `state: "normal"`,
  `reason_codes: []` and three guards unavailable under `account_risk_unverified`; and with a stale
  snapshot written through the private writer (`as_of: 0.0`, because `publish_realized_state` always
  stamps the current time) the response carries `risk_state_stale` and **no** `unblock` action.
- D24 in `backend/tests/test_decision_engine.py` — an unrecorded account produces `allow_trade` with
  `account_risk_unverified` in `reason_codes` and `None` for both remaining budgets, while a stale
  snapshot still produces `reject_trade` with `risk_state_stale`.
- D24 verified against the running API, not by reading the code: `GET /api/risk/state` returns
  `allowed: true` / `account_risk_unverified`; kill switch on → blocked, off → allowed again;
  `GET /api/risk/overview` reports `state: "normal"`, `account_state: "allow"`,
  `emergency_locked: false` and all three guards `status: "unavailable"` with
  `reason_codes: ["account_risk_unverified"]`; `POST /api/v2/brokers/orders` with
  `provider_name: "okx"` now fails on `Broker 'okx' is not configured or disabled` instead of on the
  risk gate; and a paper order still fills. The `亏损限额当前未生效` notice was confirmed on a
  screenshot of `/risk`.
- D24 in `backend/tests/test_trade_sync_loop.py::test_equity_unavailable_still_publishes_and_blocks`
  — an unreachable freqtrade `/balance` still publishes the ledger's realized figures with a null
  equity, so `check()` refuses with `account_equity_unavailable` and reports the real
  `daily_pnl == -100.0` next to `equity is None`. Under the D24 rule this is the case that must not
  degrade into "never measured".
- D24 in `backend/tests/test_batch3_roadmap_features.py::test_broker_execution_router_market_routing_and_firewall`
  — an unrecorded broker order is accepted (200), a snapshot written with `as_of: 0.0` is refused
  with **423** and `risk_state_stale`, and a freshly published snapshot is accepted again. This is
  the router-level guard against reintroducing the D24 regression.

## 9. Deferred (recorded, not fixed)

- `execution_slippage` is `filled_price - signal_price` and the row carries no side, so the sign is
  adverse for a buy and favourable for a sell. The `diagnosis` strings spell that ambiguity out
  instead of hiding it, and adding a `side` column would change what every existing row means, so
  the convention is left as-is and recorded here.
- `spread_cost`, `market_impact` and `latency_cost` are summed with `abs(execution_slippage)`, so
  they must be expressed in the same price-per-unit as the slippage. Nothing validates that unit; a
  caller passing currency amounts silently skews the `execution_costs_dominated` diagnosis.
- The H2 R-multiple migration is deferred for the same reason.
- `decision_engine.py:109` calls `firewall.check(account_id)` without a tenant id, so that path keeps
  the DSL default. `evaluate()` has no tenant parameter and no production caller (tests only), so it
  is left untouched rather than half-fixed. Its `firewall.policy` reads agree with what `check()`
  enforces there, because no tenant is resolved.
- `domain/dsl.py:480` declares `account_risk_policy: AccountRiskPolicy` on the DSL model and nothing
  reads it. Whether a strategy's own DSL risk policy should override the tenant's configured rules is
  a product decision, not a correctness fix, so the field is left alone.
- `resolve_tenant_policy` opens one short-lived session per `check()` so a rule change takes effect on
  the next evaluation with no staleness window. If profiling shows this matters on the signal path, the
  fix is a cache **invalidated by `PUT /api/risk/rules`**, not a TTL — a TTL would reintroduce
  displayed ≠ enforced for up to its duration.
- D14 covers the local robustness path only. The optional remote offload
  (`compute_client.py` → Cloud Run, `2026-12-29-cloud-run-compute-offload-design.md`) returns a
  different payload that has no availability fields, so if that path is ever enabled it must adopt
  the same contract before the panel is allowed to render its numbers. It is disabled by default and
  is not exercised by any test today.
- `resolve_universe_candles` ignores an explicit single-symbol list (D15). Making a one-symbol
  universe work would change the backtest numbers every existing single-symbol strategy reports, so
  the substitution is disclosed in the panel rather than removed.
- `POST /api/v2/backtest/robustness` has no `require_trader_role` dependency, so any authenticated
  member — including a read-only one — can trigger a full universe backtest. The global
  `AuthMiddleware` still requires a valid session, so this is an authorization gap rather than an
  open endpoint; tightening it would change who may use an existing feature and is left to the
  product owner.
- `services/shap_service.py` still hardcodes `close_profit`. Against a legacy database the query
  fails and the service falls back to the heuristic attribution, so nothing wrong is displayed, but a
  legacy DB loses its real SHAP attribution. Left as-is: no reader of that output is currently wrong,
  and the fix belongs in the same column-resolution helper as D22.
- `ExecutionTrade.profit_pct` still stores a **ratio** while every `*_pct` field the API serves is
  percentage points (D18). No backfill is needed: the column has only ever been written from
  freqtrade's `profit_ratio` (`order_materializer.py`, `trade_sync_loop.py`, both since the commit
  that introduced them, `ccb01e29`) and no raw-SQL writer exists, so every row is a ratio and the
  conversion stays at the read boundary. Renaming the column would still be a migration and is not
  proposed here.
- Backfilling `growth_reports.metrics` with `pct_unit` — instead of refusing legacy reports — is the
  same kind of migration. Until it is approved, a legacy report can be read but never used to
  generate a strategy candidate.
- D24 makes broker accounts permanently `account_risk_unverified`, because the platform records no
  realized PnL for them at all: `order_materializer.py` recognises only `FREQTRADE_*` ledger events,
  and every CEX adapter's `get_account` exposes `equity` but no daily / weekly realized figure. The
  daily-loss, weekly-loss and consecutive-loss limits are therefore **not enforced** for any real
  broker account, and the risk page says so. Closing that gap means adding a realized-PnL publisher
  per broker (an account-ledger reader, not a fix to the firewall), which is new product surface
  rather than a correctness fix, so it is left to the product owner.
- The same unverified state is what a Redis outage degrades to (§6o). Distinguishing "key absent" from
  "Redis unreachable" in `RuntimeRedisStore._get` would let the firewall keep refusing during an
  outage; today an outage is reported as unmeasurable instead. Making that distinction requires the
  store to surface a transport error rather than a `None`, and no caller currently handles one.
- `_publish_account_risk_state` wraps its whole body in one `try`, so a failure while reading the
  local ledger (rather than freqtrade's `/balance`, which is handled explicitly) still publishes
  nothing and therefore degrades a real freqtrade account to `account_risk_unverified`. Closing that
  needs a "publisher exists, figures unreadable" record carrying a null realized figure; it is left
  alone because the same DB read backs the order path, so a ledger read that fails here means orders
  are failing too.
- D29 leaves `execution_trades` unique on `(tenant_id, source_system, source_trade_id)`. A tenant
  running several `FreqtradeRun`s against one container therefore attributes each materialized
  trade to whichever run materialized it last, and the PnL windows dedupe by `trade_id` rather than
  by run. Correct run attribution needs `strategy_run_id` in that unique key — a migration, so it
  is not performed here. No number is wrong today; only the run a trade is filed under is.
- D29's orphan repair correlates events the next sync happens to touch. Ledger rows written before
  the correlation existed and never re-synced stay unreadable by the materializer and the loss
  windows; correlating them in bulk is a data backfill and is not performed here.
