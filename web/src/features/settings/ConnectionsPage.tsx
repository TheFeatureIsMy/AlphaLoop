import { useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Activity,
  Bell,
  Bot,
  CandlestickChart,
  CheckCircle2,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  FileCode2,
  GitBranch,
  KeyRound,
  Layers,
  Newspaper,
  RefreshCw,
  Search,
  Sparkles,
  Terminal,
  Trash2,
  Zap,
} from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { ObsidianDrawer } from "@/components/shell/ObsidianDrawer";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import {
  useAdminProviders,
  useBulkImportProviders,
  useCreateProvider,
  useDeleteProvider,
  useDeployFutuOpenD,
  useDetectLocalRuntimes,
  useFetchLLMModels,
  useFutuOAuthExchange,
  useFutuOAuthRefresh,
  useFutuOAuthStart,
  useOpenRouterOAuthExchange,
  useProviderRoutingSummary,
  useSetPrimaryProvider,
  useTestProvider,
  useToggleProvider,
  useUpdateProvider,
} from "@/lib/hooks";
import {
  ALL_PROVIDER_SCHEMAS,
  CATEGORY_LABELS,
  CONNECTION_GROUPS,
  CONNECTION_META,
  LEGACY_PROVIDER_SCHEMAS,
  findProviderSchema,
  type FieldDef,
  type ProviderSchema,
} from "@/lib/provider-schemas";
import { api } from "@/lib/api";
import { formatStatusCn } from "@/lib/format";
import type { AdminProvider, LLMModelOption, ProviderRoutingItem } from "@/lib/types";
import { cn } from "@/lib/utils";

const GROUP_ICONS: Record<string, ComponentType<{ className?: string }>> = {
  trade: Zap,
  market: CandlestickChart,
  feed: Newspaper,
  chain: Layers,
  notify: Bell,
  model: Bot,
};

const FALLBACK_PURPOSE: Record<string, string> = {
  cex: "交易所与券商账户。建议仅开启交易读取权限，切勿开通提现。",
  dex: "链上钱包私钥接入。请严格在受控硬件或独立子钱包中授权。",
  market_data: "公开与专业行情接口，为全市场扫盘和回测引擎提供 K 线。",
  social: "社交舆论信号读取通道，增强情绪因子与热点聚合。",
  news: "财经快讯与宏观公告情报源，支撑事件驱动与 AI 投研。",
  onchain: "大额转账与链上资金流向追踪数据。",
  notification: "策略触发、风险熔断与操纵雷达预警秒级触达通道。",
  llm: "投研分析、Rule DSL 编译与多智能体辩论底层大模型。",
};

const GROUP_BENEFITS: Record<string, string> = {
  model: "全站 AI 唯一必配项 · 任选 1 个模型即解锁策略生成、投研辩论与智能诊断；推荐 OpenRouter OAuth 一键登录或 PackyAPI 粘贴令牌自动拉取全量模型。",
  trade: "实盘 / 模拟交易通道 · 仅需自动下单或同步持仓时接入；建议先用模拟盘验证，API 切勿开通提现权限。",
  market: "核心行情源 · A 股 / 港股 / 美股基础行情已内置东财与公开源免配即用；下方 4 项 Crypto 公开源均免密钥。",
  feed: "权威快讯与情绪 · 前 3 项免密钥开箱即用（东方财富 7×24、CoinTelegraph、恐慌指数）；Finnhub 按需补充美股新闻。",
  chain: "链上资金取证 · DefiLlama + Mempool 免密钥已覆盖主流 TVL 与 BTC 链上状态；Glassnode 为机构级进阶选配。",
  notify: "实时告警广播 · 国内推荐钉钉单人群机器人（个人免认证免费）或 WxPusher（个人微信直收），海外推荐 Telegram。",
};

const DRAFT_PREFIX = "alphaloop:provider-draft:";
const PKCE_VERIFIER_KEY = "alphaloop:openrouter-pkce-verifier";
const FUTU_OAUTH_STATE_KEY = "alphaloop:futu-oauth-pkce";

type DraftPayload = {
  values: Record<string, string>;
  instanceDraft: string | null;
  mode: "demo" | "live" | null;
};

function loadDraft(schemaKey: string): DraftPayload | null {
  try {
    const raw = sessionStorage.getItem(`${DRAFT_PREFIX}${schemaKey}`);
    return raw ? (JSON.parse(raw) as DraftPayload) : null;
  } catch {
    return null;
  }
}

function saveDraft(schemaKey: string, data: DraftPayload) {
  try {
    sessionStorage.setItem(`${DRAFT_PREFIX}${schemaKey}`, JSON.stringify(data));
  } catch {
    // ignore storage errors
  }
}

function clearDraft(schemaKey: string) {
  try {
    sessionStorage.removeItem(`${DRAFT_PREFIX}${schemaKey}`);
  } catch {
    // ignore
  }
}

async function startOpenRouterOAuth() {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  const b64url = (buf: Uint8Array) =>
    btoa(String.fromCharCode(...buf)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const verifier = b64url(bytes);
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  const challenge = b64url(new Uint8Array(digest));
  sessionStorage.setItem(PKCE_VERIFIER_KEY, verifier);
  const cbUrl = `${window.location.origin}/settings?tab=connections&group=model&openrouter_oauth=1`;
  const authUrl = `https://openrouter.ai/auth?callback_url=${encodeURIComponent(cbUrl)}&code_challenge=${encodeURIComponent(challenge)}&code_challenge_method=S256`;
  window.location.assign(authUrl);
}

function FlatToggle({
  checked,
  onChange,
  ariaLabel,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  ariaLabel: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors",
        checked ? "border-accent bg-accent" : "border-border bg-surface"
      )}
    >
      <span
        className={cn(
          "inline-block size-4 rounded-full bg-card shadow-sm transition-transform",
          checked ? "translate-x-5" : "translate-x-1"
        )}
      />
    </button>
  );
}

function schemaMonogram(name: string, label: string): string {
  const clean = name.replace(/[^a-zA-Z0-9]/g, "");
  if (clean.length >= 2) return clean.slice(0, 2).toUpperCase();
  return label.slice(0, 2).toUpperCase();
}

