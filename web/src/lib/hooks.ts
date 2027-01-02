import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getAuthToken } from "./api";
import { apiUrl } from "@/shared/config";

// `placeholderData: keepPreviousData` is only allowed on a static query key. On a
// parameterized key it renders the previous entity's payload under the new entity's
// label — another symbol's candles, another signal's detail, another filter's rows.

/** 列表响应解包:兼容裸数组与包装对象({items}/{results}/{data}/{documents}/自定义键),杜绝 xxx.map is not a function */
function unwrapList<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === "object") {
    const o = data as Record<string, unknown>;
    for (const k of ["items", "results", "data", "documents", "list", "agents", "providers", "runs", "signals", "reports", "candidates", "scores", "cases", "strategies"]) {
      if (Array.isArray(o[k])) return o[k] as T[];
    }
  }
  return [];
}
import type {
  DashboardKPIs,
  ExecutionCenterResponse,
  OrdersPositionsResponse,
  ReconciliationBusResponse,
  RiskOverviewResponse,
  StopProtectionResponse,
  VolatilityLocksResponse,
  ExchangeStopsResponse,
  CircuitBreakersResponse,
  MarketStructureResponse,
  StructureMatrixResponse,
  ManipulationScore,
  ManipulationCaseSummary,
  ManipulationCaseDetail,
  ManipulationSimilarCase,
  ManipulationTrainingStats,
  GrowthReport,
  StrategyCandidate,
  ShadowStrategyDraft,
  ShadowBacktestComparison,
  StrategyUpgradeRequest,
  FailureClusteringResponse,
  AIResearchRun,
  AgentFrameworkCatalog,
  AgentProfile,
  ExternalMcpServerItem,
  ResearchSkillItem,
  AgentTask,
  StrategyRunView,
  AdminProvider,
  SystemSettingView,
  SentimentMarket,
  RiskRules,
  RiskRulesUpdate,
  DashboardResponse,
  EquityPoint,
  GlobalStatusResponse,
  LiveReadinessResponse,
  SignalSummary,
  HotspotsFeedResponse,
  PaperSignalPosition,
  SignalSourceStatsResponse,
  TradingCommandResponse,
  StartLiveSmallResponse,
  DisableAutoResponse,
  ManipulationRadarOverview,
  ManipulationAlertItem,
  ManipulationSignalItem,
  StrategyImpactResponse,
  HistoricalScanResponse,
  ResearchReportResponse,
  SignalCandidateResponse,
  StrategyDraftResponse,
  FactorMeta,
  FetchLLMModelsResponse,
  PackyAPILoginResponse,
  QlibAlpha158RankResponse,
  QlibStatusResponse,
  RagDocument,
  ShadowWindowRow,
} from "./types";

export interface CurrentUserProfile {
  id: number;
  username: string;
  email: string;
  is_active: boolean;
  is_superuser: boolean;
}

export interface CurrentTenantProfile {
  id: string;
  name: string;
  slug: string;
  role: string;
  plan: string;
}

export function useCurrentUser() {
  return useQuery({
    queryKey: ["auth", "me"],
    queryFn: () => api.get<CurrentUserProfile>("/auth/me"),
    enabled: Boolean(getAuthToken()),
    staleTime: 5 * 60_000,
    refetchInterval: false,
    retry: false,
  });
}

export function useCurrentTenant() {
  return useQuery({
    queryKey: ["auth", "tenant"],
    queryFn: () => api.get<CurrentTenantProfile>("/auth/tenant"),
    enabled: Boolean(getAuthToken()),
    staleTime: 5 * 60_000,
    refetchInterval: false,
    retry: false,
  });
}

export function useDashboard() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["overview", "dashboard"],
    queryFn: () => api.get<DashboardResponse>("/api/overview/dashboard"),
    refetchInterval: 10_000,
  });
}

export function useGlobalStatus() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["overview", "global-status"],
    queryFn: () => api.get<GlobalStatusResponse>("/api/overview/global-status"),
    refetchInterval: 10_000,
  });
}

export function useLiveReadiness(params?: {
  mode?: string;
  strategy_id?: string;
  capital_pool_id?: string;
  exchange?: string;
}) {
  const mode = params?.mode || "";
  const strategyId = params?.strategy_id || "";
  const capitalPoolId = params?.capital_pool_id || "";
  const exchange = params?.exchange || "";
  return useQuery({
    queryKey: ["overview", "live-readiness", mode, strategyId, capitalPoolId, exchange],
    queryFn: () => {
      const sp = new URLSearchParams();
      if (mode) sp.set("mode", mode);
      if (strategyId) sp.set("strategy_id", strategyId);
      if (capitalPoolId) sp.set("capital_pool_id", capitalPoolId);
      if (exchange) sp.set("exchange", exchange);
      const q = sp.toString();
      return api.get<LiveReadinessResponse>(`/api/overview/live-readiness${q ? `?${q}` : ""}`);
    },
    refetchInterval: 15_000,
  });
}

export function useDashboardKPIs(enabled = true) {
  return useQuery({
    enabled,
    placeholderData: keepPreviousData,
    queryKey: ["dashboard", "kpis"],
    queryFn: () => api.get<DashboardKPIs>("/api/dashboard/kpis"),
    refetchInterval: 10_000,
  });
}

export function useEquityCurve(enabled = true) {
  return useQuery({
    enabled,
    placeholderData: keepPreviousData,
    queryKey: ["dashboard", "equity-curve"],
    queryFn: () => api.get<EquityPoint[]>("/api/dashboard/equity-curve"),
    staleTime: 30_000,
    refetchInterval: 30_000,
  });
}

export function useSignals() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["signals", "list"],
    queryFn: () => api.get<SignalSummary[]>("/api/v2/signals"),
    select: (d) => unwrapList<SignalSummary>(d),
    refetchInterval: 10_000,
  });
}

export function useHotspotsFeed(symbol?: string, source?: string) {
  return useQuery({
    queryKey: ["hotspots", "feed", symbol ?? "", source ?? ""],
    queryFn: () => {
      const sp = new URLSearchParams();
      if (symbol) sp.set("symbol", symbol);
      if (source && source !== "all") sp.set("source", source);
      const q = sp.toString();
      return api.get<HotspotsFeedResponse>(`/api/v2/hotspots/feed${q ? `?${q}` : ""}`);
    },
    refetchInterval: 25_000,
  });
}

export function usePaperSignalPositions(status?: string, refresh = false, enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["signals", "paper-positions", status ?? "all", refresh],
    queryFn: () => {
      const sp = new URLSearchParams();
      if (status) sp.set("status", status);
      if (refresh) sp.set("refresh", "true");
      const q = sp.toString();
      return api.get<{ positions: PaperSignalPosition[]; total: number }>(
        `/api/v2/signals/paper-positions${q ? `?${q}` : ""}`,
      );
    },
    refetchInterval: 10_000,
  });
}

export function useClosePaperSignal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { signalId: string; exitPrice?: number; reason?: string }) =>
      api.post<PaperSignalPosition>(`/api/v2/signals/${params.signalId}/close-paper`, {
        exit_price: params.exitPrice,
        reason: params.reason ?? "manual_close",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      qc.invalidateQueries({ queryKey: ["brokers", "paper-account"] });
      qc.invalidateQueries({ queryKey: ["manipulation"] });
    },
  });
}

export function useSignalSourceStats() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["signals", "source-stats"],
    queryFn: () => api.get<SignalSourceStatsResponse>("/api/v2/signals/source-stats"),
    refetchInterval: 15_000,
  });
}

export function useExecutionCenter() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["execution", "center"],
    queryFn: () => api.get<ExecutionCenterResponse>("/api/execution/center"),
    retry: false,
    refetchInterval: (q) =>
      q.state.error && typeof q.state.error === "object" && "status" in q.state.error && q.state.error.status === 403
        ? false
        : 8_000,
  });
}

export function useOrdersPositions(enabled = true) {
  return useQuery({
    enabled,
    placeholderData: keepPreviousData,
    queryKey: ["execution", "orders-positions"],
    queryFn: () => api.get<OrdersPositionsResponse>("/api/execution/orders"),
    retry: false,
    refetchInterval: (q) =>
      q.state.error && typeof q.state.error === "object" && "status" in q.state.error && q.state.error.status === 403
        ? false
        : 8_000,
  });
}

export function useReconciliationBus() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["reconciliation", "bus"],
    queryFn: () => api.get<ReconciliationBusResponse>("/api/reconciliation/bus"),
    refetchInterval: 15_000,
  });
}

export function useRiskOverview() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["risk", "overview"],
    queryFn: () => api.get<RiskOverviewResponse>("/api/risk/overview"),
    refetchInterval: 10_000,
  });
}

export function useStopProtection() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["risk", "stop-protection"],
    queryFn: () => api.get<StopProtectionResponse>("/api/risk/stop-protection"),
    refetchInterval: 10_000,
  });
}

export function useCircuitBreakers() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["risk", "circuit-breakers"],
    queryFn: () => api.get<CircuitBreakersResponse>("/api/risk/circuit-breakers"),
    refetchInterval: 10_000,
  });
}

export function useMarketStructure(symbol = "BTC/USDT", timeframe = "5m") {
  return useQuery({
    queryKey: ["structure", "market-view", symbol, timeframe],
    queryFn: () =>
      api.get<MarketStructureResponse>(
        `/api/structure/market-view?symbol=${encodeURIComponent(symbol)}&timeframe=${timeframe}`
      ),
    enabled: Boolean(symbol),
    refetchInterval: 15_000,
  });
}

