import { Link } from "react-router-dom";
import { BookOpen, Bot, Brain, Flame, FlaskConical, Menu, Radio, RefreshCw, Settings2, Sparkles } from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { VoltButton } from "@/components/shell/VoltButton";
import { MARKET_LIST, useMarketScope } from "@/lib/market";
import { cn } from "@/lib/utils";

export type ResearchTabId = "signals" | "ai" | "factors" | "rag" | "agents" | "sentiment";

export interface ResearchTopBarProps {
  activeTab: ResearchTabId;
  onChangeTab: (next: ResearchTabId) => void;
  /** null while the signal stats are loading or unreadable — an unmeasured count must not print. */
  totalPositions: number | null;
  openPositions: number | null;
  refreshingPaper: boolean;
  onRefreshPaper: () => void;
  discoveringSignals?: boolean;
  onAutoDiscoverSignals?: () => void;
  activeLlmLabel?: string | null;
  activeLlmHealthy?: boolean;
  activeLlmError?: string | null;
  mlTrained?: boolean;
  mlSampleCount?: number;
  mlMinSamples?: number;
}

export function ResearchTopBar({
  activeTab,
  onChangeTab,
  totalPositions,
  openPositions,
  refreshingPaper,
  onRefreshPaper,
  discoveringSignals = false,
  onAutoDiscoverSignals,
  activeLlmLabel,
  activeLlmHealthy = false,
  activeLlmError,
}: ResearchTopBarProps) {
  const { market, setMarket } = useMarketScope();

  return (
    <header className="quant-topbar @container sticky top-0 z-30 flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 px-4 lg:px-6 @min-[920px]:grid @min-[920px]:h-[52px] @min-[920px]:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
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
          深度投研
        </h1>

        <span className="hidden h-4 w-px shrink-0 bg-border @min-[1100px]:block" aria-hidden="true" />

        <select
          value={market}
          onChange={(e) => setMarket(e.target.value as typeof market)}
          aria-label="切换投研市场范围"
          className="h-8 rounded-[8px] border border-border bg-card px-2.5 font-mono text-[11.5px] font-semibold text-text focus:border-accent @min-[1100px]:hidden"
        >
          {MARKET_LIST.map((m) => (
            <option key={m.id} value={m.id}>
              {m.shortLabel}
            </option>
          ))}
        </select>

        <div
          className="hidden shrink-0 items-center gap-0.5 rounded-[8px] border border-border bg-card p-0.5 @min-[1100px]:inline-flex"
          role="group"
          aria-label="切换投研市场范围"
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

      {/* Center: Streamlined Pure Alpha Research Tabs (Agents/RAG moved to Settings -> AI Engine; Journal moved to /journal) */}
      <div className="order-3 flex w-full min-w-0 items-center overflow-x-auto justify-self-center @min-[920px]:order-none @min-[920px]:w-auto">
        <SpringPillTabs
          size="sm"
          value={activeTab}
          onChange={(id) => onChangeTab(id as ResearchTabId)}
          items={[
            { id: "ai", label: "AI 多智体研报", icon: Brain },
            { id: "factors", label: "Qlib 因子选股", icon: FlaskConical },
            { id: "sentiment", label: "情绪与催化", icon: Flame },
            {
              id: "signals",
              label: "信号池",
              badge: totalPositions != null && totalPositions > 0 ? totalPositions : undefined,
              icon: Radio,
            },
          ]}
        />
      </div>

      {/* Right: Contextual Status / Action */}
      <div className="hidden shrink-0 items-center justify-end gap-2 justify-self-end sm:flex">
        {activeTab === "signals" && (
          <>
            <span className="hidden items-center gap-1.5 rounded-[8px] border border-border bg-card px-2.5 py-1 font-mono text-[11px] text-text-2 2xl:inline-flex">
              <span className={cn("size-1.5 rounded-full", openPositions != null && openPositions > 0 ? "bg-bull shadow-[0_0_8px_var(--bull)]" : "bg-text-3")} />
              在跑模拟 {openPositions == null ? "—" : openPositions} 笔
            </span>
            {onAutoDiscoverSignals && (
              <VoltButton
                size="sm"
                variant="primary"
                loading={discoveringSignals}
                onClick={onAutoDiscoverSignals}
              >
                <Sparkles className="size-3.5" />
                <span>{discoveringSignals ? "扫描中…" : "一键扫描入池"}</span>
              </VoltButton>
            )}
            <VoltButton
              size="sm"
              variant="secondary"
              loading={refreshingPaper}
              onClick={onRefreshPaper}
            >
              <RefreshCw className="size-3.5" />
              <span>{refreshingPaper ? "刷新中…" : "盯盘刷新"}</span>
            </VoltButton>
          </>
        )}

        {(activeTab === "ai" || activeTab === "agents") && (
          <Link
            to="/settings?tab=connections&group=model"
            title={activeLlmError || undefined}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-[8px] border px-3 py-1 font-mono text-[11px] transition",
              activeLlmLabel && activeLlmHealthy
                ? "border-border bg-card text-text-2 hover:border-accent/55 hover:text-text"
                : activeLlmLabel
                ? "border-bear/45 bg-bear-soft text-bear hover:border-bear"
                : "border-warn/45 bg-warn/10 text-warn hover:border-warn"
            )}
          >
            <span
              className={cn(
                "size-1.5 rounded-full",
                activeLlmLabel && activeLlmHealthy ? "bg-bull" : activeLlmLabel ? "bg-bear" : "bg-warn"
              )}
            />
            <span>
              {activeLlmLabel && activeLlmHealthy
                ? `${activeLlmLabel} 已联机`
                : activeLlmLabel
                ? `${activeLlmLabel} 连接异常`
                : "配置大模型密钥"}
            </span>
            <Settings2 className="size-3 opacity-75" />
          </Link>
        )}

        {activeTab === "sentiment" && (
          <span className="inline-flex items-center gap-1.5 rounded-[8px] border border-border bg-card px-3 py-1 font-mono text-[11px] text-text-2">
            <span className="size-1.5 rounded-full bg-bull" />
            <span>7×24 实时情绪流</span>
          </span>
        )}
      </div>
    </header>
  );
}
