import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertOctagon,
  BarChart3,
  Bug,
  CheckCircle2,
  Copy,
  Lightbulb,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Users,
} from "lucide-react";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { api } from "@/lib/api";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

interface PlatformUserRow {
  user_id: number;
  username: string;
  email: string;
  is_active: boolean;
  is_superuser: boolean;
  tenant_id: number | null;
  tenant_name: string;
  role: string;
  plan: string;
  created_at: string | null;
  last_seen_at: string | null;
  online: boolean;
  active_sessions: number;
  last_ip: string;
  last_device: string;
  provider_counts: { llm: number; cex: number; notification: number; total: number };
  requests_window: number;
  errors_window: number;
  top_features: Array<{ key: string; label: string; count: number }>;
}

interface FeatureUsageRow {
  feature_key: string;
  label: string;
  events: number;
  unique_users: number;
  errors: number;
  avg_latency_ms: number | null;
}

interface PlatformErrorRow {
  id: number;
  created_at: string;
  event_kind: "api_error" | "frontend_error" | string;
  user_id: number | null;
  username: string;
  tenant_id: number | null;
  feature_key: string;
  feature_label: string;
  method: string;
  path: string;
  status_code: number | null;
  latency_ms: number | null;
  error_code: string;
  error_message: string;
  client_route: string;
  ip_address: string;
}

interface FeedbackItemRow {
  id: number;
  created_at: string;
  category: "idea" | "bug" | "ux" | string;
  username: string;
  user_id: number | null;
  tenant_id: number | null;
  content: string;
  client_route: string;
  resolved: boolean;
}

interface PlatformOverviewResponse {
  window_hours: number;
  summary: {
    total_users: number;
    online_users: number;
    active_users_window: number;
    total_tenants: number;
    requests_window: number;
    errors_window: number;
    server_5xx_window: number;
    frontend_errors_window: number;
    open_feedback_count?: number;
  };
  users: PlatformUserRow[];
  feature_usage: FeatureUsageRow[];
  recent_errors: PlatformErrorRow[];
  feedback_items?: FeedbackItemRow[];
  checked_at: string;
}

function formatRelativeTime(iso: string | null): string {
  if (!iso) return "从未活跃";
  const ts = new Date(iso).getTime();
  if (!Number.isFinite(ts)) return iso;
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return "刚刚活跃";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  return `${Math.floor(diffSec / 86400)} 天前`;
}

function formatExactTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    });
  } catch {
    return iso;
  }
}