export function useStructureMatrix(symbol = "BTC/USDT") {
  return useQuery({
    queryKey: ["structure", "matrix", symbol],
    queryFn: () =>
      api.get<StructureMatrixResponse>(`/api/structure/matrix?symbol=${encodeURIComponent(symbol)}`),
    enabled: Boolean(symbol),
    refetchInterval: 15_000,
  });
}

export function useManipulationScores() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["manipulation", "scores"],
    queryFn: () => api.get<ManipulationScore[]>("/api/v2/manipulation/scores"),
    select: (d) => unwrapList<ManipulationScore>(d),
    staleTime: 10_000,
    refetchInterval: 12_000,
  });
}

export function useManipulationCases(activeOnly = true) {
  return useQuery({
    queryKey: ["manipulation", "cases", activeOnly],
    queryFn: () =>
      api.get<ManipulationCaseSummary[]>(`/api/v2/manipulation/cases?active_only=${activeOnly}`),
    select: (d) => unwrapList<ManipulationCaseSummary>(d),
    staleTime: 12_000,
    refetchInterval: 15_000,
  });
}

export function useManipulationCaseDetail(caseId: string | null) {
  return useQuery({
    queryKey: ["manipulation", "case", caseId],
    queryFn: () => api.get<ManipulationCaseDetail>(`/api/v2/manipulation/cases/${caseId}`),
    enabled: Boolean(caseId),
    staleTime: 30_000,
  });
}

export function useManipulationSimilarCases(caseId: string | null) {
  return useQuery({
    queryKey: ["manipulation", "similar", caseId],
    queryFn: () =>
      api.get<{ similar: ManipulationSimilarCase[]; total: number }>(
        `/api/v2/manipulation/cases/${caseId}/similar?top_n=5`,
      ),
    enabled: Boolean(caseId),
    staleTime: 60_000,
  });
}

export function useScanManipulation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { symbol: string; timeframe: string }) =>
      api.post<ManipulationScore>("/api/v2/manipulation/scan", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["manipulation"] });
    },
  });
}

export function useHistoricalScanManipulation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ symbol, market = "crypto", limit = 500 }: { symbol: string; market?: string; limit?: number }) =>
      api.post<HistoricalScanResponse>(
        `/api/v2/manipulation/historical-scan?symbol=${encodeURIComponent(symbol)}&market=${encodeURIComponent(market)}&limit=${limit}`,
        {},
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["manipulation"] });
    },
  });
}

export function usePushManipulationSignal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { caseId: string; profile: "aggressive" | "conservative"; timeframe?: string; note?: string }) =>
      api.post<{ signal_id: string; case_id: string; symbol: string; profile: string; action: string; direction: string; status: string }>(
        `/api/v2/manipulation/cases/${params.caseId}/push-to-signal`,
        { profile: params.profile, timeframe: params.timeframe ?? "1h", note: params.note },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals"] });
    },
  });
}

export function useManipulationTrainingStats() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["manipulation", "training-stats"],
    queryFn: () => api.get<ManipulationTrainingStats>("/api/v2/manipulation/training/stats"),
    staleTime: 60_000,
  });
}

export function useTrainManipulationModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api.post<{ trained: boolean; sample_count: number; model_version: string; model_type: string; min_samples: number }>(
        "/api/v2/manipulation/training/train",
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["manipulation"] });
    },
  });
}

export function useGrowthReports() {
  return useQuery({
    placeholderData: keepPreviousData,    queryKey: ["growth", "reports"],
    queryFn: () => api.get<GrowthReport[]>("/api/growth/reports"),
     select: (d) => unwrapList<GrowthReport>(d),
  });
}

export function useStrategyCandidates() {
  return useQuery({
    placeholderData: keepPreviousData,    queryKey: ["growth", "candidates"],
    queryFn: () => api.get<StrategyCandidate[]>("/api/growth/candidates"),
     select: (d) => unwrapList<StrategyCandidate>(d),
  });
}

export function useShadowStrategies() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["growth", "shadow-strategies"],
    queryFn: () => api.get<ShadowStrategyDraft[]>("/api/shadow-strategies"),
    select: (d) => unwrapList<ShadowStrategyDraft>(d),
  });
}

export function useValidateShadowStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      api.post<{ valid: boolean; error_count: number }>(`/api/shadow-strategies/${id}/validate`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth", "shadow-strategies"] });
    },
  });
}

export function useBacktestShadowStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      api.post<{ backtest_command_id: string; command_status: string }>(
        `/api/shadow-strategies/${id}/backtest`,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth", "shadow-strategies"] });
      qc.invalidateQueries({ queryKey: ["growth", "shadow-comparison"] });
    },
  });
}

export function useShadowComparison(id: string, enabled = true) {
  return useQuery({
    queryKey: ["growth", "shadow-comparison", id],
    queryFn: () => api.get<ShadowBacktestComparison>(`/api/shadow-strategies/${id}/comparison`),
    enabled: Boolean(id) && enabled,
  });
}

export function useRequestShadowUpgrade() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      api.post<StrategyUpgradeRequest>(`/api/shadow-strategies/${id}/request-upgrade`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth", "shadow-strategies"] });
      qc.invalidateQueries({ queryKey: ["growth", "upgrade-requests"] });
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}

export function useUpgradeRequests(strategyId: string | undefined) {
  return useQuery({
    queryKey: ["growth", "upgrade-requests", strategyId],
    queryFn: () =>
      api.get<StrategyUpgradeRequest[]>(`/api/v2/strategies/${strategyId}/upgrade-requests`),
    select: (d) => unwrapList<StrategyUpgradeRequest>(d),
    enabled: Boolean(strategyId),
  });
}

export function useApproveUpgradeRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { strategyId: string; requestId: string; approvedBy?: string }) =>
      api.post<{ id: string; version_no: number }>(
        `/api/v2/strategies/${params.strategyId}/upgrade-requests/${params.requestId}/approve`,
        { approved_by: params.approvedBy ?? "workstation_owner" },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth", "shadow-strategies"] });
      qc.invalidateQueries({ queryKey: ["growth", "upgrade-requests"] });
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}

export function useFailureClustering() {
  return useQuery({
    placeholderData: keepPreviousData,    queryKey: ["growth", "failure-summary"],
    queryFn: () => api.get<FailureClusteringResponse>("/api/growth/failure-summary"),
  });
}

export function useGenerateShadowFromCluster() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (clusterId: string) =>
      api.post<ShadowStrategyDraft>(
        `/api/growth/failure-clusters/${clusterId}/generate-shadow-strategy`,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth", "shadow-strategies"] });
    },
  });
}

export function useAIResearchRuns() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["ai-research", "runs"],
    queryFn: () => api.get<AIResearchRun[]>("/api/ai-research/runs?summary=true&limit=60"),
    select: (d) => unwrapList<AIResearchRun>(d),
    staleTime: 15_000,
    refetchInterval: (query) => {
      const rows = unwrapList<AIResearchRun>(query.state.data);
      const hasActive = rows.some((r) => r.status === "running" || r.status === "pending");
      return hasActive ? 1500 : false;
    },
  });
}

export interface ResearchRunBundle {
  run: AIResearchRun;
  report: ResearchReportResponse | null;
  candidates: SignalCandidateResponse[];
}

export function prefetchResearchRunBundle(
  qc: ReturnType<typeof useQueryClient>,
  runId: number
) {
  void qc.prefetchQuery({
    queryKey: ["ai-research", "bundle", runId],
    queryFn: () => api.get<ResearchRunBundle>(`/api/ai-research/v2/runs/${runId}/bundle`),
    staleTime: 5 * 60_000,
  });
}

export function useResearchRunBundle(runId: number | null, isRunning = false) {
  return useQuery({
    queryKey: ["ai-research", "bundle", runId],
    queryFn: () => api.get<ResearchRunBundle>(`/api/ai-research/v2/runs/${runId}/bundle`),
    enabled: runId != null,
    staleTime: isRunning ? 0 : 5 * 60_000,
    refetchInterval: isRunning ? 1500 : false,
    retry: false,
  });
}

export function useAgents() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["agents", "list"],
    queryFn: () => api.get<AgentProfile[]>("/api/agents"),
    select: (d) => unwrapList<AgentProfile>(d),
    staleTime: 60_000,
  });
}

export interface MarketSnapshotResponse {
  market_id: string;
  sector_id: string;
  source_mode: string;
  total_pairs: number;
  l0_eligible_pairs: number;
  breadth?: import("./types").MarketBreadthSummary;
  sector_heatmap?: import("./types").SectorHeatmapEntry[];
  items: import("./types").ScannerHitItem[];
}

export function useMarketSnapshot(
  market: string,
  sector: string,
  demoMode: boolean,
  opts?: { limit?: number; refetchInterval?: number }
) {
  const limit = opts?.limit ?? 100;
  return useQuery({
    queryKey: ["market-snapshot", market, sector, demoMode, limit],
    queryFn: () => {
      const qs = new URLSearchParams({
        market_id: market,
        sector_id: sector,
        limit: String(limit),
        allow_offline_benchmark: demoMode ? "true" : "false",
      });
      return api.get<MarketSnapshotResponse>(`/api/v2/scanner/snapshot?${qs.toString()}`);
    },
    staleTime: 10_000,
    refetchInterval: opts?.refetchInterval ?? 15_000,
    retry: false,
  });
}

