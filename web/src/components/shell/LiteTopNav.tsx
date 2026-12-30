import { useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  LogOut,
  OctagonAlert,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { logout } from "@/lib/api";
import { useActiveContext } from "@/lib/activeContext";
import { useAppMode } from "@/lib/appMode";
import { useCopilotState } from "@/lib/copilotHooks";
import { useRiskOverview } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";
import { EmergencyStopDialog } from "./EmergencyStopDialog";

const LITE_TABS = [
  { to: "/", label: "收益与持仓", end: true },
  { to: "/factory", label: "策略工坊", end: false },
  { to: "/risk", label: "风控中心", end: false },
] as const;

export function LiteTopNav({
  onOpenPalette,
}: {
  onOpenPalette: () => void;
}) {
  const { isCyber } = useTheme();
  const { appMode, setAppMode } = useAppMode();
  const { accountMode, setAccountMode } = useActiveContext();
  const { data: copilotState } = useCopilotState();
  const { data: riskOverview } = useRiskOverview();
  const queryClient = useQueryClient();

  const [showEmergency, setShowEmergency] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const isPaper = accountMode === "paper";
  const newEntriesBlocked = Boolean(
    copilotState?.risk_summary.new_entries_blocked ||
      (riskOverview?.active_locks?.length ?? 0) > 0 ||
      riskOverview?.emergency_locked
  );

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await logout();
      queryClient.clear();
    } finally {
      setLoggingOut(false);
    }
  };

  return (
    <>
      <header className="sticky top-0 z-40 flex h-[56px] shrink-0 items-center justify-between gap-3 border-b border-border/80 bg-bg/85 px-4 backdrop-blur-md lg:px-6">
        {/* Left: Brand Mark + Clean 3-Tab Pill Navigation */}
        <div className="flex min-w-0 items-center gap-3 lg:gap-5">
          <Link
            to="/"
            className="flex shrink-0 items-center gap-2 no-underline"
            title="AlphaLoop · Lite"
          >
            {isCyber ? (
              <span className="cyber-logo-box grid size-7 shrink-0 place-items-center">
                <Terminal className="size-3.5" />
              </span>
            ) : (
              <span className="volt-logo-mark inline-flex items-center px-2.5 py-1 text-[12.5px] leading-none">
                ALPHALOOP
              </span>
            )}
            {isCyber && (
              <span className="hidden font-mono text-[13px] font-bold tracking-[0.06em] text-text sm:inline">
                ALPHALOOP
              </span>
            )}
          </Link>

          <nav
            aria-label="Lite 主导航"
            className="inline-flex items-center gap-0.5 rounded-full border border-border/80 bg-surface/80 p-1"
          >
            {LITE_TABS.map((tab) => (
              <NavLink
                key={tab.to}
                to={tab.to}
                end={tab.end}
                className={({ isActive }) =>
                  cn(
                    "rounded-full px-3 py-1 text-[12px] font-semibold whitespace-nowrap no-underline transition",
                    isActive
                      ? "bg-card text-accent-text shadow-sm"
                      : "text-text-2 hover:text-text"
                  )
                }
              >
                {tab.label}
              </NavLink>
            ))}
          </nav>
        </div>

        {/* Right: Paper/Live, Risk Pill, OKX Lite/Pro Switch, Utilities */}
        <div className="flex shrink-0 items-center gap-2">
          {/* Paper / Live Toggle */}
          <div className="hidden rounded-lg border border-border bg-card p-0.5 font-mono text-[11px] sm:inline-flex">
            <button
              type="button"
              onClick={() => setAccountMode("paper")}
              className={cn(
                "rounded-md px-2.5 py-1 font-semibold transition",
                isPaper ? "bg-accent text-on-accent" : "text-text-2 hover:text-text"
              )}
            >
              模拟盘
            </button>
            <button
              type="button"
              onClick={() => setAccountMode("live")}
              className={cn(
                "rounded-md px-2.5 py-1 font-semibold transition",
                !isPaper ? "bg-bull/20 text-bull" : "text-text-2 hover:text-text"
              )}
            >
              实盘
            </button>
          </div>

          {/* Risk Guard Status Pill */}
          <Link
            to="/risk"
            className={cn(
              "hidden items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] font-semibold no-underline transition xl:inline-flex",
              newEntriesBlocked
                ? "border-bear/45 bg-bear-soft text-bear"
                : "border-bull/35 bg-bull-soft text-bull"
            )}
          >
            {newEntriesBlocked ? (
              <ShieldAlert className="size-3.5" />
            ) : (
              <ShieldCheck className="size-3.5" />
            )}
            <span>{newEntriesBlocked ? "已禁止开新仓" : "风控护栏正常"}</span>
          </Link>

          {/* OKX-style Lite <-> Pro Segmented Switch */}
          <div
            role="group"
            aria-label="Lite 与 Pro 模式切换"
            className="inline-flex rounded-lg border border-border bg-surface p-0.5 font-mono text-[11px]"
          >
            <button
              type="button"
              onClick={() => setAppMode("lite")}
              className={cn(
                "rounded-md px-2.5 py-1 font-bold transition",
                appMode === "lite"
                  ? "bg-accent text-on-accent shadow-xs"
                  : "text-text-2 hover:text-text"
              )}
            >
              Lite
            </button>
            <button
              type="button"
              onClick={() => setAppMode("pro")}
              className={cn(
                "rounded-md px-2.5 py-1 font-bold transition",
                appMode === "pro"
                  ? "bg-card text-accent-text shadow-xs"
                  : "text-text-2 hover:text-text"
              )}
              title="切换至 Pro 专业完整版（展开全部工作台侧边栏）"
            >
              Pro
            </button>
          </div>

          {/* Compact Utility Icons */}
          <button
            type="button"
            onClick={onOpenPalette}
            title="全局命令搜索 (⌘K)"
            aria-label="全局命令搜索 (⌘K)"
            className="hidden size-8 items-center justify-center rounded-lg border border-border bg-card text-text-2 transition hover:border-border-hover hover:text-text md:inline-flex"
          >
            <Search className="size-3.5" />
          </button>

          <Link
            to="/settings"
            title="连接与设置"
            aria-label="连接与设置"
            className="inline-flex size-8 items-center justify-center rounded-lg border border-border bg-card text-text-2 no-underline transition hover:border-border-hover hover:text-text"
          >
            <Settings className="size-3.5" />
          </Link>

          <button
            type="button"
            onClick={() => setShowEmergency(true)}
            title="紧急熔断停止"
            aria-label="紧急熔断停止"
            className="inline-flex size-8 items-center justify-center rounded-lg border border-danger/45 bg-card text-danger transition hover:bg-danger/12"
          >
            <OctagonAlert className="size-3.5" />
          </button>

          <button
            type="button"
            disabled={loggingOut}
            onClick={() => void handleLogout()}
            title="退出登录"
            aria-label="退出登录"
            className="hidden size-8 items-center justify-center rounded-lg border border-border bg-card text-text-3 transition hover:border-bear/45 hover:text-bear disabled:opacity-45 sm:inline-flex"
          >
            <LogOut className="size-3.5" />
          </button>
        </div>
      </header>

      {showEmergency && <EmergencyStopDialog onClose={() => setShowEmergency(false)} />}
    </>
  );
}
