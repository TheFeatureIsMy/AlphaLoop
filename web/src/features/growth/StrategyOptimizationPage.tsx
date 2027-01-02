import { useState } from "react";
import { ArrowRight, CheckCircle2, FlaskConical, Play, ShieldCheck, Upload, Wand2, XCircle } from "lucide-react";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { FadeIn } from "@/components/effects/FadeIn";
import {
  useAdvanceCandidate,
  useApproveUpgradeRequest,
  useBacktestShadowStrategy,
  useConfirmCandidate,
  useRejectUpgradeRequest,
  useRequestShadowUpgrade,
  useShadowComparison,
  useShadowStrategies,
  useStrategyCandidates,
  useUpgradeRequests,
  useValidateShadowStrategy,
} from "@/lib/hooks";
import type { ShadowBacktestMetrics, ShadowStrategyDraft } from "@/lib/types";
import { formatAmount, formatSignedNumber, formatStatusCn } from "@/lib/format";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

function statusClass(s: string): string {
  const k = s.toLowerCase();
  if (k === "confirmed" || k === "applied" || k === "approved") return "bg-bull-soft text-bull";
  if (k === "pending" || k === "draft") return "bg-warn/12 text-warn";
  if (k === "rejected" || k === "failed") return "bg-bear-soft text-bear";
  return "bg-surface text-text-2";
}

type MetricField = "win_rate" | "max_drawdown" | "sharpe_ratio" | "total_return";

/**
 * A backtest row only carries real metrics once it completed; `pending`, `running`
 * and `failed` rows report coerced zeros. Ratios additionally need at least one
 * trade. Returns null (rendered as `—`) instead of a fabricated 0.
 */
function sideValue(
  side: ShadowBacktestMetrics | null | undefined,
  field: MetricField,
  { needsTrades = false, transform }: { needsTrades?: boolean; transform?: (v: number) => number } = {},
): number | null {
  if (side == null || side.status !== "completed") return null;
  if (needsTrades && !(side.total_trades > 0)) return null;
  if (field === "win_rate" && side.win_rate_unit_ambiguous === true) return null;
  const raw = side[field];
  if (typeof raw !== "number" || !Number.isFinite(raw)) return null;
  return transform ? transform(raw) : raw;
}

function ComparisonTile({
  label,
  base,
  shadow,
  decimals,
  suffix,
  deltaSuffix,
  unknownHint,
}: {
  label: string;
  base: number | null;
  shadow: number | null;
  decimals: number;
  suffix: string;
  deltaSuffix: string;
  unknownHint: string;
}) {
  const delta = base != null && shadow != null ? shadow - base : null;
  const tone = delta == null || delta === 0 ? "text-text-3" : delta > 0 ? "text-bull" : "text-bear";
  const cell = (v: number | null) => (v == null ? "—" : `${formatAmount(v, "", decimals)}${suffix}`);
  return (
    <div>
      <div className="text-text-3">{label}</div>
      <div className="mt-0.5 text-text" title={delta == null ? unknownHint : undefined}>
        {cell(base)} → {cell(shadow)}
        {delta != null && (
          <span className={cn("ml-1", tone)}>
            ({formatSignedNumber(delta, decimals)}
            {deltaSuffix})
          </span>
        )}
      </div>
    </div>
  );
}

const NOT_COMPLETED_HINT = "该侧回测尚未完成或未找到可对比的结果，指标未知";
const NO_TRADES_HINT = "该侧回测没有已平仓交易，比率类指标无定义";
/** A stored win rate in (0, 1] that the run's own trades cannot resolve to percent or fraction. */
const WIN_RATE_UNIT_UNKNOWN_HINT =
  "该侧回测记录的胜率单位无法判定（历史记录可能按 0–1 的比例存储），因此不展示数值";

