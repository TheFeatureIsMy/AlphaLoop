import { useState } from "react";
import { Activity, AlertTriangle, ArrowRight, Database, ExternalLink, MessageSquare, Newspaper, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { PageHeader } from "@/components/shell/PageHeader";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import { EmptyState } from "@/components/shell/EmptyState";
import { FadeIn } from "@/components/effects/FadeIn";
import { feedTimeCn, formatAmount, formatHotspotSourceCn, formatSignedNumber, numOrNull } from "@/lib/format";
import {
  useAnalyzeSentiment,
  useHotspotsFeed,
  useSentimentMarket,
  useSentimentNews,
  useSentimentSocial,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

const STATE_LABELS: Record<string, { label: string; cls: string; dot: string; hint: string }> = {
  healthy: { label: "正常", cls: "bg-bull-soft text-bull", dot: "bg-bull", hint: "情绪数据实时聚合中" },
  data_source_unavailable: {
    label: "数据源不可用",
    cls: "bg-bear-soft text-bear",
    dot: "bg-bear",
    hint: "情绪数据源未配置或连接失败",
  },
  degraded: { label: "降级", cls: "bg-warn/12 text-warn", dot: "bg-warn", hint: "部分情绪源不可用" },
};

const REASON_LABELS: Record<string, string> = {
  sentiment_records_empty: "暂无情绪记录，聚合器尚未产出数据",
  data_source_unavailable: "情绪数据源不可用",
};

/**
 * `unit`   — persisted SentimentData.score means (`/api/sentiment/market`, `/news`, `/social`): 0..1,
 *            backend label thresholds 0.4 / 0.6.
 * `signed` — FinBERT `positive - negative` (`/api/v2/hotspots/feed`): -1..1, label thresholds ±0.2.
 * `raw`   — unknown semantics: render as delivered, never colour it as sentiment.
 */
type ScoreScale = "unit" | "signed" | "raw";

interface OverviewItem {
  label: string;
  score: number | null;
  scale: ScoreScale;
  count?: number;
  rawValue?: string;
}

function scoreTone(score: number | null, scale: ScoreScale): "bull" | "bear" | "flat" {
  if (score == null || !Number.isFinite(score) || scale === "raw") return "flat";
  if (scale === "unit") return score > 0.6 ? "bull" : score < 0.4 ? "bear" : "flat";
  return score > 0.2 ? "bull" : score < -0.2 ? "bear" : "flat";
}

function formatScore(score: number, scale: ScoreScale): string {
  if (scale === "unit") return `${formatAmount(score * 100, "", 0)}/100`;
  if (scale === "signed") return formatSignedNumber(score, 2);
  return score.toLocaleString();
}

function parseOverviewItems(rawOverview: unknown): OverviewItem[] {
  if (Array.isArray(rawOverview)) {
    return rawOverview
      .map((entry, idx) => {
        if (entry && typeof entry === "object") {
          const obj = entry as Record<string, unknown>;
          const sym = String(obj.symbol ?? obj.name ?? obj.key ?? `#${idx + 1}`);
          const hasScoreField = obj.score != null || obj.sentiment_score != null;
          const numScore = Number(obj.score ?? obj.sentiment_score);
          const count = obj.count != null ? Number(obj.count) : undefined;
          return {
            label: sym,
            score: Number.isFinite(numScore) ? numScore : null,
            scale: (hasScoreField ? "unit" : "raw") as ScoreScale,
            count: Number.isFinite(count) ? count : undefined,
          };
        }
        return { label: `#${idx + 1}`, score: null, scale: "raw" as ScoreScale, rawValue: String(entry) };
      })
      .slice(0, 12);
  }
  if (rawOverview && typeof rawOverview === "object") {
    return Object.entries(rawOverview as Record<string, unknown>)
      .slice(0, 12)
      .map(([k, v]) => {
        if (typeof v === "number") return { label: k, score: v, scale: "raw" as ScoreScale };
        if (v && typeof v === "object") {
          const obj = v as Record<string, unknown>;
          const hasScoreField = obj.score != null || obj.sentiment_score != null;
          const s = Number(hasScoreField ? (obj.score ?? obj.sentiment_score) : obj.value);
          return {
            label: String(obj.symbol ?? k),
            score: Number.isFinite(s) ? s : null,
            scale: (hasScoreField ? "unit" : "raw") as ScoreScale,
            count: obj.count != null ? Number(obj.count) : undefined,
            rawValue: Number.isFinite(s) ? undefined : JSON.stringify(v),
          };
        }
        return { label: k, score: null, scale: "raw" as ScoreScale, rawValue: String(v) };
      });
  }
  return [];
}

/** Backend documents these as a 0..100 index. */
const TEMPERATURE_INDEX_FIELDS = ["fear_greed_index", "market_temperature"];
/** Backend documents these as a 0..1 mean sentiment score. */
const TEMPERATURE_SCORE_FIELDS = ["sentiment_score", "score"];

function toTemperature(value: unknown, scale: "index" | "unit"): number | null {
  const n = Number(value);
  if (value === undefined || value === null || !Number.isFinite(n)) return null;
  return Math.min(100, Math.max(0, Math.round(scale === "unit" ? n * 100 : n)));
}

/** `index` = a published Fear & Greed style index; `proxy` = folded from sentiment scores. */
type TemperatureReading = { value: number; source: "index" | "proxy" };

function resolveTemperature(raw: Record<string, unknown>, items: OverviewItem[]): TemperatureReading | null {
  const overviewObj =
    raw.market_overview && typeof raw.market_overview === "object" && !Array.isArray(raw.market_overview)
      ? (raw.market_overview as Record<string, unknown>)
      : null;
  // Scale comes from the field name, never from the shape of the value.
  for (const src of [raw, overviewObj]) {
    if (!src) continue;
    for (const field of TEMPERATURE_INDEX_FIELDS) {
      const t = toTemperature(src[field], "index");
      if (t != null) return { value: t, source: "index" };
    }
    for (const field of TEMPERATURE_SCORE_FIELDS) {
      const t = toTemperature(src[field], "unit");
      if (t != null) return { value: t, source: "proxy" };
    }
  }
  const mean = (scale: ScoreScale) => {
    const vals = items.filter((i) => i.scale === scale && i.score != null).map((i) => i.score as number);
    return vals.length > 0 ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  };
  const unitAvg = mean("unit");
  if (unitAvg != null) return { value: toTemperature(unitAvg, "unit") as number, source: "proxy" };
  const signedAvg = mean("signed");
  if (signedAvg != null) return { value: toTemperature((signedAvg + 1) * 50, "index") as number, source: "proxy" };
  return null;
}

const SOCIAL_HOTSPOT_SOURCES = new Set(["fear_greed", "x", "twitter", "lunarcrush", "cryptocompare_social", "social"]);

function extractFearGreedScore(items: { source?: string; title?: string }[]): number | null {
  for (const item of items) {
    if (String(item.source ?? "").toLowerCase() === "fear_greed") {
      const m = String(item.title ?? "").match(/(\d{1,3})\s*\/\s*100/);
      if (m) {
        const val = Number(m[1]);
        if (Number.isFinite(val)) return Math.min(100, Math.max(0, val));
      }
    }
  }
  return null;
}

function labelTone(label: string | null | undefined): "bull" | "bear" | "flat" | null {
  const key = String(label ?? "").toLowerCase();
  if (key.includes("bull") || key.includes("pos")) return "bull";
  if (key.includes("bear") || key.includes("neg")) return "bear";
  if (key.includes("neutral")) return "flat";
  return null;
}

function sentimentLabelCn(
  label: string | null | undefined,
  score: number | null | undefined,
  scale: ScoreScale
): { text: string; cls: string } {
  const s = typeof score === "number" && Number.isFinite(score) ? score : null;
  // The backend label wins; without one, fall back to that scale's own thresholds.
  const tone = labelTone(label) ?? scoreTone(s, scale);
  const word = tone === "bull" ? "偏多" : tone === "bear" ? "偏空" : "中性";
  const cls = tone === "bull" ? "text-bull" : tone === "bear" ? "text-bear" : "text-text-2";
  return { text: s != null ? `${word} ${formatScore(s, scale)}` : word, cls };
}

export default function MarketSentimentPage() {
  const { notify } = useToast();
  const { meta } = useMarketScope();
  const marketQ = useSentimentMarket();
  const newsQ = useSentimentNews();
  const socialQ = useSentimentSocial();
  const hotspotsQ = useHotspotsFeed();
  const { data } = marketQ;
  const { data: news } = newsQ;
  const { data: social } = socialQ;
  const { data: hotspots } = hotspotsQ;
  const analyze = useAnalyzeSentiment();
  const [sampleText, setSampleText] = useState("");

  // A read that has not succeeded yet must never render as an empty feed.
  const feedsLoading = hotspotsQ.isLoading || newsQ.isLoading || socialQ.isLoading;
  const feedsFailed = hotspotsQ.isError || newsQ.isError || socialQ.isError || marketQ.isError;
  const retryAll = () => {
    void hotspotsQ.refetch();
    void newsQ.refetch();
    void socialQ.refetch();
    void marketQ.refetch();
  };

  const hotspotItems = hotspots?.items ?? [];
  const liveNewsItems = hotspotItems.filter((h) => !SOCIAL_HOTSPOT_SOURCES.has(String(h.source ?? "").toLowerCase()));
  const liveSocialItems = hotspotItems.filter((h) => SOCIAL_HOTSPOT_SOURCES.has(String(h.source ?? "").toLowerCase()));

  const mergedNews =
    liveNewsItems.length > 0
      ? liveNewsItems.map((h) => ({
          id: h.id,
          title: h.title,
          source: formatHotspotSourceCn(h.source),
          url: h.url,
          score: h.sentiment_score,
          scale: "signed" as ScoreScale,
          label: h.sentiment_label,
          heat: h.heat_score,
          tickers: h.tickers ?? [],
          publishedAt: h.published_at,
        }))
      : (news ?? []).map((n, idx) => ({
          id: `db-news-${idx}`,
          title: String(n.title ?? n.headline ?? n.content ?? n.text ?? "市场新闻"),
          source: formatHotspotSourceCn(String(n.source ?? "news")),
          url: typeof n.url === "string" ? n.url : undefined,
          score: numOrNull(n.score),
          scale: "unit" as ScoreScale,
          label: typeof n.sentiment === "string" ? n.sentiment : null,
          heat: null as number | null,
          tickers: [] as string[],
          publishedAt: typeof n.timestamp === "string" ? n.timestamp : null,
        }));

  const mergedSocial =
    liveSocialItems.length > 0
      ? liveSocialItems.map((h) => ({
          id: h.id,
          title: h.title,
          source: formatHotspotSourceCn(h.source),
          url: h.url,
          score: h.sentiment_score,
          scale: "signed" as ScoreScale,
          label: h.sentiment_label,
          heat: h.heat_score,
          publishedAt: h.published_at,
        }))
      : (social ?? []).map((s, idx) => ({
          id: `db-social-${idx}`,
          title: String(s.text ?? s.summary ?? s.topic ?? "社交信号"),
          source: formatHotspotSourceCn(String(s.platform ?? s.source ?? "social")),
          url: typeof s.url === "string" ? s.url : undefined,
          score: numOrNull(s.score),
          scale: "unit" as ScoreScale,
          label: typeof s.sentiment === "string" ? s.sentiment : null,
          heat: null as number | null,
          publishedAt: typeof s.timestamp === "string" ? s.timestamp : null,
        }));

  const raw = (data ?? {}) as Record<string, unknown>;
  const rawStateKey = String(raw.state ?? "").toLowerCase();
  const hasLiveFeed = hotspotItems.length > 0;
  const stateKey = hasLiveFeed && rawStateKey === "data_source_unavailable" ? "healthy" : rawStateKey;
  const stateInfo = STATE_LABELS[stateKey] ?? {
    label: hasLiveFeed ? "实时在线" : "待同步",
    cls: hasLiveFeed ? "bg-bull-soft text-bull" : "bg-surface text-text-3",
    dot: hasLiveFeed ? "bg-bull" : "bg-text-3",
    hint: hasLiveFeed ? "已接入实时快讯与情绪源" : "",
  };
  const stateChip = feedsFailed
    ? { label: "读取失败", cls: "bg-bear-soft text-bear", dot: "bg-bear" }
    : feedsLoading
    ? { label: "读取中", cls: "bg-surface text-text-3", dot: "bg-text-3" }
    : stateInfo;
  const reasonCodes = hasLiveFeed
    ? []
    : Array.isArray(raw.reason_codes)
    ? (raw.reason_codes as string[])
    : [];

  const parsedOverview = parseOverviewItems(raw.market_overview);
  const tickerOverview: OverviewItem[] = (() => {
    if (parsedOverview.length > 0 || hotspotItems.length === 0) return parsedOverview;
    const byTicker = new Map<string, { sum: number; count: number }>();
    for (const h of hotspotItems) {
      const sc = Number(h.sentiment_score);
      if (h.sentiment_score == null || !Number.isFinite(sc)) continue;
      for (const tk of h.tickers ?? []) {
        const key = tk.toUpperCase();
        const prev = byTicker.get(key) ?? { sum: 0, count: 0 };
        prev.sum += sc;
        prev.count += 1;
        byTicker.set(key, prev);
      }
    }
    return Array.from(byTicker.entries())
      .sort((a, b) => b[1].count - a[1].count)
      .slice(0, 9)
      .map(([sym, st]) => ({
        label: sym,
        score: st.count > 0 ? st.sum / st.count : null,
        scale: "signed" as ScoreScale,
        count: st.count,
      }));
  })();
  const overviewItems = tickerOverview;

  const fngFromLive = extractFearGreedScore(hotspotItems);
  // Only items that carry a score may move the average; a missing score is unknown, not neutral.
  const scoredHotspots = hotspotItems.filter(
    (h) => h.sentiment_score != null && Number.isFinite(Number(h.sentiment_score))
  );
  const avgHotspotTemp =
    scoredHotspots.length > 0
      ? Math.min(
          100,
          Math.max(
            0,
            Math.round(
              ((scoredHotspots.reduce((acc, h) => acc + Number(h.sentiment_score), 0) /
                scoredHotspots.length +
                1) *
                50)
            )
          )
        )
      : null;
  const indexReading = resolveTemperature(raw, overviewItems);
  const temperature = indexReading?.value ?? fngFromLive ?? avgHotspotTemp;
  // A reading folded from sentiment scores is not a published Fear & Greed index and must not
  // be labelled as one.
  const temperatureIsProxy =
    temperature != null && (indexReading ? indexReading.source === "proxy" : fngFromLive == null);
  const clampedScore = temperature ?? 50;
  const tempLabel =
    temperature == null
      ? "暂无读数"
      : clampedScore >= 75
      ? "极度贪婪 / 过热"
      : clampedScore >= 55
      ? "偏多乐观"
      : clampedScore >= 45
      ? "中性均衡"
      : clampedScore >= 25
      ? "谨慎偏空"
      : "极度恐慌";

  const [lastAnalysis, setLastAnalysis] = useState<{
    symbol: string;
    label: string;
    score: number | null;
    confidence?: number;
    text: string;
  } | null>(null);

  const handleAnalyze = () => {
    const text =
      sampleText.trim() ||
      `${meta.label} ${meta.defaultSymbol} 当前市场情绪、新闻催化与资金流向综合研判`;
    analyze.mutate(
      { symbol: meta.defaultSymbol, text },
      {
        onSuccess: (res) => {
          const r = (res ?? {}) as Record<string, unknown>;
          const lbl = String(r.label ?? r.sentiment ?? "neutral");
          const score = r.score != null && Number.isFinite(Number(r.score)) ? Number(r.score) : null;
          const conf = r.confidence != null ? Number(r.confidence) : undefined;
          setLastAnalysis({ symbol: meta.defaultSymbol, label: lbl, score, confidence: conf, text });
          setSampleText("");
          notify("情绪分析已完成", `${meta.defaultSymbol} 评级 ${lbl} (${score != null ? score.toFixed(2) : "—"})`, "bull");
        },
        onError: (e) => notify("分析受阻", e instanceof Error ? e.message : "请检查数据源或服务状态", "bear"),
      }
    );
  };

  // `/api/sentiment/analyze` returns a 0..1 magnitude plus a label — never a signed score.
  const analysisTone = labelTone(lastAnalysis?.label) ?? "flat";

  return (
    <div className="w-full space-y-4 px-5 py-4 xl:px-7 2xl:px-8">
      <FadeIn index={0}>
        <PageHeader
          eyebrow="MARKET SENTIMENT"
          title="市场情绪"
          subtitle="聚合新闻、社交与链上信号的市场情绪视图，支持即时文本情绪评分"
          trailing={
            <div className="flex flex-wrap items-center gap-2">
              <span className={cn("inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold", stateChip.cls)}>
                <span className={cn("size-1.5 rounded-full", stateChip.dot)} />
                {stateChip.label}
              </span>
              <VoltButton size="sm" variant="primary" disabled={analyze.isPending} onClick={handleAnalyze}>
                <Sparkles className="size-3.5" /> {analyze.isPending ? "分析中…" : `分析 ${meta.defaultSymbol} 情绪`}
              </VoltButton>
            </div>
          }
        />
      </FadeIn>

      {feedsFailed && (
        <FadeIn index={1}>
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-bear/25 bg-bear/10 px-4 py-3">
            <AlertTriangle className="size-4 shrink-0 text-bear" />
            <div className="flex-1">
              <div className="text-[12.5px] font-semibold text-text">情绪情报读取失败</div>
              <div className="mt-0.5 text-[11.5px] text-text-2">
                无法连接情绪服务。下方空白不代表“没有情报”，当前无法确认市场情绪读数。
              </div>
            </div>
            <VoltButton size="sm" variant="secondary" onClick={retryAll}>
              重试
            </VoltButton>
          </div>
        </FadeIn>
      )}

      {(stateKey === "data_source_unavailable" || stateKey === "degraded") && (
        <FadeIn index={1}>
          <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-warn/25 bg-warn/10 px-4 py-3">
            <Database className="size-4 shrink-0 text-warn" />
            <div className="flex-1">
              <div className="text-[12.5px] font-semibold text-text">{stateInfo.hint}</div>
              {reasonCodes.length > 0 && (
                <div className="mt-0.5 text-[11.5px] text-text-2">
                  {reasonCodes.map((c) => REASON_LABELS[c] ?? c).join("；")}
                </div>
              )}
            </div>
            <Link
              to="/settings?tab=connections&group=feed"
              className="flex shrink-0 items-center gap-1 rounded-full border border-warn/30 bg-card px-3 py-1 text-[11.5px] font-semibold text-warn transition hover:bg-warn/15"
            >
              配置情报源 <ArrowRight className="size-3" />
            </Link>
          </div>
        </FadeIn>
      )}

      {/* 即时文本情绪打分输入栏 */}
      {lastAnalysis && (
        <FadeIn index={1}>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-accent/35 bg-accent-soft/45 px-4 py-3 text-[12.5px]">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="font-mono font-bold text-text">{lastAnalysis.symbol}</span>
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold uppercase",
                    analysisTone === "bull"
                      ? "bg-bull-soft text-bull"
                      : analysisTone === "bear"
                      ? "bg-bear-soft text-bear"
                      : "bg-surface text-text-2"
                  )}
                >
                  {lastAnalysis.label} · {lastAnalysis.score != null ? lastAnalysis.score.toFixed(2) : "—"}
                  {lastAnalysis.confidence != null ? ` (${Math.round(lastAnalysis.confidence * 100)}%)` : ""}
                </span>
              </div>
              <div className="mt-1 truncate text-[11.5px] text-text-2">{lastAnalysis.text}</div>
            </div>
            <button
              type="button"
              onClick={() => setLastAnalysis(null)}
              className="text-[11px] text-text-3 hover:text-text"
            >
              收起
            </button>
          </div>
        </FadeIn>
      )}
      <FadeIn index={1}>
        <VoltCard className="p-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <input
              value={sampleText}
              onChange={(e) => setSampleText(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAnalyze()}
              placeholder={`输入新闻标题或社媒观点对 ${meta.defaultSymbol} 进行实时 NLP 情绪打分（留空则执行默认综合情绪采样）…`}
              className="min-w-[240px] flex-1 rounded-xl border border-border bg-surface px-3.5 py-2 text-[13px] text-text focus:border-accent"
            />
            <VoltButton size="sm" variant="secondary" disabled={analyze.isPending} onClick={handleAnalyze}>
              <Sparkles className="size-3.5" /> 提交打分
            </VoltButton>
          </div>
        </VoltCard>
      </FadeIn>

      {/* 市场温度与标的概览 */}
      <FadeIn index={2}>
        <VoltCard className="p-5">
          <div className="grid grid-cols-1 items-center gap-6 md:grid-cols-[240px_1fr]">
            <div className="space-y-2.5 border-b border-border pb-4 md:border-b-0 md:border-r md:pb-0 md:pr-6">
              <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                {temperatureIsProxy ? "市场温度（情绪折算）" : "市场温度指数 (Fear & Greed)"}
              </div>
              <div className="flex items-baseline gap-2">
                <span
                  className={cn(
                    "tnum font-display text-4xl font-bold",
                    temperature == null
                      ? "text-text-3"
                      : clampedScore >= 75
                      ? "text-bear"
                      : clampedScore >= 50
                      ? "text-bull"
                      : "text-warn"
                  )}
                >
                  {temperature != null ? clampedScore : "—"}
                </span>
                <span className="font-mono text-xs text-text-3">/ 100</span>
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-surface">
                <div
                  className={cn(
                    "h-full rounded-full transition-all duration-500",
                    clampedScore >= 75 ? "bg-bear" : clampedScore >= 50 ? "bg-bull" : "bg-warn"
                  )}
                  style={{ width: `${temperature != null ? clampedScore : 0}%` }}
                />
              </div>
              <div className="font-mono text-[11px] font-medium text-text-2">{tempLabel}</div>
              {temperatureIsProxy && (
                <div className="font-mono text-[10.5px] text-text-3">
                  由新闻/社媒情绪得分折算，非官方恐慌贪婪指数
                </div>
              )}
            </div>

            <div>
              <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <Activity className="size-4 text-accent-text" />
                市场总览指标 ({overviewItems.length})
              </div>
              {overviewItems.length > 0 ? (
                <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {overviewItems.map((item) => {
                    const tone = scoreTone(item.score, item.scale);
                    return (
                      <div key={item.label} className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface px-3.5 py-2.5">
                        <div className="flex min-w-0 items-center gap-2">
                          {/^[A-Z0-9]{2,10}(\/[A-Z]{2,5}|\.(SH|SZ|HK))?$/.test(item.label) && (
                            <SymbolIcon symbol={item.label} size={20} />
                          )}
                          <div className="min-w-0">
                            <div className="truncate font-mono text-xs font-semibold text-text">{item.label}</div>
                            {item.count != null && (
                              <div className="font-mono text-[11px] text-text-3">{item.count} 条样本</div>
                            )}
                          </div>
                        </div>
                        <span
                          className={cn(
                            "tnum font-mono text-[13px] font-bold",
                            tone === "bull" ? "text-bull" : tone === "bear" ? "text-bear" : "text-text"
                          )}
                        >
                          {item.score != null ? formatScore(item.score, item.scale) : item.rawValue ?? "—"}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <EmptyState
                  compact
                  icon={marketQ.isError ? <AlertTriangle /> : <Activity />}
                  title={marketQ.isError ? "情绪指标读取失败" : "暂无情绪指标"}
                  description={
                    marketQ.isError
                      ? "无法连接情绪服务，当前无法确认市场温度与多空情绪。"
                      : "情绪聚合器产出数据或点击上方「提交打分」后，市场温度与多空情绪会显示在这里。"
                  }
                />
              )}
            </div>
          </div>
        </VoltCard>
      </FadeIn>

      {/* 新闻与社交情绪双流 */}
      <div className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-2">
        <FadeIn index={3} className="h-full">
          <VoltCard className="h-full p-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <Newspaper className="size-4 text-accent-text" />
                实时快讯与新闻情报流 ({mergedNews.length})
              </div>
              <Link
                to="/settings?tab=connections&group=feed"
                className="inline-flex min-h-[24px] items-center font-mono text-[11px] text-text-3 transition hover:text-accent-text"
              >
                管理情报源 →
              </Link>
            </div>
            {feedsLoading ? (
              <div className="space-y-2">
                {[0, 1, 2, 3].map((i) => (
                  <div key={i} className="h-12 animate-pulse rounded-xl bg-surface" />
                ))}
              </div>
            ) : mergedNews.length === 0 ? (
              <div className="py-6 text-center text-xs text-text-3">
                {hotspotsQ.isError || newsQ.isError
                  ? "新闻情报源读取失败，无法确认是否存在条目。"
                  : "暂无最新新闻情绪条目。"}
              </div>
            ) : (
              <div className="divide-y divide-border">
                {mergedNews.slice(0, 12).map((n) => {
                  const sent = sentimentLabelCn(n.label, n.score, n.scale);
                  const time = feedTimeCn(n.publishedAt);
                  return (
                    <div key={n.id} className="py-2.5 text-xs">
                      {n.url ? (
                        <a
                          href={n.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="group flex min-h-[20px] items-start justify-between gap-2 font-medium text-text transition hover:text-accent-text"
                        >
                          <span className="leading-snug">{n.title}</span>
                          <ExternalLink className="mt-0.5 size-3 shrink-0 text-text-3 opacity-70 group-hover:text-accent-text" />
                        </a>
                      ) : (
                        <div className="font-medium leading-snug text-text">{n.title}</div>
                      )}
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-text-3">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-surface px-1.5 py-0.5 text-text-2">{n.source}</span>
                          {time && <span title={`发布于 ${time.full}`}>{time.short}</span>}
                          {n.heat != null && <span>热度 {Math.round(n.heat)}</span>}
                          {n.tickers.slice(0, 2).map((tk) => (
                            <span key={tk} className="rounded bg-accent-soft px-1.5 py-0.5 text-accent-text">
                              {tk}
                            </span>
                          ))}
                        </div>
                        <span className={cn("font-semibold", sent.cls)}>{sent.text}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </VoltCard>
        </FadeIn>

        <FadeIn index={4} className="h-full">
          <VoltCard className="h-full p-5">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-text-2">
                <MessageSquare className="size-4 text-accent-text" />
                宏观情绪与社交信号 ({mergedSocial.length})
              </div>
            </div>
            {feedsLoading ? (
              <div className="space-y-2">
                {[0, 1, 2, 3].map((i) => (
                  <div key={i} className="h-12 animate-pulse rounded-xl bg-surface" />
                ))}
              </div>
            ) : mergedSocial.length === 0 ? (
              <div className="py-6 text-center text-xs text-text-3">
                {hotspotsQ.isError || socialQ.isError
                  ? "社交情报源读取失败，无法确认是否存在条目。"
                  : "暂无社交情绪条目，可在「外部连接 → 消息」中接入恐慌贪婪指数或 X 社交源。"}
              </div>
            ) : (
              <div className="divide-y divide-border">
                {mergedSocial.slice(0, 10).map((s) => {
                  const sent = sentimentLabelCn(s.label, s.score, s.scale);
                  const time = feedTimeCn(s.publishedAt);
                  return (
                    <div key={s.id} className="py-2.5 text-xs">
                      {s.url ? (
                        <a
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="group flex min-h-[20px] items-start justify-between gap-2 font-medium text-text transition hover:text-accent-text"
                        >
                          <span className="leading-snug">{s.title}</span>
                          <ExternalLink className="mt-0.5 size-3 shrink-0 text-text-3 opacity-70 group-hover:text-accent-text" />
                        </a>
                      ) : (
                        <div className="font-medium leading-snug text-text">{s.title}</div>
                      )}
                      <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-text-3">
                        <span className="flex items-center gap-1.5">
                          <span className="rounded bg-surface px-1.5 py-0.5 text-text-2">{s.source}</span>
                          {time && <span title={`发布于 ${time.full}`}>{time.short}</span>}
                        </span>
                        <span className={cn("font-semibold", sent.cls)}>{sent.text}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </VoltCard>
        </FadeIn>
      </div>
    </div>
  );
}
