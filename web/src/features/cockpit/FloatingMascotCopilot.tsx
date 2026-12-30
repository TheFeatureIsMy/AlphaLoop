import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  ArrowRight,
  ArrowUpRight,
  Brain,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  KeyRound,
  Loader2,
  Send,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { useActiveContext } from "@/lib/activeContext";
import {
  COPILOT_ENGINE_META,
  PERMISSION_MODE_META,
  useAppMode,
  type CopilotEngine,
  type CopilotPermissionMode,
} from "@/lib/appMode";
import {
  useConfirmCopilotAction,
  useCopilotChat,
  useCopilotState,
  useRejectCopilotAction,
  type CopilotExecutedAction,
  type CopilotPendingAction,
  type CopilotThinkingTrace,
  type CopilotToolChainItem,
} from "@/lib/copilotHooks";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { AntigravityAuthModal } from "./AntigravityAuthModal";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  engineUsed?: string;
  thinking?: CopilotThinkingTrace;
  toolChain?: CopilotToolChainItem[];
  executed?: CopilotExecutedAction[];
  pending?: CopilotPendingAction[];
}

const STARTER_CHIPS = [
  { label: "生成 SOL 1h 趋势策略并跑模拟盘", prompt: "帮我生成一个 SOL 1h 趋势突破策略，止损 2%，止盈 6%，并启动模拟盘" },
  { label: "把当前策略止损收紧到 1.8%", prompt: "把当前运行策略的止损调整到 1.8%" },
  { label: "查组合收益与风控护栏", prompt: "帮我总结当前组合收益、在跑策略和风控防线状态" },
  { label: "查 BTC 识庄雷达", prompt: "帮我看看 BTC 识庄雷达有没有洗盘或拉盘出货风险" },
];

/** 2D Q-Version Floating Mascot Orb (Grok Bot / Meta Muse style with eye tracking & blink) */
function MascotOrbSvg({
  size = 56,
  eyeOffset,
  blinking,
  busy,
}: {
  size?: number;
  eyeOffset: { x: number; y: number };
  blinking: boolean;
  busy: boolean;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className="select-none drop-shadow-[0_6px_18px_rgba(216,255,61,0.28)]"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id="qbotHead" cx="35%" cy="25%" r="72%">
          <stop offset="0%" stopColor="#FFFFFF" />
          <stop offset="68%" stopColor="#EAEFF4" />
          <stop offset="100%" stopColor="#CBD5E1" />
        </radialGradient>
        <linearGradient id="qbotVolt" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#E6FF73" />
          <stop offset="100%" stopColor="#B8E61E" />
        </linearGradient>
        <linearGradient id="qbotVisor" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#1B222C" />
          <stop offset="100%" stopColor="#0D1117" />
        </linearGradient>
      </defs>

      {/* Volt-Lime Ear Pods */}
      <rect x="4" y="23" width="8" height="18" rx="4" fill="url(#qbotVolt)" />
      <rect x="52" y="23" width="8" height="18" rx="4" fill="url(#qbotVolt)" />

      {/* Top Antenna Node */}
      <line x1="32" y1="6" x2="32" y2="12" stroke="#D8FF3D" strokeWidth="2.5" strokeLinecap="round" />
      <circle cx="32" cy="5.5" r="3" fill="#D8FF3D" />

      {/* Pearl-White Rounded Head */}
      <rect
        x="10"
        y="11"
        width="44"
        height="42"
        rx="20"
        fill="url(#qbotHead)"
        stroke="#FFFFFF"
        strokeWidth="1.2"
      />

      {/* Glossy Dark Visor */}
      <rect
        x="15.5"
        y="21"
        width="33"
        height="21"
        rx="10.5"
        fill="url(#qbotVisor)"
        stroke="rgba(216,255,61,0.28)"
        strokeWidth="1"
      />

      {/* Subtle Visor Specular Glint */}
      <path
        d="M21 23.5H31"
        stroke="rgba(255,255,255,0.22)"
        strokeWidth="1.4"
        strokeLinecap="round"
      />

      {/* Cursor-Tracking Glowing Pill Eyes */}
      <g transform={`translate(${eyeOffset.x.toFixed(1)}, ${eyeOffset.y.toFixed(1)})`}>
        {blinking ? (
          <>
            <path d="M22.5 31.5H28.5" stroke="#D8FF3D" strokeWidth="2.4" strokeLinecap="round" />
            <path d="M35.5 31.5H41.5" stroke="#D8FF3D" strokeWidth="2.4" strokeLinecap="round" />
          </>
        ) : busy ? (
          <>
            <circle cx="25.5" cy="31.5" r="3" fill="#D8FF3D" />
            <circle cx="38.5" cy="31.5" r="3" fill="#D8FF3D" />
          </>
        ) : (
          <>
            <rect x="23" y="27.2" width="5" height="8.6" rx="2.5" fill="#D8FF3D" />
            <rect x="36" y="27.2" width="5" height="8.6" rx="2.5" fill="#D8FF3D" />
            <circle cx="24.5" cy="29.4" r="1" fill="#FFFFFF" opacity="0.85" />
            <circle cx="37.5" cy="29.4" r="1" fill="#FFFFFF" opacity="0.85" />
          </>
        )}
      </g>

      {/* Subtle Smile Dot Accent */}
      <path
        d="M28.5 46.5Q32 48.8 35.5 46.5"
        stroke="#64748B"
        strokeWidth="1.6"
        strokeLinecap="round"
        opacity="0.7"
      />
    </svg>
  );
}