export function useStrategyRuns() {
  return useQuery({
    placeholderData: keepPreviousData,    queryKey: ["strategy-runs", "list"],
    queryFn: () => api.get<StrategyRunView[]>("/api/v2/strategy-runs"),
     select: (d) => unwrapList<StrategyRunView>(d),
  });
}

export function useAdminProviders() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["admin", "providers"],
    queryFn: () => api.get<AdminProvider[]>("/api/admin/providers"),
    select: (d) => unwrapList<AdminProvider>(d),
    staleTime: 30_000,
    refetchInterval: false,
    refetchOnWindowFocus: false,
  });
}

export function useSystemSettings() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["admin", "system-settings"],
    queryFn: () => api.get<SystemSettingView[]>("/api/admin/system-settings"),
    select: (d) => unwrapList<SystemSettingView>(d),
    staleTime: 30_000,
    refetchInterval: false,
    refetchOnWindowFocus: false,
  });
}

/* ---------- Provider CRUD ---------- */

export function useCreateProvider() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<AdminProvider>("/api/admin/providers", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["ai-research", "models"] });
    },
  });
}

export function useUpdateProvider() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number } & Record<string, unknown>) =>
      api.put<AdminProvider>(`/api/admin/providers/${id}`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["ai-research", "models"] });
    },
  });
}

export function useDeleteProvider() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del(`/api/admin/providers/${id}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["ai-research", "models"] });
    },
  });
}

export function useTestProvider() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.post(`/api/admin/providers/${id}/test`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function useToggleProvider() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, enable }: { id: number; enable: boolean }) =>
      api.post(`/api/admin/providers/${id}/${enable ? "enable" : "disable"}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["ai-research", "models"] });
    },
  });
}

export function useDetectLocalRuntimes() {
  return useMutation({
    mutationFn: () =>
      api.post<{
        detected: Array<{
          kind: string;
          category: string;
          provider_name: string;
          label: string;
          endpoint: string;
          models: string[];
          suggested_model?: string;
          ready: boolean;
        }>;
        total: number;
      }>("/api/admin/providers/detect-local"),
  });
}

export function useBulkImportProviders() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (rawText: string) =>
      api.post<{
        imported: Array<{ category: string; provider_name: string; action: string }>;
        imported_count: number;
        skipped_keys: string[];
      }>("/api/admin/providers/bulk-import", { raw_text: rawText }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "providers"] }),
  });
}

export function useOpenRouterOAuthExchange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { code: string; code_verifier: string; model?: string; instance_name?: string }) =>
      api.post<AdminProvider>("/api/admin/providers/openrouter/oauth-exchange", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
    },
  });
}

export function useFetchLLMModels() {
  return useMutation({
    mutationFn: (body: {
      provider_id?: number;
      provider_name: string;
      base_url?: string;
      api_key?: string;
    }) => api.post<FetchLLMModelsResponse>("/api/admin/providers/llm/models", body),
  });
}

export function usePackyAPILogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      username: string;
      password: string;
      base_url?: string;
      group?: string;
      model?: string;
      instance_name?: string;
    }) => api.post<PackyAPILoginResponse>("/api/admin/providers/packyapi/login", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
    },
  });
}

export function useProviderRoutingSummary() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["admin", "providers-routing"],
    queryFn: () => api.get<import("./types").ProviderRoutingSummary>("/api/admin/providers/routing-summary"),
    refetchInterval: false,
    refetchOnWindowFocus: false,
  });
}

export function useSetPrimaryProvider() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.post<AdminProvider>(`/api/admin/providers/${id}/set-primary`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
    },
  });
}

export function useUpdateProviderRouting() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; priority?: number; is_active?: boolean; routing_role?: string; market_scope?: string }) =>
      api.patch<AdminProvider>(`/api/admin/providers/${id}/routing`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
    },
  });
}

export function useManipulationWatchlist() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["manipulation", "watchlist"],
    queryFn: () => api.get<import("./types").RadarWatchlistResponse>("/api/v2/manipulation/watchlist"),
    refetchInterval: false,
    refetchOnWindowFocus: false,
  });
}

export function useUpdateManipulationWatchlist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { symbols: string[]; run_now?: boolean }) =>
      api.put<import("./types").RadarWatchlistResponse>("/api/v2/manipulation/watchlist", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["manipulation"] });
    },
  });
}

export function useReleaseStatus() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["system", "release-status"],
    queryFn: () => api.get<import("./types").ReleaseStatusResponse>("/api/system/release-status"),
    refetchInterval: (query) => {
      const st = query.state.data?.state;
      return st === "deploying" || st === "rolling_back" ? 4_000 : 30_000;
    },
  });
}

export function useBrokerStatus() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["brokers", "status"],
    queryFn: () => api.get<import("./types").BrokerStatusResponse>("/api/v2/brokers/status"),
    refetchInterval: 15_000,
  });
}

export function useBrokerOverview(enabled = true) {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["brokers", "overview"],
    queryFn: () => api.get<import("./types").BrokerOverviewResponse>("/api/v2/brokers/overview"),
    enabled,
    refetchInterval: 12_000,
  });
}

export function useSubmitBrokerOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      symbol: string;
      side: "buy" | "sell";
      qty: number;
      order_type?: "market" | "limit";
      limit_price?: number;
      time_in_force?: "day" | "gtc";
      provider_name?: string;
      stop_loss?: number;
      take_profit?: number;
      reduce_only?: boolean;
      leverage?: number;
      margin_mode?: "cash" | "cross" | "isolated" | "reg_t_2x" | "day_trade_4x";
      td_mode?: "cash" | "cross" | "isolated";
    }) => api.post("/api/v2/brokers/orders", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      void qc.invalidateQueries({ queryKey: ["signals"] });
    },
  });
}

export function useCancelBrokerOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ provider_name, order_id, symbol }: { provider_name: string; order_id: string; symbol?: string }) => {
      const qs = symbol ? `?symbol=${encodeURIComponent(symbol)}` : "";
      return api.del(
        `/api/v2/brokers/orders/${encodeURIComponent(provider_name)}/${encodeURIComponent(order_id)}${qs}`
      );
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
    },
  });
}

export function useSignalPushConfig() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["brokers", "signal-push-config"],
    queryFn: () =>
      api.get<import("./types").SignalPushConfigResponse>("/api/v2/brokers/signal-push/config"),
  });
}

export function useUpdateSignalPushConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<import("./types").SignalPushConfig>) =>
      api.put<import("./types").SignalPushConfigResponse>("/api/v2/brokers/signal-push/config", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function useSendSignalDigest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body?: { hours?: number; channels?: string[] }) =>
      api.post<{
        date: string;
        ticket_count: number;
        title: string;
        sent: boolean;
        deliveries: Array<{ provider: string; ok: boolean; error?: string }>;
      }>("/api/v2/brokers/signal-push/send-digest", body ?? {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["notifications"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function usePushSignalOrderTicket() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      signalId,
      channels,
      entryPrice,
    }: {
      signalId: string;
      channels?: string[];
      entryPrice?: number;
    }) =>
      api.post<{
        sent: boolean;
        inbox_recorded: boolean;
        ticket: import("./types").ManualOrderTicket;
        deliveries: Array<{ provider: string; ok: boolean; error?: string }>;
      }>(`/api/v2/signals/${encodeURIComponent(signalId)}/push-order-ticket`, {
        ...(channels ? { channels } : {}),
        ...(entryPrice ? { entry_price: entryPrice } : {}),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}

export function useFutuOAuthStart() {
  return useMutation({
    mutationFn: (body: { redirect_uri: string; scope?: string }) =>
      api.post<{
        authorize_url: string;
        client_id: string;
        state: string;
        code_verifier: string;
        redirect_uri: string;
        scope: string;
      }>("/api/admin/providers/futu/oauth/start", body),
  });
}

export function useFutuOAuthExchange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      code: string;
      code_verifier: string;
      client_id: string;
      redirect_uri: string;
      mode?: string;
      trd_market?: string;
    }) =>
      api.post<{
        provider: Record<string, unknown>;
        mcp: { mcp_server_id: number; tools_count: number };
        expires_in: number;
      }>("/api/admin/providers/futu/oauth/exchange", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["agent-platform"] });
      void qc.invalidateQueries({ queryKey: ["mcp", "servers"] });
      void qc.invalidateQueries({ queryKey: ["agents", "catalog"] });
    },
  });
}

export function useFutuOAuthRefresh() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api.post<{
        provider: Record<string, unknown>;
        mcp: { mcp_server_id: number; tools_count: number };
        expires_in: number;
      }>("/api/admin/providers/futu/oauth/refresh", {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["admin", "providers"] });
      void qc.invalidateQueries({ queryKey: ["admin", "providers-routing"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
      void qc.invalidateQueries({ queryKey: ["agent-platform"] });
      void qc.invalidateQueries({ queryKey: ["mcp", "servers"] });
      void qc.invalidateQueries({ queryKey: ["agents", "catalog"] });
    },
  });
}

export function useDeployFutuOpenD() {
  return useMutation({
    mutationFn: (body?: { login_account?: string; login_pwd_md5?: string; port?: number; dry_run?: boolean }) =>
      api.post<{
        status: string;
        reachable: boolean;
        endpoint: string;
        command: string;
        message: string;
      }>("/api/admin/providers/futu/deploy-opend", body ?? {}),
  });
}

