import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Cpu,
  GripHorizontal,
  KeyRound,
  Send,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import Magnet from "@/components/Magnet";
import StatusMark from "@/components/StatusMark";
import ThoughtLine from "@/components/ThoughtLine";
import ClickSpark from "@/components/reactbits/ClickSpark/ClickSpark";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltPopoverMenu, type VoltPopoverOption } from "@/components/shell/VoltPopoverMenu";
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
import { useTheme } from "@/theme/ThemeProvider";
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

const FAB_SIZE = 62;
const FAB_EDGE_PAD = 16;
const FAB_TOP_PAD = 62;
const FAB_DRAG_THRESHOLD = 6;
const FAB_POS_STORAGE_KEY = "alphaloop_copilot_fab_pos_v1";

function getViewportSize(): { w: number; h: number } {
  if (typeof window === "undefined") return { w: 1280, h: 800 };
  return { w: window.innerWidth, h: window.innerHeight };
}

function clampFabPosition(x: number, y: number, vw: number, vh: number): { x: number; y: number } {
  const maxX = Math.max(FAB_EDGE_PAD, vw - FAB_SIZE - FAB_EDGE_PAD);
  const maxY = Math.max(FAB_TOP_PAD, vh - FAB_SIZE - FAB_EDGE_PAD);
  return {
    x: Math.round(Math.min(maxX, Math.max(FAB_EDGE_PAD, x))),
    y: Math.round(Math.min(maxY, Math.max(FAB_TOP_PAD, y))),
  };
}