export default function ConnectionsPage() {
  const { data: providers, isError } = useAdminProviders();
  const routingQ = useProviderRoutingSummary();
  const [params, setParams] = useSearchParams();
  const requested = params.get("group");
  const group = CONNECTION_GROUPS.some((g) => g.id === requested) ? requested! : CONNECTION_GROUPS[0].id;

  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "configured" | "unconfigured">("all");
  const [editingSchema, setEditingSchema] = useState<ProviderSchema | null>(null);
  const [cardNotice, setCardNotice] = useState<Record<string, string>>({});
  const [showBulkModal, setShowBulkModal] = useState(false);
  const [bannerMsg, setBannerMsg] = useState("");
  const [egressInfo, setEgressInfo] = useState<{ egress_ip: string | null; is_platform_admin: boolean }>({
    egress_ip: null,
    is_platform_admin: true,
  });

  useEffect(() => {
    api
      .get<{ egress_ip: string | null; is_platform_admin: boolean }>("/api/admin/providers/egress-info")
      .then((res) => setEgressInfo(res))
      .catch(() => {});
  }, []);

  const detectLocal = useDetectLocalRuntimes();
  const createProvider = useCreateProvider();
  const oauthExchange = useOpenRouterOAuthExchange();
  const futuOAuthExchange = useFutuOAuthExchange();
  const rows = providers ?? [];

  useEffect(() => {
    const code = params.get("code");
    const futuFlag = params.get("futu_oauth");
    if (!code || !futuFlag) return;
    const rawSaved = sessionStorage.getItem(FUTU_OAUTH_STATE_KEY);
    if (!rawSaved) return;
    sessionStorage.removeItem(FUTU_OAUTH_STATE_KEY);
    let saved: { code_verifier: string; client_id: string; redirect_uri: string; state: string; mode?: string; trd_market?: string } | null = null;
    try {
      saved = JSON.parse(rawSaved);
    } catch {
      return;
    }
    if (!saved?.code_verifier || !saved?.client_id) return;
    const stateParam = params.get("state");
    if (saved.state && stateParam && saved.state !== stateParam) {
      setBannerMsg("富途 OAuth state 校验不匹配，请重新发起授权。");
      return;
    }
    futuOAuthExchange.mutate(
      {
        code,
        code_verifier: saved.code_verifier,
        client_id: saved.client_id,
        redirect_uri: saved.redirect_uri,
        mode: saved.mode || "simulate",
        trd_market: saved.trd_market || "HK",
      },
      {
        onSuccess: (res) => {
          setBannerMsg(
            `富途 OAuth 2.1 免 OpenD 授权成功！已自动加密保存令牌并同步官方 MCP（发现 ${res.mcp?.tools_count ?? 0} 个工具）。`
          );
          const next = new URLSearchParams(params);
          next.delete("code");
          next.delete("state");
          next.delete("futu_oauth");
          next.set("group", "trade");
          setParams(next, { replace: true });
        },
        onError: (err) => setBannerMsg(`富途 OAuth 换取令牌失败：${explain(err)}`),
      },
    );
  }, [params, setParams, futuOAuthExchange]);

  useEffect(() => {
    const code = params.get("code");
    const oauthFlag = params.get("openrouter_oauth");
    if (!code || !oauthFlag) return;
    const verifier = sessionStorage.getItem(PKCE_VERIFIER_KEY);
    if (!verifier) return;
    sessionStorage.removeItem(PKCE_VERIFIER_KEY);
    oauthExchange.mutate(
      { code, code_verifier: verifier },
      {
        onSuccess: () => {
          setBannerMsg("OpenRouter OAuth 一键授权成功，已自动加密保存。");
          const next = new URLSearchParams(params);
          next.delete("code");
          next.delete("openrouter_oauth");
          next.set("group", "model");
          setParams(next, { replace: true });
        },
        onError: (err) => setBannerMsg(`OpenRouter 授权换取失败：${explain(err)}`),
      },
    );
  }, [params, setParams, oauthExchange]);

  // 默认只展示必要且权威的 25 个核心源；若数据库里已有历史/扩展连接，自动并入以便继续管理或移除
  const catalogSchemas = useMemo(() => {
    const legacyInUse = LEGACY_PROVIDER_SCHEMAS.filter((schema) => rowsFor(schema, rows).length > 0);
    return [...ALL_PROVIDER_SCHEMAS, ...legacyInUse];
  }, [rows]);

  const visible = useMemo(() => {
    const spec = CONNECTION_GROUPS.find((g) => g.id === group)!;
    const q = query.trim().toLowerCase();
    return catalogSchemas.filter((schema) => {
      if (!spec.categories.includes(schema.category)) return false;
      const existing = rowsFor(schema, rows)[0];
      const configured = isConfiguredRow(schema, existing);
      if (statusFilter === "configured" && !configured) return false;
      if (statusFilter === "unconfigured" && configured) return false;
      if (!q) return true;
      return `${schema.label} ${schema.name}`.toLowerCase().includes(q);
    }).sort((a, b) => {
      const ra = rowsFor(a, rows)[0];
      const rb = rowsFor(b, rows)[0];
      const actA = ra?.is_active ? 2 : isConfiguredRow(a, ra) ? 1 : 0;
      const actB = rb?.is_active ? 2 : isConfiguredRow(b, rb) ? 1 : 0;
      if (actA !== actB) return actB - actA;
      return spec.categories.indexOf(a.category) - spec.categories.indexOf(b.category);
    });
  }, [group, query, statusFilter, rows, catalogSchemas]);

  const switchGroup = (id: string) => {
    setQuery("");
    const next = new URLSearchParams(params);
    next.set("group", id);
    setParams(next, { replace: true });
  };

  const groupRouteHint = (groupId: string): string => {
    const r = routingQ.data;
    if (!r) return "加载路由中…";
    switch (groupId) {
      case "trade":
        return r.execution.primary ? `主力: ${r.execution.primary.provider_name}` : "未设主力通道";
      case "market":
        return r.market_data.chain[0] ? `主源: ${r.market_data.chain[0].provider_name}` : "内置 K线 + 东财";
      case "feed":
        return r.intelligence.sources.length > 0
          ? `${r.intelligence.sources.length} 路并行 (${r.intelligence.sources[0].provider_name})`
          : "默认公开热点";
      case "notify":
        return r.notification.channels.length > 0 ? `${r.notification.channels.length} 通道已激活` : "未绑告警群";
      case "model":
        return r.llm.routes.primary
          ? `主力: ${r.llm.routes.primary.instance_name || r.llm.routes.primary.provider_name}`
          : "未配置模型";
      default:
        return "按优先级调度";
    }
  };

  const openRouteTarget = (targetGroup: string, item?: ProviderRoutingItem | null) => {
    switchGroup(targetGroup);
    if (item) {
      const schema = findProviderSchema(item.category, item.provider_name);
      if (schema) setEditingSchema(schema);
    }
  };

  return (
    <div className="w-full space-y-5 px-5 py-5 pb-28 xl:px-7 2xl:px-8">
      <PageHeader
        eyebrow="CONNECTIONS STUDIO · 精选权威数据源"
        title="连接与多资产数据源"
        subtitle="仅保留必要与权威的主流连接：选 1 个 AI 模型即可开箱，行情 / 快讯 / 链上免密钥源默认可用，实盘与推送按需接入。"
        trailing={
          <div className="flex flex-wrap items-center gap-2">
            <VoltButton
              size="sm"
              variant="secondary"
              icon={<Cpu className="size-3.5" />}
              disabled={detectLocal.isPending}
              onClick={() => {
                detectLocal.mutate(undefined, {
                  onSuccess: (res) => {
                    setBannerMsg(
                      res.total === 0
                        ? "未检测到本机运行中的 Ollama / 本地 AI 网关 / Freqtrade / miniQMT 服务。"
                        : `发现 ${res.total} 个本机运行服务，可直接一键绑定。`,
                    );
                  },
                  onError: (err) => setBannerMsg(explain(err)),
                });
              }}
            >
              {detectLocal.isPending ? "探测中…" : "探测本机服务"}
            </VoltButton>
            <VoltButton
              size="sm"
              variant="primary"
              icon={<FileCode2 className="size-3.5" />}
              onClick={() => setShowBulkModal(true)}
            >
              批量导入 .env
            </VoltButton>
          </div>
        }
      />

      {/* Interactive Live Routing Strip */}
      {routingQ.data && (
        <VoltCard className="p-3.5">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 px-1">
            <div className="flex items-center gap-2 font-mono text-[11px] font-semibold text-text">
              <GitBranch className="size-3.5 text-accent-text" />
              <span>多源智能路由与分配总览</span>
            </div>
            <span className="font-mono text-[11px] text-text-3">点击任意槽位直达对应分组配置</span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
            <RouteSlotButton
              label="交易主力路由"
              value={
                routingQ.data.execution.primary
                  ? `${routingQ.data.execution.primary.provider_name}${routingQ.data.execution.primary.priority != null ? ` · P${routingQ.data.execution.primary.priority}` : ""}`
                  : "未绑定实盘/模拟"
              }
              active={Boolean(routingQ.data.execution.primary)}
              onClick={() => openRouteTarget("trade", routingQ.data.execution.primary)}
            />
            <RouteSlotButton
              label="行情瀑布主备"
              value={
                routingQ.data.market_data.chain.length > 0
                  ? routingQ.data.market_data.chain.slice(0, 2).map((i) => i.provider_name).join(" → ")
                  : "内置 K 线 + 东财"
              }
              active={routingQ.data.market_data.chain.length > 0}
              onClick={() => openRouteTarget("market", routingQ.data.market_data.chain[0])}
            />
            <RouteSlotButton
              label="AI 大模型分工"
              value={
                routingQ.data.llm.routes.primary
                  ? `${routingQ.data.llm.routes.primary.instance_name || routingQ.data.llm.routes.primary.provider_name}${routingQ.data.llm.routes.fallback ? ` / 备:${routingQ.data.llm.routes.fallback.instance_name || routingQ.data.llm.routes.fallback.provider_name}` : ""}`
                  : "尚未绑定模型"
              }
              active={Boolean(routingQ.data.llm.routes.primary)}
              onClick={() => openRouteTarget("model", routingQ.data.llm.routes.primary)}
            />
            <RouteSlotButton
              label="情报并行聚合"
              value={
                routingQ.data.intelligence.sources.length > 0
                  ? `${routingQ.data.intelligence.sources.length} 路 (${routingQ.data.intelligence.sources.slice(0, 2).map((i) => i.provider_name).join(", ")})`
                  : "财联社 / 公开热点"
              }
              active={routingQ.data.intelligence.sources.length > 0}
              onClick={() => openRouteTarget("feed", routingQ.data.intelligence.sources[0])}
            />
            <RouteSlotButton
              label="告警并发广播"
              value={
                routingQ.data.notification.channels.length > 0
                  ? `${routingQ.data.notification.channels.length} 通道 (${routingQ.data.notification.channels.slice(0, 2).map((i) => i.provider_name).join(", ")})`
                  : "暂未绑定告警群"
              }
              active={routingQ.data.notification.channels.length > 0}
              onClick={() => openRouteTarget("notify", routingQ.data.notification.channels[0])}
            />
          </div>
        </VoltCard>
      )}

      {(bannerMsg || (detectLocal.data?.detected?.length ?? 0) > 0) && (
        <div className="rounded-2xl border border-accent/25 bg-accent-soft/45 px-4 py-3 text-[12px]">
          {bannerMsg && <p className="font-mono text-text">{bannerMsg}</p>}
          {(detectLocal.data?.detected?.length ?? 0) > 0 && (
            <div className="mt-2.5 flex flex-wrap gap-2.5">
              {detectLocal.data!.detected.map((item) => (
                <div
                  key={`${item.provider_name}:${item.endpoint}`}
                  className="flex items-center gap-2.5 rounded-xl border border-border bg-card px-3 py-2 shadow-card"
                >
                  <span className="size-2 rounded-full bg-bull" />
                  <span className="font-mono text-[11.5px] font-semibold text-text">{item.label}</span>
                  <span className="font-mono text-[11px] text-text-3">{item.endpoint}</span>
                  {(item.category === "llm" || item.provider_name === "qmt_bridge" || item.provider_name === "futu") && (
                    <VoltButton
                      size="sm"
                      variant="primary"
                      disabled={createProvider.isPending}
                      onClick={() => {
                        createProvider.mutate(
                          {
                            category: item.category,
                            provider_name: item.provider_name,
                            ...(item.category === "llm" ? { instance_name: item.provider_name } : {}),
                            enabled: true,
                            config:
                              item.category === "llm"
                                ? { base_url: item.endpoint, model: item.suggested_model || "default" }
                                : item.provider_name === "futu"
                                ? { mode: "simulate", opend_host: "127.0.0.1", opend_port: 11111 }
                                : { base_url: item.endpoint },
                          },
                          {
                            onSuccess: () =>
                              setBannerMsg(
                                item.category === "llm"
                                  ? `已自动绑定 ${item.label} (${item.suggested_model || "default"})。`
                                  : `已自动绑定 ${item.label} (${item.endpoint})。`,
                              ),
                            onError: (err) => setBannerMsg(explain(err)),
                          },
                        );
                      }}
                    >
                      一键绑定
                    </VoltButton>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Horizontal Category Strip (No double-sidebar clutter) */}
      <div
        role="tablist"
        aria-label="连接分组"
        className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6"
      >
        {CONNECTION_GROUPS.map((item) => {
          const Icon = GROUP_ICONS[item.id] ?? Zap;
          const active = item.id === group;
          const schemasInGroup = catalogSchemas.filter((s) => item.categories.includes(s.category));
          const count = schemasInGroup.filter((s) => isConfiguredRow(s, rowsFor(s, rows)[0])).length;
          const total = schemasInGroup.length;
          const pct = total > 0 ? Math.round((count / total) * 100) : 0;

          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => switchGroup(item.id)}
              className={cn(
                "flex flex-col gap-1.5 rounded-xl border px-3.5 py-2.5 text-left transition-all",
                active
                  ? "border-accent/45 bg-card text-text shadow-card ring-1 ring-accent/20"
                  : "border-border bg-card/70 text-text-2 hover:border-border-hover hover:bg-card",
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[13px] font-semibold">
                  <Icon className={cn("size-3.5 shrink-0", active ? "text-accent-text" : "text-text-3")} />
                  <span className="truncate">{item.label}</span>
                </span>
                <span
                  className={cn(
                    "tnum rounded-full px-1.5 py-0.5 font-mono text-[11px]",
                    count > 0 ? "bg-bull-soft font-semibold text-bull" : "bg-surface text-text-3",
                  )}
                >
                  {count}/{total}
                </span>
              </div>
              <span className="truncate font-mono text-[11px] text-text-3">{groupRouteHint(item.id)}</span>
              <div className="h-1 w-full overflow-hidden rounded-full bg-surface">
                <div
                  className={cn("h-full rounded-full transition-all duration-300", active ? "bg-accent" : "bg-text-3/35")}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </button>
          );
        })}
      </div>

      {/* Full-Width Workspace Grid */}
      <section className="min-w-0 space-y-4">
        {/* Sub-header Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-card px-4 py-3 shadow-card">
          <p className="min-w-0 flex-1 text-[12.5px] leading-5 text-text-2">
            {GROUP_BENEFITS[group] ?? "按类别统一接入对应外部数据源。"}
          </p>
          <div className="flex flex-wrap items-center gap-2.5">
            <SpringPillTabs
              size="sm"
              value={statusFilter}
              onChange={(v) => setStatusFilter(v)}
              items={[
                { id: "all" as const, label: "全部" },
                { id: "configured" as const, label: "已配置" },
                { id: "unconfigured" as const, label: "未配置" },
              ]}
            />
            <label className="relative flex items-center">
              <Search className="pointer-events-none absolute left-2.5 size-3.5 text-text-3" />
              <input
                type="search"
                name="provider-filter"
                autoComplete="off"
                data-lpignore="true"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="筛选名称…"
                className="w-[180px] rounded-full border border-border bg-surface py-1.5 pl-8 pr-3 font-mono text-[12px] text-text transition focus:border-accent/60"
              />
            </label>
          </div>
        </div>

        {isError && (
          <p className="rounded-xl border border-bear/30 bg-bear-soft px-4 py-2.5 font-mono text-[12px] text-bear">
            已保存的连接列表暂时未能读取，请确认后端服务正在运行。
          </p>
        )}

        {visible.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-border bg-card/50 py-14 text-center">
            <Sparkles className="size-6 text-text-3" />
            <p className="mt-2 font-mono text-[12.5px] text-text-2">当前筛选条件下没有匹配的连接项。</p>
            {(query || statusFilter !== "all") && (
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setStatusFilter("all");
                }}
                className="mt-2 font-mono text-[11.5px] text-accent-text hover:underline"
              >
                重置筛选条件
              </button>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
            {visible.map((schema) => {
              const key = `${schema.category}/${schema.name}`;
              return (
                <ConnectionCard
                  key={key}
                  schema={schema}
                  providers={rows}
                  notice={cardNotice[key] ?? ""}
                  onNotice={(msg) => setCardNotice((prev) => ({ ...prev, [key]: msg }))}
                  onOpen={() => setEditingSchema(schema)}
                />
              );
            })}
          </div>
        )}
      </section>

      {editingSchema && (
        <ProviderConfigDrawer
          key={`${editingSchema.category}/${editingSchema.name}`}
          schema={editingSchema}
          providers={rows}
          egressIp={egressInfo.egress_ip}
          isPlatformAdmin={egressInfo.is_platform_admin}
          onClose={() => setEditingSchema(null)}
          onNotice={(key, msg) => setCardNotice((prev) => ({ ...prev, [key]: msg }))}
        />
      )}

      {showBulkModal && (
        <BulkImportModal
          onClose={() => setShowBulkModal(false)}
          onImported={(msg) => setBannerMsg(msg)}
        />
      )}
    </div>
  );
}

function RouteSlotButton({
  label,
  value,
  active,
  onClick,
}: {
  label: string;
  value: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "group flex flex-col justify-between rounded-xl border px-3 py-2 text-left transition",
        active
          ? "border-accent/30 bg-surface hover:border-accent/60"
          : "border-border/80 bg-surface/60 hover:border-border-hover",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] text-text-3">{label}</span>
        <span className={cn("size-1.5 rounded-full", active ? "bg-bull" : "bg-text-3/40")} />
      </div>
      <div className="mt-1 truncate font-mono text-[11.5px] font-medium text-text group-hover:text-accent-text">
        {value}
      </div>
    </button>
  );
}

function ConnectionCard({
  schema,
  providers,
  notice,
  onNotice,
  onOpen,
}: {
  schema: ProviderSchema;
  providers: AdminProvider[];
  notice: string;
  onNotice: (msg: string) => void;
  onOpen: () => void;
}) {
  const test = useTestProvider();
  const setPrimary = useSetPrimaryProvider();
  const matches = rowsFor(schema, providers);
  const existing = matches[0];
  const prior = configOf(existing);
  const modeValue: "demo" | "live" = prior.mode === "live" ? "live" : "demo";
  const binance = schema.category === "cex" && schema.name === "binance";
  const meta = CONNECTION_META[`${schema.category}/${schema.name}`];
  const href = binance
    ? modeValue === "demo"
      ? "https://demo.binance.com/en/my/settings/api-management"
      : "https://www.binance.com/zh-CN/my/settings/api-management"
    : meta?.href;
  const hrefLabel = binance
    ? modeValue === "demo"
      ? "模拟盘密钥"
      : "主站密钥"
    : meta?.hrefLabel;
  const purpose = meta?.purpose ?? FALLBACK_PURPOSE[schema.category] ?? "保存后供对应模块读取。";
  const badge = statusBadge(schema, existing, matches.length);
  const chip = summaryChip(schema, existing);
  const configured = badge.text === "已配置" || badge.text === "默认就绪";
  const isBuiltInReady = badge.text === "默认就绪";
  const isZeroKey = schema.credentialFields.length === 0;
  const isPrimary = Boolean(existing?.is_active);
  const latency = existing?.latency_ms != null ? Number(existing.latency_ms) : null;

  async function runTest() {
    if (existing?.id == null) return;
    try {
      const result = (await test.mutateAsync(Number(existing.id))) as {
        success?: boolean;
        error?: string | null;
        status?: string;
        latency_ms?: number | null;
      };
      onNotice(
        result.success
          ? `连接可用${result.latency_ms != null ? ` · ${result.latency_ms} ms` : ""}`
          : `测试未通过：${result.error || result.status || "未知原因"}`,
      );
    } catch (err) {
      onNotice(explain(err));
    }
  }

  return (
    <VoltCard
      className={cn(
        "h-full p-4 transition-all hover:border-border-hover",
        isPrimary
          ? "border-accent/45 ring-1 ring-accent/20"
          : configured
          ? "border-bull/35"
          : "border-border",
      )}
    >
      <article
        role="button"
        tabIndex={0}
        onClick={onOpen}
        onKeyDown={(e) => {
          if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            onOpen();
          }
        }}
        className="flex h-full cursor-pointer flex-col justify-between gap-3.5 rounded-xl"
      >
        <div className="min-w-0">
          <div className="flex items-start justify-between gap-2.5">
            <div className="flex min-w-0 items-center gap-2.5">
              <div
                className={cn(
                  "flex size-9 shrink-0 items-center justify-center rounded-xl border font-mono text-[11px] font-bold tracking-wider",
                  isPrimary
                    ? "border-accent/45 bg-accent-soft text-accent-text"
                    : configured
                    ? "border-bull/35 bg-bull-soft text-bull"
                    : "border-border bg-surface text-text-2",
                )}
              >
                {schemaMonogram(schema.name, schema.label)}
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <h3 className="truncate text-[14.5px] font-semibold text-text">{schema.label}</h3>
                  <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-3">
                    {CATEGORY_LABELS[schema.category] ?? schema.category}
                  </span>
                  {schema.badge && (
                    <span
                      className={cn(
                        "rounded px-1.5 py-0.5 font-mono text-[10.5px] font-medium",
                        schema.badge.tone === "recommended"
                          ? "border border-accent/35 bg-accent-soft text-accent-text"
                          : schema.badge.tone === "free"
                          ? "border border-bull/30 bg-bull-soft text-bull"
                          : "border border-border bg-surface text-text-2",
                      )}
                    >
                      {schema.badge.text}
                    </span>
                  )}
                  {schema.legacy && (
                    <span className="rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[10.5px] text-text-3">
                      已保留扩展
                    </span>
                  )}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  {isPrimary && (
                    <span className="rounded-full border border-accent/35 bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                      主力
                    </span>
                  )}
                  {existing != null && Number(existing.priority ?? 0) > 0 && (
                    <span className="tnum rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-2">
                      P{Number(existing.priority)}
                    </span>
                  )}
                  {chip && (
                    <span className="max-w-[140px] truncate rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-2">
                      {chip}
                    </span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex shrink-0 flex-col items-end gap-1">
              <span
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[11px] font-medium",
                  configured
                    ? "border-bull/30 bg-bull-soft text-bull"
                    : "border-border bg-surface text-text-3",
                )}
              >
                <span
                  className={cn(
                    "size-1.5 rounded-full",
                    configured ? "bg-bull" : existing?.enabled === false ? "bg-text-3" : "bg-warn",
                  )}
                />
                {badge.text}
              </span>
              {latency != null && latency >= 0 && (
                <span className="tnum font-mono text-[11px] text-text-3">{latency}ms</span>
              )}
            </div>
          </div>

          <p className="mt-3 line-clamp-2 text-[12.5px] leading-5 text-text-2">{purpose}</p>

          {existing?.last_error != null && String(existing.last_error) !== "" && (
            <p className="mt-1.5 line-clamp-1 font-mono text-[11px] text-bear">
              {String(existing.last_error)}
            </p>
          )}
        </div>

        <div
          onClick={(e) => e.stopPropagation()}
          className="flex flex-wrap items-center justify-between gap-2 border-t border-border/80 pt-3"
        >
          <div className="min-w-0">
            {href && hrefLabel ? (
              <a
                href={href}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1 font-mono text-[11px] text-text-2 transition hover:border-accent/40 hover:text-text"
              >
                <span className="truncate">{hrefLabel}</span>
                <ExternalLink className="size-3 shrink-0" />
              </a>
            ) : (
              <span className="font-mono text-[11px] text-text-3">
                {isZeroKey ? "免密钥 · 权威公开源" : "本地密钥加密托管"}
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            {existing?.id != null && existing.enabled !== false && !existing.is_active && (
              <VoltButton
                size="sm"
                variant="secondary"
                disabled={setPrimary.isPending}
                onClick={() => {
                  setPrimary.mutate(Number(existing.id), {
                    onSuccess: () => onNotice("已设为该类别主力通道。"),
                    onError: (err) => onNotice(explain(err)),
                  });
                }}
              >
                设为主力
              </VoltButton>
            )}
            {existing?.id != null && (
              <VoltButton
                size="sm"
                variant="secondary"
                disabled={test.isPending}
                onClick={() => void runTest()}
              >
                {test.isPending ? "测速…" : "测试"}
              </VoltButton>
            )}
            <VoltButton
              size="sm"
              variant="secondary"
              onClick={onOpen}
              className={!existing && !isBuiltInReady ? "border-border-hover text-text hover:border-accent/55 hover:text-accent-text" : undefined}
            >
              {existing ? "管理" : isBuiltInReady ? "自定义" : isZeroKey ? "启用" : "接入"}
            </VoltButton>
          </div>
        </div>
        {notice && <p className="font-mono text-[11px] text-accent-text">{notice}</p>}
      </article>
    </VoltCard>
  );
}

function ProviderConfigDrawer({
  schema,
  providers,
  egressIp,
  isPlatformAdmin,
  onClose,
  onNotice,
}: {
  schema: ProviderSchema;
  providers: AdminProvider[];
  egressIp?: string | null;
  isPlatformAdmin?: boolean;
  onClose: () => void;
  onNotice: (key: string, msg: string) => void;
}) {
  const create = useCreateProvider();
  const update = useUpdateProvider();
  const remove = useDeleteProvider();
  const toggle = useToggleProvider();
  const test = useTestProvider();
  const setPrimary = useSetPrimaryProvider();
  const deployOpenD = useDeployFutuOpenD();
  const futuOAuthStart = useFutuOAuthStart();
  const futuOAuthRefresh = useFutuOAuthRefresh();
  const fetchModels = useFetchLLMModels();
  const [opendStatusMsg, setOpendStatusMsg] = useState("");
  const [discoveredModels, setDiscoveredModels] = useState<LLMModelOption[]>([]);
  const [discoveredGroups, setDiscoveredGroups] = useState<string[]>([]);
  const [modelSearch, setModelSearch] = useState("");
  const [modelsHint, setModelsHint] = useState("");
  const autoFetchedKeyRef = useRef<string>("");
  const lastFetchedApiKeyRef = useRef<string>("");

  const schemaKey = `${schema.category}/${schema.name}`;
  const matches = rowsFor(schema, providers);
  const initialDraft = loadDraft(schemaKey);
  const [instanceDraft, setInstanceDraft] = useState<string | null>(() => initialDraft?.instanceDraft ?? null);
  const [mode, setMode] = useState<"demo" | "live" | null>(() => initialDraft?.mode ?? null);
  const [message, setMessage] = useState(() => (initialDraft ? "已恢复上次未保存的草稿（不含密钥原文）。" : ""));
  const [confirmDelete, setConfirmDelete] = useState(false);

  const defaultInstance = String(matches[0]?.instance_name ?? schema.name);
  const instanceName = instanceDraft ?? defaultInstance;
  const resolvedName = instanceName.trim() || schema.name;
  const existing =
    schema.category === "llm"
      ? matches.find((row) => String(row.instance_name) === resolvedName)
      : matches[0];
  const prior = configOf(existing);

  const [priorityVal, setPriorityVal] = useState<number>(() =>
    existing?.priority != null ? Number(existing.priority) : 0,
  );
  const [routingRole, setRoutingRole] = useState<string>(() =>
    typeof prior.routing_role === "string" && prior.routing_role ? prior.routing_role : "default",
  );

  const initialDefaults = useMemo(() => {
    const d: Record<string, string> = {};
    for (const field of schema.configFields) {
      const current = prior[field.key];
      d[field.key] = current != null && current !== "" ? String(current) : (field.defaultValue ?? "");
    }
    return d;
  }, [schema.configFields, prior]);

  const [values, setValues] = useState<Record<string, string>>(() => {
    const next: Record<string, string> = {};
    for (const field of schema.configFields) {
      const drafted = initialDraft?.values?.[field.key];
      next[field.key] = drafted != null && drafted !== "" ? drafted : (initialDefaults[field.key] ?? "");
    }
    return next;
  });

  useEffect(() => {
    const changed =
      instanceDraft !== null ||
      mode !== null ||
      schema.configFields.some((f) => (values[f.key] ?? "") !== (initialDefaults[f.key] ?? ""));
    if (!changed) return;
    const nonSecret: Record<string, string> = {};
    for (const field of schema.configFields) {
      if (values[field.key] != null) nonSecret[field.key] = values[field.key];
    }
    saveDraft(schemaKey, { values: nonSecret, instanceDraft, mode });
  }, [schemaKey, schema.configFields, values, instanceDraft, mode, initialDefaults]);

  const modeValue: "demo" | "live" = mode ?? (prior.mode === "live" || prior.mode === "real" ? "live" : "demo");
  const binance = schema.category === "cex" && schema.name === "binance";
  const alpaca = schema.category === "cex" && schema.name === "alpaca";
  const futu = schema.category === "cex" && schema.name === "futu";
  const isPacky = schema.category === "llm" && schema.name === "packyapi";
  const supportsModelDiscovery =
    schema.category === "llm" && schema.name !== "anthropic" && schema.name !== "gemini";
  const busy =
    create.isPending ||
    update.isPending ||
    remove.isPending ||
    toggle.isPending ||
    test.isPending;

  const filteredModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    if (!q) return discoveredModels.slice(0, 60);
    return discoveredModels
      .filter((m) => `${m.id} ${m.name} ${(m.groups ?? []).join(" ")}`.toLowerCase().includes(q))
      .slice(0, 60);
  }, [discoveredModels, modelSearch]);

  const handleFetchModels = () => {
    setModelsHint("");
    fetchModels.mutate(
      {
        provider_id: existing?.id != null ? Number(existing.id) : undefined,
        provider_name: schema.name,
        base_url: values.base_url || undefined,
        api_key: values.api_key || undefined,
      },
      {
        onSuccess: (res) => {
          setDiscoveredModels(res.models ?? []);
          if (res.groups?.length) setDiscoveredGroups(res.groups);
          if (res.models?.length) {
            setModelsHint(`已拉取 ${res.total} 个可用模型${res.source === "pricing_catalog" ? "（来自定价目录）" : ""}，点击下方模型即可一键填入`);
            if (!values.model && res.recommended_default) {
              setValues((prev) => ({ ...prev, model: res.recommended_default }));
            }
          } else {
            setModelsHint(res.warning || "暂未拉取到模型列表，请检查 Base URL 或先填写 API Key / 登录账号");
          }
        },
        onError: (err) => setModelsHint(`拉取失败：${explain(err)}`),
      },
    );
  };

  // 粘贴 sk-... API Key 后自动静默拉取可用模型（无需额外点击按钮）
  useEffect(() => {
    if (!supportsModelDiscovery) return;
    const key = (values.api_key || "").trim();
    if (key.length < 16 || key === lastFetchedApiKeyRef.current) return;
    const timer = window.setTimeout(() => {
      lastFetchedApiKeyRef.current = key;
      fetchModels.mutate(
        {
          provider_name: schema.name,
          base_url: values.base_url || undefined,
          api_key: key,
        },
        {
          onSuccess: (res) => {
            if (res.models?.length) {
              setDiscoveredModels(res.models);
              if (res.groups?.length) setDiscoveredGroups(res.groups);
              setModelsHint(`已自动拉取 ${res.total} 个可用模型，直接点击下方模型切换`);
              if (!values.model && res.recommended_default) {
                setValues((prev) => ({ ...prev, model: res.recommended_default }));
              }
            }
          },
        },
      );
    }, 650);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [supportsModelDiscovery, schema.name, values.api_key, values.base_url]);

  // 自动为已配置的 OpenRouter / PackyAPI 拉取一次实时模型列表（每个抽屉实例只触发一次）
  useEffect(() => {
    if (!supportsModelDiscovery) return;
    if (schema.name !== "openrouter" && schema.name !== "packyapi") return;
    if (!existing?.id && schema.name !== "openrouter") return;
    const fetchKey = `${schemaKey}:${existing?.id ?? "new"}`;
    if (autoFetchedKeyRef.current === fetchKey || discoveredModels.length > 0) return;
    autoFetchedKeyRef.current = fetchKey;
    fetchModels.mutate(
      {
        provider_id: existing?.id != null ? Number(existing.id) : undefined,
        provider_name: schema.name,
        base_url: initialDefaults.base_url || undefined,
      },
      {
        onSuccess: (res) => {
          if (res.models?.length) {
            setDiscoveredModels(res.models);
            if (res.groups?.length) setDiscoveredGroups(res.groups);
          }
        },
      },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [schemaKey, existing?.id]);

  async function save() {
    const modeArg = binance ? modeValue : alpaca || futu ? (modeValue === "live" ? "live" : "demo") : null;
    const config = buildConfig(schema, values, prior, modeArg);
    if (alpaca) config.mode = modeValue === "live" ? "live" : "paper";
    if (futu) config.mode = modeValue === "live" ? "real" : "simulate";
    if (schema.category === "llm") config.routing_role = routingRole;

    const creds = buildCredentials(schema, values);
    const missingCreds = schema.credentialFields.filter((field) => field.required && !creds?.[field.key]);
    const missingConfig = schema.configFields.filter(
      (field) => field.required && field.type !== "boolean" && (config[field.key] == null || config[field.key] === ""),
    );
    if (missingConfig.length > 0) {
      setMessage(`请先填写${missingConfig.map((field) => field.label).join("、")}。`);
      return;
    }
    if (!existing && missingCreds.length > 0) {
      setMessage(`请先填写${missingCreds.map((field) => field.label).join("、")}。`);
      return;
    }
    if (existing && creds && missingCreds.length > 0) {
      setMessage("更换密钥时，必填项需一并填写；若不改密钥请全部留空。");
      return;
    }

    const body: Record<string, unknown> = {
      category: schema.category,
      provider_name: schema.name,
      enabled: true,
      priority: Math.min(Math.max(Math.round(priorityVal), 0), 10000),
      config,
    };
    if (schema.category === "llm") body.instance_name = resolvedName;
    if (creds) body.credentials = creds;

    try {
      if (existing?.id != null) {
        await update.mutateAsync({ id: Number(existing.id), ...body });
      } else {
        await create.mutateAsync(body);
      }
      setValues((prev) => {
        const cleared = { ...prev };
        for (const field of schema.credentialFields) delete cleared[field.key];
        return cleared;
      });
      clearDraft(schemaKey);
      onNotice(schemaKey, "已保存。密钥不会再显示。");
      onClose();
    } catch (err) {
      setMessage(explain(err));
    }
  }

  return (
    <ObsidianDrawer
      open
      onClose={() => {
        setConfirmDelete(false);
        onClose();
      }}
      maxWidth="max-w-[560px]"
      eyebrow={`CONNECTION STUDIO · ${CATEGORY_LABELS[schema.category] ?? schema.category}`}
      title={`${schema.label} 接入与路由配置`}
      subtitle="密钥仅在保存时使用 Per-Tenant Fernet 加密入库，后续不再回显明文。"
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {existing?.id != null && !confirmDelete && (
              <VoltButton size="sm" variant="ghost" icon={<Trash2 className="size-3.5" />} onClick={() => setConfirmDelete(true)}>
                删除
              </VoltButton>
            )}
            {existing?.id != null && confirmDelete && (
              <VoltButton
                size="sm"
                variant="danger"
                disabled={busy}
                onClick={async () => {
                  try {
                    await remove.mutateAsync(Number(existing.id));
                    clearDraft(schemaKey);
                    onNotice(schemaKey, "已移除配置。");
                    setConfirmDelete(false);
                    onClose();
                  } catch (err) {
                    setMessage(explain(err));
                  }
                }}
              >
                确认删除
              </VoltButton>
            )}
            {existing?.id != null && (
              <VoltButton
                size="sm"
                variant="secondary"
                icon={<Activity className="size-3.5" />}
                disabled={busy}
                onClick={async () => {
                  try {
                    const res = (await test.mutateAsync(Number(existing.id))) as {
                      success?: boolean;
                      error?: string | null;
                      latency_ms?: number | null;
                    };
                    setMessage(
                      res.success
                        ? `连通测试通过${res.latency_ms != null ? `（延迟 ${res.latency_ms} ms）` : ""}`
                        : `测试失败：${res.error || "未知错误"}`,
                    );
                  } catch (err) {
                    setMessage(explain(err));
                  }
                }}
              >
                测速
              </VoltButton>
            )}
          </div>
          <div className="flex items-center gap-2">
            <VoltButton size="sm" variant="secondary" onClick={onClose}>
              取消
            </VoltButton>
            <VoltButton size="sm" variant="primary" disabled={busy} onClick={() => void save()}>
              {busy ? "处理中…" : "保存配置"}
            </VoltButton>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        {/* Status & Controls Capsule */}
        {existing?.id != null && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-4 py-3">
            <div className="flex items-center gap-2.5">
              <CheckCircle2 className={cn("size-4", existing.enabled !== false ? "text-bull" : "text-text-3")} />
              <div>
                <div className="font-mono text-[12px] font-semibold text-text">
                  {existing.enabled === false ? "已停用" : existing.is_active ? "当前主力通道" : "已启用 · 备选通道"}
                </div>
                <div className="font-mono text-[11px] text-text-3">
                  状态 {formatStatusCn(existing.status)}
                  {existing.latency_ms != null ? ` · 延迟 ${Number(existing.latency_ms)} ms` : ""}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-3">
              {existing.enabled !== false && !existing.is_active && (
                <VoltButton
                  size="sm"
                  variant="secondary"
                  onClick={() =>
                    setPrimary.mutate(Number(existing.id), {
                      onSuccess: () => setMessage("已设为该类别主力通道。"),
                      onError: (err) => setMessage(explain(err)),
                    })
                  }
                >
                  设为主力
                </VoltButton>
              )}
              <FlatToggle
                checked={existing.enabled !== false}
                onChange={() => toggle.mutate({ id: Number(existing.id), enable: existing.enabled === false })}
                ariaLabel="启用该连接"
              />
            </div>
          </div>
        )}

        {schema.category === "llm" && schema.name === "openrouter" && (
          <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-accent/35 bg-accent-soft/60 px-4 py-3">
            <span className="text-[12.5px] text-accent-text">免手动复制 Key：授权 OpenRouter 后自动回填并拉取全量模型</span>
            <VoltButton size="sm" variant="primary" icon={<KeyRound className="size-3.5" />} onClick={() => void startOpenRouterOAuth()}>
              一键授权登录 OpenRouter
            </VoltButton>
          </div>
        )}

        {isPacky && (
          <div className="space-y-3 rounded-xl border border-accent/35 bg-accent-soft/50 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="flex items-center gap-1.5 font-mono text-[11.5px] font-semibold text-accent-text">
                  <Sparkles className="size-3.5" />
                  <span>PackyAPI 极速接入 · 贴令牌自动拉取全量模型</span>
                </div>
                <p className="mt-0.5 text-[11.5px] text-text-2">
                  PackyAPI 控制台启用了 Cloudflare 人机保护（仅支持网页取令牌）。在控制台复制一次 <code className="font-mono text-text">sk-...</code> 粘贴到下方，将自动拉取可用模型与分组。
                </p>
              </div>
              <div className="flex items-center gap-2">
                <a
                  href="https://docs.packyapi.ai"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-mono text-[11px] text-text-2 hover:text-text"
                >
                  文档
                  <ExternalLink className="size-3" />
                </a>
                <a
                  href="https://www.packyapi.com/console/token"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-full border border-accent/40 bg-card px-2.5 py-1 font-mono text-[11px] font-semibold text-accent-text hover:bg-accent-soft"
                >
                  去取令牌
                  <ExternalLink className="size-3" />
                </a>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-mono text-[10.5px] text-text-3">线路预设：</span>
              {[
                { label: "AI 线路 packyapi.ai（推荐）", url: "https://www.packyapi.ai/v1" },
                { label: "CF 加速 cf.api.fan", url: "https://cf.api.fan/v1" },
                { label: "主站 packyapi.com", url: "https://www.packyapi.com/v1" },
                { label: "Codex 包月站", url: "https://codex.packycode.com/v1" },
              ].map((preset) => (
                <button
                  key={preset.url}
                  type="button"
                  onClick={() => setValues((prev) => ({ ...prev, base_url: preset.url }))}
                  className={cn(
                    "rounded-full border px-2.5 py-0.5 font-mono text-[10.5px] transition",
                    (values.base_url || "").replace(/\/$/, "") === preset.url
                      ? "border-accent bg-card font-semibold text-accent-text"
                      : "border-border bg-surface text-text-2 hover:text-text",
                  )}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {schema.category === "llm" && (
          <label className="block">
            <span className="font-mono text-[11px] text-text-3">实例名（可建多个隔离实例）</span>
            <input
              value={instanceName}
              onChange={(e) => setInstanceDraft(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 font-mono text-[13px] text-text focus:border-accent/60"
            />
            {matches.length > 1 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {matches.map((row) => (
                  <button
                    key={String(row.id)}
                    type="button"
                    onClick={() => setInstanceDraft(String(row.instance_name ?? resolvedName))}
                    className={cn(
                      "rounded-md border px-2 py-1 font-mono text-[11px] transition",
                      String(row.instance_name) === resolvedName
                        ? "border-accent bg-accent-soft text-accent-text"
                        : "border-border text-text-2 hover:text-text",
                    )}
                  >
                    {String(row.instance_name ?? schema.name)}
                  </button>
                ))}
              </div>
            )}
          </label>
        )}

        {(binance || alpaca || futu) && (
          <div>
            <span className="mb-1.5 block font-mono text-[11px] text-text-3">接入环境</span>
            <SpringPillTabs
              size="sm"
              value={modeValue}
              onChange={(v) => setMode(v)}
              items={[
                {
                  id: "demo" as const,
                  label: alpaca ? "Paper 美股模拟" : futu ? "模拟盘 (SIMULATE)" : "Demo 模拟",
                },
                { id: "live" as const, label: futu ? "实盘 (REAL)" : "主站实盘" },
              ]}
            />
          </div>
        )}

        {schema.category === "cex" && !alpaca && !futu && (
          <div className="space-y-2 rounded-xl border border-accent/30 bg-accent-soft/25 p-3.5 text-[11.5px]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono font-semibold text-accent-text">
                交易所 API 安全接入指南（仅开读取/现货/合约，严禁勾选提币）
              </span>
              {egressIp && (
                <button
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(egressIp)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-accent/40 bg-card px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text hover:bg-accent-soft"
                  title="点击复制服务器固定出口 IP，粘贴到交易所 IP 白名单"
                >
                  出口 IP：{egressIp} · 复制
                </button>
              )}
            </div>
            <p className="text-text-2">
              建议在交易所 API 管理页开启「限制仅信任 IP 访问」并填入上方出口 IP，即可安全直连模拟或实盘。
            </p>
          </div>
        )}

        {futu && (
          <div className="space-y-3">
            {/* Primary Cloud OAuth 2.1 PKCE Card — Zero OpenD, available for ALL users */}
            <div className="space-y-2.5 rounded-xl border border-accent/40 bg-accent-soft/50 p-4">
              <div className="flex flex-wrap items-start justify-between gap-2.5">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 font-mono text-[11.5px] font-semibold text-accent-text">
                    <KeyRound className="size-3.5" />
                    <span>富途牛牛 OAuth 2.1 一键登录（免 OpenD · 官方 MCP）</span>
                  </div>
                  <p className="mt-0.5 text-[11.5px] leading-relaxed text-text-2">
                    采用富途官方 OAuth 2.1 PKCE + 云端 MCP（<code className="font-mono text-text">https://mcp.futunn.com/mcp</code>），无需部署 OpenD 进程；授权后自动加密保存令牌并接入 130+ 港/美/A 股行情与交易工具。
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  {existing && (
                    <VoltButton
                      size="sm"
                      variant="secondary"
                      disabled={futuOAuthRefresh.isPending}
                      onClick={() => {
                        setOpendStatusMsg("");
                        futuOAuthRefresh.mutate(undefined, {
                          onSuccess: (res) =>
                            setOpendStatusMsg(`富途 OAuth 令牌已刷新（有效期 ${Math.round((res.expires_in || 3600) / 60)} 分钟）`),
                          onError: (err) => setOpendStatusMsg(explain(err)),
                        });
                      }}
                    >
                      {futuOAuthRefresh.isPending ? "刷新中…" : "刷新授权"}
                    </VoltButton>
                  )}
                  <VoltButton
                    size="sm"
                    variant="primary"
                    icon={<KeyRound className="size-3.5" />}
                    disabled={futuOAuthStart.isPending}
                    onClick={() => {
                      setOpendStatusMsg("");
                      const redirectUri = `${window.location.origin}/settings?tab=connections&group=trade&futu_oauth=1`;
                      futuOAuthStart.mutate(
                        { redirect_uri: redirectUri, scope: "quote:read trade:read trade:write" },
                        {
                          onSuccess: (res) => {
                            sessionStorage.setItem(
                              FUTU_OAUTH_STATE_KEY,
                              JSON.stringify({
                                code_verifier: res.code_verifier,
                                client_id: res.client_id,
                                redirect_uri: res.redirect_uri,
                                state: res.state,
                                mode: values.mode || "simulate",
                                trd_market: values.trd_market || "HK",
                              }),
                            );
                            window.location.href = res.authorize_url;
                          },
                          onError: (err) => setOpendStatusMsg(`发起富途 OAuth 失败：${explain(err)}`),
                        },
                      );
                    }}
                  >
                    {futuOAuthStart.isPending ? "跳转富途授权…" : "富途 OAuth 一键登录"}
                  </VoltButton>
                </div>
              </div>
              {opendStatusMsg && <p className="font-mono text-[11px] text-accent-text">{opendStatusMsg}</p>}
            </div>

            {/* Admin-only legacy FutuOpenD Docker Deploy */}
            {isPlatformAdmin && (
              <div className="space-y-2.5 rounded-xl border border-border bg-surface/55 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold text-text-2">
                      <Terminal className="size-3.5" />
                      <span>宿主机 FutuOpenD 网关部署（仅管理员备用）</span>
                    </div>
                    <p className="mt-0.5 text-[11px] text-text-3">
                      仅当需要传统 TCP OpenD 协议（端口 11111）时使用；一般场景推荐直接使用上方 OAuth 2.1 免 OpenD 模式。
                    </p>
                  </div>
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    disabled={deployOpenD.isPending}
                    onClick={() => {
                      setOpendStatusMsg("");
                      deployOpenD.mutate(
                        {
                          login_account: values.login_account || "",
                          login_pwd_md5: values.trd_pwd_md5 || "",
                          port: Number(values.opend_port) || 11111,
                        },
                        {
                          onSuccess: (res) => setOpendStatusMsg(res.message),
                          onError: (err) => setOpendStatusMsg(explain(err)),
                        },
                      );
                    }}
                  >
                    {deployOpenD.isPending ? "检测/部署中…" : "检测 / 部署 OpenD"}
                  </VoltButton>
                </div>
                <div className="flex items-center justify-between gap-2 rounded-lg border border-border bg-card px-2.5 py-1.5 font-mono text-[11px] text-text-2">
                  <code className="truncate">docker compose -f docker-compose.futu.yml up -d futu-opend</code>
                  <button
                    type="button"
                    onClick={() => navigator.clipboard?.writeText("docker compose -f docker-compose.futu.yml up -d futu-opend")}
                    className="shrink-0 text-accent-text hover:underline"
                  >
                    复制命令
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        <div className="space-y-3 rounded-xl border border-border bg-surface/55 p-4">
          <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-text-3">
            连接参数与凭据
          </div>
          {schema.configFields
            .filter((field) => !(binance && field.key === "base_url"))
            .map((field, idx) => (
              <FieldInput
                key={field.key}
                field={field}
                autoFocus={schema.category !== "llm" && idx === 0}
                value={values[field.key] ?? ""}
                onChange={(value) => setValues((prev) => ({ ...prev, [field.key]: value }))}
              />
            ))}
          {schema.credentialFields.map((field, idx) => (
            <FieldInput
              key={field.key}
              field={field}
              autoFocus={
                schema.category !== "llm" &&
                schema.configFields.filter((f) => !(binance && f.key === "base_url")).length === 0 &&
                idx === 0
              }
              value={values[field.key] ?? ""}
              onChange={(value) => setValues((prev) => ({ ...prev, [field.key]: value }))}
            />
          ))}
          {existing && schema.credentialFields.length > 0 && (
            <p className="font-mono text-[11px] text-text-3">密钥留空则保持原加密值；更换时需填写完整必填凭据。</p>
          )}
        </div>

        {supportsModelDiscovery && (
          <div className="space-y-2.5 rounded-xl border border-border bg-surface/55 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-text-3">
                可用模型自动拉取 ({discoveredModels.length})
              </div>
              <VoltButton
                size="sm"
                variant="secondary"
                disabled={fetchModels.isPending}
                onClick={handleFetchModels}
              >
                <RefreshCw className={cn("size-3.5", fetchModels.isPending && "animate-spin")} />
                {fetchModels.isPending ? "拉取中…" : "拉取最新模型"}
              </VoltButton>
            </div>

            {discoveredGroups.length > 0 && isPacky && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-[10.5px] text-text-3">可用分组：</span>
                {discoveredGroups.slice(0, 10).map((g) => (
                  <button
                    key={g}
                    type="button"
                    onClick={() => setValues((prev) => ({ ...prev, group: g }))}
                    className={cn(
                      "rounded-full border px-2 py-0.5 font-mono text-[10.5px] transition",
                      (values.group || "default") === g
                        ? "border-accent bg-accent-soft font-semibold text-accent-text"
                        : "border-border bg-card text-text-2 hover:text-text",
                    )}
                  >
                    {g}
                  </button>
                ))}
              </div>
            )}

            {modelsHint && <p className="text-[11.5px] text-text-2">{modelsHint}</p>}

            {discoveredModels.length > 0 && (
              <>
                <input
                  type="text"
                  value={modelSearch}
                  onChange={(e) => setModelSearch(e.target.value)}
                  placeholder="搜索模型 ID，例如 claude / gpt-4o / gemini / deepseek…"
                  className="w-full rounded-lg border border-border bg-card px-3 py-1.5 font-mono text-[12px] text-text focus:border-accent"
                />
                <div className="max-h-[190px] space-y-1 overflow-y-auto pr-1">
                  {filteredModels.map((m) => {
                    const selected = values.model === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setValues((prev) => ({ ...prev, model: m.id }))}
                        className={cn(
                          "flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left transition",
                          selected
                            ? "border-accent bg-accent-soft/60 text-accent-text"
                            : "border-border bg-card text-text hover:border-border-hover hover:bg-surface",
                        )}
                      >
                        <span className="truncate font-mono text-[11.5px] font-medium">{m.id}</span>
                        <span className="flex shrink-0 items-center gap-1.5 font-mono text-[10px] text-text-3">
                          {m.recommended && (
                            <span className="rounded bg-accent-soft px-1.5 py-0.5 text-accent-text">推荐</span>
                          )}
                          {m.context_length != null && m.context_length > 0 && (
                            <span>{Math.round(m.context_length / 1000)}K</span>
                          )}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        )}

        {/* Routing Weight & LLM Role */}
        <div className="space-y-3.5 rounded-xl border border-border bg-surface/55 p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-text-3">
              路由权重 Priority（越高越优先，0~10000）
            </span>
            <input
              type="number"
              min={0}
              max={10000}
              value={priorityVal}
              onChange={(e) => {
                const n = Number.parseInt(e.target.value, 10);
                setPriorityVal(Number.isFinite(n) ? Math.min(Math.max(n, 0), 10000) : 0);
              }}
              aria-label="路由权重 Priority"
              className="tnum w-24 rounded-md border border-border bg-card px-2 py-1 text-right font-mono text-[12px] text-accent-text focus:border-accent"
            />
          </div>
          <input
            type="range"
            min={0}
            max={1000}
            step={10}
            value={Math.min(priorityVal, 1000)}
            aria-label="路由优先级滑块"
            onChange={(e) => setPriorityVal(Number(e.target.value))}
            className="h-1.5 w-full cursor-pointer accent-accent"
          />
          {schema.category === "llm" && (
            <div>
              <span className="mb-1.5 block font-mono text-[11px] text-text-3">模型调度角色</span>
              <SpringPillTabs
                size="sm"
                value={routingRole}
                onChange={setRoutingRole}
                items={[
                  { id: "default", label: "主力" },
                  { id: "fast", label: "快扫" },
                  { id: "reasoning", label: "深度推理" },
                  { id: "fallback", label: "故障备胎" },
                ]}
              />
            </div>
          )}
        </div>

        {message && (
          <div className="rounded-xl border border-accent/30 bg-accent-soft/50 px-3.5 py-2.5 font-mono text-[12px] text-accent-text">
            {message}
          </div>
        )}
      </div>
    </ObsidianDrawer>
  );
}

function BulkImportModal({
  onClose,
  onImported,
}: {
  onClose: () => void;
  onImported: (msg: string) => void;
}) {
  const bulkMut = useBulkImportProviders();
  const [rawText, setRawText] = useState("");
  const [err, setErr] = useState("");

  const submit = async () => {
    if (!rawText.trim()) return;
    setErr("");
    try {
      const res = await bulkMut.mutateAsync(rawText);
      onImported(
        `批量导入完成：成功写入 ${res.imported_count} 个连接（${res.imported.map((i) => i.provider_name).join(" / ") || "无"}）` +
          (res.skipped_keys.length ? `；跳过未识别键 ${res.skipped_keys.join(", ")}` : ""),
      );
      onClose();
    } catch (e) {
      setErr(explain(e));
    }
  };

  return (
    <ObsidianModal
      open
      onClose={onClose}
      tone="amber"
      maxWidth="max-w-[560px]"
      eyebrow="BULK IMPORT · 批量导入"
      title="粘贴 .env 或 JSON 一次配齐数据源"
      subtitle="支持主流大模型（DEEPSEEK_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY）、交易（ALPACA_*）、美股新闻（FINNHUB_API_KEY）及企微/钉钉 Webhook。"
      footer={
        <>
          <VoltButton size="sm" variant="secondary" onClick={onClose}>
            取消
          </VoltButton>
          <VoltButton
            size="sm"
            variant="primary"
            disabled={bulkMut.isPending || !rawText.trim()}
            onClick={() => void submit()}
          >
            {bulkMut.isPending ? "导入中…" : "解析并批量导入"}
          </VoltButton>
        </>
      }
    >
      <div className="space-y-3">
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() =>
              setRawText(
                "DEEPSEEK_API_KEY=sk-...\nOPENAI_API_KEY=sk-...\nALPACA_API_KEY=PK...\nALPACA_API_SECRET=...\nFINNHUB_API_KEY=...\nWECOM_WEBHOOK=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...",
              )
            }
            className="rounded-md border border-border bg-surface px-2.5 py-1 font-mono text-[11px] text-text-2 hover:border-accent/50 hover:text-text"
          >
            填入 .env 示例模板
          </button>
        </div>
        <textarea
          rows={8}
          value={rawText}
          onChange={(e) => setRawText(e.target.value)}
          placeholder={"DEEPSEEK_API_KEY=sk-...\nALPACA_API_KEY=PK...\nALPACA_API_SECRET=...\nWECOM_WEBHOOK=https://..."}
          className="w-full rounded-xl border border-border bg-surface p-3 font-mono text-[12px] text-text focus:border-accent/60"
        />
        {err && <p className="font-mono text-[12px] text-bear">{err}</p>}
      </div>
    </ObsidianModal>
  );
}

function FieldInput({
  field,
  value,
  onChange,
  secret,
  autoFocus,
}: {
  field: FieldDef;
  value: string;
  onChange: (value: string) => void;
  secret?: boolean;
  autoFocus?: boolean;
}) {
  const [revealed, setRevealed] = useState(false);
  if (field.type === "boolean") {
    const on = value !== "false";
    return (
      <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-2.5">
        <span className="font-mono text-[11.5px] text-text-2">{field.label}</span>
        <FlatToggle
          checked={on}
          onChange={(checked) => onChange(checked ? "true" : "false")}
          ariaLabel={field.label}
        />
      </div>
    );
  }
  const isPassword = secret || field.type === "password";
  return (
    <label className="block">
      <span className="font-mono text-[11px] text-text-3">{field.label}</span>
      <div className="relative mt-1 flex items-center">
        <input
          type={isPassword && !revealed ? "password" : field.type === "number" ? "number" : "text"}
          autoFocus={autoFocus}
          autoComplete="off"
          value={value}
          placeholder={field.placeholder ?? field.hint}
          onChange={(e) => onChange(e.target.value)}
          className={cn(
            "w-full rounded-lg border border-border bg-card px-3 py-2 font-mono text-[12.5px] text-text transition focus:border-accent",
            isPassword && "pr-9",
          )}
        />
        {isPassword && (
          <button
            type="button"
            tabIndex={-1}
            onClick={() => setRevealed((v) => !v)}
            aria-label={revealed ? "隐藏密钥" : "显示密钥"}
            className="absolute right-2.5 text-text-3 transition hover:text-text"
          >
            {revealed ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
          </button>
        )}
      </div>
    </label>
  );
}

function rowsFor(schema: ProviderSchema, providers: AdminProvider[]): AdminProvider[] {
  return providers.filter(
    (row) => String(row.category) === schema.category && String(row.provider_name) === schema.name,
  );
}

function configOf(row?: AdminProvider): Record<string, unknown> {
  return row?.config != null && typeof row.config === "object" ? (row.config as Record<string, unknown>) : {};
}

function isConfiguredRow(schema: ProviderSchema, row?: AdminProvider): boolean {
  if (!row) {
    // Non-legacy zero-key authoritative public sources work out of the box without manual credentials
    return schema.credentialFields.length === 0 && !schema.legacy;
  }
  if (row.enabled === false) return false;
  return schema.credentialFields.length === 0 || row.credential_status === "configured";
}

function statusBadge(schema: ProviderSchema, row: AdminProvider | undefined, matchCount: number) {
  if (!row) {
    if (schema.credentialFields.length === 0 && !schema.legacy) {
      return { text: "默认就绪", className: "text-bull" };
    }
    return matchCount > 0
      ? { text: "新实例", className: "text-text-3" }
      : { text: "未配置", className: "text-text-3" };
  }
  if (row.enabled === false) return { text: "已停用", className: "text-text-3" };
  if (schema.credentialFields.length === 0 || row.credential_status === "configured") {
    return { text: "已配置", className: "text-bull" };
  }
  return { text: "未填密钥", className: "text-text-3" };
}

function summaryChip(schema: ProviderSchema, row?: AdminProvider): string | null {
  const config = configOf(row);
  if (schema.category === "cex" && schema.name === "binance" && row) {
    return config.mode === "live" ? "主站" : "Demo";
  }
  if (schema.category === "cex" && schema.name === "alpaca" && row) {
    return config.mode === "live" ? "实盘" : "Paper 模拟";
  }
  if (schema.category === "cex" && schema.name === "futu" && row) {
    return config.mode === "real" || config.mode === "live" ? "实盘" : "模拟盘";
  }
  const raw = config.model ?? config.deployment ?? config.symbols ?? config.host;
  if (typeof raw !== "string" || raw.trim() === "") return null;
  return raw.length > 32 ? `${raw.slice(0, 32)}…` : raw;
}

function buildConfig(
  schema: ProviderSchema,
  values: Record<string, string>,
  prior: Record<string, unknown>,
  mode: "demo" | "live" | null,
): Record<string, unknown> {
  const config: Record<string, unknown> = {};
  for (const field of schema.configFields) {
    const raw = values[field.key];
    if (field.type === "boolean") {
      const source = raw != null && raw !== "" ? raw : field.defaultValue;
      config[field.key] = source !== "false";
      continue;
    }
    if (field.type === "number") {
      const text = raw?.trim();
      if (text) config[field.key] = Number(text);
      else if (typeof prior[field.key] === "number") config[field.key] = prior[field.key];
      else if (field.defaultValue) config[field.key] = Number(field.defaultValue);
      continue;
    }
    const text = raw?.trim();
    if (text) config[field.key] = text;
    else if (prior[field.key] != null && prior[field.key] !== "") config[field.key] = prior[field.key];
    else if (field.defaultValue) config[field.key] = field.defaultValue;
  }
  if (mode) {
    config.mode = mode;
    if (schema.name === "binance") {
      config.base_url = mode === "demo" ? "https://demo-api.binance.com/api" : "https://api.binance.com/api";
    }
  }
  return config;
}

function buildCredentials(schema: ProviderSchema, values: Record<string, string>): Record<string, string> | null {
  const credentials: Record<string, string> = {};
  for (const field of schema.credentialFields) {
    const text = values[field.key]?.trim();
    if (text) credentials[field.key] = text;
  }
  return Object.keys(credentials).length > 0 ? credentials : null;
}

function explain(err: unknown): string {
  if (!(err instanceof Error)) return "保存失败";
  try {
    const body = JSON.parse(err.message) as { detail?: { code?: string; message?: string } | string };
    const detail = body.detail;
    if (typeof detail === "string") return detail;
    if (detail?.message) return detail.message;
    if (detail?.code === "unknown_provider") return "后端尚未注册此连接适配器。";
    if (detail?.code === "duplicate") return "已存在同名配置实例。";
    if (detail?.code) return detail.code;
  } catch {
    /* non-JSON response */
  }
  return err.message.slice(0, 180) || "保存失败";
}