export function useSentimentMarket() {
  return useQuery({
    placeholderData: keepPreviousData,    queryKey: ["sentiment", "market"],
    queryFn: () => api.get<SentimentMarket>("/api/sentiment/market"),
  });
}

export function useRiskRules() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["risk", "rules"],
    queryFn: () => api.get<RiskRules>("/api/risk/rules"),
  });
}

export function useUpdateRiskRules() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RiskRulesUpdate) => api.put<RiskRules>("/api/risk/rules", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["risk"] }),
  });
}

export function useUpdateSystemSetting() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, value, category }: { key: string; value: Record<string, unknown>; category: string }) =>
      api.put(`/api/admin/system-settings/${encodeURIComponent(key)}`, { value, category, updated_by: "web" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "system-settings"] }),
  });
}

/* ---------- Trading Control ---------- */

export function useStartPaper() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      strategy_version_id: string;
      symbols: string[];
      stake_amount: number;
      initial_wallet: number;
      max_open_trades: number;
      exchange: string;
    }) => api.post<TradingCommandResponse>("/api/trading/start-paper", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["execution"] });
    },
  });
}

export function useStartLiveSmall() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      strategy_version_id: string;
      capital_pool_id: string;
      exchange_name: string;
      human_confirmed: boolean;
      confirmed_by: string;
    }) => api.post<StartLiveSmallResponse>("/api/trading/start-live-small", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["execution"] });
    },
  });
}

export function useDisableAuto() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { reason: string }) =>
      api.post<DisableAutoResponse>("/api/trading/disable-auto", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "dashboard"] });
      qc.invalidateQueries({ queryKey: ["overview", "global-status"] });
      qc.invalidateQueries({ queryKey: ["execution"] });
      qc.invalidateQueries({ queryKey: ["risk"] });
    },
  });
}

export function useRunLiveReadinessCheck() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<Record<string, unknown>>("/api/overview/live-readiness/check"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "global-status"] });
    },
  });
}

export function useEmergencyResume() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reason?: string) =>
      api.post<Record<string, unknown>>("/api/v2/emergency/resume", { reason: reason ?? "operator_resume" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["risk"] });
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "global-status"] });
      qc.invalidateQueries({ queryKey: ["execution"] });
    },
  });
}

/* ---------- Signal Actions ---------- */

export function useSignalDetail(id: string | null) {
  return useQuery({
    queryKey: ["signals", "detail", id],
    queryFn: () => api.get<Record<string, unknown>>(`/api/v2/signals/${id}`),
    enabled: !!id,
  });
}

export function useSignalNextActions(id: string | null) {
  return useQuery({
    queryKey: ["signals", "next-actions", id],
    queryFn: () => api.get<{ signal_id: string; status: string; next_actions: { type: string; enabled: boolean; label: string }[] }>(`/api/v2/signals/${id}/next-actions`),
    enabled: !!id,
  });
}

export function useSignalTransition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, target_status, reason }: { id: string; target_status: string; reason?: string }) =>
      api.post(`/api/v2/signals/${id}/transition`, { target_status, reason }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["signals"] }),
  });
}

export function useSignalArchive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post(`/api/v2/signals/${id}/archive`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["signals"] }),
  });
}

export function usePublishToStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post(`/api/v2/signals/${id}/publish-to-strategy`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}

export function useObservePaper() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post(`/api/v2/signals/${id}/observe-paper`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["signals"] }),
  });
}

/* ---------- Growth Candidate Actions ---------- */

export function useAdvanceCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post(`/api/growth/candidates/${id}/advance`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["growth"] }),
  });
}

export function useConfirmCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post(`/api/growth/candidates/${id}/confirm`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth"] });
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}

/* ---------- AI Research Actions ---------- */

export function useCreateResearchRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { symbol: string; market?: string; analysis_date: string }) =>
      api.post<{ id: number }>("/api/ai-research/v2/runs", {
        market: "crypto",
        timeframe: "1d",
        ...body,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-research"] }),
  });
}

export function useExecuteResearchRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) =>
      api.post(`/api/ai-research/v2/runs/${runId}/execute`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-research"] }),
  });
}

/* ---------- Strategy Workspace ---------- */

export function useStrategyWorkspace(strategyId: string | null) {
  return useQuery({
    queryKey: ["strategies", strategyId, "workspace"],
    queryFn: () => api.get<Record<string, unknown>>(`/api/v2/strategies/${strategyId}/workspace`),
    enabled: !!strategyId,
  });
}

export function useValidateDSL() {
  return useMutation({
    mutationFn: (dsl: Record<string, unknown>) =>
      api.post<{ valid: boolean; error_count: number; warning_count: number; errors: { code: string; path: string; message: string; severity: string }[]; warnings: { code: string; path: string; message: string; severity: string }[] }>(
        "/api/v2/strategies/validate-dsl", { dsl }
      ),
  });
}

/* ---------- Backtest Detail ---------- */

export function useBacktestDetail(backtestId: number | null) {
  return useQuery({
    queryKey: ["backtest", "detail", backtestId],
    queryFn: () => api.get<Record<string, unknown>>(`/api/v2/backtest/${backtestId}`),
    enabled: backtestId != null,
  });
}

/* ---------- Alert Rules ---------- */

export function useAlertRules() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["alert-rules"],
    queryFn: () => api.get<{ rules: Record<string, unknown>[] }>("/api/alert-rules"),
  });
}

export function useCreateAlertRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post("/api/alert-rules", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alert-rules"] }),
  });
}

export function useUpdateAlertRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & Record<string, unknown>) =>
      api.put(`/api/alert-rules/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alert-rules"] }),
  });
}

export function useDeleteAlertRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.del(`/api/alert-rules/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alert-rules"] }),
  });
}

export function useEvaluateAlertRules() {
  return useMutation({
    mutationFn: () => api.post("/api/alert-rules/evaluate"),
  });
}

/* ---------- Canvas AI Generation ---------- */

export interface CanvasAIOrchestration {
  mode: "agent_copilot" | "fast_direct";
  market: string;
  agents_used: { name: string; label: string; stage: string }[];
  skills_mounted: string[];
  evidence: { evidence_id: string; tool: string; agent: string; summary: string; latency_ms: number }[];
  risk_review: string[];
  capability_notes: string[];
  self_repaired?: boolean;
}

export interface CanvasAIResult {
  needs_clarification?: boolean;
  question?: string | null;
  suggested_name?: string | null;
  rationale?: string | null;
  provider?: string | null;
  model?: string | null;
  latency_ms?: number | null;
  dsl: Record<string, unknown> | null;
  valid: boolean;
  error_count: number;
  warning_count: number;
  errors: { code: string; path: string; message: string; severity: string }[];
  warnings: { code: string; path: string; message: string; severity: string }[];
  llm_error: string | null;
  orchestration?: CanvasAIOrchestration;
}

export function useCanvasAIGenerate() {
  return useMutation({
    mutationFn: (body: {
      prompt: string;
      symbol?: string;
      market?: string;
      previous_dsl?: Record<string, unknown>;
      history?: { role: "user" | "assistant"; content: string }[];
      use_agent_orchestration?: boolean;
    }) => api.post<CanvasAIResult>("/api/canvas/ai-generate", body),
  });
}

/* ---------- Strategy Version Create ---------- */

export function useCreateVersion(strategyId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { rule_dsl: Record<string, unknown>; created_by?: string }) =>
      api.post(`/api/v2/strategies/${strategyId}/versions`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
    },
  });
}

/* ---------- Strategy Version Status Transition ---------- */

export function useTransitionVersion(strategyId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ versionId, toStatus }: { versionId: string; toStatus: string }) =>
      api.patch(`/api/v2/strategies/${strategyId}/versions/${versionId}/status`, { to_status: toStatus }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
    },
  });
}

export function useDeleteStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (strategyId: string) => api.del<void>(`/api/v2/strategies/${strategyId}`),
    onSuccess: (_res, strategyId) => {
      qc.removeQueries({ queryKey: ["strategies", strategyId] });
      qc.setQueryData<Array<{ id: string }>>(["strategies", "list"], (old) =>
        Array.isArray(old) ? old.filter((s) => s.id !== strategyId) : old
      );
      qc.invalidateQueries({ queryKey: ["strategies", "list"] });
    },
  });
}

export function useArchiveStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: string | { strategyId: string; reason?: string }) => {
      const strategyId = typeof params === "string" ? params : params.strategyId;
      const reason = typeof params === "string" ? undefined : params.reason;
      return api.patch(`/api/v2/strategies/${strategyId}/archive`, reason ? { reason } : {});
    },
    onSuccess: (_res, params) => {
      const strategyId = typeof params === "string" ? params : params.strategyId;
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
    },
  });
}

export function useDuplicateStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ strategyId, name }: { strategyId: string; name?: string }) =>
      api.post<{ id: string; name: string }>(`/api/v2/strategies/${strategyId}/duplicate`, name ? { name } : {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}

export function useRenameStrategy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ strategyId, name, description }: { strategyId: string; name?: string; description?: string }) =>
      api.patch<{ id: string; name: string }>(`/api/v2/strategies/${strategyId}`, {
        ...(name !== undefined ? { name } : {}),
        ...(description !== undefined ? { description } : {}),
      }),
    onSuccess: (_res, { strategyId }) => {
      qc.invalidateQueries({ queryKey: ["strategies"] });
      qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
    },
  });
}

