import { useState } from "react";
import {
  Activity,
  BookOpenCheck,
  Menu,
  Power,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { VoltButton } from "@/components/shell/VoltButton";
import { useDisableAuto, useEmergencyResume } from "@/lib/hooks";
import { globalRiskState } from "@/lib/guardState";
import { MARKET_LIST, useMarketScope } from "@/lib/market";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

export type TradeTabId = "execution" | "review" | "risk" | "ops";

export interface TradeTopBarProps {
  activeTab: TradeTabId;
  onChangeTab: (next: TradeTabId) => void;
  openPositionsCount: number;
  /** True when the live feed failed, so the count covers paper positions only. */
  openPositionsPartial?: boolean;
  riskAlertCount: number;
  readinessPassed: number;
  readinessTotal: number;
  emergencyLocked: boolean | null;
  firewallState: string | null;
}

function firewallLabel(
  state: string | null,
  emergencyLocked: boolean | null,
): { text: string; tone: "bull" | "warn" | "bear" | "muted" } {
  if (emergencyLocked === true) return { text: "紧急锁定", tone: "bear" };
  // An unread firewall state is not a clear guard, and an unknown state is not a block.
  if (emergencyLocked == null || state == null) return { text: "防火墙待确认", tone: "muted" };
  const s = globalRiskState(state);
  if (s === "normal") return { text: "防火墙正常", tone: "bull" };
  if (s === "restricted") return { text: "已限流", tone: "warn" };
  // Entries are allowed but no guard could be evaluated — never "已拦截".
  if (s === "unknown") return { text: "防线未校验", tone: "muted" };
  return { text: "已拦截", tone: "bear" };
}

export function TradeTopBar({
  activeTab,
  onChangeTab,
  openPositionsCount,
  openPositionsPartial,
  riskAlertCount,
  readinessPassed,
  readinessTotal,
  emergencyLocked,
  firewallState,
}: TradeTopBarProps) {
  const { market, setMarket } = useMarketScope();
  const { notify } = useToast();
  const disableAuto = useDisableAuto();
  const emergencyResume = useEmergencyResume();
  const [confirmDisable, setConfirmDisable] = useState(false);

  const fw = firewallLabel(firewallState, emergencyLocked);

  return (
    <>
      {/* One line only when this bar is wide enough for all three clusters. The centred tabs need
          equal 1fr tracks, so a left cluster wider than its track paints underneath the tab strip and
          the market scope becomes unreachable. Below that width the tab strip takes its own row. */}
      <header className="quant-topbar @container sticky top-0 z-30 flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 px-4 lg:px-6 @min-[880px]:grid @min-[880px]:h-[52px] @min-[880px]:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
        {/* Left: Mobile Nav + Title + Market Scope */}
        <div className="flex shrink-0 items-center gap-2.5 justify-self-start">
          <button
            type="button"
            onClick={() => window.dispatchEvent(new CustomEvent("alphaloop:open-mobile-nav"))}
            aria-label="打开导航菜单"
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-text-2 hover:bg-surface hover:text-text lg:hidden"
          >
            <Menu className="size-4" />
          </button>

          <h1 className="shrink-0 whitespace-nowrap font-display text-[15.5px] font-extrabold tracking-tight text-text">
            交易中心
          </h1>

          <span className="hidden h-4 w-px shrink-0 bg-border @min-[1140px]:block" aria-hidden="true" />

          <select
            value={market}
            onChange={(e) => setMarket(e.target.value as typeof market)}
            aria-label="切换实盘市场范围"
            className="h-8 rounded-[8px] border border-border bg-card px-2.5 font-mono text-[11.5px] font-semibold text-text focus:border-accent @min-[1140px]:hidden"
          >
            {MARKET_LIST.map((m) => (
              <option key={m.id} value={m.id}>
                {m.shortLabel}
              </option>
            ))}
          </select>

          <div
            className="hidden shrink-0 items-center gap-0.5 rounded-[8px] border border-border bg-card p-0.5 @min-[1140px]:inline-flex"
            role="group"
            aria-label="切换实盘市场范围"
          >
            {MARKET_LIST.map((m) => {
              const active = market === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setMarket(m.id)}
                  title={m.description}
                  className={cn(
                    "whitespace-nowrap rounded-[6px] px-2 py-1 font-display text-[11.5px] transition-colors",
                    active
                      ? "volt-nav-active bg-nav-sel font-bold text-on-nav-sel"
                      : "font-semibold text-text-2 hover:bg-surface hover:text-text"
                  )}
                >
                  {m.shortLabel}
                </button>
              );
            })}
          </div>
        </div>

        {/* Center: Mathematically Pinned 4-Tab Pill Navigation */}
        <div className="order-3 flex w-full min-w-0 items-center overflow-x-auto justify-self-center @min-[880px]:order-none @min-[880px]:w-auto">
          <SpringPillTabs
            size="sm"
            value={activeTab}
            onChange={(id) => onChangeTab(id as TradeTabId)}
            items={[
              {
                id: "execution",
                label: "交易与持仓",
                badge:
                  openPositionsCount > 0
                    ? openPositionsPartial
                      ? `${openPositionsCount}+`
                      : openPositionsCount
                    : undefined,
                icon: Activity,
              },
              {
                id: "review",
                label: "绩效与复盘",
                icon: BookOpenCheck,
              },
              {
                id: "risk",
                label: "风控与告警",
                badge: riskAlertCount > 0 ? riskAlertCount : undefined,
                icon: Shield,
              },
              {
                id: "ops",
                label: "准入与对账",
                badge: readinessTotal > 0 ? `${readinessPassed}/${readinessTotal}` : undefined,
                icon: ShieldCheck,
              },
            ]}
          />
        </div>

        {/* Right: Firewall Status Pill + Emergency Action */}
        <div className="hidden shrink-0 items-center justify-end gap-2 justify-self-end sm:flex">
          <span
            className={cn(
              "hidden items-center gap-1.5 rounded-[8px] border px-2.5 py-1 font-mono text-[11px] font-semibold xl:inline-flex",
              fw.tone === "bull"
                ? "border-bull/35 bg-bull-soft text-bull"
                : fw.tone === "warn"
                ? "border-warn/40 bg-warn/12 text-warn"
                : fw.tone === "muted"
                ? "border-border bg-surface text-text-3"
                : "border-bear/45 bg-bear-soft text-bear"
            )}
          >
            <span
              className={cn(
                "size-1.5 rounded-full",
                fw.tone === "bull"
                  ? "bg-bull"
                  : fw.tone === "warn"
                  ? "bg-warn"
                  : fw.tone === "muted"
                  ? "bg-text-3"
                  : "bg-bear"
              )}
            />
            {fw.text}
          </span>

          {emergencyLocked === true ? (
            <VoltButton
              size="sm"
              variant="primary"
              icon={<Unlock />}
              disabled={emergencyResume.isPending}
              onClick={() =>
                emergencyResume.mutate("trade_topbar_resume", {
                  onSuccess: () => notify("紧急锁定已恢复", "系统已退出紧急锁定状态", "bull"),
                  onError: (e) => notify("恢复失败", e instanceof Error ? e.message : "请重试", "bear"),
                })
              }
            >
              恢复紧急锁定
            </VoltButton>
          ) : (
            <VoltButton
              size="sm"
              variant="danger"
              icon={<Power />}
              disabled={disableAuto.isPending}
              onClick={() => setConfirmDisable(true)}
            >
              停用自动交易
            </VoltButton>
          )}
        </div>
      </header>

      {confirmDisable && (
        <ObsidianModal
          open
          onClose={() => setConfirmDisable(false)}
          tone="danger"
          maxWidth="max-w-[420px]"
          eyebrow="交易安全闸"
          title={
            <span className="flex items-center gap-2">
              <ShieldAlert className="size-5 text-bear" />
              确认停用自动交易？
            </span>
          }
          subtitle="将停止全部运行中的 Dry-run 进程并激活开仓防火墙。"
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setConfirmDisable(false)}>
                取消
              </VoltButton>
              <VoltButton
                variant="danger"
                disabled={disableAuto.isPending}
                onClick={() => {
                  setConfirmDisable(false);
                  disableAuto.mutate(
                    { reason: "manual_trade_topbar_stop" },
                    {
                      onSuccess: () => notify("自动交易已停用", "全部 Dry-run 已中止，开仓防火墙已激活", "amber"),
                      onError: (e) => notify("操作失败", e instanceof Error ? e.message : "请重试", "bear"),
                    }
                  );
                }}
              >
                确认停用
              </VoltButton>
            </>
          }
        >
          <p className="text-[13px] leading-relaxed text-text-2">
            停用后不会强平已有持仓，可随时在「风控驾驶舱」人工解除开仓封锁。
          </p>
        </ObsidianModal>
      )}
    </>
  );
}
