import assert from "node:assert/strict";
import { isEquitySymbol, isEquityTimeframeSupported } from "@/lib/market";

export const tests: Array<[string, () => void]> = [
  [
    "isEquitySymbol mirrors the backend classifier for crypto venue shapes",
    () => {
      for (const s of [
        "BTC/USDT",
        "BTCUSDT",
        "BTC-USDT-SWAP",
        "ETH-USD-SWAP",
        "BTC-PERP",
        "BTCUSDT_240329",
        "BTCFDUSD",
        "BTCTUSD",
        "BTC-USD",
        "BTC/USDT:USDT",
        "",
      ]) {
        assert.equal(isEquitySymbol(s), false, `expected ${s} to be crypto`);
      }
    },
  ],
  [
    "isEquitySymbol keeps stock tickers as equities",
    () => {
      for (const s of ["600519.SH", "300750.SZ", "00700.HK", "600519", "NVDA", "BRK.B", "SPY"]) {
        assert.equal(isEquitySymbol(s), true, `expected ${s} to be equity`);
      }
    },
  ],
  [
    "isEquityTimeframeSupported only accepts bar sizes the equity upstream publishes",
    () => {
      for (const tf of ["1m", "5m", "15m", "30m", "1h", "1d"]) {
        assert.equal(isEquityTimeframeSupported(tf), true, `expected ${tf} to be supported`);
      }
      for (const tf of ["2h", "4h", "12h", "1w"]) {
        assert.equal(isEquityTimeframeSupported(tf), false, `expected ${tf} to be refused`);
      }
    },
  ],
];