export interface RiskPolicyVersionSummary {
  id: string;
  risk_policy_id: string;
  policy_name: string;
  version_no: number;
  status: string;
}

export interface CapitalPoolSummaryItem {
  id: string;
  name: string;
  pool_type: string;
  currency: string;
  total_budget: number;
  max_position_pct_per_trade: number;
  max_total_exposure_pct: number;
  max_daily_loss_pct: number;
  max_drawdown_pct: number;
}

export function useRiskPolicyVersions() {
  return useQuery({
    queryKey: ["risk", "policy-versions"],
    queryFn: () => api.get<RiskPolicyVersionSummary[]>("/api/risk-policy-versions?status=active"),
    staleTime: 60_000,
  });
}

export function useCapitalPools() {
  return useQuery({
    queryKey: ["risk", "capital-pools"],
    queryFn: () => api.get<CapitalPoolSummaryItem[]>("/api/capital-pools"),
    staleTime: 60_000,
  });
}

export function useCreateStrategyBinding(strategyId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      strategy_version_id: string;
      risk_policy_version_id: string;
      capital_pool_id: string;
      mode: "backtest" | "dry_run" | "shadow" | "live_small";
    }) => api.post(`/api/v2/strategies/${strategyId}/bindings`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
      qc.invalidateQueries({ queryKey: ["readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
    },
  });
}

export function useDeleteStrategyBinding(strategyId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (bindingId: string) => api.del<void>(`/api/v2/strategies/${strategyId}/bindings/${bindingId}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategies", strategyId, "workspace"] });
      qc.invalidateQueries({ queryKey: ["readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
    },
  });
}

export function useControlStrategyRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ runId, action, reason }: { runId: string; action: "pause" | "resume" | "stop"; reason?: string }) =>
      api.post<{ command_id?: string; message?: string }>(`/api/v2/strategy-runs/${runId}/${action}`, {
        reason: reason ?? "user_requested",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategy-runs"] });
      qc.invalidateQueries({ queryKey: ["strategies"] });
    },
  });
}

/* ---------- Agent Platform ---------- */

export function useAgentRuntimes() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["agents", "runtimes"],
    queryFn: () =>
      api.get<{
        runtimes: Record<
          string,
          { available: boolean; reason: string | null; label?: string; tools_count?: number; skills_count?: number }
        >;
      }>("/api/agents/runtimes"),
    staleTime: 60_000,
  });
}

export function useAgentCatalog() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["agents", "catalog"],
    queryFn: () => api.get<AgentFrameworkCatalog>("/api/agents/catalog"),
    staleTime: 120_000,
  });
}

export function useSyncAgentPresets() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (resetName?: string) =>
      api.post<{ created: string[]; reset: string[]; archived?: string[]; total_presets: number }>(
        "/api/agents/sync-presets",
        resetName ? { reset_name: resetName } : { upgrade_stale: true }
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useUpsertResearchSkill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      description: string;
      markets: string[];
      tracks: string[];
      instructions: string;
      enabled: boolean;
    }) => api.post<ResearchSkillItem>("/api/agents/skills", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useDeleteResearchSkill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) =>
      api.del<{ deleted: boolean; reset_to_builtin: boolean }>(`/api/agents/skills/${encodeURIComponent(name)}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useExternalMcpServers() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["mcp", "servers"],
    queryFn: () => api.get<{ servers: ExternalMcpServerItem[] }>("/api/mcp/servers"),
    select: (d) => d.servers ?? [],
    staleTime: 30_000,
  });
}

export function useCreateExternalMcpServer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<ExternalMcpServerItem>("/api/mcp/servers", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mcp", "servers"] });
      qc.invalidateQueries({ queryKey: ["agents", "catalog"] });
    },
  });
}

export function useUpdateExternalMcpServer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number } & Record<string, unknown>) =>
      api.put<ExternalMcpServerItem>(`/api/mcp/servers/${id}`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mcp", "servers"] });
      qc.invalidateQueries({ queryKey: ["agents", "catalog"] });
    },
  });
}

