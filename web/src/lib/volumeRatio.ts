/**
 * `volume_ratio` on market-snapshot / scanner rows is NOT a measured volume ratio: the backend
 * derives it from |24h change%| and 24h range% and clamps it (crypto 0.2–8.0, equities 0.4–6.0).
 * Only kline-derived ratios (signal `structured_output`, AI-research metrics) are real
 * measurements. Every surface that renders a snapshot value must carry the estimate marker so a
 * synthetic number is never read as traded volume.
 */
export const VOLUME_RATIO_LABEL = "量比(估)";
export const VOLUME_RATIO_HINT =
  "估算值：由 24h 涨跌幅与振幅推算（加密上限 8.0x、股票上限 6.0x，达到上限显示为 ≥），并非实际成交量与均量之比；策略 L0 筛选沿用该值。";

const CAP_CRYPTO = 8.0;
const CAP_EQUITY = 6.0;

export function volumeRatioCap(marketId?: string | null): number {
  return marketId && marketId.toLowerCase() !== "crypto" ? CAP_EQUITY : CAP_CRYPTO;
}

/** A value sitting on the clamp is "at or above" it, never an exact reading. */
export function formatVolumeRatio(
  value: number | null | undefined,
  digits = 1,
  cap?: number,
): string {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const n = Number(value);
  if (cap != null && n >= cap) return `≥${cap.toFixed(digits)}x`;
  return `${n.toFixed(digits)}x`;
}
