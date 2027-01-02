import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
 Activity,
 CheckCircle2,
 ChevronDown,
 Database,
 Scale,
 ShieldAlert,
 Sparkles,
 TrendingDown,
 TrendingUp,
} from "lucide-react";
import type { MarketMeta } from "@/lib/market";
import type { AIResearchRun, ResearchReportResponse } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface LiveMarketSnapshot {
 symbol: string;
 source: string;
 timeframe: string;
 bars: number;
 bar_time: string;
 last_close: number;
 first_close: number;
 change_pct: number;
 win_high: number;
 win_low: number;
 ema7: number;
 ema25: number;
 rsi14: number;
 vol_ratio: number;
 anchors?: Array<{
 symbol: string;
 label: string;
 last_close: number;
 change_pct: number;
 rsi14: number;
  }>;
}

export interface LiveToolCallItem {
 evidence_id: string;
 tool: string;
 agent: string;
 summary: string;
 latency_ms: number;
 created_at?: string;
}

export interface LiveDebateTurn {
 round: number;
 speaker: string;
 label: string;
 stance: string;
 content: string;
}

export interface LiveStagePayload {
 stage?: string;
 detail?: string;
 research_mode?: string;
 research_horizon?: string;
 research_track?: string;
 research_track_label?: string;
 investment_philosophy?: string | null;
 market_profile?: string;
 asset_subtype?: string | null;
 planned_queries?: string[];
 routed_tools?: string[];
 market_snapshot?: LiveMarketSnapshot | null;
 skills_applied?: string[];
 specialists?: string[];
 specialist_meta?: Array<{ id: string; label: string; description?: string }>;
 tool_calls?: LiveToolCallItem[];
 specialist_briefs?: Record<string, { label?: string; content?: string }>;
 debate_transcript?: LiveDebateTurn[];
 elapsed_ms?: number;
 error?: string;
}

export function extractLiveStage(run: AIResearchRun | null | undefined): LiveStagePayload | null {
 const liveStage = run?.runtime_config?.live_stage;
 if (!liveStage || typeof liveStage !== "object") return null;
 return liveStage as LiveStagePayload;
}

export function extractOrchestrationTrace(run: AIResearchRun | null | undefined): Record<string, unknown> | null {
 const trace = run?.runtime_config?.orchestration_trace;
 if (!trace || typeof trace !== "object") return null;
 return trace as Record<string, unknown>;
}

export function extractMarketSnapshot(run: AIResearchRun | null | undefined): LiveMarketSnapshot | null {
 const live = extractLiveStage(run);
 const snap = live?.market_snapshot;
 if (!snap || typeof snap !== "object") return null;
 const s = snap as LiveMarketSnapshot;
 // The backend seeds an all-zero placeholder (incl. vol_ratio 1.0) when every anchor feed failed;
 // rendering it would present fabricated prices and ratios as measurements.
 if (!(Number(s.bars) > 0) || !(Number(s.last_close) > 0)) return null;
 return s;
}

export function mapBackendStageToStep(stage?: string | null, status?: string | null): number {
 if (status === "completed") return 5;
 switch ((stage || "").toLowerCase()) {
 case "fetching_market":
 case "gathering_tools":
 return 1;
 case "specialists_gathering":
 case "specialists_running":
 return 2;
 case "debate_bull":
 case "debate_bear":
 case "adversarial_debate":
 return 3;
 case "cio_judging":
 return 4;
 case "completed":
 return 5;
 default:
 return 1;
 }
}

