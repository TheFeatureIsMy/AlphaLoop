import assert from "node:assert/strict";
import {
  MONOGRAM_PLATE_MIX,
  SYMBOL_BRAND_COLORS,
  readableMonogramColor,
} from "@/components/shell/symbolIconUtils";

const PLATE_BASE: [number, number, number] = [24, 26, 31];

function parseHex(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function luminance([r, g, b]: [number, number, number]): number {
  const f = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

/**
 * The plate the component actually paints is tinted from the *brand* colour, while the monogram
 * is the lifted colour, so the ratio has to be measured between those two — not against a plate
 * re-tinted from the lifted colour, which no pixel on screen ever shows.
 */
function ratioOnPlate(brand: string, shown: string): number {
  const rgb = parseHex(shown);
  const tint = parseHex(brand);
  const plate: [number, number, number] = [
    Math.round(PLATE_BASE[0] + (tint[0] - PLATE_BASE[0]) * MONOGRAM_PLATE_MIX),
    Math.round(PLATE_BASE[1] + (tint[1] - PLATE_BASE[1]) * MONOGRAM_PLATE_MIX),
    Math.round(PLATE_BASE[2] + (tint[2] - PLATE_BASE[2]) * MONOGRAM_PLATE_MIX),
  ];
  const la = luminance(rgb);
  const lb = luminance(plate);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

export const tests: Array<[string, () => void]> = [
  [
    "every brand colour renders a monogram that clears 4.5:1 on its own plate",
    () => {
      for (const [ticker, brand] of Object.entries(SYMBOL_BRAND_COLORS)) {
        const shown = readableMonogramColor(brand);
        const ratio = ratioOnPlate(brand, shown);
        assert.ok(ratio >= 4.5, `${ticker} ${brand} -> ${shown} is ${ratio.toFixed(2)}:1`);
      }
    },
  ],
  [
    "a brand colour that already clears the threshold is left untouched",
    () => {
      for (const brand of ["#ffffff", "#F7931A"]) {
        assert.equal(readableMonogramColor(brand), brand);
        // Guards the case above from going vacuous: "untouched" only means anything if the
        // untouched colour really was readable on its plate.
        assert.ok(ratioOnPlate(brand, brand) >= 4.5);
      }
    },
  ],
  [
    "a near-black brand colour is lifted instead of rendering invisibly",
    () => {
      assert.notEqual(readableMonogramColor("#23292F"), "#23292F");
      assert.notEqual(readableMonogramColor("#0033AD"), "#0033AD");
    },
  ],
  [
    "a non-hex value is passed through",
    () => {
      assert.equal(readableMonogramColor("var(--accent)"), "var(--accent)");
      assert.equal(readableMonogramColor(""), "");
    },
  ],
];
