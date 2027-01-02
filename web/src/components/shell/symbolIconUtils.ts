import { inferMarketFromSymbol } from "@/lib/market";

export const SYMBOL_BRAND_COLORS: Record<string, string> = {
  // Crypto
  BTC: "#F7931A",
  ETH: "#627EEA",
  SOL: "#9945FF",
  BNB: "#F3BA2F",
  XRP: "#23292F",
  DOGE: "#C2A633",
  ADA: "#0033AD",
  AVAX: "#E84142",
  LINK: "#2A5ADA",
  PEPE: "#3E9F45",
  ARB: "#28A0F0",
  OP: "#FF0420",
  SUI: "#4DA2FF",
  TON: "#0098EA",
  DOT: "#E6007A",
  UNI: "#FF007A",
  AAVE: "#B6509E",
  NEAR: "#00C08B",
  TAO: "#7C3AED",
  LTC: "#345D9D",
  TRX: "#EF0027",
  // US Equities
  NVDA: "#76B900",
  TSLA: "#E31937",
  AAPL: "#6B7280",
  MSFT: "#00A4EF",
  GOOGL: "#4285F4",
  GOOG: "#4285F4",
  AMZN: "#FF9900",
  META: "#0668E1",
  AMD: "#ED1C24",
  TSM: "#C8102E",
  COIN: "#0052FF",
  SPY: "#2563EB",
  QQQ: "#0EA5E9",
  // HK / A-Share highlights
  "00700": "#07C160",
  "09988": "#FF6A00",
  "03690": "#FFC300",
  "01810": "#FF6900",
  "09618": "#E1251B",
  "600519": "#C8102E",
  "300750": "#0052D9",
  "002594": "#D91B24",
  "601318": "#FF6600",
  "600036": "#C60C30",
};

const FALLBACK_PALETTE = [
  "#3B82F6",
  "#10B981",
  "#8B5CF6",
  "#F59E0B",
  "#06B6D4",
  "#EC4899",
  "#6366F1",
  "#14B8A6",
];

function hashColor(key: string): string {
  let h = 0;
  for (let i = 0; i < key.length; i++) {
    h = (h * 31 + key.charCodeAt(i)) >>> 0;
  }
  return FALLBACK_PALETTE[h % FALLBACK_PALETTE.length];
}

export interface ParsedSymbolMeta {
  market: "crypto" | "us_stock" | "hk_stock" | "a_share";
  baseCode: string;
  monogram: string;
  urls: string[];
  brandColor: string;
}

export function parseSymbolMeta(rawSymbol: string): ParsedSymbolMeta {
  const sym = (rawSymbol || "").trim().toUpperCase();
  const market = inferMarketFromSymbol(sym);

  if (market === "crypto") {
    const base =
      sym
        .split(/[/\-_:]/)[0]
        .replace(/(USDT|USDC|BUSD|USD|PERP)$/i, "") || sym.slice(0, 4);
    const lower = base.toLowerCase();
    const urls = [
      `https://cdn.jsdelivr.net/gh/spothq/cryptocurrency-icons@master/svg/color/${lower}.svg`,
      `https://assets.coincap.io/assets/icons/${lower}@2x.png`,
    ];
    return {
      market,
      baseCode: base,
      monogram: base.slice(0, 3),
      urls,
      brandColor: SYMBOL_BRAND_COLORS[base] ?? hashColor(base),
    };
  }

  if (market === "a_share") {
    const [code = sym, suffix = ""] = sym.split(".");
    const fmpSuffix = suffix === "SH" || code.startsWith("6") || code.startsWith("5") ? "SS" : "SZ";
    const urls = [`https://images.financialmodelingprep.com/symbol/${code}.${fmpSuffix}.png`];
    return {
      market,
      baseCode: code,
      monogram: code.slice(-2),
      urls,
      brandColor: SYMBOL_BRAND_COLORS[code] ?? hashColor(code),
    };
  }

  if (market === "hk_stock") {
    const rawCode = sym.split(".")[0] || sym;
    // FMP uses 4-digit HK codes (e.g. 00700.HK -> 0700.HK, 09988.HK -> 9988.HK)
    const hk4 = rawCode.length === 5 && rawCode.startsWith("0") ? rawCode.slice(1) : rawCode;
    const urls = [
      `https://images.financialmodelingprep.com/symbol/${hk4}.HK.png`,
      ...(hk4 !== rawCode ? [`https://images.financialmodelingprep.com/symbol/${rawCode}.HK.png`] : []),
    ];
    return {
      market,
      baseCode: rawCode,
      monogram: hk4.slice(0, 2),
      urls,
      brandColor: SYMBOL_BRAND_COLORS[rawCode] ?? hashColor(rawCode),
    };
  }

  // US equity / ETF
  const ticker = sym.split(".")[0].replace(/[^A-Z0-9-]/g, "");
  const urls = ticker ? [`https://images.financialmodelingprep.com/symbol/${ticker}.png`] : [];
  return {
    market: "us_stock",
    baseCode: ticker || sym,
    monogram: (ticker || sym).slice(0, 3),
    urls,
    brandColor: SYMBOL_BRAND_COLORS[ticker] ?? hashColor(ticker || sym),
  };
}

/** Share of the brand colour in the monogram plate — keep in sync with SymbolIcon. */
export const MONOGRAM_PLATE_MIX = 0.22;

/** The lightest surface the plate can land on (--surface-2), so the check stays conservative. */
const PLATE_BASE: [number, number, number] = [24, 26, 31];

function parseHex(hex: string): [number, number, number] | null {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function luminance([r, g, b]: [number, number, number]): number {
  const f = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function contrast(a: [number, number, number], b: [number, number, number]): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

function mix(
  a: [number, number, number],
  b: [number, number, number],
  w: number,
): [number, number, number] {
  return [a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w];
}

function toHex([r, g, b]: [number, number, number]): string {
  const h = (v: number) => Math.round(v).toString(16).padStart(2, "0");
  return `#${h(r)}${h(g)}${h(b)}`;
}

/** Both the plate and the monogram are painted from 8-bit channels, so candidates are measured rounded. */
function round8([r, g, b]: [number, number, number]): [number, number, number] {
  return [Math.round(r), Math.round(g), Math.round(b)];
}

/**
 * The monogram colour, lifted toward white until it clears 4.5:1 on its own tinted plate.
 * Several official brand colours are near-black (XRP #23292F, ADA #0033AD) and rendered the
 * monogram invisible on the dark terminal.
 */
export function readableMonogramColor(brandColor: string): string {
  const rgb = parseHex(brandColor);
  if (!rgb) return brandColor;
  // A candidate that only clears the threshold before rounding can render a hair under it, so
  // the check runs on the 8-bit values the browser will actually paint.
  const plate = round8(mix(PLATE_BASE, rgb, MONOGRAM_PLATE_MIX));
  if (contrast(rgb, plate) >= 4.5) return brandColor;
  for (let w = 0.05; w < 1; w += 0.05) {
    const lifted = round8(mix(rgb, [255, 255, 255], w));
    if (contrast(lifted, plate) >= 4.5) return toHex(lifted);
  }
  return "#ffffff";
}
