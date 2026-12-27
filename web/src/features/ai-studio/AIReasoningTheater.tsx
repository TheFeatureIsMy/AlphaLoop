import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
 Activity,
 Bot,
 ChevronRight,
 Code2,
 Cpu,
 Radar,
 Scale,
 ShieldAlert,
 Sparkles,
 TrendingDown,
 TrendingUp,
} from "lucide-react";
import CallChip from "@/components/CallChip";
import ThoughtLine from "@/components/ThoughtLine";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { useResearchReport, useScannerHits } from "@/lib/hooks";
import { inferMarketFromSymbol, MARKET_METAS, symbolMatchesMarket, useMarketScope, type MarketScopeId } from "@/lib/market";
import type { AIResearchRun } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
 AgentExecutionGraph,
 type AgentNodeId,
 type AgentNodeStatus,
 type AgentNodeSummary,
 type ReasoningStageFilter,
} from "./AgentExecutionGraph";
import {
 extractLiveStage,
 extractOrchestrationTrace,
 type LiveDebateTurn,
 type LiveToolCallItem,
} from "./ReasoningProcessPanel";

function toNodeStance(stance: string | undefined): AgentNodeSummary["stance"] {
 const s = (stance || "").toLowerCase();
 if (s.includes("bull") || s.includes("buy") || s.includes("long")) return "bullish";
 if (s.includes("bear") || s.includes("sell") || s.includes("short")) return "bearish";
 if (s.includes("cautious") || s.includes("risk")) return "cautious";
 if (s) return "neutral";
 return undefined;
}

const STAGE_SCRUBBER: Array<{
 id: ReasoningStageFilter;
 label: string;
 leadNode?: AgentNodeId;
}> = [
  { id: "all", label: "全部总览" },
  { id: "evidence", label: "① 四席取证", leadNode: "market" },
  { id: "debate", label: "② 多空交锋", leadNode: "bull" },
  { id: "verdict", label: "③ 主理裁决", leadNode: "judge" },
];

interface AIReasoningTheaterProps {
 runs: AIResearchRun[];
 activeRunId: number | null;
 busy: boolean;
 effort: string;
 debateRounds: number;
 riskRounds?: number;
 analysts: string[];
 activePrompt?: string;
 activeModel?: string;
 embedded?: boolean;
 onRefillPrompt?: (promptText: string) => void;
 onTriggerRun: (symbol: string, promptText?: string) => void;
 onExpandRun: (runId: number) => void;
}

const NODE_META: Record<
 AgentNodeId,
  { title: string; role: string; desc: string }
> = {
 market: {
 title: "行情与结构分析师",
 role: "Market Analyst · L0 Snapshot",
 desc: "读取目标周期 K 线、ATR 波动率分位、Order Block / FVG 结构位及全市场相对强弱位置。",
  },
 news: {
 title: "新闻热点 & RAG 检索官",
 role: "News & RAG Memory · L1 Catalyst",
 desc: "关联突发财报/公告/ETF 催化事件，并在本地历史研报 RAG 向量库匹配同类行情剧本。",
  },
 social: {
 title: "X 舆情与情绪席位",
 role: "Social Sentiment · L2 Crowd",
 desc: "采集社媒讨论热度、多空拥挤度斜率与情绪拐点，辨别散户追高 vs 聪明钱提前建仓。",
  },
 radar: {
 title: "5维识庄 & 防骗炮护卫",
 role: "Manipulation Guard · L3 Audit",
 desc: "调用 5 层操纵检测矩阵，审计是否存在插针猎杀止损、假突破流动性陷阱与极端费率挤压。",
  },
 bull: {
 title: "Bull 多头研究员",
 role: "Bull Case · Adversarial Round",
 desc: "综合动量、结构支撑与催化因素构造正向赔率假设，计算顺势盈亏比与加仓验证条件。",
  },
 bear: {
 title: "Bear 空头风控研究员",
 role: "Bear Thesis · Stress Challenge",
 desc: "逐条质疑多头假设，模拟流动性枯竭、相关性同步回撤与诱多砸盘下的最大止损敞口。",
  },
 judge: {
 title: "主理裁决官 Judge",
 role: "Arbiter · Multi-Round Synthesis",
 desc: "加权双方在多轮辩论后的置信证据，给出冷静、可证伪的评级（BUY / HOLD / SELL）与校准置信度。",
  },
 dsl: {
 title: "四层隔离研报 + DSL 输出",
 role: "Executable Draft · v2.5 Schema",
 desc: "严格隔离「客观事实 / 模型解读 / 交易含义 / 风险警示」，生成可直接导入策略工坊回测的 Rule DSL。",
  },
};

