import { useState } from "react";
import { Code2, Download, FlaskConical, Rocket, ShieldCheck } from "lucide-react";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useToast } from "@/lib/toast";
import {
  useBacktestRobustness,
  useCreateDeployment,
  useExportStrategyPython,
  type RobustnessResponse,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";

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
}: {
  strategyId?: string;
  strategyVersionId?: string;
  strategyName: string;
  dsl: Record<string, unknown> | null | undefined;
  symbols: string[];
  timeframe: string;
  initialCapital: number;
}) {
  const { notify } = useToast();
  const runRobust = useBacktestRobustness();
  const exportPy = useExportStrategyPython();
  const createDep = useCreateDeployment();

  const [report, setReport] = useState<RobustnessResponse | null>(null);
  const [showDeploy, setShowDeploy] = useState(false);
  const [broker, setBroker] = useState("paper");
  const [engineDriver, setEngineDriver] = useState<"native_oms" | "nautilus_sidecar">("native_oms");
  const [budget, setBudget] = useState(String(Math.max(1000, initialCapital || 10000)));
  const [riskPct, setRiskPct] = useState("1.0");
  const [slPct, setSlPct] = useState("3.0");
  const [tpPct, setTpPct] = useState("6.0");

  const handleRobustness = () => {
    if (!dsl) {
      notify("暂无可检定的策略 DSL", "请先选择或生成策略规则", "amber");
      return;
    }
    runRobust.mutate(
      {
        dsl,
        symbols: symbols.length > 0 ? symbols : ["BTC/USDT"],
        timeframe: timeframe || "1d",
        initial_capital: initialCapital || 10000,
        allow_offline_benchmark: false,
      },
      {
        onSuccess: (res) => {
          setReport(res);
          notify("稳健性检定已完成", res.verdict_label, res.verdict === "ROBUST" ? "bull" : "amber");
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
        symbols: symbols.length > 0 ? symbols : ["BTC/USDT"],
        timeframe: timeframe || "1h",
        broker_provider: broker,
        execution_mode: broker === "paper" ? "paper" : "broker_demo",
        engine_driver: engineDriver,
        capital_budget: Number(budget) || 10000,
        risk_per_trade_pct: Number(riskPct) || 1.0,
        max_open_positions: 3,
        stop_loss_pct: Number(slPct) || 3.0,
        take_profit_pct: Number(tpPct) || 6.0,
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
          <div
            className={cn(
              "flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2.5 text-[12.5px] font-semibold",
              report.verdict === "ROBUST"
                ? "border-ok/40 bg-ok-soft text-ok"
                : report.verdict === "OVERFIT_RISK"
                ? "border-danger/40 bg-danger-soft text-danger"
                : "border-warn/40 bg-warn/12 text-warn"
            )}
          >
            <span>结论：{report.verdict_label}</span>
            <span className="tnum font-mono text-[11.5px]">
              WFE 样本外效率 {report.walk_forward_efficiency.toFixed(2)} · 参数正收益高原率{" "}
              {report.plateau_positive_pct.toFixed(1)}%
            </span>
          </div>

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
                    <div className={cn("tnum font-bold", blk.m.total_return >= 0 ? "text-bull" : "text-bear")}>
                      {blk.m.total_return >= 0 ? "+" : ""}
                      {blk.m.total_return.toFixed(2)}%
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-text-3">夏普</div>
                    <div className="tnum font-bold text-text">{blk.m.sharpe_ratio.toFixed(2)}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-text-3">最大回撤</div>
                    <div className="tnum font-bold text-bear">-{Math.abs(blk.m.max_drawdown).toFixed(2)}%</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-text-3">笔数/胜率</div>
                    <div className="tnum text-text-2">
                      {blk.m.total_trades} / {blk.m.win_rate.toFixed(0)}%
                    </div>
                  </div>
                </div>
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
                      const cell = report.param_grid.cells.find(
                        (c) => c.stoploss_pct === sl && c.take_profit_pct === tp
                      );
                      const ret = cell?.total_return ?? 0;
                      return (
                        <td
                          key={`${sl}-${tp}`}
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
                          <div>
                            {ret >= 0 ? "+" : ""}
                            {ret.toFixed(1)}%
                          </div>
                          <div className="text-[9.5px] opacity-75">SR {(cell?.sharpe_ratio ?? 0).toFixed(2)}</div>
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

      {showDeploy && (
        <ObsidianModal
          open
          onClose={() => setShowDeploy(false)}
          maxWidth="max-w-[460px]"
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
            <div>
              <label className="mb-1 block text-[11px] text-text-3">分配预算 (USD)</label>
              <input
                type="number"
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-text-3">单笔风险 (%)</label>
              <input
                type="number"
                step="0.25"
                value={riskPct}
                onChange={(e) => setRiskPct(e.target.value)}
                className="h-9 w-full rounded-xl border border-border bg-surface px-3 text-text"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-text-3">硬止损 (%)</label>
              <input
                type="number"
                step="0.5"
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
    </VoltCard>
  );
}