export function useDeleteExternalMcpServer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del(`/api/mcp/servers/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mcp", "servers"] });
      qc.invalidateQueries({ queryKey: ["agents", "catalog"] });
    },
  });
}

export function useTestExternalMcpServer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      api.post<{
        ok: boolean;
        latency_ms?: number;
        tools_count: number;
        error?: string | null;
        server: ExternalMcpServerItem;
      }>(`/api/mcp/servers/${id}/test`, {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mcp", "servers"] });
      qc.invalidateQueries({ queryKey: ["agents", "catalog"] });
    },
  });
}

export function useToggleAgent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.patch<AgentProfile>(`/api/agents/${id}/toggle`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useAgentTasks() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["agents", "tasks"],
    queryFn: () => api.get<{ tasks: AgentTask[] }>("/api/agents/tasks"),
    select: (d) => d.tasks ?? [],
    staleTime: 10_000,
    refetchInterval: 10_000,
  });
}

export function useCreateAgent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<AgentProfile>("/api/agents", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useUpdateAgent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number } & Record<string, unknown>) =>
      api.put<AgentProfile>(`/api/agents/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useDeleteAgent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.del(`/api/agents/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useRunAgent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; symbol?: string; prompt?: string }) =>
      api.post<{ task_id: string }>(`/api/agents/${id}/run`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useCreateDailyReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (days: number) =>
      api.post("/api/growth/reports/daily-review", { days }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["growth"] }),
  });
}

// ── Manipulation Radar Extended Hooks ─────────────────────────────
export function useManipulationRadar() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["manipulation", "radar"],
    queryFn: () => api.get<ManipulationRadarOverview>("/api/v2/manipulation/radar"),
    staleTime: 10_000,
    refetchInterval: 12_000,
  });
}

export function useManipulationStrategyImpact(caseId: string | null) {
  return useQuery({
    queryKey: ["manipulation", "impact", caseId],
    queryFn: () => api.get<StrategyImpactResponse>(`/api/v2/manipulation/cases/${caseId}/strategy-impact`),
    enabled: !!caseId,
    staleTime: 60_000,
  });
}

export function useManipulationSimilar(caseId: string | null) {
  return useQuery({
    queryKey: ["manipulation", "similar", caseId],
    queryFn: () => api.get<{ case_id: string; similar: Record<string, unknown>[]; total: number }>(`/api/v2/manipulation/cases/${caseId}/similar`),
    enabled: !!caseId,
    staleTime: 60_000,
  });
}

export function useManipulationAlerts() {
  return useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["manipulation", "alerts"],
    queryFn: async () => unwrapList<ManipulationAlertItem>(await api.get("/api/v2/manipulation/alerts?limit=20")),
    staleTime: 10_000,
    refetchInterval: 12_000,
  });
}

export function useManipulationSignals(profile: "conservative" | "aggressive" = "conservative") {
  return useQuery({
    queryKey: ["manipulation", "signals", profile],
    queryFn: () => api.get<{ signals: ManipulationSignalItem[]; total: number; state?: string }>(`/api/v2/manipulation/signals?user_profile=${profile}`),
    staleTime: 12_000,
    refetchInterval: 15_000,
  });
}

// ── AI Research v2 + Factor Lab + RAG Hooks ───────────────────────
function updateCachedRuns(old: unknown, updater: (list: AIResearchRun[]) => AIResearchRun[]): unknown {
  if (Array.isArray(old)) return updater(old as AIResearchRun[]);
  if (old && typeof old === "object" && "items" in old && Array.isArray((old as { items: AIResearchRun[] }).items)) {
    return { ...(old as object), items: updater((old as { items: AIResearchRun[] }).items) };
  }
  return old;
}

export interface ResearchTargetCandidate {
  symbol: string;
  display_name: string;
  market: string;
  asset_subtype: string;
  exchange_or_chain: string;
  price_text: string;
  confidence: number;
  asset_meta: Record<string, unknown>;
}

export interface ResolveResearchTargetResponse {
  status: "exact" | "ambiguous" | "unresolved" | "non_ticker";
  detected_market: string;
  query_term: string;
  reason: string;
  resolved_symbol?: string | null;
  resolved_market?: string | null;
  resolved_subtype?: string | null;
  resolved_meta?: Record<string, unknown>;
  candidates: ResearchTargetCandidate[];
}

export interface ResearchModelProviderGroup {
  id: number;
  provider_name: string;
  instance_name: string | null;
  enabled: boolean;
  status: string;
  last_error: string | null;
  current_model: string;
  base_url: string;
  models: Array<{ id: string; name?: string; recommended?: boolean }>;
}

export function useResolveResearchTarget() {
  return useMutation({
    mutationFn: (body: {
      prompt: string;
      market_hint?: string;
      research_mode?: "target_trading" | "philosophy" | "industry_discovery" | "board_screening";
    }) => api.post<ResolveResearchTargetResponse>("/api/ai-research/v2/resolve-target", body),
  });
}

export function useResearchModels(enabled = true) {
  return useQuery({
    queryKey: ["ai-research", "models"],
    queryFn: () => api.get<{ providers: ResearchModelProviderGroup[] }>("/api/ai-research/v2/models"),
    enabled,
    staleTime: 5 * 60_000,
    retry: 1,
  });
}

export function useSetResearchDefaultModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { provider_id?: number; provider_name?: string; model: string }) =>
      api.post<{ updated: boolean; provider_id: number; provider_name: string; model: string }>(
        "/api/ai-research/v2/default-model",
        body
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ai-research", "models"] });
      qc.invalidateQueries({ queryKey: ["admin", "providers"] });
    },
  });
}

export function useCancelResearchRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) =>
      api.post<{ cancelled: boolean; run_id: number; status: string }>(
        `/api/ai-research/v2/runs/${runId}/cancel`
      ),
    onSuccess: (_res, runId) => {
      qc.setQueryData(["ai-research", "runs"], (old: unknown) =>
        updateCachedRuns(old, (list) =>
          list.map((r) =>
            r.id === runId
              ? { ...r, status: "cancelled", error_message: "已由用户手动终止" }
              : r
          )
        )
      );
      qc.invalidateQueries({ queryKey: ["ai-research"] });
      qc.invalidateQueries({ queryKey: ["ai"] });
    },
  });
}

export function useCreateResearchRunV2() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      symbol: string;
      market?: string;
      timeframe?: string;
      analysis_date: string;
      selected_analysts?: string[];
      llm_provider?: string;
      llm_model?: string;
      max_debate_rounds?: number;
      max_risk_rounds?: number;
      user_prompt?: string;
      research_mode?: "target_trading" | "philosophy" | "industry_discovery" | "board_screening";
      research_horizon?: "short" | "medium" | "long";
      investment_philosophy?: string;
      asset_subtype?: string;
      asset_meta?: Record<string, unknown>;
    }) => api.post<AIResearchRun>("/api/ai-research/v2/runs", body),
    onSuccess: (newRun) => {
      qc.setQueryData(["ai-research", "runs"], (old: unknown) =>
        updateCachedRuns(old, (list) => [newRun, ...list.filter((r) => r.id !== newRun.id)])
      );
      qc.invalidateQueries({ queryKey: ["ai-research"] });
      qc.invalidateQueries({ queryKey: ["ai"] });
    },
  });
}

export function useExecuteResearchRunV2() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) =>
      api.post<ResearchReportResponse | { accepted: true; run_id: number; status: string }>(
        `/api/ai-research/v2/runs/${runId}/execute?async_mode=true`
      ),
    onSuccess: (respData, runId) => {
      const isAccepted =
        respData && typeof respData === "object" && "accepted" in respData && respData.accepted === true;
      if (isAccepted) {
        qc.setQueryData(["ai-research", "runs"], (old: unknown) =>
          updateCachedRuns(old, (list) =>
            list.map((r) => (r.id === runId ? { ...r, status: "running" } : r))
          )
        );
        qc.invalidateQueries({ queryKey: ["ai-research", "runs"] });
        return;
      }
      const reportData = respData as ResearchReportResponse;
      qc.setQueryData(["ai", "report", runId], reportData);
      qc.setQueryData(["ai-research", "runs"], (old: unknown) =>
        updateCachedRuns(old, (list) =>
          list.map((r) =>
            r.id === runId
              ? {
                  ...r,
                  status: "completed",
                  rating: reportData.rating,
                  confidence: reportData.confidence,
                  final_decision: reportData.summary,
                }
              : r
          )
        )
      );
      qc.invalidateQueries({ queryKey: ["ai-research"] });
      qc.invalidateQueries({ queryKey: ["ai"] });
      qc.invalidateQueries({ queryKey: ["ai", "report", runId] });
      qc.invalidateQueries({ queryKey: ["ai", "candidates", runId] });
    },
    onError: (_err, runId) => {
      qc.invalidateQueries({ queryKey: ["ai-research"] });
      qc.invalidateQueries({ queryKey: ["ai"] });
      qc.invalidateQueries({ queryKey: ["ai", "report", runId] });
    },
  });
}

export function useDeleteResearchRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) =>
      api.del<{ deleted: boolean; run_id: number }>(`/api/ai-research/v2/runs/${runId}`),
    onSuccess: (_res, runId) => {
      qc.setQueryData(["ai-research", "runs"], (old: unknown) =>
        updateCachedRuns(old, (list) => list.filter((r) => r.id !== runId))
      );
      qc.removeQueries({ queryKey: ["ai", "report", runId] });
      qc.removeQueries({ queryKey: ["ai", "candidates", runId] });
      qc.invalidateQueries({ queryKey: ["ai-research"] });
      qc.invalidateQueries({ queryKey: ["ai"] });
    },
  });
}

export function useSaveResearchToRag() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) =>
      api.post<{ saved: boolean; run_id: number; doc_id: number; filename: string; chunks_created: number }>(
        `/api/ai-research/v2/runs/${runId}/save-to-rag`
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["rag", "knowledge"] });
    },
  });
}

export function useResearchReport(runId: number | null, enabled = true) {
  return useQuery({
    queryKey: ["ai", "report", runId],
    queryFn: () => api.get<ResearchReportResponse>(`/api/ai-research/v2/runs/${runId}/report`),
    enabled: enabled && runId != null,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

export function useResearchCandidates(runId: number | null, enabled = true) {
  return useQuery({
    queryKey: ["ai", "candidates", runId],
    queryFn: async () => unwrapList<SignalCandidateResponse>(await api.get(`/api/ai-research/v2/runs/${runId}/candidates`)),
    enabled: enabled && runId != null,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

export function usePublishResearchSignal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: number) => api.post(`/api/ai-research/v2/runs/${runId}/publish-signal`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["ai"] });
    },
  });
}

export function useGenerateStrategyDraft() {
  return useMutation({
    mutationFn: ({ candidateId, nameHint }: { candidateId: string; nameHint?: string }) =>
      api.post<StrategyDraftResponse>(`/api/ai-research/v2/candidates/${candidateId}/generate-draft`, nameHint ? { name_hint: nameHint } : {}),
  });
}

export function useConfirmStrategyDraft() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (draftId: string) =>
      api.post<{ strategy_id: string; version_id: string }>(`/api/ai-research/v2/drafts/${draftId}/confirm`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategies"] }),
  });
}

export function useFactorList() {
  return useQuery({
    queryKey: ["factors", "list"],
    queryFn: async () => {
      const res = await api.get<{ factors?: FactorMeta[]; total?: number }>("/api/factors/list");
      return Array.isArray(res?.factors) ? res.factors : [];
    },
    staleTime: 60_000,
  });
}

export function useRunFactorResearch() {
  return useMutation({
    mutationFn: (body: { universe: string[]; factor_name: string; period?: string; forward_days?: number; market?: string }) =>
      api.post<Record<string, unknown>>("/api/factors/research", body),
  });
}

export function useQlibStatus() {
  return useQuery({
    queryKey: ["factors", "qlib", "status"],
    queryFn: () => api.get<QlibStatusResponse>("/api/factors/qlib/status"),
    staleTime: 60_000,
  });
}

export function useRunQlibAlpha158Rank() {
  return useMutation({
    mutationFn: (body: {
      universe: string[];
      market?: string;
      period?: string;
      forward_days?: number;
      train_ratio?: number;
    }) => api.post<QlibAlpha158RankResponse>("/api/factors/qlib/alpha158-rank", body),
  });
}

export function useUploadRagDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      const token = getAuthToken();
      const headers: Record<string, string> = {};
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await fetch(apiUrl("/api/rag/upload"), {
        method: "POST",
        headers,
        body: form,
      });
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(text || `上传失败 (${res.status})`);
      }
      return (await res.json()) as Record<string, unknown>;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rag", "knowledge"] }),
  });
}

export function useCreateRagNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { title: string; content: string; category?: string }) =>
      api.post<Record<string, unknown>>("/api/rag/notes", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rag", "knowledge"] }),
  });
}

export function useDeleteRagDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (docId: number | string) =>
      api.del<Record<string, unknown>>(`/api/rag/knowledge/${docId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rag", "knowledge"] }),
  });
}

export function useSyncRagReflections() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (limit: number = 15) =>
      api.post<{ synced: number; doc_id?: number | null; filename?: string | null; message?: string }>(
        "/api/rag/sync-reflections",
        { limit }
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rag", "knowledge"] }),
  });
}

export function useUpdateRagDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      docId,
      title,
      content,
      folder,
    }: {
      docId: number | string;
      title?: string;
      content: string;
      folder?: string;
    }) =>
      api.put<{ updated: boolean; id: number; filename: string; folder: string; chunk_count: number }>(
        `/api/rag/knowledge/${docId}`,
        { title, content, folder }
      ),
    onSuccess: (_res, vars) => {
      qc.invalidateQueries({ queryKey: ["rag", "knowledge"] });
      qc.invalidateQueries({ queryKey: ["rag", "doc", vars.docId] });
      qc.invalidateQueries({ queryKey: ["rag", "graph"] });
    },
  });
}

export interface RagDocumentDetail {
  id: number;
  filename: string;
  folder?: string;
  content_type?: string | null;
  chunk_count: number;
  created_at?: string | null;
  full_text: string;
  markdown_content?: string;
  html_content?: string;
  is_research_report?: boolean;
  source_run_id?: number | null;
  formats?: string[];
  outline?: Array<{ level: number; text: string }>;
  wikilinks?: Array<{ target: string; doc_id: number | null; filename: string | null }>;
  backlinks?: Array<{
    id: number;
    filename: string;
    folder?: string;
    link_text: string;
    excerpt: string;
  }>;
  symbols: string[];
  top_keywords: string[];
  related_documents: Array<{
    id: number;
    filename: string;
    shared_symbols: string[];
    shared_keywords: string[];
    score: number;
  }>;
  chunks: Array<{
    id: number;
    chunk_index: number;
    content: string;
    keywords: string[];
  }>;
}

