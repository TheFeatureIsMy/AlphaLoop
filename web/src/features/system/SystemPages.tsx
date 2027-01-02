import { GitCommitHorizontal, RefreshCw, Rocket, Server } from "lucide-react";
import CountUp from "@/components/CountUp";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { FadeIn } from "@/components/effects/FadeIn";
import { APP_BUILD_INFO } from "@/lib/buildInfo";
import { measuredLatencyMs } from "@/lib/dashboard";
import { formatStatusCn } from "@/lib/format";
import { useGlobalStatus, useReleaseStatus, useSystemServices } from "@/lib/hooks";
import { cn } from "@/lib/utils";

const SERVICE_META: Record<string, { label: string; desc: string }> = {
  backend: { label: "后端 API", desc: "FastAPI 多租户控制面与风控网关" },
  api: { label: "后端 API", desc: "FastAPI 多租户控制面与风控网关" },
  database: { label: "PostgreSQL / SQLite", desc: "主交易与策略持久化库" },
  db: { label: "PostgreSQL / SQLite", desc: "主交易与策略持久化库" },
  redis: { label: "Redis", desc: "缓存、状态锁与实时行情总线" },
  execution_engine: { label: "Native OMS 执行引擎", desc: "多资产自动策略托管 + 交易所原生止盈止损挂单" },
  broker_channels: { label: "券商 / 交易所直连", desc: "OKX / Alpaca / 富途 / Paper 统一路由" },
  llm_gateway: { label: "AI 大模型网关", desc: "策略生成、多智体投研与智能诊断" },
  notification_channels: { label: "告警推送通道", desc: "钉钉 / 企微 / WxPusher / Telegram" },
  nautilus_sidecar: { label: "NautilusTrader Sidecar", desc: "可选每租户独立事件驱动实盘容器" },
  worker: { label: "Worker Queue", desc: "异步回测与命令总线消费者" },
  scheduler: { label: "Scheduler", desc: "全市场定时巡检与风控调度" },
};

const RELEASE_STATE_META: Record<string, { label: string; tone: string }> = {
  healthy: { label: "运行稳定", tone: "border-bull/30 bg-bull-soft text-bull" },
  deploying: { label: "正在部署", tone: "border-accent/40 bg-accent-soft text-accent-text" },
  rolling_back: { label: "自动回滚中", tone: "border-warn/40 bg-warn/15 text-warn" },
  rolled_back: { label: "已自动回滚", tone: "border-warn/40 bg-warn/15 text-warn" },
  failed: { label: "发布异常", tone: "border-bear/40 bg-bear-soft text-bear" },
};

function isHealthyStatus(status: string): boolean {
  const s = status.toLowerCase();
  return ["ok", "alive", "healthy", "running", "online", "connected", "configured", "local_fallback"].includes(s) || s.endsWith("ms");
}

function isStandbyStatus(status: string): boolean {
  const s = status.toLowerCase();
  return ["standby", "not_configured", "optional", "disabled"].includes(s);
}

function statusBadgeLabel(status: string): string {
  const s = status.toLowerCase();
  if (s === "unknown" || s === "") return "未探测";
  if (isHealthyStatus(s)) return "在线";
  return formatStatusCn(s);
}

function isKnownStatus(status: string): boolean {
  const s = status.toLowerCase();
  return s !== "unknown" && s !== "";
}

function formatUptime(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const mins = Math.floor(seconds / 60);
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  if (hours < 24) return `${hours}h ${remMins}m`;
  const days = Math.floor(hours / 24);
  return `${days}d ${hours % 24}h`;
}

function formatShortTime(iso?: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  } catch {
    return iso;
  }
}

