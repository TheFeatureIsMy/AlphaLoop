import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  Bot,
  Check,
  Clock,
  Play,
  Plus,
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

type StudioTab = "pipeline" | "skills" | "runs";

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

const inputCls =
  "w-full rounded-lg border border-border bg-surface/60 px-3 py-2 text-[13px] text-text transition placeholder:text-text-3 focus:border-accent/60 focus:outline-none";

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
  const [selectedId, setSelectedId] = useState<number | "new" | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [confirmCancelTaskId, setConfirmCancelTaskId] = useState<string | null>(null);
  const [selectedSkillName, setSelectedSkillName] = useState<string | null>(null);
  const [testSymbol, setTestSymbol] = useState("");

  const activeAgents = useMemo(
    () => (agents ?? []).filter((a) => a.status !== "archived" && a.name !== "AI Research Committee"),
    [agents]
  );

  const builtinSeededCount = useMemo(
    () => activeAgents.filter((a) => a.is_builtin).length,
    [activeAgents]
  );
  const totalPresets = catalog?.presets?.length ?? 6;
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

  const selectedAgent = useMemo(
    () => (typeof selectedId === "number" ? activeAgents.find((a) => a.id === selectedId) ?? null : null),
    [activeAgents, selectedId]
  );

  const groupedRoster = useMemo(() => {
    const s1 = activeAgents.filter((a) => (a.stage ?? a.kind) === "specialist" || a.kind === "research");
    const s2 = activeAgents.filter((a) => {
      const s = a.stage ?? a.kind;
      return s === "bull" || s === "bear";
    });
    const s3 = activeAgents.filter((a) => {
      const s = a.stage ?? a.kind;
      return s === "judge" || s === "hunter" || s === "signal" || s === "ops";
    });
    return [
      { id: "s1", title: "Stage 1 · 专精调研席", items: s1 },
      { id: "s2", title: "Stage 2 · 多空对抗席", items: s2 },
      { id: "s3", title: "Stage 3 · CIO 终裁与巡检", items: s3 },
    ];
  }, [activeAgents]);

  const handleSyncPresets = (resetName?: string) => {
    syncPresets.mutate(resetName, {
      onSuccess: (res) => {
        if (resetName) {
          notify("已恢复默认配置", `${resetName} 已还原为标准模板`, "bull");
        } else if (res.created.length > 0) {
          notify("已初始化标准编队", `新增 ${res.created.length} 个 TradingAgents 角色`, "bull");
        } else {
          notify("编队已是最新", "全部标准角色已在库中", "bull");
        }
      },
      onError: (e) => notify("操作失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  const selectedSkill = useMemo(
    () => catalog?.skills?.find((s) => s.name === selectedSkillName) ?? catalog?.skills?.[0] ?? null,
    [catalog, selectedSkillName]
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
            {activeAgents.filter((a) => a.status === "active").length}/{activeAgents.length} 席运行中 · {catalog?.tools?.length ?? 10} 项工具
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center rounded-lg border border-border bg-surface p-0.5 text-[12px]">
            {[
              { id: "pipeline" as const, label: "角色编排" },
              { id: "skills" as const, label: `市场纪律 (${catalog?.skills?.length ?? 0})` },
              { id: "runs" as const, label: `巡检记录 (${(tasks ?? []).length})` },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={cn(
                  "rounded-md px-3 py-1 font-medium transition",
                  tab === item.id ? "bg-card text-text shadow-sm" : "text-text-2 hover:text-text"
                )}
              >
                {item.label}
              </button>
            ))}
          </div>

          {builtinSeededCount < totalPresets && (
            <VoltButton
              size="sm"
              variant="secondary"
              disabled={syncPresets.isPending}
              onClick={() => handleSyncPresets()}
            >
              <Sparkles className="size-3.5" />
              初始化标准编队
            </VoltButton>
          )}

          <VoltButton
            size="sm"
            variant="primary"
            onClick={() => {
              setTab("pipeline");
              setSelectedId("new");
            }}
          >
            <Plus className="size-3.5" /> 新建角色
          </VoltButton>
        </div>
      </header>

      {/* TAB 1: Master-Detail Pipeline Studio (Linear / Agents Studio style, ZERO popup modals) */}
      {tab === "pipeline" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
          {/* Left Pipeline Roster */}
          <aside className="max-h-[40vh] w-full shrink-0 overflow-y-auto border-b border-border bg-bg/40 px-3 py-4 lg:max-h-none lg:w-[296px] lg:border-r lg:border-b-0">
            {activeAgents.length === 0 ? (
              <div className="space-y-3 px-2 py-8 text-center">
                <p className="text-[13px] text-text-2">尚未初始化标准多智体编队</p>
                <VoltButton size="sm" variant="primary" onClick={() => handleSyncPresets()}>
                  <Sparkles className="size-3.5" /> 一键初始化 {totalPresets} 席编队
                </VoltButton>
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
                    to="/research"
                    className="flex items-center justify-between rounded-lg px-2.5 py-2 text-[12px] text-accent-text transition hover:bg-accent-soft/40"
                  >
                    <span>前往 AI 投研室验证当前编排</span>
                    <ArrowRight className="size-3.5" />
                  </Link>
                </div>
              </div>
            )}
          </aside>

          {/* Right Inline Inspector Editor */}
          <section className="min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
            {selectedId === "new" ? (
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
                key={selectedAgent.id}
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
            ) : (
              <div className="flex h-64 flex-col items-center justify-center gap-2 text-center text-[13px] text-text-3">
                <Bot className="size-6" />
                <span>在左侧选择一个 Agent 角色查看或编辑配置，或点击右上角「新建角色」。</span>
              </div>
            )}
          </section>
        </div>
      )}

      {/* TAB 2: Market Skills (Clean Split Viewer) */}
      {tab === "skills" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
          <aside className="max-h-[36vh] w-full shrink-0 overflow-y-auto border-b border-border bg-bg/40 px-3 py-4 lg:max-h-none lg:w-[296px] lg:border-r lg:border-b-0">
            <div className="space-y-1">
              {(catalog?.skills ?? []).map((sk) => {
                const active = selectedSkill?.name === sk.name;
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
                    <div className="flex items-center gap-2 text-[13px] font-medium">
                      <BookOpen className="size-3.5 text-accent-text" />
                      <span>{sk.name}</span>
                    </div>
                    <div className="line-clamp-1 text-[11.5px] text-text-3">{sk.description}</div>
                  </button>
                );
              })}
            </div>
          </aside>

          <section className="min-w-0 flex-1 overflow-y-auto px-6 py-6 sm:px-10">
            {selectedSkill ? (
              <div className="mx-auto max-w-[760px] space-y-5">
                <div className="space-y-2 border-b border-border pb-4">
                  <h2 className="font-display text-[20px] font-bold text-text">{selectedSkill.name}</h2>
                  <p className="text-[13.5px] text-text-2">{selectedSkill.description}</p>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {selectedSkill.markets.map((m) => (
                      <span
                        key={m}
                        className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2"
                      >
                        {MARKET_BADGE[m] ?? m}
                      </span>
                    ))}
                  </div>
                </div>
                <pre className="whitespace-pre-wrap font-mono text-[12.5px] leading-[1.8] text-text-2">
                  {selectedSkill.instructions}
                </pre>
              </div>
            ) : (
              <div className="py-16 text-center text-[13px] text-text-3">暂无市场纪律 Skill</div>
            )}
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
                          {t.status}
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
                                className="rounded bg-bear px-2 py-0.5 text-[11px] font-semibold text-white"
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
