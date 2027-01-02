// AlphaLoop BFF API 类型(对照 backend/app/schemas 手写,pilot 范围)

// ---------- 通用 ----------
export interface AvailableAction {
  type: string;
  label: string;
  enabled: boolean;
  reason?: string;
}

// ---------- /api/overview ----------
export interface AccountOverview {
  equity: number;
  /** False when no balance was read; `equity` is then a placeholder, not a measurement. */
  equity_known: boolean;
  currency: string;
  today_pnl_pct: number;
  week_pnl_pct: number;
  max_drawdown_pct: number;
  /** A return with no baseline is a placeholder, not a flat day. */
  today_pnl_known: boolean;
  week_pnl_known: boolean;
  max_drawdown_known: boolean;
  sharpe_ratio: number | null;
}

export interface RuntimeOverview {
  running_strategies: number;
  open_positions: number;
  pending_orders: number;
  reconciling_count: number;
  /** Live (real-money) share of `running_strategies`. */
  running_live: number;
  /** Paper share of `running_strategies` — dry-run engines. */
  running_paper: number;
  /** Live share of `open_positions`. */
  open_live: number;
  /** Paper share of `open_positions` — simulated signal positions. */
  open_paper: number;
  /** True while a container-backed dry-run may hold positions the count cannot see. */
  open_positions_partial: boolean;
  /** False when the counts could not be read; the counts above are then placeholders. */
  counts_known: boolean;
}

export interface RiskOverview {
  global_state: string;
  // These stay numeric for every client; each is a placeholder whenever its `*_known` flag is false.
  daily_loss_remaining_pct: number;
  weekly_loss_remaining_pct: number;
  emergency_locked: boolean;
  daily_loss_remaining_known: boolean;
  weekly_loss_remaining_known: boolean;
  /** False when the firewall state could not be read; never treat it as "not locked". */
  emergency_locked_known: boolean;
  reason_codes: string[];
}

export interface SystemOverview {
  live_readiness_state: string;
  fast_track_latency_ms: number;
  redis_rtt_ms: number;
  freqtrade_state: string;
  exchange_state: string;
}

export interface RecentDecision {
  time: string;
  symbol: string;
  decision: string;
  reason_codes: string[];
}

export interface AlertItem {
  level: string;
  title: string;
  symbol: string;
  time: string;
}

export interface DashboardResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  account: AccountOverview;
  runtime: RuntimeOverview;
  risk: RiskOverview;
  system: SystemOverview;
  recent_decisions: RecentDecision[];
  alerts: AlertItem[];
}

export interface ReadinessCheck {
  key: string;
  label: string;
  status: string; // healthy / warning / failed / unknown
  value: string;
  threshold: string;
  detail: string;
  group: string; // mode | strategy | capital | risk | system | execution
}

export interface LiveReadinessResponse {
  state: string;
  grand_status: string;
  score: number;
  reason_codes: string[];
  available_actions: AvailableAction[];
  can_start_paper: boolean;
  can_start_live_small: boolean;
  can_start_full_live: boolean;
  blocking_reasons: Record<string, unknown>[];
  warnings: Record<string, unknown>[];
  checks: ReadinessCheck[];
  selected_mode: string;
  selected_strategy_id: string;
  selected_capital_pool_id: string;
  selected_exchange: string;
  available_strategies: Record<string, unknown>[];
  available_capital_pools: Record<string, unknown>[];
  available_exchanges: Record<string, unknown>[];
}

export interface GlobalStatusResponse {
  system_state: string;
  risk_state: string;
  fast_track_latency_ms: number;
  freqtrade_state: string;
  redis_rtt_ms: number;
  /** Trading channel health from persisted provider configs — not the quote feed. */
  exchange_state: string;
  /** Realtime quote feed: live / stale / unavailable / unknown. */
  market_data_state: string;
  /** Age in seconds of the newest cached quote; null when none is cached. */
  market_data_age_s: number | null;
  open_positions: number;
  /** False when the count could not be read; `open_positions` is then a placeholder. */
  open_positions_known: boolean;
  /** True while a container-backed dry-run may hold positions the count cannot see. */
  open_positions_partial: boolean;
  /** A placeholder whenever `emergency_locked_known` is false; never treat it as "not locked". */
  emergency_locked: boolean;
  emergency_locked_known: boolean;
  reason_codes: string[];
}

// ---------- /api/dashboard ----------
export interface DashboardKPIs {
  total_pnl: number;
  // The ratios stay numeric for native decoder compatibility; each `*_known` flag says
  // whether the number is a measurement. An unmeasured ratio must never be rendered.
  pnl_change_pct: number;
  pnl_change_pct_known?: boolean;
  sharpe_ratio: number;
  sharpe_ratio_known?: boolean;
  max_drawdown: number;
  max_drawdown_known?: boolean;
  win_rate: number;
  active_strategies: number;
  todays_trades: number;
  open_positions: number;
  data_source?: { source: string; simulated: boolean; available: boolean; detail?: string | null };
}

export interface EquityPoint {
  date: string;
  value: number;
  drawdown: number;
}

// ---------- /api/v2/signals ----------
export interface SignalSummary {
  id: string;
  source_type: string;
  symbol: string;
  direction: string; // long | short | hold
  confidence: number;
  score: number | null;
  risk_level: string; // low | medium | high | extreme
  status: string;
  expires_at: string;
  created_at: string;
}

export interface HotspotItem {
  id: string;
  source: string;
  author: string;
  title: string;
  url: string;
  published_at: string;
  tickers: string[];
  sentiment_score: number;
  sentiment_label: string;
  /** Which engine produced the score; `keyword_fallback` is a heuristic, not a model reading. */
  sentiment_model?: string;
  sentiment_confidence?: number;
  heat_score: number;
}