function loadInitialFabPosition(): { x: number; y: number } {
  const { w, h } = getViewportSize();
  const bottomClear = typeof window !== "undefined" && window.location.pathname.startsWith("/factory") ? 80 : 20;
  const fallback = clampFabPosition(w - FAB_SIZE - 20, h - FAB_SIZE - bottomClear, w, h);
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(FAB_POS_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as { x?: unknown; y?: unknown };
    if (typeof parsed.x === "number" && typeof parsed.y === "number" && Number.isFinite(parsed.x) && Number.isFinite(parsed.y)) {
      return clampFabPosition(parsed.x, parsed.y, w, h);
    }
  } catch {
    // ignore malformed persisted position
  }
  return fallback;
}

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
  if (!thinking && (!toolChain || toolChain.length === 0)) return null;

  return (
    <div className="mb-2 space-y-1.5">
      {thinking && (
        <div className="rounded-xl border border-border/75 bg-bg/65 px-2.5 py-1.5">
          <ThoughtLine
            working={false}
            doneLabel={`推理思考 · ${thinking.summary}`}
            steps={thinking.steps}
            collapsible
            collapseOnSettle
            showTimer={false}
            fontSize={11.5}
            color="var(--text-2)"
            glyphColor="var(--accent)"
          />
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
                  <StatusMark
                    status={isPending ? "pending" : isErr ? "failed" : "done"}
                    size={13}
                    doneColor="#3df584"
                    errorColor="#ff4d6d"
                    color="#ffb84d"
                  />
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
  const { isCyber } = useTheme();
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
  const [viewport, setViewport] = useState<{ w: number; h: number }>(() => getViewportSize());
  const [fabPos, setFabPos] = useState<{ x: number; y: number }>(() => loadInitialFabPosition());
  const [isDragging, setIsDragging] = useState(false);
  const [dlgDragOffset, setDlgDragOffset] = useState<{ dx: number; dy: number } | null>(null);
  const fabRef = useRef<HTMLButtonElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const dragStateRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);
  const suppressNextClickRef = useRef(false);

  // Keep mascot & dialog safely inside viewport on window resize
  useEffect(() => {
    const onResize = () => {
      const next = getViewportSize();
      setViewport(next);
      setFabPos((prev) => clampFabPosition(prev.x, prev.y, next.w, next.h));
    };
    window.addEventListener("resize", onResize, { passive: true });
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // Keep mascot clear of the Studio bottom lifecycle bar unless dragged elsewhere manually
  useEffect(() => {
    if (!location.pathname.startsWith("/factory")) return;
    const { w, h } = getViewportSize();
    setFabPos((prev) => {
      const overlapsLifecycleBar = prev.y + FAB_SIZE > h - 72;
      return overlapsLifecycleBar ? clampFabPosition(prev.x, h - FAB_SIZE - 80, w, h) : prev;
    });
  }, [location.pathname]);

  const persistFabPos = useCallback((pos: { x: number; y: number }) => {
    try {
      window.localStorage.setItem(FAB_POS_STORAGE_KEY, JSON.stringify(pos));
    } catch {
      // ignore storage quota errors
    }
  }, []);

  const startDrag = useCallback(
    (e: React.PointerEvent<HTMLElement>, allowButtonTarget = true) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      if (!allowButtonTarget && (e.target as HTMLElement | null)?.closest("button, a, input, textarea")) {
        return;
      }
      e.currentTarget.setPointerCapture(e.pointerId);
      dragStateRef.current = {
        pointerId: e.pointerId,
        startX: e.clientX,
        startY: e.clientY,
        originX: fabPos.x,
        originY: fabPos.y,
        moved: false,
      };
    },
    [fabPos.x, fabPos.y]
  );

  const moveDrag = useCallback((e: React.PointerEvent<HTMLElement>) => {
    const drag = dragStateRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) > FAB_DRAG_THRESHOLD) {
      drag.moved = true;
      setIsDragging(true);
    }
    if (drag.moved) {
      const { w, h } = getViewportSize();
      setFabPos(clampFabPosition(drag.originX + dx, drag.originY + dy, w, h));
    }
  }, []);

  const endDrag = useCallback(
    (e: React.PointerEvent<HTMLElement>) => {
      const drag = dragStateRef.current;
      if (!drag || drag.pointerId !== e.pointerId) return;
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
      dragStateRef.current = null;
      setDlgDragOffset(null);
      if (drag.moved) {
        const { w, h } = getViewportSize();
        const finalPos = clampFabPosition(
          drag.originX + (e.clientX - drag.startX),
          drag.originY + (e.clientY - drag.startY),
          w,
          h
        );
        setFabPos(finalPos);
        persistFabPos(finalPos);
        setIsDragging(false);
        suppressNextClickRef.current = true;
        window.setTimeout(() => {
          suppressNextClickRef.current = false;
        }, 60);
      }
    },
    [persistFabPos]
  );

  const cancelDrag = useCallback((e: React.PointerEvent<HTMLElement>) => {
    const drag = dragStateRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    dragStateRef.current = null;
    setIsDragging(false);
    setDlgDragOffset(null);
    if (drag.moved) {
      suppressNextClickRef.current = true;
      window.setTimeout(() => {
        suppressNextClickRef.current = false;
      }, 60);
    }
  }, []);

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

  const engineOptions: VoltPopoverOption[] = (
    ["auto", "antigravity", "claude-code", "qoder", "native"] as CopilotEngine[]
  ).map((eng) => {
    const avail = eng === "auto" || eng === "native" || Boolean(engines[eng]?.available);
    return {
      value: eng,
      label: COPILOT_ENGINE_META[eng].short,
      description: COPILOT_ENGINE_META[eng].description,
      badge: avail ? undefined : "自动降级",
      dotColor: avail ? "bull" : "muted",
    };
  });

  const permissionOptions: VoltPopoverOption[] = (
    ["approve_all", "balanced", "full_auto"] as CopilotPermissionMode[]
  ).map((pm) => ({
    value: pm,
    label: PERMISSION_MODE_META[pm].short,
    description: PERMISSION_MODE_META[pm].description,
    dotColor: pm === "full_auto" ? "warn" : pm === "approve_all" ? "accent" : "bull",
  }));

  const dialogRadius = isCyber ? "rounded-[8px]" : "rounded-[14px]";
  const innerRadius = isCyber ? "rounded-[4px]" : "rounded-[10px]";

  // Compute smart viewport-clamped popover coordinates anchored to the live draggable Q-Bot position
  const dlgW = Math.min(430, Math.max(296, viewport.w - 24));
  const dlgH = Math.min(620, Math.max(360, viewport.h - 104));
  const dlgGap = 12;
  const isRightHalf = fabPos.x + FAB_SIZE / 2 >= viewport.w / 2;

  let dlgTop: number;
  let dlgLeft: number;
  let dlgEnterY = 12;
  if (fabPos.y - dlgGap - dlgH >= 12) {
    // Open cleanly above the Q-Bot
    dlgTop = fabPos.y - dlgGap - dlgH;
    dlgLeft = isRightHalf ? fabPos.x + FAB_SIZE - dlgW : fabPos.x;
    dlgEnterY = 12;
  } else if (fabPos.y + FAB_SIZE + dlgGap + dlgH <= viewport.h - 12) {
    // Open cleanly below the Q-Bot
    dlgTop = fabPos.y + FAB_SIZE + dlgGap;
    dlgLeft = isRightHalf ? fabPos.x + FAB_SIZE - dlgW : fabPos.x;
    dlgEnterY = -12;
  } else {
    // Mascot sits near vertical center — open beside it so it never covers the Q-Bot
    dlgTop = fabPos.y + FAB_SIZE / 2 - dlgH / 2;
    dlgLeft = isRightHalf ? fabPos.x - dlgGap - dlgW : fabPos.x + FAB_SIZE + dlgGap;
    dlgEnterY = 0;
  }
  if (dlgDragOffset) {
    dlgLeft = fabPos.x + dlgDragOffset.dx;
    dlgTop = fabPos.y + dlgDragOffset.dy;
  }
  dlgLeft = Math.round(Math.min(Math.max(12, dlgLeft), Math.max(12, viewport.w - dlgW - 12)));
  dlgTop = Math.round(Math.min(Math.max(12, dlgTop), Math.max(12, viewport.h - dlgH - 12)));

  return (
    <>
      {/* ── FLOATING VOLT/CYBER CLAUDE/KORUS-STYLE AI DIALOG (SMART QUADRANT ANCHORED) ── */}
      <AnimatePresence>
        {copilotOpen && (
          <motion.section
            role="dialog"
            aria-label="AlphaLoop AI 管家"
            initial={reduceMotion ? { opacity: 1 } : { opacity: 0, y: dlgEnterY, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: dlgEnterY, scale: 0.96 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            style={{
              left: dlgLeft,
              top: dlgTop,
              width: dlgW,
              height: dlgH,
            }}
            className={cn(
              "fixed z-50 flex flex-col overflow-hidden border border-white/[0.14] bg-[rgba(14,16,22,0.72)] shadow-modal backdrop-blur-[32px] backdrop-saturate-[185%]",
              dialogRadius
            )}
          >
            {/* Dialog Header (Draggable handle) */}
            <div
              onPointerDown={(e) => {
                startDrag(e, false);
                if (dragStateRef.current) {
                  setDlgDragOffset({ dx: dlgLeft - fabPos.x, dy: dlgTop - fabPos.y });
                }
              }}
              onPointerMove={moveDrag}
              onPointerUp={endDrag}
              onPointerCancel={cancelDrag}
              title="按住标题栏可拖动 AI 管家位置"
              className="flex shrink-0 cursor-grab touch-none select-none items-center justify-between gap-2 border-b border-white/[0.09] bg-white/[0.03] px-3.5 py-2.5 active:cursor-grabbing"
            >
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
                    <GripHorizontal className="hidden size-3.5 shrink-0 text-text-3/70 sm:inline" />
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
                <div className="rounded-xl border border-border/70 bg-surface/65 px-3 py-2">
                  <ThoughtLine
                    working
                    label="正在推理并编排 AlphaLoop MCP 工具…"
                    fontSize={12}
                    color="var(--text-2)"
                    glyphColor="var(--accent)"
                  />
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
                        <ClickSpark sparkColor={isCyber ? "#00ff9d" : "#d8ff3d"} sparkCount={8} sparkRadius={16}>
                          <button
                            type="button"
                            disabled={confirmAction.isPending}
                            onClick={() => void handleConfirm(act.action_id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-accent px-3 py-1 text-[11.5px] font-bold text-on-accent hover:bg-accent-light"
                          >
                            <Check className="size-3.5" />
                            <span>确认执行</span>
                          </button>
                        </ClickSpark>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Claude/Korus-Style Bottom Composer with Custom VOLT/Cyber Popover Selectors (Zero Native iOS Pickers) */}
            <div className="shrink-0 border-t border-border bg-surface/85 p-3">
              <div
                className={cn(
                  "border border-border bg-bg/95 p-2 transition-colors focus-within:border-accent/70",
                  innerRadius
                )}
              >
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
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <VoltPopoverMenu
                      ariaLabel="选择 AI 引擎"
                      value={copilotEngine}
                      options={engineOptions}
                      onChange={(v) => setCopilotEngine(v as CopilotEngine)}
                      icon={<Cpu className="text-accent-text" />}
                      align="left"
                      preferAbove
                    />

                    <VoltPopoverMenu
                      ariaLabel="选择执行权限模式"
                      value={permissionMode}
                      options={permissionOptions}
                      onChange={(v) => setPermissionMode(v as CopilotPermissionMode)}
                      icon={<Shield />}
                      tone={
                        permissionMode === "full_auto"
                          ? "warn"
                          : permissionMode === "approve_all"
                            ? "info"
                            : "default"
                      }
                      align="left"
                      preferAbove
                    />
                  </div>

                  <VoltButton
                    size="sm"
                    variant="accent"
                    iconOnly
                    loading={sendChat.isPending}
                    disabled={!input.trim()}
                    onClick={() => void handleSend()}
                    aria-label="发送指令"
                    icon={<Send />}
                  />
                </div>
              </div>
            </div>
          </motion.section>
        )}
      </AnimatePresence>

      {/* ── DRAGGABLE FLOATING 2D Q-VERSION MASCOT ORB FAB ── */}
      <div
        style={{ left: fabPos.x, top: fabPos.y }}
        className="fixed z-50 flex items-center"
      >
        {!copilotOpen && pendingActions.length > 0 && (
          <button
            type="button"
            onClick={() => setCopilotOpen(true)}
            className={cn(
              "absolute top-1/2 -translate-y-1/2 whitespace-nowrap rounded-full border border-warn/50 bg-popover/95 px-3 py-1.5 font-mono text-[11px] font-semibold text-warn shadow-card backdrop-blur-md transition hover:border-warn",
              isRightHalf ? "right-[calc(100%+10px)]" : "left-[calc(100%+10px)]"
            )}
          >
            {pendingActions.length} 项变更待你审批
          </button>
        )}

        <Magnet
          padding={36}
          magnetStrength={3.5}
          tilt={10}
          scale={1.05}
          disabled={Boolean(reduceMotion) || isDragging}
        >
          <motion.button
            ref={fabRef}
            type="button"
            whileTap={reduceMotion || isDragging ? undefined : { scale: 0.95 }}
            onPointerDown={(e) => startDrag(e, true)}
            onPointerMove={moveDrag}
            onPointerUp={endDrag}
            onPointerCancel={cancelDrag}
            onClick={() => {
              if (suppressNextClickRef.current) {
                suppressNextClickRef.current = false;
                return;
              }
              setCopilotOpen(!copilotOpen);
            }}
            aria-label={copilotOpen ? "收起 AlphaLoop AI 管家（拖动可移动位置）" : "打开 AlphaLoop AI 管家（拖动可移动位置）"}
            title={copilotOpen ? "点击收起 / 拖动移动管家" : "点击唤醒 AI 管家 / 拖动移动位置"}
            className={cn(
              "relative flex size-[62px] touch-none select-none items-center justify-center rounded-full border bg-popover backdrop-blur-[28px] backdrop-saturate-[185%] transition-[border-color,box-shadow,transform]",
              isDragging
                ? "cursor-grabbing scale-105 border-accent shadow-[0_0_28px_rgba(216,255,61,0.42)]"
                : copilotOpen
                  ? "cursor-grab border-accent shadow-[0_0_22px_rgba(216,255,61,0.34)]"
                  : "cursor-grab border-white/[0.15] shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_14px_34px_rgba(0,0,0,0.62)] hover:border-accent/70"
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
        </Magnet>
      </div>

      <AntigravityAuthModal open={authModalOpen} onClose={() => setAuthModalOpen(false)} />
    </>
  );
}
