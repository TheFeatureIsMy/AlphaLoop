import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { BellRing, Brain, Cpu, Crosshair, ShieldAlert } from "lucide-react";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import {
  ACCOUNT_MODES,
  activeSymbolMarketLabel,
  useActiveContext,
  type AccountModeId,
} from "@/lib/activeContext";
import { cn } from "@/lib/utils";

/**
 * Persistent Global Active Context Strip — unifies all 6 AlphaLoop workbenches
 * around one active target symbol and one unambiguous Account Mode (Paper / Demo / Live).
 */
export function ActiveContextBar() {
  const navigate = useNavigate();
  const { activeSymbol, setActiveSymbol, recentSymbols, accountMode, setAccountMode } = useActiveContext();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(activeSymbol);

  const commitDraft = () => {
    const clean = draft.trim().toUpperCase();
    if (clean) setActiveSymbol(clean);
    setEditing(false);
  };

  return (
    <div className="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-border/80 bg-surface/65 px-3 text-[11.5px] lg:px-5">
      {/* Left: Active Symbol Context & Quick Cross-Workbench Jump */}
      <div className="flex min-w-0 items-center gap-2 overflow-x-auto">
        <span className="hidden items-center gap-1 font-mono text-[10.5px] uppercase tracking-wider text-text-3 sm:inline-flex">
          <Crosshair className="size-3 text-accent-text" />
          联动标的
        </span>

        {editing ? (
          <input
            autoFocus
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commitDraft}
            onKeyDown={(e) => {
              if (e.key === "Enter") commitDraft();
              if (e.key === "Escape") setEditing(false);
            }}
            placeholder="BTC/USDT / NVDA / 600519.SH"
            className="h-6 w-36 rounded-md border border-accent bg-card px-2 font-mono text-[11.5px] font-semibold uppercase text-text outline-none"
          />
        ) : (
          <button
            type="button"
            onClick={() => {
              setDraft(activeSymbol);
              setEditing(true);
            }}
            title="点击切换全局联动标的（跨投研 / 策略 / 下单 / 告警自动同步）"
            className="inline-flex h-6 shrink-0 items-center gap-1.5 rounded-md border border-border bg-card px-2 font-mono text-[11.5px] font-bold text-text transition hover:border-accent/60"
          >
            <SymbolIcon symbol={activeSymbol} size={14} />
            <span>{activeSymbol}</span>
            <span className="rounded bg-surface px-1 text-[10px] font-medium text-text-3">
              {activeSymbolMarketLabel(activeSymbol)}
            </span>
          </button>
        )}

        {/* Recent quick-switch pills */}
        <div className="hidden items-center gap-1 xl:flex">
          {recentSymbols
            .filter((s) => s !== activeSymbol)
            .slice(0, 4)
            .map((sym) => (
              <button
                key={sym}
                type="button"
                onClick={() => setActiveSymbol(sym)}
                className="rounded px-1.5 py-0.5 font-mono text-[10.5px] text-text-3 transition hover:bg-card hover:text-text"
              >
                {sym}
              </button>
            ))}
        </div>

        <span className="h-3.5 w-px shrink-0 bg-border" aria-hidden="true" />

        {/* One-Click Unified Handoff Actions */}
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={() => navigate(`/research?tab=ai&symbol=${encodeURIComponent(activeSymbol)}`)}
            className="inline-flex h-6 items-center gap-1 rounded-md px-2 font-medium text-text-2 transition hover:bg-card hover:text-accent-text"
          >
            <Brain className="size-3" />
            <span>AI 研报</span>
          </button>
          <button
            type="button"
            onClick={() => navigate(`/factory?symbol=${encodeURIComponent(activeSymbol)}`)}
            className="inline-flex h-6 items-center gap-1 rounded-md px-2 font-medium text-text-2 transition hover:bg-card hover:text-accent-text"
          >
            <Cpu className="size-3" />
            <span>策略回测</span>
          </button>
          <button
            type="button"
            onClick={() => navigate(`/trade?tab=execution&symbol=${encodeURIComponent(activeSymbol)}`)}
            className="inline-flex h-6 items-center gap-1 rounded-md px-2 font-medium text-text-2 transition hover:bg-card hover:text-accent-text"
          >
            <ShieldAlert className="size-3" />
            <span>风控下单</span>
          </button>
          <button
            type="button"
            onClick={() => navigate(`/journal?tab=alerts&symbol=${encodeURIComponent(activeSymbol)}`)}
            className="hidden h-6 items-center gap-1 rounded-md px-2 font-medium text-text-2 transition hover:bg-card hover:text-accent-text md:inline-flex"
          >
            <BellRing className="size-3" />
            <span>设告警</span>
          </button>
        </div>
      </div>

      {/* Right: Unambiguous Account Mode Switcher (Paper vs Broker Demo vs Live) */}
      <div
        className="flex shrink-0 items-center gap-0.5 rounded-md border border-border bg-card p-0.5"
        role="group"
        aria-label="全局账户模式"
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
                "rounded px-2 py-0.5 font-mono text-[10.5px] font-semibold transition",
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
    </div>
  );
}
