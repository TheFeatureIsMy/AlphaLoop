import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type AppMode = "lite" | "pro";
export type CopilotPermissionMode = "approve_all" | "balanced" | "full_auto";
export type CopilotEngine = "auto" | "antigravity" | "claude-code" | "qoder" | "native";

const APP_MODE_KEY = "alphaloop-app-mode-v1";
const PERMISSION_MODE_KEY = "alphaloop-copilot-permission-v1";
const ENGINE_KEY = "alphaloop-copilot-engine-v1";

export const PERMISSION_MODE_META: Record<
  CopilotPermissionMode,
  { label: string; short: string; description: string }
> = {
  approve_all: {
    label: "全部审批",
    short: "全部审批",
    description: "所有写操作（建策略、调参、启停、改风控）均先弹 Diff 确认卡",
  },
  balanced: {
    label: "平衡托管",
    short: "平衡托管",
    description: "生成策略、调模拟盘参数自动执行；实盘与全局风控红线需审批",
  },
  full_auto: {
    label: "完全放权",
    short: "完全放权",
    description: "AI 直接执行全部策略与风控指令并留痕审计（仍受系统硬闸门保护）",
  },
};

export const COPILOT_ENGINE_META: Record<
  CopilotEngine,
  { label: string; short: string; description: string }
> = {
  auto: {
    label: "Auto 智能路由",
    short: "Auto",
    description: "优先调用已安装的 Antigravity / Claude / Qoder CLI，未安装时无缝走 Built-in Native",
  },
  antigravity: {
    label: "Antigravity CLI (agy)",
    short: "Antigravity CLI",
    description: "通过 Google Antigravity CLI (`agy`) + AlphaLoop Control MCP + Ops Skills 执行",
  },
  "claude-code": {
    label: "Claude CLI",
    short: "Claude CLI",
    description: "通过 Claude Agent SDK + AlphaLoop Control MCP + Ops Skills 执行",
  },
  qoder: {
    label: "Qoder CLI",
    short: "Qoder CLI",
    description: "通过 Qoder Agent SDK + AlphaLoop Control MCP + Ops Skills 执行",
  },
  native: {
    label: "Built-in Native",
    short: "Native",
    description: "内置确定性量化控制平面引擎（零外部依赖、毫秒级响应）",
  },
};

interface AppModeContextValue {
  appMode: AppMode;
  isPro: boolean;
  isLite: boolean;
  setAppMode: (mode: AppMode) => void;
  toggleAppMode: () => void;
  permissionMode: CopilotPermissionMode;
  setPermissionMode: (mode: CopilotPermissionMode) => void;
  copilotEngine: CopilotEngine;
  setCopilotEngine: (engine: CopilotEngine) => void;
  copilotOpen: boolean;
  setCopilotOpen: (open: boolean) => void;
  queuedPrompt: string | null;
  triggerCopilotPrompt: (prompt: string) => void;
  consumeQueuedPrompt: () => void;
}

const AppModeContext = createContext<AppModeContextValue | null>(null);

export function AppModeProvider({ children }: { children: ReactNode }) {
  const [appMode, setAppModeState] = useState<AppMode>(() => {
    try {
      const saved = window.localStorage.getItem(APP_MODE_KEY);
      if (saved === "pro" || saved === "lite") return saved;
    } catch {
      // ignore
    }
    return "lite";
  });

  const [permissionMode, setPermissionModeState] = useState<CopilotPermissionMode>(() => {
    try {
      const saved = window.localStorage.getItem(PERMISSION_MODE_KEY);
      if (saved === "approve_all" || saved === "balanced" || saved === "full_auto") return saved;
    } catch {
      // ignore
    }
    return "balanced";
  });

  const [copilotEngine, setCopilotEngineState] = useState<CopilotEngine>(() => {
    try {
      const saved = window.localStorage.getItem(ENGINE_KEY);
      if (
        saved === "auto" ||
        saved === "antigravity" ||
        saved === "claude-code" ||
        saved === "qoder" ||
        saved === "native"
      ) {
        return saved;
      }
    } catch {
      // ignore
    }
    return "auto";
  });

  const [copilotOpen, setCopilotOpen] = useState(false);
  const [queuedPrompt, setQueuedPrompt] = useState<string | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(APP_MODE_KEY, appMode);
    } catch {
      // ignore
    }
  }, [appMode]);

  useEffect(() => {
    try {
      window.localStorage.setItem(PERMISSION_MODE_KEY, permissionMode);
    } catch {
      // ignore
    }
  }, [permissionMode]);

  useEffect(() => {
    try {
      window.localStorage.setItem(ENGINE_KEY, copilotEngine);
    } catch {
      // ignore
    }
  }, [copilotEngine]);

  const setAppMode = useCallback((mode: AppMode) => setAppModeState(mode), []);
  const toggleAppMode = useCallback(
    () => setAppModeState((prev) => (prev === "lite" ? "pro" : "lite")),
    []
  );
  const setPermissionMode = useCallback(
    (mode: CopilotPermissionMode) => setPermissionModeState(mode),
    []
  );
  const setCopilotEngine = useCallback((engine: CopilotEngine) => setCopilotEngineState(engine), []);
  const triggerCopilotPrompt = useCallback((prompt: string) => {
    setCopilotOpen(true);
    setQueuedPrompt(prompt);
  }, []);
  const consumeQueuedPrompt = useCallback(() => setQueuedPrompt(null), []);

  return (
    <AppModeContext.Provider
      value={{
        appMode,
        isPro: appMode === "pro",
        isLite: appMode === "lite",
        setAppMode,
        toggleAppMode,
        permissionMode,
        setPermissionMode,
        copilotEngine,
        setCopilotEngine,
        copilotOpen,
        setCopilotOpen,
        queuedPrompt,
        triggerCopilotPrompt,
        consumeQueuedPrompt,
      }}
    >
      {children}
    </AppModeContext.Provider>
  );
}

export function useAppMode(): AppModeContextValue {
  const ctx = useContext(AppModeContext);
  if (!ctx) {
    return {
      appMode: "lite",
      isPro: false,
      isLite: true,
      setAppMode: () => {},
      toggleAppMode: () => {},
      permissionMode: "balanced",
      setPermissionMode: () => {},
      copilotEngine: "auto",
      setCopilotEngine: () => {},
      copilotOpen: false,
      setCopilotOpen: () => {},
      queuedPrompt: null,
      triggerCopilotPrompt: () => {},
      consumeQueuedPrompt: () => {},
    };
  }
  return ctx;
}
