import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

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
    expectancy_usd: number;
    total_pnl_usd: number;
  }>;
  correlation: {
    symbols: string[];
    matrix: number[][];
    high_correlation_pairs: Array<{ a: string; b: string; correlation: number }>;
    threshold: number;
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

export interface RobustnessResponse {
  ok: boolean;
  data_source_mode: string;
  timeframe: string;
  symbols: string[];
  split_ratio: number;
  in_sample: {
    total_return: number;
    sharpe_ratio: number;
    max_drawdown: number;
    win_rate: number;
    total_trades: number;
  };
  out_of_sample: {
    total_return: number;
    sharpe_ratio: number;
    max_drawdown: number;
    win_rate: number;
    total_trades: number;
  };
  walk_forward_efficiency: number;
  plateau_positive_pct: number;
  verdict: string;
  verdict_label: string;
  param_grid: {
    x_label: string;
    y_label: string;
    x_values: number[];
    y_values: number[];
    cells: Array<{
      stoploss_pct: number;
      take_profit_pct: number;
      total_return: number;
      sharpe_ratio: number;
      max_drawdown: number;
      total_trades: number;
    }>;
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
    }) => api.post<RobustnessResponse>("/api/v2/backtest/robustness", body),
  });
}

export function useExportStrategyPython() {
  return useMutation({
    mutationFn: (body: { name: string; dsl: Record<string, unknown> }) =>
      api.post<{ filename: string; code: string }>("/api/v2/backtest/export-python", body),
  });
}
