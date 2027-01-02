import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  Bot,
  Check,
  Clock,
  Play,
  Plug,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  Wrench,
} from "lucide-react";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltSelect } from "@/components/shell/VoltSelect";
import {
  useAgentCatalog,
  useAgentRuntimes,
  useAgents,
  useAgentTasks,
  useCancelAgentTask,
  useCreateAgent,
  useCreateExternalMcpServer,
  useDeleteAgent,
  useDeleteExternalMcpServer,
  useDeleteResearchSkill,
  useExternalMcpServers,
  useRunAgent,
  useSyncAgentPresets,
  useTestExternalMcpServer,
  useToggleAgent,
  useUpdateAgent,
  useUpdateExternalMcpServer,
  useUpsertResearchSkill,
} from "@/lib/hooks";
import { formatStatusCn } from "@/lib/format";
import { useMarketScope } from "@/lib/market";
import { useToast } from "@/lib/toast";
import type {
  AgentFrameworkCatalog,
  AgentProfile,
  ExternalMcpServerItem,
  ResearchSkillItem,
} from "@/lib/types";
import { cn } from "@/lib/utils";

type StudioTab = "pipeline" | "skills" | "mcp" | "runs";

const STAGE_LABEL: Record<string, string> = {
  specialist: "专精调研",
  bull: "多头立论",
  bear: "空头反证",
  judge: "CIO 终裁",
  hunter: "定时巡检",
};

const MARKET_BADGE: Record<string, string> = {
  all: "全市场",
  a_share: "沪深 A 股",
  crypto: "加密货币",
  us_stock: "美股",
  hk_stock: "港股",
};

/** Shared by the seeded roster and the not-yet-initialised preview so both name a track identically. */
const TRACK_TITLES = {
  fundamental_deep: "Track A · 深度基本面与财报预测",
  tactical_momentum: "Track B · 短线异动与 K 线识庄",
  debate: "Stage 2 · 多空对抗席",
  verdict: "Stage 3 · CIO 终裁与自定义席",
} as const;

const PRESET_TRACK_ORDER = ["fundamental_deep", "tactical_momentum", "debate", "verdict"] as const;

function groupPresetsByTrack(presets: AgentFrameworkCatalog["presets"]) {
  const out: { id: string; title: string; items: AgentFrameworkCatalog["presets"] }[] = [];
  for (const track of PRESET_TRACK_ORDER) {
    const items = presets.filter((p) => p.track === track);
    if (items.length > 0) out.push({ id: track, title: TRACK_TITLES[track], items });
  }
  const known = new Set<string>(PRESET_TRACK_ORDER);
  const rest = presets.filter((p) => !known.has(p.track ?? ""));
  if (rest.length > 0) out.push({ id: "other", title: "其他席位", items: rest });
  return out;
}

const inputCls =
  "w-full rounded-lg border border-border bg-surface/60 px-3 py-2 text-[13px] text-text transition placeholder:text-text-3 focus:border-accent/60 focus:outline-none";

