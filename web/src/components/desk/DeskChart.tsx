import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { formatChartCrosshairTime, formatChartTickMark, formatSignedPct, formatVolume, significantPriceDigits } from "@/lib/format";
import { useTheme } from "@/theme/ThemeProvider";

export interface DeskCandle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
}

export interface DeskPriceLine {
  price: number;
  title: string;
  color: string;
  dashed?: boolean;
  /**
   * Whether the price axis carries this line's value. The library stacks axis labels that would
   * collide, which moves a label away from its own line and paints over the axis ticks, so a line
   * whose price is listed elsewhere (a zone table, a legend chip) must not claim an axis label.
   */
  axisLabel?: boolean;
}

export interface DeskMarker {
  time: number;
  position: "aboveBar" | "belowBar" | "inBar";
  color: string;
  shape: "circle" | "square" | "arrowUp" | "arrowDown";
  text?: string;
}

type LegendKey = "o" | "h" | "l" | "c" | "chg" | "vol";

const LEGEND_FIELDS: Array<{ key: LegendKey; label: string }> = [
  { key: "o", label: "开" },
  { key: "h", label: "高" },
  { key: "l", label: "低" },
  { key: "c", label: "收" },
  { key: "chg", label: "本根涨跌" },
];

export function DeskChart({
  candles,
  priceLines = [],
  markers = [],
  volume = false,
  background,
  text,
  grid,
  up,
  down,
  crosshairColor,
  seriesKey,
}: {
  candles: DeskCandle[];
  priceLines?: DeskPriceLine[];
  markers?: DeskMarker[];
  volume?: boolean;
  background?: string;
  text?: string;
  grid?: string;
  up?: string;
  down?: string;
  crosshairColor?: string;
  /** Identity of the plotted series (symbol + timeframe). Changing it re-fits the viewport. */
  seriesKey?: string;
}) {
  const { isCyber, isCnPolarity } = useTheme();
  const themeGreen = isCyber ? "#00ff9d" : "#3df584";
  const themeRed = isCyber ? "#ff3b3b" : "#ff4d6d";
  const polarityUp = isCnPolarity ? themeRed : themeGreen;
  const polarityDown = isCnPolarity ? themeGreen : themeRed;
  const resolvedBg = background ?? (isCyber ? "#0e0e11" : "#121216");
  const resolvedText = text ?? (isCyber ? "#a1a1aa" : "#9ba0ae");
  const resolvedGrid = grid ?? (isCyber ? "rgba(255,255,255,0.035)" : "rgba(255,255,255,0.045)");
  const resolvedUp = up ?? polarityUp;
  const resolvedDown = down ?? polarityDown;
  const volUpRgba = isCnPolarity
    ? isCyber ? "rgba(255, 59, 59, 0.28)" : "rgba(255, 77, 109, 0.3)"
    : isCyber ? "rgba(0, 255, 157, 0.24)" : "rgba(61, 245, 132, 0.28)";
  const volDownRgba = isCnPolarity
    ? isCyber ? "rgba(0, 255, 157, 0.24)" : "rgba(61, 245, 132, 0.28)"
    : isCyber ? "rgba(255, 59, 59, 0.28)" : "rgba(255, 77, 109, 0.3)";
  const resolvedScaleBorder = isCyber ? "rgba(255,255,255,0.07)" : "#26262c";
  const resolvedCrosshairLabelBg = isCyber ? "#111111" : "#17171c";
  const resolvedCrosshair = crosshairColor ?? (isCyber ? "#00ff9d" : "#d8ff3d");

  const node = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markersPlugin = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const volumeSeries = useRef<ISeriesApi<"Histogram"> | null>(null);
  const lineRefs = useRef<IPriceLine[]>([]);
  const candlesRef = useRef<DeskCandle[]>(candles);
  const indexByTime = useRef<Map<number, number>>(new Map());
  const precisionRef = useRef(2);
  const fittedKeyRef = useRef<string | null>(null);
  const legend = useRef<Partial<Record<LegendKey, HTMLSpanElement | null>>>({});
  const [epoch, setEpoch] = useState(0);

  const paint = (idx: number) => {
    const rows = candlesRef.current;
    const bar = rows[idx];
    if (!bar) return;
    const digits = precisionRef.current;
    const fmt = (v: number) =>
      v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    const prev = idx > 0 ? rows[idx - 1] : undefined;
    const spans = legend.current;
    if (spans.o) spans.o.textContent = fmt(bar.open);
    if (spans.h) spans.h.textContent = fmt(bar.high);
    if (spans.l) spans.l.textContent = fmt(bar.low);
    if (spans.c) spans.c.textContent = fmt(bar.close);
    if (spans.chg) {
      const chg = prev && prev.close > 0 ? ((bar.close - prev.close) / prev.close) * 100 : null;
      spans.chg.textContent = chg == null ? "—" : formatSignedPct(chg);
      spans.chg.style.color = chg == null ? "" : chg >= 0 ? resolvedUp : resolvedDown;
    }
    if (spans.vol) spans.vol.textContent = bar.volume == null ? "—" : formatVolume(bar.volume, "");
  };

  useEffect(() => {
    const el = node.current;
    if (!el) return;
    const next = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: resolvedBg },
        textColor: resolvedText,
        fontFamily: isCyber
          ? '"IBM Plex Mono", ui-monospace, monospace'
          : '"JetBrains Mono", ui-monospace, monospace',
        fontSize: 11,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: resolvedGrid },
        horzLines: { color: resolvedGrid },
      },
      // The crosshair label is formatted by the library default, which follows the browser locale
      // and does not match the axis.
      localization: { timeFormatter: formatChartCrosshairTime },
      // A corner tick that lands on the canvas edge is drawn half-cut; this keeps only whole labels.
      rightPriceScale: { borderColor: resolvedScaleBorder, entireTextOnly: true },
      // A time label is centred on its tick, so a tick at the plot edge is drawn half-cut.
      // `fixLeftEdge` lets the library pull the first label into view. The right inset is in
      // pixels because a bar-count offset collapses once bars are only a few pixels wide
      // (4 bars ≈ 8px at 2px/bar, and the newest label still clipped to "2027:").
      timeScale: {
        borderColor: resolvedScaleBorder,
        timeVisible: true,
        secondsVisible: false,
        rightOffsetPixels: 48,
        fixLeftEdge: true,
        tickMarkFormatter: formatChartTickMark,
      },
      crosshair: {
        vertLine: { color: resolvedCrosshair, labelBackgroundColor: resolvedCrosshairLabelBg },
        horzLine: { color: resolvedCrosshair, labelBackgroundColor: resolvedCrosshairLabelBg },
      },
      handleScroll: true,
      handleScale: true,
    });
    const price = next.addSeries(CandlestickSeries, {
      upColor: resolvedUp,
      downColor: resolvedDown,
      borderUpColor: resolvedUp,
      borderDownColor: resolvedDown,
      wickUpColor: resolvedUp,
      wickDownColor: resolvedDown,
      priceFormat: { type: "price", precision: precisionRef.current, minMove: 10 ** -precisionRef.current },
    });
    const bars = volume
      ? next.addSeries(HistogramSeries, {
          priceFormat: { type: "volume" },
          priceScaleId: "volume",
          lastValueVisible: false,
          priceLineVisible: false,
        })
      : null;
    if (bars) next.priceScale("volume").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 }, visible: false });
    chart.current = next;
    series.current = price;
    markersPlugin.current = createSeriesMarkers(price, []);
    volumeSeries.current = bars;

    const onMove = (param: MouseEventParams<Time>) => {
      const rows = candlesRef.current;
      if (rows.length === 0) return;
      const t = param.time;
      const idx = typeof t === "number" ? indexByTime.current.get(t) : undefined;
      paint(idx ?? rows.length - 1);
    };
    next.subscribeCrosshairMove(onMove);
    setEpoch((v) => v + 1);

    return () => {
      next.unsubscribeCrosshairMove(onMove);
      markersPlugin.current?.detach();
      markersPlugin.current = null;
      lineRefs.current = [];
      next.remove();
      chart.current = null;
      series.current = null;
      volumeSeries.current = null;
      fittedKeyRef.current = null;
    };
  }, [resolvedBg, resolvedText, resolvedGrid, resolvedScaleBorder, resolvedCrosshair, resolvedCrosshairLabelBg, resolvedUp, resolvedDown, volume, isCyber]);

  useEffect(() => {
    const s = series.current;
    const c = chart.current;
    if (!s || !c) return;
    const rows = candles;
    candlesRef.current = rows;
    const map = new Map<number, number>();
    rows.forEach((bar, i) => map.set(bar.time, i));
    indexByTime.current = map;

    if (rows.length === 0) {
      s.setData([]);
      volumeSeries.current?.setData([]);
      return;
    }

    // Axis precision must follow the asset magnitude: a fixed 2 decimals renders
    // sub-cent assets (PEPE/SHIB style) as a flat 0.00 line.
    const maxAbs = rows.reduce((m, bar) => Math.max(m, Math.abs(bar.close), Math.abs(bar.high), Math.abs(bar.low)), 0);
    const digits = significantPriceDigits(maxAbs);
    if (digits !== precisionRef.current) {
      precisionRef.current = digits;
      s.applyOptions({ priceFormat: { type: "price", precision: digits, minMove: 10 ** -digits } });
    }

    const ts = c.timeScale();

    s.setData(
      rows.map((bar) => ({
        time: bar.time as Time,
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
      }))
    );
    volumeSeries.current?.setData(
      rows.map((bar) => ({
        time: bar.time as Time,
        value: bar.volume ?? 0,
        color: bar.close >= bar.open ? volUpRgba : volDownRgba,
      }))
    );

    const key = seriesKey ?? "default";
    if (fittedKeyRef.current !== key) {
      fittedKeyRef.current = key;
      ts.fitContent();
    }
    // A streaming append needs no scroll call: the library keeps the viewport anchored to the
    // newest bar and preserves `rightOffsetPixels`. `scrollToRealTime()` would instead snap the
    // offset to `rightOffset` (0) and push the newest bar — and its label — into the price axis.
    paint(rows.length - 1);
  }, [candles, volUpRgba, volDownRgba, epoch, seriesKey]);

  useEffect(() => {
    const s = series.current;
    if (!s) return;
    for (const prev of lineRefs.current) {
      try {
        s.removePriceLine(prev);
      } catch {
        // ignore stale handle during chart unmount
      }
    }
    lineRefs.current = priceLines
      .filter((item) => Number.isFinite(item.price) && item.price > 0)
      .map((pl) =>
        s.createPriceLine({
          price: pl.price,
          color: pl.color,
          lineWidth: 1,
          lineStyle: pl.dashed === false ? LineStyle.Solid : LineStyle.Dashed,
          axisLabelVisible: pl.axisLabel !== false,
          // A title is drawn inside the plot, flush against the price axis, so it covers the newest
          // bars — the ones a trader is looking at. The name lives in the legend instead.
          title: "",
        })
      );
  }, [priceLines, epoch]);

  useEffect(() => {
    if (!markersPlugin.current) return;
    const mapped: SeriesMarker<Time>[] = markers
      .filter((m) => Number.isFinite(m.time))
      .slice()
      .sort((a, b) => a.time - b.time)
      .map((m) => ({
        time: m.time as Time,
        position: m.position,
        color: m.color,
        shape: m.shape,
        text: m.text,
      }));
    markersPlugin.current.setMarkers(mapped);
  }, [markers, epoch]);

  // One chip per distinct line style. Ten zone edges share four names, so a chip per line drew ten
  // identical labels that identified nothing and wrapped the legend over the top of the plot.
  const legendLines = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<DeskPriceLine & { key: string }> = [];
    for (const pl of priceLines) {
      if (!Number.isFinite(pl.price) || pl.price <= 0 || !pl.title) continue;
      const style = pl.dashed === false ? "solid" : "dashed";
      const key = `${pl.title}|${pl.color}|${style}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ ...pl, key });
    }
    return out;
  }, [priceLines]);

  return (
    <div className="relative h-full min-h-0 w-full">
      <div ref={node} className="h-full min-h-0 w-full" />
      {/* The right inset keeps the legend clear of the price scale, which is drawn inside the canvas. */}
      <div className="pointer-events-none absolute left-2 right-[84px] top-1.5 z-10 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 font-mono text-[10.5px] leading-none tnum">
        {LEGEND_FIELDS.map((field) => (
          <span key={field.key} className="inline-flex items-center gap-1">
            <span className="text-text-3">{field.label}</span>
            <span
              ref={(el) => {
                legend.current[field.key] = el;
              }}
              className="text-text-2"
            >
              —
            </span>
          </span>
        ))}
        {volume && (
          <span className="inline-flex items-center gap-1">
            <span className="text-text-3">量</span>
            <span
              ref={(el) => {
                legend.current.vol = el;
              }}
              className="text-text-2"
            >
              —
            </span>
          </span>
        )}
        {legendLines.map((pl) => (
          <span key={pl.key} className="inline-flex items-center gap-1">
            <span
              className="inline-block w-3 border-t-2"
              style={{ borderColor: pl.color, borderTopStyle: pl.dashed === false ? "solid" : "dashed" }}
            />
            <span className="text-text-2">{pl.title}</span>
          </span>
        ))}
      </div>
      {candles.length === 0 && (
        <div className="pointer-events-none absolute inset-0 grid place-items-center font-mono text-[11px] text-text-3">
          暂无 K 线数据
        </div>
      )}
    </div>
  );
}
