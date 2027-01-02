import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useActiveContext } from "@/lib/activeContext";
import { accountEquity } from "@/lib/dashboard";
import { useDashboard } from "@/lib/hooks";

/* ── 1. Managed Multi-Asset Strategy Deployments ── */

export interface StrategyDeploymentItem {
  id: number;
  name: string;
  strategy_id?: string | null;
  strategy_version_id?: string | null;
  symbols: string[];
  universe_mode?: "explicit" | "dynamic_screener" | "scanner_replay" | string;
  universe_top_k?: number | null;
  engine_profile?: string | null;
  timeframe: string;
  broker_provider: "paper" | "okx" | "alpaca" | "futu" | "longport" | "qmt_bridge";
  execution_mode: "paper" | "broker_demo" | "live";
  engine_driver?: "native_oms" | "nautilus_sidecar";
  sidecar_metadata?: Record<string, unknown>;
  status: "active" | "paused" | "stopped";
  capital_budget: number;
  risk_per_trade_pct: number;
  max_open_positions: number;
  stop_loss_pct: number;
  take_profit_pct: number;
  last_evaluated_at?: string | null;
  last_signal?: string | null;
  last_error?: string | null;
  total_orders: number;
  realized_pnl: number;
  unrealized_pnl?: number;
  total_pnl?: number;
  /** False when `unrealized_pnl` is a placeholder: only the paper ledger is read server-side. */
  unrealized_pnl_known?: boolean;
  /** False when `total_pnl` covers realized P&L only and must not be shown as a total return. */
  total_pnl_known?: boolean;
  open_positions_count?: number;
  closed_trades_count?: number;
  win_rate?: number | null;
  created_at?: string | null;
}

export function useStrategyDeployments() {
  return useQuery({
    queryKey: ["execution", "deployments"],
    queryFn: () => api.get<{ deployments: StrategyDeploymentItem[]; total: number }>("/api/v2/execution/deployments"),
    refetchInterval: 20_000,
  });
}

export function useCreateDeployment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      strategy_id?: string;
      strategy_version_id?: string;
      dsl?: Record<string, unknown>;
      symbols: string[];
      timeframe: string;
      broker_provider: string;
      execution_mode: string;
      engine_driver?: "native_oms" | "nautilus_sidecar";
      capital_budget: number;
      risk_per_trade_pct: number;
      max_open_positions: number;
      stop_loss_pct: number;
      take_profit_pct: number;
    }) => api.post<StrategyDeploymentItem>("/api/v2/execution/deployments", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution", "deployments"] });
    },
  });
}

export function useControlDeployment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: "pause" | "resume" | "stop" | "run-now" }) =>
      api.post<{ deployment: StrategyDeploymentItem; evaluation?: Record<string, unknown>; synced?: boolean }>(
        `/api/v2/execution/deployments/${id}/${action}`
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution", "deployments"] });
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
    },
  });
}