function ShadowDraftCard({
  s,
  onMsg,
}: {
  s: ShadowStrategyDraft;
  onMsg: (text: string) => void;
}) {
  const { notify } = useToast();
  const validateShadow = useValidateShadowStrategy();
  const backtestShadow = useBacktestShadowStrategy();
  const requestUpgrade = useRequestShadowUpgrade();
  const approveUpgrade = useApproveUpgradeRequest();
  const rejectUpgrade = useRejectUpgradeRequest();
  const [confirmApprove, setConfirmApprove] = useState(false);
  const { data: comp } = useShadowComparison(s.id, Boolean(s.backtest_id));
  const { data: reqs } = useUpgradeRequests(s.target_strategy_id);
  const pendingReq = (reqs ?? []).find(
    (r) => r.shadow_strategy_draft_id === s.id && r.approval_status === "pending"
  );
  const patchList = Array.isArray(s.dsl_patch) ? (s.dsl_patch as Array<Record<string, unknown>>) : [];

  return (
    <VoltCard className="space-y-3 p-5">
      <div className="flex flex-wrap items-center gap-2.5">
        <span
          className={cn(
            "size-2.5 rounded-full",
            s.validation_state?.valid === false ? "bg-bear" : s.status === "approved" ? "bg-bull" : "bg-accent"
          )}
        />
        <span className="font-semibold text-text">{s.title}</span>
        <span className={cn("rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold", statusClass(s.status))}>
          {formatStatusCn(s.status)}
        </span>
        {s.validation_state?.valid != null && (
          <span
            className={cn(
              "rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold",
              s.validation_state.valid ? "bg-bull-soft text-bull" : "bg-bear-soft text-bear"
            )}
          >
            {s.validation_state.valid ? "Patch 已校验" : `错误 ${s.validation_state.error_count ?? 0}`}
          </span>
        )}
      </div>

      {s.summary && <p className="text-[12.5px] text-text-2">{s.summary}</p>}

      {patchList.length > 0 && (
        <div className="rounded-xl border border-border bg-surface px-3.5 py-2.5 font-mono text-[11px] text-text-2">
          {patchList.slice(0, 4).map((op, idx) => (
            <div key={idx}>
              [{String(op.op ?? "replace")}] {String(op.path ?? "")} → {JSON.stringify(op.value)}
            </div>
          ))}
        </div>
      )}

      {comp && (
        <div className="grid grid-cols-2 gap-2.5 rounded-xl border border-border bg-surface p-3.5 font-mono text-[11px] sm:grid-cols-4">
          <ComparisonTile
            label="胜率 (原 → 影)"
            base={sideValue(comp.baseline, "win_rate", { needsTrades: true })}
            shadow={sideValue(comp.shadow, "win_rate", { needsTrades: true })}
            decimals={1}
            suffix="%"
            deltaSuffix="pp"
            unknownHint={
              comp.baseline?.win_rate_unit_ambiguous === true ||
              comp.shadow?.win_rate_unit_ambiguous === true
                ? WIN_RATE_UNIT_UNKNOWN_HINT
                : NO_TRADES_HINT
            }
          />
          <ComparisonTile
            label="最大回撤"
            base={sideValue(comp.baseline, "max_drawdown", { transform: (v) => -v })}
            shadow={sideValue(comp.shadow, "max_drawdown", { transform: (v) => -v })}
            decimals={1}
            suffix="%"
            deltaSuffix="pp"
            unknownHint={NOT_COMPLETED_HINT}
          />
          <ComparisonTile
            label="夏普比率"
            base={sideValue(comp.baseline, "sharpe_ratio", { needsTrades: true })}
            shadow={sideValue(comp.shadow, "sharpe_ratio", { needsTrades: true })}
            decimals={2}
            suffix=""
            deltaSuffix=""
            unknownHint={NO_TRADES_HINT}
          />
          <ComparisonTile
            label="累计收益"
            base={sideValue(comp.baseline, "total_return")}
            shadow={sideValue(comp.shadow, "total_return")}
            decimals={1}
            suffix="%"
            deltaSuffix="pp"
            unknownHint={NOT_COMPLETED_HINT}
          />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
        <VoltButton
          size="sm"
          variant="secondary"
          icon={<ShieldCheck />}
          disabled={validateShadow.isPending}
          onClick={() => {
            onMsg("");
            validateShadow.mutate(s.id, {
              onSuccess: (r) => {
                const msg = `影子草案校验完成：${r.valid ? "合法" : "存在错误"}`;
                onMsg(msg);
                notify("Patch 校验完成", msg, r.valid ? "bull" : "bear");
              },
              onError: (e) => {
                const err = e instanceof Error ? e.message : "校验失败";
                onMsg(err);
                notify("校验失败", err, "bear");
              },
            });
          }}
        >
          校验 Patch
        </VoltButton>
        <VoltButton
          size="sm"
          variant="secondary"
          disabled={backtestShadow.isPending}
          onClick={() => {
            onMsg("");
            backtestShadow.mutate(s.id, {
              onSuccess: (r) => {
                const msg = `已入队对比回测命令 #${r.backtest_command_id.slice(0, 8)} (${r.command_status})`;
                onMsg(msg);
                notify("对比回测已提交", msg, "bull");
              },
              onError: (e) => {
                const err = e instanceof Error ? e.message : "入队回测失败";
                onMsg(err);
                notify("入队失败", err, "bear");
              },
            });
          }}
        >
          <Play className="size-3.5" /> 发起对比回测
        </VoltButton>
        {(s.status === "validated" || s.status === "backtested" || s.status === "dryrun_passed") && !pendingReq && (
          <VoltButton
            size="sm"
            variant="primary"
            icon={<Upload />}
            disabled={requestUpgrade.isPending}
            onClick={() => {
              onMsg("");
              requestUpgrade.mutate(s.id, {
                onSuccess: (req) => {
                  const msg = `已提交版本升级请求 (${req.proposed_version_name ?? req.id.slice(0, 8)})`;
                  onMsg(msg);
                  notify("已发起版本升级", msg, "bull");
                },
                onError: (e) => {
                  const err = e instanceof Error ? e.message : "提交升级请求失败";
                  onMsg(err);
                  notify("升级请求失败", err, "bear");
                },
              });
            }}
          >
            提交版本升级
          </VoltButton>
        )}
        {pendingReq && (
          <div className="flex flex-wrap items-center gap-2">
            {confirmApprove ? (
              <>
                <VoltButton size="sm" variant="ghost" onClick={() => setConfirmApprove(false)}>
                  取消
                </VoltButton>
                <VoltButton
                  size="sm"
                  variant="primary"
                  disabled={approveUpgrade.isPending}
                  onClick={async () => {
                    try {
                      const v = await approveUpgrade.mutateAsync({
                        strategyId: s.target_strategy_id,
                        requestId: pendingReq.id,
                      });
                      setConfirmApprove(false);
                      const msg = `已批准升级，生成新策略版本 v${v.version_no}`;
                      onMsg(msg);
                      notify("策略已升级", msg, "bull");
                    } catch (e) {
                      const err = e instanceof Error ? e.message : "批准失败";
                      onMsg(err);
                      notify("批准失败", err, "bear");
                    }
                  }}
                >
                  <CheckCircle2 className="size-3.5" /> 确认批准生成新版本
                </VoltButton>
              </>
            ) : (
              <VoltButton size="sm" variant="primary" onClick={() => setConfirmApprove(true)}>
                <CheckCircle2 className="size-3.5" /> 批准升级版本
              </VoltButton>
            )}
            <VoltButton
              size="sm"
              variant="danger"
              disabled={rejectUpgrade.isPending}
              onClick={() =>
                rejectUpgrade.mutate(
                  { strategyId: s.target_strategy_id, requestId: pendingReq.id },
                  {
                    onSuccess: () => {
                      const msg = `已驳回升级请求 (${pendingReq.id.slice(0, 8)})`;
                      onMsg(msg);
                      notify("已驳回升级请求", msg, "amber");
                    },
                    onError: (e) => {
                      const err = e instanceof Error ? e.message : "驳回失败";
                      onMsg(err);
                      notify("驳回失败", err, "bear");
                    },
                  }
                )
              }
            >
              <XCircle className="size-3.5" /> 驳回
            </VoltButton>
          </div>
        )}
      </div>
    </VoltCard>
  );
}

export default function StrategyOptimizationPage() {
  const { notify } = useToast();
  const { data: candidates } = useStrategyCandidates();
  const { data: shadows } = useShadowStrategies();
  const advance = useAdvanceCandidate();
  const confirm = useConfirmCandidate();
  const [confirmCandId, setConfirmCandId] = useState<string | null>(null);
  const [msg, setMsg] = useState("");

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <FadeIn index={0}>
        <PageHeader
          eyebrow="STRATEGY OPTIMIZATION"
          title="策略优化"
          subtitle="复盘引擎产出的优化候选 DSL 与影子补丁草案，人工确认后进入策略版本流"
        />
      </FadeIn>

      <FadeIn index={1}>
        {(candidates ?? []).length === 0 ? (
          <VoltCard className="flex flex-col items-center gap-3 py-16">
            <Wand2 className="size-8 text-accent-text" />
            <div className="text-[15px] font-semibold text-text">暂无优化候选</div>
            <div className="text-[13px] text-text-2">复盘报告产生改进建议后，候选 DSL 会出现在这里。</div>
          </VoltCard>
        ) : (
          <div className="space-y-3.5">
            {candidates!.map((c) => (
              <VoltCard key={c.id} className="p-5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className={cn("size-2.5 rounded-full", c.dsl_valid ? "bg-bull" : "bg-bear")} />
                  <span className="font-mono text-[13px] font-semibold text-text">
                    #{c.candidate_dsl_hash.slice(0, 10) || c.id.slice(0, 8)}
                  </span>
                  <span
                    className={cn(
                      "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                      c.dsl_valid ? "bg-bull-soft text-bull" : "bg-bear-soft text-bear"
                    )}
                  >
                    {c.dsl_valid ? "DSL 有效" : "DSL 无效"}
                  </span>
                  <span className={cn("rounded-full px-2.5 py-0.5 text-[11px] font-semibold", statusClass(c.status))}>
                    {formatStatusCn(c.status)}
                  </span>
                  <span className="ml-auto font-mono text-[11px] text-text-3">
                    {c.created_at ? new Date(c.created_at).toLocaleString("zh-CN", { hour12: false }) : "—"}
                  </span>
                </div>
                {c.rationale && <p className="mt-3 text-[13px] leading-relaxed text-text-2">{c.rationale}</p>}
                <div className="mt-3.5 flex flex-wrap items-center gap-2.5 border-t border-border/60 pt-3.5">
                  {c.dsl_valid && c.status !== "confirmed" && c.status !== "applied" && (
                    <>
                      <VoltButton
                        size="sm"
                        variant="secondary"
                        disabled={advance.isPending}
                        onClick={() => {
                          setMsg("");
                          advance.mutate(c.id, {
                            onSuccess: (res) => {
                              const r = (res ?? {}) as Record<string, unknown>;
                              if (r.state === "blocked") {
                                const reason = String(
                                  r.message ?? (Array.isArray(r.reason_codes) ? r.reason_codes.join(", ") : "校验未通过")
                                );
                                setMsg(`推进被阻断：${reason}`);
                                notify("推进被阻断", reason, "bear");
                              } else {
                                setMsg(`候选 #${c.id.slice(0, 8)} 已推进到下一阶段`);
                                notify("候选已推进", `#${c.id.slice(0, 8)}`, "bull");
                              }
                            },
                            onError: (e) => {
                              const m = e instanceof Error ? e.message : "推进失败";
                              setMsg(m);
                              notify("推进失败", m, "bear");
                            },
                          });
                        }}
                      >
                        <ArrowRight className="size-3.5" /> 推进阶段
                      </VoltButton>
                      {confirmCandId === c.id ? (
                        <>
                          <VoltButton size="sm" variant="ghost" onClick={() => setConfirmCandId(null)}>
                            取消
                          </VoltButton>
                          <VoltButton
                            size="sm"
                            variant="primary"
                            disabled={confirm.isPending}
                            onClick={async () => {
                              try {
                                await confirm.mutateAsync(c.id);
                                setConfirmCandId(null);
                                setMsg(`候选 #${c.id.slice(0, 8)} 已确认为策略版本`);
                                notify("候选已确认", "已进入策略版本流水线", "bull");
                              } catch (e) {
                                const m = e instanceof Error ? e.message : "确认失败";
                                setMsg(m);
                                notify("确认失败", m, "bear");
                              }
                            }}
                          >
                            <CheckCircle2 className="size-3.5" /> 确认写入策略版本
                          </VoltButton>
                        </>
                      ) : (
                        <VoltButton size="sm" variant="primary" onClick={() => setConfirmCandId(c.id)}>
                          确认为策略版本
                        </VoltButton>
                      )}
                    </>
                  )}
                  {(c.status === "confirmed" || c.status === "applied") && (
                    <span className="text-[12px] font-medium text-bull">已确认为策略版本</span>
                  )}
                </div>
              </VoltCard>
            ))}
            {msg && (
              <div className="rounded-xl bg-accent-soft px-3.5 py-2 text-[12px] font-medium text-accent-text">
                {msg}
              </div>
            )}
          </div>
        )}
      </FadeIn>

      {(shadows ?? []).length > 0 && (
        <FadeIn index={2}>
          <div className="space-y-3">
            <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
              <FlaskConical className="size-3.5 text-accent-text" />
              影子策略补丁草案 ({shadows!.length})
            </div>
            {shadows!.map((s) => (
              <ShadowDraftCard key={s.id} s={s} onMsg={setMsg} />
            ))}
          </div>
        </FadeIn>
      )}
      {msg && (candidates ?? []).length === 0 && (
        <div className="rounded-xl bg-accent-soft px-3.5 py-2 text-[12px] font-medium text-accent-text">{msg}</div>
      )}
    </div>
  );
}
