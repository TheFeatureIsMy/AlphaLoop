# Overfitting Gate Design (P0)

> Status: Accepted · Date: 2027-01-02
> Parent roadmap: `2027-01-02-personal-first-oss-integration-design.md` (Item #1, P0)

## 1. Problem & Goal

AlphaLoop lets strategies enter the system from multiple sources (`manual`, `research`/presets, `copilot`, `shadow`, `ai_generated`). Previously:

- `backtest_robustness_service.py` only performed a single IS/OOS split plus a 2D SL/TP grid, with no rolling walk-forward, no trade-bootstrap Monte Carlo, no multiple-testing adjustment (Deflated Sharpe Ratio), and no Combinatorially Symmetric Cross-Validation (PBO).
- Even worse, robustness results were advisory UI output only — `StrategyPromotionService` promoted `PAPER_RUNNING -> PAPER_PASSED` and `LiveSmallService` evaluated `live_small` preconditions without ever checking whether the strategy's exact DSL passed anti-overfitting validation.

**Goal:** Turn `backtest_robustness_service.py` into a 5-pillar statistical anti-overfitting engine, persist evaluations keyed by `dsl_hash`, and enforce a **fail-closed hard gate** on every promotion / live-deployment path regardless of strategy source.

## 2. Five Statistical Pillars

All statistical calculations are implemented in pure Python + NumPy (no `scipy` dependency) and obey AlphaLoop's honesty invariants: unmeasurable metrics return `available: false` and `null` values (never fabricated zeros or non-finite floats).

### 2.1 Rolling Walk-Forward (`rolling_walk_forward`)
- Chronological sliding $K$-fold walk-forward (`wf_folds=4`, clamped `[2, 8]`) over aligned bars $T$.
- Partition $T$ into $K + 2$ equal segments ($w = \lfloor T / (K + 2) \rfloor$). Fold $k$ trains on $[k w, (k+2)w - g)$ (with purge gap $g \ge 1$ bar) and tests strictly out-of-sample on $[(k+2)w, (k+3)w)$, guaranteeing disjoint chronological OOS folds.
- Auto-reduces $K$ when $T$ is short while preserving the 25-bar slice minimum; if fewer than 2 valid folds can be formed, returns `available: false, reason: "insufficient_bars_for_rolling_wf"`.
- Aggregates: `folds_evaluated`, `oos_positive_folds`, `oos_positive_fold_ratio`, `mean_oos_sharpe`, `median_oos_sharpe`, `mean_wfe`, `total_oos_trades`, `combined_oos_return_pct`.

### 2.2 Trade-Bootstrap Monte Carlo (`monte_carlo`)
- Extracts portfolio-level per-trade returns $r_i = \text{profit}_i / \text{initial\_capital}$ from full-sample closed trades (falls back to `profit_pct / 100 / max_open_trades` if `profit` is absent; clamped $> -0.9999$).
- Requires $\ge 5$ closed trades; otherwise `available: false, reason: "insufficient_trades"`.
- Deterministic RNG (`seed=42`), `n_runs=500` (clamped `[0, 5000]`), resampling with replacement.
- Prepends initial equity `1.0` before computing peak-to-trough drawdown so losses starting on trade 1 are included.
- Outputs: `return_p5_pct`, `return_p25_pct`, `return_p50_pct`, `return_p75_pct`, `return_p95_pct`, `max_drawdown_p50_pct`, `max_drawdown_p95_pct`, `prob_positive_pct`, `prob_ruin_pct` (drawdown $\ge 30\%$).

### 2.3 Deflated Sharpe Ratio — DSR (`deflated_sharpe`)
- Bailey & López de Prado (2014): adjusts observed per-bar Sharpe ratio $\widehat{SR}$ for non-normality (sample skewness $\hat{\gamma}_3$, Pearson kurtosis $\hat{\gamma}_4$ where Normal $= 3$) and multiple testing across $N$ trials (`max(explicit_n_trials, evaluated_grid_variants)`).
- Expected maximum Sharpe under $N \ge 2$ trials:
  $$SR_0 = \sqrt{V[\{\widehat{SR}_k\}]} \cdot \left[(1 - \gamma)\,\Phi^{-1}\!\left(1 - \frac{1}{N}\right) + \gamma\,\Phi^{-1}\!\left(1 - \frac{1}{N e}\right)\right]$$
  where $\gamma \approx 0.5772156649$ is Euler–Mascheroni and $V$ is cross-sectional variance of non-annualized variant Sharpe ratios (falling back to $1/(T-1)$ when unavailable). For $N = 1$, $SR_0 = 0$.
- Non-normal standard error:
  $$\widehat{\sigma}(\widehat{SR}) = \sqrt{\frac{\max\!\left(1 - \hat{\gamma}_3 \widehat{SR} + \frac{\hat{\gamma}_4 - 1}{4}\widehat{SR}^2,\; 10^{-9}\right)}{T - 1}}$$
- $\text{DSR} = \Phi\!\left(\frac{\widehat{SR} - SR_0}{\widehat{\sigma}(\widehat{SR})}\right) \in [0, 1]$ and $\text{PSR} = \Phi\!\left(\frac{\widehat{SR}}{\widehat{\sigma}(\widehat{SR})}\right) \in [0, 1]$.
- Normal CDF via `math.erf`; Normal quantile via Acklam's rational approximation ($< 1.15 \times 10^{-9}$ error).
- Requires $T \ge 20$ bars, positive return std, and $\ge 5$ closed trades.

### 2.4 Probability of Backtest Overfitting — PBO via CSCV (`pbo`)
- Bailey, Borwein, López de Prado & Zhu (2017): Combinatorially Symmetric Cross-Validation over the $(T \times N)$ per-bar return matrix $M$ gathered from the base DSL + evaluated SL/TP grid variants (zero extra backtest passes).
- Requires $N \ge 4$ non-degenerate variants and an even subset count $S \in \{8, 6, 4\}$ with $\ge 15$ bars per block ($T \ge 60$).
- For every balanced partition $c \in \binom{S}{S/2}$ into IS blocks $J$ and OOS blocks $\bar{J}$:
  - Select IS-optimal variant $n^* = \arg\max_n SR_{IS}(n)$.
  - Compute OOS relative rank $\omega_c = \frac{\text{midrank}(s_{OOS, n^*})}{N + 1} \in (0, 1)$ and logit $\lambda_c = \ln(\omega_c / (1 - \omega_c))$.
- $\text{PBO} = \frac{1}{C} \sum_c \mathbf{1}[\lambda_c \le 0] \in [0, 1]$, plus `logit_median`, `prob_oos_loss_pct`, and `degradation_slope`.

### 2.5 Parameter Plateau (`param_grid`)
- Existing 2D SL × TP sensitivity grid (`plateau_positive_pct`), reused for both plateau check and PBO matrix $M$.

## 3. Hard Gate Thresholds (`OverfittingGatePolicy`)

All 5 pillars must pass (fail-closed; `insufficient_data` never passes):

| Pillar | Default Threshold | Blocking Codes |
|---|---|---|
| Rolling Walk-Forward | `folds_evaluated >= 2`, `total_oos_trades >= 5`, `oos_positive_fold_ratio >= 0.50`, `mean_oos_sharpe >= 0.30`, `mean_wfe >= 0.40` | `wf_unavailable`, `wf_insufficient_oos_trades`, `wf_positive_fold_ratio_low`, `wf_oos_sharpe_low`, `wf_wfe_low` |
| Trade-Bootstrap MC | `available`, `prob_positive_pct >= 60.0`, `max_drawdown_p95_pct <= 35.0` | `mc_unavailable`, `mc_prob_positive_low`, `mc_tail_drawdown_high` |
| Deflated Sharpe | `available`, `dsr >= 0.55` | `dsr_unavailable`, `dsr_below_threshold` |
| PBO (CSCV) | `available`, `pbo <= 0.50` | `pbo_unavailable`, `pbo_above_threshold` |
| Parameter Plateau | `plateau_positive_pct >= 50.0` | `plateau_unavailable`, `plateau_below_threshold` |

## 4. Persistence & DSL-Hash Binding

New table `overfitting_gate_evaluations` (ORM `OverfittingGateEvaluation` in `app/domain/strategy.py`, Alembic migration with PostgreSQL RLS matching `slippage_attribution`):

- `id` (UUID PK), `tenant_id` (FK `tenants.id`, nullable), `strategy_id` (UUID, nullable, indexed), `strategy_version_id` (UUID, nullable, indexed), `dsl_hash` (String(128), not null, indexed)
- `passed` (Boolean, not null), `status` (String(32): `PASSED` / `FAILED` / `INSUFFICIENT_DATA`), `verdict` (String(32))
- `data_source_mode` (String(32)), `timeframe` (String(16)), `n_trials` (Integer)
- `summary_metrics` (JSON), `blocking_reasons` (JSON), `report_payload` (JSON)
- `evaluated_at` (DateTime), `created_at` (DateTime)

**Hash binding invariant:** Lookups match the **latest** evaluation for the exact `dsl_hash` (optionally scoped to `strategy_version_id` and `tenant_id`). Any edit to the DSL changes `dsl_hash`, automatically invalidating prior gate passes. Furthermore, if the **latest** evaluation for a `dsl_hash` failed, an older passing row does not override it (unless re-run and passed). Evaluations run on synthetic/offline benchmark data (`data_source_mode == "offline_benchmark"`) are marked `data_source_mode="offline_benchmark"` and are **rejected** by production promotion unless explicitly allowed in criteria (`allow_offline_benchmark_gate=False` by default).

## 5. Enforcement Points (All Strategy Sources)

1. **`StrategyPromotionService`** (`PAPER_RUNNING -> PAPER_PASSED`):
   - `PromotionCriteria.require_overfitting_gate: bool = True`, `max_gate_age_days: int = 90`, `allow_offline_benchmark_gate: bool = False`.
   - Enforced unconditionally across all `StrategyV2.source_type` values (`manual`, `research`, `copilot`, `shadow`, `preset`, etc.).
   - Writes `overfitting_gate_evaluation_id` and summary into `ALPHALOOP_STRATEGY_PROMOTED` ledger event.
2. **`LiveSmallService` / `precondition_checker.py` + `RunHistoryStatsRepository`**:
   - Adds 8th precondition `overfitting_gate_passed` (defense-in-depth so `live_small` cannot start if DSL changed or gate never passed).
3. **`POST /api/v2/execution/deployments`**:
   - Non-paper/non-demo execution modes (`live`, `live_small`, `broker_live`, etc.) require a passing `OverfittingGateEvaluation` for `compute_dsl_hash(dsl)` and return HTTP 422 with `reason_codes: ["overfitting_gate_failed"]` when blocked. Paper & broker_demo deployments remain unblocked for simulation.
4. **API endpoints**:
   - `POST /api/v2/backtest/robustness`: backward-compatible response extended with `dsl_hash`, `rolling_walk_forward`, `monte_carlo`, `deflated_sharpe`, `pbo`, `overfitting_gate`, `gate_evaluation_id`. Persists evaluation when `persist_gate=True` or `strategy_version_id` is supplied.
   - `GET /api/v2/backtest/robustness/gate-status`: query latest persisted gate evaluation by `strategy_version_id` or `dsl_hash`.

## 6. Acceptance Criteria

1. Pure-math unit tests validate DSR, PSR, PBO (CSCV), Rolling WF, and Trade-Bootstrap MC against analytical properties and synthetic overfit vs genuine-edge cases.
2. All existing honesty tests (`test_backtest_robustness_honesty.py`) pass with zero regressions.
3. Promotion & live-small tests prove strategies from any source (`manual`, `copilot`, `shadow`, `research`) are blocked without a passing gate, blocked on DSL modification (hash mismatch), blocked if evaluated only on offline benchmark (when disallowed), and promoted once passed.
4. Preset benchmark script evaluates all presets in `strategy_presets.py` and produces a full report proving clearly overfit/weak presets are blocked by the gate.