export interface HotspotsFeedResponse {
  items: HotspotItem[];
  total: number;
  active_sources: string[];
  state: string;
  fetched_at: string;
}

export interface PaperSignalPosition {
  id: string;
  signal_id: string;
  symbol: string;
  source_type: string;
  case_id: string | null;
  side: string;
  entry_price: number;
  current_price: number;
  stop_loss: number | null;
  take_profit: number | null;
  size_usdt: number;
  status: string;
  exit_price: number | null;
  exit_reason: string | null;
  pnl_pct: number;
  pnl_usdt: number;
  opened_at: string | null;
  closed_at: string | null;
  price_as_of?: string | null;
  price_age_s?: number | null;
}

export interface SignalSourceStat {
  source_type: string;
  total: number;
  open: number;
  closed: number;
  wins: number;
  win_rate_pct: number;
  avg_pnl_pct: number;
  total_pnl_usdt: number;
}

export interface SignalSourceStatsResponse {
  sources: SignalSourceStat[];
  total_positions: number;
}

export interface SignalConflictCheckResponse {
  has_conflict: boolean;
  conflicting_signals: SignalSummary[];
}

// ---------- /api/execution ----------
export interface ExecutionSession {
  run_id: string;
  strategy_name: string;
  mode: string;
  status: string;
  symbol: string;
  open_positions: number;
  pending_orders: number;
  started_at: string | null;
  last_heartbeat: string | null;
  reason_codes: string[];
}

export interface ExecutionCenterResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  sessions: ExecutionSession[];
  total_running: number;
  total_open_positions: number;
  total_pending_orders: number;
  freqtrade_heartbeat: string;
  execution_latency_ms: number;
}

export interface OrderResponse {
  id: string;
  symbol: string;
  side: string;
  type: string;
  quantity: number;
  price: number | null;
  status: string;
  exchange_order_id: string | null;
  freqtrade_trade_id: string | null;
  created_at: string | null;
  reason_codes: string[];
}

export interface PositionResponse {
  id: string;
  symbol: string;
  side: string;
  avg_entry_price: number;
  current_price: number;
  quantity: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  /** False when the broker published no mark price / P&L; the numbers above are then placeholders. */
  current_price_known?: boolean;
  unrealized_pnl_known?: boolean;
  unrealized_pnl_pct_known?: boolean;
  stop_loss: number | null;
  take_profit: number | null;
  state_difference: string | null;
  reason_codes: string[];
}

export interface OrdersPositionsResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  orders: OrderResponse[];
  positions: PositionResponse[];
}

export interface CommandBusEvent {
  id: string;
  command_type: string;
  status: string;
  created_at: string | null;
  completed_at: string | null;
}

export interface ReconciliationRun {
  id: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  discrepancies: number;
  reason_codes: string[];
}

export interface ReconciliationBusResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  recent_commands: CommandBusEvent[];
  reconciliation_runs: ReconciliationRun[];
  active_leases: Record<string, unknown>[];
}

// ---------- /api/risk ----------
export interface RiskGuard {
  key: string;
  label: string;
  /** null = the guard could not be evaluated; never render it as 0 consumed. */
  current_value: number | null;
  limit_value: number;
  /**
   * Share of the limit still available, as a **0..1 fraction** despite the `_pct` name
   * (the dashboard's `daily_loss_remaining_pct` is the 0..100 form). null = not measurable.
   */
  remaining_pct: number | null;
  status: string;
  reason_codes: string[];
}

export interface RiskOverviewResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  account_state: string;
  /** null = the firewall state could not be read; never treat it as "not locked". */
  emergency_locked: boolean | null;
  guards: RiskGuard[];
  active_locks: Record<string, unknown>[];
  /** Seconds since the realized snapshot was measured; null when nothing is recorded. */
  state_age_s?: number | null;
}

export interface StopLevel {
  raw_structure_stop: number | null;
  last_known_good_stop: number | null;
  secure_runtime_stop: number | null;
  exchange_protective_stop: number | null;
  volatility_locked: boolean;
}

export interface PositionStop {
  position_id: string;
  symbol: string;
  side: string;
  entry_price: number;
  current_price: number;
  stops: StopLevel;
  stop_update_allowed: boolean;
  reason_codes: string[];
}

export interface StopProtectionResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  positions: PositionStop[];
  volatility_locks: Record<string, unknown>[];
}

/** `state` is `data_source_unavailable` when the read failed — an empty list then proves nothing. */
export interface VolatilityLocksResponse {
  state: string;
  reason_codes: string[];
  locks: Record<string, unknown>[];
}

export interface ExchangeStopsResponse {
  state: string;
  reason_codes: string[];
  stops: Record<string, unknown>[];
}

export interface CircuitBreakerRecord {
  id: string;
  type: string;
  account_id: string;
  strategy_id: string;
  reason_codes: string[];
  related_command_id: string | null;
  related_reconciliation_id: string | null;
  created_at: string | null;
  resolved: boolean;
}

export interface CircuitBreakersResponse {
  state: string;
  reason_codes: string[];
  records: CircuitBreakerRecord[];
  total_count: number;
}

// ---------- /api/structure ----------
export interface StructureZone {
  zone_id: string;
  zone_type: string;
  direction: string;
  timeframe: string;
  price_top: number;
  price_bottom: number;
  status: string;
  current_strength: number;
  filled_ratio: number;
  reason_codes: string[];
}

export interface LiquidityPool {
  pool_id: string;
  pool_type: string;
  side: string;
  price_level: number;
  current_strength: number;
  status: string;
  touched_count: number;
}

export interface StructureEvent {
  event_id: string;
  event_type: string;
  direction: string;
  price: number;
  timeframe: string;
  timestamp: string;
}

