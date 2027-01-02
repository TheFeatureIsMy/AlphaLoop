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
import RubberSegment from "@/components/RubberSegment";
import { logout } from "@/lib/api";
import { ACCOUNT_MODES, useActiveContext, type AccountModeId } from "@/lib/activeContext";
import { useAppMode } from "@/lib/appMode";
import { useCopilotState } from "@/lib/copilotHooks";
import { entryLockState, isBudgetVerified } from "@/lib/guardState";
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

const ACCOUNT_MODE_ORDER: AccountModeId[] = ["paper", "broker_demo", "live"];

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

  const lockState = entryLockState({
    emergencyLocked: riskOverview?.emergency_locked,
    activeLockCount: riskOverview?.active_locks?.length,
    externalBlocked: copilotState?.risk_summary.new_entries_blocked,
    accountState: riskOverview?.account_state,
    reasonCodes: riskOverview?.reason_codes,
  });
  // Entries are permitted while no guard can be evaluated, so "护栏正常" would advertise
  // loss limits that nothing enforces.
  const limitsUnenforced = lockState === "clear" && !isBudgetVerified(riskOverview?.guards);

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
      {/* Wraps instead of overlapping: below 1130px the tab row takes its own full-width line, so no
          control is ever painted over or clipped by the account-mode switch. */}
      <header className="quant-topbar @container sticky top-0 z-40 flex min-h-[54px] shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 px-4 lg:px-6">
        {/* Left: Authentic VOLT / Cyber Brand + Animated Segmented Nav */}
        <div className="contents @min-[1130px]:flex @min-[1130px]:min-w-0 @min-[1130px]:items-center @min-[1130px]:gap-3 @min-[1130px]:lg:gap-5">
          <Link
            to="/"
            className="order-1 flex min-h-[24px] shrink-0 items-center gap-2 no-underline @min-[1130px]:order-none"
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
              "order-3 flex w-full items-center gap-0.5 border border-border bg-card p-1 @min-[1130px]:order-none @min-[1130px]:w-auto",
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
                      "relative inline-flex min-h-8 flex-1 items-center justify-center gap-1.5 px-3 py-1 text-[12.5px] whitespace-nowrap no-underline transition-colors @min-[1130px]:min-h-0 @min-[1130px]:flex-none",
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

        {/* Right: RubberSegment Paper/Live & Lite/Pro, Risk LED Pill, Theme Swatch, Utilities */}
        <div className="order-2 flex shrink-0 items-center gap-2 @min-[1130px]:order-none">
          {/* Draggable RubberSegment Account Mode Switch — a two-item control rendered 券商模拟 as 实盘 */}
          <div className="hidden sm:inline-flex">
            <RubberSegment
              aria-label="账户模式切换"
              size="sm"
              radius={isCyber ? 3 : 8}
              trackColor="var(--card)"
              thumbColor={
                accountMode === "paper"
                  ? "var(--accent)"
                  : accountMode === "broker_demo"
                    ? "var(--warn)"
                    : "var(--status-danger)"
              }
              textColor="var(--text-2)"
              activeTextColor={accountMode === "live" ? "var(--on-bear)" : "var(--on-accent)"}
              value={accountMode}
              onChange={(v) => setAccountMode(v as AccountModeId)}
              items={ACCOUNT_MODE_ORDER.map((m) => ({
                value: m,
                label: ACCOUNT_MODES[m].shortLabel,
              }))}
            />
          </div>

          {/* Risk Guard LED Pill */}
          <Link
            to="/risk"
            title={
              limitsUnenforced
                ? "亏损限额未生效：该账户没有已实现盈亏数据源，防火墙无法校验日亏/周亏/连亏上限；新开仓不受这三项限额约束。"
                : undefined
            }
            className={cn(
              "hidden items-center gap-1.5 border px-2.5 py-1 font-mono text-[11px] font-semibold no-underline transition xl:inline-flex",
              ctrlRadius,
              lockState === "blocked"
                ? "border-bear/45 bg-bear-soft text-bear"
                : limitsUnenforced
                  ? "border-warn/40 bg-warn/10 text-warn"
                  : lockState === "clear"
                    ? "border-border bg-card text-text-2 hover:border-border-hover hover:text-text"
                    : "border-warn/40 bg-warn/10 text-warn"
            )}
          >
            {lockState === "blocked" ? (
              <ShieldAlert className="size-3.5 text-bear" />
            ) : limitsUnenforced ? (
              <ShieldAlert className="size-3.5 text-warn" />
            ) : lockState === "clear" ? (
              <ShieldCheck className="size-3.5 text-bull" />
            ) : (
              <Shield className="size-3.5 text-warn" />
            )}
            <span>
              {lockState === "blocked"
                ? "已禁止开新仓"
                : limitsUnenforced
                  ? "限额未生效"
                  : lockState === "clear"
                    ? "护栏正常"
                    : "护栏待确认"}
            </span>
          </Link>

          {/* Draggable RubberSegment OKX-Style Lite <-> Pro Switch */}
          <RubberSegment
            aria-label="Lite 与 Pro 模式切换"
            size="sm"
            radius={isCyber ? 3 : 8}
            trackColor="var(--card)"
            thumbColor="var(--accent)"
            textColor="var(--text-2)"
            activeTextColor="var(--on-accent)"
            value={appMode}
            onChange={(v) => setAppMode(v as "lite" | "pro")}
            items={[
              { value: "lite", label: "Lite" },
              { value: "pro", label: "Pro" },
            ]}
          />

          {/* AI 管家 launcher is portalled here, so the shell lays it out and it can never cover page data */}
          <div data-copilot-dock className="hidden size-8 md:block" />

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