export interface RagGraphResponse {
  nodes: Array<{
    id: string;
    type: "document" | "symbol" | "concept";
    doc_id?: number;
    folder?: string;
    filename?: string;
    label: string;
    meta?: string;
    symbols?: string[];
    keywords?: string[];
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    relation: string;
  }>;
  stats: { documents: number; symbols: number; concepts: number };
}

export function useRagKnowledge() {
  return useQuery({
    queryKey: ["rag", "knowledge"],
    queryFn: async () => unwrapList<RagDocument>(await api.get("/api/rag/knowledge")),
  });
}

export function useRagDocumentDetail(docId: number | string | null, theme: "dark" | "light" = "dark") {
  return useQuery({
    queryKey: ["rag", "doc", docId, theme],
    enabled: docId !== null && docId !== "",
    queryFn: () => api.get<RagDocumentDetail>(`/api/rag/knowledge/${docId}?theme=${theme}`),
    staleTime: 60_000,
  });
}

export function useRagGraph() {
  return useQuery({
    queryKey: ["rag", "graph"],
    queryFn: () => api.get<RagGraphResponse>("/api/rag/graph"),
    staleTime: 30_000,
  });
}

export function useRagSearch() {
  return useMutation({
    mutationFn: (body: { query: string; top_k?: number }) =>
      api.post<{ results?: Array<Record<string, unknown>>; total?: number }>("/api/rag/search", body),
  });
}

export function useRagGenerate() {
  return useMutation({
    mutationFn: (body: { prompt: string; risk_level?: string; market?: string }) =>
      api.post<Record<string, unknown>>("/api/rag/generate", body),
  });
}

// ── Execution, Risk, Structure, Growth, Signals & Agents Extended ─
export function useCancelOrder() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (orderId: string) => api.post<{ status?: string }>(`/api/execution/orders/${encodeURIComponent(orderId)}/cancel`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function useClosePosition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (positionId: string) => api.post<{ status?: string }>(`/api/execution/positions/${encodeURIComponent(positionId)}/close`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function useCancelAllOrders() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<{ status?: string; affected_count?: number }>("/api/execution/orders/cancel-all"),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function useForceCloseAllPositions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<{ status?: string; affected_count?: number }>("/api/execution/positions/force-close-all"),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["execution"] });
      void qc.invalidateQueries({ queryKey: ["brokers"] });
    },
  });
}

export function useTradeTrace(tradeId: string | null) {
  return useQuery({
    queryKey: ["execution", "trace", tradeId],
    queryFn: () => api.get<Record<string, unknown>>(`/api/execution/trades/${tradeId}/trace`),
    enabled: !!tradeId,
  });
}

export function useRetryReconciliation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post("/api/reconciliation/retry"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reconciliation"] }),
  });
}

export function useRefreshExchangeState() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post("/api/reconciliation/refresh-exchange-state"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reconciliation"] }),
  });
}

export function useBlockNewEntries() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post("/api/risk/block-new-entries"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["risk"] });
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "global-status"] });
    },
  });
}

export function useUnblockNewEntries() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post("/api/risk/unblock"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["risk"] });
      qc.invalidateQueries({ queryKey: ["overview", "live-readiness"] });
      qc.invalidateQueries({ queryKey: ["overview", "global-status"] });
    },
  });
}

export function useResolveCircuitBreaker() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (eventId: string) => api.post(`/api/risk/circuit-breakers/${eventId}/resolve`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["risk"] }),
  });
}

export function useStopAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ positionId, action }: { positionId: string; action: "refresh" | "force-lock" | "release-lock" }) =>
      api.post(`/api/risk/stop-protection/${positionId}/${action}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["risk"] }),
  });
}

export function useVolatilityLocks() {
  return useQuery({
    queryKey: ["risk", "volatility-locks"],
    queryFn: async (): Promise<VolatilityLocksResponse> => {
      const res = await api.get<Record<string, unknown>>("/api/risk/volatility-locks");
      return {
        state: typeof res?.state === "string" ? res.state : "unknown",
        reason_codes: Array.isArray(res?.reason_codes) ? res.reason_codes.map(String) : [],
        locks: Array.isArray(res?.locks)
          ? (res.locks as Record<string, unknown>[])
          : unwrapList<Record<string, unknown>>(res),
      };
    },
  });
}

export function useExchangeStops() {
  return useQuery({
    queryKey: ["risk", "exchange-stops"],
    queryFn: async (): Promise<ExchangeStopsResponse> => {
      const res = await api.get<Record<string, unknown>>("/api/risk/exchange-protective-stops");
      return {
        state: typeof res?.state === "string" ? res.state : "unknown",
        reason_codes: Array.isArray(res?.reason_codes) ? res.reason_codes.map(String) : [],
        stops: Array.isArray(res?.stops)
          ? (res.stops as Record<string, unknown>[])
          : unwrapList<Record<string, unknown>>(res),
      };
    },
  });
}

export interface StateLeaseItem {
  id: string;
  resource_key: string;
  owner: string;
  purpose: string;
  acquired_at?: string | null;
  expires_at?: string | null;
}

export function useStateLeases() {
  return useQuery({
    queryKey: ["reconciliation", "state-leases"],
    queryFn: async () => {
      const res = await api.get<{ leases?: StateLeaseItem[] } | StateLeaseItem[]>("/api/state-leases");
      if (Array.isArray(res)) return res;
      return Array.isArray(res?.leases) ? res.leases : [];
    },
    refetchInterval: 15_000,
  });
}

export function useReleaseStateLease() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (leaseId: string) => api.post(`/api/state-leases/${leaseId}/release`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["reconciliation"] });
    },
  });
}

export interface SystemServiceStatus {
  name: string;
  status: string;
  latency_ms?: number | null;
  detail?: string | null;
  url?: string | null;
}

export function useSystemServices() {
  return useQuery({
    queryKey: ["system", "services"],
    queryFn: async () => {
      type ServiceEntry = SystemServiceStatus & { tier?: "core" | "optional" };
      const res = await api.get<
        { services?: ServiceEntry[] | Record<string, Omit<ServiceEntry, "name"> & { name?: string }> } | ServiceEntry[]
      >("/api/system/services");
      if (Array.isArray(res)) return res;
      if (Array.isArray(res?.services)) return res.services;
      if (res?.services && typeof res.services === "object") {
        return Object.entries(res.services).map(([name, info]) => ({
          name: info?.name || name,
          status: info?.status || "unknown",
          tier: info?.tier,
          latency_ms: info?.latency_ms ?? null,
          detail: info?.detail ?? null,
          url: info?.url ?? null,
        }));
      }
      return [];
    },
    refetchInterval: 15_000,
  });
}

export function useRejectUpgradeRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (params: { strategyId: string; requestId: string; reason?: string }) =>
      api.post(
        `/api/v2/strategies/${params.strategyId}/upgrade-requests/${params.requestId}/reject`,
        { reason: params.reason ?? "rejected_by_owner" },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["growth", "upgrade-requests"] });
      qc.invalidateQueries({ queryKey: ["growth", "shadow-strategies"] });
    },
  });
}

export function useDeleteScannerProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (profileId: string) => api.del(`/api/v2/scanner/profiles/${profileId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scanner", "profiles"] }),
  });
}

export function useShadowWindows(symbol = "BTC/USDT") {
  return useQuery({
    queryKey: ["structure", "shadow-windows", symbol],
    queryFn: async () => {
      const res = await api.get<{ windows?: ShadowWindowRow[]; tracked?: boolean }>(
        `/api/structure/shadow-windows?symbol=${encodeURIComponent(symbol)}`,
      );
      return {
        windows: Array.isArray(res?.windows) ? res.windows : [],
        tracked: res?.tracked === true,
      };
    },
    enabled: Boolean(symbol),
  });
}

export function useSentimentNews() {
  return useQuery({
    queryKey: ["sentiment", "news"],
    queryFn: async () => unwrapList<Record<string, unknown>>(await api.get("/api/sentiment/news")),
  });
}

export function useSentimentSocial() {
  return useQuery({
    queryKey: ["sentiment", "social"],
    queryFn: async () => unwrapList<Record<string, unknown>>(await api.get("/api/sentiment/social")),
  });
}

export function useAnalyzeSentiment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { symbol?: string; text?: string }) => api.post("/api/sentiment/analyze", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sentiment"] }),
  });
}

export function useSignalValidity() {
  return useQuery({
    queryKey: ["growth", "signal-validity"],
    queryFn: () => api.get<Record<string, unknown>>("/api/growth/signal-validity"),
  });
}

export function useShapFeatures() {
  return useQuery({
    queryKey: ["growth", "shap-features"],
    queryFn: () => api.get<Record<string, unknown>>("/api/growth/shap-features"),
  });
}