export function ServiceManagementPage() {
  const { data: globalStatus, refetch: refetchGlobal, isFetching: fetchingGlobal } = useGlobalStatus();
  const { data: liveServices, refetch: refetchServices, isFetching: fetchingServices } = useSystemServices();
  const { data: releaseStatus, refetch: refetchRelease, isFetching: fetchingRelease } = useReleaseStatus();
  // -1 is the backend's "probe never answered"; it must not render as a millisecond reading.
  const redisRttMs = measuredLatencyMs(globalStatus?.redis_rtt_ms);

  const rows =
    liveServices && liveServices.length > 0
      ? liveServices.map((svc) => {
          const key = String(svc.name ?? "service").toLowerCase();
          const meta = SERVICE_META[key] ?? { label: svc.name, desc: svc.detail ?? "系统组件" };
          const statusText = String(svc.status ?? "unknown");
          const ok = isHealthyStatus(statusText);
          const standby = isStandbyStatus(statusText);
          return {
            key,
            label: meta.label,
            desc: svc.detail || meta.desc,
            status: statusText,
            tier: svc.tier ?? (standby ? "optional" : "core"),
            latencyMs: typeof svc.latency_ms === "number" ? svc.latency_ms : null,
            ok,
            standby,
            known: isKnownStatus(statusText),
          };
        })
      : [
          {
            key: "backend",
            label: SERVICE_META.backend.label,
            desc: SERVICE_META.backend.desc,
            status: globalStatus ? "connected" : "unknown",
            tier: "core" as const,
            latencyMs: null,
            ok: Boolean(globalStatus),
            standby: false,
            known: Boolean(globalStatus),
          },
          {
            key: "redis",
            label: SERVICE_META.redis.label,
            desc: SERVICE_META.redis.desc,
            status: redisRttMs != null ? `${redisRttMs}ms` : "unknown",
            tier: "core" as const,
            latencyMs: redisRttMs,
            ok: redisRttMs != null,
            standby: false,
            known: redisRttMs != null,
          },
          {
            key: "execution_engine",
            label: SERVICE_META.execution_engine.label,
            desc: SERVICE_META.execution_engine.desc,
            status: "unknown",
            tier: "core" as const,
            latencyMs: null,
            ok: false,
            standby: false,
            known: false,
          },
        ];

  const coreRows = rows.filter((r) => r.tier !== "optional");
  const coreHealthyCount = coreRows.filter((r) => r.ok).length;
  const coreUnknownCount = coreRows.filter((r) => !r.known).length;
  const standbyCount = rows.filter((r) => r.standby).length;
  const refreshing = fetchingGlobal || fetchingServices || fetchingRelease;
  const relKnown = releaseStatus != null;
  const relMeta = relKnown
    ? (RELEASE_STATE_META[releaseStatus.state] ?? { label: releaseStatus.state, tone: "border-border bg-surface text-text-3" })
    : { label: "发布状态未获取", tone: "border-border bg-surface text-text-3" };
  const relPct = relKnown ? Math.min(100, Math.max(0, releaseStatus.progress_pct ?? 0)) : null;

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <FadeIn index={0}>
        <PageHeader
          eyebrow="SERVICES & RELEASE OBSERVABILITY"
          title="服务健康与版本发布状态"
          subtitle="实时探测核心服务探针，展示当前前后端线上版本、发布进度、自动回滚状态与最近部署记录。"
          trailing={
            <VoltButton
              size="sm"
              variant="secondary"
              disabled={refreshing}
              onClick={() => {
                void refetchServices();
                void refetchGlobal();
                void refetchRelease();
              }}
            >
              <RefreshCw className={cn("size-3.5", refreshing && "animate-spin")} />
              {refreshing ? "探测中…" : "重新探测"}
            </VoltButton>
          }
        />
      </FadeIn>

      {/* Release & Deployment Progress Card */}
      <FadeIn index={1}>
        <VoltCard className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3.5">
            <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <Rocket className="size-4 text-accent-text" />
              线上版本与发布进度
            </div>
            <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold", relMeta.tone)}>
              {relMeta.label}
              {relPct == null ? "" : ` · ${relPct}%`}
            </span>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
            <div className="rounded-xl border border-border bg-surface p-3.5">
              <div className="font-mono text-[11px] text-text-3">前端版本（Cloudflare Pages）</div>
              <div className="mt-1 flex items-center gap-1.5 font-mono text-[14px] font-semibold text-text">
                <GitCommitHorizontal className="size-4 text-accent-text" />
                <span>sha-{APP_BUILD_INFO.commit}</span>
              </div>
              <div className="mt-1 font-mono text-[11px] text-text-3">
                构建时间：{formatShortTime(APP_BUILD_INFO.builtAt)}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-surface p-3.5">
              <div className="font-mono text-[11px] text-text-3">后端镜像（阿里云吉隆坡）</div>
              <div className="mt-1 flex items-center gap-1.5 font-mono text-[14px] font-semibold text-text">
                <GitCommitHorizontal className="size-4 text-bull" />
                <span className="truncate">{releaseStatus?.backend_tag ?? "local"}</span>
              </div>
              <div className="mt-1 font-mono text-[11px] text-text-3">
                本次运行时长：{formatUptime(releaseStatus?.uptime_seconds)}
                {releaseStatus?.app_version ? ` · v${releaseStatus.app_version}` : " · 版本未知"}
              </div>
            </div>

            <div className="rounded-xl border border-border bg-surface p-3.5">
              <div className="flex items-center justify-between font-mono text-[11px] text-text-3">
                <span>最近发布阶段</span>
                <span>{releaseStatus?.phase ?? "—"}</span>
              </div>
              <div className="mt-1.5 text-[12.5px] font-medium text-text">
                {releaseStatus?.message ?? "未获取到发布状态"}
              </div>
              <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-card">
                <div
                  className={cn(
                    "h-full rounded-full transition-all duration-300",
                    !relKnown
                      ? "bg-text-3"
                      : releaseStatus.state === "failed"
                      ? "bg-bear"
                      : releaseStatus.state === "rolled_back" || releaseStatus.state === "rolling_back"
                      ? "bg-warn"
                      : releaseStatus.state === "deploying"
                      ? "bg-accent"
                      : "bg-bull"
                  )}
                  style={{ width: `${relPct ?? 0}%` }}
                />
              </div>
            </div>
          </div>

          {(releaseStatus?.history?.length ?? 0) > 0 && (
            <div className="mt-4 space-y-1.5 border-t border-border/80 pt-3.5">
              <div className="font-mono text-[11px] text-text-3">最近发布记录（含自动回滚追踪）</div>
              <div className="space-y-1.5">
                {releaseStatus!.history.slice(0, 5).map((item, idx) => {
                  const st = RELEASE_STATE_META[item.state] ?? RELEASE_STATE_META.healthy;
                  const tag = item.target_image.includes(":")
                    ? item.target_image.split(":").pop()
                    : item.target_image;
                  return (
                    <div
                      key={`${item.finished_at ?? idx}-${tag}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-surface/50 px-3 py-2 font-mono text-[11.5px]"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className={cn("rounded-full border px-2 py-0.5 text-[10px] font-semibold", st.tone)}>
                          {st.label}
                        </span>
                        <span className="font-semibold text-text">{tag}</span>
                        <span className="truncate text-text-2">{item.message ?? ""}</span>
                      </div>
                      <span className="shrink-0 text-text-3">{formatShortTime(item.finished_at)}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </VoltCard>
      </FadeIn>

      <FadeIn index={2}>
        <VoltCard className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3.5">
            <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <Server className="size-4 text-accent-text" />
              核心运行服务 ({coreHealthyCount} / {coreRows.length} 正常
              {coreUnknownCount > 0 ? ` · ${coreUnknownCount} 项未探测` : ""}
              {standbyCount > 0 ? ` · ${standbyCount} 项可选待命` : ""})
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-0.5 font-mono text-[11px] text-text-2">
              <span className={cn("size-1.5 rounded-full", coreHealthyCount === coreRows.length ? "bg-ok" : "bg-warn")} />
              {liveServices && liveServices.length > 0 ? "实时探针 (/api/system/services)" : "基础状态回退"}
            </span>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-3.5 md:grid-cols-2 lg:grid-cols-4">
            {rows.map((s) => (
              <div
                key={s.key}
                className={cn(
                  "rounded-2xl border bg-surface p-4 transition",
                  !s.known
                    ? "border-border"
                    : s.ok
                    ? "border-ok/25"
                    : s.standby
                    ? "border-border"
                    : "border-danger/35"
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={cn(
                        "size-2.5 rounded-full",
                        !s.known ? "bg-text-3" : s.ok ? "bg-ok" : s.standby ? "bg-text-3" : "bg-danger"
                      )}
                    />
                    <span className="font-semibold text-text">{s.label}</span>
                  </div>
                  <span
                    className={cn(
                      "rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold",
                      !s.known
                        ? "bg-card text-text-3"
                        : s.ok
                        ? "bg-ok-soft text-ok"
                        : s.standby
                        ? "bg-card text-text-3"
                        : "bg-danger-soft text-danger"
                    )}
                  >
                    {statusBadgeLabel(s.status)}
                  </span>
                </div>
                <div className="mt-1.5 text-[12px] text-text-2">{s.desc}</div>
                {s.latencyMs != null && Number.isFinite(s.latencyMs) && (
                  <div className="tnum mt-2 font-mono text-[11px] text-text-3">
                    探针延迟 <strong className="text-text"><CountUp to={s.latencyMs} from={0} />ms</strong>
                  </div>
                )}
              </div>
            ))}
          </div>
        </VoltCard>
      </FadeIn>
    </div>
  );
}
