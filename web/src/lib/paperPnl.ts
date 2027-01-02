/**
 * A paper position's unrealized PnL is a net figure: the price move minus the entry fee already
 * charged plus funding accrued so far. Only the price leg can be recomputed from entry / mark /
 * size, so the remainder is reported as one combined "fees & funding" amount. The two parts always
 * add up to the server figure — nothing here invents a per-tranche fee split that is not persisted.
 */
export interface PaperPnlSplit {
  pricePnl: number;
  feesAndFunding: number;
}

function finite(value: unknown): number | null {
  if (value == null) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function splitPaperPnl(pos: {
  side: string;
  entryPrice: unknown;
  currentPrice: unknown;
  sizeUsdt: unknown;
  pnlUsdt: unknown;
}): PaperPnlSplit | null {
  const entry = finite(pos.entryPrice);
  const current = finite(pos.currentPrice);
  const size = finite(pos.sizeUsdt);
  const net = finite(pos.pnlUsdt);
  if (entry === null || current === null || size === null || net === null) return null;
  if (entry <= 0 || size <= 0) return null;
  const raw = (current - entry) / entry;
  const signed = pos.side.toLowerCase() === "short" ? -raw : raw;
  const pricePnl = Math.round(signed * size * 100) / 100;
  return { pricePnl, feesAndFunding: Math.round((net - pricePnl) * 100) / 100 };
}

export const PAPER_PNL_SPLIT_HINT =
  "价差盈亏按入场价与最新估值计算；其余为已计入的手续费与资金费合计，两者相加等于未实现盈亏。";
