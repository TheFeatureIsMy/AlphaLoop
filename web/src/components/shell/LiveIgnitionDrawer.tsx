import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, CheckCircle2, ShieldAlert, ShieldCheck } from "lucide-react";
import { ObsidianDrawer } from "@/components/shell/ObsidianDrawer";
import { VoltButton, voltButtonClass } from "@/components/shell/VoltButton";
import {
  useDisableAuto,
  useExecutionCenter,
  useLiveReadiness,
} from "@/lib/hooks";
import { ApiError } from "@/lib/api";
import { useMarketScope } from "@/lib/market";
import { formatStatusCn } from "@/lib/format";
import { countPassedReadinessChecks, isReadinessCheckPassed, readableCheckValue } from "@/lib/readinessStatus";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

const CHECK_REDIRECTS: Record<string, string> = {
  mode: "/trade?tab=readiness",
  strategy: "/factory",
  capital: "/trade?tab=readiness",
  risk_config: "/trade?tab=risk",
  exchange: "/settings?tab=connections",
  data_source: "/settings?tab=connections",
  validation: "/factory",
  backtest: "/factory?tab=backtest",
  dryrun: "/factory?view=runs",
  notification: "/settings?tab=connections",
  emergency_stop: "/trade?tab=breakers",
};

function reasonText(r: unknown): string {
  if (typeof r === "string") return r;
  const o = (r ?? {}) as Record<string, unknown>;
  return String(o.message ?? o.reason ?? o.detail ?? o.key ?? "");
}