export interface MarketStructureResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  symbol: string;
  timeframe: string;
  market_regime: string;
  structure_score: number;
  zones: StructureZone[];
  liquidity_pools: LiquidityPool[];
  events: StructureEvent[];
  premium_discount: string;
}

export interface MatrixCell {
  zone_type: string;
  status: string;
  current_strength: number;
  filled_ratio: number;
  temporary_violation: boolean;
  action: string;
  reason_codes: string[];
}

export interface MatrixRow {
  timeframe: string;
  cells: Record<string, MatrixCell>;
}

export interface StructureMatrixResponse {
  state: string;
  reason_codes: string[];
  available_actions: AvailableAction[];
  symbol: string;
  base_timeframe: string;
  rows: MatrixRow[];
}

// ---------- /api/v2/manipulation ----------
export interface ManipulationScore {
  id: string;
  symbol: string;
  timeframe: string;
  manipulation_score: number;
  stop_hunt_score: number;
  pump_dump_score: number;
  liquidity_trap_score: number;
  holder_concentration_score: number;
  funding_squeeze_score: number;
  risk_level: string;
  reasoning: string | null;
  data_quality?: Record<string, boolean> | null;
  created_at: string | null;
}

export interface ManipulationCaseSummary {
  id: string;
  symbol: string;
  manipulation_type: string;
  lifecycle_stage: string;
  confidence: number;
  trading_signal_action: string;
  created_at: string;
  updated_at?: string;
}

export interface ManipulationTradingSignal {
  action: string;
  direction: string;
  sizing: string;
  stop_loss: string;
  rationale: string;
  risk_level: string;
}

export interface ManipulationEvidenceLayer {
  available: boolean;
  data_quality?: number;
  quality?: number;
  score: number | null;
  features?: Array<{ name: string; value: number }> | Record<string, unknown>;
  reason?: string | null;
}

