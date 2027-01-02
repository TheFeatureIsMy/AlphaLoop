import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { motion } from "motion/react";
import {
  Bell,
  LogOut,
  MessageSquarePlus,
  OctagonAlert,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  ShieldCheck,
  Terminal,
  User,
  X,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { api, logout } from "@/lib/api";
import { useActiveContext, ACCOUNT_MODES, type AccountModeId } from "@/lib/activeContext";
import { useAppMode } from "@/lib/appMode";
import { ACCOUNT_BASE_CURRENCY, ACCOUNT_BASE_CURRENCY_CODE, formatSignedCurrency } from "@/lib/format";
import { useCurrentTenant, useCurrentUser, useGlobalStatus, useLiveReadiness } from "@/lib/hooks";
import { useActiveAccountEquity, usePaperBrokerAccount } from "@/lib/v3Hooks";
import { navGroupsForMode } from "@/lib/nav";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import { useToast } from "@/lib/toast";
import { useDialogFocus } from "@/lib/useDialogFocus";
import { cn } from "@/lib/utils";
import { THEME_PALETTE_META, useTheme } from "@/theme/ThemeProvider";
import { EmergencyStopDialog } from "./EmergencyStopDialog";
import { NotificationPopover } from "./NotificationPopover";
import { ObsidianModal } from "./ObsidianModal";
import { VoltButton } from "./VoltButton";

const COLLAPSE_KEY = "alphaloop-sidebar-collapsed-v4";

export function AppSidebar({
  mobileOpen,
  onCloseMobile,
  onOpenPalette,
  onOpenIgnition,
}: {
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onOpenPalette: () => void;
  onOpenIgnition: () => void;
}) {
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(COLLAPSE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [showEmergency, setShowEmergency] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [showNotifications, setShowNotifications] = useState(false);
  const bellRef = useRef<HTMLButtonElement>(null);
  const [fbCategory, setFbCategory] = useState<"idea" | "bug" | "ux">("idea");
  const [fbTitle, setFbTitle] = useState("");
  const [fbContent, setFbContent] = useState("");
  const [fbSubmitting, setFbSubmitting] = useState(false);

  const location = useLocation();
  const { notify } = useToast();
  const { accountMode, setAccountMode } = useActiveContext();
  const { appMode, setAppMode } = useAppMode();
  const navGroups = navGroupsForMode(appMode);
  const queryClient = useQueryClient();
  const { palette, isCyber, setPalette, cyclePalette } = useTheme();
  const { data: paperAccount } = usePaperBrokerAccount();
  const { data: readiness } = useLiveReadiness();
  const { data: currentUser } = useCurrentUser();
  const { data: currentTenant } = useCurrentTenant();
  const { data: globalStatus } = useGlobalStatus();
  // Same source the notification panel lists, so the dot never claims an alert the panel cannot show.
  const alertCount = globalStatus?.reason_codes?.length ?? 0;

  const submitFeedback = async () => {
    const clean = fbContent.trim();
    if (clean.length < 2 || fbSubmitting) return;
    setFbSubmitting(true);
    try {
      await api.post("/api/telemetry/feedback", {
        category: fbCategory,
        title: fbTitle.trim(),
        content: clean,
        client_route: `${location.pathname}${location.search}`.slice(0, 240),
      });
      setFeedbackOpen(false);
      setFbTitle("");
      setFbContent("");
      notify("感谢反馈，已直达管理员看板", "你的想法/问题已附带当前页面上下文同步给管理员", "bull");
    } catch (e) {
      notify("提交失败", e instanceof Error ? e.message : "请稍后重试", "bear");
    } finally {
      setFbSubmitting(false);
    }
  };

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

  useEffect(() => {
    try {
      window.localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
    } catch {
      // ignore
    }
  }, [collapsed]);

  const mobileDrawerRef = useRef<HTMLElement>(null);
  useDialogFocus(mobileOpen, mobileDrawerRef, onCloseMobile);

  const { passed: passedCount, total: totalCount, pct, known: readinessKnown } = countPassedReadinessChecks(readiness?.checks);
  const liveReady = Boolean(readiness?.can_start_live_small);
  const { isPaper: isPaperMode, equity: displayEquity } = useActiveAccountEquity();
  const paperTotalPnl = paperAccount?.total_pnl ?? 0;

  const swatchColor = (id: string) => (id === "cyber" ? "#00ff9d" : "#d8ff3d");

  const renderBell = (tone: string) => (
    <button
      ref={bellRef}
      type="button"
      onClick={() => setShowNotifications((v) => !v)}
      aria-label={alertCount > 0 ? `消息通知，${alertCount} 条系统事件待处理` : "消息通知"}
      title={alertCount > 0 ? `${alertCount} 条系统事件待处理` : "消息通知"}
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center rounded-[8px] border text-text-3 transition-colors hover:text-text",
        tone,
        showNotifications && "border-border bg-surface text-text"
      )}
    >
      <Bell className="size-4" />
      {alertCount > 0 && (
        <span className="absolute right-1.5 top-1.5 size-1.5 rounded-full bg-bear shadow-[0_0_8px_var(--bear)]" />
      )}
    </button>
  );

  const renderContent = (isCollapsed: boolean) => (
    <div className="quant-sidebar flex h-full flex-col font-sans">
      {/* VOLT Brand Header with Clipped Trapezoid Electric Mark */}
      <div
        className={cn(
          "flex h-[52px] shrink-0 items-center border-b border-border px-3",
          isCollapsed ? "justify-center" : "justify-between"
        )}
      >
        <NavLink
          to="/"
          onClick={onCloseMobile}
          className="flex min-h-[32px] items-center gap-2.5 no-underline"
          title="AlphaLoop · VOLT Terminal"
        >
          {isCyber ? (
            isCollapsed ? (
              <span className="cyber-logo-box grid size-8 shrink-0 place-items-center">
                <Terminal className="size-4" />
              </span>
            ) : (
              <div className="flex items-center gap-2.5">
                <span className="cyber-logo-box grid size-[30px] shrink-0 place-items-center">
                  <Terminal className="size-4" />
                </span>
                <div className="leading-none">
                  <div className="font-mono text-[13px] font-bold tracking-[0.06em] text-text">
                    ALPHALOOP
                  </div>
                  <div className="mt-0.5 font-mono text-[11px] uppercase tracking-[0.12em] text-accent-text/80">
                    CYBER
                  </div>
                </div>
              </div>
            )
          ) : isCollapsed ? (
            <span className="volt-logo-mark grid h-8 w-8 shrink-0 place-items-center text-[14px]">
              A
            </span>
          ) : (
            <div className="flex items-center gap-2">
              <span className="volt-logo-mark inline-flex items-center px-3 py-1 text-[13.5px] leading-none">
                ALPHALOOP
              </span>
              <span className="font-mono text-[11px] font-semibold tracking-[0.12em] text-text-3">
                VOLT
              </span>
            </div>
          )}
        </NavLink>

        {!isCollapsed && (
          <div className="flex shrink-0 items-center gap-1">
            {renderBell("size-7 border-transparent hover:border-border hover:bg-surface")}
            <button
              type="button"
              onClick={() => setCollapsed(true)}
              title="收起导航栏"
              aria-label="收起导航栏"
              className="hidden size-7 items-center justify-center rounded-[8px] border border-transparent text-text-3 hover:border-border hover:bg-surface hover:text-text lg:inline-flex"
            >
              <PanelLeftClose className="size-4" />
            </button>
          </div>
        )}

        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="关闭导航菜单"
          className="inline-flex size-7 items-center justify-center rounded-[8px] text-text-3 hover:bg-surface hover:text-text lg:hidden"
        >
          <X className="size-4" />
        </button>
      </div>

      {/* Expand Trigger when collapsed */}
      {isCollapsed && (
        <div className="hidden justify-center gap-1.5 pt-2.5 lg:flex">
          <button
            type="button"
            onClick={() => setCollapsed(false)}
            title="展开导航栏"
            aria-label="展开导航栏"
            className="inline-flex size-9 items-center justify-center rounded-[8px] border border-border bg-card text-text-3 hover:border-border-hover hover:text-text"
          >
            <PanelLeftOpen className="size-4" />
          </button>
          {renderBell("size-9 border-border bg-card hover:border-border-hover")}
        </div>
      )}

      {/* OKX-Style Lite <-> Pro Mode Switcher */}
      {!isCollapsed ? (
        <div className="border-b border-border/70 px-2.5 py-2">
          <div className="grid grid-cols-2 rounded-[8px] border border-border bg-surface p-0.5 font-mono text-[11px]">
            <button
              type="button"
              onClick={() => setAppMode("lite")}
              className={cn(
                "rounded-[6px] py-1 font-bold transition",
                appMode === "lite"
                  ? "bg-accent text-on-accent shadow-sm"
                  : "text-text-2 hover:text-text"
              )}
            >
              Lite 极简
            </button>
            <button
              type="button"
              onClick={() => setAppMode("pro")}
              className={cn(
                "rounded-[6px] py-1 font-bold transition",
                appMode === "pro"
                  ? "bg-card text-accent-text shadow-sm"
                  : "text-text-2 hover:text-text"
              )}
            >
              Pro 专业
            </button>
          </div>
        </div>
      ) : (
        <div className="flex justify-center border-b border-border/70 py-2">
          <button
            type="button"
            onClick={() => setAppMode(appMode === "lite" ? "pro" : "lite")}
            title={appMode === "lite" ? "当前 Lite 极简版，点击切至 Pro 专业版" : "当前 Pro 专业版，点击切回 Lite 极简版"}
            className="h-7 rounded-[6px] border border-border bg-surface px-2 font-mono text-[10px] font-bold text-accent-text"
          >
            {appMode === "lite" ? "LITE" : "PRO"}
          </button>
        </div>
      )}

      {/* Navigation Groups — VOLT Active Solid Lime Block (#D8FF3D + #0A0A0C ink) */}
      <nav aria-label="主导航" className="flex-1 space-y-5 overflow-y-auto px-2.5 py-4">
        {navGroups.map((group) => (
          <div key={group.label}>
            {!isCollapsed && (
              <div className="volt-eyebrow mb-1.5 px-2.5">
                {group.label}
              </div>
            )}
            <div className="space-y-1">
              {group.routes.map((route) => {
                const Icon = route.icon;
                const accessibleLabel =
                  route.id === "quantFactory" ? `${route.label} 量化工厂` : route.label;
                return (
                  <NavLink
                    key={route.id}
                    to={route.path}
                    end={route.path === "/"}
                    onClick={onCloseMobile}
                    aria-label={accessibleLabel}
                    title={isCollapsed ? route.label : undefined}
                    className={({ isActive }) =>
                      cn(
                        "group relative flex items-center rounded-[8px] text-[13px] transition-colors",
                        isCollapsed ? "justify-center p-2.5" : "gap-2.5 px-3 py-2",
                        isActive
                          ? "font-display font-bold text-on-nav-sel"
                          : "font-semibold text-text-2 hover:bg-card hover:text-text"
                      )
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive && (
                          <motion.span
                            layoutId="sidebar-active-pill"
                            transition={{ type: "spring", stiffness: 480, damping: 36 }}
                            className={cn(
                              "absolute inset-0 -z-0 bg-nav-sel shadow-card",
                              isCyber ? "cyber-nav-active rounded-[4px]" : "volt-nav-active rounded-[8px]"
                            )}
                          />
                        )}
                        <Icon
                          className={cn(
                            "relative z-10 size-[17px] shrink-0 transition-colors",
                            isActive ? "text-accent-text" : "text-text-3 group-hover:text-accent-text"
                          )}
                        />
                        {!isCollapsed && <span className="relative z-10 truncate">{route.label}</span>}
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* Bottom Account & VOLT Control Deck */}
      <div className="shrink-0 space-y-2 border-t border-border p-2.5">
        {/* Readiness Gate Card with VOLT Glowing Gradient Progress Bar */}
        {!isCollapsed ? (
          <button
            type="button"
            onClick={onOpenIgnition}
            className={cn(
              "w-full rounded-[12px] border bg-card p-3 text-left transition-all hover:border-border-hover",
              liveReady ? "volt-border-card" : "border-border"
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-2 font-mono text-[11px] font-semibold text-text-2">
                <span className={isPaperMode ? "volt-led" : liveReady ? "volt-led-bull" : "volt-led"} />
                {isPaperMode
                  ? "模拟账本权益"
                  : accountMode === "broker_demo"
                  ? "券商模拟账户"
                  : !readinessKnown
                  ? "准入未确认"
                  : liveReady
                  ? "实盘就绪"
                  : "实盘准入中"}
              </span>
              <span className="tnum rounded-[5px] bg-surface px-1.5 py-0.5 font-mono text-[11px] font-bold text-accent-text">
                {isPaperMode
                  ? `${paperAccount?.open_count ?? 0}仓·${paperAccount?.pending_count ?? 0}挂`
                  : readinessKnown
                    ? `${passedCount}/${totalCount}`
                    : "—"}
              </span>
            </div>
            <div className="tnum mt-1.5 flex items-baseline gap-1.5 font-display text-[19px] font-extrabold tracking-tight text-text">
              {displayEquity != null ? (
                <>
                  <span>
                    {ACCOUNT_BASE_CURRENCY}
                    {displayEquity.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </span>
                  <span className="font-mono text-[11px] font-medium text-text-3">
                    {ACCOUNT_BASE_CURRENCY_CODE}
                  </span>
                </>
              ) : isPaperMode ? (
                "—"
              ) : liveReady ? (
                "可小仓实盘"
              ) : (
                "待接入实盘"
              )}
            </div>
            {isPaperMode && paperAccount ? (
              <div className="mt-1.5 flex items-center justify-between font-mono text-[10.5px]">
                <span className="text-text-3">
                  可用 ${paperAccount.cash.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </span>
                <span
                  className={cn(
                    "tnum font-semibold",
                    paperTotalPnl > 0 ? "text-bull" : paperTotalPnl < 0 ? "text-bear" : "text-text-3"
                  )}
                >
                  盈亏 {formatSignedCurrency(paperTotalPnl)}
                </span>
              </div>
            ) : (
              <div className="volt-bar mt-2">
                <i className="volt-bar-fill" style={{ width: `${readinessKnown ? Math.max(4, pct) : 0}%` }} />
              </div>
            )}
          </button>
        ) : (
          <button
            type="button"
            onClick={onOpenIgnition}
            title={`实盘准入 ${readinessKnown ? `${passedCount}/${totalCount}` : "未确认"}`}
            aria-label={`实盘准入 ${readinessKnown ? `${passedCount}/${totalCount}` : "未确认"}`}
            className="mx-auto flex size-10 items-center justify-center rounded-[10px] border border-border bg-card text-accent-text hover:border-accent/50"
          >
            <ShieldCheck className="size-4" />
          </button>
        )}

        {/* Account Mode Switcher (模拟账本 / 券商模拟 / 实盘) + Theme & Account Identity */}
        {!isCollapsed ? (
          <div className="space-y-1.5">
            <div
              role="group"
              aria-label="全局账户模式"
              className="grid grid-cols-3 gap-0.5 rounded-[8px] border border-border bg-card p-[3px]"
            >
              {(["paper", "broker_demo", "live"] as AccountModeId[]).map((m) => {
                const info = ACCOUNT_MODES[m];
                const active = accountMode === m;
                return (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setAccountMode(m)}
                    title={info.description}
                    className={cn(
                      "h-7 rounded-[6px] font-mono text-[10px] font-semibold transition",
                      active
                        ? m === "live"
                          ? "bg-danger text-white"
                          : m === "broker_demo"
                          ? "bg-warn/20 text-warn"
                          : "bg-accent-soft text-accent-text"
                        : "text-text-3 hover:text-text"
                    )}
                  >
                    {info.shortLabel}
                  </button>
                );
              })}
            </div>
            <div
              role="radiogroup"
              aria-label="切换外观主题"
              className={cn(
                "grid grid-cols-2 gap-1 border border-border bg-card p-[3px]",
                isCyber ? "rounded-[2px]" : "rounded-[8px]"
              )}
            >
              {THEME_PALETTE_META.map((item) => {
                const active = palette === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={(e) => setPalette(item.id, { clientX: e.clientX, clientY: e.clientY })}
                    title={`${item.name}（${item.enName}）`}
                    className={cn(
                      "inline-flex items-center justify-center gap-1.5 py-1 text-[11px] font-bold transition-colors",
                      isCyber ? "rounded-[2px] font-mono uppercase tracking-[0.06em]" : "rounded-[6px] font-display",
                      active
                        ? cn("bg-nav-sel text-on-nav-sel", isCyber ? "cyber-tab-active" : "volt-nav-active")
                        : "text-text-2 hover:bg-surface hover:text-text"
                    )}
                  >
                    <span
                      className="size-2 shrink-0 rounded-full ring-1 ring-black/25"
                      style={{ background: swatchColor(item.id) }}
                    />
                    <span>{item.shortLabel}</span>
                  </button>
                );
              })}
            </div>
            <div className="flex items-center justify-between gap-2 rounded-[8px] border border-border bg-card px-2.5 py-1.5">
              <div className="flex min-w-0 items-center gap-2">
                <span className="grid size-5 shrink-0 place-items-center rounded-full bg-surface text-text-2">
                  <User className="size-3" />
                </span>
                <div className="min-w-0 leading-tight">
                  <div
                    className="truncate text-[11.5px] font-semibold text-text"
                    title={currentUser?.username ?? "已登录终端"}
                  >
                    {currentUser?.username ?? "已登录终端"}
                  </div>
                  {currentTenant?.name && currentTenant.name !== currentUser?.username && (
                    <div
                      className="truncate font-mono text-[11px] text-text-3"
                      title={currentTenant.name}
                    >
                      {currentTenant.name}
                    </div>
                  )}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => setFeedbackOpen(true)}
                  title="提建议 / 报 Bug"
                  aria-label="提建议 / 报 Bug"
                  className="inline-flex size-8 shrink-0 items-center justify-center rounded-[6px] text-text-3 transition-colors hover:bg-surface hover:text-accent-text"
                >
                  <MessageSquarePlus className="size-4" />
                </button>
                <button
                  type="button"
                  disabled={loggingOut}
                  onClick={handleLogout}
                  title="退出登录"
                  aria-label="退出登录"
                  className="inline-flex size-8 shrink-0 items-center justify-center rounded-[6px] text-text-3 transition-colors hover:bg-surface hover:text-bear disabled:opacity-45"
                >
                  <LogOut className="size-4" />
                </button>
              </div>
            </div>
          </div>
        ) : null}

        {/* AI 管家 launcher is portalled here, so the shell lays it out and it can never cover page data */}
        <div
          data-copilot-dock
          className={cn(isCollapsed ? "mx-auto size-9" : "h-9 w-full")}
        />

        {/* Quick Utilities: Search, Theme Cycle (collapsed), VOLT Emergency Stop */}
        <div
          className={cn(
            "flex items-center gap-1.5",
            isCollapsed ? "flex-col" : "justify-between"
          )}
        >
          <button
            type="button"
            onClick={onOpenPalette}
            title="全局命令搜索 (⌘K)"
            aria-label="全局命令搜索 (⌘K)"
            className={cn(
              "inline-flex items-center justify-center gap-1.5 rounded-[8px] border border-border bg-card text-[12px] font-semibold text-text-2 hover:border-border-hover hover:bg-surface hover:text-text",
              isCollapsed ? "size-9" : "h-8 flex-1 px-2.5"
            )}
          >
            <Search className="size-3.5" />
            {!isCollapsed && <span>搜索</span>}
            {!isCollapsed && (
              <kbd className="ml-auto rounded-[5px] border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-text-3">
                ⌘K
              </kbd>
            )}
          </button>

          {isCollapsed && (
            <>
              <button
                type="button"
                onClick={(e) => cyclePalette({ clientX: e.clientX, clientY: e.clientY })}
                title="切换主题（电光 / 赛博）"
                aria-label="切换外观主题"
                className="cyber-control inline-flex size-8 shrink-0 items-center justify-center rounded-[8px] border border-border bg-card hover:border-border-hover"
              >
                <span
                  className="size-3 rounded-full ring-1 ring-black/25"
                  style={{ background: swatchColor(palette) }}
                />
              </button>
              <button
                type="button"
                disabled={loggingOut}
                onClick={handleLogout}
                title={`退出登录${currentUser?.username ? ` (${currentUser.username})` : ""}`}
                aria-label="退出登录"
                className="inline-flex size-8 shrink-0 items-center justify-center rounded-[8px] border border-border bg-card text-text-3 hover:border-bear/45 hover:text-bear disabled:opacity-45"
              >
                <LogOut className="size-3.5" />
              </button>
            </>
          )}

          <button
            type="button"
            onClick={() => setShowEmergency(true)}
            title="紧急熔断停止"
            aria-label="紧急熔断停止"
            className={cn(
              "inline-flex shrink-0 items-center justify-center gap-1 rounded-[8px] border border-danger/45 bg-card font-display text-[11.5px] font-bold text-danger hover:bg-danger/12",
              isCollapsed ? "size-8" : "h-8 px-2.5"
            )}
          >
            <OctagonAlert className="size-3.5" />
            {!isCollapsed && <span>紧急停止</span>}
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          "hidden h-full shrink-0 border-r border-border transition-[width] duration-200 lg:block",
          collapsed ? "w-[68px]" : "w-[228px]"
        )}
      >
        {renderContent(collapsed)}
      </aside>

      {/* Mobile Drawer Sidebar */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/55 backdrop-blur-xs"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside
            ref={mobileDrawerRef}
            role="dialog"
            aria-modal="true"
            aria-label="主导航菜单"
            tabIndex={-1}
            className="relative z-10 h-full w-[248px] border-r border-border shadow-modal"
          >
            {renderContent(false)}
          </aside>
        </div>
      )}

      {showEmergency && <EmergencyStopDialog onClose={() => setShowEmergency(false)} />}

      {showNotifications && (
        <NotificationPopover anchor={bellRef.current} onClose={() => setShowNotifications(false)} />
      )}

      {feedbackOpen && (
        <ObsidianModal
          open
          onClose={() => setFeedbackOpen(false)}
          maxWidth="max-w-[460px]"
          title="提建议 / 报 Bug"
          subtitle={`当前页面：${location.pathname}${location.search}（提交后直达管理员观测台）`}
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setFeedbackOpen(false)}>
                取消
              </VoltButton>
              <VoltButton
                variant="primary"
                loading={fbSubmitting}
                disabled={fbContent.trim().length < 2}
                onClick={() => void submitFeedback()}
              >
                提交反馈
              </VoltButton>
            </>
          }
        >
          <div className="space-y-3">
            <div className="grid grid-cols-3 gap-1.5 font-mono text-[11.5px]">
              {(
                [
                  { id: "idea", label: "💡 产品建议" },
                  { id: "bug", label: "🐛 Bug 反馈" },
                  { id: "ux", label: "✨ 体验优化" },
                ] as const
              ).map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setFbCategory(c.id)}
                  className={cn(
                    "rounded-lg border px-2.5 py-2 font-semibold transition",
                    fbCategory === c.id
                      ? "border-accent bg-accent-soft text-accent-text"
                      : "border-border bg-surface text-text-2 hover:text-text"
                  )}
                >
                  {c.label}
                </button>
              ))}
            </div>
            <input
              value={fbTitle}
              onChange={(e) => setFbTitle(e.target.value)}
              placeholder="简短标题（可选，如：回测图想加基准线对比）"
              className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-[13px] text-text placeholder:text-text-3 focus:border-accent"
            />
            <textarea
              rows={4}
              value={fbContent}
              onChange={(e) => setFbContent(e.target.value)}
              placeholder="说说你的想法，或刚刚遇到了什么问题…"
              className="w-full resize-none rounded-xl border border-border bg-surface p-3 text-[13px] leading-relaxed text-text placeholder:text-text-3 focus:border-accent"
            />
          </div>
        </ObsidianModal>
      )}
    </>
  );
}
