import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Brain,
  CandlestickChart,
  Check,
  ChevronLeft,
  ChevronRight,
  Play,
  Plus,
  Radar,
  ShieldAlert,
  Sparkles,
  Table2,
  Waves,
} from "lucide-react";
import { DeskChart, type DeskCandle, type DeskMarker, type DeskPriceLine } from "@/components/desk/DeskChart";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { InlineMeterBar, RingGauge, SegmentedSlotMeter } from "@/components/clarity/FinancialPrimitives";
import { ObsidianDrawer } from "@/components/shell/ObsidianDrawer";
import { SymbolIcon } from "@/components/shell/SymbolIcon";
import { VoltButton } from "@/components/shell/VoltButton";
import WarmTooltip from "@/components/WarmTooltip";
import { useShadowWindows, useStructureMatrix } from "@/lib/hooks";
import { useActiveContext } from "@/lib/activeContext";
import { formatPrice, formatSignedPct, numOrNull, signedTone } from "@/lib/format";
import { isEquitySymbol, isEquityTimeframeSupported } from "@/lib/market";
import { VOLUME_RATIO_HINT, VOLUME_RATIO_LABEL, formatVolumeRatio, volumeRatioCap } from "@/lib/volumeRatio";
import { useTheme } from "@/theme/ThemeProvider";
import type { MarketStructureResponse, MatrixCell, PaperSignalPosition } from "@/lib/types";
import type { OpportunityRow } from "./OpportunityMatrixPanel";
import { cn } from "@/lib/utils";

const TIMEFRAMES = ["5m", "15m", "1h", "4h", "1d"] as const;

const SHADOW_STATE_CN: Record<string, string> = {
  active: "观察中",
  violation: "临时破位",
  reclaim: "已收回",
  expired: "已到期",
  closed: "大周期已收盘",
};

export type DrawerTab = "chart" | "mtf";

const STRUCTURE_TERM_CN: Record<string, { label: string; tip: string }> = {
  ob: { label: "机构订单块", tip: "大资金集中挂单成交的强支撑或强阻力带" },
  order_block: { label: "机构订单块", tip: "大资金集中挂单成交的强支撑或强阻力带" },
  fvg: { label: "价格缺口", tip: "急涨急跌留下的成交真空带，价格常回踩补缺" },
  fair_value_gap: { label: "价格缺口", tip: "急涨急跌留下的成交真空带，价格常回踩补缺" },
  breaker: { label: "反转支撑带", tip: "被跌破后的原阻力/支撑发生角色互换" },
  mitigation: { label: "回测消化带", tip: "资金回补成本的温和支撑阻力区" },
  bos: { label: "顺势突破", tip: "价格突破前高或前低，确认原趋势延续" },
  choch: { label: "趋势转折", tip: "价格打破原有高低点结构，可能出现方向反转" },
  mss: { label: "结构切换", tip: "短期多空主导权发生切换的早期信号" },
  eqh: { label: "等高止损区", tip: "多个相近高点上方聚集大量空单止损，易遭扫盘" },
  eql: { label: "等低止损区", tip: "多个相近低点下方聚集大量多单止损，易遭插针洗盘" },
  sweep: { label: "流动性扫盘", tip: "快速插针打掉止损后收回，常见主力洗盘动作" },
  liquidity: { label: "止损密集区", tip: "市场上大量止损与挂单聚集的关键价位" },
  liquidity_pool: { label: "止损密集区", tip: "市场上大量止损与挂单聚集的关键价位" },
  // The column keeps the strongest order block of the timeframe in either direction, so it must
  // not be labelled 多头 — the key name is a backend artefact.
  bullish_ob: {
    label: "机构订单块",
    tip: "该周期最强的订单块：大资金集中挂单成交的强支撑或强阻力带（多空两个方向都可能）",
  },
  equal_high: { label: "等高止损区", tip: "多个相近高点上方聚集大量空单止损，易遭扫盘" },
  equal_low: { label: "等低止损区", tip: "多个相近低点下方聚集大量多单止损，易遭插针洗盘" },
  swing_high: { label: "波段高点止损区", tip: "波段高点上方聚集的空单止损，易遭扫盘" },
  swing_low: { label: "波段低点止损区", tip: "波段低点下方聚集的多单止损，易遭插针洗盘" },
  fvg_fill: { label: "缺口回补", tip: "价格回到缺口区间并完成补缺" },
};

function explainStructureTerm(raw: string): { label: string; tip: string } {
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
  return (
    STRUCTURE_TERM_CN[key] ?? {
      label: "其他结构",
      tip: `系统识别的价格结构关键区域（原始标识：${raw}）`,
    }
  );
}

const DAY_SECONDS = 86_400;

