# Percent-unit honesty (2027-01-01)

Status: Implemented in the working tree (not committed)

Extends `2027-01-01-risk-data-honesty-design.md` (D1–D13) and
`2027-01-01-web-live-data-polish-design.md` (W9).

Scope: every percentage that crosses the API → web boundary, traced from the value's producer to
the component that prints it.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every
strategy description string, `STARTER_TEMPLATES`, and the `volume_ratio` computation.
`macos-app/**` is not edited.

---

## 1. Method

Each percent-like field was traced producer → schema → hook → component and its unit recorded at
every hop. A field is a defect when the unit changes silently between two hops, when a magnitude
test is used to *guess* the unit, or when the printed precision rounds a non-zero value to zero.

## 2. P1 — `avg_loss_pct` averaged two units

| hop | file:line | unit |
|---|---|---|
| column | `backend/app/domain/order.py:75` `ExecutionTrade.profit_pct` | freqtrade `profit_ratio` (0.015 = +1.5%) |
| writers | `backend/app/services/order_materializer.py:91,112`, `backend/app/workers/trade_sync_loop.py:294-297` | ratio, verbatim from `profit_ratio` |
| reader | `backend/app/services/failure_clustering.py:302-303` | `raw * 100 if abs(raw) <= 1 else raw` — **still a ratio for a leveraged loss** |
| cluster mean | `backend/app/services/failure_clustering.py:108,118` | averages the mixed values |
| render | `web/src/features/growth/FailureClusteringPage.tsx:121` `均 {fmt2(c.avg_loss_pct)}%` | percent |

A leveraged trade with `profit_ratio = -1.35` (135% of stake lost) passed the magnitude test and
was reported as **1.35%** — a 100× understatement — and a cluster holding both a `-1.35` and a
`-0.02` trade averaged `-1.69%` instead of `-68.50%`.

The conversion is now unconditional, because both writers store a ratio:

```python
# ExecutionTrade.profit_pct stores freqtrade's profit_ratio (0.015 = +1.5%), so
# the conversion is unconditional. A leveraged loss exceeds 1.0, and a magnitude
# test would leave it in ratio units and report a -135% loss as -1.35%.
pct_display = float(t.profit_pct or 0.0) * 100.0
```

The paper ledger path (`PaperSignalPosition.pnl_pct`, `failure_clustering.py:352`) already supplies
percent, so `cluster_failures` still receives percent from both paths. The ratio thresholds in
`_auto_label` (`failure_clustering.py:504-514`, `-0.02` / `-0.05`) are unchanged — they read the
raw column, not the display value.

Regression: `backend/tests/test_failure_clustering_real.py::test_summary_reports_leveraged_loss_in_percent`
inserts one `profit_pct = -1.35` trade and asserts that a cluster reports `-135.0` and that none
reports `-1.35`. `pytest tests/test_failure_clustering_real.py tests/test_failure_clustering.py`
→ **15 passed**.

## 3. Verified correct — no change

Traced end to end, producer and consumer agree:

- **Backtest metrics** (`win_rate`, `total_return`, `max_drawdown`, `alpha`, `benchmark`) —
  `backtest_handler.py`, `backtest_runner.py`, `universe_backtest_service.py`,
  `backtest_robustness_service.py` → `BacktestSimulationPage`, `StrategyCardGrid`,
  `RunCompareStrip`, `FactoryTopBar`, `StrategyStudioView`, `StudioDeepDiagnostics`,
  `StrategyCatalogView`, `V3RobustnessAndDeployPanel`. Win rates are persisted as **percent**, so
  `StrategyCatalogView.normalizeWinRate` no longer rescales a genuine `0.5%` to `50%`.
- **Attribution / contribution / netting** — `universe_backtest_service.py`,
  `strategy_group_service.py` → `StrategyGroupPanel`.
- **Journal, paper and freqtrade PnL** — `portfolio_journal_service.py`, `paper_signal_service.py`,
  `freqtrade_db.py` → `TradeReviewPanel`, `AILiteCockpitPage`, `ExecutionCenterPage`,
  `QuantPortfolioHero`, `ResearchStatsPage`, `AutomationPipelineRail`.
- **Risk thresholds and remaining budget** — `risk_rules_service.py`, `risk_bff.py` (the `PUT /100`
  is symmetric), `overview_aggregator.py`, `bff/risk_aggregator.py` → `RiskCenterPage`,
  `LiteRiskCenterPage`, `AILiteCockpitPage`, `TradeRiskPage`.
