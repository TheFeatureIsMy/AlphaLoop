import { useEffect, useState } from "react";
import { Code2, Download, FlaskConical, Rocket, ShieldCheck } from "lucide-react";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useToast } from "@/lib/toast";
import { formatAmount, formatDrawdownPct, formatPct, formatSignedPct, signedTone } from "@/lib/format";
import {
  useBacktestRobustness,
  useCreateDeployment,
  useExportStrategyPython,
  type RobustnessResponse,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";

const SLICE_REASON: Record<string, string> = {
  no_candles_in_window: "该区间 K 线不足",
  backtest_failed: "回测失败",
  metrics_incomplete: "回测指标不完整",
  no_trades: "区间内无成交",
};

const WFE_REASON: Record<string, string> = {
  sharpe_unavailable: "夏普不可用",
  in_sample_sharpe_too_low: "样本内夏普 ≤ 0.2，比值无意义",
};

const DATA_SOURCE_LABEL: Record<string, string> = {
  live_exchange: "实时行情",
  cached_ohlcv: "本地缓存 K 线",
  offline_benchmark: "离线基准数据集",
  unavailable: "无可用数据",
};

function sameSymbolSet(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  const sa = [...a].sort();
  const sb = [...b].sort();
  return sa.every((v, i) => v === sb[i]);
}

function sliceReasonText(reason: string | null): string {
  return (reason && SLICE_REASON[reason]) || "未能测量";
}

function fixed(value: number | null, digits: number): string {
  return value == null ? "—" : formatAmount(value, "", digits);
}

function deriveDeployDefaultsFromDsl(
  dsl: Record<string, unknown> | null | undefined,
  initialCapital: number
) {
  const risk = (dsl?.risk as Record<string, unknown> | undefined) ?? {};
  const univ = (dsl?.universe as Record<string, unknown> | undefined) ?? {};
  const sizing = (dsl?.position_sizing as Record<string, unknown> | undefined) ?? {};

  const rawStop = Number(risk.stoploss);
  const slPct = Number.isFinite(rawStop) && rawStop !== 0 ? Math.round(Math.abs(rawStop) * 1000) / 10 : 3.0;

  const roiObj = (risk.minimal_roi as Record<string, unknown> | undefined) ?? {};
  const rawRoi = Number(roiObj["0"]);
  const tpPct = Number.isFinite(rawRoi) && rawRoi > 0 ? Math.round(rawRoi * 1000) / 10 : 6.0;

  const rawSlots = Number(risk.max_open_trades ?? univ.max_open_trades);
  const maxPos = Number.isFinite(rawSlots) && rawSlots >= 1 ? Math.min(20, Math.round(rawSlots)) : 3;

  const rawLev = Number(risk.leverage);
  const leverage = Number.isFinite(rawLev) && rawLev >= 1 ? Math.min(20, rawLev) : 1.0;

  const rawPosPct = Number(sizing.position_pct);
  const riskPct =
    Number.isFinite(rawPosPct) && rawPosPct > 0
      ? Math.max(0.25, Math.min(10.0, Math.round(rawPosPct * leverage * slPct * 100) / 100))
      : 1.0;

  const budget = Math.max(1000, initialCapital || 10000);
  const isApex = String(dsl?.engine_profile ?? "") === "apex_512_monster_4h";
  const isAdaptiveDna = String(dsl?.engine_profile ?? "") === "adaptive_dna_v3_1h";
  const isDynamic =
    isApex ||
    isAdaptiveDna ||
    String(univ.mode ?? "") === "dynamic_screener" ||
    String(univ.mode ?? "") === "scanner_replay";
  const topK = Number(univ.top_k) || 0;

  return { budget, riskPct, maxPos, slPct, tpPct, leverage, isDynamic, isApex, topK };
}

/**
 * AlphaLoop V3 Studio Institutional Toolkit:
 * 1. Anti-Overfitting Robustness Suite (In-Sample 70% vs Out-of-Sample 30% + 2D StopLoss×TakeProfit Heatmap)
 * 2. One-Click Deploy to Unified Multi-Asset LiveDSLRunner (Paper / OKX / Alpaca / Futu)
 * 3. One-Click Export Strategy DSL to Standalone Python Script
 */
export function V3RobustnessAndDeployPanel({
  strategyId,
  strategyVersionId,
  strategyName,
  dsl,
  symbols,
  timeframe,
  initialCapital,
  compact = false,
  existingDeploymentCount = 0,
}: {
  strategyId?: string;
  strategyVersionId?: string;
  strategyName: string;
  dsl: Record<string, unknown> | null | undefined;
  symbols: string[];
  timeframe: string;
  initialCapital: number;
  compact?: boolean;
  existingDeploymentCount?: number;
}) {
  const { notify } = useToast();
  const runRobust = useBacktestRobustness();
  const exportPy = useExportStrategyPython();
  const createDep = useCreateDeployment();

  const defaults = deriveDeployDefaultsFromDsl(dsl, initialCapital);
  const requestedSymbols = symbols.length > 0 ? symbols : ["BTC/USDT"];
  const [report, setReport] = useState<RobustnessResponse | null>(null);
  const [showDeploy, setShowDeploy] = useState(false);
  const [broker, setBroker] = useState("paper");
  const [engineDriver, setEngineDriver] = useState<"native_oms" | "nautilus_sidecar">("native_oms");
  const [budget, setBudget] = useState(String(defaults.budget));
  const [riskPct, setRiskPct] = useState(String(defaults.riskPct));
  const [maxPos, setMaxPos] = useState(String(defaults.maxPos));
  const [slPct, setSlPct] = useState(String(defaults.slPct));
  const [tpPct, setTpPct] = useState(String(defaults.tpPct));

  useEffect(() => {
    if (!showDeploy) return;
    const d = deriveDeployDefaultsFromDsl(dsl, initialCapital);
    setBudget(String(d.budget));
    setRiskPct(String(d.riskPct));
    setMaxPos(String(d.maxPos));
    setSlPct(String(d.slPct));
    setTpPct(String(d.tpPct));
  }, [showDeploy, dsl, initialCapital]);

  const handleRobustness = () => {
    if (!dsl) {
      notify("暂无可检定的策略 DSL", "请先选择或生成策略规则", "amber");
      return;
    }
    runRobust.mutate(
      {
        dsl,
        symbols: requestedSymbols,
        timeframe: timeframe || "1d",
        initial_capital: initialCapital || 10000,
        allow_offline_benchmark: false,
        strategy_id: strategyId,
        strategy_version_id: strategyVersionId,
        persist_gate: true,
      },
      {
        onSuccess: (res) => {
          setReport(res);
          const gate = res.overfitting_gate;
          notify(
            gate ? `防过拟合门禁：${gate.passed ? "通过" : "阻断"}` : "稳健性检定已完成",
            gate?.summary ?? res.verdict_label,
            gate?.passed ? "bull" : "amber"
          );
        },
        onError: (e) => notify("稳健性检定失败", e instanceof Error ? e.message : "历史行情不足", "bear"),
      }
    );
  };

  const handleExportPython = () => {
    if (!dsl) return;
    exportPy.mutate(
      { name: strategyName || "AlphaLoopStrategy", dsl },
      {
        onSuccess: (res) => {
          const blob = new Blob([res.code], { type: "text/x-python;charset=utf-8" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = res.filename || "strategy.py";
          a.click();
          URL.revokeObjectURL(url);
          notify("Python 策略脚本已导出", `已下载 ${res.filename}`, "bull");
        },
        onError: (e) => notify("导出失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const handleDeploy = () => {
    if (!dsl) return;
    createDep.mutate(
      {
        name: strategyName || "未命名托管策略",
        strategy_id: strategyId,
        strategy_version_id: strategyVersionId,
        dsl,
        symbols: defaults.isDynamic ? [] : (symbols.length > 0 ? symbols : ["BTC/USDT"]),
        timeframe: timeframe || "1h",
        broker_provider: broker,
        execution_mode: broker === "paper" ? "paper" : "broker_demo",
        engine_driver: engineDriver,
        capital_budget: Math.max(100, Number(budget) || defaults.budget),
        risk_per_trade_pct: Math.max(0.1, Math.min(15, Number(riskPct) || defaults.riskPct)),
        max_open_positions: Math.max(1, Math.min(20, Math.round(Number(maxPos) || defaults.maxPos))),
        stop_loss_pct: Math.max(0.5, Number(slPct) || defaults.slPct),
        take_profit_pct: Math.max(0.5, Number(tpPct) || defaults.tpPct),
      },
      {
        onSuccess: (res) => {
          setShowDeploy(false);
          notify(
            "策略已部署至统一托管引擎",
            `${res.name} → ${res.broker_provider.toUpperCase()}（可在「交易中心 → 策略托管」实时启停）`,
            "bull"
          );
        },
        onError: (e) => notify("部署失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  return (
    <>
      {compact ? (
        <div className="rounded-xl border border-accent/30 bg-accent-soft/35 p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-[12.5px] font-bold text-text">
                <Rocket className="size-3.5 text-accent-text" />
                <span>一键自动托管（24h 模拟盘 / 实盘）</span>
              </div>
              <div className="mt-0.5 font-mono text-[11px] text-text-3">
                自动继承 DSL：{defaults.maxPos} 槽 · {defaults.leverage}x · SL -{defaults.slPct}%
                {defaults.isApex
                  ? " · 全币安 500+ 永续"
                  : defaults.isDynamic
                    ? ` · 全市场动态扫描${defaults.topK > 0 ? ` Top ${defaults.topK}` : ""}`
                    : ` · TP +${defaults.tpPct}%`}
              </div>
            </div>
          </div>
          <VoltButton
            size="sm"
            variant={existingDeploymentCount > 0 ? "secondary" : "primary"}
            className="mt-2.5 w-full"
            disabled={!dsl}
            onClick={() => setShowDeploy(true)}
          >
            <Rocket className="size-3.5" />
            {existingDeploymentCount > 0 ? "再新增一个托管实例" : "部署到直连托管运行"}
          </VoltButton>
        </div>
      ) : (
        <VoltCard className="space-y-4 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 font-display text-[14px] font-bold text-text">
                <ShieldCheck className="size-4 text-accent-text" />
                <span>防过拟合检定（IS/OOS + 2D 参数热力图）与一键直连部署</span>
              </div>
              <div className="mt-0.5 text-[11.5px] text-text-3">
                先验样本外稳健性，再一键托管部署至 OKX / Alpaca / 富途 / 模拟盘，或导出原生 Python 代码
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <VoltButton size="sm" variant="secondary" loading={runRobust.isPending} onClick={handleRobustness}>
                <FlaskConical className="size-3.5" /> {runRobust.isPending ? "检定中…" : "运行 IS/OOS 稳健性检定"}
              </VoltButton>
              <VoltButton size="sm" variant="secondary" loading={exportPy.isPending} onClick={handleExportPython}>
                <Code2 className="size-3.5" /> <Download className="size-3" /> 导出 Python
              </VoltButton>
              <VoltButton size="sm" variant="primary" disabled={!dsl} onClick={() => setShowDeploy(true)}>
                <Rocket className="size-3.5" /> 部署到直连托管
              </VoltButton>
            </div>
          </div>

          {report && (
        <div className="space-y-4 border-t border-border pt-4">
          {report.overfitting_gate && (
            <div
              className={cn(
                "space-y-2.5 rounded-xl border p-3.5",
                report.overfitting_gate.passed
                  ? "border-ok/40 bg-ok-soft/60"
                  : report.overfitting_gate.status === "INSUFFICIENT_DATA"
                    ? "border-warn/40 bg-warn/10"
                    : "border-danger/40 bg-danger-soft/60"
              )}
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px] font-semibold">
                <span
                  className={cn(
                    report.overfitting_gate.passed
                      ? "text-ok"
                      : report.overfitting_gate.status === "INSUFFICIENT_DATA"
                        ? "text-warn"
                        : "text-danger"
                  )}
                >
                  实盘硬门禁（{report.overfitting_gate.passed_checks}/{report.overfitting_gate.total_checks}）：
                  {report.overfitting_gate.summary}
                </span>
                <span className="tnum font-mono text-[11px] text-text-3">
                  状态 {report.overfitting_gate.status}
                  {report.gate_evaluation_id ? ` · 已存档` : ""}
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
                {report.overfitting_gate.checks.map((chk) => (
                  <div
                    key={chk.key}
                    className="rounded-lg border border-border/70 bg-surface/80 px-2.5 py-2 font-mono text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-text-2">{chk.label}</span>
                      <span
                        className={cn(
                          "shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold",
                          chk.passed
                            ? "bg-ok-soft text-ok"
                            : chk.status === "insufficient_data"
                              ? "bg-warn/15 text-warn"
                              : "bg-danger-soft text-danger"
                        )}
                      >
                        {chk.passed ? "PASS" : chk.status === "insufficient_data" ? "DATA" : "BLOCK"}
                      </span>
                    </div>
                    {chk.reason && (
                      <div className="mt-1 truncate text-[10px] text-text-3" title={chk.reason}>
                        {chk.reason}
                      </div>
                    )}
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-2 pt-1 font-mono text-[11px] md:grid-cols-4">
                <div className="rounded-lg border border-border/60 bg-surface/60 p-2">
                  <div className="text-[10px] text-text-3">滚动 WF（OOS 均值夏普 / 正折率）</div>
                  <div className="tnum font-bold text-text">
                    {report.rolling_walk_forward?.available
                      ? `${fixed(report.rolling_walk_forward.mean_oos_sharpe, 2)} / ${formatPct(
                          report.rolling_walk_forward.oos_positive_fold_ratio != null
                            ? report.rolling_walk_forward.oos_positive_fold_ratio * 100
                            : null,
                          0
                        )}`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-lg border border-border/60 bg-surface/60 p-2">
                  <div className="text-[10px] text-text-3">蒙特卡洛（正收益概率 / P95 回撤）</div>
                  <div className="tnum font-bold text-text">
                    {report.monte_carlo?.available
                      ? `${formatPct(report.monte_carlo.prob_positive_pct, 1)} / ${formatDrawdownPct(
                          report.monte_carlo.max_drawdown_p95_pct,
                          1
                        )}`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-lg border border-border/60 bg-surface/60 p-2">
                  <div className="text-[10px] text-text-3">Deflated Sharpe（DSR / PSR）</div>
                  <div className="tnum font-bold text-text">
                    {report.deflated_sharpe?.available
                      ? `${fixed(report.deflated_sharpe.dsr, 3)} / ${fixed(report.deflated_sharpe.psr, 3)}`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-lg border border-border/60 bg-surface/60 p-2">
                  <div className="text-[10px] text-text-3">CSCV 过拟合概率 PBO</div>
                  <div className="tnum font-bold text-text">
                    {report.pbo?.available ? formatPct(report.pbo.pbo_pct, 1) : "—"}
                  </div>
                </div>
              </div>
            </div>
          )}

          <div
            className={cn(
              "flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2.5 text-[12.5px] font-semibold",
              report.verdict === "ROBUST"
                ? "border-ok/40 bg-ok-soft text-ok"
                : report.verdict === "OVERFIT_RISK"
                ? "border-danger/40 bg-danger-soft text-danger"
                : report.verdict === "DATA_UNAVAILABLE"
                ? "border-border bg-surface text-text-2"
                : "border-warn/40 bg-warn/12 text-warn"
            )}
          >
            <span>结论：{report.verdict_label}</span>
            <span className="tnum font-mono text-[11.5px]">
              WFE 样本外效率 {fixed(report.walk_forward_efficiency, 2)}
              {report.walk_forward_efficiency_reason
                ? `（${WFE_REASON[report.walk_forward_efficiency_reason] ?? "不可计算"}）`
                : ""}
              {" · "}参数正收益高原率{" "}
              {report.plateau_positive_pct == null ? "—" : formatPct(report.plateau_positive_pct, 1)}
              {report.plateau_cells_evaluated < report.plateau_cells_total
                ? `（${report.plateau_cells_evaluated}/${report.plateau_cells_total} 组合已评估）`
                : ""}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-text-3">
            <span title={report.symbols.join("、")}>
              实际回测标的池 {report.symbols.length} 个
              {report.symbols.length > 0
                ? `：${report.symbols.slice(0, 4).join("、")}${report.symbols.length > 4 ? " …" : ""}`
                : ""}
            </span>
            <span>周期 {report.timeframe}</span>
            <span>数据源 {DATA_SOURCE_LABEL[report.data_source_mode] ?? report.data_source_mode}</span>
          </div>

          {!sameSymbolSet(requestedSymbols, report.symbols) && (
            <div className="rounded-lg border border-warn/30 bg-warn/10 px-3 py-2 text-[11.5px] text-warn">
              实际回测标的池与请求标的不一致：请求 {requestedSymbols.join("、")}，实际回测上述{" "}
              {report.symbols.length} 个标的。下方全部指标描述的是实际回测的标的池，不是请求标的。
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {[
              { title: `样本内 In-Sample (${Math.round(report.split_ratio * 100)}%)`, m: report.in_sample },
              { title: `样本外 Out-of-Sample (${Math.round((1 - report.split_ratio) * 100)}%)`, m: report.out_of_sample },
            ].map((blk) => (
              <div key={blk.title} className="rounded-xl border border-border bg-surface/60 p-3.5">
                <div className="mb-2 font-mono text-[11px] font-semibold uppercase text-text-2">{blk.title}</div>
                <div className="grid grid-cols-4 gap-2 font-mono text-[11.5px]">
                  <div>
                    <div className="text-[10px] text-text-3">收益</div>
                    <div
                      className={cn(
                        "tnum font-bold",
                        blk.m.total_return == null
                          ? "text-text-3"
                          : signedTone(blk.m.total_return, 2) === "bull"
                            ? "text-bull"
                            : signedTone(blk.m.total_return, 2) === "bear"
                              ? "text-bear"
                              : "text-text-2"
                      )}
                    >
                      {formatSignedPct(blk.m.total_return, 2)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-text-3">夏普</div>
                    <div className="tnum font-bold text-text">{fixed(blk.m.sharpe_ratio, 2)}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-text-3">最大回撤</div>
                    <div
                      className={cn(
                        "tnum font-bold",
                        // A flat drawdown is not a loss: an exact zero must not be painted bear red.
                        blk.m.max_drawdown == null
                          ? "text-text-3"
                          : signedTone(-Math.abs(blk.m.max_drawdown), 2) === "bear"
                            ? "text-bear"
                            : "text-text-2"
                      )}
                    >
                      {formatDrawdownPct(blk.m.max_drawdown, 2)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-text-3">笔数/胜率</div>
                    <div className="tnum text-text-2">
                      {blk.m.total_trades == null ? "—" : blk.m.total_trades} / {formatPct(blk.m.win_rate, 0)}
                    </div>
                  </div>
                </div>
                {!blk.m.available && (
                  <div className="mt-2 text-[11px] text-text-3">
                    {sliceReasonText(blk.m.reason)}：该区间没有可展示的指标，不以 0 代替。
                  </div>
                )}
                {blk.m.available && blk.m.reason === "no_trades" && (
                  <div className="mt-2 text-[11px] text-text-3">区间内无成交，夏普与胜率无定义。</div>
                )}
              </div>
            ))}
          </div>

          {/* 2D Parameter Sensitivity Heatmap */}
          <div className="overflow-x-auto rounded-xl border border-border bg-surface/40 p-3.5">
            <div className="mb-2 font-mono text-[11px] font-semibold text-text-2">
              2D 参数敏感性高原矩阵（行：{report.param_grid.y_label} × 列：{report.param_grid.x_label}）
            </div>
            <table className="w-full border-collapse font-mono text-[11px]">
              <thead>
                <tr>
                  <th className="p-1.5 text-left text-text-3">止损 \ 止盈</th>
                  {report.param_grid.x_values.map((tp) => (
                    <th key={tp} className="p-1.5 text-center text-text-3">
                      +{tp}%
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {report.param_grid.y_values.map((sl) => (
                  <tr key={sl}>
                    <td className="p-1.5 font-semibold text-text">-{sl}%</td>
                    {report.param_grid.x_values.map((tp) => {
                      const key = `${sl}-${tp}`;
                      const cell = report.param_grid.cells.find(
                        (c) => c.stoploss_pct === sl && c.take_profit_pct === tp
                      );
                      // A combination that was not measured is not a 0% return.
                      if (!cell || cell.total_return == null) {
                        return (
                          <td
                            key={key}
                            className="tnum border border-border/50 p-2 text-center text-text-3"
                            title={cell ? sliceReasonText(cell.reason) : "该组合未计算"}
                          >
                            <div>—</div>
                            <div className="text-[10px] opacity-75">{cell ? "未测出" : "未计算"}</div>
                          </td>
                        );
                      }
                      const ret = cell.total_return;
                      return (
                        <td
                          key={key}
                          className={cn(
                            "tnum border border-border/50 p-2 text-center",
                            ret > 5
                              ? "bg-bull-soft font-bold text-bull"
                              : ret > 0
                              ? "bg-bull-soft/45 text-bull"
                              : ret < -5
                              ? "bg-bear-soft font-bold text-bear"
                              : "bg-card text-text-2"
                          )}
                        >
                          <div>{formatSignedPct(ret, 1)}</div>
                          <div className="text-[10px] opacity-75">
                            SR {cell.sharpe_ratio == null ? "—" : formatAmount(cell.sharpe_ratio, "", 2)}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
        </VoltCard>
      )}

      {showDeploy && (
        <ObsidianModal
          open
          onClose={() => setShowDeploy(false)}
          maxWidth="max-w-[480px]"
          title={`部署托管运行 · ${strategyName}`}
          subtitle="策略将由 AlphaLoop 原生 LiveDSLRunner 按周期巡检并经过硬风控防火墙自动路由下单。"
          footer={
            <>
              <VoltButton variant="secondary" onClick={() => setShowDeploy(false)}>
                取消
              </VoltButton>
              <VoltButton variant="primary" loading={createDep.isPending} onClick={handleDeploy}>
                确认启动托管
              </VoltButton>
            </>
          }
        >
          <div className="grid grid-cols-2 gap-3 font-mono text-[12px]">
            <div className="col-span-2 rounded-xl border border-accent/25 bg-accent-soft/40 px-3 py-2 text-[11px] text-accent-text">
              已自动读取 DSL 配置：{defaults.leverage > 1 ? `${defaults.leverage}x 逐仓杠杆` : "1x 现货"}
              {defaults.isApex
                ? " · 全币安 500+ USDT 永续动态扫描"
                : defaults.isDynamic
                  ? ` · 动态全市场扫描${defaults.topK > 0 ? ` Top ${defaults.topK}` : ""}`
                  : ` · ${symbols.length} 标的`}
              {" · 周期 "}
              {timeframe || "1h"}
            </div>
            <div className="col-span-2">
              <label className="mb-1 block text-[11px] text-text-3">执行引擎驱动</label>
              <select
                value={engineDriver}
                onChange={(e) => setEngineDriver(e.target.value as "native_oms" | "nautilus_sidecar")}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              >
                <option value="native_oms">Native OMS 轻量多资产（自带交易所原生止盈止损挂单）</option>
                <option value="nautilus_sidecar">NautilusTrader Sidecar（每租户独立容器 · 专业事件驱动实盘引擎）</option>
              </select>
            </div>
            <div className="col-span-2">
              <label className="mb-1 block text-[11px] text-text-3">目标执行通道</label>
              <select
                value={broker}
                onChange={(e) => setBroker(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              >
                <option value="paper">Paper 统一模拟账本（推荐先验证）</option>
                <option value="okx">OKX V5 直连通道</option>
                <option value="alpaca">Alpaca 美股直连通道</option>
                <option value="futu">富途 OAuth/MCP 港美股</option>
                <option value="longport">LongPort 长桥</option>
                <option value="qmt_bridge">A股 miniQMT 桥接</option>
              </select>
            </div>
            <div className="col-span-2">
              <label className="mb-1 block text-[11px] text-text-3">分配预算 (USD)</label>
              <input
                type="number"
                min={100}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {[1000, 5000, 10000, 50000].map((v) => (
                  <button
                    key={v}
                    type="button"
                    onClick={() => setBudget(String(v))}
                    className="rounded-lg border border-border bg-surface px-2 py-0.5 text-[10.5px] text-text-2 hover:border-accent/50 hover:text-text"
                  >
                    ${v.toLocaleString()}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-text-3">最大并发槽位 (1-20)</label>
              <input
                type="number"
                min={1}
                max={20}
                value={maxPos}
                onChange={(e) => setMaxPos(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-text-3">单笔风险 (%)</label>
              <input
                type="number"
                step="0.01"
                value={riskPct}
                onChange={(e) => setRiskPct(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-text-3">硬止损 (%)</label>
              <input
                type="number"
                step="0.1"
                value={slPct}
                onChange={(e) => setSlPct(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-text-3">目标止盈 (%)</label>
              <input
                type="number"
                step="0.5"
                value={tpPct}
                onChange={(e) => setTpPct(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
            </div>
          </div>
        </ObsidianModal>
      )}
    </>
  );
}