export function useDeleteDeployment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del(`/api/v2/execution/deployments/${id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution", "deployments"] });
    },
  });
}

export interface ExecutionDriverInfo {
  driver: "native_oms" | "nautilus_sidecar";
  label: string;
  status: string;
  healthy: boolean;
  configured?: boolean;
  detail?: string;
  best_for?: string;
}

export function useExecutionDriversStatus() {
  return useQuery({
    queryKey: ["execution", "drivers"],
    queryFn: () =>
      api.get<{ default_driver: string; drivers: ExecutionDriverInfo[] }>("/api/v2/execution/drivers"),
    refetchInterval: 30_000,
  });
}

export interface NautilusBundleResponse {
  deployment_id: number;
  tenant_id: number;
  engine_driver: string;
  strategy_filename: string;
  strategy_class: string;
  venue: string;
  instrument_id: string;
  bar_type: string;
  strategy_code: string;
  launch_command: string;
}

export function useFetchNautilusBundle() {
  return useMutation({
    mutationFn: (deploymentId: number) =>
      api.get<NautilusBundleResponse>(`/api/v2/execution/deployments/${deploymentId}/nautilus-bundle`),
  });
}

/* ── 2. Institutional R-Multiple Position Sizer & Unified Paper Account ── */

export interface PositionSizeResponse {
  symbol: string;
  market: string;
  side: string;
  entry_price: number;
  stop_loss: number;
  take_profit?: number | null;
  account_equity: number;
  risk_pct: number;
  risk_budget: number;
  stop_distance: number;
  stop_distance_pct: number;
  recommended_qty: number;
  notional_value: number;
  equity_utilization_pct: number;
  leverage: number;
  reward_risk_ratio?: number | null;
  est_liquidation_price?: number | null;
  lot_rule: string;
  warnings: string[];
}

export function usePositionSizer() {
  return useMutation({
    mutationFn: (body: {
      symbol: string;
      side: "buy" | "sell";
      entry_price: number;
      stop_loss: number;
      take_profit?: number;
      account_equity: number;
      risk_pct: number;
      leverage?: number;
      max_position_pct?: number;
    }) => api.post<PositionSizeResponse>("/api/v2/brokers/position-size", body),
  });
}

export interface PaperBrokerAccount {
  provider: string;
  mode?: string;
  currency?: string;
  starting_equity: number;
  equity: number;
  cash: number;
  buying_power: number;
  used_margin: number;
  frozen_margin: number;
  realized_pnl: number;
  unrealized_pnl: number;
  total_pnl: number;
  open_count: number;
  pending_count: number;
  closed_count: number;
  cancelled_count: number;
  win_rate_pct: number | null;
  cleared_count?: number;
}

export function usePaperBrokerAccount() {
  return useQuery({
    queryKey: ["brokers", "paper-account"],
    queryFn: () => api.get<PaperBrokerAccount>("/api/v2/brokers/paper/account"),
    refetchInterval: 15_000,
  });
}

/**
 * Equity of the account the terminal is currently trading: the simulated ledger in paper mode, the
 * live balance otherwise. Every surface that shows account equity must read this, so the ticker
 * tape and the sidebar can never report different numbers for the same account.
 */
export function useActiveAccountEquity() {
  const { accountMode } = useActiveContext();
  const { data: dashboard } = useDashboard();
  const { data: paperAccount } = usePaperBrokerAccount();
  const isPaper = accountMode === "paper";
  return {
    isPaper,
    equity: isPaper ? paperAccount?.equity ?? null : accountEquity(dashboard),
  };
}

export function useResetPaperAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { starting_equity: number; clear_positions?: boolean }) =>
      api.post<PaperBrokerAccount>("/api/v2/brokers/paper/account/reset", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["brokers", "paper-account"] });
      void qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      void qc.invalidateQueries({ queryKey: ["signals"] });
      void qc.invalidateQueries({ queryKey: ["journal"] });
    },
  });
}

/* ── 3. Trading Journal, Unified Equity Curve & Correlation Matrix ── */

export interface JournalOverviewResponse {
  summary: {
    total_equity_usd: number;
    broker_equity_usd: number;
    paper_equity_usd: number;
    daily_pnl_usd: number;
    drawdown_pct: number;
    max_drawdown_pct?: number;
    breakdown: Record<string, number>;
    closed_trades: number;
    win_rate_pct: number;
    total_realized_pnl_usd: number;
    /** False when the figure was never measured; the number above is then a placeholder. */
    total_equity_known?: boolean;
    broker_equity_known?: boolean;
    daily_pnl_known?: boolean;
    drawdown_known?: boolean;
    total_realized_pnl_known?: boolean;
  };
  equity_curve: Array<{
    date: string;
    total_equity_usd: number;
    broker_equity_usd: number;
    paper_equity_usd: number;
    daily_pnl_usd: number;
    daily_return_pct: number;
    drawdown_pct: number;
  }>;
  calendar_pnl: Array<{
    date: string;
    pnl_usd: number;
    trades: number;
    wins: number;
  }>;
  trades: Array<{
    trade_ref: string;
    journal_id?: number | null;
    account_mode: string;
    symbol: string;
    side: string;
    source_type?: string | null;
    entry_price: number;
    exit_price?: number | null;
    pnl_usd: number;
    pnl_pct: number;
    r_multiple?: number | null;
    mfe_pct?: number | null;
    mae_pct?: number | null;
    setup_tag?: string | null;
    mistake_tags: string[];
    notes: string;
    exit_reason?: string | null;
    closed_at?: string | null;
  }>;
  source_expectancy: Array<{
    source: string;
    trades: number;
    win_rate_pct: number;
    avg_win_usd: number;
    avg_loss_usd: number;
    /** False when the bucket has no winning / no losing trade, so the average is undefined. */
    avg_win_known?: boolean;
    avg_loss_known?: boolean;
    expectancy_usd: number;
    total_pnl_usd: number;
  }>;
  correlation: {
    symbols: string[];
    matrix: number[][];
    high_correlation_pairs: Array<{ a: string; b: string; correlation: number }>;
    threshold: number;
    /** `ok` | `insufficient_positions` | `data_source_unavailable` | `not_requested` */
    state?: string;
    /** False whenever no matrix was computed, so an empty pair list never reads as "no risk". */
    measured?: boolean;
  };
}

export function useJournalOverview(
  accountMode: "all" | "paper" | "broker_demo" | "live" = "all",
  options?: { includeCorrelation?: boolean },
) {
  const includeCorrelation = options?.includeCorrelation ?? true;
  return useQuery({
    queryKey: ["journal", "overview", accountMode, includeCorrelation],
    queryFn: () =>
      api.get<JournalOverviewResponse>(
        `/api/v2/journal/overview?account_mode=${accountMode}&include_correlation=${includeCorrelation ? "true" : "false"}`,
      ),
    refetchInterval: 45_000,
  });
}

export function useCaptureEquitySnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post("/api/v2/journal/snapshot", {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["journal"] });
    },
  });
}

export function useUpsertJournalEntry() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      trade_ref: string;
      account_mode?: "paper" | "broker_demo" | "live";
      symbol: string;
      side?: string;
      entry_price?: number;
      exit_price?: number;
      pnl_usd?: number;
      pnl_pct?: number;
      r_multiple?: number;
      mfe_pct?: number;
      mae_pct?: number;
      setup_tag?: string;
      mistake_tags?: string[];
      notes?: string;
    }) => api.post("/api/v2/journal/entries", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["journal"] });
    },
  });
}

/* ── 4. Custom Price / Indicator / Drawdown Alert Rules ── */

export interface PriceAlertRuleItem {
  id: number;
  symbol: string;
  market: string;
  condition_type:
    | "price_above"
    | "price_below"
    | "change_pct_above"
    | "change_pct_below"
    | "rsi_below"
    | "rsi_above"
    | "drawdown_above";
  threshold: number;
  channels: string[];
  note: string;
  enabled: boolean;
  cooldown_minutes: number;
  last_triggered_at?: string | null;
  last_observed_value?: number | null;
  trigger_count: number;
  created_at?: string | null;
}

export function usePriceAlerts() {
  return useQuery({
    queryKey: ["alerts-v2"],
    queryFn: () => api.get<{ alerts: PriceAlertRuleItem[]; total: number }>("/api/v2/alerts-v2"),
    refetchInterval: 30_000,
  });
}

export function useCreatePriceAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      symbol: string;
      condition_type: PriceAlertRuleItem["condition_type"];
      threshold: number;
      channels: string[];
      note?: string;
      cooldown_minutes?: number;
    }) => api.post<PriceAlertRuleItem>("/api/v2/alerts-v2", body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["alerts-v2"] }),
  });
}

export function useUpdatePriceAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; enabled?: boolean; threshold?: number }) =>
      api.patch<PriceAlertRuleItem>(`/api/v2/alerts-v2/${id}`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["alerts-v2"] }),
  });
}

export function useEvaluatePriceAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api.post<{ alert: PriceAlertRuleItem; result: { triggered: boolean; observed?: number; reason?: string } }>(
        `/api/v2/alerts-v2/${id}/evaluate`,
        {}
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["alerts-v2"] }),
  });
}

export function useDeletePriceAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del(`/api/v2/alerts-v2/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["alerts-v2"] }),
  });
}

