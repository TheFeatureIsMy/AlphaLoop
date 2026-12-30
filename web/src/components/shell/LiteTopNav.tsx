import { useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { motion } from "motion/react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Cpu,
  LogOut,
  OctagonAlert,
  Search,
  Settings,
  Shield,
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
  { to: "/", label: "收益与持仓", icon: Activity, end: true },
  { to: "/factory", label: "策略工坊", icon: Cpu, end: false },
  { to: "/risk", label: "风控中心", icon: Shield, end: false },
] as const;

const SPRING = { type: "spring" as const, stiffness: 460, damping: 34 };

export function LiteTopNav({
  onOpenPalette,
}: {
  onOpenPalette: () => void;
}) {
  const { palette, isCyber, cyclePalette } = useTheme();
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

  const swatchColor = palette === "cyber" ? "#00ff9d" : "#d8ff3d";
  const ctrlRadius = isCyber ? "rounded-[3px]" : "rounded-[8px]";
  const innerRadius = isCyber ? "rounded-[2px]" : "rounded-[6px]";

  return (
    <>
      <header className="quant-topbar sticky top-0 z-40 flex h-[54px] shrink-0 items-center justify-between gap-3 px-4 lg:px-6">
        {/* Left: Authentic VOLT / Cyber Brand + Animated Segmented Nav */}
        <div className="flex min-w-0 items-center gap-3 lg:gap-5">
          <Link
            to="/"
            className="flex shrink-0 items-center gap-2 no-underline"
            title="AlphaLoop · VOLT Terminal"
          >
            {isCyber ? (
              <div className="flex items-center gap-2">
                <span className="cyber-logo-box grid size-7 shrink-0 place-items-center">
                  <Terminal className="size-3.5" />
                </span>
                <span className="hidden font-mono text-[13px] font-bold tracking-[0.06em] text-text sm:inline">
                  ALPHALOOP
                </span>
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <span className="volt-logo-mark inline-flex items-center px-2.5 py-1 text-[12.5px] leading-none">
                  ALPHALOOP
                </span>
                <span className="hidden font-mono text-[10.5px] font-semibold tracking-[0.12em] text-text-3 md:inline">
                  VOLT
                </span>
              </div>
            )}
          </Link>

          <nav
            aria-label="Lite 主导航"
            className={cn(
              "inline-flex items-center gap-0.5 border border-border bg-card p-1",
              ctrlRadius
            )}
          >
            {LITE_TABS.map((tab) => {
              const Icon = tab.icon;
              return (
                <NavLink
                  key={tab.to}
                  to={tab.to}
                  end={tab.end}
                  className={({ isActive }) =>
                    cn(
                      "relative inline-flex items-center gap-1.5 px-3 py-1 text-[12.5px] whitespace-nowrap no-underline transition-colors",
                      innerRadius,
                      isActive
                        ? "font-display font-bold text-on-nav-sel"
                        : "font-semibold text-text-2 hover:text-text"
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      {isActive && (
                        <motion.span
                          layoutId="lite-top-nav-pill"
                          transition={SPRING}
                          className={cn(
                            "absolute inset-0 -z-0 bg-nav-sel shadow-card",
                            isCyber ? "cyber-nav-active rounded-[2px]" : "volt-nav-active rounded-[6px]"
                          )}
                        />
                      )}
                      <Icon
                        className={cn(
                          "relative z-10 size-3.5 shrink-0",
                          isActive ? "text-accent-text" : "text-text-3"
                        )}
                      />
                      <span className="relative z-10">{tab.label}</span>
                    </>
                  )}
                </NavLink>
              );
            })}
          </nav>
        </div>

        {/* Right: Paper/Live, Risk LED Pill, Animated Lite/Pro Switch, Theme Swatch, Utilities */}
        <div className="flex shrink-0 items-center gap-2">
          {/* Animated Paper / Live Segmented Switch */}
          <div
            className={cn(
              "hidden border border-border bg-card p-0.5 font-mono text-[11px] sm:inline-flex",
              ctrlRadius
            )}
          >
            {(
              [
                { id: "paper", label: "模拟盘" },
                { id: "live", label: "实盘" },
              ] as const
            ).map((m) => {
              const active = m.id === "paper" ? isPaper : !isPaper;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setAccountMode(m.id)}
                  className={cn(
                    "relative cursor-pointer px-2.5 py-1 font-bold transition-colors",
                    innerRadius,
                    active
                      ? m.id === "live"
                        ? "text-bull"
                        : "text-on-accent"
                      : "text-text-2 hover:text-text"
                  )}
                >
                  {active && (
                    <motion.span
                      layoutId="lite-acct-pill"
                      transition={SPRING}
                      className={cn(
                        "absolute inset-0 -z-0",
                        innerRadius,
                        m.id === "live" ? "bg-bull-soft ring-1 ring-bull/35" : "bg-accent"
                      )}
                    />
                  )}
                  <span className="relative z-10">{m.label}</span>
                </button>
              );
            })}
          </div>

          {/* Risk Guard LED Pill */}
          <Link
            to="/risk"
            className={cn(
              "hidden items-center gap-1.5 border px-2.5 py-1 font-mono text-[11px] font-semibold no-underline transition xl:inline-flex",
              ctrlRadius,
              newEntriesBlocked
                ? "border-bear/45 bg-bear-soft text-bear"
                : "border-border bg-card text-text-2 hover:border-border-hover hover:text-text"
            )}
          >
            {newEntriesBlocked ? (
              <ShieldAlert className="size-3.5 text-bear" />
            ) : (
              <ShieldCheck className="size-3.5 text-bull" />
            )}
            <span>{newEntriesBlocked ? "已禁止开新仓" : "护栏正常"}</span>
          </Link>

          {/* Animated OKX-Style Lite <-> Pro Switch */}
          <div
            role="group"
            aria-label="Lite 与 Pro 模式切换"
            className={cn(
              "inline-flex border border-border bg-card p-0.5 font-mono text-[11px]",
              ctrlRadius
            )}
          >
            {(["lite", "pro"] as const).map((mode) => {
              const active = appMode === mode;
              return (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setAppMode(mode)}
                  title={mode === "pro" ? "展开 Pro 专业版全部工作台" : "Lite 极简版"}
                  className={cn(
                    "relative cursor-pointer px-2.5 py-1 font-bold uppercase transition-colors",
                    innerRadius,
                    active
                      ? mode === "lite"
                        ? "text-on-accent"
                        : "text-accent-text"
                      : "text-text-2 hover:text-text"
                  )}
                >
                  {active && (
                    <motion.span
                      layoutId="lite-mode-pill"
                      transition={SPRING}
                      className={cn(
                        "absolute inset-0 -z-0",
                        innerRadius,
                        mode === "lite" ? "bg-accent" : "bg-nav-sel ring-1 ring-accent/35"
                      )}
                    />
                  )}
                  <span className="relative z-10">{mode === "lite" ? "Lite" : "Pro"}</span>
                </button>
              );
            })}
          </div>

          {/* Theme Palette Swatch (VOLT <-> Cyber) */}
          <button
            type="button"
            onClick={(e) => cyclePalette({ clientX: e.clientX, clientY: e.clientY })}
            title={palette === "cyber" ? "当前赛博终端，点击切至电光 VOLT" : "当前电光 VOLT，点击切至赛博终端"}
            aria-label="切换外观主题"
            className={cn(
              "cyber-control hidden size-8 cursor-pointer items-center justify-center border border-border bg-card hover:border-border-hover md:inline-flex",
              ctrlRadius
            )}
          >
            <span
              className="size-3 rounded-full ring-1 ring-black/25"
              style={{ background: swatchColor }}
            />
          </button>

          <button
            type="button"
            onClick={onOpenPalette}
            title="全局命令搜索 (⌘K)"
            aria-label="全局命令搜索 (⌘K)"
            className={cn(
              "cyber-control hidden size-8 cursor-pointer items-center justify-center border border-border bg-card text-text-2 transition hover:border-border-hover hover:text-text md:inline-flex",
              ctrlRadius
            )}
          >
            <Search className="size-3.5" />
          </button>

          <Link
            to="/settings"
            title="连接与设置"
            aria-label="连接与设置"
            className={cn(
              "cyber-control inline-flex size-8 items-center justify-center border border-border bg-card text-text-2 no-underline transition hover:border-border-hover hover:text-text",
              ctrlRadius
            )}
          >
            <Settings className="size-3.5" />
          </Link>

          <button
            type="button"
            onClick={() => setShowEmergency(true)}
            title="紧急熔断停止"
            aria-label="紧急熔断停止"
            className={cn(
              "cyber-control inline-flex size-8 cursor-pointer items-center justify-center border border-danger/45 bg-card text-danger transition hover:bg-danger/12",
              ctrlRadius
            )}
          >
            <OctagonAlert className="size-3.5" />
          </button>

          <button
            type="button"
            disabled={loggingOut}
            onClick={() => void handleLogout()}
            title="退出登录"
            aria-label="退出登录"
            className={cn(
              "cyber-control hidden size-8 cursor-pointer items-center justify-center border border-border bg-card text-text-3 transition hover:border-bear/45 hover:text-bear disabled:opacity-45 sm:inline-flex",
              ctrlRadius
            )}
          >
            <LogOut className="size-3.5" />
          </button>
        </div>
      </header>

      {showEmergency && <EmergencyStopDialog onClose={() => setShowEmergency(false)} />}
    </>
  );
}
