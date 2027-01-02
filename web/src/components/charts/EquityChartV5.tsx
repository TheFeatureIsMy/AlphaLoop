import { useEffect, useRef } from "react";
import {
  AreaSeries,
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  createChart,
  type AutoscaleInfoProvider,
  type IChartApi,
  type ISeriesApi,
  type Time,
} from "lightweight-charts";
import { useTheme } from "@/theme/ThemeProvider";
import { formatChartCrosshairTime, formatChartTickMark, formatSignedPct } from "@/lib/format";

export interface ChartPoint {
  date: string;
  value: number;
}

export interface MultiLineSeriesInput {
  id: string;
  label: string;
  color: string;
  dashed?: boolean;
  data: ChartPoint[];
}

export interface EquityChartHoverPoint {
  /** Date string of the rendered point, exactly as the caller supplied it. */
  date: string;
  /** Index of the rendered point in the caller's input array. */
  index: number;
}

export interface EquityChartHover {
  /** Raw date of the point the crosshair snapped to (first series that has one). */
  date: string;
  values: Record<string, number>;
  /** Rendered point per series id — never resolved by re-deriving a day from the timestamp. */
  points: Record<string, EquityChartHoverPoint>;
}

interface NormalizedPoint {
  time: Time;
  value: number;
  rawDate: string;
  index: number;
}

const HAS_TIME = /\d{2}:\d{2}/;

function timeKey(t: Time): string {
  if (typeof t === "string") return t;
  if (typeof t === "number") return String(t);
  return `${t.year}-${String(t.month).padStart(2, "0")}-${String(t.day).padStart(2, "0")}`;
}

/**
 * Normalize ISO / date strings into strictly ascending unique keys for lightweight-charts v5.
 * Curves that carry a time component (per-trade backtest curves) keep their full timestamp,
 * otherwise every same-day point would collapse into one and lose intraday moves.
 */
function normalizeSeries(points: ChartPoint[]): NormalizedPoint[] {
  const carriesTime = points.some((pt) => typeof pt.date === "string" && HAS_TIME.test(pt.date));
  const byKey = new Map<string, NormalizedPoint & { sortKey: number }>();

  points.forEach((pt, index) => {
    if (!Number.isFinite(pt.value) || !pt.date) return;
    const raw = pt.date.trim();
    const ms = Date.parse(raw);
    if (Number.isNaN(ms)) return;
    if (carriesTime) {
      const sec = Math.floor(ms / 1000);
      byKey.set(String(sec), { time: sec as Time, value: pt.value, rawDate: raw, index, sortKey: ms });
      return;
    }
    // Date-only input: keep the caller's own calendar day instead of re-deriving it in UTC.
    const day = /^\d{4}-\d{2}-\d{2}$/.test(raw) ? raw : new Date(ms).toISOString().slice(0, 10);
    byKey.set(day, { time: day as Time, value: pt.value, rawDate: raw, index, sortKey: ms });
  });

  return Array.from(byKey.values())
    .sort((a, b) => a.sortKey - b.sortKey)
    .map(({ time, value, rawDate, index }) => ({ time, value, rawDate, index }));
}

/**
 * A flat (or micro-moving) series must read as flat: with no floor on the visible span the
 * library auto-scales a constant 100,000 curve onto a ±0.06 axis, implying moves that never
 * happened. Real variation is always left to the library's own scaling.
 */
function flatSpanFloor(minSpan: number): AutoscaleInfoProvider {
  return (base) => {
    const original = base();
    const range = original?.priceRange;
    if (!range || !Number.isFinite(range.minValue) || !Number.isFinite(range.maxValue)) return original;
    if (range.maxValue - range.minValue >= minSpan) return original;
    const mid = (range.minValue + range.maxValue) / 2;
    return { ...original, priceRange: { minValue: mid - minSpan / 2, maxValue: mid + minSpan / 2 } };
  };
}

