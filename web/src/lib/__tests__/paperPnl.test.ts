import assert from "node:assert/strict";
import { splitPaperPnl } from "@/lib/paperPnl";

export const tests: Array<[string, () => void]> = [
  [
    "splitPaperPnl separates the price leg from the fees-and-funding remainder of a long",
    () => {
      const split = splitPaperPnl({
        side: "long",
        entryPrice: 100,
        currentPrice: 110,
        sizeUsdt: 1000,
        pnlUsdt: 99.5,
      });
      assert.deepEqual(split, { pricePnl: 100, feesAndFunding: -0.5 });
    },
  ],
  [
    "splitPaperPnl mirrors the engine sign rule for shorts",
    () => {
      const split = splitPaperPnl({
        side: "short",
        entryPrice: 100,
        currentPrice: 90,
        sizeUsdt: 1000,
        pnlUsdt: 99.5,
      });
      assert.deepEqual(split, { pricePnl: 100, feesAndFunding: -0.5 });
    },
  ],
  [
    "splitPaperPnl parts always add back up to the server figure",
    () => {
      const rows = [
        { side: "LONG", entryPrice: 0.00001234, currentPrice: 0.00001299, sizeUsdt: 250, pnlUsdt: 13.01 },
        { side: "SHORT", entryPrice: 42150.5, currentPrice: 41980.25, sizeUsdt: 1500, pnlUsdt: 5.31 },
        { side: "long", entryPrice: 3.2, currentPrice: 3.2, sizeUsdt: 800, pnlUsdt: -0.4 },
      ];
      for (const row of rows) {
        const split = splitPaperPnl(row);
        assert.ok(split, `expected a split for ${JSON.stringify(row)}`);
        const sum = Math.round((split!.pricePnl + split!.feesAndFunding) * 100) / 100;
        assert.equal(sum, row.pnlUsdt);
      }
    },
  ],
  [
    "splitPaperPnl returns null instead of fabricating a leg from missing inputs",
    () => {
      const base = { side: "long", entryPrice: 100, currentPrice: 110, sizeUsdt: 1000, pnlUsdt: 99.5 };
      assert.equal(splitPaperPnl({ ...base, currentPrice: null }), null);
      assert.equal(splitPaperPnl({ ...base, pnlUsdt: null }), null);
      assert.equal(splitPaperPnl({ ...base, entryPrice: 0 }), null);
      assert.equal(splitPaperPnl({ ...base, sizeUsdt: 0 }), null);
      assert.equal(splitPaperPnl({ ...base, currentPrice: Number.NaN }), null);
    },
  ],
];