/* ── 5. Backtest Anti-Overfitting Robustness & Python Export ── */

export interface RobustnessSliceMetrics {
  /** False when the slice could not be measured; the numbers are then null, never zero. */
  available: boolean;
  /** `no_candles_in_window` | `backtest_failed` | `metrics_incomplete` | `no_trades` | null */
  reason: string | null;
  total_return: number | null;
  sharpe_ratio: number | null;
  max_drawdown: number | null;
  win_rate: number | null;
  total_trades: number | null;
}

export interface RollingWalkForwardFold {
  fold_index: number;
  is_bars: number;
  oos_bars: number;
  in_sample: RobustnessSliceMetrics;
  out_of_sample: RobustnessSliceMetrics;
  wfe: number | null;
  wfe_reason: string | null;
  verdict: string;
}

export interface RollingWalkForwardReport {
  available: boolean;
  reason: string | null;
  folds_requested: number;
  folds_evaluated: number;
  folds_with_oos_trades: number;
  oos_positive_folds: number;
  oos_positive_fold_ratio: number | null;
  mean_oos_sharpe: number | null;
  median_oos_sharpe: number | null;
  mean_wfe: number | null;
  total_oos_trades: number;
  combined_oos_return_pct: number | null;
  purge_bars: number;
  folds: RollingWalkForwardFold[];
}