export default function AgentPlatformPage() {
  const { notify } = useToast();
  const { meta } = useMarketScope();
  const { data: agents, isLoading: agentsLoading } = useAgents();
  const { data: runtimes } = useAgentRuntimes();
  const { data: catalog, isLoading: catalogLoading } = useAgentCatalog();
  const { data: tasks } = useAgentTasks();
  const { data: mcpServers } = useExternalMcpServers();

  const syncPresets = useSyncAgentPresets();
  const toggleAgent = useToggleAgent();
  const runAgent = useRunAgent();
  const del = useDeleteAgent();
  const cancelTask = useCancelAgentTask();

  const [tab, setTab] = useState<StudioTab>("pipeline");
  const [selectedId, setSelectedId] = useState<number | "new" | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [confirmCancelTaskId, setConfirmCancelTaskId] = useState<string | null>(null);
  const [selectedSkillName, setSelectedSkillName] = useState<string | "new" | null>(null);
  const [selectedMcpId, setSelectedMcpId] = useState<number | "new" | null>(null);
  const [testSymbol, setTestSymbol] = useState("");

  const activeAgents = useMemo(
    () => (agents ?? []).filter((a) => a.status !== "archived" && a.name !== "AI Research Committee"),
    [agents]
  );

  const builtinSeededCount = useMemo(
    () => activeAgents.filter((a) => a.is_builtin).length,
    [activeAgents]
  );
  // `null` while the catalog is unknown, so no surface claims a seat count it has not read.
  const totalPresets = catalog?.presets?.length ?? null;
  const presetGroups = useMemo(() => groupPresetsByTrack(catalog?.presets ?? []), [catalog]);
  const nativeRt = runtimes?.runtimes?.native;

  useEffect(() => {
    if (selectedId === null && activeAgents.length > 0) {
      setSelectedId(activeAgents[0].id);
    } else if (typeof selectedId === "number" && !activeAgents.some((a) => a.id === selectedId)) {
      setSelectedId(activeAgents[0]?.id ?? null);
    }
  }, [activeAgents, selectedId]);

  useEffect(() => {
    if (!selectedSkillName && catalog?.skills?.length) {
      setSelectedSkillName(catalog.skills[0].name);
    }
  }, [catalog, selectedSkillName]);

  useEffect(() => {
    if (selectedMcpId === null && (mcpServers?.length ?? 0) > 0) {
      setSelectedMcpId(mcpServers![0].id);
    } else if (typeof selectedMcpId === "number" && !(mcpServers ?? []).some((m) => m.id === selectedMcpId)) {
      setSelectedMcpId(mcpServers?.[0]?.id ?? null);
    }
  }, [mcpServers, selectedMcpId]);

  const selectedAgent = useMemo(
    () => (typeof selectedId === "number" ? activeAgents.find((a) => a.id === selectedId) ?? null : null),
    [activeAgents, selectedId]
  );

  const groupedRoster = useMemo(() => {
    const trackA = activeAgents.filter((a) =>
      a.track === "fundamental_deep" || ["financial_analyst", "field_researcher", "valuation_moat"].includes(a.name)
    );
    const trackB = activeAgents.filter((a) =>
      a.track === "tactical_momentum" || ["quant", "catalyst_tracer", "radar_risk"].includes(a.name)
    );
    const debate = activeAgents.filter((a) => {
      const s = a.stage ?? a.kind;
      return s === "bull" || s === "bear";
    });
    const usedIds = new Set([...trackA, ...trackB, ...debate].map((x) => x.id));
    const verdictAndCustom = activeAgents.filter((a) => !usedIds.has(a.id));
    return [
      { id: "trackA", title: TRACK_TITLES.fundamental_deep, items: trackA },
      { id: "trackB", title: TRACK_TITLES.tactical_momentum, items: trackB },
      { id: "debate", title: TRACK_TITLES.debate, items: debate },
      { id: "s3", title: TRACK_TITLES.verdict, items: verdictAndCustom },
    ];
  }, [activeAgents]);

  const handleSyncPresets = (resetName?: string) => {
    syncPresets.mutate(resetName, {
      onSuccess: (res) => {
        if (resetName) {
          notify("已恢复默认配置", `${resetName} 已还原为标准模板`, "bull");
        } else if (res.created.length > 0 || res.reset.length > 0) {
          notify(
            "V5 双轨编队已同步",
            `新增 ${res.created.length} 席 · 升级旧版 ${res.reset.length} 席`,
            "bull"
          );
        } else {
          notify("编队已是最新", `全部 ${res.total_presets} 席 V5 双轨角色已在库中`, "bull");
        }
      },
      onError: (e) => notify("操作失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  const selectedSkill = useMemo(
    () =>
      selectedSkillName === "new"
        ? null
        : catalog?.skills?.find((s) => s.name === selectedSkillName) ?? catalog?.skills?.[0] ?? null,
    [catalog, selectedSkillName]
  );

  const selectedMcp = useMemo(
    () =>
      typeof selectedMcpId === "number" ? (mcpServers ?? []).find((s) => s.id === selectedMcpId) ?? null : null,
    [mcpServers, selectedMcpId]
  );

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col overflow-hidden">
      {/* Minimal Studio Header Bar */}
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3.5 sm:px-7">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-display text-[18px] font-bold tracking-[-0.015em] text-text">
            Agent 编排台
          </h1>
          <span className="inline-flex items-center gap-1.5 text-[12px] text-text-2">
            <span className="size-1.5 rounded-full bg-bull" />
            <span>{nativeRt?.label ?? "TradingAgents v3"}</span>
          </span>
          <span className="font-mono text-[11.5px] text-text-3">
            {agents == null
              ? "—"
              : `${activeAgents.filter((a) => a.status === "active").length}/${activeAgents.length}`}{" "}
            席运行中 · {catalog?.tools?.length ?? "—"} 项工具
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="grid w-full grid-cols-2 gap-0.5 rounded-lg border border-border bg-surface p-0.5 text-[12px] sm:inline-flex sm:w-auto sm:items-center">
            {[
              { id: "pipeline" as const, label: "双轨角色编排" },
              { id: "skills" as const, label: `技能与纪律 (${catalog?.skills?.length ?? "—"})` },
              { id: "mcp" as const, label: `外部 MCP (${mcpServers?.length ?? "—"})` },
              { id: "runs" as const, label: `巡检记录 (${tasks?.length ?? "—"})` },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={cn(
                  "whitespace-nowrap rounded-md px-3 py-1 text-center font-medium transition",
                  tab === item.id ? "bg-card text-text shadow-sm" : "text-text-2 hover:text-text"
                )}
              >
                {item.label}
              </button>
            ))}
          </div>

          <VoltButton
            size="sm"
            variant="secondary"
            disabled={syncPresets.isPending}
            onClick={() => handleSyncPresets()}
          >
            <Sparkles className="size-3.5" />
            {totalPresets == null
              ? "同步 V5 编队"
              : builtinSeededCount < totalPresets
                ? `同步 ${totalPresets} 席 V5 编队`
                : "升级/同步 V5 编队"}
          </VoltButton>

          <VoltButton
            size="sm"
            variant="primary"
            onClick={() => {
              if (tab === "skills") {
                setSelectedSkillName("new");
              } else if (tab === "mcp") {
                setSelectedMcpId("new");
              } else {
                setTab("pipeline");
                setSelectedId("new");
              }
            }}
          >
            <Plus className="size-3.5" />{" "}
            {tab === "skills" ? "新建技能" : tab === "mcp" ? "挂载 MCP" : "新建角色"}
          </VoltButton>
        </div>
      </header>

      {/* TAB 1: Master-Detail Pipeline Studio (Linear / Agents Studio style, ZERO popup modals) */}
      {tab === "pipeline" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
          {/* Left Pipeline Roster — dropped while the first-run preview in the main area already
              lists every preset, so a stacked mobile layout never shows the same roster twice. */}
          {(agentsLoading || activeAgents.length > 0 || selectedId === "new") && (
          <aside className="max-h-[40vh] w-full shrink-0 overflow-y-auto border-b border-border bg-bg/40 px-3 py-4 lg:max-h-none lg:w-[296px] lg:border-r lg:border-b-0">
            {agentsLoading && activeAgents.length === 0 ? (
              <div role="status" aria-busy="true" className="space-y-4 px-1.5 py-2">
                <div className="flex items-center gap-2 rounded-lg border border-accent/25 bg-accent-soft/30 px-2.5 py-2 text-[11.5px] text-accent-text">
                  <span className="size-2 animate-ping rounded-full bg-accent" />
                  <span>正在加载多智体编队与工具目录…</span>
                </div>
                {Array.from({ length: 3 }, (_, g) => (
                  <div key={`ag-g-${g}`} className="space-y-1.5">
                    <div className="h-3 w-32 animate-pulse rounded bg-surface" />
                    {Array.from({ length: 3 }, (_, i) => (
                      <div
                        key={`ag-sk-${g}-${i}`}
                        className="flex items-center justify-between gap-2.5 rounded-lg border border-border/50 bg-card/60 px-2.5 py-2.5"
                        style={{ opacity: Math.max(0.4, 1 - (g * 3 + i) * 0.06) }}
                      >
                        <div className="flex items-center gap-2.5">
                          <div className="size-2 animate-pulse rounded-full bg-surface" />
                          <div className="space-y-1.5">
                            <div className="h-3.5 w-28 animate-pulse rounded bg-surface" />
                            <div className="h-2.5 w-20 animate-pulse rounded bg-surface/80" />
                          </div>
                        </div>
                        <div className="h-4 w-7 animate-pulse rounded bg-surface" />
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ) : activeAgents.length === 0 ? (
              <div className="space-y-4 px-1.5">
                <div className="space-y-2 px-1">
                  <p className="text-[13px] font-medium text-text">尚未初始化标准多智体编队</p>
                  <p className="text-[11.5px] leading-relaxed text-text-3">
                    下方为将要创建的席位清单，主区展示各席位职责并提供初始化入口。
                  </p>
                </div>
                {presetGroups.map((group) => (
                  <div key={group.id} className="space-y-1">
                    <div className="px-2.5 pb-1 text-[11px] font-semibold text-text-3">{group.title}</div>
                    {group.items.map((p) => (
                      <div
                        key={p.name}
                        className="flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-text-3"
                      >
                        <div className="flex min-w-0 items-center gap-2.5">
                          <span className="size-2 shrink-0 rounded-full bg-text-3/40" />
                          <div className="min-w-0">
                            <div className="truncate text-[13px] font-medium">{p.label}</div>
                            <div className="flex items-center gap-1.5 font-mono text-[10.5px]">
                              <span>{STAGE_LABEL[p.stage] ?? p.stage}</span>
                              <span>·</span>
                              <span>{p.tools.length} 工具</span>
                            </div>
                          </div>
                        </div>
                        <span className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px]">待建</span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ) : (
              <div className="space-y-5">
                {groupedRoster.map((group) => (
                  <div key={group.id} className="space-y-1">
                    <div className="px-2.5 pb-1 text-[11px] font-semibold text-text-3">
                      {group.title}
                    </div>
                    {group.items.length === 0 ? (
                      <div className="px-2.5 py-1.5 text-[11.5px] text-text-3">暂无席位</div>
                    ) : (
                      group.items.map((agent) => {
                        const isSelected = selectedId === agent.id;
                        const isActive = agent.status === "active";
                        return (
                          <button
                            key={agent.id}
                            type="button"
                            onClick={() => {
                              setSelectedId(agent.id);
                              setConfirmDeleteId(null);
                            }}
                            className={cn(
                              "flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left transition",
                              isSelected
                                ? "bg-surface text-text"
                                : "text-text-2 hover:bg-surface/50 hover:text-text"
                            )}
                          >
                            <div className="flex min-w-0 items-center gap-2.5">
                              <span
                                className={cn(
                                  "size-2 shrink-0 rounded-full",
                                  isActive ? "bg-bull" : "bg-text-3/50"
                                )}
                              />
                              <div className="min-w-0">
                                <div className="truncate text-[13px] font-medium">
                                  {agent.name}
                                </div>
                                <div className="flex items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                                  <span>{STAGE_LABEL[agent.stage ?? agent.kind] ?? agent.kind}</span>
                                  <span>·</span>
                                  <span>{(agent.allowed_tools ?? []).length} 工具</span>
                                </div>
                              </div>
                            </div>
                            <span
                              className={cn(
                                "shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px]",
                                isActive ? "text-bull" : "text-text-3"
                              )}
                            >
                              {isActive ? "ON" : "OFF"}
                            </span>
                          </button>
                        );
                      })
                    )}
                  </div>
                ))}

                <div className="border-t border-border pt-3">
                  <Link
                    to="/research?tab=ai"
                    className="flex items-center justify-between rounded-lg px-2.5 py-2 text-[12px] text-accent-text transition hover:bg-accent-soft/40"
                  >
                    <span>前往 AI 投研室验证当前编排</span>
                    <ArrowRight className="size-3.5" />
                  </Link>
                </div>
              </div>
            )}
          </aside>
          )}

          {/* Right Inline Inspector Editor */}
          <section className="min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
            {agentsLoading && activeAgents.length === 0 ? (
              <div role="status" aria-busy="true" className="mx-auto max-w-[780px] space-y-5">
                <div className="flex items-center justify-between border-b border-border pb-4">
                  <div className="space-y-2">
                    <div className="h-6 w-48 animate-pulse rounded-lg bg-surface" />
                    <div className="h-3.5 w-72 animate-pulse rounded bg-surface/80" />
                  </div>
                  <div className="flex gap-2">
                    <div className="h-8 w-20 animate-pulse rounded-lg bg-surface" />
                    <div className="h-8 w-24 animate-pulse rounded-lg bg-surface" />
                  </div>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {Array.from({ length: 3 }, (_, i) => (
                    <div key={i} className="h-14 animate-pulse rounded-xl bg-surface/75" />
                  ))}
                </div>
                <div className="space-y-2">
                  <div className="h-3.5 w-28 animate-pulse rounded bg-surface" />
                  <div className="flex flex-wrap gap-2">
                    {Array.from({ length: 6 }, (_, i) => (
                      <div key={i} className="h-7 w-28 animate-pulse rounded-full bg-surface/80" />
                    ))}
                  </div>
                </div>
                <div className="h-44 animate-pulse rounded-xl bg-surface/70" />
              </div>
            ) : selectedId === "new" ? (
              <InlineAgentEditor
                key="new-agent"
                initial={null}
                catalog={catalog}
                defaultSymbol={meta.defaultSymbol}
                onCreated={(id) => setSelectedId(id)}
                onCancelNew={() => setSelectedId(activeAgents[0]?.id ?? null)}
              />
            ) : selectedAgent ? (
              <InlineAgentEditor
                key={`${selectedAgent.id}-${selectedAgent.system_prompt?.length ?? 0}-${(selectedAgent.allowed_tools ?? []).join(",")}`}
                initial={selectedAgent}
                catalog={catalog}
                defaultSymbol={meta.defaultSymbol}
                testSymbol={testSymbol}
                onTestSymbolChange={setTestSymbol}
                confirmDelete={confirmDeleteId === selectedAgent.id}
                onRequestDelete={() => setConfirmDeleteId(selectedAgent.id)}
                onCancelDelete={() => setConfirmDeleteId(null)}
                onConfirmDelete={() => {
                  del.mutate(selectedAgent.id, {
                    onSuccess: () => {
                      setConfirmDeleteId(null);
                      notify("已删除角色", selectedAgent.name, "bull");
                    },
                    onError: (e) => notify("删除失败", e instanceof Error ? e.message : "请重试", "bear"),
                  });
                }}
                onToggleActive={() =>
                  toggleAgent.mutate(selectedAgent.id, {
                    onSuccess: (res) =>
                      notify(
                        res.status === "active" ? "已启用席位" : "已暂停席位",
                        `${selectedAgent.name} 将在下次投研生效`,
                        "bull"
                      ),
                  })
                }
                onResetBuiltin={() => handleSyncPresets(selectedAgent.name)}
                onRunNow={(sym) => {
                  const targetSym = sym.trim() || selectedAgent.watch_symbols?.[0] || meta.defaultSymbol;
                  runAgent.mutate(
                    {
                      id: selectedAgent.id,
                      symbol: targetSym,
                    },
                    {
                      onSuccess: () => {
                        notify("已发起试跑", `任务已入队（标的 ${targetSym}），切换到巡检记录查看`, "bull");
                        setTab("runs");
                      },
                      onError: (e) => notify("试跑失败", e instanceof Error ? e.message : "请重试", "bear"),
                    }
                  );
                }}
                runningNow={runAgent.isPending}
              />
            ) : activeAgents.length === 0 ? (
              <PresetRosterPreview
                catalog={catalog}
                loading={catalogLoading}
                pending={syncPresets.isPending}
                onSync={() => handleSyncPresets()}
              />
            ) : (
              <div className="flex h-64 flex-col items-center justify-center gap-2 text-center text-[13px] text-text-3">
                <Bot className="size-6" />
                <span>在左侧选择一个 Agent 角色查看或编辑配置，或点击右上角「新建角色」。</span>
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB 2: Editable Research Skills Studio */}
      {tab === "skills" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
          <aside className="max-h-[36vh] w-full shrink-0 overflow-y-auto border-b border-border bg-bg/40 px-3 py-4 lg:max-h-none lg:w-[296px] lg:border-r lg:border-b-0">
            <div className="mb-3 px-2">
              <VoltButton size="sm" variant="secondary" className="w-full" onClick={() => setSelectedSkillName("new")}>
                <Plus className="size-3.5" /> 新建自定义技能 / 纪律
              </VoltButton>
            </div>
            <div className="space-y-1">
              {(catalog?.skills ?? []).map((sk) => {
                const active = selectedSkillName !== "new" && selectedSkill?.name === sk.name;
                return (
                  <button
                    key={sk.name}
                    type="button"
                    onClick={() => setSelectedSkillName(sk.name)}
                    className={cn(
                      "flex w-full flex-col items-start gap-0.5 rounded-lg px-3 py-2.5 text-left transition",
                      active ? "bg-surface text-text" : "text-text-2 hover:bg-surface/50 hover:text-text"
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2 text-[13px] font-medium">
                      <span className="flex min-w-0 items-center gap-2">
                        <BookOpen className="size-3.5 shrink-0 text-accent-text" />
                        <span className="truncate">{sk.name}</span>
                      </span>
                      <span
                        className={cn(
                          "size-1.5 shrink-0 rounded-full",
                          sk.enabled === false ? "bg-text-3" : "bg-bull"
                        )}
                      />
                    </div>
                    <div className="line-clamp-1 text-[11.5px] text-text-3">{sk.description}</div>
                  </button>
                );
              })}
            </div>
          </aside>

          <section className="min-w-0 flex-1 overflow-y-auto px-6 py-6 sm:px-10">
            <InlineSkillEditor
              key={selectedSkillName === "new" ? "new-skill" : selectedSkill?.name ?? "empty"}
              initial={selectedSkillName === "new" ? null : selectedSkill}
              onSaved={(name) => setSelectedSkillName(name)}
              onDeleted={() => setSelectedSkillName(catalog?.skills?.[0]?.name ?? null)}
            />
          </section>
        </div>
      )}

      {/* TAB 3: External MCP Client Servers Manager */}
      {tab === "mcp" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
          <aside className="max-h-[36vh] w-full shrink-0 overflow-y-auto border-b border-border bg-bg/40 px-3 py-4 lg:max-h-none lg:w-[296px] lg:border-r lg:border-b-0">
            <div className="mb-3 px-2">
              <VoltButton size="sm" variant="primary" className="w-full" onClick={() => setSelectedMcpId("new")}>
                <Plus className="size-3.5" /> 挂载外部 MCP 服务器
              </VoltButton>
            </div>
            {(mcpServers ?? []).length === 0 ? (
              <div className="px-3 py-6 text-center text-[12px] leading-relaxed text-text-3">
                尚未挂载外部 MCP（如 Tavily MCP、Firecrawl MCP、券商/数据 MCP）。挂载并测试连通后，其工具会自动出现在角色工具白名单中，也可设为按轨道自动挂载。
              </div>
            ) : (
              <div className="space-y-1">
                {(mcpServers ?? []).map((srv) => {
                  const active = selectedMcpId === srv.id;
                  return (
                    <button
                      key={srv.id}
                      type="button"
                      onClick={() => setSelectedMcpId(srv.id)}
                      className={cn(
                        "flex w-full flex-col items-start gap-1 rounded-lg px-3 py-2.5 text-left transition",
                        active ? "bg-surface text-text" : "text-text-2 hover:bg-surface/50 hover:text-text"
                      )}
                    >
                      <div className="flex w-full items-center justify-between gap-2 text-[13px] font-medium">
                        <span className="flex min-w-0 items-center gap-2">
                          <Plug className="size-3.5 shrink-0 text-accent-text" />
                          <span className="truncate">{srv.label}</span>
                        </span>
                        <span
                          className={cn(
                            "size-1.5 shrink-0 rounded-full",
                            srv.status === "active"
                              ? "bg-bull"
                              : srv.status === "error"
                              ? "bg-bear"
                              : "bg-text-3"
                          )}
                        />
                      </div>
                      <div className="font-mono text-[11px] text-text-3">
                        {srv.discovered_tools.length} 个工具 · {srv.enabled ? "已启用" : "已停用"}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </aside>

          <section className="min-w-0 flex-1 overflow-y-auto px-6 py-6 sm:px-10">
            <InlineMcpEditor
              key={selectedMcpId === "new" ? "new-mcp" : selectedMcp?.id ?? "empty-mcp"}
              initial={selectedMcpId === "new" ? null : selectedMcp}
              onCreated={(id) => setSelectedMcpId(id)}
              onDeleted={() => setSelectedMcpId(null)}
            />
          </section>
        </div>
      )}

      {/* TAB 3: Execution History Table (Flat, clean, zero card nesting) */}
      {tab === "runs" && (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-[1040px] px-5 py-6 sm:px-8">
          {(tasks ?? []).length === 0 ? (
            <div className="py-16 text-center text-[13px] text-text-3">
              暂无 Agent 巡检或试跑任务记录。在「角色编排」右侧点击「立即试跑」即可触发一次真实推演。
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-border">
              <table className="w-full min-w-[640px] border-collapse text-left text-[12.5px]">
                <thead>
                  <tr className="border-b border-border bg-surface/60 text-[11.5px] font-medium text-text-3">
                    <th className="px-4 py-2.5">状态</th>
                    <th className="px-4 py-2.5">角色 / 标的</th>
                    <th className="px-4 py-2.5">输出摘要 / 报错</th>
                    <th className="px-4 py-2.5 text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {(tasks ?? []).map((t) => (
                    <tr key={t.task_id} className="transition hover:bg-surface/40">
                      <td className="px-4 py-3 align-top font-mono text-[11.5px]">
                        <span
                          className={cn(
                            "inline-flex items-center gap-1.5",
                            t.status === "completed"
                              ? "text-bull"
                              : t.status === "failed"
                              ? "text-bear"
                              : "text-accent-text"
                          )}
                        >
                          <span
                            className={cn(
                              "size-1.5 rounded-full",
                              t.status === "completed"
                                ? "bg-bull"
                                : t.status === "failed"
                                ? "bg-bear"
                                : "animate-pulse bg-accent"
                            )}
                          />
                          {formatStatusCn(t.status)}
                        </span>
                      </td>
                      <td className="px-4 py-3 align-top">
                        <div className="font-medium text-text">Agent #{t.agent_id}</div>
                        <div className="flex items-center gap-1 font-mono text-[11px] text-text-3">
                          <Clock className="size-3" />
                          <span>{t.created_at ? String(t.created_at).slice(0, 19).replace("T", " ") : "-"}</span>
                        </div>
                      </td>
                      <td className="max-w-[420px] px-4 py-3 align-top text-text-2">
                        {t.result?.summary && <p className="line-clamp-2">{t.result.summary}</p>}
                        {t.error_message && (
                          <p className="break-all font-mono text-[11.5px] text-bear">{t.error_message}</p>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right align-top">
                        {(t.status === "pending" || t.status === "running") &&
                          (confirmCancelTaskId === t.task_id ? (
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() =>
                                  cancelTask.mutate(t.task_id, {
                                    onSuccess: () => {
                                      setConfirmCancelTaskId(null);
                                      notify("已中止任务", t.task_id, "amber");
                                    },
                                  })
                                }
                                className="rounded bg-bear px-2 py-0.5 text-[11px] font-semibold text-on-bear"
                              >
                                确认中止
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmCancelTaskId(null)}
                                className="text-[11px] text-text-3"
                              >
                                取消
                              </button>
                            </div>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmCancelTaskId(t.task_id)}
                              className="text-[11.5px] text-text-3 hover:text-bear"
                            >
                              中止
                            </button>
                          ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * First-run surface for a workspace with no agent seats yet. It previews the exact presets the
 * sync action would create, read from the server catalog, so the page never shows an empty stage
 * and never claims a seat count it has not loaded.
 */
function PresetRosterPreview({
  catalog,
  loading,
  pending,
  onSync,
}: {
  catalog: AgentFrameworkCatalog | undefined;
  loading: boolean;
  pending: boolean;
  onSync: () => void;
}) {
  const presets = catalog?.presets ?? null;

  const groups = useMemo(() => groupPresetsByTrack(presets ?? []), [presets]);

  if (loading) {
    return (
      <div role="status" aria-busy="true" className="mx-auto max-w-[1080px] space-y-5">
        <div className="space-y-2 border-b border-border pb-4">
          <div className="h-6 w-64 animate-pulse rounded-lg bg-surface" />
          <div className="h-3.5 w-96 animate-pulse rounded bg-surface/80" />
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="h-32 animate-pulse rounded-xl bg-surface/70" />
          ))}
        </div>
      </div>
    );
  }

  if (!presets || presets.length === 0) {
    return (
      <div className="mx-auto max-w-[1080px]">
        <div className="rounded-xl border border-border bg-surface/40 px-5 py-6 text-[12.5px] leading-relaxed text-text-2">
          {presets
            ? "服务端未提供标准席位规格，无法预览编队；可使用右上角「同步 V5 编队」重试。"
            : "席位目录暂不可用，无法预览标准编队；可使用右上角「同步 V5 编队」重试。"}
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1080px] space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-border pb-5">
        <div className="space-y-1.5">
          <h2 className="font-display text-[20px] font-bold tracking-[-0.015em] text-text">
            标准 V5 双轨编队尚未初始化
          </h2>
          <p className="max-w-[62ch] text-[12.5px] leading-relaxed text-text-2">
            下列 {presets.length} 个席位来自服务端内置规格，初始化后会写入席位库，并可在 AI 投研室中调用。
          </p>
        </div>
        <VoltButton size="sm" variant="primary" disabled={pending} onClick={onSync}>
          <Sparkles className="size-3.5" /> 一键初始化 {presets.length} 席编队
        </VoltButton>
      </div>

      {groups.map((group) => (
        <section key={group.id} className="space-y-2.5">
          <div className="flex items-center gap-2">
            <h3 className="text-[11px] font-semibold text-text-3">{group.title}</h3>
            <span className="font-mono text-[10.5px] text-text-3">{group.items.length}</span>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {group.items.map((p) => (
              <div key={p.name} className="rounded-xl border border-border bg-surface/50 p-4">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div
                      className="line-clamp-2 text-[13px] font-semibold leading-snug text-text"
                      title={p.label}
                    >
                      {p.label}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[10.5px] text-text-3" title={p.name}>
                      {p.name}
                    </div>
                  </div>
                  <span className="shrink-0 rounded-full border border-border px-2 py-0.5 font-mono text-[10px] text-text-3">
                    未初始化
                  </span>
                </div>
                <p className="mt-2.5 line-clamp-3 text-[11.5px] leading-relaxed text-text-2">
                  {p.description}
                </p>
                <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[10.5px] text-text-3">
                  <span>{STAGE_LABEL[p.stage] ?? p.stage}</span>
                  <span>·</span>
                  <span>{p.tools.length} 工具</span>
                  <span>·</span>
                  <span>{p.steps} 步</span>
                </div>
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function InlineAgentEditor({
  initial,
  catalog,
  defaultSymbol,
  testSymbol = "",
  onTestSymbolChange,
  confirmDelete,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
  onToggleActive,
  onResetBuiltin,
  onRunNow,
  runningNow,
  onCreated,
  onCancelNew,
}: {
  initial: AgentProfile | null;
  catalog?: AgentFrameworkCatalog;
  defaultSymbol: string;
  testSymbol?: string;
  onTestSymbolChange?: (v: string) => void;
  confirmDelete?: boolean;
  onRequestDelete?: () => void;
  onCancelDelete?: () => void;
  onConfirmDelete?: () => void;
  onToggleActive?: () => void;
  onResetBuiltin?: () => void;
  onRunNow?: (sym: string) => void;
  runningNow?: boolean;
  onCreated?: (id: number) => void;
  onCancelNew?: () => void;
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

    if (initial) {
      update.mutate(
        { id: initial.id, ...body },
        {
          onSuccess: () => notify("配置已保存", `${body.name} 将在下次投研中实时生效`, "bull"),
          onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
        }
      );
    } else {
      create.mutate(body, {
        onSuccess: (created) => {
          notify("角色已创建", `${body.name} 已加入 TradingAgents 编排`, "bull");
          onCreated?.(created.id);
        },
        onError: (e) => notify("创建失败", e instanceof Error ? e.message : "请重试", "bear"),
      });
    }
  };

  const isActive = initial?.status === "active";

  return (
    <div className="mx-auto max-w-[780px] space-y-6 pb-8">
      {/* Inspector Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div className="space-y-0.5">
          <h2 className="font-display text-[20px] font-bold text-text">
            {initial ? initial.name : "新建自定义 Agent 角色"}
          </h2>
          <p className="text-[12.5px] text-text-3">
            {initial?.is_builtin
              ? "内置核心角色 · 修改工具或提示词会实时覆盖默认模板"
              : "自定义角色 · 可挂载到 Stage 1 并发取证或设为定时巡检猎手"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {initial && onToggleActive && (
            <button
              type="button"
              onClick={onToggleActive}
              className={cn(
                "rounded-lg border px-3 py-1.5 text-[12px] font-medium transition",
                isActive
                  ? "border-bull/40 bg-bull-soft/40 text-bull"
                  : "border-border bg-surface text-text-2 hover:text-text"
              )}
            >
              {isActive ? "运行中 · 点击暂停" : "已暂停 · 点击启用"}
            </button>
          )}
          {initial?.is_builtin && onResetBuiltin && (
            <button
              type="button"
              onClick={onResetBuiltin}
              className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-[12px] text-text-2 transition hover:border-border-hover hover:text-text"
              title="还原为 TradingAgents 默认指令与工具"
            >
              <RotateCcw className="size-3.5" /> 恢复默认
            </button>
          )}
          {initial && !initial.is_builtin && onRequestDelete && (
            confirmDelete ? (
              <div className="inline-flex items-center gap-1.5 rounded-lg border border-bear/45 bg-bear-soft px-2.5 py-1 text-[12px]">
                <button type="button" onClick={onConfirmDelete} className="font-semibold text-bear">
                  确认删除
                </button>
                <button type="button" onClick={onCancelDelete} className="text-text-2">
                  取消
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={onRequestDelete}
                className="rounded-lg border border-border p-1.5 text-text-3 transition hover:border-bear/45 hover:text-bear"
                title="删除此角色"
              >
                <Trash2 className="size-3.5" />
              </button>
            )
          )}
          {!initial && onCancelNew && (
            <VoltButton size="sm" variant="secondary" onClick={onCancelNew}>
              取消
            </VoltButton>
          )}
          <VoltButton size="sm" variant="primary" disabled={!name.trim() || pending} onClick={submit}>
            <Save className="size-3.5" />
            {pending ? "保存中…" : initial ? "保存变更" : "创建角色"}
          </VoltButton>
        </div>
      </div>

      {/* Section 1: Identity & Routing */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">角色标识名</span>
          <input
            value={name}
            disabled={Boolean(initial?.is_builtin)}
            onChange={(e) => setName(e.target.value)}
            placeholder="例如：value_moat_analyst"
            className={cn(inputCls, initial?.is_builtin && "opacity-60")}
          />
        </label>

        <div className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">编排阶段</span>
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
        </div>

        <label className="space-y-1.5 sm:col-span-2">
          <span className="text-[12px] font-medium text-text-2">职责简述</span>
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="一句话描述该角色负责的分析维度与检查重点"
            className={inputCls}
          />
        </label>

        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">模型分层 / 指定模型</span>
          <input
            value={model}
            onChange={(e) => setModel(e.target.value)}
            placeholder="fast / reasoning / default"
            className={inputCls}
          />
        </label>

        <label className="space-y-1.5">
          <div className="flex items-center justify-between text-[12px]">
            <span className="font-medium text-text-2">单次推演最大步数</span>
            <span className="font-mono text-accent-text">{maxTurns} 步</span>
          </div>
          <input
            type="range"
            min={1}
            max={12}
            step={1}
            value={maxTurns}
            onChange={(e) => setMaxTurns(Number(e.target.value))}
            className="mt-2 h-2 w-full cursor-pointer accent-accent"
          />
        </label>
      </div>

      {/* Section 2: Tool Whitelist Matrix */}
      <div className="space-y-3 border-t border-border pt-6">
        <div className="flex items-baseline justify-between">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-text">
            <Wrench className="size-4 text-accent-text" />
            <span>授权调用的实盘工具</span>
          </div>
          <span className="font-mono text-[11.5px] text-text-3">
            已勾选 {allowedTools.length} / {catalog?.tools?.length ?? 10}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {(catalog?.tools ?? []).map((t) => {
            const checked = allowedTools.includes(t.name);
            return (
              <button
                key={t.name}
                type="button"
                onClick={() => toggleTool(t.name)}
                className={cn(
                  "flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-left transition",
                  checked
                    ? "border-accent/55 bg-accent-soft/35 text-text"
                    : "border-border bg-transparent text-text-2 hover:border-border-hover"
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded border",
                    checked ? "border-accent bg-accent text-on-accent" : "border-border bg-surface"
                  )}
                >
                  {checked && <Check className="size-3" />}
                </span>
                <div className="min-w-0">
                  <div className="text-[12.5px] font-medium">{t.label}</div>
                  <div className="mt-0.5 line-clamp-1 text-[11px] text-text-3">{t.description}</div>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Section 3: System Instructions */}
      <div className="space-y-2 border-t border-border pt-6">
        <div className="flex items-baseline justify-between">
          <span className="text-[14px] font-semibold text-text">系统指令 Prompt</span>
          <span className="text-[11.5px] text-text-3">要求每个数据结论引用 [E#] 证据编号</span>
        </div>
        <textarea
          rows={7}
          value={systemPrompt}
          onChange={(e) => setSystemPrompt(e.target.value)}
          placeholder="定义该角色的视角、分析框架、证伪原则与输出格式…"
          className={cn(inputCls, "resize-y font-mono text-[12.5px] leading-relaxed")}
        />
      </div>

      {/* Section 4: Schedule & Quick Live Run */}
      <div className="space-y-4 border-t border-border pt-6">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="space-y-1.5">
            <span className="text-[12px] font-medium text-text-2">触发方式</span>
            <VoltSelect
              label="触发方式"
              value={triggerType}
              onChange={setTriggerType}
              options={[
                { value: "manual", label: "按需触发" },
                { value: "schedule", label: "定时自动巡检" },
              ]}
            />
          </div>
          <label className="space-y-1.5">
            <span className="text-[12px] font-medium text-text-2">巡检标的池（逗号分隔）</span>
            <input
              value={watchSymbolsText}
              onChange={(e) => setWatchSymbolsText(e.target.value)}
              placeholder="300750.SZ, BTC/USDT"
              className={inputCls}
            />
          </label>
          <div className="space-y-1.5">
            <span className="text-[12px] font-medium text-text-2">产出落库</span>
            <VoltSelect
              label="产出落库"
              value={outputTarget}
              onChange={setOutputTarget}
              options={[
                { value: "inbox", label: "投研档案" },
                { value: "signals", label: "档案 + 信号中心" },
                { value: "growth", label: "档案 + 自动存 RAG" },
              ]}
            />
          </div>
        </div>

        {initial && onRunNow && (
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-surface/40 px-3.5 py-2.5">
            <span className="text-[12px] font-medium text-text-2">快速试跑该角色：</span>
            <input
              value={testSymbol}
              onChange={(e) => onTestSymbolChange?.(e.target.value)}
              placeholder={`输入标的，默认 ${initial.watch_symbols?.[0] || defaultSymbol}`}
              className="min-w-[160px] flex-1 rounded-md border border-border bg-card px-2.5 py-1 font-mono text-[12px] text-text focus:border-accent/60 focus:outline-none"
            />
            <VoltButton size="sm" variant="secondary" disabled={runningNow} onClick={() => onRunNow(testSymbol)}>
              <Play className="size-3.5" />
              {runningNow ? "派发中…" : "立即试跑"}
            </VoltButton>
          </div>
        )}
      </div>
    </div>
  );
}

const ALL_MARKETS_OPTS = [
  { id: "all", label: "全市场" },
  { id: "a_share", label: "沪深 A 股" },
  { id: "hk_stock", label: "港股" },
  { id: "us_stock", label: "美股" },
  { id: "crypto", label: "加密货币" },
  { id: "crypto_dex", label: "链上 DEX" },
];

const ALL_TRACK_OPTS = [
  { id: "all", label: "双轨通用" },
  { id: "fundamental_deep", label: "Track A · 基本面与财报预测" },
  { id: "tactical_momentum", label: "Track B · 短线异动与识庄" },
];

function InlineSkillEditor({
  initial,
  onSaved,
  onDeleted,
}: {
  initial: ResearchSkillItem | null;
  onSaved: (name: string) => void;
  onDeleted: () => void;
}) {
  const { notify } = useToast();
  const upsert = useUpsertResearchSkill();
  const del = useDeleteResearchSkill();

  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [markets, setMarkets] = useState<string[]>(initial?.markets ?? ["all"]);
  const [tracks, setTracks] = useState<string[]>(initial?.tracks ?? ["all"]);
  const [instructions, setInstructions] = useState(initial?.instructions ?? "");
  const [enabled, setEnabled] = useState(initial?.enabled !== false);

  const toggleArr = (arr: string[], setArr: (v: string[]) => void, val: string) => {
    if (val === "all") {
      setArr(["all"]);
      return;
    }
    const withoutAll = arr.filter((x) => x !== "all");
    const next = withoutAll.includes(val) ? withoutAll.filter((x) => x !== val) : [...withoutAll, val];
    setArr(next.length ? next : ["all"]);
  };

  const handleSave = () => {
    if (!name.trim() || !instructions.trim()) {
      notify("请补全信息", "技能名称与规则正文不能为空", "amber");
      return;
    }
    upsert.mutate(
      {
        name: name.trim(),
        description: description.trim(),
        markets,
        tracks,
        instructions: instructions.trim(),
        enabled,
      },
      {
        onSuccess: (res) => {
          notify("技能已保存", `${res.name} 已实时生效于下次投研`, "bull");
          onSaved(res.name);
        },
        onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  return (
    <div className="mx-auto max-w-[780px] space-y-5 pb-8">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div>
          <h2 className="font-display text-[20px] font-bold text-text">
            {initial ? initial.name : "新建自定义投研技能 / 纪律"}
          </h2>
          <p className="text-[12.5px] text-text-3">
            {initial?.is_builtin
              ? "内置技能 · 修改后将保存为当前租户覆盖版本，可随时恢复内置默认"
              : "自定义技能 · 按所选市场与轨道自动注入所有专精分析师与 CIO 的系统指令"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setEnabled((v) => !v)}
            className={cn(
              "rounded-lg border px-3 py-1.5 text-[12px] font-medium transition",
              enabled
                ? "border-bull/35 bg-bull-soft/30 text-bull"
                : "border-border bg-surface text-text-3"
            )}
          >
            {enabled ? "已启用" : "已禁用"}
          </button>
          {initial && (initial.id != null || !initial.is_builtin) && (
            <VoltButton
              size="sm"
              variant="secondary"
              disabled={del.isPending}
              onClick={() =>
                del.mutate(initial.name, {
                  onSuccess: (r) => {
                    notify(
                      r.reset_to_builtin ? "已恢复内置模板" : "已删除技能",
                      initial.name,
                      "bull"
                    );
                    onDeleted();
                  },
                })
              }
            >
              {initial.is_builtin ? <RotateCcw className="size-3.5" /> : <Trash2 className="size-3.5" />}
              {initial.is_builtin ? "恢复默认" : "删除"}
            </VoltButton>
          )}
          <VoltButton size="sm" variant="primary" disabled={upsert.isPending} onClick={handleSave}>
            <Save className="size-3.5" />
            {upsert.isPending ? "保存中…" : "保存技能"}
          </VoltButton>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">技能标识名（英文/短横线）</span>
          <input
            value={name}
            disabled={Boolean(initial)}
            onChange={(e) => setName(e.target.value)}
            placeholder="如 semi-cycle-check"
            className={cn(inputCls, initial && "opacity-70")}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">简短说明</span>
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="一句话说明该技能的检查重点"
            className={inputCls}
          />
        </label>
      </div>

      <div className="space-y-2">
        <span className="text-[12px] font-medium text-text-2">适用投研轨道</span>
        <div className="flex flex-wrap gap-2">
          {ALL_TRACK_OPTS.map((opt) => {
            const on = tracks.includes(opt.id);
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => toggleArr(tracks, setTracks, opt.id)}
                className={cn(
                  "rounded-lg border px-2.5 py-1 text-[12px] transition",
                  on
                    ? "border-accent/50 bg-accent-soft text-accent-text font-semibold"
                    : "border-border bg-surface/50 text-text-2 hover:text-text"
                )}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      <div className="space-y-2">
        <span className="text-[12px] font-medium text-text-2">适用市场范围</span>
        <div className="flex flex-wrap gap-2">
          {ALL_MARKETS_OPTS.map((opt) => {
            const on = markets.includes(opt.id);
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => toggleArr(markets, setMarkets, opt.id)}
                className={cn(
                  "rounded-lg border px-2.5 py-1 text-[12px] transition",
                  on
                    ? "border-accent/50 bg-accent-soft text-accent-text font-semibold"
                    : "border-border bg-surface/50 text-text-2 hover:text-text"
                )}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      <label className="block space-y-1.5">
        <span className="text-[12px] font-medium text-text-2">技能规则与检查清单（Markdown）</span>
        <textarea
          rows={12}
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          placeholder="写明模型在分析时必须遵守的分析步骤、数据核验要求或风控红线…"
          className={cn(inputCls, "font-mono text-[12.5px] leading-[1.7]")}
        />
      </label>
    </div>
  );
}

function InlineMcpEditor({
  initial,
  onCreated,
  onDeleted,
}: {
  initial: ExternalMcpServerItem | null;
  onCreated: (id: number) => void;
  onDeleted: () => void;
}) {
  const { notify } = useToast();
  const create = useCreateExternalMcpServer();
  const update = useUpdateExternalMcpServer();
  const del = useDeleteExternalMcpServer();
  const test = useTestExternalMcpServer();

  const [name, setName] = useState(initial?.name ?? "");
  const [label, setLabel] = useState(initial?.label ?? "");
  const [baseUrl, setBaseUrl] = useState(initial?.base_url ?? "");
  const [apiKey, setApiKey] = useState("");
  const [enabled, setEnabled] = useState(initial?.enabled !== false);
  const [autoTracks, setAutoTracks] = useState<string[]>(initial?.auto_attach_tracks ?? []);

  const toggleTrack = (val: string) => {
    setAutoTracks((prev) => (prev.includes(val) ? prev.filter((x) => x !== val) : [...prev, val]));
  };

  const handleSave = () => {
    if (!name.trim() || !baseUrl.trim()) {
      notify("请补全信息", "标识名称与 MCP Endpoint URL 不能为空", "amber");
      return;
    }
    const payload = {
      name: name.trim(),
      label: label.trim() || name.trim(),
      base_url: baseUrl.trim(),
      api_key: apiKey.trim() || null,
      enabled,
      auto_attach_tracks: autoTracks,
    };
    if (initial) {
      update.mutate(
        { id: initial.id, ...payload },
        {
          onSuccess: () => {
            setApiKey("");
            notify("MCP 配置已保存", "点击「测试连通并发现工具」即可刷新远端工具列表", "bull");
          },
          onError: (e) => notify("保存失败", e instanceof Error ? e.message : "请重试", "bear"),
        }
      );
    } else {
      create.mutate(payload, {
        onSuccess: (srv) => {
          setApiKey("");
          notify("已挂载外部 MCP", "请点击「测试连通并发现工具」拉取工具清单", "bull");
          onCreated(srv.id);
        },
        onError: (e) => notify("挂载失败", e instanceof Error ? e.message : "请重试", "bear"),
      });
    }
  };

  return (
    <div className="mx-auto max-w-[780px] space-y-5 pb-8">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div>
          <h2 className="font-display text-[20px] font-bold text-text">
            {initial ? initial.label : "挂载外部 MCP 服务器（JSON-RPC 2.0 / Streamable HTTP）"}
          </h2>
          <p className="text-[12.5px] text-text-3">
            接入外部金融数据、全网爬虫或知识库 MCP；测试发现的工具可直接绑定给任意 Agent，或按轨道自动接入实盘证据账本 `[E#]`。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {initial && (
            <>
              <VoltButton
                size="sm"
                variant="secondary"
                disabled={test.isPending}
                onClick={() =>
                  test.mutate(initial.id, {
                    onSuccess: (res) =>
                      notify(
                        res.ok ? "MCP 连通成功" : "MCP 连通失败",
                        res.ok ? `发现 ${res.tools_count} 个工具 (${res.latency_ms ?? 0}ms)` : res.error || "请检查地址与密钥",
                        res.ok ? "bull" : "bear"
                      ),
                    onError: (e) => notify("测试异常", e instanceof Error ? e.message : "请重试", "bear"),
                  })
                }
              >
                <RefreshCw className={cn("size-3.5", test.isPending && "animate-spin")} />
                {test.isPending ? "探测中…" : "测试连通并发现工具"}
              </VoltButton>
              <VoltButton
                size="sm"
                variant="secondary"
                disabled={del.isPending}
                onClick={() =>
                  del.mutate(initial.id, {
                    onSuccess: () => {
                      notify("已移除 MCP 服务器", initial.label, "bull");
                      onDeleted();
                    },
                  })
                }
              >
                <Trash2 className="size-3.5" /> 移除
              </VoltButton>
            </>
          )}
          <VoltButton
            size="sm"
            variant="primary"
            disabled={create.isPending || update.isPending}
            onClick={handleSave}
          >
            <Save className="size-3.5" /> 保存配置
          </VoltButton>
        </div>
      </div>

      {initial?.last_error && (
        <div className="rounded-lg border border-bear/35 bg-bear-soft/15 px-3.5 py-2.5 font-mono text-[12px] text-bear">
          最近报错：{initial.last_error}
        </div>
      )}

      {!initial && (
        <div className="space-y-2 rounded-xl border border-accent/25 bg-accent-soft/15 p-3.5">
          <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-accent-text">
            官方券商 / 交易所 Agent MCP 快捷模板（点击一键填入）
          </div>
          <div className="flex flex-wrap gap-2">
            {[
              {
                name: "futu-official-mcp",
                label: "富途官方 MCP（免 OpenD · 130+ 工具）",
                url: "https://mcp.futunn.com/mcp",
                tracks: ["fundamental_deep", "tactical_momentum"],
              },
              {
                name: "binance-agentic-mcp",
                label: "Binance Agentic MCP（OAuth 免密钥）",
                url: "https://agent.binance.com/mcp/agentic",
                tracks: ["tactical_momentum"],
              },
              {
                name: "okx-trade-mcp",
                label: "OKX Trade MCP（自托管 HTTP 桥接）",
                url: "http://127.0.0.1:8788/mcp",
                tracks: ["tactical_momentum"],
              },
            ].map((tpl) => (
              <button
                key={tpl.name}
                type="button"
                onClick={() => {
                  setName(tpl.name);
                  setLabel(tpl.label);
                  setBaseUrl(tpl.url);
                  setAutoTracks(tpl.tracks);
                }}
                className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-[11.5px] font-medium text-text transition hover:border-accent hover:text-accent-text"
              >
                + {tpl.label}
              </button>
            ))}
          </div>
          <p className="text-[11px] text-text-3">
            富途官方 MCP 与 Binance Agentic MCP 均使用 OAuth Bearer Token（填入下方「鉴权密钥」框即可免 OpenD / 免 API Key 直连）；OKX 标准现货与合约交易已通过原生 V5 REST 适配器内置支持。
          </p>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">服务器标识（英文短横线）</span>
          <input
            value={name}
            disabled={Boolean(initial)}
            onChange={(e) => setName(e.target.value)}
            placeholder="如 firecrawl-mcp"
            className={cn(inputCls, initial && "opacity-70")}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">显示名称</span>
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="如 Firecrawl 全网爬虫 MCP"
            className={inputCls}
          />
        </label>
      </div>

      <label className="block space-y-1.5">
        <span className="text-[12px] font-medium text-text-2">MCP Endpoint URL（Streamable HTTP / JSON-RPC 2.0）</span>
        <input
          value={baseUrl}
          onChange={(e) => setBaseUrl(e.target.value)}
          placeholder="https://mcp.example.com/mcp"
          className={cn(inputCls, "font-mono")}
        />
      </label>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">
            Bearer Token / API Key（租户加密存储{initial?.has_credentials ? " · 已配置，留空保持不变" : ""}）
          </span>
          <input
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder={initial?.has_credentials ? "••••••••（留空不修改）" : "可选：输入鉴权密钥"}
            className={cn(inputCls, "font-mono")}
          />
        </label>
        <div className="space-y-1.5">
          <span className="text-[12px] font-medium text-text-2">状态</span>
          <button
            type="button"
            onClick={() => setEnabled((v) => !v)}
            className={cn(
              "block w-full rounded-lg border px-3 py-2 text-left text-[13px] font-medium transition",
              enabled
                ? "border-bull/35 bg-bull-soft/20 text-bull"
                : "border-border bg-surface/50 text-text-3"
            )}
          >
            {enabled ? "已启用（允许投研 Agent 调用）" : "已停用"}
          </button>
        </div>
      </div>

      <div className="space-y-2">
        <span className="text-[12px] font-medium text-text-2">
          自动挂载轨道（不选则仅在角色工具白名单手动勾选时调用）
        </span>
        <div className="flex flex-wrap gap-2">
          {ALL_TRACK_OPTS.map((opt) => {
            const on = autoTracks.includes(opt.id);
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => toggleTrack(opt.id)}
                className={cn(
                  "rounded-lg border px-2.5 py-1 text-[12px] transition",
                  on
                    ? "border-accent/50 bg-accent-soft text-accent-text font-semibold"
                    : "border-border bg-surface/50 text-text-2 hover:text-text"
                )}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      {initial && (
        <div className="space-y-2 border-t border-border pt-4">
          <div className="flex items-center justify-between">
            <span className="text-[12.5px] font-semibold text-text">
              已发现的远端 MCP 工具（{initial.discovered_tools.length}）
            </span>
            <span className="font-mono text-[11px] text-text-3">状态：{formatStatusCn(initial.status)}</span>
          </div>
          {initial.discovered_tools.length === 0 ? (
            <p className="text-[12px] text-text-3">点击上方「测试连通并发现工具」拉取远端工具列表。</p>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {initial.discovered_tools.map((t) => (
                <div key={t.name} className="rounded-lg border border-border bg-surface/40 p-3">
                  <div className="font-mono text-[12px] font-semibold text-accent-text">
                    mcp:{initial.name}:{t.name}
                  </div>
                  <div className="mt-1 line-clamp-2 text-[11.5px] text-text-2">
                    {t.description || "无描述"}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