export function useGenerateCandidateFromReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reportId: string) => api.post(`/api/growth/candidates/generate/${reportId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["growth"] }),
  });
}

export function useRegimeMatrix() {
  return useQuery({
    queryKey: ["growth", "regime-matrix"],
    queryFn: () => api.get<Record<string, unknown>>("/api/growth/regime-matrix"),
  });
}

export function useSaveFailureClusters() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post("/api/growth/failure-clusters/save", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["growth"] }),
  });
}

export function useConflictCheck() {
  return useMutation({
    mutationFn: ({ symbol, direction = "long" }: { symbol: string; direction?: string }) =>
      api.post("/api/v2/signals/conflict-check", { symbol, direction }),
  });
}

export function useCancelAgentTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (taskId: string) => api.post(`/api/agents/tasks/${taskId}/cancel`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}

export function useSyncDryRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (dryrunId: number) => api.post(`/api/v2/dryrun/${dryrunId}/sync`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-runs"] }),
  });
}

export function useStopDryRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (dryrunId: number) => api.post(`/api/v2/dryrun/${dryrunId}/stop`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-runs"] }),
  });
}

/* ==================== Whole-Market Scanner & Universe ==================== */

export function useScannerPresets() {
  return useQuery({
    queryKey: ["scanner", "presets"],
    queryFn: () =>
      api.get<{ presets: import("./types").ScannerPreset[]; markets: Array<Record<string, unknown>> }>(
        "/api/v2/scanner/presets",
      ),
  });
}

export function useScannerSectors(marketId?: string) {
  const qs = marketId && marketId !== "all" ? `?market_id=${encodeURIComponent(marketId)}` : "";
  return useQuery({
    queryKey: ["scanner", "sectors", marketId ?? "all"],
    queryFn: () =>
      api.get<{ market_id: string; sectors: import("./types").SectorCatalogItem[] }>(
        `/api/v2/scanner/sectors${qs}`,
      ),
  });
}

export function useScannerHits(presetId?: string, limit = 30, marketId?: string, sectorId?: string) {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (presetId) qs.set("preset_id", presetId);
  if (marketId && marketId !== "all") qs.set("market_id", marketId);
  if (sectorId && sectorId !== "all") qs.set("sector_id", sectorId);
  return useQuery({
    queryKey: ["scanner", "hits", presetId ?? "all", marketId ?? "all", sectorId ?? "all", limit],
    queryFn: () => api.get<{ items: import("./types").ScannerHitItem[] }>(`/api/v2/scanner/hits?${qs.toString()}`),
    refetchInterval: 10_000,
  });
}

export function useRunMarketScan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      preset_id?: string;
      market_id?: string;
      sector_id?: string;
      exchange?: string;
      quote_asset?: string;
      min_24h_volume?: number;
      top_k?: number;
      cooldown_minutes?: number;
      auto_signal?: boolean;
      auto_paper?: boolean;
      force_refresh?: boolean;
      allow_offline_benchmark?: boolean;
    }) => api.post<import("./types").MarketScanResponse>("/api/v2/scanner/scan", body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["scanner"] });
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      qc.invalidateQueries({ queryKey: ["signals", "source-stats"] });
    },
  });
}

export function usePromoteScannerHit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ hitId, openPaper }: { hitId: string; openPaper: boolean }) =>
      api.post<{ hit_id: string; signal_id: string; paper_position_id: string | null; symbol: string }>(
        `/api/v2/scanner/hits/${hitId}/promote`,
        { open_paper: openPaper },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["scanner"] });
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      qc.invalidateQueries({ queryKey: ["signals", "source-stats"] });
    },
  });
}

export function useScannerProfiles() {
  return useQuery({
    queryKey: ["scanner", "profiles"],
    queryFn: () => api.get<{ items: import("./types").ScannerProfileItem[] }>("/api/v2/scanner/profiles"),
    refetchInterval: 30_000,
  });
}

export function useCreateScannerProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api.post<{ id: string; name: string }>("/api/v2/scanner/profiles", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scanner", "profiles"] }),
  });
}

export function useBootstrapScannerProfiles() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ autoPaper = true, runNow = true }: { autoPaper?: boolean; runNow?: boolean } = {}) =>
      api.post<{ profiles: Array<{ id: string; name: string; market_id: string }>; scans_executed: number }>(
        `/api/v2/scanner/profiles/bootstrap?auto_paper=${autoPaper}&run_now=${runNow}`,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["scanner"] });
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      qc.invalidateQueries({ queryKey: ["signals", "source-stats"] });
    },
  });
}

export function useRefreshPaperPositions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api.post<{ open: number; pending?: number; filled?: number; updated: number; closed: number }>(
        "/api/v2/signals/paper-positions/refresh"
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      qc.invalidateQueries({ queryKey: ["signals", "source-stats"] });
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["brokers", "paper-account"] });
    },
  });
}

export function useAutoDiscoverSignals() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body?: { market?: string; open_paper?: boolean; max_signals?: number }) =>
      api.post<{ created_count: number; paper_opened: number; signals: Array<{ symbol: string; direction: string }> }>(
        "/api/v2/signals/auto-discover",
        body ?? { market: "all", open_paper: true, max_signals: 5 }
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
      qc.invalidateQueries({ queryKey: ["signals", "source-stats"] });
      qc.invalidateQueries({ queryKey: ["signals"] });
    },
  });
}

export function useRunUniverseBacktest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      strategy_id?: number;
      strategy_version_id?: string;
      dsl?: Record<string, unknown>;
      mode: "dynamic_screener" | "scanner_replay";
      market_id?: string;
      sector_id?: string;
      exchange?: string;
      quote_asset?: string;
      rank_by: string;
      top_k: number;
      rebalance_interval: string;
      timeframe?: string;
      min_24h_volume?: number;
      initial_capital?: number;
      stake_amount?: number;
      max_open_trades?: number;
      symbols?: string[];
      allow_offline_benchmark?: boolean;
      persist?: boolean;
    }) => api.post<import("./types").UniverseBacktestResponse>("/api/v2/scanner/universe-backtest", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["backtest"] }),
  });
}

/* ── StrategyGroup & Optional Meta-Router Hooks ────────────────────────── */

export function useStrategyGroups() {
  return useQuery({
    queryKey: ["strategy-groups"],
    queryFn: () => api.get<import("./types").StrategyGroup[]>("/api/v2/strategy-groups"),
  });
}

export function useCreateStrategyGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      name: string;
      description?: string;
      allocation_mode: import("./types").StrategyGroupAllocationMode;
      benchmark_symbol?: string | null;
      max_gross_exposure?: number;
      max_symbol_weight?: number;
      min_rebalance_delta?: number;
      router_config?: import("./types").StrategyGroupRouterConfig;
    }) => api.post<import("./types").StrategyGroup>("/api/v2/strategy-groups", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useUpdateStrategyGroup(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api.patch<import("./types").StrategyGroup>(`/api/v2/strategy-groups/${groupId}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useDeleteStrategyGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (groupId: string) => api.del<void>(`/api/v2/strategy-groups/${groupId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useAddStrategyGroupMember(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      strategy_id: string;
      role_key: import("./types").StrategyGroupRoleKey;
      enabled?: boolean;
      base_weight?: number;
      max_weight_cap?: number;
    }) => api.post<import("./types").StrategyGroupMember>(`/api/v2/strategy-groups/${groupId}/members`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useUpdateStrategyGroupMember(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ memberId, body }: { memberId: string; body: Record<string, unknown> }) =>
      api.patch<import("./types").StrategyGroupMember>(`/api/v2/strategy-groups/${groupId}/members/${memberId}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useDeleteStrategyGroupMember(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (memberId: string) =>
      api.del<void>(`/api/v2/strategy-groups/${groupId}/members/${memberId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useRebalancePreview(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      allocation_mode?: import("./types").StrategyGroupAllocationMode;
      macro_regime?: import("./types").StrategyGroupRegime;
      current_weights?: Record<string, number>;
      slot_scale?: number;
      persist?: boolean;
    }) => api.post<import("./types").RebalancePreviewResponse>(`/api/v2/strategy-groups/${groupId}/rebalance-preview`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useCompareStrategyGroup(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      macro_regime?: import("./types").StrategyGroupRegime;
      current_weights?: Record<string, number>;
      slot_scale?: number;
      persist?: boolean;
    }) => api.post<import("./types").CompareModesResponse>(`/api/v2/strategy-groups/${groupId}/compare`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-groups"] }),
  });
}

export function useStrategyGroupRuns(groupId: string | null) {
  return useQuery({
    queryKey: ["strategy-groups", groupId, "runs"],
    queryFn: () => api.get<import("./types").StrategyGroupRunSummary[]>(`/api/v2/strategy-groups/${groupId}/runs?limit=10`),
    enabled: Boolean(groupId),
  });
}

export function useDispatchStrategyGroupRebalance(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      mode: "paper" | "live";
      allocation_mode?: import("./types").StrategyGroupAllocationMode;
      macro_regime?: import("./types").StrategyGroupRegime;
      slot_scale?: number;
    }) => api.post<import("./types").StrategyGroupDispatchResponse>(`/api/v2/strategy-groups/${groupId}/rebalance-runs`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategy-groups"] });
      qc.invalidateQueries({ queryKey: ["strategy-groups", groupId, "runs"] });
    },
  });
}

export function useCompareStrategyGroupEquity(groupId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      bars?: number;
      fee_per_side?: number;
      allow_offline_benchmark?: boolean;
      persist?: boolean;
    }) => api.post<import("./types").EquityCompareResponse>(`/api/v2/strategy-groups/${groupId}/equity-compare`, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategy-groups", groupId, "runs"] });
    },
  });
}
