import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  Check,
  Clock,
  Eye,
  FileClock,
  Flame,
  Layers,
  Pause,
  Play,
  Radar as RadarIcon,
  Radio,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Swords,
} from "lucide-react";
import { AnimatedNumber, SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { DeskChart, type DeskCandle, type DeskMarker, type DeskPriceLine } from "@/components/desk/DeskChart";
import { EmptyState } from "@/components/shell/EmptyState";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import { api } from "@/lib/api";
import { feedTimeCn, formatHotspotSourceCn, formatPct, formatPrice, formatSignedPct, formatVolume, signedTone } from "@/lib/format";
import { useHotspotsFeed, useManipulationSimilarCases, useManipulationStrategyImpact } from "@/lib/hooks";
import { currencyPrefixForSymbol, isEquitySymbol, isEquityTimeframeSupported } from "@/lib/market";
import { VOLUME_RATIO_HINT, VOLUME_RATIO_LABEL, formatVolumeRatio, volumeRatioCap } from "@/lib/volumeRatio";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";
import type {
  ManipulationCaseDetail,
  ManipulationCaseSummary,
  ManipulationEvidenceLayer,
  ManipulationScore,
  ScannerHitItem,
  SectorHeatmapEntry,
} from "@/lib/types";
import type { RadarViewMode } from "./RadarTopBar";
import {
  componentScorePct,
  formatManipulationTypeCn,
  formatRiskLevelCn,
  formatStageCn,
  FSM_STAGES,
  isCaseClosed,
  isPlainAsciiSentence,
  LAYER_LABELS,
  normalizeEvidenceFeatures,
  normalizePct,
  normalizeStageKey,
} from "./radarHelpers";

export { normalizeEvidenceFeatures };

/** Reading bands per evidence layer. Keyed by layer key so the strip can never drift from LAYER_LABELS. */
const LAYER_HINTS: Record<string, { danger: string; warn: string; calm: string }> = {
  A_price: { danger: "插针高危", warn: "关注", calm: "平稳" },
  B_orderbook: { danger: "撤单诱捕", warn: "偏薄", calm: "正常" },
  C_onchain: { danger: "高度控盘", warn: "偏集中", calm: "分散" },
  D_social: { danger: "舆情过热", warn: "热度升温", calm: "平静" },
  E_cross_market: { danger: "极端挤压", warn: "升温", calm: "温和" },
};

interface RealCaseStep {
  step: number;
  time: string;
  tsSec: number | null;
  phase: string;
  title: string;
  detail: string;
  metric: string;
  tone: "warn" | "bear" | "bull";
}

function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${mm}-${dd} ${hh}:${mi}`;
}

function toUnixSec(iso?: string | null): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

function nearestCandleTime(candles: DeskCandle[], tsSec: number | null, fallbackRatio: number): number {
  if (candles.length === 0) return 0;
  if (tsSec !== null) {
    let best = candles[0];
    let bestDiff = Math.abs(candles[0].time - tsSec);
    for (const c of candles) {
      const diff = Math.abs(c.time - tsSec);
      if (diff < bestDiff) {
        best = c;
        bestDiff = diff;
      }
    }
    return best.time;
  }
  const idx = Math.min(candles.length - 1, Math.max(0, Math.round(fallbackRatio * (candles.length - 1))));
  return candles[idx].time;
}

/** Rounded 0..100 percent, or null when the source is absent — an unknown value never becomes 0. */
function roundPct(val: number | null | undefined): number | null {
  return val === null || val === undefined || !Number.isFinite(val) ? null : Math.round(val);
}

/** `evidence_layers[].score` is a 0..1 fraction (rescale to 0..100); null when the layer has no score. */
function layerPct(score: number | null | undefined): number | null {
  return score === null || score === undefined || !Number.isFinite(score) ? null : normalizePct(score);
}

/**
 * A layer the engine marked unavailable still ships `score: 0.0` — that is the absence of a
 * measurement, not a clean reading, so it must resolve to null instead of a rendered zero.
 */
function measuredLayerPct(layer?: ManipulationEvidenceLayer | null): number | null {
  if (!layer || layer.available === false) return null;
  return layerPct(layer.score);
}

/**
 * Center Elevated Forensic Stage with strict separation between:
 * - `live` (实时监控): calm normal-state UX, zero fake manipulation markers, zero lifecycle stepper
 * - `cases` (历史操纵案例): event-driven case dossier, auto-adapted window (no 5m/15m/1h switcher),
 *   connected 5-stage lifecycle stepper, and ONLY real timeline markers.
 */
export function RadarReplayStage({
  viewMode,
  symbol,
  lead,
  leadScorePct,
  activeCase,
  caseDetail,
  activeHit,
  sectorHeatmap,
  radarSector,
  onSelectSector,
  onOpenCreate,
  onJumpToCase,
}: {
  viewMode: RadarViewMode;
  symbol: string;
  lead?: ManipulationScore;
  /** null = no score row for this symbol; must render as "—", never as 0. */
  leadScorePct: number | null;
  activeCase?: ManipulationCaseSummary;
  caseDetail?: ManipulationCaseDetail;
  activeHit?: ScannerHitItem;
  sectorHeatmap: SectorHeatmapEntry[];
  radarSector: string;
  onSelectSector: (sectorId: string) => void;
  onOpenCreate: (mode?: "realtime" | "historical") => void;
  onJumpToCase?: (c: ManipulationCaseSummary) => void;
}) {
  const { palette, isDark, isCnPolarity } = useTheme();
  // Live surveillance uses a clean chart zoom (intraday 1h / swing 4h / daily 1d); cases auto-adapt with zero manual picker
  const [liveChartZoom, setLiveChartZoom] = useState<"1h" | "4h" | "1d">("1h");
  const [caseDaily, setCaseDaily] = useState(false);
  const [stepIdx, setStepIdx] = useState(0);
  const [autoReplay, setAutoReplay] = useState(false);
  const [liveTab, setLiveTab] = useState<"fingerprint" | "micro" | "sectors">("fingerprint");
  const [caseTab, setCaseTab] = useState<"fingerprint" | "micro" | "precedents">("fingerprint");
  const [selectedLayerKey, setSelectedLayerKey] = useState<string>("D_social");

  useEffect(() => {
    setCaseDaily(false);
  }, [activeCase?.id]);

  const isEquity = isEquitySymbol(symbol);
  // The equity upstream publishes no 4h bars and the backend refuses them, so an equity
  // symbol always charts at a bar size that can be served.
  const liveZoom: "1h" | "4h" | "1d" =
    isEquity && !isEquityTimeframeSupported(liveChartZoom) ? "1h" : liveChartZoom;
  const effectiveTimeframe = viewMode === "cases" ? (caseDaily ? "1d" : "1h") : liveZoom;
  const effectiveLimit = viewMode === "cases" ? 500 : 240;

  const { data: hotspotsData } = useHotspotsFeed(symbol);
  const socialFeedItems = hotspotsData?.items ?? [];

  const { data: similarData } = useManipulationSimilarCases(
    viewMode === "cases" ? (activeCase?.id ?? null) : null
  );
  const { data: impactData } = useManipulationStrategyImpact(
    viewMode === "cases" ? (activeCase?.id ?? null) : null
  );

  const candlesQ = useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["radar", "candles", symbol, effectiveTimeframe, effectiveLimit],
    queryFn: () =>
      api.get<{ candles: DeskCandle[]; effective_timeframe?: string }>(
        `/api/v2/trace/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(effectiveTimeframe)}&limit=${effectiveLimit}`
      ),
    staleTime: 30_000,
    retry: false,
    enabled: Boolean(symbol) && (viewMode === "live" || Boolean(activeCase)),
    refetchInterval: viewMode === "live" ? 15_000 : false,
  });

  // `keepPreviousData` keeps the previous key's bars while the new key loads; rendering them
  // would attribute another symbol or timeframe's prices to this one.
  const candles = candlesQ.isPlaceholderData ? [] : (candlesQ.data?.candles ?? []);
  const candlesLoading = candlesQ.isLoading || candlesQ.isPlaceholderData;
  const servedTimeframe = candlesQ.isPlaceholderData ? undefined : candlesQ.data?.effective_timeframe;
  const timeframeMismatch =
    servedTimeframe != null && servedTimeframe !== effectiveTimeframe ? servedTimeframe : null;

  const isScoreUnknown = leadScorePct === null;
  const isDanger = leadScorePct !== null && leadScorePct >= 65;
  const isWarn = !isDanger && leadScorePct !== null && leadScorePct >= 40;
  const ccy = currencyPrefixForSymbol(symbol);
  // An unmeasured 24h change carries a placeholder 0 on the wire; it must not render as a
  // measured +0.00%.
  const chg24h =
    activeHit && activeHit.change_24h_known !== false && Number.isFinite(activeHit.change_24h_pct)
      ? activeHit.change_24h_pct
      : null;

  // Real case timeline steps — ONLY populated in `cases` mode from REAL backend timeline / case record (zero fabrication)
  const realCaseSteps = useMemo<RealCaseStep[]>(() => {
    if (viewMode !== "cases" || !activeCase) return [];
    const timeline = caseDetail?.timeline ?? [];
    if (timeline.length > 0) {
      return timeline.map((ev, i) => {
        const st = ev.stage.toLowerCase();
        const conf = ev.confidence != null ? `${Math.round(normalizePct(ev.confidence))}%` : "已确认";
        const iso = ev.timestamp ?? ev.entered_at;
        const rawRationale = caseDetail?.trading_signal?.aggressive?.rationale;
        const cnRationale = rawRationale && !isPlainAsciiSentence(rawRationale) ? rawRationale : null;
        return {
          step: i + 1,
          time: fmtDateTime(iso),
          tsSec: toUnixSec(iso),
          phase: formatStageCn(st),
          title: `进入「${formatStageCn(st)}」`,
          detail:
            i === timeline.length - 1 && cnRationale
              ? cnRationale
              : `案件演化至「${formatStageCn(st)}」阶段，模型置信度 ${conf}。`,
          metric: `置信 ${conf}`,
          tone:
            st === "collapse" || st === "distribute" || st === "markdown"
              ? "bear"
              : st === "accumulating" || st === "accumulate"
              ? "bull"
              : "warn",
        };
      });
    }
    const st = (caseDetail?.lifecycle_stage ?? activeCase.lifecycle_stage ?? "suspected").toLowerCase();
    const conf = `${Math.round(normalizePct(caseDetail?.confidence ?? activeCase.confidence))}%`;
    const typeCn = formatManipulationTypeCn(activeCase.manipulation_type);
    return [
      {
        step: 1,
        time: fmtDateTime(activeCase.created_at),
        tsSec: toUnixSec(activeCase.created_at),
        phase: formatStageCn(st),
        title: `立案确认：${typeCn}`,
        detail: `系统于 ${fmtDateTime(activeCase.created_at)} 识别并归档「${typeCn}」案件，当前状态：${formatStageCn(st)}。`,
        metric: `置信 ${conf}`,
        tone: st === "collapse" || st === "distribute" ? "bear" : "warn",
      },
    ];
  }, [viewMode, activeCase, caseDetail]);

  useEffect(() => {
    setStepIdx(Math.max(0, realCaseSteps.length - 1));
    setAutoReplay(false);
  }, [activeCase?.id, realCaseSteps.length]);

  useEffect(() => {
    if (!autoReplay || realCaseSteps.length <= 1) return;
    const t = window.setInterval(() => {
      setStepIdx((prev) => {
        if (prev >= realCaseSteps.length - 1) {
          setAutoReplay(false);
          return prev;
        }
        return prev + 1;
      });
    }, 1400);
    return () => window.clearInterval(t);
  }, [autoReplay, realCaseSteps.length]);

  const curCaseStep = realCaseSteps[stepIdx] ?? realCaseSteps[realCaseSteps.length - 1];

  const chartColors = useMemo(() => {
    const isCyber = palette === "cyber";
    const greenHex = isCyber ? "#00ff9d" : "#3df584";
    const redHex = isCyber ? "#ff3b3b" : "#ff4d6d";
    const bullHex = isCnPolarity ? redHex : greenHex;
    const bearHex = isCnPolarity ? greenHex : redHex;
    const accentHex = isCyber ? "#00ff9d" : "#d8ff3d";
    const warnHex = isCyber ? "#ffb800" : "#ffb84d";
    return { bullHex, bearHex, accentHex, warnHex };
  }, [palette, isCnPolarity]);

  const priceLines = useMemo<DeskPriceLine[]>(() => {
    if (candles.length === 0) return [];
    const highs = candles.map((c) => c.high);
    const lows = candles.map((c) => c.low);
    const peak = Math.max(...highs);
    const trough = Math.min(...lows);
    const out: DeskPriceLine[] = [
      { price: peak, color: chartColors.bearHex, title: "区间高点", dashed: true },
      { price: trough, color: chartColors.bullHex, title: "区间低点", dashed: true },
    ];
    if (viewMode === "live" && activeHit?.price) {
      out.push({ price: activeHit.price, color: chartColors.accentHex, title: "当前监控价", dashed: false });
    }
    return out;
  }, [candles, viewMode, activeHit, chartColors]);

  // HONEST MARKERS:
  // - Live mode: ZERO fabricated manipulation arrows! Clean K-line unless truly needed.
  // - Cases mode: ONLY real case timeline events mapped to actual candle timestamps!
  const markers = useMemo<DeskMarker[]>(() => {
    if (candles.length === 0) return [];
    if (viewMode === "live") {
      return [];
    }
    const total = Math.max(1, realCaseSteps.length);
    return realCaseSteps.slice(0, stepIdx + 1).map((st, idx) => ({
      time: nearestCandleTime(candles, st.tsSec, (idx + 1) / (total + 1)),
      position: st.tone === "bull" ? "belowBar" : "aboveBar",
      color:
        st.tone === "bear"
          ? chartColors.bearHex
          : st.tone === "bull"
          ? chartColors.bullHex
          : chartColors.warnHex,
      shape: st.tone === "bull" ? "arrowUp" : st.tone === "bear" ? "arrowDown" : "circle",
      text: `${st.phase}`,
    }));
  }, [candles, viewMode, realCaseSteps, stepIdx, chartColors]);

  // Lead sub-scores arrive persisted on 0..100 (`componentScorePct`); evidence-layer scores are 0..1
  // (`layerPct`). Each side is resolved in its own unit BEFORE falling back — never mix the two inside
  // one `??` chain. A component nobody could measure is persisted as 0, so it resolves to null.
  const leadStopHunt = componentScorePct(lead?.stop_hunt_score, lead?.data_quality, "stop_hunt");
  const leadPumpDump = componentScorePct(lead?.pump_dump_score, lead?.data_quality, "pump_dump");
  const leadLiqTrap = componentScorePct(lead?.liquidity_trap_score, lead?.data_quality, "liquidity_trap");
  const leadHolder = componentScorePct(
    lead?.holder_concentration_score,
    lead?.data_quality,
    "holder_concentration",
    "layer_c",
  );
  const leadFundingSq = componentScorePct(
    lead?.funding_squeeze_score,
    lead?.data_quality,
    "funding_squeeze",
    "layer_e",
  );
  const leadManipulation = componentScorePct(lead?.manipulation_score, lead?.data_quality, "assessed");

  const stopHuntPct = roundPct(leadStopHunt ?? measuredLayerPct(caseDetail?.evidence_layers?.A_price));
  const pumpDumpPct = roundPct(leadPumpDump);
  const liqTrapPct = roundPct(leadLiqTrap ?? measuredLayerPct(caseDetail?.evidence_layers?.B_orderbook));
  const holderPct = roundPct(leadHolder ?? measuredLayerPct(caseDetail?.evidence_layers?.C_onchain));
  const fundingSqPct = roundPct(leadFundingSq ?? measuredLayerPct(caseDetail?.evidence_layers?.E_cross_market));

  const bFeatures = normalizeEvidenceFeatures(caseDetail?.evidence_layers?.B_orderbook?.features);
  const cFeatures = normalizeEvidenceFeatures(caseDetail?.evidence_layers?.C_onchain?.features);

  const layerFallbackScores: Record<string, number | null> = {
    A_price:
      leadStopHunt === null
        ? leadPumpDump
        : leadPumpDump === null
        ? leadStopHunt
        : Math.max(leadStopHunt, leadPumpDump),
    B_orderbook: leadLiqTrap,
    C_onchain: leadHolder,
    D_social: leadManipulation,
    E_cross_market: leadFundingSq,
  };
  const selectedLayerDetail = caseDetail?.evidence_layers?.[selectedLayerKey];
  const selectedLayerFeatures = normalizeEvidenceFeatures(selectedLayerDetail?.features);

  const layerEntries = Object.entries(LAYER_LABELS);
  const layerValues = layerEntries.map(([key, label]) => {
    // Precedence unchanged: measured evidence layer (0..1) first, then the lead sub-score fallback (0..100).
    const resolved = measuredLayerPct(caseDetail?.evidence_layers?.[key]) ?? layerFallbackScores[key];
    return { key, label, scorePct: roundPct(resolved) };
  });
  const hasLayerDanger = layerValues.some((v) => v.scorePct !== null && v.scorePct >= 65);

  /* ================= EMPTY STATE FOR HISTORICAL CASES MODE WHEN NO CASE EXISTS ================= */
  if (viewMode === "cases" && !activeCase) {
    return (
      <div className="quant-card flex min-h-[460px] min-w-0 flex-1 flex-col items-center justify-center rounded-2xl p-8 text-center xl:h-full">
        <EmptyState
          icon={<FileClock />}
          title="当前市场暂无历史操纵案例"
          description="系统仅在检出明确异常操纵特征或执行历史 K 线回溯建案后生成案例档案，不会对正常波动的标的强行贴上操纵标签。"
          action={
            <VoltButton variant="primary" icon={<FileClock className="size-4" />} onClick={() => onOpenCreate("historical")}>
              发起历史 K 线回溯建案
            </VoltButton>
          }
        />
      </div>
    );
  }

  const caseStageKey = caseDetail?.lifecycle_stage ?? activeCase?.lifecycle_stage ?? "suspected";
  const normCaseStage = normalizeStageKey(caseStageKey);
  const activeStageIdx = FSM_STAGES.findIndex((s) => s.key === normCaseStage);
  const caseConfPct = activeCase ? Math.round(normalizePct(caseDetail?.confidence ?? activeCase.confidence)) : 0;
  const caseResolved = isCaseClosed(caseStageKey);
  const caseTypeCn = formatManipulationTypeCn(caseDetail?.manipulation_type ?? activeCase?.manipulation_type);
  const outcome = caseDetail?.outcome;
  const hasCaseOutcome =
    viewMode === "cases" &&
    outcome &&
    (outcome.peak_price_change_pct != null || outcome.collapse_depth_pct != null);

  const renderMicrostructure = () => (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
      <div className="space-y-3">
        <div className="flex items-center gap-2 text-[13px] font-semibold text-text">
          <Flame className="size-4 text-accent-text" />
          <span>盘口与量价异常读数</span>
        </div>
        <div className="space-y-2.5">
          {[
            {
              label: "A · 猎杀止损插针",
              pct: stopHuntPct,
              note:
                stopHuntPct === null ? "未评分" : stopHuntPct >= 65 ? "插针高危" : stopHuntPct >= 40 ? "需关注" : "平稳",
              tone:
                stopHuntPct === null ? "unknown" : stopHuntPct >= 65 ? "bear" : stopHuntPct >= 40 ? "warn" : "bull",
            },
            {
              label: "A · 拉砸洗盘振幅",
              pct: pumpDumpPct,
              note:
                pumpDumpPct === null ? "未评分" : pumpDumpPct >= 65 ? "洗盘剧烈" : pumpDumpPct >= 40 ? "波动放大" : "温和",
              tone: pumpDumpPct === null ? "unknown" : pumpDumpPct >= 65 ? "warn" : "bull",
            },
            {
              label: "B · 盘口假墙 / 流动性陷阱",
              pct: liqTrapPct,
              note:
                liqTrapPct === null ? "未评分" : liqTrapPct >= 65 ? "疑似撤单诱捕" : liqTrapPct >= 40 ? "挂单偏薄" : "承接正常",
              tone:
                liqTrapPct === null ? "unknown" : liqTrapPct >= 65 ? "bear" : liqTrapPct >= 40 ? "warn" : "bull",
            },
          ].map((row) => (
            <div key={row.label} className="space-y-1">
              <div className="flex items-center justify-between text-[12px]">
                <span className="text-text-2">{row.label}</span>
                <span
                  className={cn(
                    "tnum font-mono font-semibold",
                    row.tone === "bear"
                      ? "text-bear"
                      : row.tone === "warn"
                      ? "text-warn"
                      : row.tone === "bull"
                      ? "text-bull"
                      : "text-text-3"
                  )}
                >
                  {row.pct === null ? "—" : `${row.pct}分`} · {row.note}
                </span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-surface">
                <div
                  className={cn(
                    "h-full rounded-full transition-all duration-500",
                    row.tone === "bear"
                      ? "bg-bear"
                      : row.tone === "warn"
                      ? "bg-warn"
                      : row.tone === "bull"
                      ? "bg-bull"
                      : "bg-text-3/30"
                  )}
                  style={{ width: `${row.pct === null ? 0 : Math.max(3, row.pct)}%` }}
                />
              </div>
            </div>
          ))}
        </div>
        {bFeatures.length > 0 && (
          <div className="pt-1">
            <div className="text-[10.5px] text-text-3">盘口特征评分（0–100，越高越异常）</div>
            <div className="mt-1 flex flex-wrap gap-1.5 font-mono text-[11px] text-text-2">
              {bFeatures.slice(0, 4).map((f) => (
                <span key={f.name} className="rounded-lg border border-border bg-surface px-2 py-0.5">
                  {f.name}: {f.value}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>

      <div className="space-y-4">
        <div className="flex items-center justify-between text-[13px]">
          <span className="flex items-center gap-2 font-semibold text-text">
            <Swords className="size-4 text-accent-text" />
            <span>筹码分布与合约压力</span>
          </span>
          {activeHit?.funding_rate != null && (
            <span className="tnum font-mono text-[11.5px] text-text-2">
              费率 {(activeHit.funding_rate * 100).toFixed(4)}%
            </span>
          )}
        </div>

        <div className="space-y-1.5">
          <div className="flex justify-between font-mono text-[11.5px]">
            <span
              className={cn("font-semibold", holderPct === null ? "text-text-3" : "text-bear")}
              title={holderPct === null ? "链上筹码数据不可用，大资金集中度未知" : undefined}
            >
              大资金集中度 {holderPct === null ? "—" : `${holderPct}%`}
            </span>
            <span
              className={cn("font-semibold", holderPct === null ? "text-text-3" : "text-bull")}
              title={holderPct === null ? "链上筹码数据不可用，市场分散筹码未知" : undefined}
            >
              市场分散筹码 {holderPct === null ? "—" : `${100 - holderPct}%`}
            </span>
          </div>
          <div className="flex h-3 w-full overflow-hidden rounded-full bg-surface">
            {holderPct === null ? (
              // Unknown concentration: neutral track only — never fabricate a 0/100 split.
              <div className="h-full w-full bg-text-3/20" />
            ) : (
              <>
                <div className="h-full bg-bear/85 transition-all duration-500" style={{ width: `${holderPct}%` }} />
                <div className="h-full bg-bull/70 transition-all duration-500" style={{ width: `${100 - holderPct}%` }} />
              </>
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 border-t border-border pt-3.5 text-[12px]">
          <div>
            <div className="text-[11px] text-text-3">E · 费率 / 合约挤压指数</div>
            <div
              className={cn(
                "tnum mt-1 font-display text-[18px] font-bold",
                fundingSqPct === null ? "text-text-3" : fundingSqPct >= 65 ? "text-bear" : "text-text"
              )}
              title={fundingSqPct === null ? "缺少资金费率与合约持仓数据，挤压指数未知" : undefined}
            >
              {fundingSqPct === null ? "—" : fundingSqPct} <span className="text-[12px] font-normal text-text-3">/ 100</span>
            </div>
          </div>
          <div>
            <div className="text-[11px] text-text-3">
              {cFeatures.length > 0 ? `${cFeatures[0].name}（评分）` : "24h 成交额"}
            </div>
            <div
              className="tnum mt-1 font-display text-[18px] font-bold text-text"
              title={cFeatures.length === 0 && !activeHit ? "未选中标的，且案件卷宗未返回链上特征" : undefined}
            >
              {cFeatures.length > 0 ? (
                <>
                  {cFeatures[0].value} <span className="text-[12px] font-normal text-text-3">/ 100</span>
                </>
              ) : activeHit && activeHit.quote_volume_24h_known !== false ? (
                formatVolume(activeHit.quote_volume_24h, ccy)
              ) : (
                "—"
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );

  const renderFingerprint = () => {
    const cx = 80;
    const cy = 80;
    const maxR = 56;
    const pointAt = (idx: number, pct: number) => {
      const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
      const r = (Math.max(0, pct) / 100) * maxR;
      return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)] as const;
    };
    // An unscored dimension has no radius: drawing one — even a small placeholder — would
    // show a level the backend never produced.
    const scoredCount = layerValues.filter((v) => v.scorePct !== null).length;
    const fullyScored = scoredCount === layerValues.length;
    const polygonPts = layerValues
      .map((v, i) => pointAt(i, v.scorePct ?? 0).map((n) => n.toFixed(1)).join(","))
      .join(" ");
    const rings = [33, 66, 100];

    return (
      <div className="grid grid-cols-1 items-center gap-6 @min-[580px]:grid-cols-[200px_minmax(0,1fr)]">
        <div className="mx-auto w-[168px] shrink-0">
          <svg
            viewBox="0 0 160 160"
            className="mx-auto size-[168px] overflow-visible"
            role="img"
            aria-label={`${symbol} 五维特征雷达图（${scoredCount}/${layerValues.length} 维已评分）`}
          >
            {rings.map((ring) => {
              const rPts = layerEntries
                .map((_, i) => pointAt(i, ring).map((n) => n.toFixed(1)).join(","))
                .join(" ");
              return (
                <polygon
                  key={ring}
                  points={rPts}
                  fill="none"
                  stroke="var(--border)"
                  strokeDasharray={ring < 100 ? "2 2" : undefined}
                />
              );
            })}
            {layerEntries.map((_, i) => {
              const [px, py] = pointAt(i, 100);
              const [lx, ly] = pointAt(i, 120);
              return (
                <g key={i}>
                  <line x1={cx} y1={cy} x2={px} y2={py} stroke="var(--border)" />
                  <text x={lx} y={ly + 4} textAnchor="middle" className="fill-text-2 font-mono text-[11px] font-bold">
                    {["A", "B", "C", "D", "E"][i]}
                  </text>
                </g>
              );
            })}
            {fullyScored && (
              <polygon
                points={polygonPts}
                fill={
                  hasLayerDanger
                    ? "color-mix(in srgb, var(--bear) 18%, transparent)"
                    : "color-mix(in srgb, var(--accent) 18%, transparent)"
                }
                stroke={hasLayerDanger ? "var(--bear)" : "var(--accent)"}
                strokeWidth="2"
              />
            )}
            {layerValues.map((v, i) => {
              if (v.scorePct === null) return null;
              const [vx, vy] = pointAt(i, v.scorePct);
              return (
                <g key={v.key}>
                  {!fullyScored && (
                    <line
                      x1={cx}
                      y1={cy}
                      x2={vx}
                      y2={vy}
                      stroke={hasLayerDanger ? "var(--bear)" : "var(--accent)"}
                      strokeWidth="2"
                      strokeLinecap="round"
                    />
                  )}
                  <circle
                    cx={vx}
                    cy={vy}
                    r={selectedLayerKey === v.key ? 4 : 2.6}
                    fill={
                      v.scorePct >= 65
                        ? "var(--bear)"
                        : selectedLayerKey === v.key
                        ? "var(--accent)"
                        : "var(--text-2)"
                    }
                  />
                </g>
              );
            })}
            {scoredCount === 0 && (
              <text x={cx} y={cy + 4} textAnchor="middle" className="fill-text-3 font-mono text-[10px]">
                暂无评分
              </text>
            )}
          </svg>
          {!fullyScored && (
            <p className="mt-1 text-center text-[11px] text-text-3">
              {scoredCount === 0 ? "五维均未评分" : `已评分 ${scoredCount}/${layerValues.length} 维`} · 未评分维度不绘制
            </p>
          )}
        </div>

        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-1.5 @min-[460px]:grid-cols-2">
            {layerValues.map(({ key, label, scorePct }) => {
              const active = selectedLayerKey === key;
              const danger = scorePct !== null && scorePct >= 65;
              return (
                <button
                  key={key}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelectedLayerKey(key)}
                  className={cn(
                    "flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left transition",
                    active
                      ? "border-accent bg-accent-soft/70"
                      : "border-border bg-surface/50 hover:border-border-hover hover:bg-surface"
                  )}
                >
                  <span className="shrink-0 whitespace-nowrap text-[12px] font-semibold text-text">{label}</span>
                  <div className="flex w-24 min-w-0 items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-card">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{
                          width: `${scorePct ?? 0}%`,
                          background: danger ? "var(--bear)" : "var(--accent)",
                        }}
                      />
                    </div>
                    <span
                      className={cn(
                        "tnum w-7 text-right font-mono text-[12px] font-bold",
                        scorePct === null ? "text-text-3" : danger ? "text-bear" : "text-accent-text"
                      )}
                      title={scorePct === null ? `${label}：该维度当前没有可用评分` : undefined}
                    >
                      {scorePct === null ? "—" : scorePct}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>

          <div className="rounded-xl border border-border bg-surface/50 px-4 py-3 text-[12.5px]">
            <div className="flex items-center justify-between gap-2 text-[11.5px]">
              <span className="font-semibold text-accent-text">
                {LAYER_LABELS[selectedLayerKey] ?? selectedLayerKey} · 维度解读
              </span>
              <span className="text-text-3">
                {/* `quality` is a measured coverage share on new cases but a constant on cases
                    persisted before that change, so it is never shown as a percentage here. */}
                {selectedLayerDetail
                  ? selectedLayerDetail.available
                    ? "数据源在线"
                    : "数据源待接入"
                  : lead
                  ? "实时采样"
                  : "待采样"}
              </span>
            </div>
            <p className="mt-1.5 leading-relaxed text-text-2">
              {selectedLayerDetail?.reason
                ? selectedLayerDetail.reason
                : layerFallbackScores[selectedLayerKey] !== null
                ? (() => {
                    const reading = Math.round(layerFallbackScores[selectedLayerKey]!);
                    // The band word must follow the reading — a 90/100 dimension is never "正常波动".
                    const band =
                      reading >= 65
                        ? "读数偏高，需警惕异常"
                        : reading >= 40
                        ? "读数中等，建议持续观察"
                        : "读数处于正常波动区间";
                    return `${symbol} 当前 ${LAYER_LABELS[selectedLayerKey]} 读数为 ${reading} / 100，${band}。`;
                  })()
                : `发起扫盘或体检后，将在此展示 ${symbol} 该维度的异常明细与特征值。`}
            </p>
            {selectedLayerFeatures.length > 0 && (
              <div className="mt-2">
                <div className="text-[10.5px] text-text-3">已测特征评分（0–100，越高越异常）</div>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {selectedLayerFeatures.slice(0, 4).map((f) => (
                    <span
                      key={f.name}
                      className="rounded-md border border-border bg-card px-2 py-0.5 font-mono text-[11px] text-text-2"
                    >
                      {f.name}: <span className="text-accent-text">{f.value}</span>
                    </span>
                  ))}
                </div>
              </div>
            )}
            {selectedLayerKey === "D_social" && socialFeedItems.length > 0 && (
              <div className="mt-3 space-y-1.5 border-t border-border pt-2.5">
                <div className="flex items-center justify-between font-mono text-[11px] text-text-3">
                  <span>实时舆情与快讯佐证（{socialFeedItems.length} 条）</span>
                  <Link to="/research?tab=sentiment" className="text-accent-text hover:underline">
                    查看全部情绪流 →
                  </Link>
                </div>
                {socialFeedItems.slice(0, 3).map((item) => {
                  const time = feedTimeCn(item.published_at);
                  return (
                  <div
                    key={item.id}
                    className="flex items-start justify-between gap-2 rounded-lg border border-border/70 bg-card/70 px-2.5 py-1.5 text-[11.5px]"
                  >
                    {item.url ? (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={item.title}
                        className="line-clamp-2 flex-1 text-text transition hover:text-accent-text hover:underline"
                      >
                        {item.title}
                      </a>
                    ) : (
                      <span className="line-clamp-2 flex-1 text-text" title={item.title}>
                        {item.title}
                      </span>
                    )}
                    <span className="shrink-0 text-right font-mono text-[11px] text-text-3">
                      <span className="block">{formatHotspotSourceCn(item.source)}</span>
                      {time && (
                        <span className="block" title={`发布于 ${time.full}`}>
                          {time.short}
                        </span>
                      )}
                    </span>
                  </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="quant-card min-w-0 flex-1 overflow-y-auto rounded-2xl xl:h-full">
      {/* ================= Section 1: Mode-Specific Hero + Chart ================= */}
      <section className="border-b border-border px-5 py-5 lg:px-6">
        {viewMode === "live" ? (
          <>
            {/* LIVE SURVEILLANCE HEADER (Honest calm state vs anomaly alert) */}
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-[12px] font-medium text-text-3">
                  <Radio className="size-3.5 text-bull" />
                  <SymbolIcon symbol={symbol} size="md" />
                  <span className="font-mono text-[14px] font-bold text-text">{symbol}</span>
                  {activeHit?.price != null && (
                    <span className="tnum font-mono text-[13px] font-semibold text-text-2">
                      {formatPrice(activeHit.price, symbol)}
                    </span>
                  )}
                  {chg24h != null && (
                    <span
                      className={cn(
                        "tnum rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold",
                        signedTone(chg24h, 2) === "bull"
                          ? "bg-bull-soft text-bull"
                          : signedTone(chg24h, 2) === "bear"
                            ? "bg-bear-soft text-bear"
                            : "bg-surface text-text-2"
                      )}
                    >
                      24h {formatSignedPct(chg24h, 2)}
                    </span>
                  )}
                  <span>· 实时盘面监控</span>
                </div>

                <div className="mt-2 flex flex-wrap items-baseline gap-3">
                  <div className="flex items-baseline gap-1">
                    {leadScorePct === null ? (
                      <span
                        className="font-display text-[44px] font-bold leading-none tracking-[-0.035em] text-text-3"
                        title="该标的当前没有操纵评分：扫描评分榜未覆盖该标的，或评分数据缺失"
                      >
                        —
                      </span>
                    ) : (
                      <AnimatedNumber
                        value={leadScorePct}
                        decimals={0}
                        className={cn(
                          "font-display text-[44px] font-bold leading-none tracking-[-0.035em]",
                          isDanger ? "text-bear" : isWarn ? "text-warn" : "text-bull"
                        )}
                      />
                    )}
                    <span className="font-display text-[16px] font-semibold text-text-3">/ 100</span>
                  </div>

                  <span
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[12px] font-semibold",
                      isDanger
                        ? "bg-bear-soft text-bear"
                        : isWarn
                        ? "bg-warn/15 text-warn"
                        : isScoreUnknown
                        ? "bg-surface text-text-3"
                        : "bg-bull-soft text-bull"
                    )}
                  >
                    {isDanger ? (
                      <ShieldAlert className="size-3.5" />
                    ) : isScoreUnknown ? (
                      <RadarIcon className="size-3.5" />
                    ) : (
                      <ShieldCheck className="size-3.5" />
                    )}
                    {isDanger
                      ? `实时高危预警 · ${formatRiskLevelCn(lead?.risk_level)}`
                      : isWarn
                      ? "轻度异动 · 持续观察"
                      : isScoreUnknown
                      ? "暂无实时评分 · 风险未知"
                      : "当前盘面平稳 · 未检出明显操纵"}
                  </span>
                </div>
              </div>

              {/* Quiet Chart View Zoom (ONLY for live market chart browsing) */}
              <div className="flex items-center gap-2">
                <SpringPillTabs
                  size="sm"
                  value={liveZoom}
                  onChange={(z) => setLiveChartZoom(z)}
                  items={[
                    { id: "1h" as const, label: "日内走势" },
                    {
                      id: "4h" as const,
                      label: "波段走势",
                      disabled: isEquity,
                      disabledReason:
                        "股票行情源不提供 4h K 线（仅 1m/5m/15m/30m/1h/1d），该标的只展示 1h 与日线走势",
                    },
                    { id: "1d" as const, label: "日线走势" },
                  ]}
                />
              </div>
            </div>

            {/* If this symbol ALSO has a confirmed active manipulation case, show an explicit bridge banner */}
            {activeCase && onJumpToCase && (
              <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bear/30 bg-bear-soft/60 px-4 py-2.5 text-[12px]">
                <div className="flex items-center gap-2 text-text">
                  <ShieldAlert className="size-4 shrink-0 text-bear" />
                  <span>
                    该标的关联一笔操纵案例：
                    <strong className="ml-1 text-bear">{formatManipulationTypeCn(activeCase.manipulation_type)}</strong>（
                    {formatStageCn(activeCase.lifecycle_stage)}）
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => onJumpToCase(activeCase)}
                  className="inline-flex items-center gap-1 font-semibold text-bear hover:underline"
                >
                  <span>切换至案例档案复盘</span>
                  <ArrowRight className="size-3.5" />
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            {/* HISTORICAL / ACTIVE CASE FORENSIC HEADER (NO 5m/15m/1h timeframe switcher!) */}
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-[12px] font-medium text-text-3">
                  <FileClock className={cn("size-3.5", caseResolved ? "text-text-2" : "text-bear")} />
                  <span className="font-mono text-[14px] font-bold text-text">{activeCase!.symbol}</span>
                  <span
                    className={cn(
                      "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                      caseResolved ? "bg-surface text-text-2" : "bg-bear-soft text-bear"
                    )}
                  >
                    {caseResolved ? "历史结案复盘" : "活跃案件追踪"}
                  </span>
                  <span className="tnum inline-flex items-center gap-1 font-mono text-[11.5px] text-text-3">
                    <Clock className="size-3" />
                    立案 {fmtDateTime(activeCase!.created_at)}
                  </span>
                </div>

                <div className="mt-2 flex flex-wrap items-baseline gap-3">
                  <div className="flex items-baseline gap-1">
                    <AnimatedNumber
                      value={caseConfPct}
                      decimals={0}
                      suffix="%"
                      className="font-display text-[44px] font-bold leading-none tracking-[-0.035em] text-bear"
                    />
                    <span className="text-[13px] font-medium text-text-3">案件置信度</span>
                  </div>
                  <span className="rounded-full bg-violet/15 px-3 py-1 text-[12px] font-semibold text-violet">
                    {caseTypeCn}
                  </span>
                  <span className="rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11.5px] font-medium text-text-2">
                    状态：{formatStageCn(caseStageKey)}
                  </span>
                </div>
              </div>

              {/* Event-Driven Window Badge + Replay (ONLY if case has multi-step timeline) */}
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-full border border-border bg-surface px-3 py-1.5 text-[11.5px] font-medium text-text-2">
                  事件窗口 · 自动适配周期
                </span>
                {realCaseSteps.length > 1 && (
                  <VoltButton
                    size="sm"
                    variant={autoReplay ? "secondary" : "primary"}
                    onClick={() => {
                      if (!autoReplay && stepIdx >= realCaseSteps.length - 1) setStepIdx(0);
                      setAutoReplay((v) => !v);
                    }}
                  >
                    {autoReplay ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
                    <span>{autoReplay ? "暂停回放" : "回放作案演化"}</span>
                  </VoltButton>
                )}
              </div>
            </div>

            {/* Connected 5-Stage Manipulation Lifecycle Stepper — ONLY rendered for real Manipulation Cases! */}
            <div className="mt-4 flex items-center justify-between gap-1 overflow-x-auto rounded-2xl border border-border bg-surface/50 px-4 py-3">
              {FSM_STAGES.map((st, idx) => {
                const passed = activeStageIdx >= 0 && idx < activeStageIdx;
                const current = idx === activeStageIdx;
                return (
                  <div key={st.key} className="flex min-w-0 flex-1 items-center">
                    <div className="flex shrink-0 items-center gap-2">
                      <span
                        className={cn(
                          "flex size-5 items-center justify-center rounded-full border font-mono text-[11px] font-bold transition",
                          current
                            ? "border-bear bg-bear text-on-bear"
                            : passed
                            ? "border-bull bg-bull-soft text-bull"
                            : "border-border bg-card text-text-3"
                        )}
                      >
                        {passed ? <Check className="size-3" /> : idx + 1}
                      </span>
                      <span
                        className={cn(
                          "whitespace-nowrap text-[12px]",
                          current ? "font-semibold text-text" : passed ? "font-medium text-text-2" : "text-text-3"
                        )}
                      >
                        {st.label}
                      </span>
                    </div>
                    {idx < FSM_STAGES.length - 1 && (
                      <div
                        className={cn(
                          "mx-2.5 h-px min-w-[16px] flex-1",
                          passed ? "bg-bull/60" : "bg-border"
                        )}
                      />
                    )}
                  </div>
                );
              })}
            </div>
          </>
        )}

        {/* Full-Bleed K-Line Chart (Clean in Live Mode; Real Case Markers in Cases Mode) */}
        <div className="mt-4 h-[clamp(270px,36vh,400px)] overflow-hidden rounded-xl border border-border bg-card">
          {candles.length >= 2 ? (
            <DeskChart candles={candles} priceLines={priceLines} markers={markers} volume />
          ) : candlesLoading ? (
            <div
              role="status"
              aria-busy="true"
              className="relative flex h-full flex-col justify-between bg-surface/30 p-5"
            >
              <div className="flex items-center justify-between">
                <div className="inline-flex items-center gap-2 rounded-full border border-accent/30 bg-accent-soft/35 px-3 py-1 text-[12px] font-medium text-accent-text">
                  <span className="size-2 animate-ping rounded-full bg-accent" />
                  <span>正在拉取 {symbol} 实时 K 线与微观识庄特征…</span>
                </div>
                <div className="h-3.5 w-24 animate-pulse rounded bg-surface" />
              </div>

              {/* Animated Candlestick Silhouette Skeleton */}
              <div className="my-auto flex h-[150px] items-end justify-between gap-1.5 px-2">
                {[38, 52, 46, 68, 74, 58, 62, 85, 79, 64, 70, 92, 81, 66, 72, 88, 76, 61, 69, 82, 74, 56, 63, 78].map(
                  (h, idx) => (
                    <div
                      key={idx}
                      className="flex flex-1 flex-col items-center justify-end gap-1"
                      style={{ height: "100%", animationDelay: `${idx * 45}ms` }}
                    >
                      <div
                        className="w-full max-w-[14px] animate-pulse rounded-sm bg-surface"
                        style={{ height: `${h}%`, opacity: 0.45 + (idx % 3) * 0.16 }}
                      />
                    </div>
                  )
                )}
              </div>

              <div className="flex items-center justify-between border-t border-border/50 pt-2.5">
                {Array.from({ length: 5 }, (_, i) => (
                  <div key={i} className="h-2.5 w-12 animate-pulse rounded bg-surface" />
                ))}
              </div>
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-3 bg-surface/40 px-6 text-center">
              <EmptyState
                compact
                icon={<RadarIcon />}
                title={
                  candlesQ.isError
                    ? `${symbol} ${effectiveTimeframe} 行情暂不可用`
                    : candles.length === 1
                    ? `${symbol} ${effectiveTimeframe} 仅返回 1 根 K 线`
                    : `暂无 ${symbol} ${effectiveTimeframe} 行情 K 线`
                }
                description={
                  candlesQ.isError
                    ? `公开行情源未返回该标的的 ${effectiveTimeframe} K 线，可能是该周期不被支持或数据源暂时不可用；可重试或切换左侧标的。`
                    : candles.length === 1
                    ? "单根 K 线无法绘制走势，请稍后重试或切换周期。"
                    : "可点击下方按钮发起实时体检或历史 K 线回溯建案。"
                }
              />
              <div className="flex flex-wrap items-center justify-center gap-2 text-[11.5px]">
                {candlesQ.isError && (
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    loading={candlesQ.isFetching}
                    onClick={() => candlesQ.refetch()}
                  >
                    <RefreshCw className="size-3.5" /> 重新拉取
                  </VoltButton>
                )}
                {effectiveTimeframe !== "1d" && (
                  <VoltButton
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      if (viewMode === "cases") setCaseDaily(true);
                      else setLiveChartZoom("1d");
                    }}
                  >
                    改用日线查看
                  </VoltButton>
                )}
                <VoltButton
                  size="sm"
                  variant="primary"
                  onClick={() => onOpenCreate(viewMode === "cases" ? "historical" : "realtime")}
                >
                  {viewMode === "cases" ? "历史 K 线回溯建案" : "指定标的体检"}
                </VoltButton>
                <Link
                  to="/settings?tab=connections"
                  className="rounded-full border border-border bg-card px-3 py-1.5 font-medium text-text-2 transition hover:border-border-hover hover:text-text"
                >
                  配置行情源 →
                </Link>
              </div>
            </div>
          )}
        </div>

        {timeframeMismatch && (
          <p className="mt-2 text-[11.5px] text-text-3">
            数据源未提供 {effectiveTimeframe} 周期，已按实际 {timeframeMismatch} 周期绘制。
          </p>
        )}

        {/* Real Case Timeline Scrubber — ONLY shown in Historical/Active Case Mode! */}
        {viewMode === "cases" && realCaseSteps.length > 0 && (
          <>
            <div
              className={cn(
                "mt-3.5 grid divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface/35 sm:divide-x sm:divide-y-0",
                realCaseSteps.length === 1
                  ? "grid-cols-1"
                  : realCaseSteps.length === 2
                  ? "grid-cols-2"
                  : realCaseSteps.length === 3
                  ? "grid-cols-1 sm:grid-cols-3"
                  : "grid-cols-2 sm:grid-cols-4"
              )}
            >
              {realCaseSteps.slice(-4).map((st, idx) => {
                const offset = Math.max(0, realCaseSteps.length - 4);
                const realIdx = offset + idx;
                const isCur = realIdx === stepIdx;
                const toneClass =
                  st.tone === "bear" ? "text-bear" : st.tone === "bull" ? "text-bull" : "text-warn";
                return (
                  <button
                    key={`${st.step}-${st.time}`}
                    type="button"
                    aria-pressed={isCur}
                    onClick={() => {
                      setAutoReplay(false);
                      setStepIdx(realIdx);
                    }}
                    className={cn(
                      "relative flex flex-col gap-0.5 px-3.5 py-2.5 text-left transition-colors",
                      isCur ? "bg-accent-soft/55" : "hover:bg-surface"
                    )}
                  >
                    {isCur && (
                      <span className="absolute inset-x-0 top-0 h-[2px] bg-accent" aria-hidden="true" />
                    )}
                    <div className="flex items-center justify-between gap-1 font-mono text-[11px]">
                      <span className={cn("font-semibold", toneClass)}>
                        {st.step}. {st.phase}
                      </span>
                      <span className="text-text-3">{st.time}</span>
                    </div>
                    <div className="truncate text-[12px] font-semibold text-text">{st.title}</div>
                  </button>
                );
              })}
            </div>

            {curCaseStep && (
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 px-1 text-[12px] text-text-2">
                <div className="flex items-center gap-2">
                  <Eye className="size-3.5 shrink-0 text-accent-text" />
                  <span>
                    <strong className="text-text">[{curCaseStep.time} · {curCaseStep.phase}]</strong>{" "}
                    {curCaseStep.detail}
                  </span>
                </div>
                <span className="tnum shrink-0 font-mono text-[11.5px] font-semibold text-accent-text">
                  {curCaseStep.metric}
                </span>
              </div>
            )}
          </>
        )}
      </section>

      {/* ================= Section 2: Mode-Specific Hairline 4-Metric Strip ================= */}
      <section
        className={cn(
          "grid grid-cols-2 divide-y divide-border border-b border-border bg-surface/25 sm:divide-x sm:divide-y-0",
          hasCaseOutcome ? "sm:grid-cols-4" : "sm:grid-cols-5"
        )}
      >
        {hasCaseOutcome ? (
          <>
            <div className="px-5 py-3.5">
              <div className="text-[11.5px] font-medium text-text-3">拉升峰值涨幅</div>
              <div
                className={cn(
                  "tnum mt-1 font-display text-[22px] font-bold leading-none",
                  outcome!.peak_price_change_pct == null ? "text-text-3" : "text-bull"
                )}
                title={outcome!.peak_price_change_pct == null ? "案件结案数据未返回拉升峰值涨幅" : undefined}
              >
                {outcome!.peak_price_change_pct == null
                  ? "—"
                  : formatSignedPct(Number(outcome!.peak_price_change_pct), 1)}
              </div>
            </div>
            <div className="px-5 py-3.5">
              <div className="text-[11.5px] font-medium text-text-3">砸盘崩盘深度</div>
              <div
                className={cn(
                  "tnum mt-1 font-display text-[22px] font-bold leading-none",
                  outcome!.collapse_depth_pct == null ? "text-text-3" : "text-bear"
                )}
                title={outcome!.collapse_depth_pct == null ? "案件结案数据未返回砸盘崩盘深度" : undefined}
              >
                {outcome!.collapse_depth_pct == null ? "—" : formatPct(Number(outcome!.collapse_depth_pct), 1)}
              </div>
            </div>
            <div className="px-5 py-3.5">
              <div className="text-[11.5px] font-medium text-text-3">起涨 → 峰值价</div>
              <div className="tnum mt-1 font-mono text-[14px] font-bold leading-snug text-text">
                <span title={outcome!.start_price == null ? "案件结案数据未返回起涨价" : undefined}>
                  {outcome!.start_price != null ? formatPrice(outcome!.start_price, symbol) : "—"}
                </span>{" "}
                →{" "}
                <span title={outcome!.peak_price == null ? "案件结案数据未返回峰值价" : undefined}>
                  {outcome!.peak_price != null ? formatPrice(outcome!.peak_price, symbol) : "—"}
                </span>
              </div>
            </div>
            <div className="px-5 py-3.5">
              <div className="text-[11.5px] font-medium text-text-3">
                {outcome!.event_start_at ? "事件窗口起止" : "五层证据完整度"}
              </div>
              <div
                className="tnum mt-1 font-mono text-[13px] font-semibold leading-snug text-text-2"
                title={
                  !outcome!.event_start_at && caseDetail?.completeness == null
                    ? "案件卷宗尚未返回五层证据完整度"
                    : undefined
                }
              >
                {outcome!.event_start_at
                  ? `${fmtDateTime(outcome!.event_start_at)} ~ ${fmtDateTime(outcome!.event_end_at)}`
                  : caseDetail?.completeness == null
                  ? "—"
                  : `${Math.round(normalizePct(caseDetail.completeness))}%`}
              </div>
            </div>
          </>
        ) : (
          // The strip and the pentagon must never disagree, so both read the same resolved layer values.
          layerValues.map(({ key, label, scorePct }) => {
            const unknown = scorePct === null;
            const danger = !unknown && scorePct >= 65;
            const warn = !danger && !unknown && scorePct >= 40;
            const hint = unknown
              ? "未评分"
              : danger
              ? LAYER_HINTS[key].danger
              : warn
              ? LAYER_HINTS[key].warn
              : LAYER_HINTS[key].calm;
            return (
              <div key={key} className="px-4 py-3.5">
                <div className="truncate text-[11.5px] font-medium text-text-3">{label}</div>
                <div className="mt-1 flex items-baseline justify-between gap-2">
                  <span
                    className={cn(
                      "tnum font-display text-[22px] font-bold leading-none",
                      danger ? "text-bear" : warn ? "text-warn" : unknown ? "text-text-3" : "text-text"
                    )}
                    title={unknown ? `${label}：该维度当前没有可用评分` : undefined}
                  >
                    {unknown ? "—" : scorePct}
                  </span>
                  <span
                    className={cn(
                      "shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium",
                      danger ? "bg-bear-soft text-bear" : warn ? "bg-warn/12 text-warn" : "bg-surface text-text-3"
                    )}
                  >
                    {hint}
                  </span>
                </div>
              </div>
            );
          })
        )}
      </section>

      {/* ================= Section 3: Clean Tabbed Forensics ================= */}
      <section className="px-5 py-5 lg:px-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          {viewMode === "live" ? (
            <SpringPillTabs
              size="sm"
              value={liveTab}
              onChange={(id) => setLiveTab(id)}
              items={[
                { id: "fingerprint" as const, label: "五维实时雷达 (A–E)" },
                { id: "micro" as const, label: "实时盘口与筹码" },
                {
                  id: "sectors" as const,
                  label: "行业异动热力",
                  badge: sectorHeatmap.length > 0 ? sectorHeatmap.length : undefined,
                },
              ]}
            />
          ) : (
            <SpringPillTabs
              size="sm"
              value={caseTab}
              onChange={(id) => setCaseTab(id)}
              items={[
                { id: "fingerprint" as const, label: "五维取证指纹 (A–E)" },
                { id: "micro" as const, label: "案件盘口与筹码切片" },
                {
                  id: "precedents" as const,
                  label: "相似历史案与策略影响",
                  badge:
                    (similarData?.similar?.length ?? 0) + (impactData?.affected_strategies?.length ?? 0) > 0
                      ? (similarData?.similar?.length ?? 0) + (impactData?.affected_strategies?.length ?? 0)
                      : undefined,
                },
              ]}
            />
          )}

          {viewMode === "live" && activeHit && (
            <span className="tnum font-mono text-[11.5px] text-text-3">
              {activeHit.spread_bps != null && activeHit.spread_bps_known !== false
                ? `点差 ${Number(activeHit.spread_bps).toFixed(1)} bps · `
                : ""}
              <span title={VOLUME_RATIO_HINT}>
                {VOLUME_RATIO_LABEL} {formatVolumeRatio(activeHit.volume_ratio, 2, volumeRatioCap(activeHit.market_id))}
              </span>{" "}
              · 24h{" "}
              {activeHit.quote_volume_24h_known === false ? "—" : formatVolume(activeHit.quote_volume_24h, ccy)}
            </span>
          )}
        </div>

        {viewMode === "live" ? (
          <>
            {liveTab === "micro" && renderMicrostructure()}
            {liveTab === "fingerprint" && <div className="@container">{renderFingerprint()}</div>}
            {liveTab === "sectors" && (
              <div>
                {sectorHeatmap.length === 0 ? (
                  <EmptyState
                    compact
                    icon={<Layers />}
                    title="暂无行业异动热力数据"
                    description="点击右上「全市场扫盘」即可按行业赛道聚合估算量比与异动聚集区。"
                  />
                ) : (
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                    {sectorHeatmap.map((sec) => {
                      const activeSec = radarSector === sec.sector_id;
                      // A sector whose members never published a 24h change carries a placeholder
                      // `avg_change_pct`, so it can neither be coloured nor flagged as high-beta.
                      const avgKnown = sec.avg_change_known !== false;
                      // The ratio is derived from the 24h change and range, so a sector whose members
                      // never published them carries a placeholder that must not raise a high-beta flag.
                      const vrKnown = sec.avg_volume_ratio_known !== false;
                      const highBeta =
                        (vrKnown && sec.avg_volume_ratio >= 2.5) || (avgKnown && Math.abs(sec.avg_change_pct) >= 5.0);
                      return (
                        <button
                          key={sec.sector_id}
                          type="button"
                          aria-pressed={activeSec}
                          onClick={() => onSelectSector(activeSec ? "all" : sec.sector_id)}
                          className={cn(
                            "flex flex-col justify-between gap-2 rounded-xl border p-3.5 text-left transition",
                            activeSec
                              ? "border-accent bg-accent-soft/70 ring-1 ring-accent/25"
                              : highBeta
                              ? "border-warn/40 bg-warn/5 hover:border-warn"
                              : "border-border bg-surface/50 hover:border-border-hover hover:bg-surface"
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="line-clamp-2 text-[13px] font-semibold leading-tight text-text">
                              {sec.sector_name}
                            </span>
                            <span
                              className={cn(
                                "tnum shrink-0 font-mono text-[12px] font-bold",
                                !avgKnown
                                  ? "text-text-3"
                                  : sec.avg_change_pct >= 0
                                  ? "text-bull"
                                  : "text-bear"
                              )}
                              title={avgKnown ? undefined : "该赛道成分股均未发布 24h 涨跌，均值未知"}
                            >
                              {avgKnown ? formatSignedPct(sec.avg_change_pct, 1) : "—"}
                            </span>
                          </div>
                          <div className="flex items-center justify-between text-[11px] text-text-3">
                            <span title={VOLUME_RATIO_HINT}>平均{VOLUME_RATIO_LABEL}</span>
                            <span
                              className={cn(
                                "tnum font-mono font-semibold",
                                !vrKnown ? "text-text-3" : highBeta ? "text-warn" : "text-text-2"
                              )}
                              title={
                                !vrKnown
                                  ? "该赛道成分均未公布量比所需输入，平均量比未知"
                                  : sec.volume_ratio_unknown
                                    ? `另有 ${sec.volume_ratio_unknown} 只成分未公布量比所需输入，未计入均值`
                                    : undefined
                              }
                            >
                              {vrKnown ? formatVolumeRatio(sec.avg_volume_ratio, 2) : "—"}
                            </span>
                          </div>
                          <div className="h-1.5 overflow-hidden rounded-full bg-card">
                            <div
                              className={cn("h-full rounded-full", highBeta ? "bg-warn" : "bg-accent")}
                              style={{
                                width: `${vrKnown ? Math.min(100, Math.round((sec.avg_volume_ratio / 8) * 100)) : 0}%`,
                              }}
                            />
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </>
        ) : (
          <>
            {caseTab === "fingerprint" && <div className="@container">{renderFingerprint()}</div>}
            {caseTab === "micro" && renderMicrostructure()}
            {caseTab === "precedents" && (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <div className="space-y-2.5">
                  <div className="text-[13px] font-semibold text-text">
                    相似历史作案样本 ({similarData?.similar?.length ?? 0})
                  </div>
                  {(similarData?.similar?.length ?? 0) === 0 ? (
                    <div className="rounded-xl border border-dashed border-border px-4 py-6 text-center text-[12px] text-text-3">
                      样本库积累更多历史案件后，将自动匹配手法相似度与历史后续跌幅统计。
                    </div>
                  ) : (
                    <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface/40">
                      {similarData!.similar.map((sim, idx) => (
                        <div key={sim.id ?? idx} className="flex items-center justify-between gap-2 px-3.5 py-2.5 text-[12px]">
                          <div className="min-w-0">
                            <span className="font-mono font-semibold text-text">{sim.symbol}</span>
                            <span className="ml-2 text-text-2">{formatManipulationTypeCn(sim.manipulation_type)}</span>
                          </div>
                          <span className="tnum shrink-0 rounded-full bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent-text">
                            相似 {Math.round(normalizePct(sim.similarity))}%
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="space-y-2.5">
                  <div className="text-[13px] font-semibold text-text">
                    受影响策略评估 ({impactData?.total_affected ?? 0})
                  </div>
                  {(impactData?.affected_strategies?.length ?? 0) === 0 ? (
                    <div className="rounded-xl border border-dashed border-border px-4 py-6 text-center text-[12px] text-text-3">
                      当前策略库中暂无暴露在该标的下的运行策略。
                    </div>
                  ) : (
                    <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface/40">
                      {impactData!.affected_strategies.map((st, idx) => {
                        const isProtected = Boolean(st.manipulation_filter?.enabled || st.manipulation_filter?.would_block);
                        return (
                          <div key={st.strategy_id ?? idx} className="flex items-center justify-between gap-2 px-3.5 py-2.5 text-[12px]">
                            <div className="min-w-0">
                              <div className="truncate font-semibold text-text">
                                {st.name || `策略 #${st.strategy_id ?? idx + 1}`}
                              </div>
                              {(st.impact || st.action) && (
                                <div className="truncate text-[11px] text-text-3">
                                  {st.impact || st.action}
                                </div>
                              )}
                            </div>
                            <span
                              className={cn(
                                "shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold",
                                isProtected ? "bg-bull-soft text-bull" : "bg-bear-soft text-bear"
                              )}
                            >
                              {isProtected ? "已加护盾" : "未防护"}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