export function EquityChartV5({
  mode = "equity",
  primaryData = [],
  overlayData = [],
  drawdownData = [],
  multiSeries = [],
  positive = true,
  height = 300,
  valueSuffix = "%",
  ddCompact = false,
  hideOverlayLastValue = false,
  onHover,
}: {
  mode?: "equity" | "dd" | "multi";
  primaryData?: ChartPoint[];
  overlayData?: ChartPoint[];
  drawdownData?: ChartPoint[];
  multiSeries?: MultiLineSeriesInput[];
  positive?: boolean;
  height?: number;
  valueSuffix?: string;
  ddCompact?: boolean;
  hideOverlayLastValue?: boolean;
  onHover?: (hover: EquityChartHover | null) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const onHoverRef = useRef(onHover);
  onHoverRef.current = onHover;
  const { palette, isCnPolarity } = useTheme();

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const isCyber = palette === "cyber";
    const bg = isCyber ? "rgba(24, 24, 27, 0)" : "#121216";
    const text = isCyber ? "#a1a1aa" : "#9ba0ae";
    const grid = isCyber ? "rgba(255,255,255,0.035)" : "#26262c";
    const border = isCyber ? "rgba(255,255,255,0.07)" : "#26262c";
    const rawGreen = isCyber ? "#00ff9d" : "#3df584";
    const rawRed = isCyber ? "#ff3b3b" : "#ff4d6d";
    const bull = isCnPolarity ? rawRed : rawGreen;
    const bear = isCnPolarity ? rawGreen : rawRed;
    const greenTop = isCyber ? "rgba(0, 255, 157, 0.14)" : "rgba(61, 245, 132, 0.24)";
    const redTop = isCyber ? "rgba(255, 59, 59, 0.16)" : "rgba(255, 77, 109, 0.24)";
    const bullTop = isCnPolarity ? redTop : greenTop;
    const bearTop = isCnPolarity ? greenTop : redTop;
    const ddTop = isCnPolarity ? "rgba(0, 255, 157, 0.02)" : "rgba(255, 59, 59, 0.02)";
    const ddBottom = isCnPolarity
      ? isCyber ? "rgba(0, 255, 157, 0.18)" : "rgba(61, 245, 132, 0.22)"
      : isCyber ? "rgba(255, 59, 59, 0.2)" : "rgba(255, 77, 109, 0.22)";
    const accent = isCyber ? "#00ff9d" : "#d8ff3d";
    const crosshairLabel = isCyber ? "#111111" : "#17171c";

    const inputs =
      mode === "multi"
        ? multiSeries.flatMap((s) => s.data)
        : mode === "dd"
          ? drawdownData
          : [...primaryData, ...overlayData];
    // Intraday points are only legible when the axis stops collapsing them into dates.
    const intraday = inputs.some((pt) => typeof pt?.date === "string" && HAS_TIME.test(pt.date));

    const chart: IChartApi = createChart(el, {
      width: el.clientWidth || 640,
      height,
      layout: {
        background: { type: ColorType.Solid, color: bg },
        textColor: text,
        fontFamily: isCyber
          ? "'IBM Plex Mono', ui-monospace, monospace"
          : "'JetBrains Mono', ui-monospace, monospace",
        fontSize: 11,
        attributionLogo: false,
      },
      grid: {
        vertLines: { visible: false },
        horzLines: { color: grid, style: LineStyle.Dashed },
      },
      // The crosshair label is formatted by the library default, which follows the browser locale
      // and does not match the axis.
      localization: { timeFormatter: formatChartCrosshairTime },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: isCyber ? "rgba(0,255,157,0.28)" : "rgba(255,255,255,0.22)",
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: crosshairLabel,
        },
        horzLine: {
          color: isCyber ? "rgba(0,255,157,0.18)" : "rgba(255,255,255,0.16)",
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: crosshairLabel,
        },
      },
      rightPriceScale: {
        borderVisible: false,
        // A corner tick that lands on the canvas edge is drawn half-cut; this keeps only whole labels.
        entireTextOnly: true,
        scaleMargins:
          mode === "dd"
            ? ddCompact
              ? { top: 0.36, bottom: 0.06 }
              : { top: 0.12, bottom: 0.08 }
            : { top: 0.2, bottom: 0.08 },
      },
      timeScale: {
        borderColor: border,
        timeVisible: intraday,
        fixLeftEdge: true,
        fixRightEdge: true,
        tickMarkFormatter: formatChartTickMark,
      },
      handleScroll: { mouseWheel: false, pressedMouseMove: true },
      handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true },
    });

    const seriesMap = new Map<string, ISeriesApi<"Area" | "Line">>();
    const pointLookups = new Map<string, Map<string, EquityChartHoverPoint>>();
    const registerPoints = (id: string, norm: NormalizedPoint[]) => {
      pointLookups.set(id, new Map(norm.map((p) => [timeKey(p.time), { date: p.rawDate, index: p.index }])));
    };
    const fmt = (v: number) =>
      valueSuffix === "%" ? formatSignedPct(v, 1) : `${v.toFixed(2)}${valueSuffix}`;

    // Axis resolution the formatter can actually show: anything narrower than this reads as noise.
    const resolution = valueSuffix === "%" ? 0.1 : 0.01;
    const spanFloor = (norm: NormalizedPoint[]) => {
      const level = norm.reduce((m, p) => Math.max(m, Math.abs(p.value)), 0);
      return flatSpanFloor(mode === "dd" ? 1 : Math.max(level * 0.002, resolution * 10));
    };

    if (mode === "multi") {
      for (const s of multiSeries) {
        const norm = normalizeSeries(s.data);
        if (norm.length < 2) continue;
        const line = chart.addSeries(LineSeries, {
          color: s.color,
          lineWidth: s.dashed ? 1.5 as 2 : 2,
          lineStyle: s.dashed ? LineStyle.Dashed : LineStyle.Solid,
          priceLineVisible: false,
          crosshairMarkerRadius: 4,
          priceFormat: { type: "custom", formatter: fmt },
          autoscaleInfoProvider: spanFloor(norm),
        });
        line.setData(norm.map((p) => ({ time: p.time, value: p.value })));
        seriesMap.set(s.id, line);
        registerPoints(s.id, norm);
      }
    } else if (mode === "dd") {
      const normDd = normalizeSeries(drawdownData);
      if (normDd.length >= 2) {
        const ddSeries = chart.addSeries(AreaSeries, {
          lineColor: bear,
          lineWidth: 2,
          topColor: ddTop,
          bottomColor: ddBottom,
          invertFilledArea: true,
          priceLineVisible: false,
          lastValueVisible: !ddCompact,
          priceFormat: { type: "custom", formatter: (v: number) => formatSignedPct(v, 1) },
          autoscaleInfoProvider: spanFloor(normDd),
        });
        ddSeries.setData(normDd.map((p) => ({ time: p.time, value: p.value })));
        seriesMap.set("dd", ddSeries);
        registerPoints("dd", normDd);
      }
    } else {
      const normPrimary = normalizeSeries(primaryData);
      if (normPrimary.length >= 2) {
        const lineColor = positive ? bull : bear;
        const area = chart.addSeries(AreaSeries, {
          lineColor,
          lineWidth: 2,
          topColor: positive ? bullTop : bearTop,
          bottomColor: "rgba(0, 0, 0, 0)",
          priceLineVisible: true,
          priceLineColor: lineColor,
          priceLineStyle: LineStyle.Dotted,
          crosshairMarkerRadius: 4,
          priceFormat: { type: "custom", formatter: fmt },
          autoscaleInfoProvider: spanFloor(normPrimary),
        });
        area.setData(normPrimary.map((p) => ({ time: p.time, value: p.value })));
        seriesMap.set("primary", area);
        registerPoints("primary", normPrimary);
      }

      const normOverlay = normalizeSeries(overlayData);
      if (normOverlay.length >= 2) {
        const ov = chart.addSeries(LineSeries, {
          color: accent,
          lineWidth: 1.5 as 2,
          lineStyle: LineStyle.Dashed,
          priceLineVisible: false,
          lastValueVisible: !hideOverlayLastValue,
          priceFormat: { type: "custom", formatter: fmt },
          autoscaleInfoProvider: spanFloor(normOverlay),
        });
        ov.setData(normOverlay.map((p) => ({ time: p.time, value: p.value })));
        seriesMap.set("overlay", ov);
        registerPoints("overlay", normOverlay);
      }
    }

    chart.timeScale().fitContent();

    chart.subscribeCrosshairMove((param) => {
      if (!onHoverRef.current) return;
      if (!param.time || !param.point || param.point.x < 0 || param.point.y < 0) {
        onHoverRef.current(null);
        return;
      }
      const key = timeKey(param.time);
      const values: Record<string, number> = {};
      const points: Record<string, EquityChartHoverPoint> = {};
      for (const [id, s] of seriesMap.entries()) {
        const pt = param.seriesData.get(s) as { value?: number } | undefined;
        if (!pt || typeof pt.value !== "number" || !Number.isFinite(pt.value)) continue;
        // Only report values we can attribute to the exact point that was rendered.
        const hit = pointLookups.get(id)?.get(key);
        if (!hit) continue;
        values[id] = pt.value;
        points[id] = hit;
      }
      const first = Object.values(points)[0];
      if (first) {
        onHoverRef.current({ date: first.date, values, points });
      } else {
        onHoverRef.current(null);
      }
    });

    const ro = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (width && width > 40) {
        chart.applyOptions({ width: Math.floor(width) });
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
    };
  }, [mode, primaryData, overlayData, drawdownData, multiSeries, positive, height, valueSuffix, ddCompact, hideOverlayLastValue, palette, isCnPolarity]);

  return <div ref={containerRef} className="w-full" style={{ height }} />;
}