export function PlatformObservatoryPage() {
  const qc = useQueryClient();
  const { notify } = useToast();
  const [hours, setHours] = useState<number>(24);
  const [errorKind, setErrorKind] = useState<"all" | "server_5xx" | "client_4xx" | "frontend">("all");
  const [filterUserId, setFilterUserId] = useState<number | null>(null);

  const { data, isFetching, refetch, error } = useQuery({
    queryKey: ["platform", "observatory", hours, errorKind, filterUserId],
    queryFn: () => {
      const params = new URLSearchParams({ hours: String(hours), error_kind: errorKind });
      if (filterUserId != null) params.set("user_id", String(filterUserId));
      return api.get<PlatformOverviewResponse>(`/api/admin/platform/overview?${params.toString()}`);
    },
    refetchInterval: 20_000,
    retry: false,
  });

  const clearErrors = useMutation({
    mutationFn: () => api.del<{ deleted: number }>("/api/admin/platform/errors?older_than_days=0"),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: ["platform", "observatory"] });
      notify("异常日志已清理", `共清理 ${res.deleted} 条历史异常记录`, "bull");
    },
    onError: (e) => notify("清理失败", e instanceof Error ? e.message : "请重试", "bear"),
  });

  const toggleFeedback = useMutation({
    mutationFn: ({ id, resolved }: { id: number; resolved: boolean }) =>
      api.post(`/api/admin/platform/feedback/${id}/resolve?resolved=${resolved}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["platform", "observatory"] });
    },
    onError: (e) => notify("更新状态失败", e instanceof Error ? e.message : "请重试", "bear"),
  });

  const copyFeedbackForAI = (fb: FeedbackItemRow) => {
    const catLabel = fb.category === "bug" ? "Bug 反馈" : fb.category === "ux" ? "体验优化" : "产品建议";
    const md = [
      `### 用户反馈 (#${fb.id} · ${catLabel})`,
      `- **提出人**：${fb.username} (${formatExactTime(fb.created_at)})`,
      `- **所在页面**：\`${fb.client_route}\``,
      `- **内容**：${fb.content}`,
    ].join("\n");
    void navigator.clipboard?.writeText(md);
    notify("已复制需求描述", "可直接粘贴发给 AI 实现或排错", "bull");
  };

  const copyBugReport = (row: PlatformErrorRow) => {
    const md = [
      `### AlphaLoop 线上异常追踪 (#${row.id})`,
      `- **时间**：${row.created_at}`,
      `- **用户**：${row.username} (user_id=${row.user_id ?? "anon"}, tenant_id=${row.tenant_id ?? "-"})`,
      `- **类型**：${row.event_kind} / ${row.error_code || `HTTP ${row.status_code ?? "-"}`}`,
      `- **模块**：${row.feature_label} (\`${row.feature_key}\`)`,
      `- **接口 / 路由**：\`${row.method} ${row.path}\` (页面: \`${row.client_route || "-"}\`)`,
      `- **报错信息**：${row.error_message || "(无详细报错文本)"}`,
    ].join("\n");
    void navigator.clipboard?.writeText(md);
    notify("已复制异常上下文", "可直接粘贴发给 AI 或贴入 GitHub Issue 排查", "bull");
  };

  if (error) {
    return (
      <div className="w-full px-5 py-6 xl:px-7">
        <VoltCard className="p-6 text-center text-[13px] text-danger">
          仅平台超级管理员可查看全站用户与异常观测台。
        </VoltCard>
      </div>
    );
  }

  const summary = data?.summary;
  const users = data?.users ?? [];
  const features = data?.feature_usage ?? [];
  const errors = data?.recent_errors ?? [];
  const feedbackItems = data?.feedback_items ?? [];
  const maxFeatureEvents = Math.max(1, ...features.map((f) => f.events + f.errors));

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <PageHeader
        eyebrow="SUPERADMIN PLATFORM OBSERVATORY"
        title="平台用户在线状态、功能使用与异常日志"
        subtitle="超级管理员专属视角：实时掌握所有受邀用户的在线活跃度、各模块使用热度与前后端报错（严格脱敏，绝不记录或展示任何用户密钥与持仓隐私）。"
        trailing={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-border bg-card p-0.5 font-mono text-[11px]">
              {[
                { h: 24, label: "24h" },
                { h: 72, label: "3天" },
                { h: 168, label: "7天" },
              ].map((opt) => (
                <button
                  key={opt.h}
                  type="button"
                  onClick={() => setHours(opt.h)}
                  className={cn(
                    "rounded-md px-2.5 py-1 font-semibold transition",
                    hours === opt.h ? "bg-accent text-on-accent" : "text-text-2 hover:text-text"
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <VoltButton size="sm" variant="secondary" disabled={isFetching} onClick={() => void refetch()}>
              <RefreshCw className={cn("size-3.5", isFetching && "animate-spin")} />
              刷新
            </VoltButton>
          </div>
        }
      />

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <VoltCard className="p-4">
          <div className="flex items-center justify-between text-[11.5px] text-text-3">
            <span>注册用户 / 独立租户</span>
            <Users className="size-4 text-accent-text" />
          </div>
          <div className="tnum mt-2 font-mono text-[22px] font-bold text-text">
            {summary?.total_users ?? 0} <span className="text-[13px] font-normal text-text-3">/ {summary?.total_tenants ?? 0} 租户</span>
          </div>
        </VoltCard>

        <VoltCard className="p-4">
          <div className="flex items-center justify-between text-[11.5px] text-text-3">
            <span>当前在线（5 分钟内活跃）</span>
            <Activity className="size-4 text-ok" />
          </div>
          <div className="tnum mt-2 flex items-baseline gap-2 font-mono text-[22px] font-bold text-ok">
            <span>{summary?.online_users ?? 0}</span>
            <span className="text-[12px] font-normal text-text-3">
              / {hours}h 活跃 {summary?.active_users_window ?? 0} 人
            </span>
          </div>
        </VoltCard>

        <VoltCard className="p-4">
          <div className="flex items-center justify-between text-[11.5px] text-text-3">
            <span>功能活跃事件（{hours}h）</span>
            <BarChart3 className="size-4 text-info" />
          </div>
          <div className="tnum mt-2 font-mono text-[22px] font-bold text-text">
            {summary?.requests_window ?? 0}
          </div>
        </VoltCard>

        <VoltCard className="p-4">
          <div className="flex items-center justify-between text-[11.5px] text-text-3">
            <span>异常与崩溃（{hours}h）</span>
            <AlertOctagon className={cn("size-4", (summary?.errors_window ?? 0) > 0 ? "text-danger" : "text-ok")} />
          </div>
          <div className="tnum mt-2 flex items-baseline gap-2 font-mono text-[22px] font-bold">
            <span className={(summary?.errors_window ?? 0) > 0 ? "text-danger" : "text-ok"}>
              {summary?.errors_window ?? 0}
            </span>
            <span className="text-[11px] font-normal text-text-3">
              5xx: {summary?.server_5xx_window ?? 0} · 前端: {summary?.frontend_errors_window ?? 0}
            </span>
          </div>
        </VoltCard>
      </div>

      {/* Row 1: User Directory + Live Presence | Feature Usage Heatmap */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <VoltCard className="p-5 xl:col-span-7">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div className="flex items-center gap-2 font-mono text-[11.5px] font-semibold uppercase tracking-[0.05em] text-text-2">
              <Users className="size-4 text-accent-text" />
              全站用户列表与实时在线状态 ({users.length})
            </div>
            <span className="inline-flex items-center gap-1 text-[11px] text-text-3">
              <ShieldCheck className="size-3.5 text-ok" /> 仅显示脱敏运行态，不碰用户私钥
            </span>
          </div>

          <div className="space-y-2.5">
            {users.map((u) => {
              const selected = filterUserId === u.user_id;
              return (
                <div
                  key={u.user_id}
                  onClick={() => setFilterUserId(selected ? null : u.user_id)}
                  className={cn(
                    "cursor-pointer rounded-xl border p-3.5 transition",
                    selected
                      ? "border-accent bg-accent-soft/20"
                      : "border-border bg-surface/65 hover:border-border-hover"
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span
                        className={cn(
                          "size-2.5 shrink-0 rounded-full",
                          u.online ? "bg-ok shadow-[0_0_8px_var(--status-ok)]" : "bg-text-3/60"
                        )}
                        title={u.online ? "当前在线" : "离线"}
                      />
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-text">{u.username}</span>
                          <span className="font-mono text-[11px] text-text-3">{u.email}</span>
                          {u.is_superuser && (
                            <span className="rounded bg-accent-soft px-1.5 py-0.5 font-mono text-[10px] font-semibold text-accent-text">
                              SUPERADMIN
                            </span>
                          )}
                          <span className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10px] text-text-2">
                            租户 #{u.tenant_id ?? "-"} · {u.tenant_name} ({u.role})
                          </span>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 font-mono text-[11px]">
                      <span className={cn("font-semibold", u.online ? "text-ok" : "text-text-3")}>
                        {u.online ? "在线" : formatRelativeTime(u.last_seen_at)}
                      </span>
                      <span className="text-text-3">· 活跃 {u.requests_window}</span>
                      {u.errors_window > 0 && (
                        <span className="rounded bg-danger-soft px-1.5 py-0.5 font-semibold text-danger">
                          异常 {u.errors_window}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-text-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded bg-card px-2 py-0.5 font-mono text-[10.5px] text-text-2">
                        已配接入：模型 {u.provider_counts.llm} · 券商 {u.provider_counts.cex} · 推送 {u.provider_counts.notification}
                      </span>
                      {u.top_features.map((f) => (
                        <span
                          key={f.key}
                          className="rounded border border-border/70 bg-card px-2 py-0.5 font-mono text-[10.5px] text-text-2"
                        >
                          {f.label} ×{f.count}
                        </span>
                      ))}
                    </div>
                    {u.last_ip && <span className="font-mono text-[10.5px]">IP {u.last_ip}</span>}
                  </div>
                </div>
              );
            })}
          </div>
        </VoltCard>

        <VoltCard className="p-5 xl:col-span-5">
          <div className="mb-3 flex items-center justify-between border-b border-border pb-3">
            <div className="flex items-center gap-2 font-mono text-[11.5px] font-semibold uppercase tracking-[0.05em] text-text-2">
              <BarChart3 className="size-4 text-accent-text" />
              功能模块使用热度（{hours}h）
            </div>
          </div>

          {features.length === 0 ? (
            <div className="py-12 text-center text-[12.5px] text-text-3">
              当前窗口暂无功能调用事件，用户使用后将自动汇总。
            </div>
          ) : (
            <div className="space-y-3">
              {features.map((f) => {
                const pct = Math.min(100, Math.round(((f.events + f.errors) / maxFeatureEvents) * 100));
                return (
                  <div key={f.feature_key} className="space-y-1">
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="font-medium text-text">{f.label}</span>
                      <span className="tnum font-mono text-[11px] text-text-2">
                        {f.events} 次 · {f.unique_users} 人
                        {f.avg_latency_ms != null ? ` · ${f.avg_latency_ms}ms` : ""}
                        {f.errors > 0 && <strong className="ml-1.5 text-danger">· {f.errors} 错</strong>}
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-surface">
                      <div
                        className={cn("h-full rounded-full", f.errors > 0 ? "bg-warn" : "bg-accent")}
                        style={{ width: `${Math.max(4, pct)}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </VoltCard>
      </div>

      {/* Row 2: In-App User Suggestions & Bug Feedback Box */}
      <VoltCard className="p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div className="flex items-center gap-2 font-mono text-[11.5px] font-semibold uppercase tracking-[0.05em] text-text-2">
            <Lightbulb className="size-4 text-accent-text" />
            用户产品建议 & 反馈箱 ({summary?.open_feedback_count ?? 0} 条待处理 / 共 {feedbackItems.length} 条)
          </div>
          <span className="text-[11px] text-text-3">
            所有用户在顶部条点「提建议」即可直达这里，一键复制给 AI 实现
          </span>
        </div>

        {feedbackItems.length === 0 ? (
          <div className="py-8 text-center text-[12.5px] text-text-3">
            暂无用户建议，朋友点顶部「提建议」后会实时出现在这里。
          </div>
        ) : (
          <div className="max-h-[300px] space-y-2 overflow-y-auto pr-1">
            {feedbackItems.map((fb) => {
              const catLabel =
                fb.category === "bug" ? "🐛 Bug" : fb.category === "ux" ? "✨ 体验" : "💡 建议";
              return (
                <div
                  key={fb.id}
                  className={cn(
                    "flex flex-wrap items-start justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-[12.5px]",
                    fb.resolved
                      ? "border-border/60 bg-surface/40 opacity-65"
                      : "border-accent/30 bg-surface/75"
                  )}
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 font-semibold",
                          fb.category === "bug"
                            ? "bg-danger-soft text-danger"
                            : fb.category === "ux"
                            ? "bg-info/15 text-info"
                            : "bg-accent-soft text-accent-text"
                        )}
                      >
                        {catLabel}
                      </span>
                      <span className="font-semibold text-text">{fb.username}</span>
                      <span className="text-text-3">页面: {fb.client_route}</span>
                      <span className="text-text-3">{formatExactTime(fb.created_at)}</span>
                      {fb.resolved && (
                        <span className="rounded bg-ok-soft px-1.5 py-0.5 text-[10px] font-semibold text-ok">
                          已处理
                        </span>
                      )}
                    </div>
                    <div className="whitespace-pre-line text-text">{fb.content}</div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => copyFeedbackForAI(fb)}
                      className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-1 font-mono text-[10.5px] text-text-2 hover:border-accent hover:text-accent-text"
                    >
                      <Copy className="size-3" /> 复制给 AI
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleFeedback.mutate({ id: fb.id, resolved: !fb.resolved })}
                      className={cn(
                        "inline-flex items-center gap-1 rounded-md border px-2 py-1 font-mono text-[10.5px] transition",
                        fb.resolved
                          ? "border-border bg-card text-text-3 hover:text-text"
                          : "border-ok/35 bg-ok-soft text-ok hover:border-ok"
                      )}
                    >
                      <CheckCircle2 className="size-3" /> {fb.resolved ? "重开" : "已处理"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </VoltCard>

      {/* Row 3: Bug & Exception Stream */}
      <VoltCard className="p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div className="flex items-center gap-2 font-mono text-[11.5px] font-semibold uppercase tracking-[0.05em] text-text-2">
            <Bug className="size-4 text-danger" />
            Bug 与异常日志追踪 ({errors.length})
            {filterUserId != null && (
              <button
                type="button"
                onClick={() => setFilterUserId(null)}
                className="rounded-full bg-accent-soft px-2 py-0.5 text-[10.5px] text-accent-text"
              >
                仅看用户 #{filterUserId} ×
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 font-mono text-[11px]">
              {(
                [
                  { id: "all", label: "全部" },
                  { id: "server_5xx", label: "服务端 5xx" },
                  { id: "client_4xx", label: "接口 4xx" },
                  { id: "frontend", label: "前端崩溃" },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setErrorKind(t.id)}
                  className={cn(
                    "rounded-md px-2.5 py-1 transition",
                    errorKind === t.id ? "bg-card font-semibold text-text shadow-card" : "text-text-3 hover:text-text"
                  )}
                >
                  {t.label}
                </button>
              ))}
            </div>
            {errors.length > 0 && (
              <VoltButton
                size="sm"
                variant="secondary"
                loading={clearErrors.isPending}
                onClick={() => clearErrors.mutate()}
              >
                <Trash2 className="size-3.5" /> 清空日志
              </VoltButton>
            )}
          </div>
        </div>

        {errors.length === 0 ? (
          <div className="py-10 text-center text-[12.5px] text-text-3">
            当前筛选条件下暂无异常或报错记录，系统运行平稳。
          </div>
        ) : (
          <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
            {errors.map((e) => {
              const isSevere = e.event_kind === "frontend_error" || (e.status_code ?? 0) >= 500;
              return (
                <div
                  key={e.id}
                  className={cn(
                    "rounded-xl border px-3.5 py-2.5 text-[12px]",
                    isSevere ? "border-danger/35 bg-danger-soft/20" : "border-border bg-surface/60"
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 font-bold",
                          isSevere ? "bg-danger-soft text-danger" : "bg-warn/15 text-warn"
                        )}
                      >
                        {e.event_kind === "frontend_error" ? e.error_code || "FRONTEND" : `HTTP ${e.status_code}`}
                      </span>
                      <span className="font-semibold text-text">{e.username}</span>
                      <span className="rounded bg-card px-1.5 py-0.5 text-text-2">{e.feature_label}</span>
                      <span className="text-text-2">
                        {e.method} {e.path}
                      </span>
                      {e.client_route && <span className="text-text-3">页面: {e.client_route}</span>}
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[10.5px] text-text-3">{formatExactTime(e.created_at)}</span>
                      <button
                        type="button"
                        onClick={() => copyBugReport(e)}
                        className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-0.5 font-mono text-[10.5px] text-text-2 hover:border-accent hover:text-accent-text"
                      >
                        <Copy className="size-3" /> 复制排错
                      </button>
                    </div>
                  </div>
                  {e.error_message && (
                    <div className="mt-1.5 break-all rounded-lg bg-card/80 px-2.5 py-1.5 font-mono text-[11px] text-text-2">
                      {e.error_message}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </VoltCard>
    </div>
  );
}