function ThinkingBlock({
  thinking,
  toolChain,
}: {
  thinking?: CopilotThinkingTrace;
  toolChain?: CopilotToolChainItem[];
}) {
  const [expanded, setExpanded] = useState(false);
  if (!thinking && (!toolChain || toolChain.length === 0)) return null;

  return (
    <div className="mb-2 space-y-1.5">
      {thinking && (
        <div className="rounded-xl border border-border/75 bg-bg/65">
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left font-mono text-[10.5px] text-text-2 transition hover:text-text"
          >
            <span className="flex min-w-0 items-center gap-1.5">
              <Brain className="size-3 shrink-0 text-accent-text" />
              <span className="truncate font-semibold">推理思考</span>
              <span className="truncate text-text-3">· {thinking.summary}</span>
            </span>
            {expanded ? (
              <ChevronDown className="size-3 shrink-0 text-text-3" />
            ) : (
              <ChevronRight className="size-3 shrink-0 text-text-3" />
            )}
          </button>
          {expanded && (
            <div className="space-y-1 border-t border-border/60 px-2.5 py-2 font-mono text-[10.5px] leading-relaxed text-text-3">
              {thinking.steps.map((s, idx) => (
                <div key={idx} className="flex gap-1.5">
                  <span className="text-accent-text/80">{idx + 1}.</span>
                  <span>{s}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {toolChain && toolChain.length > 0 && (
        <div className="space-y-1">
          {toolChain.map((tc, idx) => {
            const isPending = tc.status === "pending_approval";
            const isErr = tc.status === "error";
            return (
              <div
                key={idx}
                className={cn(
                  "flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1 font-mono text-[10.5px]",
                  isPending
                    ? "border-warn/40 bg-warn/8 text-warn"
                    : isErr
                      ? "border-bear/40 bg-bear-soft text-bear"
                      : "border-border/70 bg-card/80 text-text-2"
                )}
              >
                <span className="flex min-w-0 items-center gap-1.5">
                  {isPending ? (
                    <Clock className="size-3 shrink-0 text-warn" />
                  ) : (
                    <Wrench className="size-3 shrink-0 text-bull" />
                  )}
                  <span className="truncate font-semibold">mcp.{tc.tool}()</span>
                  <span className="rounded bg-surface px-1 py-0.2 text-[9.5px] text-text-3">
                    {tc.tier}
                  </span>
                </span>
                <span className="shrink-0 text-[10px] opacity-80">
                  {isPending ? "待审批" : `${tc.duration_ms}ms`}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function FloatingMascotCopilot() {
  const location = useLocation();
  const navigate = useNavigate();
  const reduceMotion = useReducedMotion();
  const { notify } = useToast();
  const { accountMode } = useActiveContext();
  const {
    isPro,
    setAppMode,
    permissionMode,
    setPermissionMode,
    copilotEngine,
    setCopilotEngine,
    copilotOpen,
    setCopilotOpen,
    queuedPrompt,
    consumeQueuedPrompt,
  } = useAppMode();

  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [blinking, setBlinking] = useState(false);
  const [eyeOffset, setEyeOffset] = useState({ x: 0, y: 0 });
  const fabRef = useRef<HTMLButtonElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  const effectiveAccountMode =
    accountMode === "live" ? "live" : accountMode === "broker_demo" ? "broker_demo" : "paper";

  const { data: copilotState, refetch: refetchState } = useCopilotState();
  const sendChat = useCopilotChat();
  const confirmAction = useConfirmCopilotAction();
  const rejectAction = useRejectCopilotAction();

  const pendingActions = copilotState?.pending_actions ?? [];
  const engines = copilotState?.engines ?? {};
  const agyAuth = copilotState?.antigravity_auth;
  const mcpCount = copilotState?.mcp_tools_count ?? 10;
  const opsSkillsCount = copilotState?.ops_skills?.length ?? 3;

  // Natural blinking timer
  useEffect(() => {
    if (reduceMotion) return;
    let timeoutId: number;
    const intervalId = window.setInterval(() => {
      setBlinking(true);
      timeoutId = window.setTimeout(() => setBlinking(false), 150);
    }, 4200);
    return () => {
      window.clearInterval(intervalId);
      window.clearTimeout(timeoutId);
    };
  }, [reduceMotion]);

  // Subtle cursor-tracking eyes on the floating Q-Bot
  useEffect(() => {
    if (reduceMotion) return;
    const onMove = (e: MouseEvent) => {
      const el = fabRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const dx = Math.max(-1, Math.min(1, (e.clientX - cx) / 260));
      const dy = Math.max(-1, Math.min(1, (e.clientY - cy) / 260));
      setEyeOffset({ x: dx * 2.6, y: dy * 2.0 });
    };
    window.addEventListener("mousemove", onMove, { passive: true });
    return () => window.removeEventListener("mousemove", onMove);
  }, [reduceMotion]);

  // Close on Escape
  useEffect(() => {
    if (!copilotOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setCopilotOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [copilotOpen, setCopilotOpen]);

  // Auto-scroll chat feed
  useEffect(() => {
    if (!copilotOpen) return;
    const el = listRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, pendingActions.length, copilotOpen]);

  const handleSend = useCallback(
    async (rawText?: string) => {
      const text = (rawText ?? input).trim();
      if (!text || sendChat.isPending) return;
      setInput("");

      const nowStr = new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
      const userMsg: ChatMessage = {
        id: `u-${Date.now()}`,
        role: "user",
        content: text,
        timestamp: nowStr,
      };
      setMessages((prev) => [...prev, userMsg]);

      try {
        const res = await sendChat.mutateAsync({
          message: text,
          permission_mode: permissionMode,
          account_mode: effectiveAccountMode,
          engine: copilotEngine,
          active_route: location.pathname,
          history: messages.slice(-8).map((m) => ({ role: m.role, content: m.content })),
        });
        setMessages((prev) => [
          ...prev,
          {
            id: `a-${Date.now()}`,
            role: "assistant",
            content: res.reply,
            timestamp: new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }),
            engineUsed: res.engine_used,
            thinking: res.thinking,
            toolChain: res.tool_chain,
            executed: res.actions_executed,
            pending: res.pending_actions,
          },
        ]);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "指令执行失败";
        notify("AI 指挥执行失败", msg, "bear");
        setMessages((prev) => [
          ...prev,
          {
            id: `e-${Date.now()}`,
            role: "assistant",
            content: `执行失败：${msg}`,
            timestamp: new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }),
          },
        ]);
      }
    },
    [input, sendChat, permissionMode, effectiveAccountMode, copilotEngine, location.pathname, messages, notify]
  );

  // Consume prompts triggered from other pages (e.g. "AI 一键新建并运行")
  useEffect(() => {
    if (queuedPrompt && copilotOpen && !sendChat.isPending) {
      const p = queuedPrompt;
      consumeQueuedPrompt();
      void handleSend(p);
    }
  }, [queuedPrompt, copilotOpen, sendChat.isPending, consumeQueuedPrompt, handleSend]);

  const handleConfirm = async (actionId: string) => {
    try {
      const res = await confirmAction.mutateAsync(actionId);
      notify("已确认执行", res.result.message || res.title, "bull");
      setMessages((prev) => [
        ...prev,
        {
          id: `c-${Date.now()}`,
          role: "assistant",
          content: `已确认并执行【${res.title}】：${res.result.message || "完成"}`,
          timestamp: new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }),
        },
      ]);
      void refetchState();
    } catch (err) {
      notify("确认失败", err instanceof Error ? err.message : "操作已过期", "bear");
    }
  };

  const handleReject = async (actionId: string) => {
    try {
      await rejectAction.mutateAsync(actionId);
      notify("已拒绝该操作", "策略与风控配置未发生变化", "amber");
      void refetchState();
    } catch (err) {
      notify("取消失败", err instanceof Error ? err.message : "操作已过期", "bear");
    }
  };

  return (
    <div className="pointer-events-none fixed right-5 bottom-5 z-50 flex flex-col items-end gap-3">
      {/* ── FLOATING CLAUDE/KORUS-STYLE AI DIALOG ── */}
      <AnimatePresence>
        {copilotOpen && (
          <motion.section
            role="dialog"
            aria-label="AlphaLoop AI 管家"
            initial={reduceMotion ? { opacity: 1 } : { opacity: 0, y: 14, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.96 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="pointer-events-auto flex h-[620px] max-h-[calc(100vh-104px)] w-[430px] max-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-2xl border border-border/90 bg-card/95 shadow-[0_24px_64px_rgba(0,0,0,0.55)] backdrop-blur-xl"
          >
            {/* Dialog Header */}
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/80 bg-surface/75 px-3.5 py-2.5">
              <div className="flex min-w-0 items-center gap-2.5">
                <MascotOrbSvg
                  size={30}
                  eyeOffset={eyeOffset}
                  blinking={blinking}
                  busy={sendChat.isPending}
                />
                <div className="min-w-0 leading-tight">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate font-display text-[13px] font-extrabold text-text">
                      AlphaLoop Copilot
                    </span>
                    <span className="rounded-md bg-accent-soft px-1.5 py-0.5 font-mono text-[9.5px] font-bold text-accent-text">
                      {COPILOT_ENGINE_META[copilotEngine].short}
                    </span>
                  </div>
                  <div className="mt-0.5 flex items-center gap-1.5 font-mono text-[10px] text-text-3">
                    <span className="size-1.5 rounded-full bg-bull" />
                    <span>
                      {mcpCount} MCP Tools · {opsSkillsCount} Ops Skills
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setAuthModalOpen(true)}
                  title={
                    agyAuth?.authenticated
                      ? "Antigravity CLI 已授权（点击管理）"
                      : "点击完成 Antigravity CLI 远程授权"
                  }
                  className={cn(
                    "inline-flex items-center gap-1 rounded-lg border px-2 py-1 font-mono text-[10px] font-bold transition",
                    agyAuth?.authenticated
                      ? "border-bull/35 bg-bull-soft text-bull hover:opacity-90"
                      : "border-warn/45 bg-warn/10 text-warn hover:bg-warn/20"
                  )}
                >
                  <KeyRound className="size-3" />
                  <span>{agyAuth?.authenticated ? "agy 已授权" : "授权 agy"}</span>
                </button>
                {messages.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setMessages([])}
                    title="清空当前对话记录"
                    aria-label="清空当前对话记录"
                    className="inline-flex size-7 items-center justify-center rounded-lg text-text-3 transition hover:bg-card hover:text-text"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setCopilotOpen(false)}
                  title="收起 AI 对话窗 (Esc)"
                  aria-label="收起 AI 对话窗"
                  className="inline-flex size-7 items-center justify-center rounded-lg text-text-3 transition hover:bg-card hover:text-text"
                >
                  <X className="size-4" />
                </button>
              </div>
            </div>

            {/* Conversation Stream */}
            <div ref={listRef} className="flex-1 space-y-3 overflow-y-auto px-3.5 py-3.5">
              {messages.length === 0 && pendingActions.length === 0 && (
                <div className="space-y-3 pt-2">
                  <div className="rounded-2xl border border-border/75 bg-surface/55 p-3.5">
                    <div className="flex items-center gap-1.5 text-[12.5px] font-bold text-text">
                      <Sparkles className="size-3.5 text-accent-text" />
                      <span>量化 AI 管家已就绪</span>
                    </div>
                    <p className="mt-1 text-[11.5px] leading-relaxed text-text-2">
                      直接用自然语言生成 Rule DSL 策略、调整止损止盈、启停托管策略或修改全局风控红线。所有高危变更都会按你选定的权限模式生成 Diff 审批卡。
                    </p>
                  </div>

                  <div className="space-y-1.5">
                    <div className="px-1 font-mono text-[10px] uppercase tracking-wider text-text-3">
                      快捷指令
                    </div>
                    {STARTER_CHIPS.map((chip) => (
                      <button
                        key={chip.label}
                        type="button"
                        onClick={() => void handleSend(chip.prompt)}
                        className="flex w-full items-center justify-between gap-2 rounded-xl border border-border/80 bg-surface/45 px-3 py-2 text-left text-[12px] text-text-2 transition hover:border-accent/50 hover:bg-surface hover:text-text"
                      >
                        <span className="truncate">{chip.label}</span>
                        <ArrowUpRight className="size-3.5 shrink-0 text-text-3" />
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((m) => (
                <div key={m.id} className={cn("flex flex-col", m.role === "user" ? "items-end" : "items-start")}>
                  <div
                    className={cn(
                      "max-w-[92%] rounded-2xl px-3.5 py-2.5 text-[12.5px] leading-relaxed",
                      m.role === "user"
                        ? "rounded-br-md border border-accent/35 bg-accent-soft/75 text-text"
                        : "w-full rounded-bl-md border border-border/80 bg-surface/75 text-text"
                    )}
                  >
                    {m.role === "assistant" && (
                      <ThinkingBlock thinking={m.thinking} toolChain={m.toolChain} />
                    )}
                    <p className="whitespace-pre-wrap">{m.content}</p>

                    {m.executed && m.executed.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap gap-1.5">
                        {m.executed.map((ex, i) => (
                          <button
                            key={i}
                            type="button"
                            onClick={() => {
                              if (ex.manual_route === "/radar" && !isPro) setAppMode("pro");
                              navigate(ex.manual_route || "/factory");
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-bull/35 bg-bull-soft px-2 py-0.5 font-mono text-[10.5px] font-semibold text-bull transition hover:opacity-90"
                          >
                            <Check className="size-3" />
                            <span>{ex.title}</span>
                            <ArrowUpRight className="size-3" />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  <span className="mt-1 px-1 font-mono text-[9.5px] text-text-3">
                    {m.role === "user" ? "你" : m.engineUsed ? `${m.engineUsed} · ` : ""}
                    {m.timestamp}
                  </span>
                </div>
              ))}

              {sendChat.isPending && (
                <div className="flex items-center gap-2 rounded-xl border border-border/70 bg-surface/65 px-3 py-2 font-mono text-[11px] text-text-2">
                  <Loader2 className="size-3.5 animate-spin text-accent-text" />
                  <span>正在推理并编排 AlphaLoop MCP 工具…</span>
                </div>
              )}

              {/* Pending Action Diff Approval Cards */}
              {pendingActions.length > 0 && (
                <div className="space-y-2 pt-1">
                  {pendingActions.map((act) => (
                    <div
                      key={act.action_id}
                      className="rounded-xl border border-warn/50 bg-warn/10 p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="rounded bg-warn/25 px-1.5 py-0.5 font-mono text-[10px] font-bold text-warn">
                          {act.tier} 待审批
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            navigate(act.manual_route || "/factory");
                          }}
                          className="inline-flex items-center gap-1 font-mono text-[10.5px] text-text-2 hover:text-accent-text"
                        >
                          <SlidersHorizontal className="size-3" />
                          <span>手动调整</span>
                        </button>
                      </div>
                      <div className="mt-1.5 text-[12.5px] font-bold text-text">{act.title}</div>
                      <p className="mt-0.5 text-[11.5px] text-text-2">{act.summary}</p>

                      {act.diff.length > 0 && (
                        <div className="mt-2 space-y-1">
                          {act.diff.map((d, idx) => (
                            <div
                              key={idx}
                              className="flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-card/85 px-2.5 py-1 font-mono text-[10.5px]"
                            >
                              <span className="truncate text-text-3">{d.field}</span>
                              <span className="flex shrink-0 items-center gap-1">
                                <span className="text-text-3 line-through">{d.before}</span>
                                <ArrowRight className="size-3 text-accent-text" />
                                <strong className="text-accent-text">{d.after}</strong>
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      <div className="mt-2.5 flex items-center justify-end gap-2">
                        <button
                          type="button"
                          disabled={rejectAction.isPending}
                          onClick={() => void handleReject(act.action_id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-border bg-card px-2.5 py-1 text-[11px] font-semibold text-text-2 hover:border-bear/45 hover:text-bear"
                        >
                          <X className="size-3" />
                          <span>拒绝</span>
                        </button>
                        <button
                          type="button"
                          disabled={confirmAction.isPending}
                          onClick={() => void handleConfirm(act.action_id)}
                          className="inline-flex items-center gap-1 rounded-lg bg-accent px-3 py-1 text-[11.5px] font-bold text-on-accent hover:bg-accent-light"
                        >
                          <Check className="size-3.5" />
                          <span>确认执行</span>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Claude/Korus-Style Bottom Composer with Inline Engine + Permission Controls */}
            <div className="shrink-0 border-t border-border/80 bg-surface/80 p-3">
              <div className="rounded-xl border border-border bg-bg/90 p-2 focus-within:border-accent/70">
                <textarea
                  rows={2}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void handleSend();
                    }
                  }}
                  placeholder="发一条量化指令，例如「把 BTC 止损收到 2%」或「禁止开新仓」…"
                  className="w-full resize-none bg-transparent px-1 text-[12.5px] leading-relaxed text-text placeholder:text-text-3 focus:outline-none"
                />

                <div className="mt-1.5 flex items-center justify-between gap-2 border-t border-border/60 pt-1.5">
                  <div className="flex min-w-0 items-center gap-1.5">
                    {/* Inline Engine Selector */}
                    <label className="relative inline-flex items-center gap-1 rounded-lg border border-border/80 bg-surface px-2 py-1 font-mono text-[10.5px] text-text-2">
                      <Cpu className="size-3 shrink-0 text-accent-text" />
                      <select
                        aria-label="选择 AI 引擎"
                        value={copilotEngine}
                        onChange={(e) => setCopilotEngine(e.target.value as CopilotEngine)}
                        className="cursor-pointer bg-transparent pr-1 font-semibold text-text focus:outline-none"
                      >
                        {(["auto", "antigravity", "claude-code", "qoder", "native"] as CopilotEngine[]).map(
                          (eng) => {
                            const avail =
                              eng === "auto" || eng === "native" || Boolean(engines[eng]?.available);
                            return (
                              <option key={eng} value={eng} className="bg-card text-text">
                                {COPILOT_ENGINE_META[eng].short}
                                {!avail ? " (降级)" : ""}
                              </option>
                            );
                          }
                        )}
                      </select>
                    </label>

                    {/* Inline Permission Mode Selector */}
                    <label
                      title={PERMISSION_MODE_META[permissionMode].description}
                      className={cn(
                        "relative inline-flex items-center gap-1 rounded-lg border px-2 py-1 font-mono text-[10.5px]",
                        permissionMode === "full_auto"
                          ? "border-warn/45 bg-warn/10 text-warn"
                          : permissionMode === "approve_all"
                            ? "border-info/45 bg-info/10 text-info"
                            : "border-border/80 bg-surface text-text-2"
                      )}
                    >
                      <Shield className="size-3 shrink-0" />
                      <select
                        aria-label="选择执行权限模式"
                        value={permissionMode}
                        onChange={(e) => setPermissionMode(e.target.value as CopilotPermissionMode)}
                        className="cursor-pointer bg-transparent pr-1 font-semibold focus:outline-none"
                      >
                        {(["approve_all", "balanced", "full_auto"] as CopilotPermissionMode[]).map(
                          (pm) => (
                            <option key={pm} value={pm} className="bg-card text-text">
                              {PERMISSION_MODE_META[pm].short}
                            </option>
                          )
                        )}
                      </select>
                    </label>
                  </div>

                  <button
                    type="button"
                    disabled={!input.trim() || sendChat.isPending}
                    onClick={() => void handleSend()}
                    aria-label="发送指令"
                    className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg bg-accent text-on-accent transition hover:bg-accent-light disabled:opacity-40"
                  >
                    {sendChat.isPending ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Send className="size-3.5" />
                    )}
                  </button>
                </div>
              </div>
            </div>
          </motion.section>
        )}
      </AnimatePresence>

      {/* ── FLOATING 2D Q-VERSION MASCOT ORB FAB ── */}
      <div className="pointer-events-auto relative flex items-center gap-2.5">
        {!copilotOpen && pendingActions.length > 0 && (
          <button
            type="button"
            onClick={() => setCopilotOpen(true)}
            className="rounded-full border border-warn/50 bg-card/95 px-3 py-1.5 font-mono text-[11px] font-semibold text-warn shadow-card backdrop-blur-md transition hover:border-warn"
          >
            {pendingActions.length} 项变更待你审批
          </button>
        )}

        <motion.button
          ref={fabRef}
          type="button"
          whileHover={reduceMotion ? undefined : { scale: 1.06, y: -2 }}
          whileTap={reduceMotion ? undefined : { scale: 0.96 }}
          onClick={() => setCopilotOpen(!copilotOpen)}
          aria-label={copilotOpen ? "收起 AlphaLoop AI 管家" : "打开 AlphaLoop AI 管家"}
          title={copilotOpen ? "收起 AI 管家" : "唤醒 AlphaLoop AI 管家"}
          className={cn(
            "relative flex size-[62px] items-center justify-center rounded-full border bg-card/90 backdrop-blur-xl transition-colors",
            copilotOpen
              ? "border-accent shadow-[0_0_24px_rgba(216,255,61,0.35)]"
              : "border-border/90 shadow-[0_12px_32px_rgba(0,0,0,0.45)] hover:border-accent/70"
          )}
        >
          <MascotOrbSvg
            size={50}
            eyeOffset={eyeOffset}
            blinking={blinking}
            busy={sendChat.isPending}
          />
          {pendingActions.length > 0 && (
            <span className="absolute -top-0.5 -right-0.5 flex size-5 items-center justify-center rounded-full bg-warn font-mono text-[10.5px] font-extrabold text-black ring-2 ring-bg">
              {pendingActions.length}
            </span>
          )}
        </motion.button>
      </div>

      <AntigravityAuthModal open={authModalOpen} onClose={() => setAuthModalOpen(false)} />
    </div>
  );
}