export interface MonteCarloReport {
  available: boolean;
  reason: string | null;
  runs: number;
  trade_count: number;
  return_p5_pct: number | null;
  return_p25_pct: number | null;
  return_p50_pct: number | null;
  return_p75_pct: number | null;
  return_p95_pct: number | null;
  max_drawdown_p50_pct: number | null;
  max_drawdown_p95_pct: number | null;
  prob_positive_pct: number | null;
  prob_ruin_pct: number | null;
}

export interface DeflatedSharpeReport {
  available: boolean;
  reason: string | null;
  dsr: number | null;
  psr: number | null;
  observed_sharpe: number | null;
  observed_sharpe_ann: number | null;
  expected_max_sharpe: number | null;
  expected_max_sharpe_ann: number | null;
  sharpe_se: number | null;
  skewness: number | null;
  kurtosis_pearson: number | null;
  kurtosis_excess: number | null;
  n_trials: number;
  observations: number;
}

export interface PboCscvReport {
  available: boolean;
  reason: string | null;
  pbo: number | null;
  pbo_pct: number | null;
  logit_median: number | null;
  prob_oos_loss_pct: number | null;
  degradation_slope: number | null;
  subsets: number;
  combinations: number;
  variants_evaluated: number;
  bars_used: number;
}

export interface OverfittingGateCheck {
  key: string;
  label: string;
  passed: boolean;
  status: "passed" | "failed" | "insufficient_data";
  value: unknown;
  threshold: unknown;
  reason: string | null;
}

export interface OverfittingGateReport {
  passed: boolean;
  status: "PASSED" | "FAILED" | "INSUFFICIENT_DATA";
  dsl_hash: string;
  evaluated_at: string;
  checks: OverfittingGateCheck[];
  blocking_reasons: string[];
  passed_checks: number;
  total_checks: number;
  summary: string;
}