export function LiveIgnitionDrawer({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const { notify } = useToast();
  const { meta } = useMarketScope();
  const { data: readiness } = useLiveReadiness();
  const { data: exec, error: execError } = useExecutionCenter();
  const disableAuto = useDisableAuto();
  const [confirmDisableAuto, setConfirmDisableAuto] = useState(false);

  const checks = readiness?.checks ?? [];
  const { passed, total, pct: scorePct, known } = countPassedReadinessChecks(checks);
  const canLive = Boolean(readiness?.can_start_live_small);
  const running = exec?.total_running ?? 0;
  // A failed read must not print "0 个运行中", and a refused read (403) is not proof that nothing
  // runs: this tenant's dry-runs start and stop through tenant-scoped endpoints, so an unread count
  // must never hide the stop control.
  const unprovisioned = execError instanceof ApiError && execError.status === 403;
  const runningUnknown = execError != null;
  const runningLabel =
    execError == null
      ? `${running} 个运行中`
      : unprovisioned
        ? "未开通执行容器 · 运行数未确认"
        : "运行数未确认";
  const canStopAuto = running > 0 || runningUnknown;

  return (
    <ObsidianDrawer
      open={open}
      onClose={onClose}
      eyebrow="实盘准入与运行门禁"
      title={`账户实盘准入状态 · ${known ? `${passed}/${total}` : "未确认"}`}
      subtitle="实时门禁核验与运行保护；真实小资金实盘授权需在「交易中心 → 准入与对账」完成口令确认"
    >
      <div className="space-y-4">
        <div className="rounded-2xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-semibold text-text">门禁通过进度</span>
            <span
              className={cn(
                "rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold",
                canLive ? "bg-bull-soft text-bull" : "bg-accent-soft text-accent-text"
              )}
            >
              {!known ? "准入状态未确认" : canLive ? "已满足小仓实盘条件" : "模拟沙盒阶段"} · {runningLabel}
            </span>
          </div>
          <div className="mt-2.5 flex items-baseline justify-between">
            <span className="tnum font-display text-[26px] font-bold text-text">
              {known ? `${passed} / ${total}` : "— / —"}
            </span>
            <span className="tnum font-mono text-[12px] text-text-2">{known ? `${scorePct}%` : "—"}</span>
          </div>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-surface-2">
            <div
              className={cn("h-full rounded-full transition-[width] duration-500", canLive ? "bg-bull" : "bg-accent")}
              style={{ width: `${known ? scorePct : 0}%` }}
            />
          </div>
          <p className="mt-3 text-[12.5px] leading-relaxed text-text-2">
            当前市场域：{meta.label}。所有小资金实盘点火与资金池绑定已统一收口至「交易中心 → 准入与对账」。
          </p>
          <div className="mt-3.5 flex flex-wrap items-center gap-2">
            <div className="flex-1">
              <Link
                to="/trade?tab=readiness"
                onClick={onClose}
                className={voltButtonClass({ size: "sm", variant: "primary", className: "w-full no-underline" })}
              >
                <ShieldCheck className="size-3.5" aria-hidden="true" />
                前往实盘准入与授权台
                <ArrowRight className="size-3.5" aria-hidden="true" />
              </Link>
            </div>
            {canStopAuto && !confirmDisableAuto && (
              <VoltButton
                size="sm"
                variant="danger"
                loading={disableAuto.isPending}
                onClick={() => setConfirmDisableAuto(true)}
              >
                停用自动交易
              </VoltButton>
            )}
          </div>
          {canStopAuto && confirmDisableAuto && (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bear/30 bg-bear-soft px-3 py-2 text-[12px]">
              <span className="font-medium text-bear">
                {runningUnknown
                  ? "运行数未确认，仍要暂停全部自动执行策略？"
                  : `确认暂停全部 ${running} 个运行中的自动执行策略？`}
              </span>
              <div className="flex items-center gap-1.5">
                <VoltButton size="sm" variant="ghost" onClick={() => setConfirmDisableAuto(false)}>
                  取消
                </VoltButton>
                <VoltButton
                  size="sm"
                  variant="danger"
                  loading={disableAuto.isPending}
                  onClick={() =>
                    disableAuto.mutate(
                      { reason: "ignition_drawer_stop" },
                      {
                        onSuccess: () => {
                          setConfirmDisableAuto(false);
                          notify("已关闭自动执行", "运行中模拟/策略已暂停", "amber");
                        },
                        onError: (err) => {
                          notify(
                            "停用自动交易失败",
                            err instanceof Error ? err.message : "请重试或使用紧急熔断",
                            "bear"
                          );
                        },
                      }
                    )
                  }
                >
                  确认停用
                </VoltButton>
              </div>
            </div>
          )}
        </div>

        <div className="space-y-2">
          {Array.isArray(readiness?.blocking_reasons) && readiness.blocking_reasons.length > 0 && (
            <div className="rounded-xl border border-danger/30 bg-danger-soft/70 px-3.5 py-2.5 text-[12px] text-danger">
              <div className="font-semibold">当前阻断原因 ({readiness.blocking_reasons.length})</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11.5px] text-text">
                {readiness.blocking_reasons.map((r, i) => {
                  const text = reasonText(r);
                  return text ? <li key={i}>{text}</li> : null;
                })}
              </ul>
            </div>
          )}
          {Array.isArray(readiness?.warnings) && readiness.warnings.length > 0 && (
            <div className="rounded-xl border border-warn/30 bg-warn/10 px-3.5 py-2.5 text-[12px] text-warn">
              <div className="font-semibold">风险提示 ({readiness.warnings.length})</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11.5px] text-text">
                {readiness.warnings.map((r, i) => {
                  const text = reasonText(r);
                  return text ? <li key={i}>{text}</li> : null;
                })}
              </ul>
            </div>
          )}
          <div className="text-[12px] font-semibold text-text-2">
            {known ? `${total} 项硬门禁实时状态` : "硬门禁状态未返回"}
          </div>
          {checks.map((c) => {
            const ok = isReadinessCheckPassed(c.status);
            const linkTo = CHECK_REDIRECTS[c.key] ?? "/trade?tab=readiness";
            return (
              <div
                key={c.key}
                className={cn(
                  "flex items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-[12.5px]",
                  ok ? "border-border bg-card" : "border-danger/25 bg-danger-soft/60"
                )}
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  {ok ? (
                    <CheckCircle2 className="size-4 shrink-0 text-ok" />
                  ) : (
                    <ShieldAlert className="size-4 shrink-0 text-danger" />
                  )}
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-text">{c.label || c.key}</div>
                    {c.detail && <div className="truncate text-[11.5px] text-text-2">{c.detail}</div>}
                  </div>
                </div>
                {ok ? (
                  <span className="tnum shrink-0 font-mono text-[11.5px] font-semibold text-ok">
                    {readableCheckValue(c.value) || formatStatusCn(c.status)}
                  </span>
                ) : (
                  <Link
                    to={linkTo}
                    onClick={onClose}
                    className="inline-flex shrink-0 items-center gap-1 text-[12px] font-semibold text-accent-text hover:underline"
                  >
                    去处理 <ArrowRight className="size-3" />
                  </Link>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </ObsidianDrawer>
  );
}
