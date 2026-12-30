import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Bell, Menu, Search, ShieldCheck } from "lucide-react";
import { useBrokerStatus, useDashboard, useGlobalStatus, useLiveReadiness } from "@/lib/hooks";
import { MARKET_LIST, useMarketScope } from "@/lib/market";
import { routeByPath } from "@/lib/nav";
import { countPassedReadinessChecks } from "@/lib/readinessStatus";
import { cn } from "@/lib/utils";
import { NotificationPopover } from "./NotificationPopover";
import { VoltPopoverMenu } from "./VoltPopoverMenu";

export function GlobalStatusBar({
  onOpenPalette,
  onOpenIgnition,
  onOpenMobileNav,
}: {
  onOpenPalette: () => void;
  onOpenIgnition: () => void;
  onOpenMobileNav?: () => void;
}) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const currentRoute = routeByPath(pathname);
  const { data: status } = useGlobalStatus();
  const { data: readiness } = useLiveReadiness();
  const { data: dashboard } = useDashboard();
  const { data: brokerStatus } = useBrokerStatus();
  const { market, setMarket } = useMarketScope();
  const [showNotifications, setShowNotifications] = useState(false);

  const exchangeOk = status?.exchange_state?.toLowerCase() === "ok";
  const riskNormal = status?.risk_state?.toLowerCase() === "normal";
  const directBroker = (brokerStatus?.brokers ?? []).find((b) => b.configured && b.is_active);
  const allHealthy = (exchangeOk || Boolean(directBroker)) && riskNormal;

  const { passed: passedCount, total: totalCount } = countPassedReadinessChecks(readiness?.checks);
  const liveReady = Boolean(readiness?.can_start_live_small);
  const unreadAlerts = dashboard?.alerts?.length ?? 0;

  return (
    <header className="quant-topbar sticky top-0 z-30 flex h-[52px] shrink-0 items-center justify-between gap-3 px-4 lg:px-6">
      {/* Left: Mobile Nav Trigger + Bold Archivo Page Title + VOLT Stat Pill */}
      <div className="flex min-w-0 items-center gap-3">
        {onOpenMobileNav && (
          <button
            type="button"
            onClick={onOpenMobileNav}
            aria-label="打开导航菜单"
            className="inline-flex size-8 items-center justify-center rounded-[8px] border border-border bg-card text-text-2 hover:border-border-hover hover:text-text lg:hidden"
          >
            <Menu className="size-4" />
          </button>
        )}

        <h1 className="truncate font-display text-[16px] font-extrabold tracking-tight text-text">
          {currentRoute.label}
        </h1>

        <button
          type="button"
          onClick={() => navigate(allHealthy ? "/trade?tab=execution" : "/settings?tab=connections")}
          title={`行情/交易通道: ${directBroker ? `${directBroker.provider_name.toUpperCase()} 直连在线` : exchangeOk ? "正常" : "待接入"} / 风控状态: ${riskNormal ? "正常" : status?.risk_state ?? "待检"}（点击直达）`}
          className="hidden items-center gap-2 rounded-[8px] border border-border bg-card px-2.5 py-1 font-mono text-[11px] font-semibold text-text-2 transition hover:border-border-hover hover:text-text sm:inline-flex"
        >
          <span className={allHealthy ? "volt-led-bull" : "volt-led"} />
          <span>
            {directBroker
              ? `${directBroker.provider_name.toUpperCase()} 直连就绪`
              : allHealthy
              ? "行情与风控正常"
              : "模拟 / 待机"}
          </span>
        </button>
      </div>

      {/* Right: VOLT Sharp Market Switcher + Utilities */}
      <div className="flex shrink-0 items-center gap-2">
        <div className="sm:hidden">
          <VoltPopoverMenu
            ariaLabel="切换市场"
            value={market}
            options={MARKET_LIST.map((m) => ({
              value: m.id,
              label: m.shortLabel,
              description: m.description,
            }))}
            onChange={(v) => setMarket(v as typeof market)}
            align="right"
            preferAbove={false}
            className="h-8 bg-card px-2.5 text-[11.5px] text-text"
          />
        </div>

        <div
          className="hidden items-center gap-0.5 rounded-[8px] border border-border bg-card p-0.5 sm:inline-flex"
          role="group"
          aria-label="全球市场域切换"
        >
          {MARKET_LIST.map((m) => {
            const active = market === m.id;
            return (
              <button
                key={m.id}
                type="button"
                onClick={() => setMarket(m.id)}
                title={m.description}
                className={cn(
                  "rounded-[6px] px-2.5 py-1 font-display text-[11.5px] transition-all duration-150",
                  active
                    ? "bg-nav-sel font-bold text-on-nav-sel"
                    : "font-semibold text-text-2 hover:bg-surface hover:text-text"
                )}
              >
                {m.shortLabel}
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={onOpenIgnition}
          className={cn(
            "tnum hidden items-center gap-1.5 rounded-[8px] border px-2.5 py-1 font-mono text-[11px] font-semibold transition-colors md:inline-flex lg:hidden",
            liveReady
              ? "border-bull/40 bg-bull-soft text-bull"
              : "border-border bg-card text-text-2 hover:border-border-hover hover:text-text"
          )}
        >
          <ShieldCheck className="size-3.5" />
          <span>{liveReady ? "LIVE" : "PAPER"}</span>
          <span className="opacity-85">
            {passedCount}/{totalCount}
          </span>
        </button>

        <button
          type="button"
          onClick={onOpenPalette}
          aria-label="打开命令搜索"
          className="inline-flex size-8 items-center justify-center rounded-[8px] border border-border bg-card text-text-2 hover:border-border-hover hover:text-text lg:hidden"
        >
          <Search className="size-3.5" />
        </button>

        <div className="relative">
          <button
            type="button"
            onClick={() => setShowNotifications((v) => !v)}
            aria-label="消息通知"
            className="relative inline-flex size-8 items-center justify-center rounded-[8px] border border-border bg-card text-text-2 hover:border-border-hover hover:text-text"
          >
            <Bell className="size-3.5" />
            {unreadAlerts > 0 && (
              <span className="absolute right-1.5 top-1.5 size-1.5 rounded-full bg-bear shadow-[0_0_8px_var(--bear)]" />
            )}
          </button>
          {showNotifications && (
            <NotificationPopover onClose={() => setShowNotifications(false)} />
          )}
        </div>
      </div>
    </header>
  );
}