export interface RobustnessResponse {
  ok: boolean;
  dsl_hash?: string;
  gate_evaluation_id?: string;
  data_source_mode: string;
  timeframe: string;
  symbols: string[];
  split_ratio: number;
  full_sample?: RobustnessSliceMetrics;
  in_sample: RobustnessSliceMetrics;
  out_of_sample: RobustnessSliceMetrics;
  /** Null when the ratio of the two Sharpe ratios would be noise. */
  walk_forward_efficiency: number | null;
  walk_forward_efficiency_reason: string | null;
  /** Null when no grid cell could be evaluated. */
  plateau_positive_pct: number | null;
  plateau_cells_evaluated: number;
  plateau_cells_total: number;
  verdict: string;
  verdict_label: string;
  rolling_walk_forward?: RollingWalkForwardReport;
  monte_carlo?: MonteCarloReport;
  deflated_sharpe?: DeflatedSharpeReport;
  pbo?: PboCscvReport;
  overfitting_gate?: OverfittingGateReport;
  param_grid: {
    x_label: string;
    y_label: string;
    x_values: number[];
    y_values: number[];
    cells: Array<
      RobustnessSliceMetrics & {
        stoploss_pct: number;
        take_profit_pct: number;
      }
    >;
  };
}

export function useBacktestRobustness() {
  return useMutation({
    mutationFn: (body: {
      dsl: Record<string, unknown>;
      symbols?: string[];
      timeframe?: string;
      initial_capital?: number;
      max_open_trades?: number;
      allow_offline_benchmark?: boolean;
      strategy_id?: string;
      strategy_version_id?: string;
      wf_folds?: number;
      monte_carlo_runs?: number;
      cscv_subsets?: number;
      n_trials?: number;
      persist_gate?: boolean;
    }) => api.post<RobustnessResponse>("/api/v2/backtest/robustness", body),
  });
}

export function useExportStrategyPython() {
  return useMutation({
    mutationFn: (body: { name: string; dsl: Record<string, unknown> }) =>
      api.post<{ filename: string; code: string }>("/api/v2/backtest/export-python", body),
  });
}

/* ── 6. Nautilus Native Strategies, Polymarket Edge & Daily Decision Card ── */

export interface NativeNautilusStrategyItem {
  key: string;
  name: string;
  market_class: string;
  default_venue: string;
  filename: string;
  class_name: string;
  description: string;
  artifact_hash: string;
  gate_cleared: boolean;
  gate_reason: string;
  gate_evaluation_id: string | null;
}

export interface DailyCardWatchlistItem {
  symbol: string;
  available: boolean;
  price: number | null;
  change_pct_24h: number | null;
  rsi_14: number | null;
  action_tag: string;
  summary: string;
}

export interface DailyDecisionCardResponse {
  date_utc8: string;
  generated_at: string;
  headline: string;
  risk_pulse: {
    firewall_blocked: boolean;
    active_deployments: number;
    nautilus_active_deployments: number;
    total_deployments: number;
    overfitting_gates_passed: number;
    overfitting_gates_blocked: number;
  };
  watchlist: DailyCardWatchlistItem[];
  polymarket_radar: {
    actionable_count: number;
    total_proposed_notional_usd: number;
    top_opportunities: Array<Record<string, unknown>>;
  };
  portfolio_digest: {
    trades_24h: number;
    realized_pnl_24h_usd: number;
    active_deployment_names: string[];
  };
  markdown: string;
}

export interface DailyCardConfig {
  enabled: boolean;
  symbols: string[];
  daily_time_utc8: string;
  push_channel: string;
  account_equity: number;
  polymarket_candidates: Array<Record<string, unknown>>;
  last_sent_date: string | null;
}

export function useNautilusNativeStrategies() {
  return useQuery({
    queryKey: ["v3", "nautilus-native-strategies"],
    queryFn: () =>
      api.get<{ strategies: NativeNautilusStrategyItem[]; total: number }>(
        "/api/v2/execution/nautilus/strategies"
      ),
    staleTime: 60_000,
  });
}

