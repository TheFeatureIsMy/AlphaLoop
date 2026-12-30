import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { CopilotEngine, CopilotPermissionMode } from "@/lib/appMode";

export interface CopilotDiffRow {
  field: string;
  before: string;
  after: string;
}

export interface CopilotPendingAction {
  action_id: string;
  action_type: string;
  title: string;
  tier: "L1" | "L2" | "L3";
  summary: string;
  params: Record<string, unknown>;
  diff: CopilotDiffRow[];
  manual_route: string;
  status: string;
  created_at: string;
}

export interface CopilotExecutedAction {
  action_type: string;
  title: string;
  tier: "L1" | "L2" | "L3";
  manual_route: string;
  diff: CopilotDiffRow[];
  result: {
    ok: boolean;
    card_type?: string;
    message?: string;
    data?: Record<string, unknown>;
  };
}

export interface CopilotThinkingTrace {
  summary: string;
  steps: string[];
  duration_ms: number;
  skills_loaded: string[];
}

export interface CopilotToolChainItem {
  tool: string;
  tier: "L1" | "L2" | "L3";
  status: "done" | "pending_approval" | "error";
  duration_ms: number;
  summary: string;
}

export interface CopilotEngineAvailability {
  available: boolean;
  installed?: boolean;
  authenticated?: boolean;
  persisted_in_db?: boolean;
  reason: string | null;
}

export interface AntigravityAuthStatus {
  installed: boolean;
  authenticated: boolean;
  available: boolean;
  persisted_in_db: boolean;
  last_synced_at: string | null;
  reason: string | null;
  active_session: {
    session_id: string;
    auth_url: string;
    expires_in: number;
  } | null;
  isolation_mode: string;
}

export interface CopilotOpsSkillMeta {
  name: string;
  description: string;
  path?: string;
}

export interface CopilotChatResponse {
  reply: string;
  permission_mode: CopilotPermissionMode;
  engine_requested?: CopilotEngine;
  engine_used?: string;
  engine_fallback_reason?: string | null;
  skills_used?: string[];
  thinking?: CopilotThinkingTrace;
  tool_chain?: CopilotToolChainItem[];
  actions_executed: CopilotExecutedAction[];
  pending_actions: CopilotPendingAction[];
  invalidated_queries: string[];
}

export interface CopilotStateResponse {
  deployments_summary: {
    total: number;
    active: number;
    paused: number;
    items: Array<{
      id: number;
      name: string;
      symbols: string[];
      timeframe: string;
      broker_provider: string;
      execution_mode: string;
      status: string;
      capital_budget: number;
      risk_per_trade_pct: number;
      max_open_positions: number;
      stop_loss_pct: number;
      take_profit_pct: number;
      realized_pnl: number;
      total_orders: number;
    }>;
  };
  paper_account: {
    equity: number;
    total_pnl: number;
    realized_pnl: number;
    unrealized_pnl: number;
    open_count: number;
    pending_count: number;
    win_rate_pct: number | null;
  };
  risk_summary: {
    daily_loss_limit: number;
    weekly_loss_limit: number;
    max_drawdown: number;
    consecutive_losses_limit: number;
    kill_switch_active: boolean;
    active_locks: string[];
    new_entries_blocked: boolean;
  };
  pending_actions: CopilotPendingAction[];
  live_small_enabled: boolean;
  engines?: Record<string, CopilotEngineAvailability>;
  antigravity_auth?: AntigravityAuthStatus;
  mcp_tools_count?: number;
  ops_skills?: CopilotOpsSkillMeta[];
}

function invalidateCopilotCaches(qc: ReturnType<typeof useQueryClient>, keys?: string[]) {
  void qc.invalidateQueries({ queryKey: ["copilot", "state"] });
  const set = new Set(keys ?? ["execution", "strategies", "risk", "overview"]);
  if (set.has("execution")) {
    void qc.invalidateQueries({ queryKey: ["execution"] });
    void qc.invalidateQueries({ queryKey: ["brokers"] });
    void qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
    void qc.invalidateQueries({ queryKey: ["journal"] });
  }
  if (set.has("strategies")) {
    void qc.invalidateQueries({ queryKey: ["strategies"] });
    void qc.invalidateQueries({ queryKey: ["strategy-workspace"] });
  }
  if (set.has("risk")) {
    void qc.invalidateQueries({ queryKey: ["risk"] });
  }
  if (set.has("overview")) {
    void qc.invalidateQueries({ queryKey: ["overview"] });
    void qc.invalidateQueries({ queryKey: ["dashboard"] });
  }
}

export function useCopilotState() {
  return useQuery({
    queryKey: ["copilot", "state"],
    queryFn: () => api.get<CopilotStateResponse>("/api/copilot/state"),
    refetchInterval: 15_000,
  });
}

export function useCopilotChat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      message: string;
      permission_mode: CopilotPermissionMode;
      account_mode: "paper" | "broker_demo" | "live";
      engine?: CopilotEngine;
      active_route?: string;
      history?: Array<{ role: "user" | "assistant"; content: string }>;
    }) => api.post<CopilotChatResponse>("/api/copilot/chat", body),
    onSuccess: (res) => {
      invalidateCopilotCaches(qc, res.invalidated_queries);
    },
  });
}

export function useConfirmCopilotAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (actionId: string) =>
      api.post<{
        action_id: string;
        status: string;
        title: string;
        action_type: string;
        manual_route: string;
        result: { ok: boolean; message?: string; data?: Record<string, unknown> };
        invalidated_queries: string[];
      }>(`/api/copilot/actions/${encodeURIComponent(actionId)}/confirm`),
    onSuccess: (res) => {
      invalidateCopilotCaches(qc, res.invalidated_queries);
    },
  });
}

export function useRejectCopilotAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (actionId: string) =>
      api.post<{ action_id: string; status: string }>(
        `/api/copilot/actions/${encodeURIComponent(actionId)}/reject`
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["copilot", "state"] });
    },
  });
}

export function useAntigravityAuthStatus() {
  return useQuery({
    queryKey: ["copilot", "antigravity-auth"],
    queryFn: () => api.get<AntigravityAuthStatus>("/api/copilot/cli/antigravity/status"),
    refetchInterval: 30_000,
  });
}

export function useStartAntigravityLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api.post<{
        session_id: string;
        auth_url: string;
        expires_in: number;
        instructions: string;
      }>("/api/copilot/cli/antigravity/login/start"),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["copilot", "antigravity-auth"] });
    },
  });
}

export function useSubmitAntigravityCode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { session_id: string; code: string }) =>
      api.post<{
        ok: boolean;
        authenticated: boolean;
        persisted_in_db: boolean;
        warning: string | null;
      }>("/api/copilot/cli/antigravity/login/submit", body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["copilot", "antigravity-auth"] });
      void qc.invalidateQueries({ queryKey: ["copilot", "state"] });
    },
  });
}

export function useCancelAntigravityLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (sessionId?: string) =>
      api.post<{ cancelled: boolean }>("/api/copilot/cli/antigravity/login/cancel", {
        session_id: sessionId ?? null,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["copilot", "antigravity-auth"] });
    },
  });
}

export function useLogoutAntigravity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api.post<{ ok: boolean; authenticated: boolean; persisted_in_db: boolean }>(
        "/api/copilot/cli/antigravity/logout"
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["copilot", "antigravity-auth"] });
      void qc.invalidateQueries({ queryKey: ["copilot", "state"] });
    },
  });
}
