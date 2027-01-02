import assert from "node:assert/strict";
import type { ManipulationScore, ScannerHitItem } from "@/lib/types";
import { componentScorePct, formatRiskLevelCn, mergeLiveRows, normalizeEvidenceFeatures } from "@/features/manipulation/radarHelpers";

function hit(over: Partial<ScannerHitItem>): ScannerHitItem {
  return {
    preset_id: "all",
    market_id: "us_stock",
    exchange: "binance",
    symbol: "SPY",
    score: 0,
    price: 0,
    change_24h_pct: 0,
    quote_volume_24h: 0,
    spread_bps: 0,
    volume_ratio: 0,
    tags: [],
    metrics: {},
    ...over,
  } as ScannerHitItem;
}

function score(
  symbol: string,
  manipulationScore: number,
  dataQuality: Record<string, boolean> = {},
): ManipulationScore {
  return {
    id: `${symbol}-1`,
    symbol,
    timeframe: "1h",
    manipulation_score: manipulationScore,
    stop_hunt_score: 0,
    pump_dump_score: 0,
    liquidity_trap_score: 0,
    holder_concentration_score: 0,
    funding_squeeze_score: 0,
    risk_level: "normal",
    reasoning: null,
    data_quality: dataQuality,
    created_at: null,
  };
}

export const tests: Array<[string, () => void]> = [
  [
    "the first row is the highest-scored symbol, never an unscored snapshot row",
    () => {
      const rows = mergeLiveRows(
        [hit({ symbol: "SPY", volume_ratio: 3.2 }), hit({ symbol: "QQQ" })],
        [score("MAGMA/USDT", 82), score("HOME/USDT", 41)]
      );
      assert.equal(rows[0].symbol, "MAGMA/USDT");
      assert.equal(rows[0].score, 82);
      assert.deepEqual(
        rows.map((r) => r.symbol),
        ["MAGMA/USDT", "HOME/USDT", "SPY", "QQQ"]
      );
      assert.equal(rows[2].score, null);
    },
  ],
  [
    "an unknown score sorts below a measured zero",
    () => {
      const rows = mergeLiveRows([hit({ symbol: "SPY" })], [score("TRIA/USDT", 0)]);
      assert.deepEqual(
        rows.map((r) => r.symbol),
        ["TRIA/USDT", "SPY"]
      );
      assert.equal(rows[0].score, 0);
      assert.equal(rows[1].score, null);
    },
  ],
  [
    "a symbol in both lists appears once and keeps its measured score",
    () => {
      const rows = mergeLiveRows(
        [hit({ symbol: "BTC/USDT", market_id: "crypto", change_24h_pct: -4.05, volume_ratio: 1.4 })],
        [score("BTC/USDT", 63)]
      );
      assert.equal(rows.length, 1);
      assert.equal(rows[0].score, 63);
      assert.equal(rows[0].change24h, -4.05);
      assert.equal(rows[0].volumeRatio, 1.4);
      assert.equal(rows[0].scoreObj?.symbol, "BTC/USDT");
    },
  ],
  [
    "an unknown 24h change carries no direction",
    () => {
      const rows = mergeLiveRows(
        [hit({ symbol: "SPY", change_24h_pct: null as unknown as number })],
        []
      );
      assert.equal(rows[0].change24h, null);
      assert.equal(rows[0].direction, "neutral");
    },
  ],
  [
    "a measured 24h change keeps its direction when the hit states none",
    () => {
      assert.equal(mergeLiveRows([hit({ symbol: "SPY", change_24h_pct: 2.5 })], [])[0].direction, "long");
      assert.equal(mergeLiveRows([hit({ symbol: "SPY", change_24h_pct: -2.5 })], [])[0].direction, "short");
      assert.equal(
        mergeLiveRows([hit({ symbol: "SPY", direction: "short", change_24h_pct: 2.5 })], [])[0].direction,
        "short"
      );
    },
  ],
  [
    "a scan nobody could measure has no score, so it never poses as a calm zero",
    () => {
      const rows = mergeLiveRows(
        [hit({ symbol: "SPY" })],
        [
          score("TRIA/USDT", 0, { component_flags: true, assessed: true, layer_a: true }),
          score("NOBODY/USDT", 0, { component_flags: true, assessed: false }),
        ]
      );
      assert.equal(rows[0].symbol, "TRIA/USDT");
      assert.equal(rows[0].score, 0);
      assert.equal(rows.find((r) => r.symbol === "NOBODY/USDT")?.score, null);
      assert.equal(rows.find((r) => r.symbol === "SPY")?.score, null);
    },
  ],
  [
    "a row persisted before the component flags existed keeps its delivered reading",
    () => {
      const rows = mergeLiveRows([], [score("OLD/USDT", 63, { layer_a: true, layer_c: true })]);
      assert.equal(rows[0].score, 63);
    },
  ],
  [
    "an unmeasured component is null, a measured zero stays zero, legacy rows keep their old gate",
    () => {
      const dq = { component_flags: true, stop_hunt: false, holder_concentration: true, assessed: true };
      assert.equal(componentScorePct(0, dq, "stop_hunt"), null);
      assert.equal(componentScorePct(0, dq, "holder_concentration", "layer_c"), 0);
      assert.equal(componentScorePct(72, dq, "assessed"), 72);
      assert.equal(componentScorePct(0, { component_flags: true, assessed: false }, "assessed"), null);
      // Rows written before the flags existed: price components were ungated, layer-fed ones were not.
      assert.equal(componentScorePct(0, {}, "stop_hunt"), 0);
      assert.equal(componentScorePct(0, { layer_c: false }, "holder_concentration", "layer_c"), null);
      assert.equal(componentScorePct(40, undefined, "assessed"), 40);
      assert.equal(componentScorePct(null, dq, "stop_hunt"), null);
    },
  ],
  [
    "a scan with no measurable layer reads as unassessed, not as a calm market",
    () => {
      assert.equal(formatRiskLevelCn("unassessed"), "未评估");
      assert.equal(formatRiskLevelCn("normal"), "平稳");
    },
  ],
  [
    "evidence features render measured payloads, legacy shapes, and drop unusable ones",
    () => {
      assert.deepEqual(
        normalizeEvidenceFeatures({
          spoof_score: { value: 40 },
          depth_imbalance_score: { value: 20, display: "20.0 / 100" },
          liquidity_void_score: { percentile: 0.4 },
          spread_volatility: { value: null },
        }),
        [
          { name: "撤单诱捕", value: "40.00" },
          { name: "盘口失衡", value: "20.0 / 100" },
        ]
      );
      // Rows persisted before the payload shape existed carry flat numbers; they still render.
      assert.deepEqual(normalizeEvidenceFeatures({ wick_ratio_up: 12.5, unknown_key: 3 }), [
        { name: "上影线占比", value: "12.50" },
        { name: "unknown_key", value: "3.00" },
      ]);
      assert.deepEqual(normalizeEvidenceFeatures([{ name: "funding_rate_zscore", value: 61 }]), [
        { name: "资金费率异常", value: "61.00" },
      ]);
      assert.deepEqual(normalizeEvidenceFeatures(undefined), []);
      assert.deepEqual(normalizeEvidenceFeatures({}), []);
    },
  ],
];
