import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { inferMarketFromSymbol } from "@/lib/market";

export type AccountModeId = "paper" | "broker_demo" | "live";

export interface AccountModeMeta {
  id: AccountModeId;
  label: string;
  shortLabel: string;
  description: string;
  tone: "accent" | "warn" | "danger";
}

export const ACCOUNT_MODES: Record<AccountModeId, AccountModeMeta> = {
  paper: {
    id: "paper",
    label: "内部模拟账本",
    shortLabel: "模拟账本",
    description: "统一 Paper Broker 虚拟资金 ($100,000)，零真实资金风险",
    tone: "accent",
  },
  broker_demo: {
    id: "broker_demo",
    label: "券商模拟盘 (Demo/Paper)",
    shortLabel: "券商模拟",
    description: "OKX Demo / Alpaca Paper / 富途模拟账户",
    tone: "warn",
  },
  live: {
    id: "live",
    label: "真实实盘资金",
    shortLabel: "实盘",
    description: "受硬风控防火墙与 Kill Switch 保护的真实资金通道",
    tone: "danger",
  },
};

interface ActiveContextValue {
  activeSymbol: string;
  setActiveSymbol: (symbol: string) => void;
  recentSymbols: string[];
  accountMode: AccountModeId;
  setAccountMode: (mode: AccountModeId) => void;
  accountMeta: AccountModeMeta;
}

const DEFAULT_RECENT = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "NVDA", "AAPL", "00700.HK", "600519.SH"];

const ActiveContext = createContext<ActiveContextValue>({
  activeSymbol: "BTC/USDT",
  setActiveSymbol: () => {},
  recentSymbols: DEFAULT_RECENT,
  accountMode: "paper",
  setAccountMode: () => {},
  accountMeta: ACCOUNT_MODES.paper,
});

export function ActiveContextProvider({ children }: { children: ReactNode }) {
  const [activeSymbol, setActiveSymbolState] = useState<string>(() => {
    try {
      return window.localStorage.getItem("alphaloop_active_symbol") || "BTC/USDT";
    } catch {
      return "BTC/USDT";
    }
  });

  const [recentSymbols, setRecentSymbols] = useState<string[]>(() => {
    try {
      const raw = window.localStorage.getItem("alphaloop_recent_symbols");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed.map(String);
      }
    } catch {
      // ignore
    }
    return DEFAULT_RECENT;
  });

  const [accountMode, setAccountModeState] = useState<AccountModeId>(() => {
    try {
      const saved = window.localStorage.getItem("alphaloop_account_mode") as AccountModeId | null;
      if (saved && saved in ACCOUNT_MODES) return saved;
    } catch {
      // ignore
    }
    return "paper";
  });

  const setActiveSymbol = useCallback((raw: string) => {
    const clean = raw.trim().toUpperCase();
    if (!clean) return;
    setActiveSymbolState(clean);
    setRecentSymbols((prev) => {
      const next = [clean, ...prev.filter((s) => s !== clean)].slice(0, 10);
      try {
        window.localStorage.setItem("alphaloop_active_symbol", clean);
        window.localStorage.setItem("alphaloop_recent_symbols", JSON.stringify(next));
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  const setAccountMode = useCallback((next: AccountModeId) => {
    setAccountModeState(next);
    try {
      window.localStorage.setItem("alphaloop_account_mode", next);
    } catch {
      // ignore
    }
  }, []);

  const value = useMemo(
    () => ({
      activeSymbol,
      setActiveSymbol,
      recentSymbols,
      accountMode,
      setAccountMode,
      accountMeta: ACCOUNT_MODES[accountMode],
    }),
    [activeSymbol, setActiveSymbol, recentSymbols, accountMode, setAccountMode]
  );

  return <ActiveContext.Provider value={value}>{children}</ActiveContext.Provider>;
}

export function useActiveContext() {
  return useContext(ActiveContext);
}

export function activeSymbolMarketLabel(symbol: string): string {
  const m = inferMarketFromSymbol(symbol);
  if (m === "a_share") return "A股";
  if (m === "hk_stock") return "港股";
  if (m === "us_stock") return "美股";
  return "Crypto";
}
