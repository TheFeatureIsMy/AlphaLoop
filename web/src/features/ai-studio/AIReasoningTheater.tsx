import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowRight,
  Bot,
  CheckCircle2,
  Cpu,
  Database,
  Loader2,
  Scale,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { VoltButton } from "@/components/shell/VoltButton";
import { useResearchReport } from "@/lib/hooks";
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
  mapBackendStageToStep,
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
  { id: "all", label: "全部链路" },
  { id: "evidence", label: "① 取证与专精", leadNode: "quant" },
  { id: "debate", label: "② 多空交锋", leadNode: "bull" },
  { id: "verdict", label: "③ CIO 终裁", leadNode: "judge" },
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
  elapsedSec?: number;
  onRefillPrompt?: (promptText: string) => void;
  onTriggerRun: (symbol: string, promptText?: string) => void;
  onExpandRun: (runId: number) => void;
}

const NODE_META: Record<AgentNodeId, { title: string; role: string; desc: string }> = {
  tools: {
    title: "共享实盘取证总线",
    role: "Stage 1A · Deduplicated Real-Time Evidence",
    desc: "按目标市场与资产类型去重并行调用专属实盘工具，为所有席位提供统一 [E#] 证据基线。",
  },
  quant: {
    title: "量化结构与衍生品分析师",
    role: "Stage 1B · Quant & Microstructure",
    desc: "拆解趋势均线、RSI/波动率/VaR、Alpha158/Hurst 体制以及加密永续费率/DEX主池或股票估值指标。",
  },
  news_macro: {
    title: "项目情报与催化分析师",
    role: "Stage 1B · Project Profile & Catalyst",
    desc: "拉取项目/公司定位、代币经济或主营赛道、定向催化新闻、市场情绪与高相关私有知识库。",
  },
  radar_risk: {
    title: "风控与识庄审计官",
    role: "Stage 1B · Anti-Manipulation & Risk",
    desc: "计算实时 0–100 操纵与过热风险分、审查信号中心多空冲突与核心尾部亏损路径。",
  },
  bull: {
    title: "Bull 多头研究员",
    role: "Stage 2 · Adversarial Bull Case",
    desc: "基于共享 [E#] 证据构建最强顺势与赔率立论，给出入场确认与目标假设。",
  },
  bear: {
    title: "Bear 空头反证官",
    role: "Stage 2 · Devil's Advocate & Pre-Mortem",
    desc: "针对多头原文逐条拆解漏洞，执行事前验尸并定位最可能的 20% 亏损路径与证伪红线。",
  },
  judge: {
    title: "CIO 终裁与交易计划",
    role: "Stage 3 · Buy-Side Investment Committee",
    desc: "综合全量结构化指标与多空实录，输出带具体价位标尺、三情景推演与仓位纪律的机构研报。",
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
  debateRounds,
  analysts,
  activeModel,
  elapsedSec,
  onExpandRun,
}: AIReasoningTheaterProps) {
  const { market, meta } = useMarketScope();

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

  const [selectedNodeId, setSelectedNodeId] = useState<AgentNodeId>("tools");
  const [stageFilter, setStageFilter] = useState<ReasoningStageFilter>("all");
  const [railTab, setRailTab] = useState<"stream" | "node" | "debate">("stream");

  const liveStage = extractLiveStage(focusedRun);
  const traceObj = extractOrchestrationTrace(focusedRun);
  const realStage = (liveStage?.stage || (focusedRun?.status === "completed" ? "completed" : "")).toLowerCase();
  const activeStepNum = mapBackendStageToStep(liveStage?.stage, focusedRun?.status);

  const realToolCalls: LiveToolCallItem[] = useMemo(() => {
    const fromTrace = Array.isArray(traceObj?.tool_calls) ? (traceObj.tool_calls as LiveToolCallItem[]) : [];
    const fromLive = Array.isArray(liveStage?.tool_calls) ? liveStage.tool_calls : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [traceObj, liveStage]);

  const realBriefs: Record<string, { label?: string; content?: string }> = useMemo(() => {
    const fromTrace = (traceObj?.specialist_briefs && typeof traceObj.specialist_briefs === "object"
      ? traceObj.specialist_briefs
      : {}) as Record<string, { label?: string; content?: string }>;
    const fromLive = (liveStage?.specialist_briefs && typeof liveStage.specialist_briefs === "object"
      ? liveStage.specialist_briefs
      : {}) as Record<string, { label?: string; content?: string }>;
    return Object.keys(fromTrace).length >= Object.keys(fromLive).length ? fromTrace : fromLive;
  }, [traceObj, liveStage]);

  const realDebate: LiveDebateTurn[] = useMemo(() => {
    const fromTrace = Array.isArray(traceObj?.debate_transcript) ? (traceObj.debate_transcript as LiveDebateTurn[]) : [];
    const fromLive = Array.isArray(liveStage?.debate_transcript) ? liveStage.debate_transcript : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [traceObj, liveStage]);

  const appliedSkills: string[] = useMemo(() => {
    const fromTrace = Array.isArray(traceObj?.skills_applied) ? (traceObj.skills_applied as string[]) : [];
    const fromLive = Array.isArray(liveStage?.skills_applied) ? liveStage.skills_applied : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [traceObj, liveStage]);

  const marketProfileLabel =
    liveStage?.market_profile ||
    (typeof traceObj?.market_profile === "string" ? traceObj.market_profile : "") ||
    "";

  const researchTrack =
    liveStage?.research_track ||
    (typeof traceObj?.research_track === "string" ? traceObj.research_track : "") ||
    "";
  const isFundamentalTrack = researchTrack === "fundamental_deep";

  const plannedQueries: string[] = useMemo(() => {
    const fromTrace = Array.isArray(traceObj?.planned_queries) ? (traceObj.planned_queries as string[]) : [];
    const fromLive = Array.isArray(liveStage?.planned_queries) ? liveStage.planned_queries : [];
    return fromTrace.length >= fromLive.length ? fromTrace : fromLive;
  }, [traceObj, liveStage]);

  const realTotalTokens = typeof traceObj?.total_tokens === "number" ? traceObj.total_tokens : null;
  const realLatencyMs = typeof traceObj?.total_latency_ms === "number" ? traceObj.total_latency_ms : null;

  useEffect(() => {
    if (!isRunWorking) {
      if (focusedRun?.status === "completed") setSelectedNodeId("judge");
      return;
    }
    setRailTab("stream");
    if (realStage === "fetching_market" || realStage === "gathering_tools") {
      setSelectedNodeId("tools");
    } else if (realStage === "specialists_running") {
      setSelectedNodeId("quant");
    } else if (realStage === "debate_bull") {
      setSelectedNodeId("bull");
    } else if (realStage === "debate_bear") {
      setSelectedNodeId("bear");
    } else if (realStage === "cio_judging") {
      setSelectedNodeId("judge");
    }
  }, [isRunWorking, focusedRun?.status, realStage]);

  const activeSymbol = focusedRun?.symbol ?? meta.defaultSymbol;
  const focusMarketId: MarketScopeId =
    focusedRun?.asset_type && focusedRun.asset_type in MARKET_METAS
      ? (focusedRun.asset_type as MarketScopeId)
      : focusedRun?.symbol
      ? inferMarketFromSymbol(focusedRun.symbol)
      : market;
  const focusMeta = MARKET_METAS[focusMarketId] ?? meta;

  const opinions = useMemo(() => Object.entries(report?.agent_opinions ?? {}), [report]);
  const quantOp = opinions.find(([r]) => r === "financial_analyst" || r === "quant" || r.includes("market"))?.[1];
  const newsOp = opinions.find(([r]) => r === "field_researcher" || r === "catalyst_tracer" || r === "news_macro" || r.includes("news"))?.[1];
  const radarOp = opinions.find(([r]) => r === "valuation_moat" || r === "radar_risk" || r.includes("fund") || r.includes("risk"))?.[1];
  const bullOp = opinions.find(([r, op]) => r.includes("bull") || String(op.stance).toLowerCase().includes("bull"));
  const bearOp = opinions.find(([r, op]) => r.includes("bear") || String(op.stance).toLowerCase().includes("bear"));

  const confPct = report
    ? Math.round((report.confidence ?? 0) * 100)
    : Math.round((focusedRun?.confidence ?? 0) * 100);

  const nodeSummaries = useMemo<Record<AgentNodeId, AgentNodeSummary>>(() => {
    const isCompleted = !isRunWorking && focusedRun?.status === "completed";
    const isFailed = !isRunWorking && (focusedRun?.status === "failed" || focusedRun?.status === "degraded");
    const isCancelled = !isRunWorking && focusedRun?.status === "cancelled";

    const hasTools = realToolCalls.length > 0;
    const hasBriefs = Object.keys(realBriefs).length > 0;
    const bullTurn = realDebate.find((d) => d.speaker === "bull");
    const bearTurn = realDebate.find((d) => d.speaker === "bear");

    const resolveNode = (node: AgentNodeId): AgentNodeStatus => {
      if (isCancelled) return "muted";
      if (isFailed) return "error";
      if (isCompleted) return "done";
      if (!isRunWorking) return "standby";

      if (node === "tools") {
        if (hasTools || realStage !== "fetching_market" && realStage !== "gathering_tools") return "done";
        return "running";
      }
      if (node === "quant" || node === "news_macro" || node === "radar_risk") {
        if (hasBriefs || realStage === "debate_bull" || realStage === "debate_bear" || realStage === "cio_judging") {
          return "done";
        }
        if (realStage === "specialists_running") return "running";
        return "standby";
      }
      if (node === "bull") {
        if (bullTurn || realStage === "debate_bear" || realStage === "cio_judging") return "done";
        if (realStage === "debate_bull") return "running";
        return "standby";
      }
      if (node === "bear") {
        if (bearTurn || realStage === "cio_judging") return "done";
        if (realStage === "debate_bear") return "running";
        return "standby";
      }
      if (node === "judge") {
        if (realStage === "cio_judging") return "running";
        return "standby";
      }
      return "standby";
    };

    const findToolSummary = (...names: string[]) =>
      realToolCalls.find((tc) => names.includes(tc.tool))?.summary || "";

    const verdictRating = isRunWorking ? "推演中" : report?.rating || focusedRun?.rating || "WAIT";
    const verdictStance: AgentNodeSummary["stance"] =
      verdictRating === "Buy" || verdictRating === "Overweight"
        ? "bullish"
        : verdictRating === "Sell" || verdictRating === "Underweight"
        ? "bearish"
        : report
        ? "cautious"
        : undefined;

    return {
      tools: {
        status: resolveNode("tools"),
        metric:
          realToolCalls.length > 0
            ? `已去重采集 ${realToolCalls.length} 条实盘证据 (${appliedSkills.join(" · ") || focusMeta.shortLabel})`
            : `并发路由 ${marketProfileLabel || focusMeta.shortLabel} 专属实盘工具…`,
      },
      quant: {
        status: resolveNode("quant"),
        stance: toNodeStance(quantOp?.stance),
        confidence: quantOp?.confidence,
        metric: (
          realBriefs.financial_analyst?.content ||
          realBriefs.quant?.content ||
          findToolSummary("get_financial_statements", "get_brokerage_consensus", "get_crypto_derivatives_and_dex", "get_price_and_technicals", "get_equity_fundamentals_and_flow") ||
          quantOp?.reasoning ||
          (isFundamentalTrack ? `${activeSymbol} 多季财报、主营毛利与下季业绩推演` : `${activeSymbol} 量价、衍生品/估值与续航结构`)
        ).slice(0, 62),
      },
      news_macro: {
        status: resolveNode("news_macro"),
        stance: toNodeStance(newsOp?.stance),
        confidence: newsOp?.confidence,
        metric: (
          realBriefs.field_researcher?.content ||
          realBriefs.catalyst_tracer?.content ||
          realBriefs.news_macro?.content ||
          findToolSummary("web_investigate_search", "fetch_company_official_site", "get_asset_profile_and_news", "get_realtime_news") ||
          newsOp?.reasoning ||
          (isFundamentalTrack ? "官网动态、订单、建厂产能与销售渠道调研" : "涨跌根因溯源与消息面催化半衰期评估")
        ).slice(0, 62),
      },
      radar_risk: {
        status: resolveNode("radar_risk"),
        stance:
          toNodeStance(radarOp?.stance) ??
          (report?.risk_level === "high" || report?.risk_level === "extreme" ? "bearish" : undefined),
        confidence: radarOp?.confidence,
        metric: (
          realBriefs.valuation_moat?.content ||
          realBriefs.radar_risk?.content ||
          findToolSummary("get_manipulation_radar", "get_app_signals_and_scanner", "recall_past_decisions") ||
          radarOp?.reasoning ||
          (isFundamentalTrack ? "商业护城河、公司治理与长期安全边际审计" : "90期K线识庄、派发痕迹与下跌是否止住判定")
        ).slice(0, 62),
      },
      bull: {
        status: resolveNode("bull"),
        stance: "bullish",
        confidence: bullOp?.[1]?.confidence,
        metric: (
          bullTurn?.content ||
          bullOp?.[1]?.reasoning ||
          (realStage === "debate_bull" ? "Bull 正在基于共享证据立论…" : "等待三席专精简报汇总")
        ).slice(0, 62),
      },
      bear: {
        status: resolveNode("bear"),
        stance: "bearish",
        confidence: bearOp?.[1]?.confidence,
        metric: (
          bearTurn?.content ||
          bearOp?.[1]?.reasoning ||
          (realStage === "debate_bear" ? "Bear 正在逐条质证与事前验尸…" : "等待多头立论后反驳")
        ).slice(0, 62),
      },
      judge: {
        status: resolveNode("judge"),
        stance: verdictStance,
        confidence: report?.confidence ?? focusedRun?.confidence ?? undefined,
        metric: isRunWorking
          ? realStage === "cio_judging"
            ? "CIO 正在生成交易计划与三情景推演…"
            : `等待 ${debateRounds} 轮多空辩论收敛`
          : isCompleted
          ? `${verdictRating} · ${(report?.summary || "").slice(0, 44)}`
          : "投委会最终裁决与可执行计划",
      },
    };
  }, [
    focusedRun,
    isRunWorking,
    realStage,
    realToolCalls,
    realBriefs,
    realDebate,
    appliedSkills,
    marketProfileLabel,
    quantOp,
    newsOp,
    radarOp,
    bullOp,
    bearOp,
    report,
    activeSymbol,
    focusMeta.shortLabel,
    debateRounds,
  ]);

  const selectedNodeToolCalls = useMemo(() => {
    if (selectedNodeId === "tools") return realToolCalls;
    const map: Record<AgentNodeId, string[]> = {
      tools: [],
      quant: [
        "get_financial_statements",
        "get_brokerage_consensus",
        "get_price_and_technicals",
        "get_crypto_derivatives_and_dex",
        "get_equity_fundamentals_and_flow",
        "get_factor_lab_scores",
        "scan_market_leaderboard",
      ],
      news_macro: [
        "web_investigate_search",
        "fetch_company_official_site",
        "scan_industry_candidates",
        "get_asset_profile_and_news",
        "get_realtime_news",
        "get_sentiment_and_onchain",
        "search_rag_knowledge",
      ],
      radar_risk: ["get_manipulation_radar", "get_app_signals_and_scanner", "recall_past_decisions", "get_price_and_technicals"],
      bull: [],
      bear: [],
      judge: [],
    };
    const allowed = map[selectedNodeId] || [];
    return realToolCalls.filter((tc) => allowed.includes(tc.tool));
  }, [selectedNodeId, realToolCalls]);

  const selectedDetailText = useMemo(() => {
    if (focusedRun?.status === "failed" || focusedRun?.status === "degraded") {
      return report?.summary || focusedRun?.error_message || "推演异常，请检查模型配置后重试。";
    }
    if (focusedRun?.status === "cancelled") {
      return "本次推演已由用户手动终止。";
    }
    const bullTranscript = realDebate
      .filter((d) => d.speaker === "bull")
      .map((d) => `【第${d.round}轮】${d.content}`)
      .join("\n\n");
    const bearTranscript = realDebate
      .filter((d) => d.speaker === "bear")
      .map((d) => `【第${d.round}轮】${d.content}`)
      .join("\n\n");

    switch (selectedNodeId) {
      case "tools":
        return realToolCalls.length > 0
          ? realToolCalls.map((t) => `[${t.evidence_id}] (${t.tool} · ${t.latency_ms}ms) ${t.summary}`).join("\n")
          : "正在按市场画像并发采集实盘数据…";
      case "quant":
        return realBriefs.financial_analyst?.content || realBriefs.quant?.content || quantOp?.reasoning || "等待首席分析简报产出…";
      case "news_macro":
        return realBriefs.field_researcher?.content || realBriefs.catalyst_tracer?.content || realBriefs.news_macro?.content || newsOp?.reasoning || "等待全网草根调研 / 涨跌溯源简报产出…";
      case "radar_risk":
        return realBriefs.valuation_moat?.content || realBriefs.radar_risk?.content || radarOp?.reasoning || "等待护城河估值 / K线识庄审计简报产出…";
      case "bull":
        return bullTranscript || bullOp?.[1]?.reasoning || "等待多头立论…";
      case "bear":
        return bearTranscript || bearOp?.[1]?.reasoning || "等待空头反证与事前验尸…";
      case "judge":
        return report?.summary || focusedRun?.final_decision || "等待 CIO 终裁生成完整研报…";
    }
  }, [focusedRun, selectedNodeId, realToolCalls, realBriefs, realDebate, quantOp, newsOp, radarOp, bullOp, bearOp, report]);

  const selectedMeta = useMemo(() => {
    if (isFundamentalTrack) {
      if (selectedNodeId === "quant") {
        return {
          title: "财报质量与业绩预测师",
          role: "Track A · Financial Statements & Next-Q Forecast",
          desc: "审计近4-5季营收、毛利、扣非利润、经营现金流与主营构成，结合卖方一致预期推演下季财报。",
        };
      }
      if (selectedNodeId === "news_macro") {
        return {
          title: "全网草根与产业调研员",
          role: "Track A · Official Site + Orders / Factories / Channels",
          desc: "自主规划多维检索并直连官网动态，追踪订单、建厂扩产、销售渠道与产业链价格变化。",
        };
      }
      if (selectedNodeId === "radar_risk") {
        return {
          title: "护城河与安全边际官",
          role: "Track A · Moat, Governance & Valuation Cycle",
          desc: "对照投资理念框架审计商业护城河、治理公告与长期赔率安全边际。",
        };
      }
    } else if (selectedNodeId === "news_macro") {
      return {
        title: "涨跌根因与消息面溯源侦探",
        role: "Track B · Root-Cause & Catalyst Half-Life",
        desc: "深挖推动资产大幅涨跌的真实根因，评估催化半衰期与还能推动行情多久。",
      };
    } else if (selectedNodeId === "radar_risk") {
      return {
        title: "K线识庄与止跌/派发审计官",
        role: "Track B · 90-Bar Manipulation & Stabilization",
        desc: "审计历史90期K线拉砸前科与放量上影派发，明确判定还能拉多久及下跌是否已经止住。",
      };
    }
    return NODE_META[selectedNodeId];
  }, [isFundamentalTrack, selectedNodeId]);
  const miniSteps = [
    { num: 1, label: "去重取证" },
    { num: 2, label: "三席研判" },
    { num: 3, label: "多空交锋" },
    { num: 4, label: "CIO 终裁" },
  ];

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Left 7 Cols: 1:1 Interactive DAG Graph + Market Skills Strip */}
      <div className="space-y-3 xl:col-span-7">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface/50 px-3.5 py-2">
          <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
            <Cpu className="size-3.5 text-accent-text" />
            <span className="text-text-2">技能挂载：</span>
            {appliedSkills.length > 0 ? (
              appliedSkills.map((sk) => (
                <span
                  key={sk}
                  className="rounded border border-accent/30 bg-accent-soft/50 px-1.5 py-0.5 text-[10.5px] text-accent-text"
                >
                  {sk}
                </span>
              ))
            ) : (
              <span className="text-text-3">{marketProfileLabel || focusMeta.shortLabel}</span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1 font-mono text-[11px]">
            {STAGE_SCRUBBER.map((st) => {
              const active = stageFilter === st.id;
              return (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => {
                    setStageFilter(st.id);
                    if (st.leadNode) {
                      setSelectedNodeId(st.leadNode);
                      setRailTab("node");
                    }
                  }}
                  className={cn(
                    "rounded-md px-2 py-0.5 transition",
                    active
                      ? "bg-nav-sel font-semibold text-on-nav-sel"
                      : "text-text-2 hover:bg-card hover:text-text"
                  )}
                >
                  {st.label}
                </button>
              );
            })}
          </div>
        </div>

        {plannedQueries.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-accent/25 bg-accent-soft/15 px-3.5 py-2 text-[11px]">
            <span className="font-mono font-semibold text-accent-text">
              {isFundamentalTrack ? "自主全网调研维度：" : "自主涨跌溯源检索："}
            </span>
            {plannedQueries.map((q, idx) => (
              <span
                key={idx}
                className="rounded-md border border-border bg-card px-2 py-0.5 text-text-2"
              >
                {q}
              </span>
            ))}
          </div>
        )}

        <AgentExecutionGraph
          selectedNodeId={selectedNodeId}
          onSelectNode={(id) => {
            setSelectedNodeId(id);
            setRailTab("node");
          }}
          nodeSummaries={nodeSummaries}
          stageFilter={stageFilter}
          marketLabel={marketProfileLabel || focusMeta.shortLabel}
          researchTrack={researchTrack}
        />
      </div>

      {/* Right 5 Cols: Unified Live Thinking Stream + Node Inspector (Single Cohesive Panel) */}
      <div className="flex h-[514px] flex-col overflow-hidden rounded-xl border border-border bg-card xl:col-span-5">
        {/* Compact Live Header + 4-Step Progress Dots */}
        <div className="shrink-0 space-y-2.5 border-b border-border bg-surface/40 px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2 text-[12.5px] font-semibold text-text">
              {isRunWorking ? (
                <Loader2 className="size-3.5 shrink-0 animate-spin text-accent-text" />
              ) : focusedRun?.status === "completed" ? (
                <CheckCircle2 className="size-3.5 shrink-0 text-bull" />
              ) : (
                <ShieldAlert className="size-3.5 shrink-0 text-bear" />
              )}
              <span className="truncate">
                {isRunWorking
                  ? liveStage?.detail || "多智能体协同推演中…"
                  : focusedRun?.status === "completed"
                  ? "全链路推演已完成"
                  : focusedRun?.error_message || "推演未完成"}
              </span>
            </div>
            <span className="tnum shrink-0 font-mono text-[11px] text-accent-text">
              {isRunWorking
                ? `${(elapsedSec ?? 0.1).toFixed(1)}s`
                : realLatencyMs
                ? `${(realLatencyMs / 1000).toFixed(1)}s`
                : activeModel || ""}
            </span>
          </div>

          <div className="grid grid-cols-4 gap-1.5">
            {miniSteps.map((st) => {
              const done = st.num < activeStepNum;
              const current = st.num === activeStepNum && isRunWorking;
              return (
                <div
                  key={st.num}
                  className={cn(
                    "flex items-center justify-center gap-1 rounded-md border px-1.5 py-1 font-mono text-[10.5px]",
                    done
                      ? "border-bull/35 bg-bull-soft/30 text-bull"
                      : current
                      ? "border-accent/55 bg-accent-soft/50 font-semibold text-accent-text"
                      : "border-border bg-bg/40 text-text-3"
                  )}
                >
                  <span>{done ? "✓" : st.num}</span>
                  <span>{st.label}</span>
                </div>
              );
            })}
          </div>

          {/* 3-Tab Switcher inside Right Rail */}
          <div className="flex items-center gap-1 pt-0.5 text-[11.5px]">
            {[
              { id: "stream" as const, label: `实时进展 (${realToolCalls.length})` },
              { id: "node" as const, label: `节点详情 · ${selectedMeta.title.slice(0, 4)}` },
              { id: "debate" as const, label: `多空交锋 (${realDebate.length})` },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setRailTab(t.id)}
                className={cn(
                  "rounded-md px-2.5 py-1 font-medium transition",
                  railTab === t.id
                    ? "bg-card text-text shadow-sm"
                    : "text-text-3 hover:text-text-2"
                )}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>

        {/* Scrollable Rail Body */}
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {railTab === "stream" && (
            <div className="space-y-3.5">
              {/* Arrived Specialist Briefs */}
              {Object.keys(realBriefs).length > 0 && (
                <div className="space-y-2">
                  <div className="font-mono text-[10.5px] font-semibold uppercase tracking-[0.06em] text-accent-text">
                    专精席简报（{Object.keys(realBriefs).length} 席已产出）
                  </div>
                  {Object.entries(realBriefs).map(([k, info]) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => {
                        if (k === "quant" || k === "news_macro" || k === "radar_risk") {
                          setSelectedNodeId(k);
                          setRailTab("node");
                        }
                      }}
                      className="w-full rounded-lg border border-border bg-surface/50 p-2.5 text-left transition hover:border-accent/45"
                    >
                      <div className="text-[11.5px] font-semibold text-text">{info?.label || k}</div>
                      <p className="mt-1 line-clamp-3 text-[11.5px] leading-relaxed text-text-2">
                        {info?.content || ""}
                      </p>
                    </button>
                  ))}
                </div>
              )}

              {/* Deduplicated Live Evidence Stream */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between font-mono text-[10.5px] font-semibold uppercase tracking-[0.06em] text-text-3">
                  <span className="flex items-center gap-1.5">
                    <Database className="size-3 text-bull" /> 实盘证据流（{realToolCalls.length}）
                  </span>
                  {realTotalTokens != null && <span>{(realTotalTokens / 1000).toFixed(1)}k tok</span>}
                </div>
                {realToolCalls.length === 0 ? (
                  <p className="py-6 text-center text-[12px] text-text-3">
                    {isRunWorking ? "正在并发调用市场专属工具采集实时数据…" : "暂无工具记录"}
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {realToolCalls.map((tc) => (
                      <div
                        key={`${tc.evidence_id}-${tc.tool}`}
                        className="rounded-lg border border-border/70 bg-surface/40 px-2.5 py-2 text-[11.5px]"
                      >
                        <div className="flex items-center justify-between gap-2 font-mono text-[10.5px]">
                          <span className="font-bold text-bull">
                            [{tc.evidence_id}] <span className="font-normal text-text-3">{tc.tool}</span>
                          </span>
                          <span className="text-text-3">{tc.latency_ms}ms</span>
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-text-2">{tc.summary}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {railTab === "node" && (
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-2 border-b border-border pb-2.5">
                <div>
                  <div className="flex items-center gap-1.5 font-mono text-[10.5px] uppercase text-accent-text">
                    <Bot className="size-3.5" /> {selectedMeta.role}
                  </div>
                  <div className="mt-0.5 font-display text-[15px] font-bold text-text">{selectedMeta.title}</div>
                </div>
                <span className="rounded border border-border bg-surface px-2 py-0.5 font-mono text-[10.5px] text-text-2">
                  {nodeSummaries[selectedNodeId].status === "done"
                    ? "已完成"
                    : nodeSummaries[selectedNodeId].status === "running"
                    ? "运行中"
                    : "待接力"}
                </span>
              </div>

              <div className="rounded-lg border border-border bg-surface/50 p-3">
                <div className="mb-1 flex items-center gap-1.5 font-mono text-[10.5px] text-text-3">
                  <Activity className="size-3 text-accent-text" /> 真实推演产出
                </div>
                <div className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-text">
                  {selectedDetailText}
                </div>
              </div>

              {selectedNodeToolCalls.length > 0 && (
                <div className="space-y-1.5">
                  <div className="font-mono text-[10.5px] text-text-3">关联实盘工具证据：</div>
                  {selectedNodeToolCalls.map((tc) => (
                    <div
                      key={`${tc.evidence_id}-${tc.tool}`}
                      className="rounded-md border border-border/70 bg-surface/40 px-2.5 py-1.5 text-[11px] text-text-2"
                    >
                      <span className="mr-1.5 font-mono font-bold text-bull">[{tc.evidence_id}]</span>
                      <span className="mr-1.5 font-mono text-text-3">
                        {tc.tool} ({tc.latency_ms}ms)
                      </span>
                      <span>{tc.summary}</span>
                    </div>
                  ))}
                </div>
              )}

              <p className="text-[11px] leading-relaxed text-text-3">{selectedMeta.desc}</p>
            </div>
          )}

          {railTab === "debate" && (
            <div className="space-y-3">
              {realDebate.length === 0 ? (
                <p className="py-10 text-center text-[12px] text-text-3">
                  {isRunWorking ? "等待三席专精简报完成后进入 Bull vs Bear 对抗交锋…" : "本次未记录多空交锋实录"}
                </p>
              ) : (
                realDebate.map((turn, idx) => (
                  <div
                    key={idx}
                    className={cn(
                      "rounded-lg border p-3 text-[12px] leading-relaxed",
                      turn.speaker === "bull"
                        ? "border-bull/30 bg-bull-soft/20"
                        : "border-bear/30 bg-bear-soft/20"
                    )}
                  >
                    <div
                      className={cn(
                        "mb-1.5 flex items-center gap-1.5 font-mono text-[11px] font-semibold",
                        turn.speaker === "bull" ? "text-bull" : "text-bear"
                      )}
                    >
                      {turn.speaker === "bull" ? (
                        <TrendingUp className="size-3.5" />
                      ) : (
                        <TrendingDown className="size-3.5" />
                      )}
                      第 {turn.round} 轮 · {turn.label}
                    </div>
                    <p className="whitespace-pre-wrap text-text-2">{turn.content}</p>
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        {/* Footer Strip (Shown once completed to jump straight to Report) */}
        {focusedRun?.status === "completed" && !isRunWorking && (
          <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border bg-surface/50 px-4 py-2.5">
            <div className="flex items-center gap-2 font-mono text-[11.5px]">
              <Scale className="size-3.5 text-accent-text" />
              <span className="font-bold text-text">{report?.rating || focusedRun.rating}</span>
              <span className="text-text-3">· 置信 {confPct}%</span>
            </div>
            <VoltButton size="sm" variant="primary" onClick={() => onExpandRun(focusedRun.id)}>
              查看机构级研报正文 <ArrowRight className="size-3.5" />
            </VoltButton>
          </div>
        )}
      </div>
    </div>
  );
}