export interface ManipulationCaseDetail {
  id: string;
  symbol: string;
  market: string;
  manipulation_type: string;
  lifecycle_stage: string;
  confidence: number;
  risk_level?: string;
  evidence: Record<string, unknown>;
  evidence_layers?: Record<string, ManipulationEvidenceLayer> | null;
  completeness: number;
  max_confidence: number;
  timeline?: Array<{ stage: string; timestamp?: string; entered_at?: string; confidence?: number }>;
  ml_prediction?: {
    manipulation_type: string;
    confidence: number;
    stage_prediction: string;
    stage_confidence: number;
    model_version: string;
    model_type: string;
    is_trained: boolean;
  } | null;
  trading_signal: {
    conservative: ManipulationTradingSignal;
    aggressive: ManipulationTradingSignal;
  };
  outcome: Record<string, unknown> & {
    was_manipulation?: boolean;
    peak_price_change_pct?: number;
    collapse_depth_pct?: number;
    start_price?: number;
    peak_price?: number;
    trough_price?: number;
    event_start_at?: string;
    event_end_at?: string;
  };
  affected_symbols?: string[];
  source: string;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface ManipulationTrainingStats {
  /** `data_source_unavailable` when the read failed — the counts below are then placeholders. */
  state?: string;
  total_samples: number;
  version: number;
  by_type: Record<string, number>;
  by_stage: Record<string, number>;
  cases_since_last_train: number;
  retrain_threshold: number;
  ml_model_status?: {
    is_trained: boolean;
    model_version: string;
    model_type: string;
    feature_count: number;
    min_samples: number;
  };
}

export interface ShadowBacktestMetrics {
  id: number;
  status: string;
  win_rate: number;
  /** True when the stored win rate cannot be resolved to percent or a legacy fraction. */
  win_rate_unit_ambiguous?: boolean;
  max_drawdown: number;
  sharpe_ratio: number;
  total_return: number;
  profit_factor: number;
  total_trades: number;
}

export interface ShadowBacktestComparison {
  draft_id: string;
  baseline: ShadowBacktestMetrics | null;
  shadow: ShadowBacktestMetrics | null;
  deltas: {
    win_rate: number;
    max_drawdown: number;
    sharpe_ratio: number;
    total_return: number;
    profit_factor: number;
  } | null;
}

export interface StrategyUpgradeRequest {
  id: string;
  strategy_id: string;
  from_version_id: string;
  shadow_strategy_draft_id: string | null;
  proposed_version_name: string | null;
  diff_summary: string | null;
  approval_status: string;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string | null;
}

export interface ManipulationSimilarCase {
  id: string;
  symbol: string;
  manipulation_type: string;
  similarity: number;
  outcome: Record<string, unknown>;
  completed_at: string | null;
}

// ---------- /api/growth ----------
export interface TradeMetrics {
  total_trades: number;
  win_count: number;
  loss_count: number;
  breakeven_count: number;
  win_rate: number;
  total_pnl: number;
  avg_profit_pct: number;
  avg_loss_pct: number;
  max_drawdown_pct: number;
  best_trade_pct: number;
  worst_trade_pct: number;
  avg_hold_duration_hours: number;
  // null when the review period had no losing trade: gross profit over zero gross
  // loss is undefined, not 0.
  profit_factor: number | null;
  symbols_traded: string[];
  // Written only by reports created after the percentage-point conversion; its absence
  // means the *_pct fields may still hold fractions and profit_factor used another basis.
  pct_unit?: "percentage_points";
}

export interface GrowthReport {
  id: string;
  report_type: string;
  strategy_run_id: string | null;
  strategy_version_id: string | null;
  period_start: string | null;
  period_end: string | null;
  metrics: Partial<TradeMetrics>;
}

export interface StrategyCandidate {
  id: string;
  source_growth_report_id: string | null;
  candidate_dsl_hash: string;
  status: string;
  rationale: string | null;
  dsl_valid: boolean;
  auto_execute: boolean;
  created_at: string | null;
}

export interface ShadowStrategyDraft {
  id: string;
  source_type: string;
  source_failure_cluster_id: string | null;
  target_strategy_id: string;
  target_strategy_version_id: string;
  title: string;
  summary: string | null;
  status: string;
  failure_pattern?: Record<string, unknown> | null;
  dsl_patch: unknown;
  validation_state?: { valid?: boolean; error_count?: number; warning_count?: number } | null;
  backtest_id: string | null;
  created_at: string | null;
}

export interface FailureCluster {
  cluster_id?: string | null;
  cluster_name: string;
  label: string;
  trade_count: number;
  total_loss: number;
  avg_loss_pct: number;
  suggested_fix: string;
  severity: string;
}

export interface RegimeFailureCell {
  regime: string;
  failure_type: string;
  count: number;
  total_loss: number;
}

export interface FailureClusteringResponse {
  state: string;
  reason_codes: string[];
  total_loss_trades: number;
  total_loss_amount: number;
  clusters: FailureCluster[];
  regime_matrix: RegimeFailureCell[];
  common_reject_reasons: Record<string, unknown>[];
  labels: string[];
}

// ---------- AI 研究 / Agent / 情绪 / 系统 ----------
export interface AIResearchRun {
  id: number;
  symbol: string;
  asset_type: string;
  analysis_date: string;
  provider: string;
  runtime_config?: Record<string, unknown>;
  status: string;
  rating: string | null;
  confidence: number | null;
  final_decision: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface AgentProfile {
  id: number;
  name: string;
  kind: string;
  stage?: string;                // specialist | bull | bear | judge | hunter
  track?: string;                // fundamental_deep | tactical_momentum | debate | verdict | custom
  is_builtin?: boolean;
  status: string;                // active | paused | archived
  description: string | null;
  runtime_type: string;          // native
  model: string | null;
  cwd: string | null;
  watch_symbols?: string[];
  permission_mode: string;       // readonly | approval | auto
  allowed_tools: string[];
  max_turns: number;
  trigger_type: string;          // manual | schedule | event
  output_target: string;         // inbox | signals | growth
  system_prompt: string | null;
  last_heartbeat_at: string | null;
  created_at?: string | null;
}

export interface AgentTaskResult {
  agent_id?: number;
  agent_name?: string;
  research_run_id?: number;
  symbol?: string;
  market?: string;
  rating?: string;
  direction?: string;
  confidence?: number;
  summary?: string;
  output_target?: string;
  published_signal_id?: number | null;
  saved_rag_doc_id?: number | null;
}

export interface AgentTask {
  task_id: string;
  agent_id: number;
  agent_name?: string | null;
  runtime_type: string;
  symbol: string;
  output_target?: string;
  status: string;
  result?: AgentTaskResult | null;
  error_code?: string | null;
  error_message?: string | null;
  created_at: string | null;
  completed_at: string | null;
}

export interface ResearchSkillItem {
  id?: number | null;
  name: string;
  description: string;
  markets: string[];
  tracks?: string[];
  instructions: string;
  enabled?: boolean;
  is_builtin?: boolean;
}

export interface ExternalMcpToolMeta {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
}

export interface ExternalMcpServerItem {
  id: number;
  name: string;
  label: string;
  base_url: string;
  transport: string;
  has_credentials: boolean;
  custom_headers: Record<string, string>;
  discovered_tools: ExternalMcpToolMeta[];
  enabled: boolean;
  auto_attach_tracks: string[];
  status: string;
  last_error?: string | null;
  last_checked_at?: string | null;
  created_at?: string | null;
}

export interface AgentFrameworkCatalog {
  engine: string;
  tools: Array<{ name: string; label: string; description: string; source?: string }>;
  skills: ResearchSkillItem[];
  presets: Array<{
    name: string;
    label: string;
    stage: string;
    track?: string;
    description: string;
    tier: string;
    tools: string[];
    steps: number;
    instructions: string;
  }>;
}

export interface StrategyRunView {
  id: string;
  strategy_version_id: string;
  mode: string;
  status: string;
  started_at: string | null;
  stopped_at: string | null;
  created_at: string;
}

export interface AdminProvider {
  id: string | number;
  name?: string;
  kind?: string;
  status?: string;
  enabled?: boolean;
  is_active?: boolean;
  priority?: number;
  latency_ms?: number | null;
  category?: string;
  provider_name?: string;
  instance_name?: string;
  credential_status?: string;
  config?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface ProviderRoutingItem {
  id: number;
  category: string;
  provider_name: string;
  instance_name: string;
  is_active: boolean;
  priority: number;
  status: string;
  latency_ms?: number | null;
  routing_role: string;
  market_scope: string;
  model?: string | null;
}

export interface ProviderRoutingSummary {
  execution: {
    strategy: string;
    primary: ProviderRoutingItem | null;
    backups: ProviderRoutingItem[];
  };
  market_data: {
    strategy: string;
    chain: ProviderRoutingItem[];
  };
  intelligence: {
    strategy: string;
    sources: ProviderRoutingItem[];
  };
  llm: {
    strategy: string;
    routes: {
      primary: ProviderRoutingItem | null;
      fast: ProviderRoutingItem | null;
      reasoning: ProviderRoutingItem | null;
      fallback: ProviderRoutingItem | null;
    };
    all: ProviderRoutingItem[];
  };
  notification: {
    strategy: string;
    channels: ProviderRoutingItem[];
  };
}

export interface RadarWatchlistResponse {
  symbols: string[];
  interval_s: number;
  sweep_triggered?: boolean;
  swept?: number;
  scanned?: string[];
}

export interface BrokerRouteEntry {
  provider_name: string;
  priority: number;
  is_active: boolean;
  mode: string;
}

export interface BrokerStatusItem {
  id: number;
  provider_name: string;
  markets: string[];
  configured: boolean;
  is_active: boolean;
  priority: number;
  status: string;
  mode: string;
}

export interface MarketExecutionCapability {
  market_id: "crypto" | "us_stock" | "hk_stock" | "a_share" | string;
  label: string;
  auto_trade_supported: boolean;
  retail_access: "direct_api" | "broker_api" | "broker_gateway" | "signal_push_only" | string;
  recommended_brokers: string[];
  currency: string;
  currency_symbol: string;
  lot_size: number;
  summary: string;
  has_auto_broker: boolean;
  active_mode: "auto_broker" | "signal_push" | string;
  mode_label: string;
  push_enabled: boolean;
  push_channels: string[];
}

export interface SignalPushConfig {
  enabled: boolean;
  mode: "instant" | "daily" | "instant_and_daily" | "off";
  daily_time_utc8: string;
  channels: string[];
  markets: string[];
  only_when_no_auto_broker: boolean;
  default_order_amount_cny: number;
  default_order_amount_usd: number;
  last_daily_sent_date: string | null;
}

export interface NotificationChannelSummary {
  id: number;
  provider_name: string;
  status: string;
  ready: boolean;
  dry_run?: boolean;
}

export interface SignalPushConfigResponse {
  config: SignalPushConfig;
  notification_channels: NotificationChannelSummary[];
  market_capabilities: MarketExecutionCapability[];
}

export interface ManualOrderTicket {
  signal_id: string;
  symbol: string;
  market_id: string;
  market_label: string;
  side: "buy" | "sell";
  side_label: string;
  order_type: "limit" | "market";
  order_type_label: string;
  reference_price: number | null;
  limit_price: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  suggested_qty: number | null;
  qty_label: string;
  currency: string;
  currency_symbol: string;
  estimated_amount: number;
  confidence: number | null;
  score: number | null;
  source_name: string;
  reasoning: string;
  execution_notes: string[];
  created_at: string | null;
}

export interface ReleaseHistoryEntry {
  state: string;
  target_image: string;
  active_image: string;
  started_at?: string | null;
  finished_at?: string | null;
  message?: string | null;
}

export interface ReleaseStatusResponse {
  app_version: string;
  backend_image: string;
  backend_tag: string;
  started_at: string;
  uptime_seconds: number;
  state: "healthy" | "deploying" | "rolling_back" | "rolled_back" | "failed" | string;
  phase: string;
  progress_pct: number;
  message: string;
  target_image: string;
  previous_image: string | null;
  deploy_started_at: string | null;
  deploy_updated_at: string | null;
  deploy_finished_at: string | null;
  history: ReleaseHistoryEntry[];
  checked_at: string;
}

export interface BrokerStatusResponse {
  brokers: BrokerStatusItem[];
  market_routes: Record<string, BrokerRouteEntry | null>;
  market_capabilities?: MarketExecutionCapability[];
  signal_push?: SignalPushConfig;
  notification_channels?: NotificationChannelSummary[];
}

export interface BrokerAccountSummary {
  provider: string;
  mode: string;
  account_id: string;
  currency: string;
  equity: number;
  cash: number;
  buying_power: number;
  status: string;
  acct_lv?: string;
  acct_lv_label?: string;
  pos_mode?: string;
  pos_mode_label?: string;
  perm?: string;
  has_trade_perm?: boolean;
  has_withdraw_perm?: boolean;
  ip_whitelist?: string;
  funding_usdt?: number;
  trading_assets?: Array<{ ccy: string; eq: number; avail_bal: number; cash_bal: number; eq_usd: number }>;
  funding_assets?: Array<{ ccy: string; bal: number; avail_bal: number; frozen_bal: number }>;
}

export interface BrokerPositionSummary {
  provider: string;
  symbol: string;
  side: string;
  qty: number;
  avg_entry_price: number;
  /** Null when the provider's position endpoint carries no last price (e.g. LongPort). */
  current_price: number | null;
  /** Null when the provider reports no unrealized P/L; never a measured zero. */
  unrealized_pnl: number | null;
  market_value: number | null;
}

export interface BrokerOrderSummary {
  provider: string;
  order_id: string;
  symbol: string;
  side: string;
  order_type: string;
  qty: number;
  filled_qty: number;
  limit_price?: number | null;
  status: string;
  submitted_at?: string;
}

export interface BrokerOverviewResponse {
  accounts: BrokerAccountSummary[];
  positions: BrokerPositionSummary[];
  orders: BrokerOrderSummary[];
  errors: Array<{ provider: string; error: string }>;
}

export interface SystemSettingView {
  key: string;
  value: unknown;
  description?: string;
  updated_at?: string;
  [key: string]: unknown;
}

export interface SentimentMarket {
  [key: string]: unknown;
}

// ---------- /api/risk/rules ----------
export interface RiskRules {
  daily_loss_limit: number;
  weekly_loss_limit: number;
  consecutive_losses_limit: number;
  max_drawdown: number;
  correlation_threshold: number;
  kill_switch: { threshold: number; active: boolean };
  /** What the firewall enforces; differs from the stored value when that is unusable (<= 0). */
  enforced?: {
    daily_loss_limit: number;
    weekly_loss_limit: number;
    consecutive_losses_limit: number;
  };
}

export interface RiskRulesUpdate {
  daily_loss_limit?: number;
  weekly_loss_limit?: number;
  consecutive_losses_limit?: number;
  max_drawdown?: number;
  correlation_threshold?: number;
  kill_switch_active?: boolean;
}

// ---------- /api/trading ----------
export interface TradingCommandResponse {
  state: string;
  reason_codes: string[];
  available_actions: Record<string, unknown>[];
  command_id?: string;
  command_status?: string;
  idempotency_key?: string;
  message?: string;
}

export interface StartLiveSmallResponse {
  state: string;
  reason_codes: string[];
  available_actions: Record<string, unknown>[];
  command_id?: string;
  command_status?: string;
  can_proceed: boolean;
  live_small_enabled: boolean;
  preconditions?: Record<string, unknown>;
  risk_errors?: Record<string, unknown>[];
  config_preview?: Record<string, unknown>;
}

export interface DisableAutoResponse {
  state: string;
  reason_codes: string[];
  available_actions: Record<string, unknown>[];
  stopped_dryruns: number;
  command_ids: string[];
  firewall_active: boolean;
}

// ---------- /api/v2/manipulation (extended) ----------
export interface ManipulationRadarOverview {
  active_cases: ManipulationCaseSummary[];
  total_active: number;
  by_stage: Record<string, number>;
  high_risk_symbols: string[];
  recent_alerts: ManipulationAlertItem[];
  state?: string;
  reason_codes?: string[];
}

export interface ManipulationAlertItem {
  id?: string;
  case_id?: string;
  symbol?: string;
  alert_type?: string;
  title?: string;
  detail?: string;
  manipulation_type?: string;
  lifecycle_stage?: string;
  severity?: string;
  message?: string;
  confidence?: number;
  created_at?: string;
}

export interface ManipulationSignalItem {
  case_id: string;
  symbol: string;
  manipulation_type: string;
  lifecycle_stage: string;
  signal: {
    action: string;
    direction: string;
    sizing: string;
    stop_loss: string;
    rationale: string;
    risk_level: string;
  };
}

export interface StrategyImpactResponse {
  case_id: string;
  affected_strategies: Array<{
    strategy_id?: string;
    name?: string;
    matches_symbols?: boolean;
    manipulation_filter?: {
      enabled?: boolean;
      would_block?: boolean;
      reason_codes?: string[];
    };
    impact?: string;
    action?: string;
  }>;
  total_affected: number;
  total_protected: number;
}

export interface HistoricalScanResponse {
  symbol: string;
  scanned_candles: number;
  events_detected: number;
  confirmed_cases: number;
  state?: string;
  reason_codes?: string[];
}

// ---------- /api/ai-research/v2 + factors + rag ----------
export interface AgentOpinion {
  role: string;
  stance: string;
  reasoning: string;
  confidence: number;
  key_factors: string[];
}

export interface ResearchReportResponse {
  id: string;
  run_id: number;
  symbol: string;
  market: string;
  timeframe: string;
  rating: string;
  direction: string;
  confidence: number;
  uncertainty: number;
  risk_level: string;
  agent_opinions: Record<string, AgentOpinion>;
  summary: string;
  facts: string[];
  model_interpretation: string;
  trading_implication: string;
  risk_warning: string;
  strategy_impact: string;
  evidence: string[];
  prompt_version?: string;
  created_at?: string | null;
}

export interface SignalCandidateResponse {
  id: string;
  report_id: string;
  symbol: string;
  direction: string;
  confidence: number;
  risk_level: string;
  reasoning: string;
  entry_logic: string;
  exit_logic: string;
  suggested_indicators: string[];
  time_horizon: string;
  can_live_trade: boolean;
  can_backtest: boolean;
  can_paper_trade: boolean;
  requires_human_confirm: boolean;
  created_at?: string | null;
}

export interface StrategyDraftResponse {
  id: string;
  candidate_id: string;
  report_id: string;
  name: string;
  description: string;
  rule_dsl: Record<string, unknown>;
  dsl_valid: boolean;
  dsl_errors: Array<Record<string, unknown>>;
  dsl_warnings: Array<Record<string, unknown>>;
  source_type: string;
  auto_execute: boolean;
  requires_human_confirm: boolean;
  created_at?: string | null;
}

export interface FactorMeta {
  name: string;
  category: string;
  description: string;
}

export interface QlibStatusResponse {
  ready: boolean;
  engine: string;
  lightgbm_available: boolean;
  pyqlib_native_available: boolean;
  alpha158_feature_count: number;
  supported_markets: string[];
}

export interface QlibFeatureImportance {
  feature: string;
  importance_pct: number;
  description: string;
}

export interface QlibAssetRanking {
  rank: number;
  symbol: string;
  predicted_return_pct: number;
  z_score: number;
  signal: "OVERWEIGHT" | "UNDERWEIGHT" | "NEUTRAL" | string;
  last_close: number;
  ret_20d_pct: number;
  rsv20: number;
  corr_pv20: number;
}

export interface QlibAlpha158RankResponse {
  status: string;
  engine: string;
  pyqlib_native_available?: boolean;
  market: string;
  period?: string;
  forward_days?: number;
  universe_size?: number;
  train_days?: number;
  test_days?: number;
  feature_count?: number;
  message?: string;
  metrics?: {
    // null when the statistic could not be measured (no observations, or zero dispersion)
    ic_mean: number | null;
    ic_std: number | null;
    ic_std_hac?: number | null;
    ic_ir: number | null;
    rank_ic_mean: number | null;
    long_short_return: number | null;
    long_short_sharpe: number | null;
    ic_valid: boolean;
    rank_ic_valid: boolean;
  };
  feature_importances?: QlibFeatureImportance[];
  rankings?: QlibAssetRanking[];
}

export interface RagDocument {
  id: number | string;
  filename: string;
  folder?: string;
  content_type?: string;
  preview?: string;
  source?: string;
  chunks?: number;
  concepts?: number;
  chunks_count?: number;
  persisted?: boolean;
  created_at?: string;
}

export interface LLMModelOption {
  id: string;
  name: string;
  owned_by?: string;
  context_length?: number | null;
  groups?: string[];
  recommended?: boolean;
}

export interface FetchLLMModelsResponse {
  provider_name: string;
  base_url: string;
  models: LLMModelOption[];
  total: number;
  recommended_default: string;
  groups: string[];
  source: string;
  warning?: string;
}

export interface PackyAPILoginResponse {
  provider: AdminProvider;
  models: LLMModelOption[];
  total_models: number;
  recommended_default: string;
  token_name: string;
  created_new_token: boolean;
  group: string;
  groups: string[];
}

export interface ShadowWindowRow {
  symbol?: string;
  timeframe?: string;
  status?: string;
  zone_type?: string;
  fast_timeframe?: string;
  direction?: string;
  fast_candle_count?: number | null;
  fast_candle_max?: number | null;
  filled_ratio?: number | null;
  violation_count?: number | null;
  reclaim_count?: number | null;
  [key: string]: unknown;
}

export interface ScannerPreset {
  id: string;
  name: string;
  eyebrow: string;
  description: string;
  default_min_volume: number;
  default_top_k: number;
  default_direction: string;
}

export interface ScannerHitItem {
  id?: string;
  profile_id?: string | null;
  preset_id: string;
  market_id: string;
  sector_id?: string;
  sector_name?: string;
  exchange: string;
  symbol: string;
  direction: string;
  score: number;
  price: number;
  change_24h_pct: number;
  /** False when the ticker published no 24h change; `change_24h_pct` is then a placeholder. */
  change_24h_known?: boolean;
  quote_volume_24h: number;
  /** False when the ticker published no turnover; `quote_volume_24h` is then a placeholder. */
  quote_volume_24h_known?: boolean;
  spread_bps: number;
  /** False when the ticker published no two-sided book; `spread_bps` is then a placeholder. */
  spread_bps_known?: boolean;
  /** Equity only: false when the exchange is outside its regular session window, so the quote is a last close or an auction print. Absent/null = unknown. */
  regular_session_open?: boolean | null;
  funding_rate?: number | null;
  /** Estimated from 24h change%/range% (capped), not measured from traded volume — see lib/volumeRatio. */
  volume_ratio: number;
  tags: string[];
  metrics: Record<string, number>;
  signal_id?: string | null;
  detected_at?: string | null;
}

export interface MarketBreadthSummary {
  total: number;
  advancers: number;
  decliners: number;
  unchanged: number;
  /** Tickers whose 24h change was never published — not counted as unchanged. */
  unknown?: number;
  /** Share of the tickers that published a 24h change which advanced; null when none did. */
  advance_ratio_pct: number | null;
  avg_change_pct: number | null;
  total_volume_24h: number | null;
  /** Tickers whose 24h turnover was never published, so the total is a lower bound. */
  volume_unknown?: number;
  top_sector?: string | null;
}

export interface SectorHeatmapEntry {
  sector_id: string;
  sector_name: string;
  market_id: string;
  count: number;
  advancers: number;
  decliners: number;
  unknown?: number;
  avg_change_pct: number;
  /** False when no member published a 24h change; `avg_change_pct` is then a placeholder. */
  avg_change_known?: boolean;
  total_volume_24h: number;
  volume_unknown?: number;
  /** Mean of the members' estimated volume ratios — see lib/volumeRatio. */
  avg_volume_ratio: number;
  /** False when no member published the inputs the ratio is derived from; the number is then a placeholder. */
  avg_volume_ratio_known?: boolean;
  /** Members left out of `avg_volume_ratio` because their inputs were never published. */
  volume_ratio_unknown?: number;
  leaders: Array<{
    symbol: string;
    price: number;
    change_24h_pct: number;
    change_24h_known?: boolean;
    volume_ratio: number;
  }>;
}

export interface SectorCatalogItem {
  id: string;
  name: string;
  market_id: string;
  description: string;
  benchmark_symbol: string;
  tickers: string[];
}

export interface MarketScanResponse {
  preset_id: string;
  market_id: string;
  sector_id?: string;
  exchange: string;
  source_mode: string;
  updated_at?: string | null;
  funnel: {
    total_scanned: number;
    l0_passed: number;
    l1_shortlisted: number;
    hits_emitted: number;
    cooldown_skipped: number;
  };
  breadth?: MarketBreadthSummary;
  sector_heatmap?: SectorHeatmapEntry[];
  hits: ScannerHitItem[];
  candidates: ScannerHitItem[];
}

export interface ScannerProfileItem {
  id: string;
  name: string;
  preset_id: string;
  market_id: string;
  exchange: string;
  quote_asset: string;
  min_24h_volume: number;
  max_spread_bps: number;
  exclude_stables: boolean;
  top_k: number;
  cooldown_minutes: number;
  auto_signal: boolean;
  auto_paper: boolean;
  enabled: boolean;
  last_run_at?: string | null;
  last_hit_count: number;
}

export interface UniverseBacktestResponse {
  backtest_run_id: number | null;
  mode: string;
  sector_id?: string;
  data_source_mode: string;
  universe_symbols: string[];
  metrics: Record<string, unknown>;
  equity_curve: Array<{ timestamp: string; equity: number; drawdown: number }>;
  trades: Array<Record<string, unknown>>;
  symbol_breakdown: Array<{
    symbol: string;
    sector_id?: string;
    sector_name?: string;
    trades: number;
    wins: number;
    win_rate: number;
    total_profit: number;
    avg_return_pct: number;
    contribution_pct: number;
  }>;
  sector_breakdown?: Array<{
    sector_id: string;
    sector_name: string;
    symbol_count: number;
    symbols: string[];
    trades: number;
    wins: number;
    win_rate: number;
    total_profit: number;
    contribution_pct: number;
  }>;
  universe_windows: Array<{
    timestamp: string;
    selected_symbols: string[];
    eligible_count: number;
  }>;
  scanner_events_summary: {
    signals_triggered: number;
    executed_trades: number;
    skipped_slot_cap: number;
    avg_mfe_pct: number;
    avg_mae_pct: number;
    rebalance_windows: number;
  };
}

/* ── StrategyGroup & Optional Meta-Router ──────────────────────────────── */

export type StrategyGroupAllocationMode = "shared_slot" | "equal_weight" | "soft_router" | "custom_weight";
export type StrategyGroupRoleKey = "bull" | "range" | "bear" | "core" | "satellite" | "custom";
export type StrategyGroupRegime = "BULL" | "RANGE" | "BEAR";

export interface StrategyGroupRouterConfig {
  confirm_weeks: number;
  weight_matrix?: Record<StrategyGroupRegime, Record<string, number>> | null;
  bear_weight_cap: number;
}

export interface StrategyGroupMember {
  id: string;
  group_id: string;
  strategy_id: string;
  strategy_name: string;
  strategy_status: string;
  strategy_version_id?: string | null;
  version_no?: number | null;
  role_key: StrategyGroupRoleKey;
  enabled: boolean;
  base_weight: number;
  max_weight_cap: number;
  priority: number;
  market_id?: string | null;
  symbols: string[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface StrategyGroupRunSummary {
  id: string;
  group_id: string;
  mode: string;
  allocation_mode: string;
  as_of: string;
  macro_regime?: string | null;
  regime_snapshot?: Record<string, unknown> | null;
  intents_snapshot: Array<Record<string, unknown>>;
  merged_orders: Array<Record<string, unknown>>;
  metrics_summary: Record<string, unknown>;
  status: string;
  created_by: string;
  created_at?: string | null;
}

export interface StrategyGroup {
  id: string;
  name: string;
  description?: string | null;
  allocation_mode: StrategyGroupAllocationMode;
  benchmark_symbol?: string | null;
  resolved_benchmark_symbol?: string | null;
  capital_pool_id?: string | null;
  max_gross_exposure: number;
  max_symbol_weight: number;
  min_rebalance_delta: number;
  router_config?: StrategyGroupRouterConfig | null;
  status: "draft" | "active" | "paused" | "archived";
  member_count: number;
  enabled_member_count: number;
  members: StrategyGroupMember[];
  latest_run?: StrategyGroupRunSummary | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface MergedOrderItem {
  symbol: string;
  net_target_weight: number;
  current_weight: number;
  delta_weight: number;
  action: "BUY" | "SELL" | "HOLD";
  gross_intent_weight: number;
  netting_saved_weight: number;
  contributors: Record<string, number>;
}

export interface RebalancePreviewResponse {
  run_id?: string | null;
  group_id: string;
  allocation_mode: string;
  as_of: string;
  resolved_benchmark_symbol?: string | null;
  macro_regime?: string | null;
  applied_leg_weights: Record<string, number>;
  orders: MergedOrderItem[];
  gross_intent_total: number;
  net_exposure_total: number;
  netting_saved_total: number;
  netting_saved_pct: number;
  cash_reserve: number;
  scaling_applied: number;
  warnings: string[];
}

export interface StrategyGroupModeComparison {
  allocation_mode: StrategyGroupAllocationMode;
  label: string;
  applied_leg_weights: Record<string, number>;
  gross_intent_total: number;
  net_exposure_total: number;
  netting_saved_total: number;
  netting_saved_pct: number;
  cash_reserve: number;
  scaling_applied: number;
  action_counts: Record<string, number>;
  orders: MergedOrderItem[];
  note: string;
}

export interface CompareModesResponse {
  run_id?: string | null;
  group_id: string;
  as_of: string;
  resolved_benchmark_symbol?: string | null;
  macro_regime: string;
  modes: StrategyGroupModeComparison[];
  leg_attribution: Array<{
    leg_key: string;
    strategy_id: string;
    strategy_name: string;
    role_key: string;
    enabled: boolean;
    base_weight: number;
    max_weight_cap: number;
    intent_count: number;
    raw_weight_sum: number;
    symbols: string[];
  }>;
  warnings: string[];
}

/* ── StrategyGroup Phase 2: Execution Dispatch & Equity Curve Comparison ─ */

export interface StrategyGroupSafetyStatus {
  allowed: boolean;
  new_entries_allowed: boolean;
  manual_block_active: boolean;
  live_gate_ok: boolean;
  active_member_runs: number;
  lock_details: Array<Record<string, unknown>>;
  reasons: string[];
}

export interface StrategyGroupDispatchResponse {
  command_id: string;
  group_id: string;
  mode: string;
  status: string;
  idempotency_key: string;
  deduplicated: boolean;
  safety: StrategyGroupSafetyStatus;
}

export interface EquityCurvePoint {
  date: string;
  shared_slot: number;
  equal_weight: number;
  soft_router: number;
  custom_weight: number;
  benchmark?: number | null;
  regime: string;
}

export interface ModeBacktestMetrics {
  allocation_mode: StrategyGroupAllocationMode;
  label: string;
  total_return_pct: number;
  cagr_pct: number;
  max_drawdown_pct: number;
  sharpe: number;
  avg_exposure_pct: number;
  turnover_x_per_year: number;
  netting_saved_pct: number;
}

export interface LegBacktestMetrics {
  leg_key: string;
  strategy_id: string;
  strategy_name: string;
  role_key: string;
  enabled: boolean;
  total_return_pct: number;
  cagr_pct: number;
  max_drawdown_pct: number;
  sharpe: number;
  avg_exposure_pct: number;
}

export interface EquityCompareResponse {
  group_id: string;
  run_id?: string | null;
  data_source_mode: string;
  benchmark_symbol?: string | null;
  bars: number;
  start_date: string;
  end_date: string;
  fee_per_side: number;
  regime_counts: Record<string, number>;
  latest_regime?: string | null;
  series: EquityCurvePoint[];
  mode_metrics: ModeBacktestMetrics[];
  leg_metrics: LegBacktestMetrics[];
  warnings: string[];
}