/** The header badge must state the window it measures: a 300-bar 1h load spans ~12 days, not 24h. */
function spanLabel(firstTime: number, lastTime: number): string {
  const spanSec = Math.max(0, lastTime - firstTime);
  const hours = spanSec / 3600;
  if (hours >= 48) return `${(hours / 24).toFixed(hours >= 240 ? 0 : 1)} 天`;
  if (hours >= 1) return `${hours.toFixed(hours >= 10 ? 0 : 1)} 小时`;
  return `${Math.max(1, Math.round(spanSec / 60))} 分钟`;
}

function matrixCellTone(status: string): { bg: string; text: string; label: string } {
  const k = status.toLowerCase();
  if (k === "active") return { bg: "bg-bull-soft", text: "text-bull", label: "生效中" };
  if (k === "warning") return { bg: "bg-warn/15", text: "text-warn", label: "临近触发" };
  if (k === "violated") return { bg: "bg-bear-soft", text: "text-bear", label: "已失效" };
  if (k === "inactive") return { bg: "bg-surface", text: "text-text-3", label: "无有效结构" };
  return { bg: "bg-surface", text: "text-text-3", label: "未知状态" };
}

function MatrixCellBadge({ cell }: { cell?: MatrixCell }) {
  if (!cell) {
    return (
      <td className="border-l border-border/50 px-2.5 py-2 text-center font-mono text-[11px] text-text-3">
        —
      </td>
    );
  }
  const tone = matrixCellTone(cell.status);
  // `inactive` is emitted only when the timeframe has no live zone, and its strength is then the
  // schema default 0 — printing "0%" would read as a measured zero-strength zone.
  const noZone = cell.status.toLowerCase() === "inactive";
  const strength = `${(cell.current_strength * 100).toFixed(0)}%`;
  return (
    <td className="border-l border-border/50 px-2.5 py-2 text-center">
      <WarmTooltip
        content={
          noZone
            ? `状态: ${tone.label} · 该周期没有有效结构，强度不可测`
            : `状态: ${tone.label} · 强度 ${strength}${
                cell.temporary_violation ? "（小周期临时扎针，等待大周期收盘确认）" : ""
              }`
        }
      >
        <span
          className={cn(
            "tnum inline-flex items-center gap-1 rounded-lg px-2 py-0.5 font-mono text-[11px] font-semibold",
            tone.bg,
            tone.text
          )}
        >
          {noZone ? "无" : strength}
          {cell.temporary_violation && <span className="text-bear">⚠</span>}
        </span>
      </WarmTooltip>
    </td>
  );
}

export interface SymbolChartDrawerProps {
  open: boolean;
  initialTab?: DrawerTab;
  symbol: string;
  row?: OpportunityRow;
  manipulationScore?: number;
  activePaper?: PaperSignalPosition;
  onClose: () => void;
  onTabChange?: (tab: DrawerTab) => void;
  onStepSymbol?: (delta: -1 | 1) => void;
  timeframe: string;
  onTimeframeChange: (tf: string) => void;
  candles: DeskCandle[];
  candlesLoading: boolean;
  candlesError?: boolean;
  /** Bar size the upstream really served when it differs from `timeframe`. */
  effectiveTimeframe?: string;
  onRetryCandles?: () => void;
  priceLines: DeskPriceLine[];
  markers: DeskMarker[];
  showStructure: boolean;
  onToggleStructure: () => void;
  showManipMarkers: boolean;
  onToggleManipMarkers: () => void;
  structure?: MarketStructureResponse;
  inBasket: boolean;
  isBlacklisted: boolean;
  onToggleBasket: (sym: string) => void;
  onStartPaper: (sym: string) => void;
  startingPaper: boolean;
  onJumpRadar: (sym: string) => void;
  onJumpAI: (sym: string) => void;
  onCreateStrategy?: (idea: string) => void;
}

