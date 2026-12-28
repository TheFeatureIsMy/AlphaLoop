import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, Calculator, Cpu, Download, Pause, Play, Rocket, ShieldCheck, Square, Trash2 } from "lucide-react";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useActiveContext } from "@/lib/activeContext";
import { useSubmitBrokerOrder } from "@/lib/hooks";
import { useToast } from "@/lib/toast";
import {
  useControlDeployment,
  useDeleteDeployment,
  useExecutionDriversStatus,
  useFetchNautilusBundle,
  usePaperBrokerAccount,
  usePositionSizer,
  useStrategyDeployments,
  type PositionSizeResponse,
} from "@/lib/v3Hooks";
import { cn } from "@/lib/utils";

/**
 * AlphaLoop V3 Unified Execution Core UI:
 * 1. Institutional R-Multiple Position Sizer + Bracket Order Ticket (Paper / OKX / Alpaca / Futu)
 * 2. Managed Multi-Asset Automated DSL Strategy Deployments (Pause / Resume / Evaluate / Stop)
 */
export function V3ExecutionToolsPanel() {
  const [searchParams] = useSearchParams();
  const { activeSymbol, setActiveSymbol, accountMode } = useActiveContext();
  const { notify } = useToast();

  const { data: paperAccount } = usePaperBrokerAccount();
  const { data: depData } = useStrategyDeployments();
  const { data: driversData } = useExecutionDriversStatus();
  const fetchNautilusBundle = useFetchNautilusBundle();
  const controlDep = useControlDeployment();
  const deleteDep = useDeleteDeployment();
  const sizer = usePositionSizer();
  const submitOrder = useSubmitBrokerOrder();

  const urlSym = searchParams.get("symbol");
  const [symbol, setSymbol] = useState(urlSym || activeSymbol);
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [provider, setProvider] = useState<string>(accountMode === "paper" ? "paper" : "auto");
  const [equity, setEquity] = useState("100000");
  const [riskPct, setRiskPct] = useState("1.0");
  const [entryPrice, setEntryPrice] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [leverage, setLeverage] = useState("1");
  const [sizeRes, setSizeRes] = useState<PositionSizeResponse | null>(null);

  useEffect(() => {
    if (urlSym) {
      setSymbol(urlSym.toUpperCase());
      setActiveSymbol(urlSym.toUpperCase());
    } else if (activeSymbol) {
      setSymbol(activeSymbol);
    }
  }, [urlSym, activeSymbol, setActiveSymbol]);

  useEffect(() => {
    if (accountMode === "paper" && paperAccount?.equity) {
      setEquity(String(Math.round(paperAccount.equity)));
      setProvider("paper");
    }
  }, [accountMode, paperAccount?.equity]);

  const handleCalculate = () => {
    const ep = Number(entryPrice);
    const sl = Number(stopLoss);
    const eq = Number(equity);
    const rp = Number(riskPct);
    if (!ep || !sl || !eq || !rp) {
      notify("请补全测算参数", "需填写入场价、止损价、账户净值与单笔风险 %", "amber");
      return;
    }
    sizer.mutate(
      {
        symbol: symbol.trim().toUpperCase(),
        side,
        entry_price: ep,
        stop_loss: sl,
        take_profit: takeProfit ? Number(takeProfit) : undefined,
        account_equity: eq,
        risk_pct: rp,
        leverage: Number(leverage) || 1,
      },
      {
        onSuccess: (res) => setSizeRes(res),
        onError: (e) => notify("仓位测算失败", e instanceof Error ? e.message : "请检查止损方向", "bear"),
      }
    );
  };

  const handlePlaceSizedOrder = () => {
    if (!sizeRes || sizeRes.recommended_qty <= 0) return;
    submitOrder.mutate(
      {
        symbol: sizeRes.symbol,
        side: sizeRes.side as "buy" | "sell",
        qty: sizeRes.recommended_qty,
        order_type: "limit",
        limit_price: sizeRes.entry_price,
        provider_name: provider === "auto" ? undefined : provider,
        stop_loss: sizeRes.stop_loss,
        take_profit: sizeRes.take_profit ?? undefined,
      } as Parameters<typeof submitOrder.mutate>[0],
      {
        onSuccess: (res) => {
          const r = (res ?? {}) as { provider?: string; order_id?: string; bracket_mode?: string };
          const bracketNote =
            r.bracket_mode === "exchange_native"
              ? " · 已挂交易所端原生止盈止损单"
              : r.bracket_mode === "broker_bridge"
              ? " · 已透传至券商网关止损"
              : "";
          notify(
            "风控定仓联动单已提交",
            `${(r.provider || provider).toUpperCase()} · ${sizeRes.symbol} × ${sizeRes.recommended_qty} (#${r.order_id ?? "ok"})${bracketNote}`,
            "bull"
          );
        },
        onError: (e) => notify("委托被拒", e instanceof Error ? e.message : "请检查券商配置或风控锁", "bear"),
      }
    );
  };

  const deployments = depData?.deployments ?? [];
  const nautilusDriver = driversData?.drivers?.find((d) => d.driver === "nautilus_sidecar");

  const handleDownloadNautilus = (depId: number) => {
    fetchNautilusBundle.mutate(depId, {
      onSuccess: (bundle) => {
        const blob = new Blob([bundle.strategy_code], { type: "text/x-python;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = bundle.strategy_filename;
        a.click();
        URL.revokeObjectURL(url);
        notify(
          "NautilusTrader 策略包已导出",
          `${bundle.strategy_filename}（启动命令：${bundle.launch_command}）`,
          "bull"
        );
      },
      onError: (e) => notify("导出 Nautilus 策略失败", e instanceof Error ? e.message : "请重试", "bear"),
    });
  };

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Left: Institutional R-Multiple Position Sizer & Bracket Order Desk */}
      <VoltCard className="p-5 xl:col-span-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div className="flex items-center gap-2">
            <Calculator className="size-4 text-accent-text" />
            <div>
              <div className="font-display text-[14px] font-bold text-text">
                以风险定仓位（R 倍数计算器 & 联动单）
              </div>
              <div className="text-[11.5px] text-text-3">
                输入单笔最大愿亏比例与止损位，自动按 A股100股/港股手数/Crypto精度 反算精准仓位
              </div>
            </div>
          </div>
          {paperAccount && (
            <span className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
              模拟权益 ${paperAccount.equity.toLocaleString()}
            </span>
          )}
        </div>

        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="col-span-2">
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">标的</label>
            <input
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              className="h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12px] font-bold uppercase text-text focus:border-accent"
            />
          </div>
          <div>
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">方向</label>
            <div className="grid h-8 grid-cols-2 rounded-lg border border-border bg-surface p-0.5 font-mono text-[11px]">
              <button
                type="button"
                onClick={() => setSide("buy")}
                className={cn("rounded font-semibold", side === "buy" ? "bg-bull text-on-bull" : "text-text-3")}
              >
                做多
              </button>
              <button
                type="button"
                onClick={() => setSide("sell")}
                className={cn("rounded font-semibold", side === "sell" ? "bg-bear text-on-bear" : "text-text-3")}
              >
                做空
              </button>
            </div>
          </div>
          <div>
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">执行通道</label>
            <select
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              className="h-8 w-full rounded-lg border border-border bg-surface px-2 font-mono text-[11.5px] text-text"
            >
              <option value="paper">Paper 统一模拟</option>
              <option value="auto">自动路由实盘/Demo</option>
              <option value="okx">OKX V5</option>
              <option value="alpaca">Alpaca 美股</option>
              <option value="futu">富途港美股</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">账户净值</label>
            <input
              type="number"
              value={equity}
              onChange={(e) => setEquity(e.target.value)}
              className="tnum h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12px] text-text"
            />
          </div>
          <div>
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">单笔风险 (%)</label>
            <input
              type="number"
              step="0.25"
              value={riskPct}
              onChange={(e) => setRiskPct(e.target.value)}
              className="tnum h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12px] text-text"
            />
          </div>
          <div>
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">杠杆倍数</label>
            <input
              type="number"
              min="1"
              max="50"
              value={leverage}
              onChange={(e) => setLeverage(e.target.value)}
              className="tnum h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12px] text-text"
            />
          </div>
          <div>
            <label className="mb-1 block font-mono text-[10.5px] text-text-3">入场价</label>
            <input
              type="number"
              step="any"
              value={entryPrice}
              onChange={(e) => setEntryPrice(e.target.value)}
              placeholder="如 140"
              className="tnum h-8 w-full rounded-lg border border-border bg-surface px-2.5 font-mono text-[12px] text-text"
            />
          </div>
          <div className="col-span-2">
            <label className="mb-1 block font-mono text-[10.5px] text-danger">硬止损价 (SL · 必填)</label>
            <input
              type="number"
              step="any"
              value={stopLoss}
              onChange={(e) => setStopLoss(e.target.value)}
              placeholder={side === "buy" ? "低于入场价" : "高于入场价"}
              className="tnum h-8 w-full rounded-lg border border-danger/40 bg-surface px-2.5 font-mono text-[12px] text-text"
            />
          </div>
          <div className="col-span-2">
            <label className="mb-1 block font-mono text-[10.5px] text-ok">目标止盈价 (TP · 可选)</label>
            <input
              type="number"
              step="any"
              value={takeProfit}
              onChange={(e) => setTakeProfit(e.target.value)}
              placeholder="用于计算盈亏比 R"
              className="tnum h-8 w-full rounded-lg border border-ok/40 bg-surface px-2.5 font-mono text-[12px] text-text"
            />
          </div>
        </div>

        <div className="mt-3 flex items-center gap-2">
          <VoltButton size="sm" variant="primary" loading={sizer.isPending} onClick={handleCalculate}>
            <Calculator className="size-3.5" /> 测算安全仓位
          </VoltButton>
          {sizeRes && sizeRes.recommended_qty > 0 && (
            <VoltButton
              size="sm"
              variant="secondary"
              loading={submitOrder.isPending}
              onClick={handlePlaceSizedOrder}
            >
              <Rocket className="size-3.5" /> 按 {sizeRes.recommended_qty} 一键提交
            </VoltButton>
          )}
        </div>

        {sizeRes && (
          <div className="mt-3 space-y-2 rounded-xl border border-accent/35 bg-surface/75 p-3 font-mono text-[11.5px]">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div>
                <div className="text-[10px] text-text-3">建议数量 ({sizeRes.lot_rule.split(" ")[0]})</div>
                <div className="tnum text-[15px] font-bold text-accent-text">{sizeRes.recommended_qty}</div>
              </div>
              <div>
                <div className="text-[10px] text-text-3">最大亏损预算 (1R)</div>
                <div className="tnum font-bold text-danger">${sizeRes.risk_budget.toLocaleString()}</div>
              </div>
              <div>
                <div className="text-[10px] text-text-3">名义价值 / 占权益</div>
                <div className="tnum font-semibold text-text">
                  ${sizeRes.notional_value.toLocaleString()} ({sizeRes.equity_utilization_pct.toFixed(1)}%)
                </div>
              </div>
              <div>
                <div className="text-[10px] text-text-3">盈亏比 / 强平价</div>
                <div className="tnum font-semibold text-ok">
                  {sizeRes.reward_risk_ratio != null ? `${sizeRes.reward_risk_ratio.toFixed(2)}R` : "—"}
                  {sizeRes.est_liquidation_price != null ? ` · 强平 ${sizeRes.est_liquidation_price}` : ""}
                </div>
              </div>
            </div>
            {sizeRes.warnings.length > 0 && (
              <div className="flex items-start gap-1.5 rounded-lg bg-warn/12 px-2.5 py-1.5 text-[11px] text-warn">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
                <span>{sizeRes.warnings.join("；")}</span>
              </div>
            )}
          </div>
        )}
      </VoltCard>

      {/* Right: Managed Multi-Asset Automated DSL Strategy Deployments */}
      <VoltCard className="p-5 xl:col-span-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div className="flex items-center gap-2">
            <Cpu className="size-4 text-accent-text" />
            <div>
              <div className="font-display text-[14px] font-bold text-text">
                统一多资产自动策略托管 ({deployments.length})
              </div>
              <div className="text-[11.5px] text-text-3">
                支持 Native OMS（带交易所原生止盈止损）与 NautilusTrader Sidecar 专业实盘引擎双驱动
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1.5 font-mono text-[10.5px]">
            <span className="inline-flex items-center gap-1 rounded-md border border-ok/35 bg-ok-soft px-2 py-0.5 text-ok">
              <ShieldCheck className="size-3" /> Bracket SL/TP
            </span>
            <span
              title={nautilusDriver?.detail || "NautilusTrader Sidecar 状态"}
              className={cn(
                "rounded-md border px-2 py-0.5",
                nautilusDriver?.healthy
                  ? "border-ok/35 bg-ok-soft text-ok"
                  : "border-border bg-surface text-text-3"
              )}
            >
              Nautilus: {nautilusDriver?.healthy ? "ONLINE" : "STANDBY"}
            </span>
          </div>
        </div>

        {deployments.length === 0 ? (
          <div className="flex h-48 flex-col items-center justify-center rounded-xl border border-dashed border-border p-4 text-center text-[12px] text-text-3">
            <div>暂无已部署的自动托管策略</div>
            <div className="mt-1 text-[11.5px]">
              前往「策略工坊」打开任意策略，点击「部署到直连托管运行」即可自动巡检下单。
            </div>
          </div>
        ) : (
          <div className="max-h-[300px] space-y-2.5 overflow-y-auto pr-1">
            {deployments.map((dep) => {
              const running = dep.status === "active";
              return (
                <div
                  key={dep.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface/60 px-3.5 py-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <SymbolIcon symbol={dep.symbols[0] || "BTC/USDT"} size={16} />
                      <span className="truncate font-semibold text-text">{dep.name}</span>
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase",
                          running
                            ? "bg-ok-soft text-ok"
                            : dep.status === "paused"
                            ? "bg-warn/15 text-warn"
                            : "bg-surface-2 text-text-3"
                        )}
                      >
                        {dep.status}
                      </span>
                      <span className="rounded bg-card px-1.5 py-0.5 font-mono text-[10px] text-accent-text">
                        {dep.broker_provider.toUpperCase()} · {dep.timeframe}
                      </span>
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase",
                          dep.engine_driver === "nautilus_sidecar"
                            ? "bg-violet/15 text-violet"
                            : "bg-surface-2 text-text-2"
                        )}
                      >
                        {dep.engine_driver === "nautilus_sidecar" ? "NAUTILUS" : "NATIVE"}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-text-3">
                      <span>{dep.symbols.join(", ")}</span>
                      <span>· 风险 {dep.risk_per_trade_pct}%/笔</span>
                      <span>· 成交 {dep.total_orders} 单</span>
                      {dep.last_signal && <span>· 最近信号 {dep.last_signal}</span>}
                    </div>
                    {dep.last_error && (
                      <div className="mt-1 truncate font-mono text-[10.5px] text-danger">{dep.last_error}</div>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-1">
                    <VoltButton
                      size="sm"
                      variant="secondary"
                      loading={controlDep.isPending}
                      onClick={() =>
                        controlDep.mutate(
                          { id: dep.id, action: "run-now" },
                          {
                            onSuccess: (res) =>
                              notify(
                                dep.engine_driver === "nautilus_sidecar" ? "Sidecar 同步完成" : "立即评估完成",
                                `${dep.name} · ${
                                  dep.engine_driver === "nautilus_sidecar"
                                    ? res.synced
                                      ? "已推送至 Nautilus 容器"
                                      : "Sidecar 离线（可点击右侧下载策略包）"
                                    : `信号 ${String(res.evaluation?.signal ?? "hold")}`
                                }`,
                                "bull"
                              ),
                            onError: (e) => notify("评估失败", e instanceof Error ? e.message : "请重试", "bear"),
                          }
                        )
                      }
                    >
                      {dep.engine_driver === "nautilus_sidecar" ? "同步容器" : "立即评估"}
                    </VoltButton>
                    <button
                      type="button"
                      title="导出 NautilusTrader 专业实盘策略文件"
                      onClick={() => handleDownloadNautilus(dep.id)}
                      className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-2 hover:text-accent-text"
                    >
                      <Download className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      title={running ? "暂停" : "恢复"}
                      onClick={() => controlDep.mutate({ id: dep.id, action: running ? "pause" : "resume" })}
                      className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-2 hover:text-text"
                    >
                      {running ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
                    </button>
                    <button
                      type="button"
                      title="停止"
                      onClick={() => controlDep.mutate({ id: dep.id, action: "stop" })}
                      className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-2 hover:text-warn"
                    >
                      <Square className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      title="删除部署"
                      onClick={() => deleteDep.mutate(dep.id)}
                      className="inline-flex size-7 items-center justify-center rounded-lg border border-border bg-card text-text-3 hover:text-danger"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </VoltCard>
    </div>
  );
}