export function timeframeDisplay(run: AIResearchRun | null | undefined): string {
 const tf = run?.runtime_config?.timeframe;
 return typeof tf === "string" && tf ? tf : "1d";
}

export function AIReasoningTheater({
 runs,
 activeRunId,
 busy,
 effort,
 debateRounds,
 riskRounds = 1,
 analysts,
 activePrompt,
 activeModel,
 embedded = false,
 onRefillPrompt,
 onTriggerRun,
 onExpandRun,
}: AIReasoningTheaterProps) {
 const navigate = useNavigate();
 const { market, meta } = useMarketScope();
 const { data: hitsData } = useScannerHits(undefined, 8, market);

 const scopedRuns = useMemo(
    () =>
 [...runs]
        .filter((r) => market === "all" || symbolMatchesMarket(r.symbol, market))
        .sort((a, b) => b.id - a.id),
 [runs, market]
  );

 const focusedRun = useMemo(() => {
 if (activeRunId != null) {
 const found = runs.find((r) => r.id === activeRunId);
 if (found) return found;
    }
 return scopedRuns[0] ?? null;
  }, [runs, scopedRuns, activeRunId]);

 const isRunWorking =
 focusedRun?.status === "running" ||
 focusedRun?.status === "pending" ||
    (busy && !focusedRun);

 const { data: report } = useResearchReport(
 focusedRun && (focusedRun.status === "completed" || focusedRun.status === "degraded")
      ? focusedRun.id
      : null
  );

 const [selectedNodeId, setSelectedNodeId] = useState<AgentNodeId>("judge");
 const [stageFilter, setStageFilter] = useState<ReasoningStageFilter>("all");

 // Real backend telemetry (zero fake timers / setInterval)
 const liveStage = extractLiveStage(focusedRun);
 const traceObj = extractOrchestrationTrace(focusedRun);
 const realStage = (liveStage?.stage || (focusedRun?.status === "completed" ? "completed" : "")).toLowerCase();

 const realToolCalls: LiveToolCallItem[] = useMemo(() => {
 const fromTrace = Array.isArray(traceObj?.tool_calls) ? (traceObj.tool_calls as LiveToolCallItem[]) : [];
 const fromLive = Array.isArray(liveStage?.tool_calls) ? liveStage.tool_calls : [];
 return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
 }, [traceObj, liveStage]);

 const realBriefs: Record<string, { label?: string; content?: string }> = useMemo(() => {
 const fromTrace = (traceObj?.specialist_briefs && typeof traceObj.specialist_briefs === "object"
   ? traceObj.specialist_briefs : {}) as Record<string, { label?: string; content?: string }>;
 const fromLive = (liveStage?.specialist_briefs && typeof liveStage.specialist_briefs === "object"
   ? liveStage.specialist_briefs : {}) as Record<string, { label?: string; content?: string }>;
 return Object.keys(fromTrace).length >= Object.keys(fromLive).length ? fromTrace : fromLive;
 }, [traceObj, liveStage]);

 const realDebate: LiveDebateTurn[] = useMemo(() => {
 const fromTrace = Array.isArray(traceObj?.debate_transcript) ? (traceObj.debate_transcript as LiveDebateTurn[]) : [];
 const fromLive = Array.isArray(liveStage?.debate_transcript) ? liveStage.debate_transcript : [];
 return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
 }, [traceObj, liveStage]);

 const realTotalTokens = typeof traceObj?.total_tokens === "number" ? traceObj.total_tokens : null;
 const realLatencyMs = typeof traceObj?.total_latency_ms === "number" ? traceObj.total_latency_ms : null;

 // Auto-focus the currently executing real node as stages advance
 useEffect(() => {
 if (!isRunWorking) {
 if (focusedRun?.status === "completed") setSelectedNodeId("judge");
 return;
 }
 if (realStage === "gathering_tools" || realStage === "specialists_running") {
 setSelectedNodeId("market");
 } else if (realStage === "debate_bull") {
 setSelectedNodeId("bull");
 } else if (realStage === "debate_bear") {
 setSelectedNodeId("bear");
 } else if (realStage === "cio_judging") {
 setSelectedNodeId("judge");
 }
 }, [isRunWorking, focusedRun?.status, realStage]);

 const scopedHits = useMemo(
    () =>
      (hitsData?.items ?? []).filter(
        (h) => market === "all" || h.market_id === market || symbolMatchesMarket(h.symbol, market)
      ),
 [hitsData, market]
  );
 const topScannerHit = scopedHits[0];
 const activeSymbol = focusedRun?.symbol ?? topScannerHit?.symbol ?? meta.defaultSymbol;
 const focusMarketId: MarketScopeId =
 focusedRun?.asset_type && focusedRun.asset_type in MARKET_METAS
      ? (focusedRun.asset_type as MarketScopeId)
      : focusedRun?.symbol
      ? inferMarketFromSymbol(focusedRun.symbol)
      : market;
 const focusMeta = MARKET_METAS[focusMarketId] ?? meta;

 const opinions = useMemo(
    () => Object.entries(report?.agent_opinions ?? {}),
 [report]
  );
 const bullOp = opinions.find(
    ([role, op]) =>
 role.toLowerCase().includes("bull") ||
 String(op.stance).toLowerCase().includes("bull")
  );
 const bearOp = opinions.find(
    ([role, op]) =>
 role.toLowerCase().includes("bear") ||
 String(op.stance).toLowerCase().includes("bear")
  );

 const marketOp = opinions.find(([role]) => role.toLowerCase().includes("market"))?.[1];
 const newsOp = opinions.find(([role]) => role.toLowerCase().includes("news"))?.[1];
 const socialOp = opinions.find(([role]) => role.toLowerCase().includes("social"))?.[1];
 const fundOp = opinions.find(([role]) => role.toLowerCase().includes("fund"))?.[1];

 const resolvedPrompt =
 activePrompt ||
    (typeof focusedRun?.runtime_config?.user_prompt === "string" ? focusedRun.runtime_config.user_prompt : "");
 const resolvedModel =
 activeModel ||
    (typeof focusedRun?.runtime_config?.llm_provider === "string" ? focusedRun.runtime_config.llm_provider : "LLM");

 const confPct = report
    ? Math.round((report.confidence ?? 0) * 100)
    : Math.round((focusedRun?.confidence ?? 0) * 100);

 const nodeSummaries = useMemo<Record<AgentNodeId, AgentNodeSummary>>(() => {
 const isCompleted = !isRunWorking && focusedRun?.status === "completed";
 const isFailed = !isRunWorking && (focusedRun?.status === "failed" || focusedRun?.status === "degraded");
 const enabled = (key: string) => analysts.includes(key);

 const hasBriefs = Object.keys(realBriefs).length > 0;
 const bullTurn = realDebate.find((d) => d.speaker === "bull");
 const bearTurn = realDebate.find((d) => d.speaker === "bear");

 // Strictly driven by real backend stage transitions
 const resolveNode = (node: AgentNodeId, agentKey?: string): AgentNodeStatus => {
 if (agentKey && !enabled(agentKey)) return "muted";
 if (isFailed) return "error";
 if (isCompleted) return "done";
 if (!isRunWorking) return "standby";

 if (node === "market" || node === "news" || node === "social" || node === "radar") {
 if (hasBriefs || realStage === "debate_bull" || realStage === "debate_bear" || realStage === "cio_judging") {
 return "done";
 }
 return "running";
 }
 if (node === "bull") {
 if (bullTurn || realStage === "debate_bear" || realStage === "cio_judging") return "done";
 if (realStage === "debate_bull" || realStage === "adversarial_debate") return "running";
 return "standby";
 }
 if (node === "bear") {
 if (bearTurn || realStage === "cio_judging") return "done";
 if (realStage === "debate_bear") return "running";
 return "standby";
 }
 if (node === "judge" || node === "dsl") {
 if (realStage === "cio_judging") return "running";
 return "standby";
 }
 return "standby";
 };

 const findToolSummary = (...toolNames: string[]) =>
 realToolCalls.find((tc) => toolNames.includes(tc.tool))?.summary || "";

 const quantBriefText = realBriefs.quant?.content || "";
 const newsBriefText = realBriefs.news_macro?.content || "";
 const radarBriefText = realBriefs.radar_risk?.content || "";

 const verdictRating = isRunWorking ? "待裁决" : report?.rating || focusedRun?.rating || "WAIT";
 const verdictStance: AgentNodeSummary["stance"] =
 verdictRating === "Buy" || verdictRating === "Overweight"
        ? "bullish"
        : verdictRating === "Sell" || verdictRating === "Underweight"
        ? "bearish"
        : report
        ? "cautious"
        : undefined;

 return {
 market: {
 status: resolveNode("market", "market"),
 stance: toNodeStance(marketOp?.stance),
 confidence: marketOp?.confidence,
 metric:
 (quantBriefText || findToolSummary("get_crypto_derivatives_and_dex", "get_equity_fundamentals_and_flow", "get_price_and_technicals", "scan_industry_candidates", "scan_market_leaderboard") || marketOp?.reasoning || report?.facts?.[0] || `${activeSymbol} · 量化与估值取证`).slice(0, 62),
      },
 news: {
 status: resolveNode("news", "news"),
 stance: toNodeStance(newsOp?.stance),
 confidence: newsOp?.confidence,
 metric:
 (newsBriefText || findToolSummary("get_realtime_news", "search_rag_knowledge") || newsOp?.reasoning || `${focusMeta.shortLabel} 快讯公告与 RAG`).slice(0, 62),
      },
 social: {
 status: resolveNode("social", "social"),
 stance: toNodeStance(socialOp?.stance),
 confidence: socialOp?.confidence,
 metric: !enabled("social")
          ? "未勾选情绪席位"
          : (findToolSummary("get_sentiment_and_onchain", "scan_market_leaderboard") || socialOp?.reasoning || "大盘指数/恐慌贪婪与链上").slice(0, 62),
      },
 radar: {
 status: resolveNode("radar", "fundamentals"),
 stance: toNodeStance(fundOp?.stance) ?? (report?.risk_level === "high" || report?.risk_level === "extreme" ? "bearish" : undefined),
 confidence: fundOp?.confidence,
 metric:
 (radarBriefText || findToolSummary("get_manipulation_radar", "get_app_signals_and_scanner") || fundOp?.reasoning || "反操纵雷达与风控审计").slice(0, 62),
      },
 bull: {
 status: resolveNode("bull"),
 stance: "bullish",
 confidence: bullOp?.[1]?.confidence,
 metric:
 (bullTurn?.content || bullOp?.[1]?.reasoning || (realStage === "debate_bull" ? "多头研究员正在立论…" : "等待分析师简报汇总")).slice(0, 62),
      },
 bear: {
 status: resolveNode("bear"),
 stance: "bearish",
 confidence: bearOp?.[1]?.confidence,
 metric:
 (bearTurn?.content || bearOp?.[1]?.reasoning || (realStage === "debate_bear" ? "空头质证官正在事前验尸…" : "等待多头立论后反驳")).slice(0, 62),
      },
 judge: {
 status: resolveNode("judge"),
 stance: verdictStance,
 confidence: report?.confidence ?? focusedRun?.confidence ?? undefined,
 metric: isRunWorking
          ? (realStage === "cio_judging" ? "CIO 正在综合证据与辩论裁决…" : "等待多空交锋收敛")
          : isCompleted
          ? `${verdictRating} · ${(report?.summary || "").slice(0, 44)}`
          : `${debateRounds} 轮对抗辩论综合仲裁`,
      },
 dsl: {
 status: resolveNode("dsl"),
 stance: verdictStance,
 confidence: report?.confidence,
 metric: isRunWorking
          ? "等待 CIO 终裁后生成四层研报…"
          : report?.trading_implication?.slice(0, 56) ||
            (report?.direction ? `方向 ${report.direction.toUpperCase()} · 可转为策略规则` : "四层隔离研报 & 策略规则草案"),
      },
    };
  }, [
 focusedRun,
 analysts,
 isRunWorking,
 realStage,
 realToolCalls,
 realBriefs,
 realDebate,
 marketOp,
 newsOp,
 socialOp,
 fundOp,
 bullOp,
 bearOp,
 report,
 activeSymbol,
 focusMeta.shortLabel,
 debateRounds,
 ]);

 const traceSteps = useMemo(() => {
 if (isRunWorking) {
 const lines: string[] = [];
 if (liveStage?.detail) lines.push(`[实时进度] ${liveStage.detail}`);
 if (realToolCalls.length > 0) {
 lines.push(`[工具账本] 已入账 ${realToolCalls.length} 条真实证据：${realToolCalls.slice(0, 3).map((t) => `${t.evidence_id} ${t.tool}(${t.latency_ms}ms)`).join(" · ")}`);
 }
 if (Object.keys(realBriefs).length > 0) {
 lines.push(`[专精简报] ${Object.keys(realBriefs).length} 席分析师已完成独立取证简报`);
 }
 if (realDebate.length > 0) {
 lines.push(`[对抗辩论] 已完成 ${realDebate.length} 轮真实发言（${realDebate.map((d) => d.label).join(" → ")}）`);
 }
 return lines.length > 0 ? lines : [`[等待后端响应] 已提交 ${activeSymbol} (${resolvedModel})，等待实盘工具返回…`];
    }
 if (report) {
 return [
        `[真实账本] 共调用 ${realToolCalls.length} 个实盘工具${realLatencyMs ? ` · 总耗时 ${(realLatencyMs / 1000).toFixed(1)}s` : ""}${realTotalTokens ? ` · 消耗 ${realTotalTokens.toLocaleString()} tokens` : ""}`,
        `[对抗实录] ${Object.keys(realBriefs).length} 席专精简报 + ${realDebate.length} 轮真实多空交锋`,
        `[风控裁决] 评级 ${report.rating} · 置信 ${confPct}% · 风险等级 ${report.risk_level}`,
 ];
    }
 return [
      `DAG 执行图已就绪：所有节点状态与右侧详情均直连后端真实工具账本与辩论实录（无假动画）。`,
 ];
  }, [isRunWorking, liveStage?.detail, realToolCalls, realBriefs, realDebate, activeSymbol, resolvedModel, report, realLatencyMs, realTotalTokens, confPct]);

 const selectedNodeToolCalls = useMemo(() => {
 const map: Record<AgentNodeId, string[]> = {
 market: ["get_price_and_technicals", "get_crypto_derivatives_and_dex", "get_equity_fundamentals_and_flow", "get_factor_lab_scores", "scan_industry_candidates"],
 news: ["get_realtime_news", "search_rag_knowledge"],
 social: ["get_sentiment_and_onchain", "scan_market_leaderboard"],
 radar: ["get_manipulation_radar", "get_app_signals_and_scanner", "recall_past_decisions"],
 bull: [],
 bear: [],
 judge: [],
 dsl: [],
 };
 const allowed = map[selectedNodeId] || [];
 return realToolCalls.filter((tc) => allowed.includes(tc.tool));
 }, [selectedNodeId, realToolCalls]);

 const selectedDetailText = useMemo(() => {
 if (focusedRun?.status === "failed" || focusedRun?.status === "degraded") {
 return (
 report?.summary ||
 focusedRun?.error_message ||
 focusedRun?.final_decision ||
        `Run #${focusedRun.id} 推演异常，请检查模型配置或重试。`
      );
    }
 const bullTranscript = realDebate.filter((d) => d.speaker === "bull").map((d) => `【第${d.round}轮】${d.content}`).join("\n\n");
 const bearTranscript = realDebate.filter((d) => d.speaker === "bear").map((d) => `【第${d.round}轮】${d.content}`).join("\n\n");

 switch (selectedNodeId) {
 case "market":
 return realBriefs.quant?.content || marketOp?.reasoning || (isRunWorking ? "正在并行采集实盘行情、基本面估值与因子指标…" : report?.facts?.join("；") || "暂无量化节点产出");
 case "news":
 return realBriefs.news_macro?.content || newsOp?.reasoning || (isRunWorking ? "正在抓取东方财富7×24快讯、上市公司公告与 RAG 知识库…" : report?.evidence?.[0] || "暂无新闻公告节点产出");
 case "social":
 return socialOp?.reasoning || selectedNodeToolCalls.map((t) => `[${t.evidence_id}] ${t.summary}`).join("\n") || (isRunWorking ? "正在拉取大盘指数情绪 / 恐慌贪婪指数与链上数据…" : "暂无情绪节点独立文本");
 case "radar":
 return realBriefs.radar_risk?.content || fundOp?.reasoning || report?.risk_warning || (isRunWorking ? "正在审计反操纵雷达、信号冲突与历史决策记忆…" : "暂无风控节点产出");
 case "bull":
 return bullTranscript || bullOp?.[1]?.reasoning || (isRunWorking ? (realStage === "debate_bull" ? "Bull 多头研究员正在基于 [E#] 证据构建核心机会论点…" : "等待前序分析师简报完成后进入多头立论") : "暂无多头辩论记录");
 case "bear":
 return bearTranscript || bearOp?.[1]?.reasoning || (isRunWorking ? (realStage === "debate_bear" ? "Bear 空头质证官正在逐条拆解多头漏洞并做事前验尸…" : "等待多头立论完成后进入反方质证") : "暂无空头反驳记录");
 case "judge":
 return report?.summary || report?.model_interpretation || focusedRun?.final_decision || (isRunWorking ? (realStage === "cio_judging" ? "投委会主席正在综合全部证据账本与多空实录输出最终结构化裁决…" : "等待多空辩论收敛后进入终裁") : "暂无终裁结论");
 case "dsl":
 return report?.trading_implication || report?.strategy_impact || (isRunWorking ? "将在 CIO 终裁完成后生成可执行策略含义与回测草案…" : "暂无策略操作含义");
    }
  }, [
 isRunWorking,
 realStage,
 realBriefs,
 realDebate,
 selectedNodeToolCalls,
 focusedRun,
 selectedNodeId,
 marketOp,
 newsOp,
 socialOp,
 fundOp,
 report,
 bullOp,
 bearOp,
 ]);

 const selectedMeta = NODE_META[selectedNodeId];

 return (
    <VoltCard className="overflow-hidden border-accent/25 bg-card p-5">
      {!embedded && (
        <>
          {/* Top Status Strip — Unified Mission Header */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3.5">
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2.5">
              <span
 className={cn(
                  "inline-flex h-2 w-2 shrink-0 rounded-full",
 isRunWorking
                    ? "bg-accent"
                    : focusedRun?.status === "completed"
                    ? "bg-bull"
                    : focusedRun?.status === "failed" || focusedRun?.status === "degraded"
                    ? "bg-bear"
                    : "bg-info"
                )}
              />
              <span className="font-mono text-[11px] font-bold uppercase tracking-[0.1em] text-text">
 Multi-Agent 拓扑推理工作区
              </span>
              <span className="rounded-md border border-accent/30 bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                {focusedRun ? `#${focusedRun.id} · ` : ""}
                {activeSymbol} · {resolvedModel}
              </span>
              <span className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
                {effort} · 对抗{debateRounds}轮 · 风控{riskRounds}轮
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {!isRunWorking && resolvedPrompt && onRefillPrompt && (
                <button
 type="button"
 onClick={() => onRefillPrompt(resolvedPrompt)}
 className="rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-text-2 transition hover:border-accent/45 hover:text-accent-text"
                >
                  填回问题重跑
                </button>
              )}
              {topScannerHit && (
                <button
 type="button"
 disabled={busy}
 onClick={() =>
 onTriggerRun(
 topScannerHit.symbol,
                      `@${topScannerHit.symbol} 雷达发现 ${topScannerHit.tags?.[0] || topScannerHit.preset_id || "全市场异动"} (放量 ${topScannerHit.volume_ratio.toFixed(1)}x)，请评估 4H 突破持续性与回测可行性`
                    )
                  }
 className="inline-flex items-center gap-1.5 rounded-lg border border-bull/35 bg-bull-soft px-3 py-1.5 font-mono text-[11px] font-semibold text-bull transition hover:bg-bull/20 disabled:opacity-50"
                >
                  <Radar className="size-3.5" />
                  辩论雷达Top ({topScannerHit.symbol})
                </button>
              )}
              <VoltButton
 size="sm"
 variant="primary"
 disabled={busy}
 onClick={() =>
 onTriggerRun(
 activeSymbol,
                    `@${activeSymbol} 基于 ${meta.label} 规则与当前结构，启动多 Agent 交叉辩论并输出 DSL 策略`
                  )
                }
              >
                <Sparkles className="size-3.5" />
                立即推演 {activeSymbol}
              </VoltButton>
            </div>
          </div>

          {/* Unified Active Mission Question + Single Master Progress Strip */}
          <div className="mt-3.5 space-y-2 rounded-xl border border-border bg-surface px-4 py-3">
            {resolvedPrompt && (
              <div className="flex items-baseline gap-2 border-b border-border pb-2 text-xs">
                <span className="shrink-0 font-mono text-[11px] uppercase tracking-[0.06em] text-accent-text">
                  研究议题
                </span>
                <span className="min-w-0 flex-1 text-text">{resolvedPrompt}</span>
              </div>
            )}
            <ThoughtLine
 working={isRunWorking}
 label={`多智能体协同推演中 · ${activeSymbol} (${resolvedModel} · ${analysts.length} 席取证 + ${debateRounds} 轮对抗)…`}
 doneLabel={
 focusedRun
                  ? focusedRun.status === "failed" || focusedRun.status === "degraded"
                    ? `推演异常 #${focusedRun.id} ${focusedRun.symbol}（模型返回降级或失败）`
                    : `已完成 #${focusedRun.id} ${focusedRun.symbol} 多智能体 DAG 推理`
                  : "Multi-Agent DAG 拓扑链路就绪"
              }
 steps={traceSteps}
 collapseOnSettle={false}
 color="var(--text)"
 glyphColor="var(--accent)"
 fontSize={13}
 showTimer
            />
          </div>
        </>
      )}

      {/* Main 12-Col Layout: 7-Col @xyflow/react DAG + 5-Col Synchronized Agent Inspector */}
      <div className={cn("grid grid-cols-1 gap-4 xl:grid-cols-12", !embedded && "mt-3.5")}>
        <div className="space-y-2.5 xl:col-span-7">
          {/* Interactive Reasoning Stage Scrubber */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface px-3 py-2">
            <span className="font-mono text-[11px] text-text-2">
              推演阶段焦点（点击节点或切换阶段高亮因果数据流）：
            </span>
            <div className="flex flex-wrap items-center gap-1 font-mono text-[11px]">
              {STAGE_SCRUBBER.map((st) => {
 const active = stageFilter === st.id;
 return (
                  <button
 key={st.id}
 type="button"
 onClick={() => {
 setStageFilter(st.id);
 if (st.leadNode) setSelectedNodeId(st.leadNode);
                    }}
 className={cn(
                      "rounded-md px-2.5 py-1 transition",
 active
                        ? "volt-nav-active bg-nav-sel font-semibold text-on-nav-sel"
                        : "border border-border bg-card text-text-2 hover:border-border-hover hover:text-text"
                    )}
                  >
                    {st.label}
                  </button>
                );
              })}
            </div>
          </div>

          <AgentExecutionGraph
 selectedNodeId={selectedNodeId}
 onSelectNode={setSelectedNodeId}
 nodeSummaries={nodeSummaries}
 stageFilter={stageFilter}
          />
          <div className="flex flex-wrap items-center justify-between gap-2 px-1 font-mono text-[11px] text-text-2">
            <span className="flex items-center gap-1.5">
              <Cpu className="size-3.5 text-accent-text" />
              真实工具调用账本（{realToolCalls.length} 条）：
            </span>
            <div className="flex flex-wrap gap-1.5">
              {realToolCalls.length > 0 ? (
                realToolCalls.slice(0, 6).map((tc) => (
                  <CallChip
 key={`${tc.evidence_id}-${tc.tool}`}
 icon="terminal"
 name={`${tc.evidence_id} ${tc.tool}`}
 argument={`${tc.latency_ms}ms`}
 status="done"
 expectedMs={tc.latency_ms}
 showTimer={false}
 size={24}
 surfaceColor="var(--surface)"
 color="var(--text-2)"
                  />
                ))
              ) : (
                <span className="text-[11px] text-text-3">
                  {isRunWorking ? "正在并发调用实盘行情/公告/因子工具…" : "发起推演后将展示每次真实工具调用与耗时"}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Synchronized Right 5-Col Agent Inspector */}
        <div className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-surface p-4 xl:col-span-5">
          <div className="space-y-3">
            <div className="flex items-start justify-between gap-2 border-b border-border pb-3">
              <div>
                <div className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.08em] text-accent-text">
                  <Bot className="size-3.5" />
 NODE INSPECTOR · 节点详情检验
                </div>
                <div className="mt-1 font-display text-[17px] font-bold text-text">
                  {selectedMeta.title}
                </div>
                <div className="font-mono text-[11px] text-text-2">
                  {selectedMeta.role}
                </div>
              </div>
              <span className="rounded-md border border-border bg-card px-2.5 py-1 font-mono text-[11px] font-semibold text-text-2">
                {nodeSummaries[selectedNodeId].status === "done"
                  ? "已产出结论"
                  : nodeSummaries[selectedNodeId].status === "running"
                  ? "当前阶段"
                  : isRunWorking
                  ? "待上游汇总"
                  : nodeSummaries[selectedNodeId].status === "error"
                  ? "推演异常"
                  : nodeSummaries[selectedNodeId].status === "muted"
                  ? "席位未启用"
                  : "待命就绪"}
              </span>
            </div>

            <div className="rounded-xl border border-border bg-card p-3.5">
              <div className="mb-1.5 flex items-center justify-between gap-1.5 font-mono text-[11px] uppercase tracking-[0.08em] text-text-2">
                <span className="flex items-center gap-1.5">
                  <Activity className="size-3.5 text-accent-text" />
                  当前节点真实推演输出
                </span>
                {realTotalTokens != null && (
                  <span className="text-[10.5px] text-text-3">
                    {realTotalTokens.toLocaleString()} tok
                    {realLatencyMs ? ` · ${(realLatencyMs / 1000).toFixed(1)}s` : ""}
                  </span>
                )}
              </div>
              <div className="max-h-[220px] min-h-[72px] overflow-y-auto whitespace-pre-wrap text-[12.5px] leading-relaxed text-text">
                {selectedDetailText}
              </div>
              {selectedNodeToolCalls.length > 0 && (
                <div className="mt-2.5 space-y-1.5 border-t border-border pt-2.5">
                  <div className="font-mono text-[10.5px] font-semibold text-text-3">
                    该节点调用的实盘证据：
                  </div>
                  {selectedNodeToolCalls.map((tc) => (
                    <div key={`${tc.evidence_id}-${tc.tool}`} className="rounded-md border border-border bg-surface px-2.5 py-1.5 text-[11px] text-text-2">
                      <span className="mr-1.5 font-mono font-bold text-bull">[{tc.evidence_id}]</span>
                      <span className="mr-1.5 font-mono text-text-3">{tc.tool} ({tc.latency_ms}ms)</span>
                      <span>{tc.summary}</span>
                    </div>
                  ))}
                </div>
              )}
              <p className="mt-2.5 border-t border-border pt-2 text-[11px] leading-snug text-text-3">
                {selectedMeta.desc}
              </p>
            </div>

            {/* Compact Dual Stance Strip */}
            <div className="grid grid-cols-2 gap-2">
              <button
 type="button"
 onClick={() => setSelectedNodeId("bull")}
 className={cn(
                  "rounded-lg border p-2.5 text-left transition",
 selectedNodeId === "bull"
                    ? "border-bull/60 bg-bull-soft/75"
                    : "border-bull/25 bg-card hover:border-bull/50"
                )}
              >
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold text-bull">
                  <span className="flex items-center gap-1">
                    <TrendingUp className="size-3" /> BULL 多头
                  </span>
                  <span>
                    {bullOp ? `${Math.round((bullOp[1].confidence ?? 0.65) * 100)}%` : "WAIT"}
                  </span>
                </div>
                <div className="mt-1 truncate text-[11px] text-text-2">
                  {bullOp?.[1]?.reasoning || "顺势突破与赔率评估"}
                </div>
              </button>

              <button
 type="button"
 onClick={() => setSelectedNodeId("bear")}
 className={cn(
                  "rounded-lg border p-2.5 text-left transition",
 selectedNodeId === "bear"
                    ? "border-bear/60 bg-bear-soft/75"
                    : "border-bear/25 bg-card hover:border-bear/50"
                )}
              >
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold text-bear">
                  <span className="flex items-center gap-1">
                    <TrendingDown className="size-3" /> BEAR 空头
                  </span>
                  <span>
                    {bearOp ? `${Math.round((bearOp[1].confidence ?? 0.55) * 100)}%` : "GUARD"}
                  </span>
                </div>
                <div className="mt-1 truncate text-[11px] text-text-2">
                  {bearOp?.[1]?.reasoning || "回撤边界与骗炮质疑"}
                </div>
              </button>
            </div>
          </div>

          {/* Verdict & Action Footer */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/25 bg-card p-3">
            <div className="flex items-center gap-3">
              <div className="flex size-14 flex-col items-center justify-center rounded-xl border border-border bg-surface">
                <span className="tnum font-display text-lg font-bold text-text">
                  {isRunWorking ? "…" : `${confPct}%`}
                </span>
                <span className="font-mono text-[11px] text-text-3">置信</span>
              </div>
              <div>
                <div className="flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.06em] text-text-2">
                  <Scale className="size-3 text-accent-text" /> 最终仲裁
                </div>
                <div className="mt-0.5 font-display text-[17px] font-bold text-accent-text">
                  {isRunWorking ? "等待裁决" : report?.rating || focusedRun?.rating || "STANDBY"}
                </div>
                <div className="font-mono text-[11px] text-text-2">
                  {focusedRun ? `Run #${focusedRun.id} · ${focusedRun.symbol} (${resolvedModel})` : `待推演 · ${activeSymbol}`}
                </div>
              </div>
            </div>

            {!embedded && (
              <div className="flex flex-col gap-1.5">
                {focusedRun && (focusedRun.status === "completed" || focusedRun.status === "degraded") && (
                  <VoltButton size="sm" variant="primary" onClick={() => onExpandRun(focusedRun.id)}>
                    展开四层研报 <ChevronRight className="size-3.5" />
                  </VoltButton>
                )}
                <VoltButton
 size="sm"
 variant="secondary"
 onClick={() => navigate(`/factory?keyword=${encodeURIComponent(activeSymbol)}`)}
                >
                  <Code2 className="size-3.5" /> 前往策略工坊
                </VoltButton>
              </div>
            )}
          </div>

          <div className="flex items-center justify-between text-[11px] text-text-3">
            <span>AI 输出严格隔离事实与观点，需人工核验后入仓</span>
            <ShieldAlert className="size-3.5" />
          </div>
        </div>
      </div>
    </VoltCard>
  );
}