export function SymbolChartDrawer({
  open,
  initialTab = "chart",
  symbol,
  row,
  manipulationScore,
  activePaper,
  onClose,
  onTabChange,
  onStepSymbol,
  timeframe,
  onTimeframeChange,
  candles,
  candlesLoading,
  candlesError = false,
  effectiveTimeframe,
  onRetryCandles,
  priceLines,
  markers,
  showStructure,
  onToggleStructure,
  showManipMarkers,
  onToggleManipMarkers,
  structure,
  inBasket,
  isBlacklisted,
  onToggleBasket,
  onStartPaper,
  startingPaper,
  onJumpRadar,
  onJumpAI,
  onCreateStrategy,
}: SymbolChartDrawerProps) {
  const [activeTab, setActiveTab] = useState<DrawerTab>(initialTab);

  useEffect(() => {
    if (open) setActiveTab(initialTab);
  }, [open, initialTab]);

  const isEquity = isEquitySymbol(symbol);
  useEffect(() => {
    // The backend refuses equity bar sizes its upstream cannot serve; fall back rather
    // than letting the drawer sit on a permanent error for a timeframe the user cannot keep.
    if (isEquity && !isEquityTimeframeSupported(timeframe)) onTimeframeChange("1h");
  }, [isEquity, timeframe, onTimeframeChange]);

  // Fetch multi-timeframe structure matrix & 12-Bar shadow windows for ANY currently inspected symbol
  const { data: matrix, isLoading: matrixLoading } = useStructureMatrix(open && activeTab === "mtf" ? symbol : "");
  const { data: shadowWindows } = useShadowWindows(open && activeTab === "mtf" ? symbol : "");
  const shadowList = shadowWindows?.windows ?? [];
  const shadowTracked = shadowWindows?.tracked === true;

  const lastBar = candles.length > 0 ? candles[candles.length - 1] : null;
  const firstBar = candles.length > 0 ? candles[0] : null;
  const windowPct =
    lastBar && firstBar && firstBar.open > 0
      ? ((lastBar.close - firstBar.open) / firstBar.open) * 100
      : null;
  const rangeBadge =
    windowPct != null
      ? {
          label:
            lastBar && firstBar && lastBar.time > firstBar.time
              ? `近 ${spanLabel(firstBar.time, lastBar.time)}`
              : "已加载区间",
          pct: windowPct,
        }
      : row?.change_24h_pct != null &&
        Number.isFinite(row.change_24h_pct) &&
        row.change_24h_known !== false
      ? { label: "24h", pct: row.change_24h_pct }
      : null;

  // 24h high/low only exist when the loaded window really covers 24h; otherwise stay unknown.
  const dayHighLow = useMemo(() => {
    if (!lastBar || !firstBar || lastBar.time - firstBar.time < DAY_SECONDS) return null;
    const cutoff = lastBar.time - DAY_SECONDS;
    let high = -Infinity;
    let low = Infinity;
    for (const c of candles) {
      if (c.time <= cutoff) continue;
      if (c.high > high) high = c.high;
      if (c.low < low) low = c.low;
    }
    return Number.isFinite(high) && Number.isFinite(low) ? { high, low } : null;
  }, [candles, firstBar, lastBar]);

  const { setActiveSymbol } = useActiveContext();
  useEffect(() => {
    if (open && symbol) setActiveSymbol(symbol);
  }, [open, symbol, setActiveSymbol]);

  const { isCnPolarity } = useTheme();
  // Only state="healthy" means the engine actually analysed bars. Every other state is a
  // graceful fallback whose score 0 / "equilibrium" must never be read as a measurement.
  const structureKnown = structure?.state === "healthy";
  const activeZones = structureKnown ? (structure?.zones ?? []).filter((z) => z.status === "active") : [];
  const score = structureKnown
    ? Math.min(100, Math.max(0, Math.round(structure?.structure_score ?? 0)))
    : null;

  const regimeKey = (structure?.market_regime ?? "").toLowerCase();
  const regimeCn =
    !structureKnown || (regimeKey !== "trending" && regimeKey !== "ranging")
      ? "结构识别中"
      : regimeKey === "trending"
      ? "趋势行情"
      : "箱体震荡";

  const pdKey = (structure?.premium_discount ?? "").toLowerCase();
  const pdCn =
    !structureKnown || !pdKey
      ? "溢价位置待识别"
      : pdKey === "premium"
      ? "偏高溢价区（谨防追高）"
      : pdKey === "discount"
      ? "低估折价区（留意低吸）"
      : "均衡中轴区";

  const verdict = useMemo(() => {
    const parts: string[] = [];
    const chg = row?.change_24h_known === false ? null : row?.change_24h_pct;
    const vol = row?.volume_ratio;

    if (chg != null && vol != null) {
      const dirWord =
        chg > 0.5
          ? `上涨 +${chg.toFixed(2)}%`
          : chg < -0.5
          ? `回调 ${chg.toFixed(2)}%`
          : `平盘波动 ${chg.toFixed(2)}%`;
      const volWord =
        vol >= 2.2
          ? `${VOLUME_RATIO_LABEL} ${formatVolumeRatio(vol, 1, volumeRatioCap(row?.market_id))}（由涨跌幅与振幅推算，波动活跃度偏高）`
          : vol >= 1.3
          ? `${VOLUME_RATIO_LABEL} ${formatVolumeRatio(vol, 1, volumeRatioCap(row?.market_id))}（波动活跃度温和抬升）`
          : `${VOLUME_RATIO_LABEL} ${formatVolumeRatio(vol, 1, volumeRatioCap(row?.market_id))}（波动活跃度平稳）`;
      parts.push(`近 24h ${dirWord}，${volWord}。`);
    }

    const curr = lastBar?.close ?? row?.price ?? 0;
    const bullZones = activeZones.filter((z) => z.direction === "bullish");
    const bearZones = activeZones.filter((z) => z.direction === "bearish");
    const nearestSupport = bullZones
      .filter((z) => curr <= 0 || z.price_top <= curr * 1.02)
      .sort((a, b) => b.price_top - a.price_top)[0];
    const nearestResist = bearZones
      .filter((z) => curr <= 0 || z.price_bottom >= curr * 0.98)
      .sort((a, b) => a.price_bottom - b.price_bottom)[0];

    const fmt = (v: number) => formatPrice(v, symbol);
    if (nearestSupport || nearestResist) {
      const sTxt = nearestSupport ? `下方 ${fmt(nearestSupport.price_top)} 附近有买方支撑` : "";
      const rTxt = nearestResist ? `上方 ${fmt(nearestResist.price_bottom)} 附近存在卖方压力` : "";
      parts.push(`当前处于${regimeCn}的${pdCn}，${[sTxt, rTxt].filter(Boolean).join("，")}。`);
    } else if (structureKnown) {
      parts.push(`当前处于${regimeCn}的${pdCn}。`);
    }

    const radarHigh = manipulationScore != null && manipulationScore >= 65;
    if (radarHigh) {
      parts.push(
        `⚠ 雷达监测到较高操纵风险（${Math.round(manipulationScore)} 分），建议先去雷达排雷再决定是否参与。`
      );
    } else if (isBlacklisted) {
      parts.push("该标的已被你手动排雷拉黑；若要重新参与，请先取消拉黑。");
    } else if (markers.length > 0) {
      parts.push(`历史上存在 ${markers.length} 处主力异动标注，建议结合止损线分批验证。`);
    } else {
      parts.push("暂未监测到高危庄家派发信号，可先开启模拟跟踪验证，或加入篮子送策略工坊回测。");
    }

    return {
      text: parts.join(" "),
      tone: radarHigh ? ("warn" as const) : ("calm" as const),
    };
  }, [row, lastBar, activeZones, symbol, regimeCn, pdCn, structureKnown, isBlacklisted, manipulationScore, markers.length]);

  const livePrice = lastBar?.close ?? row?.price;
  const matrixRows = matrix?.rows ?? [];
  const zoneTypes = [...new Set(matrixRows.flatMap((r) => Object.keys(r.cells)))];

  return (
    <ObsidianDrawer
      open={open}
      onClose={onClose}
      maxWidth="max-w-[640px]"
      eyebrow="任意标的核验抽屉 · 支持 Alt+↑ / ↓ 或 [ / ] 连续切票"
      title={
        <div className="flex flex-wrap items-center gap-2">
          <SymbolIcon symbol={symbol} size="md" />
          <span>{symbol}</span>
          {livePrice != null && livePrice > 0 && (
            <span className="tnum font-mono text-[15px] font-semibold text-text">
              {formatPrice(livePrice, symbol)}
            </span>
          )}
          {rangeBadge && (
            <span
              className={cn(
                "tnum rounded-full px-2 py-0.5 font-mono text-[11px] font-bold",
                signedTone(rangeBadge.pct, 2) === "bull"
                  ? "bg-bull-soft text-bull"
                  : signedTone(rangeBadge.pct, 2) === "bear"
                    ? "bg-bear-soft text-bear"
                    : "bg-surface text-text-2"
              )}
            >
              {rangeBadge.label} {formatSignedPct(rangeBadge.pct, 2)}
            </span>
          )}
          {isBlacklisted && (
            <span className="inline-flex items-center gap-1 rounded-full bg-bear-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-bear">
              <ShieldAlert className="size-3" /> 已排雷拉黑
            </span>
          )}
          {onStepSymbol && (
            <span className="ml-auto inline-flex items-center gap-1">
              <VoltButton
                size="sm"
                variant="secondary"
                iconOnly
                onClick={() => onStepSymbol(-1)}
                title="上一只标的 (Alt+↑ 或 [)"
                aria-label="上一只标的"
                icon={<ChevronLeft className="size-3.5" />}
              />
              <VoltButton
                size="sm"
                variant="secondary"
                iconOnly
                onClick={() => onStepSymbol(1)}
                title="下一只标的 (Alt+↓ 或 ])"
                aria-label="下一只标的"
                icon={<ChevronRight className="size-3.5" />}
              />
            </span>
          )}
        </div>
      }
      subtitle={
        isCnPolarity
          ? "红虚线 = 买方支撑 · 绿虚线 = 卖方压力 · 入场/止损与异动标记见图中图例"
          : "绿虚线 = 买方支撑 · 红虚线 = 卖方压力 · 入场/止损与异动标记见图中图例"
      }
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {activePaper ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-bull/35 bg-bull-soft px-3 py-1 font-mono text-[11.5px] font-semibold text-bull">
                <Check className="size-3.5" />
                模拟跟踪中 ({formatSignedPct(activePaper.pnl_pct, 2)})
              </span>
            ) : (
              <VoltButton
                size="sm"
                variant="primary"
                loading={startingPaper}
                icon={<Play className="size-3.5" />}
                onClick={() => onStartPaper(symbol)}
              >
                {startingPaper ? "开启中…" : "+ 模拟跟踪 (免真钱)"}
              </VoltButton>
            )}

            <VoltButton size="sm" variant="secondary" aria-pressed={inBasket} onClick={() => onToggleBasket(symbol)}>
              {inBasket ? <Check className="size-3.5 text-bull" /> : <Plus className="size-3.5" />}
              {inBasket ? "已在篮中" : "加入篮子"}
            </VoltButton>
          </div>

          <div className="flex flex-wrap items-center gap-1">
            {onCreateStrategy && (
              <VoltButton
                size="sm"
                variant="ghost"
                onClick={() => {
                  const curr = livePrice ?? 0;
                  const support = activeZones
                    .filter((z) => z.direction === "bullish" && (curr <= 0 || z.price_top <= curr * 1.02))
                    .sort((a, b) => b.price_top - a.price_top)[0];
                  const resist = activeZones
                    .filter((z) => z.direction === "bearish" && (curr <= 0 || z.price_bottom >= curr * 0.98))
                    .sort((a, b) => a.price_bottom - b.price_bottom)[0];
                  const hint = [
                    `围绕 ${symbol}（当前${regimeCn}，${pdCn}）设计一个带防插针止损的量化交易策略`,
                    support ? `，参考下方支撑位 ${formatPrice(support.price_top, symbol)} 分批介入或设止损` : "",
                    resist ? `，参考上方压力位 ${formatPrice(resist.price_bottom, symbol)} 分批止盈` : "",
                  ].join("");
                  onCreateStrategy(hint);
                }}
              >
                <Sparkles className="size-3.5 text-accent-text" /> AI 写策略
              </VoltButton>
            )}
            <VoltButton size="sm" variant="ghost" onClick={() => onJumpRadar(symbol)}>
              <Radar className="size-3.5 text-warn" /> 排雷
            </VoltButton>
            <VoltButton size="sm" variant="ghost" onClick={() => onJumpAI(symbol)}>
              <Brain className="size-3.5 text-accent-text" /> AI 研判
            </VoltButton>
            <Link
              to={`/trade?tab=execution&symbol=${encodeURIComponent(symbol)}`}
              onClick={onClose}
              className="inline-flex h-7 items-center gap-1 rounded-lg border border-accent/40 bg-accent-soft px-2.5 text-[11.5px] font-semibold text-accent-text transition hover:bg-accent/20"
            >
              风控下单 →
            </Link>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        {/* Drawer Mode Switch: K-Line & Verdict | Multi-Timeframe Structure & Anti-Fakeout */}
        <SpringPillTabs
          size="sm"
          value={activeTab}
          onChange={(tab) => {
            setActiveTab(tab);
            onTabChange?.(tab);
          }}
          className="w-full justify-between"
          items={[
            {
              id: "chart",
              label: (
                <span className="inline-flex items-center gap-1.5">
                  <CandlestickChart className="size-3.5" />
                  <span>K 线与大白话解读</span>
                </span>
              ),
            },
            {
              id: "mtf",
              label: (
                <span className="inline-flex items-center gap-1.5">
                  <Table2 className="size-3.5" />
                  <span>多周期支撑与防假突破</span>
                </span>
              ),
            },
          ]}
        />

        {activeTab === "chart" ? (
          <>
            {/* Plain-Language Comprehensive Verdict Card */}
            <div
              className={cn(
                "rounded-2xl border px-4 py-3 text-[12.5px] leading-relaxed",
                verdict.tone === "warn"
                  ? "border-warn/40 bg-warn/10 text-text"
                  : "border-accent/25 bg-accent-soft/40 text-text"
              )}
            >
              <div className="mb-1 flex items-center gap-1.5 text-[11.5px] font-bold text-accent-text">
                <Sparkles className="size-3.5" />
                <span>大白话综合解读</span>
                {row && (
                  <span
                    title={VOLUME_RATIO_HINT}
                    className="ml-auto font-mono text-[11px] font-semibold text-text-2"
                  >
                    机会分{" "}
                    {row.score != null && Number.isFinite(row.score) ? row.score.toFixed(0) : "—"} · {VOLUME_RATIO_LABEL}{" "}
                    {formatVolumeRatio(row.volume_ratio, 1, volumeRatioCap(row.market_id))}
                  </span>
                )}
              </div>
              <p className="text-text-2">{verdict.text}</p>
            </div>

            {/* Controls Row: Timeframe + Overlay Toggles */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <SpringPillTabs
                size="sm"
                value={timeframe}
                onChange={onTimeframeChange}
                items={TIMEFRAMES.map((tf) => ({
                  id: tf,
                  label: <span className="font-mono text-[11px]">{tf}</span>,
                  disabled: isEquity && !isEquityTimeframeSupported(tf),
                  disabledReason: `股票行情源不提供 ${tf} K 线（仅 1m/5m/15m/30m/1h/1d）`,
                }))}
              />

              <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
                <button
                  type="button"
                  aria-pressed={showStructure}
                  onClick={onToggleStructure}
                  className={cn(
                    "rounded-full border px-2.5 py-1 transition",
                    showStructure
                      ? "border-bull/40 bg-bull-soft font-semibold text-bull"
                      : "border-border bg-surface text-text-3 hover:text-text"
                  )}
                >
                  支撑/压力区 ({activeZones.length})
                </button>
                <button
                  type="button"
                  aria-pressed={showManipMarkers}
                  onClick={onToggleManipMarkers}
                  className={cn(
                    "rounded-full border px-2.5 py-1 transition",
                    showManipMarkers
                      ? "border-accent/40 bg-accent-soft font-semibold text-accent-text"
                      : "border-border bg-surface text-text-3 hover:text-text"
                  )}
                >
                  庄家异动点 ({markers.length})
                </button>
              </div>
            </div>

            {/* Generous 360px K-Line Stage */}
            <div className="relative h-[360px] w-full overflow-hidden rounded-2xl border border-border bg-surface/50">
              {candles.length >= 2 ? (
                <>
                  <DeskChart
                    candles={candles}
                    priceLines={priceLines}
                    markers={markers}
                    volume
                    seriesKey={`${symbol}:${timeframe}`}
                  />
                </>
              ) : candlesLoading ? (
                <div className="flex h-full items-center justify-center gap-2 text-[12.5px] text-text-2">
                  <span className="size-2 animate-pulse rounded-full bg-accent" />
                  <span>正在拉取 {symbol} 实时 K 线…</span>
                </div>
              ) : (
                <div className="flex h-full flex-col items-center justify-center px-6 text-center">
                  <div className="rounded-2xl border border-border bg-card px-5 py-4 shadow-card">
                    <div className="font-display text-[14px] font-bold text-text">
                      {candlesError
                        ? `${symbol} ${timeframe} K 线拉取失败`
                        : candles.length === 1
                        ? `${symbol} ${timeframe} 仅返回 1 根 K 线`
                        : `${symbol} ${timeframe} 公开 K 线暂不可用`}
                    </div>
                    <p className="mt-1 text-[12px] text-text-2">
                      {candlesError
                        ? `行情接口未返回该标的的 ${timeframe} K 线（该周期可能不被数据源支持），可重试或切换周期。`
                        : candles.length === 1
                        ? "单根 K 线无法绘制走势，请稍后重试或切换周期。"
                        : "公开行情源当前未返回该标的 K 线，可重试或稍后再试。"}
                    </p>
                    <div className="mt-2.5 flex items-center justify-center gap-3">
                      {onRetryCandles && (
                        <VoltButton size="sm" variant="secondary" onClick={onRetryCandles}>
                          重新拉取
                        </VoltButton>
                      )}
                      {isEquity && timeframe !== "1d" && (
                        <VoltButton size="sm" variant="secondary" onClick={() => onTimeframeChange("1d")}>
                          改用日线查看
                        </VoltButton>
                      )}
                      <Link
                        to="/settings?tab=connections&group=market"
                        className="font-mono text-[11.5px] font-semibold text-accent-text hover:underline"
                      >
                        连接行情源 →
                      </Link>
                    </div>
                  </div>
                </div>
              )}
            </div>

            {effectiveTimeframe && effectiveTimeframe !== timeframe && (
              <p className="text-[11.5px] text-text-3">
                数据源未提供 {timeframe} 周期，已按实际 {effectiveTimeframe} 周期绘制。
              </p>
            )}

            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-surface/65 px-3 py-2 font-mono text-[11.5px] text-text-3">
              <span>
                24h 高{" "}
                <strong className="tnum text-bull">
                  {dayHighLow ? formatPrice(dayHighLow.high, symbol) : "—"}
                </strong>
              </span>
              <span>
                24h 低{" "}
                <strong className="tnum text-bear">
                  {dayHighLow ? formatPrice(dayHighLow.low, symbol) : "—"}
                </strong>
              </span>
              {!dayHighLow && <span className="font-sans text-[11px]">当前 K 线窗口不足 24h</span>}
            </div>

            {/* Active Support / Resistance Zones */}
            <div className="space-y-2">
              <div className="text-[11.5px] font-semibold text-text-2">关键支撑与压力参考区间</div>
              {activeZones.length === 0 ? (
                <div className="flex items-center gap-2 rounded-xl border border-dashed border-border p-3.5 text-[12px] text-text-3">
                  <Waves className="size-4 shrink-0" />
                  <span>当前周期暂未识别出明显支撑/压力区，可切换 1h / 4h 查看大级别结构。</span>
                </div>
              ) : (
                <div className="space-y-1.5">
                  {activeZones.slice(0, 5).map((z) => {
                    const bull = z.direction === "bullish";
                    const term = explainStructureTerm(z.zone_type);
                    return (
                      <div
                        key={z.zone_id}
                        className="flex items-center justify-between gap-2.5 rounded-xl border border-border bg-surface/65 px-3 py-2 font-mono text-[11.5px]"
                      >
                        <WarmTooltip content={term.tip}>
                          <span
                            className={cn(
                              "rounded-md px-2 py-0.5 font-sans text-[11px] font-semibold",
                              bull ? "bg-bull-soft text-bull" : "bg-bear-soft text-bear"
                            )}
                          >
                            {bull ? "支撑 · " : "压力 · "}
                            {term.label}
                          </span>
                        </WarmTooltip>
                        <span className="tnum flex-1 truncate text-text">
                          {formatPrice(z.price_bottom, symbol)} — {formatPrice(z.price_top, symbol)}
                        </span>
                        <InlineMeterBar
                          pct={z.current_strength * 100}
                          tone={bull ? "bull" : "bear"}
                          width={44}
                        />
                        <span className="tnum w-8 text-right text-[11px] font-semibold text-text-2">
                          {(z.current_strength * 100).toFixed(0)}%
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </>
        ) : (
          /* TAB 2: Multi-Timeframe Structure Confluence & 12-Bar Anti-Fakeout Shield (for ANY symbol) */
          <div className="space-y-4">
            {/* Health & Plain-Language Explanation */}
            <div className="quant-well flex items-center gap-3.5 rounded-2xl p-4">
              <RingGauge
                value={score}
                size={54}
                strokeWidth={5}
                tone={score == null ? "accent" : score >= 60 ? "bull" : score >= 35 ? "warn" : "accent"}
                label={score == null ? undefined : `${score}`}
                sublabel="结构分"
              />
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[13.5px] font-bold text-text">{regimeCn}</span>
                  <span className="rounded-full border border-border bg-card px-2 py-0.5 text-[11px] text-text-2">
                    {pdCn}
                  </span>
                </div>
                <p className="text-[11.5px] leading-relaxed text-text-3">
                  小周期扎针破位不算数，系统会等大周期收盘确认，帮策略过滤假跌破洗盘并计算防插针止损位。
                </p>
              </div>
            </div>

            {/* Multi-Timeframe Strength Confluence Matrix */}
            <div className="overflow-hidden rounded-2xl border border-border bg-card shadow-card">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
                <span className="text-[12px] font-semibold text-text">
                  多周期支撑压力共鸣矩阵（基准 {matrix?.base_timeframe ?? "5m"}）
                </span>
                <div className="flex items-center gap-2.5 font-mono text-[11px] text-text-3">
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-sm bg-bull" /> 生效中
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-sm bg-warn" /> 临近
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-sm bg-bear" /> 已失效
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-sm bg-surface-2" /> 无结构
                  </span>
                </div>
              </div>
              {matrixLoading ? (
                <div role="status" className="flex items-center justify-center gap-2 px-4 py-6 text-[12px] text-text-3">
                  <span className="size-2 animate-pulse rounded-full bg-accent" />
                  <span>正在计算 {symbol} 多周期支撑压力共鸣…</span>
                </div>
              ) : matrixRows.length === 0 ? (
                <div className="px-4 py-6 text-center text-[12px] text-text-3">
                  {symbol} 暂无多周期共鸣数据（连接实时行情或切换主流标的即可自动计算）。
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-[12px]">
                    <thead>
                      <tr className="border-b border-border text-left font-mono text-[11px] text-text-3">
                        <th className="px-3.5 py-2 font-medium">周期</th>
                        {zoneTypes.map((z) => {
                          const term = explainStructureTerm(z);
                          return (
                            <th key={z} className="border-l border-border/50 px-2.5 py-2 text-center font-sans font-medium">
                              <WarmTooltip content={term.tip}>
                                <span className="cursor-help border-b border-dotted border-border-hover">
                                  {term.label}
                                </span>
                              </WarmTooltip>
                            </th>
                          );
                        })}
                      </tr>
                    </thead>
                    <tbody>
                      {matrixRows.map((r) => (
                        <tr key={r.timeframe} className="border-b border-border/50 last:border-0 hover:bg-surface-hover">
                          <td className="px-3.5 py-2 font-mono font-bold text-text">{r.timeframe}</td>
                          {zoneTypes.map((z) => (
                            <MatrixCellBadge key={z} cell={r.cells[z]} />
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* 12-Bar Cross-Timeframe Anti-Fakeout Shadow Windows */}
            <div className="quant-well space-y-2 rounded-2xl p-4">
              <div className="flex items-center justify-between">
                <span className="text-[12px] font-semibold text-text">
                  12 根 K 线大周期防假突破观察窗 ({shadowList.length})
                </span>
                {shadowList.length > 0 ? (
                  <span className="font-mono text-[11px] text-text-3">等待大周期收盘确认</span>
                ) : null}
              </div>
              {shadowList.length === 0 ? (
                <p className="text-[11.5px] text-text-3">
                  {shadowTracked
                    ? "暂无观察窗记录：该标的没有等待大周期收盘确认的临时破位。"
                    : "观察窗跟踪暂无记录：当前无法判断该标的是否存在小周期临时破位。"}
                </p>
              ) : (
                <div className="space-y-2">
                  {shadowList.slice(0, 4).map((w, idx) => {
                    const elapsed = numOrNull(w.fast_candle_count);
                    const req = numOrNull(w.fast_candle_max);
                    const stateKey = String(w.status ?? "").trim().toLowerCase();
                    return (
                      <div key={idx} className="space-y-1.5 rounded-xl border border-border bg-card p-3">
                        <div className="flex items-center justify-between font-mono text-[11px]">
                          <span className="font-bold text-text">
                            {String(w.timeframe ?? "—")} · {SHADOW_STATE_CN[stateKey] ?? "未知"}
                          </span>
                          <span className="tnum font-semibold text-accent-text">
                            {elapsed != null && req != null ? `${elapsed} / ${req} 根 K 线` : "进度未知"}
                          </span>
                        </div>
                        {elapsed != null && req != null ? (
                          <SegmentedSlotMeter filled={elapsed} total={Math.max(1, req)} tone="bull" />
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Liquidity Pools & Recent Structure Events */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="quant-well space-y-1.5 rounded-2xl p-3.5">
                <div className="text-[11.5px] font-semibold text-text">
                  资金止损聚集位 ({structureKnown ? structure?.liquidity_pools.length ?? 0 : "—"})
                </div>
                {!structureKnown ? (
                  <p className="text-[11.5px] text-text-3">结构数据暂不可用，无法识别止损聚集区。</p>
                ) : (structure?.liquidity_pools ?? []).length === 0 ? (
                  <p className="text-[11.5px] text-text-3">暂无明显等高/等低止损聚集区。</p>
                ) : (
                  structure!.liquidity_pools.slice(0, 4).map((p) => {
                    const term = explainStructureTerm(p.pool_type);
                    return (
                      <div
                        key={p.pool_id}
                        className="flex items-center justify-between rounded-lg bg-card px-2.5 py-1.5 font-mono text-[11px]"
                      >
                        <WarmTooltip content={term.tip}>
                          <span className={cn("font-sans", p.side === "buy_side" ? "text-bull" : "text-bear")}>
                            {p.side === "buy_side" ? "上方" : "下方"} · {term.label}
                          </span>
                        </WarmTooltip>
                        <span className="tnum font-semibold text-text">
                          {formatPrice(p.price_level, symbol)}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="quant-well space-y-1.5 rounded-2xl p-3.5">
                <div className="text-[11.5px] font-semibold text-text">
                  近期结构突破事件 ({structureKnown ? structure?.events.length ?? 0 : "—"})
                </div>
                {!structureKnown ? (
                  <p className="text-[11.5px] text-text-3">结构数据暂不可用，无法识别突破事件。</p>
                ) : (structure?.events ?? []).length === 0 ? (
                  <p className="text-[11.5px] text-text-3">暂无趋势延续或反转突破事件。</p>
                ) : (
                  structure!.events.slice(0, 4).map((ev) => {
                    const term = explainStructureTerm(ev.event_type);
                    return (
                      <div
                        key={ev.event_id}
                        className="flex items-center justify-between rounded-lg bg-card px-2.5 py-1.5 font-mono text-[11px]"
                      >
                        <WarmTooltip content={term.tip}>
                          <span className="rounded bg-accent-soft px-1.5 py-0.5 font-sans text-[11px] font-semibold text-accent-text">
                            {term.label}
                          </span>
                        </WarmTooltip>
                        <span className="tnum font-semibold text-text">
                          {formatPrice(ev.price, symbol)}
                        </span>
                        <span className="text-[11px] text-text-3">{ev.timeframe}</span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </ObsidianDrawer>
  );
}