export function useDailyDecisionCard() {
  return useQuery({
    queryKey: ["v3", "daily-decision-card"],
    queryFn: () => api.get<DailyDecisionCardResponse>("/api/v2/daily-card"),
    staleTime: 60_000,
  });
}

export function useDailyCardConfig() {
  return useQuery({
    queryKey: ["v3", "daily-card-config"],
    queryFn: () => api.get<DailyCardConfig>("/api/v2/daily-card/config"),
    staleTime: 60_000,
  });
}

export function useUpdateDailyCardConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<DailyCardConfig>) =>
      api.put<DailyCardConfig>("/api/v2/daily-card/config", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["v3", "daily-card-config"] });
      qc.invalidateQueries({ queryKey: ["v3", "daily-decision-card"] });
    },
  });
}

export function usePushDailyCard() {
  return useMutation({
    mutationFn: (body?: { channel?: string }) =>
      api.post<{ dispatched: boolean; date_utc8: string; card: DailyDecisionCardResponse }>(
        "/api/v2/daily-card/push",
        body ?? {}
      ),
  });
}

export function usePolymarketMarkets(limit = 12) {
  return useQuery({
    queryKey: ["v3", "polymarket-markets", limit],
    queryFn: () =>
      api.get<{
        source_status: string;
        error: string | null;
        total: number;
        markets: Array<{
          market_id: string;
          question: string;
          yes_token_id: string;
          no_token_id: string;
          yes_bid: number | null;
          yes_ask: number | null;
          liquidity_usd: number;
          volume_24h_usd: number;
        }>;
      }>(`/api/v2/polymarket/markets?limit=${limit}`),
    enabled: false,
  });
}

export function usePolymarketScanEdges() {
  return useMutation({
    mutationFn: (body: {
      candidates: Array<Record<string, unknown>>;
      account_equity?: number;
      min_edge_bps?: number;
    }) =>
      api.post<{
        actionable_count: number;
        rejected_count: number;
        total_proposed_notional_usd: number;
        portfolio_cap_usd: number;
        actionable: Array<Record<string, unknown>>;
        rejected: Array<Record<string, unknown>>;
      }>("/api/v2/polymarket/scan-edges", body),
  });
}

export function usePolymarketPaperExecute() {
  return useMutation({
    mutationFn: (body: {
      market_id: string;
      question: string;
      opinion: Record<string, unknown>;
      yes_bid: number;
      yes_ask: number;
      account_equity: number;
      yes_depth_usd: number;
    }) =>
      api.post<{ executed: boolean; reason_code: string; trade_ref: string | null }>(
        "/api/v2/polymarket/paper-execute",
        body
      ),
  });
}

/* ── 7. Kronos Forecast Bands & Two-Plane OpenBB/AlphaLoop MCP Catalog ── */

export interface KronosForecastPoint {
  step: number;
  date: string;
  value: number;
  p10: number;
  p50: number;
  p90: number;
}

export interface KronosForecastResponse {
  job_id: string;
  job_status: string;
  symbol: string;
  timeframe: string;
  forecast: {
    status: string;
    model?: string;
    signal_policy?: string;
    points: KronosForecastPoint[];
    confidence: number;
    predicted_volatility_pct?: number;
    realized_volatility_pct?: number;
    volatility_regime?: "LOW" | "NORMAL" | "ELEVATED" | "EXTREME";
    suggested_vol_risk_scalar?: number;
    volatility_alert?: boolean;
    detail?: string;
  };
}

export function useKronosForecast() {
  return useMutation({
    mutationFn: (body: {
      symbol: string;
      timeframe?: string;
      horizon?: number;
      candles: Array<Record<string, unknown>>;
    }) => api.post<KronosForecastResponse>("/api/inference/kronos-forecast", body),
  });
}

export function useMcpToolCatalog() {
  return useQuery({
    queryKey: ["mcp", "two-plane-catalog"],
    queryFn: () => api.get<Record<string, unknown>>("/api/mcp/tool-catalog"),
    staleTime: 60_000,
  });
}
