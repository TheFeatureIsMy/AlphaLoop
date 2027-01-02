import { useEffect, useLayoutEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowRight, Bell, CheckCircle2, ShieldAlert } from "lucide-react";
import { Link } from "react-router-dom";
import AnimatedContent from "@/components/AnimatedContent";
import { globalEventActionHref, globalEventReasonLabel } from "@/lib/guardState";
import { useGlobalStatus } from "@/lib/hooks";

const PANEL_WIDTH = 340;

/** 通知下拉面板（结合全局风控与引擎实时状态） */
export function NotificationPopover({
  onClose,
  anchor,
}: {
  onClose: () => void;
  /** Trigger element the panel should open under; falls back to the top-right corner. */
  anchor?: HTMLElement | null;
}) {
  const { data: status } = useGlobalStatus();
  const codes = status?.reason_codes ?? [];
  const needsRiskCentre = codes.some((c) => globalEventActionHref(c).startsWith("/trade"));
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    const measure = () => {
      const vw = window.innerWidth;
      const width = Math.min(PANEL_WIDTH, vw - 24);
      const rect = anchor?.getBoundingClientRect();
      const top = rect ? rect.bottom + 8 : 64;
      const preferred = rect ? rect.left : vw - width - 24;
      setPos({ top, left: Math.max(12, Math.min(preferred, vw - width - 12)) });
    };
    measure();
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [anchor]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const content = (
    <div className="fixed inset-0 z-40" onClick={onClose}>
      <div
        className="fixed w-[min(340px,calc(100vw-24px))]"
        style={pos ? { top: pos.top, left: pos.left } : { top: 64, right: 24 }}
        onClick={(e) => e.stopPropagation()}
      >
        <AnimatedContent trigger="mount" distance={6} duration={0.18} blur={0}>
          <div className="max-h-[calc(100vh-5rem)] overflow-y-auto rounded-2xl border border-border-hover bg-popover shadow-modal">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <span className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text">
                实时系统事件流
              </span>
              {codes.length > 0 ? (
                <ShieldAlert className="size-4 text-bear" />
              ) : (
                <CheckCircle2 className="size-4 text-bull" />
              )}
            </div>

            {codes.length > 0 ? (
              <div className="divide-y divide-border/60">
                {codes.map((c) => {
                  const label = globalEventReasonLabel(c);
                  return (
                    <Link
                      key={c}
                      to={globalEventActionHref(c)}
                      onClick={onClose}
                      className="flex items-start gap-2.5 px-4 py-3 text-xs transition hover:bg-surface"
                    >
                      <ShieldAlert className="mt-0.5 size-4 shrink-0 text-bear" />
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold text-text">{label}</div>
                        <div className="mt-0.5 font-mono text-[10.5px] text-text-3">
                          {label === c ? "来自全局遥测总线状态告警" : c}
                        </div>
                      </div>
                      <ArrowRight className="mt-0.5 size-3.5 shrink-0 text-text-3" />
                    </Link>
                  );
                })}
                <div className="px-4 py-2.5 text-right">
                  <Link
                    to={needsRiskCentre ? "/trade?tab=risk" : "/settings?tab=connections"}
                    onClick={onClose}
                    className="font-mono text-[11px] font-semibold text-accent-text hover:underline"
                  >
                    {needsRiskCentre ? "前往风控中心处理 →" : "前往连接设置处理 →"}
                  </Link>
                </div>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-2.5 py-9">
                <Bell className="size-6 text-text-3" />
                <div className="text-[13px] font-medium text-text-2">遥测链路平稳，暂无异常通知</div>
                <div className="px-8 text-center text-[11.5px] text-text-3">
                  风控拦截、对账漂移与熔断事件会实时推送到这里。
                </div>
              </div>
            )}
          </div>
        </AnimatedContent>
      </div>
    </div>
  );

  return typeof document !== "undefined" ? createPortal(content, document.body) : content;
}