export function MarketSnapshotStrip({ snapshot }: { snapshot: LiveMarketSnapshot }) {
 const isUp = (snapshot.change_pct ?? 0) >= 0;
 const emaBull = (snapshot.ema7 ?? 0) >= (snapshot.ema25 ?? 0);
 const rsiVal = snapshot.rsi14 ?? 50;
 const rsiZone =
 rsiVal >= 70 ? "超买区" : rsiVal <= 30 ? "超卖区" : "中性区间";

 if (snapshot.anchors && snapshot.anchors.length > 0) {
 return (
      <div className="rounded-xl border border-border bg-surface p-3.5">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <span className="inline-flex items-center gap-1.5 font-mono font-semibold text-bull">
            <Database className="size-3.5" />
            已锁定跨市场基准事实基线 · {snapshot.source}
          </span>
          <span className="tnum font-mono text-text-2">
            {snapshot.anchors.length} 个市场锚点 ({snapshot.bar_time})
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          {snapshot.anchors.map((a) => {
 const up = (a.change_pct ?? 0) >= 0;
 return (
              <div key={a.symbol} className="rounded-lg border border-border bg-card px-3 py-2">
                <div className="truncate text-[11px] text-text-2">
                  {a.symbol} · {a.label}
                </div>
                <div className="tnum mt-0.5 flex items-baseline justify-between font-mono text-[13px] font-bold text-text">
                  <span>{a.last_close}</span>
                  <span className={up ? "text-bull" : "text-bear"}>
                    {up ? "+" : ""}
                    {a.change_pct}%
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

 return (
    <div className="rounded-xl border border-border bg-surface p-3.5">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <span className="inline-flex items-center gap-1.5 font-mono font-semibold text-bull">
          <Database className="size-3.5" />
          已锁定实盘行情事实基线 · {snapshot.source}
        </span>
        <span className="tnum font-mono text-text-2">
          {snapshot.symbol} · {snapshot.bars}根 ({snapshot.bar_time})
        </span>
      </div>

      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
        <div className="rounded-lg border border-border bg-card px-3 py-2">
          <div className="text-[11px] text-text-2">最新收盘价</div>
          <div className="tnum mt-0.5 font-mono text-[15px] font-bold text-text">
            {snapshot.last_close}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-card px-3 py-2">
          <div className="text-[11px] text-text-2">窗口涨跌幅</div>
          <div
 className={cn(
              "tnum mt-0.5 font-mono text-[15px] font-bold",
 isUp ? "text-bull" : "text-bear"
            )}
          >
            {isUp ? "+" : ""}
            {snapshot.change_pct}%
          </div>
        </div>

        <div className="rounded-lg border border-border bg-card px-3 py-2">
          <div className="text-[11px] text-text-2">EMA(7 / 25)</div>
          <div className="tnum mt-0.5 font-mono text-[12.5px] font-semibold text-text">
            {(snapshot.ema7 ?? 0).toFixed(2)}{" "}
            <span className={emaBull ? "text-bull" : "text-bear"}>
              {emaBull ? ">" : "<"}
            </span>{" "}
            {(snapshot.ema25 ?? 0).toFixed(2)}
          </div>
        </div>

        <div className="rounded-lg border border-border bg-card px-3 py-2">
          <div className="text-[11px] text-text-2">RSI(14) 动量</div>
          <div className="tnum mt-0.5 font-mono text-[13px] font-semibold text-accent-text">
            {snapshot.rsi14} · <span className="text-[11px] font-normal text-text-2">{rsiZone}</span>
          </div>
        </div>

        <div className="rounded-lg border border-border bg-card px-3 py-2">
          <div className="text-[11px] text-text-2">量比 / 区间高低</div>
          <div className="tnum mt-0.5 font-mono text-[12.5px] font-semibold text-text-2">
            {snapshot.vol_ratio}x · {snapshot.win_low}–{snapshot.win_high}
          </div>
        </div>
      </div>
    </div>
  );
}

interface LiveReasoningPipelineProps {
 run: AIResearchRun | null;
 symbol: string;
 marketMeta: MarketMeta;
 modelName: string;
 timeframe: string;
 debateRounds: number;
 riskRounds: number;
 analysts: string[];
 promptText: string;
}

function parseUtcMs(raw?: string | null): number {
 if (!raw) return Date.now();
 const s = raw.trim();
 const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(s) ? s : `${s.replace(" ", "T")}Z`;
 const parsed = Date.parse(normalized);
 return Number.isFinite(parsed) ? parsed : Date.now();
}

export function LiveReasoningPipeline({
 run,
 symbol,
 marketMeta,
 modelName,
 timeframe,
 debateRounds,
 riskRounds,
 analysts,
 promptText,
}: LiveReasoningPipelineProps) {
 const [elapsedSec, setElapsedSec] = useState(0.1);
 const liveStage = extractLiveStage(run);
 const snapshot = extractMarketSnapshot(run);
 const toolCalls = Array.isArray(liveStage?.tool_calls) ? liveStage.tool_calls : [];
 const specialistBriefs = liveStage?.specialist_briefs && typeof liveStage.specialist_briefs === "object"
   ? liveStage.specialist_briefs
   : {};
 const debateTranscript = Array.isArray(liveStage?.debate_transcript) ? liveStage.debate_transcript : [];
 const backendStage = liveStage?.stage || "fetching_market";

 useEffect(() => {
 const baseMs = parseUtcMs(run?.started_at);
 const update = () => setElapsedSec(Math.max(0.1, (Date.now() - baseMs) / 1000));
 update();
 const id = window.setInterval(update, 500);
 return () => window.clearInterval(id);
  }, [run?.id, run?.started_at]);

 // 100% driven by real backend runtime_config.live_stage (zero fake timers)
 const activeStage = mapBackendStageToStep(backendStage, run?.status);

 const stages = [
    {
 num: 1,
 title: "实盘工具与数据采集",
 subtitle:
 toolCalls.length > 0
          ? `已入账 ${toolCalls.length} 条真实 [E#] 证据`
          : snapshot
          ? `已锁定 ${snapshot.bars} 根真实 K 线`
          : `并发采集 ${symbol} (${timeframe})…`,
    },
    {
 num: 2,
 title: `${analysts.length} 席专精分析师研判`,
 subtitle:
 Object.keys(specialistBriefs).length > 0
          ? `${Object.keys(specialistBriefs).length} 席简报已产出`
          : activeStage === 2
          ? "并行撰写带 [E#] 引用的研报…"
          : `${marketMeta.shortLabel} 规则与结构核验`,
    },
    {
 num: 3,
 title: `多空 ${debateRounds} 轮交叉辩论`,
 subtitle:
 backendStage === "debate_bull"
          ? "Bull 多头研究员立论中…"
          : backendStage === "debate_bear"
          ? "Bear 反方质证官反驳中…"
          : debateTranscript.length > 0
          ? `已完成 ${debateTranscript.length} 轮发言`
          : "等待分析师简报汇总",
    },
    {
 num: 4,
 title: "CIO 终裁与结构化输出",
 subtitle:
 activeStage === 4
          ? `正在综合证据与辩论生成报告（风控 ${riskRounds} 轮）…`
          : "等待多空交锋收敛",
    },
 ];

 return (
    <div className="space-y-4 rounded-2xl border border-accent/25 bg-card p-5 shadow-card">
      {/* Master Header Row: Real Backend Stage + Elapsed Clock */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="relative flex h-2.5 w-2.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-70" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-accent" />
          </span>
          <span className="font-display text-[15px] font-bold text-text">
            多 Agent 实时推演进行中
          </span>
          <span className="rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
            {modelName} · {symbol}
          </span>
        </div>
        <div className="tnum font-mono text-[12px] font-semibold text-accent-text">
          阶段 {Math.min(activeStage, 4)}/4 · 已耗时 {elapsedSec.toFixed(1)}s
        </div>
      </div>

      {/* Real Backend Progress Detail Line */}
      <div className="flex items-center gap-2 rounded-xl border border-accent/25 bg-accent-soft/45 px-3.5 py-2 font-mono text-[11.5px] text-text">
        <Activity className="size-3.5 shrink-0 animate-pulse text-accent-text" />
        <span className="min-w-0 flex-1 truncate">
          {liveStage?.detail || `正在执行 ${promptText || symbol} 的真实多智能体推演…`}
        </span>
      </div>

      {/* Horizontal 4-Stage Choreography Bar (Real Backend State) */}
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        {stages.map((st) => {
 const isDone = st.num < activeStage;
 const isCurrent = st.num === activeStage;
 return (
            <div
 key={st.num}
 className={cn(
                "relative overflow-hidden rounded-xl border px-3.5 py-3 transition-colors duration-300",
 isDone
                  ? "border-bull/35 bg-bull-soft/45"
                  : isCurrent
                  ? "border-accent/55 bg-accent-soft/60"
                  : "border-border bg-surface/75 opacity-80"
              )}
            >
              <div className="flex items-center justify-between font-mono text-[11px]">
                <span
 className={cn(
                    "font-semibold",
 isDone ? "text-bull" : isCurrent ? "text-accent-text" : "text-text-2"
                  )}
                >
                  {isDone ? "✓" : isCurrent ? "●" : "○"} 阶段 {st.num}
                </span>
                <span className="text-[11px] text-text-2">
                  {isDone ? "已完成" : isCurrent ? "执行中" : "等待接力"}
                </span>
              </div>
              <div className="mt-1 font-display text-[13.5px] font-bold text-text">
                {st.title}
              </div>
              <div className="mt-0.5 text-[11.5px] text-text-2">{st.subtitle}</div>
              {isCurrent && (
                <motion.div
 className="absolute inset-x-0 bottom-0 h-[2px] bg-accent"
 initial={{ scaleX: 0.15, originX: 0 }}
 animate={{ scaleX: [0.2, 0.88, 0.45, 0.95] }}
 transition={{ duration: 4.5, repeat: Infinity, ease: "easeInOut" }}
                />
              )}
            </div>
          );
        })}
      </div>

      {/* Live Snapshot Card */}
      {snapshot ? (
        <MarketSnapshotStrip snapshot={snapshot} />
      ) : null}

      {/* Real Tool Evidence Feed (live from backend EvidenceLedger) */}
      {toolCalls.length > 0 && (
        <div className="space-y-2 rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between font-mono text-[11px] text-text-2">
            <span className="flex items-center gap-1.5 font-semibold text-text">
              <Database className="size-3.5 text-bull" /> 实时工具取证账本（{toolCalls.length} 条真实返回）
            </span>
            <span className="text-bull">真实遥测</span>
          </div>
          <div className="grid grid-cols-1 gap-1.5 lg:grid-cols-2">
            {toolCalls.map((tc) => (
              <div
 key={`${tc.evidence_id}-${tc.tool}`}
 className="flex items-start gap-2 rounded-lg border border-border bg-card px-3 py-2 text-[11.5px]"
              >
                <span className="shrink-0 rounded bg-bull-soft px-1.5 py-0.5 font-mono text-[10.5px] font-bold text-bull">
                  {tc.evidence_id}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2 font-mono text-[10.5px] text-text-3">
                    <span>{tc.tool}</span>
                    <span>{tc.latency_ms}ms</span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-text-2">{tc.summary}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Live Real Specialist Briefs & Debate Turns as they arrive */}
      {(Object.keys(specialistBriefs).length > 0 || debateTranscript.length > 0) && (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {Object.keys(specialistBriefs).length > 0 && (
            <div className="space-y-2 rounded-xl border border-border bg-surface p-4">
              <div className="flex items-center justify-between font-mono text-[11px] text-text-2">
                <span className="flex items-center gap-1.5 font-semibold text-text">
                  <Sparkles className="size-3.5 text-accent-text" /> 已产出的专精分析师简报
                </span>
                <span className="text-bull">{Object.keys(specialistBriefs).length} 席完成</span>
              </div>
              <div className="space-y-2">
                {Object.entries(specialistBriefs).map(([key, info]) => (
                  <div key={key} className="rounded-lg border border-border bg-card px-3 py-2 text-[12px]">
                    <div className="font-mono text-[11px] font-semibold text-accent-text">
                      {info?.label || key}
                    </div>
                    <p className="mt-1 line-clamp-3 leading-relaxed text-text-2">
                      {info?.content || ""}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {debateTranscript.length > 0 && (
            <div className="space-y-2 rounded-xl border border-border bg-surface p-4">
              <div className="flex items-center justify-between font-mono text-[11px] text-text-2">
                <span className="flex items-center gap-1.5 font-semibold text-text">
                  <Scale className="size-3.5 text-accent-text" /> 实时多空交锋实录
                </span>
                <span>{debateTranscript.length} 轮发言</span>
              </div>
              <div className="space-y-2">
                {debateTranscript.map((turn, idx) => (
                  <div
 key={`${turn.round}-${turn.speaker}-${idx}`}
 className={cn(
                      "rounded-lg border p-2.5 text-[12px]",
 turn.speaker === "bull"
                        ? "border-bull/30 bg-bull-soft/40"
                        : "border-bear/30 bg-bear-soft/40"
                    )}
                  >
                    <div className={cn(
                      "flex items-center gap-1 font-mono text-[11px] font-semibold",
 turn.speaker === "bull" ? "text-bull" : "text-bear"
                    )}>
                      {turn.speaker === "bull" ? <TrendingUp className="size-3" /> : <TrendingDown className="size-3" />}
                      第 {turn.round} 轮 · {turn.label}
                    </div>
                    <p className="mt-1 line-clamp-3 leading-relaxed text-text-2">{turn.content}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ReasoningReplayTimeline({
 run,
 report,
 bullScore,
 bearScore,
}: {
 run: AIResearchRun | null;
 report: ResearchReportResponse;
 bullScore: number;
 bearScore: number;
}) {
 const [expanded, setExpanded] = useState(true);
 const snapshot = extractMarketSnapshot(run);
 const opinionsCount = Object.keys(report.agent_opinions ?? {}).length;

 const traceNodes = [
    {
 step: "1. 客观行情取证",
 status: snapshot ? `${snapshot.source} · 最新 ${snapshot.last_close}` : `${report.facts?.length ?? 0} 条客观事实锚点`,
 detail: snapshot
        ? `拉取 ${snapshot.bars} 根 K 线（${snapshot.bar_time}），窗口涨跌 ${snapshot.change_pct >= 0 ? "+" : ""}${snapshot.change_pct}% · EMA7(${snapshot.ema7}) vs EMA25(${snapshot.ema25}) · RSI14=${snapshot.rsi14} · 量比 ${snapshot.vol_ratio}x。`
        : (report.facts ?? []).slice(0, 2).join("；") || "基于可观测盘口与价格结构构建基线。",
 tone: "emerald" as const,
    },
    {
 step: "2. 多维席位核查",
 status: `${opinionsCount} 席专家独立举证`,
 detail: Object.values(report.agent_opinions ?? {})
        .filter((op) => !op.role.includes("多头") && !op.role.includes("空头"))
        .map((op) => `${op.role}(${Math.round((op.confidence ?? 0) * 100)}%)`)
        .join(" · ") || "已完成技术、事件、情绪与基本面风控并行取证。",
 tone: "blue" as const,
    },
    {
 step: "3. 多空辩论收敛",
 status: `多头 ${bullScore}% vs 空头 ${bearScore}%`,
 detail: `正反双方围绕关键位完成交叉质询，收敛分歧点并过滤缺少实证支持的单边臆测。`,
 tone: "amber" as const,
    },
    {
 step: "4. 裁决与风控校准",
 status: `${report.rating} · 置信 ${Math.round((report.confidence ?? 0) * 100)}% / 不确定性 ${Math.round((report.uncertainty ?? 0.5) * 100)}%`,
 detail: report.risk_warning || "已完成四层证据隔离并附带明确风险边界。",
 tone: "crimson" as const,
    },
 ];

 return (
    <section className="overflow-hidden rounded-2xl border border-border bg-card shadow-card">
      <button
 type="button"
 onClick={() => setExpanded((v) => !v)}
 className="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-left transition hover:bg-surface-hover"
      >
        <div className="flex items-center gap-2">
          <CheckCircle2 className="size-4 text-bull" />
          <span className="font-display text-[14.5px] font-bold text-text">
            推演过程与证据链路溯源
          </span>
          <span className="rounded border border-border bg-surface px-2 py-0.5 font-mono text-[11px] text-text-2">
 4 步推演闭环 · {snapshot ? "含实盘行情锚点" : `${report.facts?.length ?? 0} 条事实`}
          </span>
        </div>
        <ChevronDown
 className={cn(
            "size-4 text-text-2 transition-transform duration-200",
 expanded && "rotate-180"
          )}
        />
      </button>

      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
 initial={{ opacity: 0, height: 0 }}
 animate={{ opacity: 1, height: "auto" }}
 exit={{ opacity: 0, height: 0 }}
 transition={{ duration: 0.2 }}
 className="overflow-hidden border-t border-border"
          >
            <div className="space-y-4 p-5">
              {snapshot && <MarketSnapshotStrip snapshot={snapshot} />}

              <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
                {traceNodes.map((n) => (
                  <div
 key={n.step}
 className="rounded-xl border border-border bg-surface p-3.5"
                  >
                    <div className="flex items-center justify-between gap-2 font-mono text-[11px]">
                      <span
 className={cn(
                          "font-semibold",
 n.tone === "emerald"
                            ? "text-bull"
                            : n.tone === "blue"
                            ? "text-info"
                            : n.tone === "amber"
                            ? "text-accent-text"
                            : "text-bear"
                        )}
                      >
                        {n.step}
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] font-semibold text-text">
                      {n.status}
                    </div>
                    <p className="mt-1.5 text-[12px] leading-relaxed text-text-2">
                      {n.detail}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

export { ShieldAlert };
