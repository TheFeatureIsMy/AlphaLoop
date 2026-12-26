import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  Bot,
  Check,
  Clock,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Sparkles,
  Trash2,
  Wrench,
} from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { FadeIn } from "@/components/effects/FadeIn";
import { EmptyState } from "@/components/shell/EmptyState";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { VoltSelect } from "@/components/shell/VoltSelect";
import {
  useAgentCatalog,
  useAgentRuntimes,
  useAgents,
  useAgentTasks,
  useCancelAgentTask,
  useCreateAgent,
  useDeleteAgent,
  useRunAgent,
  useSyncAgentPresets,
  useToggleAgent,
  useUpdateAgent,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import { useToast } from "@/lib/toast";
import type { AgentFrameworkCatalog, AgentProfile } from "@/lib/types";
import { cn } from "@/lib/utils";

const STAGE_META: Record<string, { title: string; subtitle: string; badge: string; tone: string }> = {
  specialist: {
    title: "Stage 1 · 专精调研席（并发 Tool-Calling）",
    subtitle: "并发调用行情、快讯、反操纵雷达、Qlib Alpha158 与 RAG 工具并产出带 [E#] 证据编号的简报",
    badge: "专精席",
    tone: "bg-accent-soft text-accent-text",
  },
  bull: {
    title: "Stage 2 · 多空对抗席（Bull vs Bear）",
    subtitle: "基于同一份证据账本进行真交叉反驳与事前验尸（Pre-Mortem）",
    badge: "多头席",
    tone: "bg-bull-soft text-bull",
  },
  bear: {
    title: "Stage 2 · 多空对抗席（Bull vs Bear）",
    subtitle: "专门寻找反证、暴露仓位死穴与黑天鹅路径",
    badge: "空头反证",
    tone: "bg-bear-soft text-bear",
  },
  judge: {
    title: "Stage 3 · CIO 终裁与定时巡检猎手",
    subtitle: "汇总全队证据与辩论实录输出结构化评级，或按周期自动巡检自选标的池",
    badge: "CIO 终裁",
    tone: "bg-warn/15 text-warn",
  },
  hunter: {
    title: "Stage 3 · CIO 终裁与定时巡检猎手",
    subtitle: "定时扫描指定标的池并自动落库、推信号中心或沉淀进 RAG 知识库",
    badge: "巡检猎手",
    tone: "bg-accent-soft text-accent-text",
  },
};

const TRIGGER_LABELS: Record<string, string> = { manual: "按需触发", schedule: "定时巡检", event: "事件触发" };
const OUTPUT_LABELS: Record<string, string> = {
  inbox: "写入投研档案",
  signals: "档案 + 信号中心",
  growth: "档案 + 自动存 RAG",
};
const MARKET_BADGE: Record<string, string> = {
  all: "全市场",
  a_share: "沪深 A 股",
  crypto: "加密货币",
  us_stock: "美股",
  hk_stock: "港股",
};

type StudioTab = "pipeline" | "skills" | "runs";

export default function AgentPlatformPage() {
  const { notify } = useToast();
  const { meta } = useMarketScope();
  const { data: agents } = useAgents();
  const { data: runtimes } = useAgentRuntimes();
  const { data: catalog } = useAgentCatalog();
  const { data: tasks } = useAgentTasks();

  const syncPresets = useSyncAgentPresets();
  const toggleAgent = useToggleAgent();
  const runAgent = useRunAgent();
  const del = useDeleteAgent();
  const cancelTask = useCancelAgentTask();

  const [tab, setTab] = useState<StudioTab>("pipeline");
  const [showForm, setShowForm] = useState(false);
  const [editTarget, setEditTarget] = useState<AgentProfile | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [confirmCancelTaskId, setConfirmCancelTaskId] = useState<string | null>(null);
  const [expandedSkill, setExpandedSkill] = useState<string | null>(null);
  const [runSymbol, setRunSymbol] = useState("");

  const activeAgents = useMemo(
    () => (agents ?? []).filter((a) => a.status !== "archived" && a.name !== "AI Research Committee"),
    [agents]
  );

  const toolLabelMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const t of catalog?.tools ?? []) map[t.name] = t.label;
    return map;
  }, [catalog]);

  const builtinSeededCount = useMemo(
    () => activeAgents.filter((a) => a.is_builtin).length,
    [activeAgents]
  );
  const totalPresets = catalog?.presets?.length ?? 6;
  const nativeRt = runtimes?.runtimes?.native;

  const groupedStages = useMemo(() => {
    const stage1 = activeAgents.filter((a) => (a.stage ?? a.kind) === "specialist" || a.kind === "research");
    const stage2 = activeAgents.filter((a) => {
      const s = a.stage ?? a.kind;
      return s === "bull" || s === "bear";
    });
    const stage3 = activeAgents.filter((a) => {
      const s = a.stage ?? a.kind;
      return s === "judge" || s === "hunter" || s === "signal" || s === "ops";
    });
    return [
      {
        id: "stage1",
        title: "Stage 1 · 专精调研席（并发 Tool-Calling）",
        subtitle: "并行调取 App MCP 工具采集真实数据与证据编号 [E#]，支持随时增删自定义专家角色",
        items: stage1,
      },
      {
        id: "stage2",
        title: "Stage 2 · 多空对抗席（Bull vs Bear）",
        subtitle: "针对同一证据账本交叉立论、反驳与事前验尸，拒绝一言堂",
        items: stage2,
      },
      {
        id: "stage3",
        title: "Stage 3 · CIO 终裁 & 定时巡检猎手",
        subtitle: "综合辩论实录裁决方向与风控参数，支持绑定自选标的池自动巡检",
        items: stage3,
      },
    ];
  }, [activeAgents]);

  const handleSyncPresets = (resetName?: string) => {
    syncPresets.mutate(resetName, {
      onSuccess: (res) => {
        if (resetName) {
          notify("已恢复默认模板", `${resetName} 已还原为 TradingAgents 标准配置`, "bull");
        } else if (res.created.length > 0) {
          notify("已初始化标准编队", `新增 ${res.created.length} 个 TradingAgents 角色，可直接启用与微调`, "bull");
        } else {
          notify("编队已是最新", "全部 6 个标准角色均已在库中", "bull");
        }
      },
      onError: (e) => notify("初始化失败", e instanceof Error ? e.message : "请稍后重试", "bear"),
    });
  };

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <FadeIn index={0}>
        <PageHeader
          eyebrow="TRADINGAGENTS ORCHESTRATION STUDIO"
          title="Agent 编排台"
          subtitle="基于 TradingAgents v3 声明式框架：自定义多智体席位、MCP 工具白名单、市场纪律 Skills 与定时巡检猎手（所有修改实时生效于「AI 投研辩论」）"
          trailing={
            <div className="flex flex-wrap items-center gap-2">
              {builtinSeededCount < totalPresets && (
                <VoltButton
                  size="sm"
                  variant="secondary"
                  disabled={syncPresets.isPending}
                  onClick={() => handleSyncPresets()}
                >
                  <Sparkles className="size-3.5" />
                  {syncPresets.isPending ? "初始化中…" : `初始化 ${totalPresets} 席标准编队`}
                </VoltButton>
              )}
              <VoltButton size="sm" variant="primary" onClick={() => setShowForm(true)}>
                <Plus className="size-4" /> 新增自定义 Agent
              </VoltButton>
            </div>
          }
        />
      </FadeIn>

      {/* Engine Status & Navigation Tabs */}
      <FadeIn index={1}>
        <VoltCard className="flex flex-wrap items-center justify-between gap-4 px-5 py-3.5">
          <div className="flex flex-wrap items-center gap-4 font-mono text-[12px]">
            <span className="inline-flex items-center gap-2 font-semibold text-text">
              <span className="size-2 rounded-full bg-bull shadow-[0_0_8px_var(--bull)]" />
              {nativeRt?.label ?? "TradingAgents v3 原生编排引擎"}
            </span>
            <span className="text-text-3">·</span>
            <span className="text-text-2">
              已启用 <strong className="tnum text-accent-text">{activeAgents.filter((a) => a.status === "active").length}</strong> / {activeAgents.length} 席
            </span>
            <span className="hidden text-text-3 sm:inline">·</span>
            <span className="hidden text-text-2 sm:inline">
              <strong className="tnum text-text">{nativeRt?.tools_count ?? catalog?.tools.length ?? 8}</strong> 个 MCP 工具
            </span>
            <span className="hidden text-text-3 sm:inline">·</span>
            <span className="hidden text-text-2 sm:inline">
              <strong className="tnum text-text">{nativeRt?.skills_count ?? catalog?.skills.length ?? 5}</strong> 套市场纪律 Skill
            </span>
          </div>

          <SpringPillTabs
            size="sm"
            value={tab}
            onChange={(v) => setTab(v as StudioTab)}
            items={[
              { id: "pipeline", label: "编队与角色", badge: activeAgents.length || undefined },
              { id: "skills", label: "市场纪律 Skills", badge: catalog?.skills.length || undefined },
              { id: "runs", label: "MCP 工具 & 巡检实录", badge: (tasks ?? []).length || undefined },
            ]}
          />
        </VoltCard>
      </FadeIn>

      {/* Tab 1: Configurable TradingAgents Pipeline */}
      {tab === "pipeline" && (
        <FadeIn index={2} className="space-y-4">
          {activeAgents.length === 0 ? (
            <VoltCard>
              <EmptyState
                icon={<Bot />}
                title="尚未导入 TradingAgents 标准编队"
                description="一键导入 6 个内置标准席位（量化结构、宏观新闻、雷达风控、多头立论、空头反证、CIO 终裁），即可在页面上自由编辑 Prompt、切换模型与勾选 8 大 App MCP 工具。"
                action={
                  <div className="flex flex-wrap justify-center gap-2">
                    <VoltButton size="sm" variant="primary" disabled={syncPresets.isPending} onClick={() => handleSyncPresets()}>
                      <Sparkles className="size-3.5" /> 一键初始化 6 席标准编队
                    </VoltButton>
                    <VoltButton size="sm" variant="secondary" onClick={() => setShowForm(true)}>
                      <Plus className="size-3.5" /> 新增自定义 Agent
                    </VoltButton>
                  </div>
                }
              />
            </VoltCard>
          ) : (
            <>
              {/* Quick target symbol selector for instant trial runs */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-card px-4 py-2.5 text-[12px]">
                <span className="text-text-2">
                  编排说明：启用中的席位将直接接入 <Link to="/research?tab=ai" className="font-semibold text-accent-text hover:underline">AI 投研辩论</Link>；也可指定标的立即单点试跑：
                </span>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[11px] text-text-3">试跑标的</span>
                  <input
                    value={runSymbol}
                    onChange={(e) => setRunSymbol(e.target.value)}
                    placeholder={meta.defaultSymbol}
                    className="w-36 rounded-lg border border-border bg-surface px-2.5 py-1 font-mono text-[12px] text-text placeholder:text-text-3 focus:border-accent"
                  />
                </div>
              </div>

              {groupedStages.map((group) =>
                group.items.length === 0 ? null : (
                  <div key={group.id} className="space-y-2.5">
                    <div className="flex flex-wrap items-baseline justify-between gap-2 px-1">
                      <h3 className="font-display text-[14px] font-bold text-text">{group.title}</h3>
                      <span className="text-[11.5px] text-text-3">{group.subtitle}</span>
                    </div>

                    <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 lg:grid-cols-3">
                      {group.items.map((a) => {
                        const stageKey = a.stage ?? a.kind;
                        const sMeta = STAGE_META[stageKey] ?? STAGE_META.specialist;
                        const isEnabled = a.status === "active";
                        const targetSym = runSymbol.trim() || a.watch_symbols?.[0] || meta.defaultSymbol;

                        return (
                          <VoltCard
                            key={a.id}
                            className={cn(
                              "flex flex-col justify-between p-4 transition",
                              !isEnabled && "opacity-65"
                            )}
                          >
                            <div className="space-y-2.5">
                              <div className="flex items-start justify-between gap-2">
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <span className="truncate font-display text-[14.5px] font-bold text-text">
                                      {a.name}
                                    </span>
                                    {a.is_builtin && (
                                      <span className="shrink-0 rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-3">
                                        内置
                                      </span>
                                    )}
                                  </div>
                                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                                    <span className={cn("rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold", sMeta.tone)}>
                                      {sMeta.badge}
                                    </span>
                                    <span className="rounded-full border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
                                      模型: {a.model || "fast"}
                                    </span>
                                    <span className="rounded-full border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-3">
                                      {a.max_turns} 步
                                    </span>
                                  </div>
                                </div>

                                <button
                                  type="button"
                                  role="switch"
                                  aria-checked={isEnabled}
                                  title={isEnabled ? "点击暂停（不参与辩论）" : "点击启用"}
                                  disabled={toggleAgent.isPending}
                                  onClick={() =>
                                    toggleAgent.mutate(a.id, {
                                      onSuccess: (updated) =>
                                        notify(
                                          updated.status === "active" ? "席位已启用" : "席位已暂停",
                                          `${updated.name} ${updated.status === "active" ? "将参与下一轮多智体推演" : "已从编队中暂时移出"}`,
                                          "bull"
                                        ),
                                    })
                                  }
                                  className={cn(
                                    "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition",
                                    isEnabled ? "border-bull/50 bg-bull/25" : "border-border bg-surface"
                                  )}
                                >
                                  <span
                                    className={cn(
                                      "inline-block size-3.5 rounded-full transition-transform",
                                      isEnabled ? "translate-x-4 bg-bull" : "translate-x-0.5 bg-text-3"
                                    )}
                                  />
                                </button>
                              </div>

                              {a.description && (
                                <p className="line-clamp-2 text-[12px] leading-relaxed text-text-2">{a.description}</p>
                              )}

                              {/* Authorized MCP Tool Chips */}
                              <div className="flex flex-wrap gap-1">
                                {(a.allowed_tools ?? []).length > 0 ? (
                                  a.allowed_tools.map((tool) => (
                                    <span
                                      key={tool}
                                      className="rounded-md border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-2"
                                    >
                                      {toolLabelMap[tool] ?? tool}
                                    </span>
                                  ))
                                ) : (
                                  <span className="font-mono text-[11px] text-text-3">纯推理席位（基于上阶段证据账本）</span>
                                )}
                              </div>

                              <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-text-3">
                                <span>
                                  {TRIGGER_LABELS[a.trigger_type] ?? a.trigger_type} · {OUTPUT_LABELS[a.output_target] ?? a.output_target}
                                </span>
                                {a.watch_symbols && a.watch_symbols.length > 0 && (
                                  <span className="truncate text-accent-text">
                                    盯盘: {a.watch_symbols.join(", ")}
                                  </span>
                                )}
                              </div>
                            </div>

                            <div className="mt-3.5 flex flex-wrap items-center gap-1.5 border-t border-border/60 pt-3">
                              <VoltButton
                                size="sm"
                                variant="primary"
                                disabled={runAgent.isPending}
                                onClick={() =>
                                  runAgent.mutate(
                                    { id: a.id, symbol: targetSym },
                                    {
                                      onSuccess: () => {
                                        notify(
                                          "推演任务已入队",
                                          `${a.name} 正在通过 TradingAgents v3 巡检 ${targetSym}`,
                                          "bull"
                                        );
                                        setTab("runs");
                                      },
                                      onError: (e) =>
                                        notify("入队失败", e instanceof Error ? e.message : "请重试", "bear"),
                                    }
                                  )
                                }
                              >
                                <Play className="size-3.5" /> 试跑
                              </VoltButton>
                              <VoltButton size="sm" variant="secondary" onClick={() => setEditTarget(a)}>
                                <Pencil className="size-3.5" /> 配置
                              </VoltButton>

                              {a.is_builtin ? (
                                <VoltButton
                                  size="sm"
                                  variant="ghost"
                                  className="ml-auto text-text-3 hover:text-accent-text"
                                  title="恢复为标准 .md 默认提示词与工具配置"
                                  onClick={() => handleSyncPresets(a.name)}
                                >
                                  <RotateCcw className="size-3.5" />
                                </VoltButton>
                              ) : confirmDeleteId === a.id ? (
                                <div className="ml-auto flex items-center gap-1">
                                  <VoltButton size="sm" variant="ghost" onClick={() => setConfirmDeleteId(null)}>
                                    取消
                                  </VoltButton>
                                  <VoltButton
                                    size="sm"
                                    variant="danger"
                                    disabled={del.isPending}
                                    onClick={() =>
                                      del.mutate(a.id, {
                                        onSuccess: () => {
                                          setConfirmDeleteId(null);
                                          notify("已删除自定义 Agent", a.name, "bull");
                                        },
                                        onError: (e) => notify("删除失败", e instanceof Error ? e.message : "请重试", "bear"),
                                      })
                                    }
                                  >
                                    确认
                                  </VoltButton>
                                </div>
                              ) : (
                                <VoltButton
                                  size="sm"
                                  variant="ghost"
                                  className="ml-auto text-text-3 hover:text-bear"
                                  aria-label={`删除 ${a.name}`}
                                  onClick={() => setConfirmDeleteId(a.id)}
                                >
                                  <Trash2 className="size-3.5" />
                                </VoltButton>
                              )}
                            </div>
                          </VoltCard>
                        );
                      })}
                    </div>
                  </div>
                )
              )}
            </>
          )}
        </FadeIn>
      )}

      {/* Tab 2: Loaded Market Research Skills */}
      {tab === "skills" && (
        <FadeIn index={2} className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
          {(catalog?.skills ?? []).map((sk) => {
            const isOpen = expandedSkill === sk.name;
            return (
              <VoltCard key={sk.name} className="space-y-3 p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <BookOpen className="size-4 text-accent-text" />
                      <span className="font-display text-[15px] font-bold text-text">{sk.name}</span>
                    </div>
                    <p className="mt-1 text-[12.5px] text-text-2">{sk.description}</p>
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-1">
                    {sk.markets.map((m) => (
                      <span
                        key={m}
                        className="rounded-full border border-accent/35 bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text"
                      >
                        {MARKET_BADGE[m] ?? m}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="rounded-xl border border-border bg-surface p-3 font-mono text-[11.5px] leading-relaxed text-text-2">
                  <pre className={cn("whitespace-pre-wrap break-words font-sans", !isOpen && "line-clamp-5")}>
                    {sk.instructions}
                  </pre>
                  <button
                    type="button"
                    onClick={() => setExpandedSkill(isOpen ? null : sk.name)}
                    className="mt-2 font-mono text-[11px] font-semibold text-accent-text hover:underline"
                  >
                    {isOpen ? "收起规则全文" : "展开完整 SKILL.md 纪律 →"}
                  </button>
                </div>
              </VoltCard>
            );
          })}
        </FadeIn>
      )}

      {/* Tab 3: MCP Tool Catalog + Real Execution History */}
      {tab === "runs" && (
        <FadeIn index={2} className="space-y-4">
          <VoltCard className="p-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <Wrench className="size-4 text-accent-text" />
                已暴露给 TradingAgents 与外部客户端的 MCP 工具 ({catalog?.tools.length ?? 0})
              </div>
              <span className="font-mono text-[11px] text-text-3">JSON-RPC 2.0: POST /api/mcp/rpc</span>
            </div>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
              {(catalog?.tools ?? []).map((t) => (
                <div key={t.name} className="rounded-xl border border-border bg-surface p-3">
                  <div className="font-display text-[13px] font-semibold text-text">{t.label}</div>
                  <div className="mt-0.5 font-mono text-[11px] text-accent-text">{t.name}</div>
                  <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-snug text-text-3">{t.description}</p>
                </div>
              ))}
            </div>
          </VoltCard>

          <VoltCard className="overflow-hidden">
            <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
              <span className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <Clock className="size-4 text-accent-text" />
                巡检与执行实录 ({(tasks ?? []).length})
              </span>
              <Link to="/research?tab=ai" className="inline-flex items-center gap-1 font-mono text-[11px] text-accent-text hover:underline">
                前往 AI 投研辩论查看完整报告 <ArrowRight className="size-3" />
              </Link>
            </div>
            {(tasks ?? []).length === 0 ? (
              <div className="px-5 py-8 text-center text-[12.5px] text-text-2">
                暂无执行记录，在「编队与角色」点击任意席位的「试跑」即可触发一次真实 TradingAgents v3 巡检。
              </div>
            ) : (
              <div className="divide-y divide-border/50">
                {(tasks ?? []).slice(0, 20).map((t) => (
                  <div key={t.task_id} className="space-y-1.5 px-5 py-3 text-[12.5px]">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span
                        className={cn(
                          "size-2 shrink-0 rounded-full",
                          t.status === "succeeded" ? "bg-bull" : t.status === "failed" ? "bg-bear" : "animate-pulse bg-accent"
                        )}
                      />
                      <span className="font-mono font-semibold text-text">{t.symbol ?? "—"}</span>
                      {t.agent_name && (
                        <span className="rounded-full bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                          {t.agent_name}
                        </span>
                      )}
                      <span className="rounded bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
                        {t.status}
                      </span>
                      {t.result?.rating && (
                        <span className="rounded bg-bull-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-bull">
                          {t.result.rating}
                          {t.result.confidence != null ? ` · ${Math.round(t.result.confidence * 100)}%` : ""}
                        </span>
                      )}
                      {t.result?.research_run_id && (
                        <Link
                          to="/research?tab=ai"
                          className="font-mono text-[11px] font-semibold text-accent-text hover:underline"
                        >
                          查看研报 #{t.result.research_run_id} →
                        </Link>
                      )}
                      <span className="ml-auto font-mono text-[11px] text-text-3">
                        {t.created_at ? new Date(t.created_at).toLocaleString("zh-CN", { hour12: false }) : ""}
                      </span>
                      {(t.status === "running" || t.status === "pending") &&
                        (confirmCancelTaskId === t.task_id ? (
                          <div className="flex items-center gap-1">
                            <VoltButton size="sm" variant="ghost" onClick={() => setConfirmCancelTaskId(null)}>
                              返回
                            </VoltButton>
                            <VoltButton
                              size="sm"
                              variant="danger"
                              disabled={cancelTask.isPending}
                              onClick={() =>
                                cancelTask.mutate(t.task_id, {
                                  onSuccess: () => {
                                    setConfirmCancelTaskId(null);
                                    notify("任务已取消", t.symbol ?? t.task_id, "bull");
                                  },
                                  onError: (e) => notify("取消失败", e instanceof Error ? e.message : "请重试", "bear"),
                                })
                              }
                            >
                              确认取消
                            </VoltButton>
                          </div>
                        ) : (
                          <VoltButton size="sm" variant="secondary" onClick={() => setConfirmCancelTaskId(t.task_id)}>
                            取消
                          </VoltButton>
                        ))}
                    </div>
                    {t.result?.summary && (
                      <p className="line-clamp-2 pl-4 text-[12px] text-text-2">{t.result.summary}</p>
                    )}
                    {t.error_message && (
                      <p className="break-all pl-4 font-mono text-[11.5px] text-bear">
                        真实报错：{t.error_message}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}
          </VoltCard>
        </FadeIn>
      )}

      {(showForm || editTarget) && (
        <AgentFormDialog
          initial={editTarget}
          catalog={catalog}
          onClose={() => {
            setShowForm(false);
            setEditTarget(null);
          }}
        />
      )}
    </div>
  );
}

function AgentFormDialog({
  initial,
  catalog,
  onClose,
}: {
  initial: AgentProfile | null;
  catalog?: AgentFrameworkCatalog;
  onClose: () => void;
}) {
  const { notify } = useToast();
  const create = useCreateAgent();
  const update = useUpdateAgent();

  const [name, setName] = useState(initial?.name ?? "");
  const [kind, setKind] = useState(initial?.stage ?? initial?.kind ?? "specialist");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [model, setModel] = useState(initial?.model ?? "fast");
  const [allowedTools, setAllowedTools] = useState<string[]>(
    initial?.allowed_tools ?? ["get_price_and_technicals", "get_realtime_news"]
  );
  const [maxTurns, setMaxTurns] = useState(Math.min(12, Math.max(1, initial?.max_turns ?? 4)));
  const [triggerType, setTriggerType] = useState(initial?.trigger_type ?? "manual");
  const [outputTarget, setOutputTarget] = useState(initial?.output_target ?? "inbox");
  const [watchSymbolsText, setWatchSymbolsText] = useState((initial?.watch_symbols ?? []).join(", "));
  const [systemPrompt, setSystemPrompt] = useState(initial?.system_prompt ?? "");

  const toggleTool = (toolName: string) => {
    setAllowedTools((prev) =>
      prev.includes(toolName) ? prev.filter((t) => t !== toolName) : [...prev, toolName]
    );
  };

  const pending = create.isPending || update.isPending;
  const submit = () => {
    const watchSymbols = watchSymbolsText
      .replace(/，/g, ",")
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);

    const body = {
      name: name.trim(),
      kind,
      description: description.trim() || null,
      runtime_type: "native",
      model: model.trim() || "fast",
      watch_symbols: watchSymbols,
      permission_mode: "readonly",
      allowed_tools: allowedTools,
      max_turns: maxTurns,
      trigger_type: triggerType,
      output_target: outputTarget,
      system_prompt: systemPrompt.trim() || null,
    };

    const onSuccess = () => {
      notify(initial ? "Agent 配置已保存" : "自定义 Agent 已创建", `${body.name} 将实时生效于 TradingAgents 编队`, "bull");
      onClose();
    };
    const onError = (e: unknown) =>
      notify("保存失败", e instanceof Error ? e.message : "请检查输入项", "bear");

    if (initial) update.mutate({ id: initial.id, ...body }, { onSuccess, onError });
    else create.mutate(body, { onSuccess, onError });
  };

  return (
    <ObsidianModal
      open
      onClose={onClose}
      maxWidth="max-w-[640px]"
      eyebrow="TRADINGAGENTS DECLARATIVE SPEC"
      title={initial ? `编辑席位 · ${initial.name}` : "新增自定义 TradingAgents 席位"}
      subtitle="配置角色定位、模型分层、MCP 工具授权、提示词纪律与定时巡检目标。"
      footer={
        <>
          <VoltButton variant="secondary" onClick={onClose}>取消</VoltButton>
          <VoltButton variant="primary" onClick={submit} disabled={!name.trim() || pending}>
            {pending ? "保存中…" : initial ? "保存配置" : "创建席位"}
          </VoltButton>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="席位名称" required hint={initial?.is_builtin ? "内置角色名保持固定" : "如: a_share_hotmoney"}>
            <input
              value={name}
              disabled={Boolean(initial?.is_builtin)}
              onChange={(e) => setName(e.target.value)}
              className={cn(inputCls, initial?.is_builtin && "opacity-60")}
              placeholder="如: 游资连板猎手"
            />
          </Field>
          <Field label="编排阶段" required>
            <VoltSelect
              label="编排阶段"
              value={kind}
              onChange={setKind}
              options={[
                { value: "specialist", label: "Stage 1 · 专精调研席（并发）" },
                { value: "bull", label: "Stage 2 · 多头立论席" },
                { value: "bear", label: "Stage 2 · 空头反证席" },
                { value: "judge", label: "Stage 3 · CIO 终裁席" },
                { value: "hunter", label: "Stage 3 · 独立巡检猎手" },
              ]}
            />
          </Field>
        </div>

        <Field label="职责简述">
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className={inputCls}
            placeholder="一句话说明这个 Agent 负责什么维度或纪律"
          />
        </Field>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="模型分层 / 指定模型" hint="fast=快模型，reasoning=强推理">
            <input
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className={inputCls}
              placeholder="fast / reasoning / deepseek-chat"
            />
          </Field>
          <Field label={`工具调用步数上限 (${maxTurns} 步)`}>
            <input
              type="range"
              min={1}
              max={12}
              step={1}
              value={maxTurns}
              onChange={(e) => setMaxTurns(Number(e.target.value))}
              className="mt-2.5 h-2 w-full cursor-pointer accent-accent"
            />
          </Field>
        </div>

        <Field label="授权调用的 App MCP 工具" hint={`已选 ${allowedTools.length} / ${catalog?.tools.length ?? 8}`}>
          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            {(catalog?.tools ?? []).map((t) => {
              const checked = allowedTools.includes(t.name);
              return (
                <button
                  key={t.name}
                  type="button"
                  onClick={() => toggleTool(t.name)}
                  className={cn(
                    "flex items-start gap-2 rounded-xl border px-3 py-2 text-left transition",
                    checked
                      ? "border-accent/55 bg-accent-soft/60 text-text"
                      : "border-border bg-surface text-text-2 hover:border-border-hover"
                  )}
                >
                  <span
                    className={cn(
                      "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded border",
                      checked ? "border-accent bg-accent text-on-accent" : "border-border bg-card"
                    )}
                  >
                    {checked && <Check className="size-3" />}
                  </span>
                  <div className="min-w-0">
                    <div className="truncate text-[12px] font-semibold">{t.label}</div>
                    <div className="truncate font-mono text-[11px] text-text-3">{t.name}</div>
                  </div>
                </button>
              );
            })}
          </div>
        </Field>

        <Field label="角色指令 Prompt (Markdown)" hint="直接注入该席位的系统提示词，要求引用 [E#] 证据">
          <textarea
            value={systemPrompt}
            onChange={(e) => setSystemPrompt(e.target.value)}
            className={cn(inputCls, "min-h-28 resize-y font-mono text-[12px] leading-relaxed")}
            placeholder="你是资深量化研究员，请调用授权工具采集数据，所有数字必须引用 [E#] 证据编号…"
          />
        </Field>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Field label="触发方式">
            <VoltSelect
              label="触发方式"
              value={triggerType}
              onChange={setTriggerType}
              options={[
                { value: "manual", label: "按需触发" },
                { value: "schedule", label: "定时自动巡检" },
              ]}
            />
          </Field>
          <Field label="巡检标的池" hint="逗号分隔">
            <input
              value={watchSymbolsText}
              onChange={(e) => setWatchSymbolsText(e.target.value)}
              className={inputCls}
              placeholder="BTC/USDT, 300750.SZ"
            />
          </Field>
          <Field label="产出落库目标">
            <VoltSelect
              label="产出落库目标"
              value={outputTarget}
              onChange={setOutputTarget}
              options={[
                { value: "inbox", label: "写入投研档案" },
                { value: "signals", label: "档案 + 信号中心" },
                { value: "growth", label: "档案 + 自动存 RAG" },
              ]}
            />
          </Field>
        </div>
      </div>
    </ObsidianModal>
  );
}

const inputCls =
  "w-full rounded-xl border border-border bg-surface px-3 py-2 text-[13px] text-text transition-colors focus:border-accent placeholder:text-text-3";

function Field({
  label,
  hint,
  required,
  children,
}: {
  label: string;
  hint?: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-baseline gap-2">
        <span className="text-[12px] font-medium text-text-2">
          {label}
          {required && <span className="ml-0.5 text-bear">*</span>}
        </span>
        {hint && <span className="text-[11px] text-text-3">{hint}</span>}
      </div>
      {children}
    </div>
  );
}
