import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion } from "motion/react";
import { ArrowRight, Brain, Loader2, Search, Settings2, SlidersHorizontal, Sparkles, Trash2 } from "lucide-react";
import AnimatedList from "@/components/AnimatedList";
import PromptBar from "@/components/PromptBar";
import WarmTooltip from "@/components/WarmTooltip";
import { FadeIn } from "@/components/effects/FadeIn";
import { PageHeader } from "@/components/shell/PageHeader";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import {
 useAdminProviders,
 useAIResearchRuns,
 useCreateResearchRunV2,
 useDeleteResearchRun,
 useExecuteResearchRunV2,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import { resolvePromptTarget } from "@/lib/symbolResolver";
import { useToast } from "@/lib/toast";
import { useZenMode } from "@/lib/zen";
import { useTheme } from "@/theme/ThemeProvider";
import { cn } from "@/lib/utils";
import { useEmbeddedWorkbench } from "@/components/shell/WorkbenchSection";
import { FactorLabPanel, RagWorkspacePanel } from "./FactorRagSubViews";
import { ResearchReportShowcase } from "./ResearchReportShowcase";

type ResearchModeId = "target_trading" | "philosophy" | "industry_discovery" | "board_screening";
type ResearchHorizonId = "short" | "medium" | "long";

const RESEARCH_MODES: Array<{
  id: ResearchModeId;
  label: string;
  short: string;
  desc: string;
  placeholder: string;
}> = [
  {
    id: "target_trading",
    label: "标的交易与配置",
    short: "标的决策",
    desc: "针对具体个股或币种，给出近期波段与中长线配置双视角建议",
    placeholder: "输入具体标的与周期，如：「分析 300750.SZ 宁德时代近期波段与中长线配置机会」「@BTC/USDT 未来两周走势与风险」",
  },
  {
    id: "philosophy",
    label: "投资理念研判",
    short: "大师理念",
    desc: "按巴菲特/芒格/林奇/达利欧/马克斯/利弗莫尔等大师框架深度审视标的",
    placeholder: "输入要审视的公司/标的，如：「用巴菲特护城河视角深度评估 300750.SZ 宁德时代」「用芒格逆向清单审计 00700.HK 腾讯」",
  },
  {
    id: "industry_discovery",
    label: "产业前景挖潜力股",
    short: "产业挖潜",
    desc: "拆解产业链景气度与竞争壁垒，横向扫描并输出 3-5 家高潜力候选公司",
    placeholder: "输入想研究的产业或赛道，如：「分析固态电池与全球储能产业前景并挖掘 3-5 家潜力公司」「美股 AI 算力芯片赛道潜力龙头对比」",
  },
  {
    id: "board_screening",
    label: "热门榜单短期掘金",
    short: "榜单掘金",
    desc: "扫描实时活跃榜、异动扫描器与反操纵雷达，剔除诱多陷阱挖掘短线候选",
    placeholder: "输入想筛选的榜单与市场，如：「扫描 A 股成交额活跃榜，剔除庄家拉砸后推荐 3-5 只短期跟踪标的」「Crypto 放量突破榜筛选」",
  },
];

const PHILOSOPHY_PRESETS = [
  "巴菲特价值护城河",
  "芒格逆向思维清单",
  "彼得·林奇 PEG 成长",
  "达利欧宏观周期",
  "霍华德·马克斯周期逆向",
  "利弗莫尔趋势突破",
];

const HORIZON_OPTIONS: Array<{ id: ResearchHorizonId; label: string }> = [
  { id: "short", label: "短期波段 (1-10日)" },
  { id: "medium", label: "中期趋势 (2-8周)" },
  { id: "long", label: "中长线配置 (3-12月)" },
];

const ANALYST_OPTIONS = [
  { key: "market", label: "技术结构 (Market)" },
  { key: "social", label: "社交情绪 (Social)" },
  { key: "news", label: "宏观新闻 (News)" },
  { key: "fundamentals", label: "基本面 (Fundamentals)" },
];

const EFFORT_LEVEL_CONFIG: Record<string, { riskRounds: number; badge: string; detail: string }> = {
  极速: { riskRounds: 1, badge: "FAST · 风控 1 轮", detail: "低延迟快速直觉判断 + 1 轮基础风控校验，适合高频点检。" },
  均衡: { riskRounds: 1, badge: "BALANCED · 风控 1 轮", detail: "标准双核思维推演 + 1 轮事实验证与风控口径校准。" },
  深度推演: { riskRounds: 2, badge: "DEEP · 风控 2 轮", detail: "拉深跨维证据核验与反证强度 + 2 轮风控压力复核。" },
  极致多轮: { riskRounds: 3, badge: "MAX · 风控 3 轮", detail: "全维极限深度思考 + 3 轮风险仲裁与极端黑天鹅压力校验。" },
};

function ratingBadgeStyle(rating: string | null, status?: string): { text: string; cls: string } {
 if (status === "failed") {
 return { text: "失败", cls: "border-bear/40 bg-bear-soft text-bear" };
 }
 const k = (rating ?? "").toLowerCase();
 if (k === "buy" || k === "overweight") {
 return { text: k === "buy" ? "买入" : "增持", cls: "border-bull/35 bg-bull-soft text-bull" };
  }
 if (k === "sell" || k === "underweight") {
 return { text: k === "sell" ? "卖出" : "减持", cls: "border-bear/35 bg-bear-soft text-bear" };
  }
 return { text: rating ? "观望" : "待裁决", cls: "border-accent/30 bg-accent-soft text-accent-text" };
}

export default function AIResearchRoomPage() {
 const queryClient = useQueryClient();
 const { notify } = useToast();
 const { zenMode } = useZenMode();
 const { isDark } = useTheme();
 const embedded = useEmbeddedWorkbench();
 const { market, meta, sectors } = useMarketScope();
 const [searchParams] = useSearchParams();
 const urlSymbol = searchParams.get("symbol");
 const { data: runs } = useAIResearchRuns();
 const { data: providers } = useAdminProviders();
 const createV2 = useCreateResearchRunV2();
 const execV2 = useExecuteResearchRunV2();
 const deleteRun = useDeleteResearchRun();

 const [workspaceTab, setWorkspaceTab] = useState<"debate" | "factors" | "rag">("debate");
 const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
 const [confirmDeleteRunId, setConfirmDeleteRunId] = useState<number | null>(null);
 const [externalDraft, setExternalDraft] = useState<{ text: string; seq: number } | null>(null);
 const [railFilter, setRailFilter] = useState("");
 const [paramsOpen, setParamsOpen] = useState(false);

 const [activeSubmission, setActiveSubmission] = useState<{
 prompt: string;
 symbol: string;
 model: string;
 runId?: number;
  } | null>(null);

 const [timeframe, setTimeframe] = useState("1d");
 const [debateRounds, setDebateRounds] = useState(1);
 const [thinkingEffort, setThinkingEffort] = useState("均衡");
 const [analysts, setAnalysts] = useState<string[]>(["market", "social", "news", "fundamentals"]);
 const [researchMode, setResearchMode] = useState<ResearchModeId>("target_trading");
 const [researchHorizon, setResearchHorizon] = useState<ResearchHorizonId>("medium");
 const [investmentPhilosophy, setInvestmentPhilosophy] = useState<string>(PHILOSOPHY_PRESETS[0]);
 const riskRounds = EFFORT_LEVEL_CONFIG[thinkingEffort]?.riskRounds ?? 1;
 const activeModeMeta = RESEARCH_MODES.find((m) => m.id === researchMode) ?? RESEARCH_MODES[0];

 useEffect(() => {
 setSelectedRunId(null);
  }, [market]);

 const llmProviders = useMemo(
    () => (providers ?? []).filter((p) => String(p.category) === "llm"),
 [providers]
  );

 const activeLlmProvider = useMemo(
    () => llmProviders.find((p) => p.enabled !== false && String(p.status) === "active") ?? llmProviders[0],
 [llmProviders]
  );

 const promptModels = useMemo(() => {
 if (llmProviders.length === 0) {
 return [{ key: "openai", name: "7-Agent Debate (默认)", tag: "v2.5" }];
    }
 return llmProviders.map((p) => ({
 key: String(p.provider_name ?? p.name ?? p.id),
 name: String(p.provider_name ?? p.name ?? p.id),
 tag: p.enabled !== false ? "ACTIVE" : "OFF",
    }));
  }, [llmProviders]);

 const hasActiveRun = useMemo(
 () => (runs ?? []).some((r) => r.status === "running" || r.status === "pending"),
 [runs]
 );
 const busy = createV2.isPending || execV2.isPending || hasActiveRun;
 const trackedRunStatusRef = useRef<Record<number, string>>({});

 // Watch background async runs transitioning from running/pending -> completed/failed
 useEffect(() => {
 const prevMap = trackedRunStatusRef.current;
 for (const r of runs ?? []) {
 const prev = prevMap[r.id];
 if ((prev === "running" || prev === "pending") && r.status === "completed") {
 queryClient.invalidateQueries({ queryKey: ["ai", "report", r.id] });
 queryClient.invalidateQueries({ queryKey: ["ai", "candidates", r.id] });
 notify("研报已就绪", `#${r.id} ${r.symbol} 结论与多空交锋已更新至主舞台`, "bull");
 } else if ((prev === "running" || prev === "pending") && r.status === "failed") {
 notify("研究执行受阻", r.error_message || `#${r.id} 推演失败，请检查模型配置`, "bear");
 }
 prevMap[r.id] = r.status;
 }
 }, [runs, queryClient, notify]);

 const handleDeleteRun = (runId: number) => {
 deleteRun.mutate(runId, {
 onSuccess: () => {
 setConfirmDeleteRunId(null);
 if (selectedRunId === runId) {
 const remaining = orderedRuns.filter((r) => r.id !== runId);
 setSelectedRunId(remaining[0]?.id ?? null);
 }
 notify("已删除投研档案", `#${runId} 及关联报告已清理`, "bull");
 },
 onError: (e) => notify("删除失败", e instanceof Error ? e.message : "请重试", "bear"),
 });
 };

 const handlePromptSend = (text: string, detail?: { attachments: string[]; model?: { key: string } }) => {
 if (busy) {
 notify("推演进行中", "请等待当前多智体推演完成后再发起新研究。", "amber");
 return;
 }
 const trimmed = text.trim();
 if (!trimmed) return;
 if (trimmed.startsWith("/factor")) {
 setWorkspaceTab("factors");
 return;
    }
 if (trimmed.startsWith("/rag")) {
 setWorkspaceTab("rag");
 return;
    }

 const attachedSym = detail?.attachments?.find(
      (a) =>
 a.startsWith("SECTOR:") ||
 a.includes("/") ||
 a.includes(".") ||
        /^[A-Z]{2,6}$/.test(a) ||
        /^[\u4e00-\u9fa5]{2,10}$/.test(a)
    );
 const resolved = attachedSym
      ? resolvePromptTarget(
 attachedSym.startsWith("SECTOR:") ? attachedSym : `@${attachedSym}`,
 meta.defaultSymbol,
 market
        )
      : resolvePromptTarget(trimmed, meta.defaultSymbol, market);
 const requestSymbol = resolved.matchedExplicit ? resolved.symbol : "AUTO";
 const resolvedMarket =
 market === "all"
        ? resolved.matchedExplicit
          ? resolved.market
          : "all"
        : resolved.matchedExplicit && resolved.market !== market
        ? resolved.market
        : market;

 const chosenModel = detail?.model?.key ?? promptModels[0]?.key ?? "openai";
 const today = new Date().toISOString().slice(0, 10);
 if (!activeLlmProvider) {
 notify(
        "未配置外部 LLM 模型密钥",
        "已保留当前板块与安全篮子上下文，可在「连接与设置 > LLM」添加密钥后实时推演，当前可先浏览已有历史研报并一键进入 Step 4。",
        "amber"
      );
 return;
    }
 setActiveSubmission({
 prompt: trimmed,
 symbol: resolved.matchedExplicit ? resolved.symbol : resolved.market === "macro" ? "MACRO · 全球宏观" : "识别标的中…",
 model: chosenModel,
    });

 createV2.mutate(
      {
 symbol: requestSymbol,
 market: resolvedMarket,
 timeframe,
 analysis_date: today,
 selected_analysts: analysts,
 llm_provider: chosenModel,
 max_debate_rounds: debateRounds,
 max_risk_rounds: riskRounds,
 user_prompt: trimmed,
 research_mode: researchMode,
 research_horizon: researchMode === "board_screening" ? "short" : researchMode === "philosophy" ? "long" : researchHorizon,
 investment_philosophy: researchMode === "philosophy" ? investmentPhilosophy : undefined,
      },
      {
 onSuccess: (run) => {
 setSelectedRunId(run.id);
 setActiveSubmission({
 prompt: trimmed,
 symbol: run.symbol,
 model: chosenModel,
 runId: run.id,
          });
 notify("开始推演", `#${run.id} · ${run.symbol}（${chosenModel}）已提交后台引擎执行`, "amber");
 execV2.mutate(run.id, {
 onError: (e) => notify("研究启动受阻", e instanceof Error ? e.message : "请检查模型配置", "bear"),
          });
        },
 onError: (e) => notify("创建研究失败", e instanceof Error ? e.message : "请求失败", "bear"),
      }
    );
  };

 const orderedRuns = useMemo(() => {
 const list = [...(runs ?? [])].sort((a, b) => b.id - a.id);
 if (!railFilter.trim()) return list;
 const q = railFilter.trim().toLowerCase();
 return list.filter((r) => {
 const prompt = String(r.runtime_config?.user_prompt ?? "").toLowerCase();
 return (
 r.symbol.toLowerCase().includes(q) ||
 prompt.includes(q) ||
 String(r.final_decision ?? "").toLowerCase().includes(q)
      );
    });
  }, [runs, railFilter]);

 const focusedRun = useMemo(() => {
 const all = runs ?? [];
 if (selectedRunId != null) {
 const match = all.find((r) => r.id === selectedRunId);
 if (match) return match;
    }
 return [...all].sort((a, b) => b.id - a.id)[0] ?? null;
  }, [runs, selectedRunId]);

 const activePromptDisplay =
 activeSubmission?.prompt ||
    (typeof focusedRun?.runtime_config?.user_prompt === "string" ? focusedRun.runtime_config.user_prompt : "");
 const activeModelDisplay =
 activeSubmission?.model ||
    (typeof focusedRun?.runtime_config?.llm_provider === "string"
      ? focusedRun.runtime_config.llm_provider
      : promptModels[0]?.key);

 const quickExamples = useMemo(() => {
 if (researchMode === "philosophy") {
 return [
 { label: "巴菲特视角 · 宁德时代", text: "用巴菲特护城河与安全边际框架深度评估 300750.SZ 宁德时代，判断当前是否值得长期配置" },
 { label: "芒格逆向 · 腾讯控股", text: "用芒格逆向思维与检查清单审计 00700.HK 腾讯控股，先列举最可能导致长期亏损的因素" },
 { label: "林奇成长 · NVDA", text: "用彼得·林奇成长股与 PEG 框架评估 NVDA，拆解业绩增速与估值匹配度" },
 { label: "周期逆向 · BTC/USDT", text: "用霍华德·马克斯周期与市场钟摆视角评估 @BTC/USDT 当前所处周期位置与赔率" },
 ];
 }
 if (researchMode === "industry_discovery") {
 return [
 { label: "新能源与储能 · 挖潜力公司", text: "分析沪深A股新能源、锂电与全球储能产业前景，横向对比龙头估值并挖掘 3-5 家高潜力公司" },
 { label: "AI 算力与半导体 · 产业链掘金", text: "评估美股 AI 算力芯片与光模块产业前景，拆解价值链壁垒并筛选 3-5 家潜力标的" },
 { label: "港股科技互联网 · 估值修复挖掘", text: "分析港股互联网与 AI 应用产业前景，对比估值与现金流挖掘潜力龙头公司" },
 { label: "Crypto 公链与 DeFi · 赛道对比", text: "分析加密货币 Layer1 公链与 RWA 赛道产业前景，筛选 3-5 个具备基本面护城河的潜力标的" },
 ];
 }
 if (researchMode === "board_screening") {
 return [
 { label: "A 股活跃成交榜 · 短期掘金", text: "扫描当前沪深 A 股成交额活跃榜与扫描器异动，剔除疑似操纵陷阱后推荐 3-5 只可跟踪的短期标的" },
 { label: "A 股强势涨幅榜 · 动量筛选", text: "按 A 股强势涨幅动量榜单筛选放量突破标的，结合反操纵雷达给出短期跟踪清单与止损位" },
 { label: "美股活跃科技榜 · 短线机会", text: "扫描美股当前高成交活跃榜与异动标的，筛选 3-5 只短期波段关注标的" },
 { label: "Crypto 资金异动榜 · 防骗炮筛选", text: "扫描加密货币全市场异动与高量比榜单，避开插针陷阱并筛选 3-5 个短期顺势标的" },
 ];
 }
 return [
 { label: "宁德时代 · 短/中长线双视角", text: "分析 300750.SZ 宁德时代当前估值、趋势结构，并分别给出近期波段与中长线配置建议" },
 { label: "BTC/USDT · 趋势与风控", text: "深度分析 @BTC/USDT 当前趋势结构、链上资金与近期/中期交易策略与失效位" },
 { label: "NVDA · 波段与配置", text: "分析美股 NVDA 近期技术结构与中长期估值赔率，给出分层操作建议" },
 {
 label: sectors[0] ? `${sectors[0].shortName} · 板块轮动` : "全市场宏观 · 流动性周期",
 text: sectors[0]
 ? `SECTOR:${sectors[0].id} 评估${meta.label}「${sectors[0].name}」行业当前景气度、成分股强弱分化与轮动策略机会`
 : "当前美联储利率路径与跨市场风险偏好怎么看",
 },
 ];
 }, [researchMode, sectors, meta.label]);

  const headerControls = (
    <div className="flex flex-wrap items-center gap-2.5">
      {!embedded && (
        <Link
 to="/settings?tab=connections"
 className={cn(
          "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] transition",
 activeLlmProvider
            ? "border-border bg-surface text-text-2 hover:border-accent/45 hover:text-text"
            : "border-warn/40 bg-warn/10 text-warn hover:border-warn"
        )}
        >
          <span
 className={cn(
            "h-1.5 w-1.5 rounded-full",
 activeLlmProvider ? "bg-bull" : "bg-warn"
          )}
          />
          <span>
            {activeLlmProvider
              ? `${String(activeLlmProvider.provider_name ?? "LLM")} 已联机`
              : "模型密钥待配置"}
          </span>
          <Settings2 className="size-3 text-text-3" />
        </Link>
      )}

      {urlSymbol && (
        <button
 type="button"
 onClick={() =>
 handlePromptSend(
 urlSymbol.startsWith("SECTOR:")
                ? `${urlSymbol} 对该行业成分龙头、资金轮动与板块整体机会开展多 Agent 联合研判`
                : `@${urlSymbol} 综合市场结构与风险评估`
            )
          }
 className="rounded-lg border border-bull/40 bg-bull-soft px-2.5 py-1 font-mono text-[11px] font-semibold text-bull hover:bg-bull/20"
        >
          立即研究 {urlSymbol.startsWith("SECTOR:") ? "当前行业" : urlSymbol}
        </button>
      )}

      <div className="cyber-segment-shell inline-flex items-center gap-0.5 rounded-[8px] border border-border bg-surface p-0.5">
        {[
          { value: "debate" as const, label: "多 Agent 辩论" },
          { value: "factors" as const, label: "因子实验室" },
          { value: "rag" as const, label: "RAG 知识库" },
 ].map((item) => (
          <button
 key={item.value}
 type="button"
 onClick={() => setWorkspaceTab(item.value)}
 className={cn(
              "rounded-[6px] px-3 py-1 text-xs font-medium transition",
 workspaceTab === item.value
                ? "volt-nav-active bg-nav-sel font-semibold text-on-nav-sel shadow-card"
                : "text-text-2 hover:text-text"
            )}
          >
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );

 return (
    <div className={cn("w-full px-5 xl:px-7 2xl:px-8", embedded ? "space-y-3 py-2.5" : "space-y-4 py-3.5")}>
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border pb-2.5">
          <div className="flex items-center gap-2 font-mono text-[11px] text-text-3">
            <Brain className="size-3.5 text-accent-text" />
            <span className="font-semibold text-text">多智体投研推演台</span>
            <span className="hidden sm:inline">支持宏观主题、@SECTOR 板块篮子与单标的交叉辩论</span>
          </div>
          {headerControls}
        </div>
      ) : (
        <FadeIn index={0}>
          <PageHeader
 eyebrow="MULTI-AGENT RESEARCH STUDIO"
 title="多 Agent 投研决策工作台"
 subtitle="支持全市场宏观、行业板块篮子（@SECTOR）与个股/币种多智能体交叉研判。"
 trailing={headerControls}
          />
        </FadeIn>
      )}

      {workspaceTab === "debate" && (
        <>
          {/* Compact Natural Command Bar — collapses automatically while inference is running */}
          <FadeIn index={1} className="relative z-30">
            {busy ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-accent/40 bg-card px-4 py-3 shadow-card">
                <div className="flex min-w-0 flex-1 items-center gap-3">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent-text">
                    <Loader2 className="size-4 animate-spin" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                      <span className="font-semibold text-accent-text">
                        多智体正在推演 · {activeSubmission?.symbol ?? focusedRun?.symbol ?? "识别中"}
                      </span>
                      <span className="rounded bg-surface px-1.5 py-0.5 text-text-3">
                        {activeModelDisplay ?? "LLM"} · 对抗 {debateRounds} 轮
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-[12.5px] text-text-2">
                      {activePromptDisplay || "正在并行调用行情、快讯、反操纵雷达与因子工具…"}
                    </p>
                  </div>
                </div>
                <span className="shrink-0 rounded-full border border-accent/30 bg-accent-soft px-3 py-1 font-mono text-[11px] font-semibold text-accent-text">
                  推理进行中 · 输入框已自动收起
                </span>
              </div>
            ) : (
            <div className="space-y-2.5 rounded-2xl border border-border bg-card p-4 shadow-card">
              {/* 4-Paradigm Research Mode Selector Strip */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="mr-1 font-mono text-[10.5px] font-semibold uppercase tracking-[0.06em] text-text-3">
                    投研模式
                  </span>
                  {RESEARCH_MODES.map((m) => {
                    const active = researchMode === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setResearchMode(m.id)}
                        title={m.desc}
                        className={cn(
                          "rounded-lg border px-2.5 py-1 text-[11.5px] font-medium transition",
                          active
                            ? "border-accent/55 bg-accent-soft font-semibold text-accent-text"
                            : "border-border bg-surface text-text-2 hover:border-border-hover hover:text-text"
                        )}
                      >
                        {m.label}
                      </button>
                    );
                  })}
                </div>

                {researchMode === "target_trading" && (
                  <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface p-0.5 font-mono text-[10.5px]">
                    {HORIZON_OPTIONS.map((h) => (
                      <button
                        key={h.id}
                        type="button"
                        onClick={() => setResearchHorizon(h.id)}
                        className={cn(
                          "rounded-md px-2 py-0.5 transition",
                          researchHorizon === h.id
                            ? "bg-card font-semibold text-accent-text shadow-sm"
                            : "text-text-2 hover:text-text"
                        )}
                      >
                        {h.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {researchMode === "philosophy" && (
                <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-accent/25 bg-accent-soft/30 px-3 py-2">
                  <span className="font-mono text-[10.5px] font-semibold text-accent-text">大师框架：</span>
                  {PHILOSOPHY_PRESETS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => setInvestmentPhilosophy(p)}
                      className={cn(
                        "rounded-full border px-2.5 py-0.5 text-[11px] transition",
                        investmentPhilosophy === p
                          ? "border-accent bg-card font-semibold text-accent-text"
                          : "border-border bg-surface text-text-2 hover:text-text"
                      )}
                    >
                      {p}
                    </button>
                  ))}
                  <input
                    value={investmentPhilosophy}
                    onChange={(e) => setInvestmentPhilosophy(e.target.value)}
                    placeholder="或输入自定义投资理念…"
                    className="ml-auto min-w-[160px] rounded-md border border-border bg-card px-2 py-0.5 text-[11px] text-text focus:border-accent/60 focus:outline-none"
                  />
                </div>
              )}

              <PromptBar
 width="full"
 placement="bottom"
 minRows={2}
 maxRows={6}
 externalDraft={externalDraft}
  background="var(--surface)"
  color="var(--text)"
  menuBackground="var(--popover)"
  sparkColor="var(--accent)"
 placeholder={activeModeMeta.placeholder}
 sources={[
                  ...sectors.slice(0, 6).map((sec) => ({
 key: `SECTOR:${sec.id}`,
 name: `板块 · ${sec.name}`,
 description: `${sec.description} (${sec.tickers.slice(0, 3).join(", ")})`,
                  })),
                  ...meta.watchSymbols.map((sym) => ({
 key: sym,
 name: sym,
 description: `${meta.shortLabel} 核心龙头 · 结构与风险上下文`,
                  })),
                  ...(market === "all"
                    ? [
                        { key: "300750.SZ", name: "300750.SZ", description: "宁德时代 · 沪深A股新能源龙头" },
                        { key: "AAPL", name: "AAPL", description: "苹果 · 美股科技龙头" },
                        { key: "TSLA", name: "TSLA", description: "特斯拉 · 美股电动与AI" },
 ].filter((extra) => !meta.watchSymbols.includes(extra.key))
                    : []),
 ]}
 commands={[
                  { key: "sector", name: sectors[0] ? `/debate SECTOR:${sectors[0].id}` : "/debate 行业轮动", description: "对当前行业板块发起多标的对比研究" },
                  { key: "debate", name: `/debate ${meta.defaultSymbol}`, description: `对 ${meta.defaultSymbol} 发起多 Agent 结构化研究` },
                  { key: "factor", name: "/factor", description: "切换到量化因子实验室" },
                  { key: "rag", name: "/rag", description: "切换到 RAG 研报知识库" },
 ]}
 models={promptModels}
 efforts={["极速", "均衡", "深度推演", "极致多轮"]}
 defaultEffort="均衡"
 effortDescriptions={EFFORT_LEVEL_CONFIG}
 onEffortChange={setThinkingEffort}
 busy={busy}
 onStop={() =>
 notify("模型推演中", "正在等待大模型返回完整结构化结论，右侧主舞台将在就绪后自动呈现。", "amber")
                }
 onSend={handlePromptSend}
              />

              {/* Single Clean Row: Quick Example Chips + Collapsible Config Pill (hidden in Focus Mode) */}
              {!zenMode && (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex items-center gap-1 pr-1 font-mono text-[11px] text-text-2">
                      <Sparkles className="size-3 text-accent-text" /> 示例：
                    </span>
                    {quickExamples.map((sc) => (
                      <button
 key={sc.label}
 type="button"
 onClick={() => setExternalDraft({ text: sc.text, seq: Date.now() })}
 className="rounded-lg border border-border bg-surface px-2.5 py-1 text-[11px] text-text-2 transition hover:border-accent/45 hover:text-accent-text"
                      >
                        {sc.label}
                      </button>
                    ))}
                  </div>

                  <button
 type="button"
 onClick={() => setParamsOpen((v) => !v)}
 className={cn(
                      "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-[11px] transition",
 paramsOpen
                        ? "border-accent/45 bg-accent-soft text-accent-text"
                        : "border-border bg-surface text-text-2 hover:text-text"
                    )}
                  >
                    <SlidersHorizontal className="size-3" />
                    <span>
                      参数：{timeframe} · 对抗{debateRounds}轮 · {analysts.length}席
                    </span>
                  </button>
                </div>
              )}

              {/* Collapsible Advanced Parameters Drawer */}
              <AnimatePresence initial={false}>
                {paramsOpen && !zenMode && (
                  <motion.div
 initial={{ opacity: 0, height: 0 }}
 animate={{ opacity: 1, height: "auto" }}
 exit={{ opacity: 0, height: 0 }}
 transition={{ duration: 0.18 }}
 className="overflow-hidden"
                  >
                    <div className="mt-1 grid grid-cols-1 gap-3 rounded-xl border border-border bg-surface px-4 py-3 lg:grid-cols-12 lg:items-center">
                      <div className="flex flex-wrap items-center gap-2.5 lg:col-span-4">
                        <span className="font-mono text-[11px] uppercase tracking-[0.06em] text-text-2">K线周期</span>
                        <div className="inline-flex items-center gap-0.5 rounded-full border border-border bg-card p-0.5">
                          {["15m", "1h", "4h", "1d"].map((tfItem) => (
                            <button
 key={tfItem}
 type="button"
 onClick={() => setTimeframe(tfItem)}
 className={cn(
                                "rounded-full px-2.5 py-0.5 font-mono text-[11px] font-medium transition",
 timeframe === tfItem
                                  ? "bg-accent font-semibold text-on-accent"
                                  : "text-text-2 hover:text-text"
                              )}
                            >
                              {tfItem}
                            </button>
                          ))}
                        </div>
                      </div>
                      <div className="flex items-center gap-3 lg:col-span-4">
                        <WarmTooltip content="控制 Bull/Bear 交叉对抗轮次（1~5轮），与思考深度独立">
                          <span className="shrink-0 cursor-help font-mono text-[11px] uppercase tracking-[0.06em] text-text-2">
                            多空对抗 <strong className="text-accent-text">{debateRounds}轮</strong>
                            <span className="ml-1 text-text-3">· 风控{riskRounds}轮</span>
                          </span>
                        </WarmTooltip>
                        <input
 type="range"
 min={1}
 max={5}
 step={1}
 value={debateRounds}
 aria-label="多空对抗辩论轮次"
 onChange={(e) => setDebateRounds(Number(e.target.value))}
 className="h-2 flex-1 cursor-pointer accent-accent"
                        />
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 lg:col-span-4 lg:justify-end">
                        {ANALYST_OPTIONS.map((opt) => {
 const checked = analysts.includes(opt.key);
 return (
                            <button
 key={opt.key}
 type="button"
 onClick={() =>
 setAnalysts((prev) =>
 checked ? prev.filter((x) => x !== opt.key) : [...new Set([...prev, opt.key])]
                                )
                              }
 className={cn(
                                "rounded-full border px-2.5 py-1 text-[11px] font-medium transition",
 checked
                                  ? "border-accent/45 bg-accent-soft text-accent-text"
                                  : "border-border bg-card text-text-3 hover:text-text"
                              )}
                            >
                              {opt.label.split(" ")[0]}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
            )}
          </FadeIn>

          {/* 2-Column Research Desk (Left Rail automatically hidden in Focus Mode for full-width reading/graphing) */}
          <FadeIn index={2}>
            <div className={cn(
              "grid grid-cols-1 items-start gap-4",
 !zenMode && "lg:grid-cols-[288px_minmax(0,1fr)] 2xl:grid-cols-[316px_minmax(0,1fr)]"
            )}>
              {/* Left Sticky Research Session Rail */}
              {!zenMode && (
                <aside className="rounded-2xl border border-border bg-card p-3.5 shadow-card lg:sticky lg:top-4">
                <div className="flex items-center justify-between px-1 pb-2.5">
                  <span className="flex items-center gap-1.5 font-display text-[13.5px] font-bold text-text">
                    <Brain className="size-3.5 text-accent-text" /> 投研档案
                  </span>
                  <span className="tnum font-mono text-[11px] text-text-2">
                    {orderedRuns.length} 条记录
                  </span>
                </div>

                <div className="relative mb-2.5">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-text-3" />
                  <input
 type="text"
 value={railFilter}
 onChange={(e) => setRailFilter(e.target.value)}
 placeholder="过滤标的或问题…"
 className="w-full rounded-lg border border-border bg-surface py-1.5 pr-2.5 pl-8 text-[12px] text-text placeholder:text-text-3 focus:border-accent/55 "
                  />
                </div>

                {orderedRuns.length === 0 ? (
                  <div className="rounded-xl border border-border bg-surface px-3 py-6 text-center text-xs text-text-2">
                    暂无匹配的投研记录
                  </div>
                ) : (
                  <AnimatedList
 items={orderedRuns.map((r) => ({
 id: r.id,
 title: r.symbol,
 description:
                        (typeof r.runtime_config?.user_prompt === "string" && r.runtime_config.user_prompt) ||
 r.final_decision ||
                        `${r.symbol} 多智能体研判`,
 meta: `#${r.id}`,
                    }))}
 initialSelectedIndex={Math.max(
 0,
 orderedRuns.findIndex((r) => r.id === focusedRun?.id)
                    )}
 onItemSelect={(_, idx) => {
 const picked = orderedRuns[idx];
 if (picked) setSelectedRunId(picked.id);
                    }}
 renderItem={(_, idx, _isSel) => {
 const r = orderedRuns[idx];
 if (!r) return null;
 const active = focusedRun?.id === r.id;
 const badge = ratingBadgeStyle(r.rating, r.status);
 const question =
                        (typeof r.runtime_config?.user_prompt === "string" && r.runtime_config.user_prompt) ||
 r.final_decision ||
                        `${r.symbol} 多智能体研判`;
 const isWorking = r.status === "running" || r.status === "pending";
 const isConfirmingDel = confirmDeleteRunId === r.id;
 return (
                        <div
 className={cn(
                            "w-full rounded-xl border p-3 text-left transition",
 active
                              ? "border-accent/55 bg-accent-soft/50 shadow-card"
                              : "border-border bg-surface/80 hover:border-border-hover hover:bg-surface-hover"
                          )}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="inline-flex min-w-0 items-center gap-2 font-display text-[13.5px] font-bold text-text">
                              <SymbolIcon symbol={r.symbol} size="sm" />
                              <span className="truncate">{r.symbol}</span>
                            </span>
                            {isWorking ? (
                              <span className="shrink-0 rounded border border-accent/35 bg-accent-soft px-1.5 py-0.5 font-mono text-[11px] text-accent-text">
                                推演中
                              </span>
                            ) : (
                              <span className={cn("shrink-0 rounded border px-1.5 py-0.5 font-mono text-[11px]", badge.cls)}>
                                {badge.text}
                              </span>
                            )}
                          </div>
                          <p className="mt-1.5 line-clamp-2 text-[11.5px] leading-snug text-text-2">
                            {question}
                          </p>
                          <div className="mt-2 flex items-center justify-between gap-2 font-mono text-[11px] text-text-3">
                            <span>#{r.id}</span>
                            <div className="flex items-center gap-1.5">
                              <span>
                                {r.status === "failed"
                                  ? "调用失败"
                                  : r.confidence != null
                                  ? `置信 ${Math.round(r.confidence * 100)}%`
                                  : r.status === "completed"
                                  ? "已完成"
                                  : r.status === "running"
                                  ? "推演中"
                                  : r.status}
                              </span>
                              {!isWorking && (
                                isConfirmingDel ? (
                                  <span
                                    className="inline-flex items-center gap-1"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <button
                                      type="button"
                                      onClick={() => handleDeleteRun(r.id)}
                                      disabled={deleteRun.isPending}
                                      className="rounded bg-bear px-1.5 py-0.5 text-[11px] font-semibold text-white hover:opacity-90"
                                    >
                                      删
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setConfirmDeleteRunId(null)}
                                      className="rounded bg-surface-2 px-1.5 py-0.5 text-[11px] text-text-2 hover:text-text"
                                    >
                                      取消
                                    </button>
                                  </span>
                                ) : (
                                  <button
                                    type="button"
                                    aria-label={`删除档案 #${r.id}`}
                                    title="删除该投研档案"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setConfirmDeleteRunId(r.id);
                                    }}
                                    className="rounded p-1 text-text-3 transition hover:bg-bear-soft hover:text-bear"
                                  >
                                    <Trash2 className="size-3" />
                                  </button>
                                )
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    }}
 frame={false}
 theme="dark"
 accentColor="var(--accent)"
 animation="slide"
 stagger={0.045}
 gap={6}
 maxHeight={600}
 showGradients
                  />
                )}
              </aside>
              )}

              {/* Right Focused Research Showcase Stage */}
              <main className="min-w-0">
                <ResearchReportShowcase
 runs={runs ?? []}
 focusedRun={focusedRun}
 busy={busy}
 effort={thinkingEffort}
 debateRounds={debateRounds}
 riskRounds={riskRounds}
 analysts={analysts}
 activePrompt={activePromptDisplay}
 activeModel={activeModelDisplay ?? "deepseek"}
 onRefillPrompt={(promptText) => setExternalDraft({ text: promptText, seq: Date.now() })}
 onTriggerRun={(sym, promptText) => handlePromptSend(promptText || `@${sym}`)}
 onDeleteRun={handleDeleteRun}
 onOpenRag={() => setWorkspaceTab("rag")}
                />
              </main>
            </div>
          </FadeIn>
        </>
      )}

      {workspaceTab === "factors" && (
        <FadeIn index={1}>
          <FactorLabPanel
            onAnalyzeSymbol={(sym) => {
              setWorkspaceTab("debate");
              setExternalDraft({
                text: `结合 Qlib Alpha158 截面信号，深度分析 ${sym} 的量价结构、多空分歧与风控止损建议`,
                seq: Date.now(),
              });
            }}
          />
        </FadeIn>
      )}

      {workspaceTab === "rag" && (
        <FadeIn index={1}>
          <RagWorkspacePanel />
        </FadeIn>
      )}
    </div>
  );
}