- **Market, sector and funding data** — `market_snapshot_service.py`, `sector_catalog.py` →
  `OpportunityMatrixPanel`, `RadarReplayStage`, `RadarVerdictTicket`.
- **Research and factors** — `research/tool_registry.py`, `factor_qlib.py`, `factor_research.py` →
  `ResearchReportShowcase`, `FactorRagSubViews`.
- **Confidence, scores and sentiment** — `research/report_builder.py`, `routers/signals_v2.py`,
  `routers/ai_research.py`, `manipulation/model_interface.py`, `manipulation/case_repository.py`,
  `routers/sentiment.py`, `live_readiness_service.py` → `ReasoningProcessPanel`,
  `AgentExecutionGraph`, `AIReasoningTheater`, `DebateReportPanel`, `SignalCenterPage`,
  `RadarModalsAndDrawers`, `MarketSentimentPage`, `LiveReadinessPage`, `AppSidebar`,
  `LiveIgnitionDrawer`.
- **Growth, structure, position sizing and DSL** — `growth/trade_analyzer.py`, `routers/growth.py`,
  `structure_matrix_service.py`, `domain/dsl.py`, `routers/trace.py`, `routers/system.py`,
  `routers/v3_platform.py`, `apex_monster_engine.py`, `adaptive_dna_v3_engine.py` →
  `GrowthReviewPage`, `SymbolChartDrawer`, `AIStrategyBuilderModal`, `InteractiveLogicTree`,
  `PositionSizingNode`, `StrategyStudioView`, `ChainReplay`, `SystemPages`,
  `V3ExecutionToolsPanel`.
- **Not on the wire, or never rendered** (no display defect): `structure/execution_safety.py:39`
  `spread_pct`, `position_calculator.py:33,41,58`, `v3Hooks.ts:142-162`, `trace.py:242`,
  `trading.py:352`.

`depth.py:259` `spread_pct` is a percent and `DepthLadder.tsx` prints it with `%`;
`manipulation._completeness` is a 0..1 fraction consumed only through `radarHelpers.normalizePct`.

## 4. Convention kept

`formatSignedPct` (`web/src/lib/format.ts:51`) prints a value that rounds to zero at the requested
precision **without a sign**, so a `-0.0004%` drift never renders as `-0.00%`. That matches the
two-decimal convention exchanges use for 24h change and is left as it is. `signedTone` follows the
same threshold so a value printed as `0.00%` is never painted as a gain or a loss.

## 5. Coarse precision — a non-zero value must never be rounded away

Eight surfaces printed a percentage with `toFixed(0)` / `toFixed(1)`, so a real but small value was
rounded to a measured zero (`0%`, `0.0%`). They now use `formatPct`, which keeps the full decimal
expansion below the requested precision (`formatAmount`): `formatPct(0.4, 0)` prints `0.40%`, not
`0%`.

| surface | before | after |
|---|---|---|
| `VoltTickerTape.tsx:178` 日损余量 | `toFixed(0)%` | `formatPct(dailyLeft, 0)` |
| `AILiteCockpitPage.tsx:1131,1723` 仓位利用率 / 空闲 | `toFixed(0)%` | `formatPct(…, 0)` |
| `LiteRiskCenterPage.tsx:502` 敞口 | `toFixed(0)%` | `formatPct(exposurePct, 0)` |
| `QuantPortfolioHero.tsx:240,305` 模拟胜率 | `toFixed(0)%` | `formatPct(…, 0)` |
| `QuantPortfolioHero.tsx:595` 板块涨跌 | `avg_change_pct.toFixed(1)%` | `{sign}{formatPct(Math.abs(…), 1)}` |
| `ExecutionCenterPage.tsx:727` 胜率 | `toFixed(0)%` | `formatPct(paperWinRate, 0)` |
| `RadarSuspectMatrix.tsx:424` 24h 涨跌 | `toFixed(1)%` | `{sign}{formatPct(Math.abs(…), 1)}` |

The signed sites keep their explicit sign and colour rule (`value >= 0 ? "+" : "-"`), so an exact
zero still prints `+0.0%` — the sign convention is unchanged; only the magnitude is no longer
rounded away. Units were verified as percent (0–100) at every computation site before the change:
`dashboard.ts:33` `dailyLossRemainingPct`, `AILiteCockpitPage.tsx:789,791`,
`LiteRiskCenterPage.tsx:186`, `CombatTerminalPage.tsx:600`, `cex/paper.py:236`, and
`radarHelpers.ts:246` (`ScannerHitItem.change_24h_pct`).
