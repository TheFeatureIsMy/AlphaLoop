import { useState } from "react";
import {
  Activity,
  Cpu,
  Globe2,
  Layers,
  RefreshCw,
  Rocket,
  ShieldCheck,
  ShieldOff,
  Sparkles,
} from "lucide-react";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import {
  useCreateDeployment,
  useMcpToolCatalog,
  useNautilusNativeStrategies,
  usePolymarketMarkets,
  usePolymarketPaperExecute,
  usePolymarketScanEdges,
} from "@/lib/v3Hooks";

type HubTab = "nautilus" | "polymarket" | "mcp";

export function CrossMarketNautilusHub() {
  const { notify } = useToast();
  const [tab, setTab] = useState<HubTab>("nautilus");

  // 1. Nautilus native strategies
  const { data: nativeData, isFetching: loadingNative, refetch: refetchNative } = useNautilusNativeStrategies();
  const createDep = useCreateDeployment();

  // 2. Polymarket event-edge radar
  const pmMarkets = usePolymarketMarkets(12);
  const pmScan = usePolymarketScanEdges();
  const pmPaperExec = usePolymarketPaperExecute();
  const [pmMarketId, setPmMarketId] = useState("0xFED-JUNE");
  const [pmQuestion, setPmQuestion] = useState("Will the Fed cut rates before Q3?");
  const [pmYesBid, setPmYesBid] = useState("0.52");
  const [pmYesAsk, setPmYesAsk] = useState("0.54");
  const [pmDepth, setPmDepth] = useState("15000");
  const [pmEstProb, setPmEstProb] = useState("0.70");
  const [pmConf, setPmConf] = useState("0.80");
  const [pmEquity, setPmEquity] = useState("5000");

  // 3. Two-plane MCP & OpenBB status
  const { data: mcpCatalog } = useMcpToolCatalog();

  const handleDeployNative = (key: string, name: string, venue: string, mode: "paper" | "live") => {
    const broker =
      mode === "paper"
        ? "paper"
        : venue === "POLYMARKET"
          ? "polymarket"
          : venue === "INTERACTIVE_BROKERS"
            ? "ibkr"
            : "binance";
    createDep.mutate(
      {
        name: `${name} (${mode === "paper" ? "模拟" : "实盘"})`,
        dsl: { nautilus_strategy_key: key },
        symbols: venue === "INTERACTIVE_BROKERS" ? ["EUR/USD"] : venue === "POLYMARKET" ? ["POLY-YES"] : ["BTC/USDT"],
        timeframe: "1h",
        broker_provider: broker,
        execution_mode: mode,
        engine_driver: "nautilus_sidecar",
        capital_budget: 10000,
        risk_per_trade_pct: 1.0,
        max_open_positions: 3,
        stop_loss_pct: 3.0,
        take_profit_pct: 6.0,
      },
      {
        onSuccess: (res) => notify("Nautilus 原生策略已提交", `${res.name} → ${res.engine_driver}`, "bull"),
        onError: (e) => notify("部署被门禁拦截或失败", e instanceof Error ? e.message : "请先通过 6 维过拟合门禁", "bear"),
      }
    );
  };

  const handleScanPolymarket = () => {
    pmScan.mutate(
      {
        account_equity: Math.max(100, Number(pmEquity) || 5000),
        candidates: [
          {
            market_id: pmMarketId.trim() || "0xCUSTOM",
            question: pmQuestion.trim(),
            yes_bid: Number(pmYesBid) || 0.5,
            yes_ask: Number(pmYesAsk) || 0.52,
            yes_depth_usd: Number(pmDepth) || 10000,
            opinion: {
              estimated_prob: Number(pmEstProb) || 0.65,
              confidence: Number(pmConf) || 0.75,
            },
          },
        ],
      },
      {
        onSuccess: (res) =>
          notify(
            "Polymarket Kelly 定仓完成",
            res.actionable_count > 0
              ? `发现 ${res.actionable_count} 个正向偏差，建议总敞口 $${res.total_proposed_notional_usd.toFixed(2)}`
              : "净边际不足或被风控拦截（输出 0 仓位）",
            res.actionable_count > 0 ? "bull" : "amber"
          ),
        onError: (e) => notify("计算失败", e instanceof Error ? e.message : "请检查报价区间", "bear"),
      }
    );
  };

  const handlePaperExecPolymarket = () => {
    pmPaperExec.mutate(
      {
        market_id: pmMarketId.trim() || "0xCUSTOM",
        question: pmQuestion.trim(),
        yes_bid: Number(pmYesBid) || 0.5,
        yes_ask: Number(pmYesAsk) || 0.52,
        account_equity: Math.max(100, Number(pmEquity) || 5000),
        yes_depth_usd: Number(pmDepth) || 10000,
        opinion: {
          estimated_prob: Number(pmEstProb) || 0.65,
          confidence: Number(pmConf) || 0.75,
        },
      },
      {
        onSuccess: (res) => notify("Polymarket 纸面工单已入账", `ref: ${res.trade_ref}`, "bull"),
        onError: (e) => notify("纸面执行被拒", e instanceof Error ? e.message : "风控或边际不满足", "bear"),
      }
    );
  };

  const openbbInfo = (mcpCatalog?.openbb ?? {}) as Record<string, unknown>;
  const mcpSummary = (mcpCatalog?.summary ?? {}) as Record<string, number>;

  return (
    <VoltCard className="space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2 font-display text-[14px] font-bold text-text">
            <Cpu className="size-4 text-accent-text" />
            <span>跨市场 NautilusTrader 执行引擎 · Polymarket 偏差雷达 · 双平面 MCP</span>
          </div>
          <div className="mt-0.5 text-[11.5px] text-text-3">
            原生 Python Strategy 一等公民（Crypto / IBKR 外汇美股 / Polymarket CLOB）· 严禁 LLM 输出下单数量
          </div>
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-surface p-1 font-mono text-[11px]">
          {(
            [
              { id: "nautilus", label: "Nautilus 原生策略", icon: Layers },
              { id: "polymarket", label: "Polymarket 偏差雷达", icon: Sparkles },
              { id: "mcp", label: "OpenBB / MCP 状态", icon: Globe2 },
            ] as const
          ).map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={cn(
                  "inline-flex cursor-pointer items-center gap-1.5 rounded-md px-2.5 py-1 transition",
                  tab === item.id ? "bg-card font-semibold text-text shadow-sm" : "text-text-3 hover:text-text"
                )}
              >
                <Icon className="size-3.5" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {tab === "nautilus" && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[11px] text-text-3">
              来源目录：<code className="text-text-2">nautilus_strategies/</code>（实盘部署强制校验 6 维防过拟合与容量门禁）
            </span>
            <VoltButton size="sm" variant="secondary" loading={loadingNative} onClick={() => void refetchNative()}>
              <RefreshCw className="size-3" /> 刷新门禁状态
            </VoltButton>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {(nativeData?.strategies ?? []).map((s) => (
              <div key={s.key} className="flex flex-col justify-between rounded-xl border border-border bg-surface/60 p-3.5">
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="font-display text-[13px] font-bold text-text">{s.name}</div>
                    <span
                      className={cn(
                        "shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold",
                        s.gate_cleared ? "bg-ok-soft text-ok" : "bg-danger-soft text-danger"
                      )}
                    >
                      {s.gate_cleared ? (
                        <span className="inline-flex items-center gap-1">
                          <ShieldCheck className="size-3" /> GATE PASS
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1">
                          <ShieldOff className="size-3" /> LOCKED
                        </span>
                      )}
                    </span>
                  </div>
                  <div className="font-mono text-[10.5px] text-text-3">
                    {s.default_venue} · <code>{s.class_name}</code> · #{s.artifact_hash.slice(0, 10)}
                  </div>
                  <p className="text-[11.5px] leading-relaxed text-text-2">{s.description}</p>
                </div>
                <div className="mt-3 flex items-center gap-2 pt-2">
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    className="flex-1"
                    loading={createDep.isPending}
                    onClick={() => handleDeployNative(s.key, s.name, s.default_venue, "paper")}
                  >
                    <Rocket className="size-3" /> 模拟部署
                  </VoltButton>
                  <VoltButton
                    size="sm"
                    variant="primary"
                    className="flex-1"
                    loading={createDep.isPending}
                    onClick={() => handleDeployNative(s.key, s.name, s.default_venue, "live")}
                  >
                    <Activity className="size-3" /> 实盘部署
                  </VoltButton>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "polymarket" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11.5px] text-text-3">
              只输入校准后的事件真实概率与置信度；仓位由 Fractional-Kelly × 置信度与盘口 20% 深度上限确定性计算
            </span>
            <VoltButton size="sm" variant="secondary" loading={pmMarkets.isFetching} onClick={() => void pmMarkets.refetch()}>
              <RefreshCw className="size-3" /> 拉取 Polymarket 活跃盘口
            </VoltButton>
          </div>

          {pmMarkets.data && pmMarkets.data.source_status !== "live" && (
            <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 font-mono text-[11px] text-warn">
              Gamma 实时行情不可达（{pmMarkets.data.error ?? "offline"}）；可使用下方手动报价模拟测算
            </div>
          )}

          {pmMarkets.data && pmMarkets.data.markets.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {pmMarkets.data.markets.slice(0, 6).map((m) => (
                <button
                  key={m.market_id}
                  type="button"
                  onClick={() => {
                    setPmMarketId(m.market_id);
                    setPmQuestion(m.question);
                    if (m.yes_bid != null) setPmYesBid(String(m.yes_bid));
                    if (m.yes_ask != null) setPmYesAsk(String(m.yes_ask));
                    setPmDepth(String(Math.max(1000, Math.round(m.liquidity_usd * 0.1))));
                  }}
                  className="max-w-[260px] cursor-pointer truncate rounded-lg border border-border bg-surface px-2.5 py-1 font-mono text-[10.5px] text-text-2 hover:border-accent"
                  title={m.question}
                >
                  {m.question}
                </button>
              ))}
            </div>
          )}

          <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
            <div className="col-span-2">
              <label className="mb-1 block font-mono text-[10px] text-text-3">事件问题 / Market ID</label>
              <input
                value={pmQuestion}
                onChange={(e) => setPmQuestion(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 text-[11.5px] text-text"
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] text-text-3">YES Bid / Ask</label>
              <div className="flex gap-1.5">
                <input
                  value={pmYesBid}
                  onChange={(e) => setPmYesBid(e.target.value)}
                  className="w-1/2 rounded-lg border border-border bg-surface px-2 py-1.5 font-mono text-[11.5px] text-text"
                />
                <input
                  value={pmYesAsk}
                  onChange={(e) => setPmYesAsk(e.target.value)}
                  className="w-1/2 rounded-lg border border-border bg-surface px-2 py-1.5 font-mono text-[11.5px] text-text"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] text-text-3">盘口深度 ($) / 资金 ($)</label>
              <div className="flex gap-1.5">
                <input
                  value={pmDepth}
                  onChange={(e) => setPmDepth(e.target.value)}
                  className="w-1/2 rounded-lg border border-border bg-surface px-2 py-1.5 font-mono text-[11.5px] text-text"
                />
                <input
                  value={pmEquity}
                  onChange={(e) => setPmEquity(e.target.value)}
                  className="w-1/2 rounded-lg border border-border bg-surface px-2 py-1.5 font-mono text-[11.5px] text-text"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] text-text-3">Agent 估计 YES 概率 (0–1)</label>
              <input
                value={pmEstProb}
                onChange={(e) => setPmEstProb(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11.5px] text-text"
              />
            </div>
            <div>
              <label className="mb-1 block font-mono text-[10px] text-text-3">置信度 (0–1)</label>
              <input
                value={pmConf}
                onChange={(e) => setPmConf(e.target.value)}
                className="w-full rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11.5px] text-text"
              />
            </div>
            <div className="col-span-2 flex items-end gap-2">
              <VoltButton size="sm" variant="secondary" loading={pmScan.isPending} onClick={handleScanPolymarket}>
                <Sparkles className="size-3.5" /> 计算 Kelly 净边际
              </VoltButton>
              <VoltButton size="sm" variant="primary" loading={pmPaperExec.isPending} onClick={handlePaperExecPolymarket}>
                <Rocket className="size-3.5" /> 纸面执行入账
              </VoltButton>
            </div>
          </div>

          {pmScan.data && (
            <div className="rounded-xl border border-border bg-surface/60 p-3 font-mono text-[11px]">
              <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-text">
                <span>
                  可执行 {pmScan.data.actionable_count} 个 · 拦截 {pmScan.data.rejected_count} 个
                </span>
                <span className="tnum">
                  建议敞口 ${pmScan.data.total_proposed_notional_usd.toFixed(2)} / 预算上限 $
                  {pmScan.data.portfolio_cap_usd.toFixed(2)}
                </span>
              </div>
              {pmScan.data.actionable.map((item, idx) => (
                <div key={idx} className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-2">
                  <span className="font-bold text-bull">
                    BUY {String(item.chosen_outcome)} · 净边际 +{Number(item.net_edge_bps).toFixed(0)} bps
                  </span>
                  <span className="tnum text-text-2">
                    建议 {Number(item.recommended_shares).toFixed(2)} 份（${Number(item.recommended_notional_usd).toFixed(2)} · 盘口占用{" "}
                    {Number(item.depth_utilization_pct ?? 0).toFixed(1)}%）
                  </span>
                </div>
              ))}
              {pmScan.data.rejected.map((item, idx) => (
                <div key={idx} className="mt-2 border-t border-border/50 pt-2 text-text-3">
                  已拦截：{String(item.reason_code)}（净边际 {Number(item.net_edge_bps ?? 0).toFixed(0)} bps）
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === "mcp" && (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="rounded-xl border border-border bg-surface/60 p-3.5 font-mono text-[11.5px]">
            <div className="font-bold text-text">OpenBB AGPL-3.0 独立数据面</div>
            <div className="mt-1 text-text-2">
              状态：{openbbInfo.healthy ? "在线" : openbbInfo.configured ? "离线" : "未启动（可选独立容器）"}
            </div>
            <div className="mt-1 text-[10.5px] text-text-3">
              隔离方式：{String(openbbInfo.license_isolation ?? "process_isolated_http_agpl3")} · 数据面工具{" "}
              {mcpSummary.data_plane_count ?? 0} 个（其中 {mcpSummary.openbb_offloadable_count ?? 0} 个可由 OpenBB 承接）
            </div>
          </div>
          <div className="rounded-xl border border-ok/30 bg-ok-soft/30 p-3.5 font-mono text-[11.5px]">
            <div className="font-bold text-ok">AlphaLoop 控制面（严禁外包）</div>
            <div className="mt-1 text-text-2">
              原生受控工具：{mcpSummary.control_plane_count ?? 0} 个（6 维防过拟合门禁 · 确定性定仓 · 风控防火墙 · Nautilus 急停）
            </div>
            <div className="mt-1 text-[10.5px] text-text-3">
              所有交易与风控决策严格留在本端控制面执行
            </div>
          </div>
        </div>
      )}
    </VoltCard>
  );
}
