import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { MONOGRAM_PLATE_MIX, parseSymbolMeta, readableMonogramColor } from "./symbolIconUtils";

/**
 * Multi-Asset Official Symbol Icon (Crypto · US · HK · A-Share)
 *
 * Resolution strategy:
 * 1. Crypto (`BTC/USDT`, `SOL/USDT`, `PEPE/USDT`, ...):
 *    jsDelivr spothq circular vector SVG (`viewBox="0 0 32 32"`, scales cleanly to any size)
 *    -> CoinCap 128x128 circular @2x PNG (covers 1,000+ coins incl. PEPE/SUI/WIF/TAO)
 *    -> Deterministic brand monogram
 * 2. US / HK / A-Share Equities (`NVDA`, `00700.HK`, `600519.SH`, `300750.SZ`):
 *    FinancialModelingPrep official corporate logo PNG (mapped `.SH -> .SS`, 5-digit HK -> 4-digit) -> Monogram
 *    Rendered on a soft matte circular plate so dark corporate marks remain razor-sharp on dark terminals.
 * 3. Module-level cache remembers resolved & failed URLs across route switches for zero flicker.
 */

const resolvedUrlCache = new Map<string, string>();
const failedUrlCache = new Set<string>();
const probeCache = new Map<string, Promise<boolean>>();

/**
 * One network request per candidate URL, no matter how many icons mount at once.
 * A radar list renders the same ticker in several rows and every row used to fire its own
 * copy of the fallback chain, so a symbol with no logo anywhere produced a burst of 404s.
 */
function probeUrl(url: string): Promise<boolean> {
  const inflight = probeCache.get(url);
  if (inflight) return inflight;
  const probe = new Promise<boolean>((resolve) => {
    const img = new Image();
    img.referrerPolicy = "no-referrer";
    img.onload = () => resolve(true);
    img.onerror = () => resolve(false);
    img.src = url;
  });
  probeCache.set(url, probe);
  return probe;
}

export type SymbolIconSize = "xs" | "sm" | "md" | "lg" | number;

export interface SymbolIconProps {
  symbol: string;
  size?: SymbolIconSize;
  className?: string;
}

const SIZE_CLS: Record<"xs" | "sm" | "md" | "lg", { box: string; text: string }> = {
  xs: { box: "size-4", text: "text-[11px] scale-[0.75]" },
  sm: { box: "size-5", text: "text-[11px] scale-[0.82]" },
  md: { box: "size-6", text: "text-[11px] scale-[0.88]" },
  lg: { box: "size-8", text: "text-[11px]" },
};

function resolveSize(size: SymbolIconSize): { box: string; text: string; px?: number } {
  if (typeof size === "number") {
    const text =
      size <= 16
        ? "text-[11px] scale-[0.75]"
        : size <= 20
        ? "text-[11px] scale-[0.82]"
        : size <= 24
        ? "text-[11px] scale-[0.88]"
        : "text-[11px]";
    return { box: "", text, px: size };
  }
  return SIZE_CLS[size];
}

/**
 * Renders the authentic brand logo for any Crypto, US, HK, or A-Share ticker
 * with automatic multi-CDN fallback and deterministic monogram badge.
 */
export function SymbolIcon({ symbol, size = "sm", className }: SymbolIconProps) {
  const meta = useMemo(() => parseSymbolMeta(symbol), [symbol]);
  const cacheKey = `${meta.market}:${meta.baseCode}`;

  const [activeUrl, setActiveUrl] = useState<string | null>(() => {
    const cached = resolvedUrlCache.get(cacheKey);
    return cached && meta.urls.includes(cached) ? cached : null;
  });
  const [loaded, setLoaded] = useState<boolean>(() => resolvedUrlCache.has(cacheKey));

  useEffect(() => {
    const cached = resolvedUrlCache.get(cacheKey);
    if (cached && meta.urls.includes(cached)) {
      setActiveUrl(cached);
      setLoaded(true);
      return;
    }
    let cancelled = false;
    setActiveUrl(null);
    setLoaded(false);
    void (async () => {
      for (const url of meta.urls) {
        if (failedUrlCache.has(url)) continue;
        const ok = await probeUrl(url);
        if (cancelled) return;
        if (ok) {
          resolvedUrlCache.set(cacheKey, url);
          setActiveUrl(url);
          setLoaded(true);
          return;
        }
        failedUrlCache.add(url);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [cacheKey, meta.urls]);

  const isEquity = meta.market !== "crypto";
  const sz = resolveSize(size);
  const monogramColor = useMemo(() => readableMonogramColor(meta.brandColor), [meta.brandColor]);

  return (
    <span
      aria-hidden="true"
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full select-none ring-1 ring-white/12",
        sz.box,
        className
      )}
      style={{
        ...(sz.px != null ? { width: sz.px, height: sz.px } : {}),
        background:
          activeUrl && loaded
            ? isEquity
              ? "rgba(241, 243, 247, 0.94)"
              : "transparent"
            : `color-mix(in srgb, ${meta.brandColor} ${Math.round(MONOGRAM_PLATE_MIX * 100)}%, var(--surface))`,
      }}
    >
      {/* Deterministic monogram shown while loading or when no logo is available */}
      {(!activeUrl || !loaded) && (
        <span
          className={cn("font-mono font-bold leading-none tracking-tighter", sz.text)}
          style={{ color: monogramColor }}
        >
          {meta.monogram}
        </span>
      )}

      {activeUrl && (
        <img
          src={activeUrl}
          alt=""
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => {
            failedUrlCache.add(activeUrl);
            resolvedUrlCache.delete(cacheKey);
            setActiveUrl(null);
            setLoaded(false);
          }}
          className={cn(
            "absolute inset-0 h-full w-full rounded-full transition-opacity duration-150",
            isEquity ? "object-contain p-[1.5px]" : "object-cover",
            loaded ? "opacity-100" : "opacity-0"
          )}
        />
      )}
    </span>
  );
}
