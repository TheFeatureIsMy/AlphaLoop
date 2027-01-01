import assert from "node:assert/strict";
import {
  getPrimaryBriefSummary,
  parseStrategyBrief,
} from "@/features/strategy-workspace/strategyBrief";

export const tests: Array<[string, () => void]> = [
  [
    "parseStrategyBrief splits structured origin/alpha/role tags cleanly",
    () => {
      const raw = [
        "【由来】从 5511 笔实盘合约提炼的进化版本。",
        "【怎么赚钱】15分钟扫全市场高流动性币，3个子引擎自动分配权重。",
        "【目的与定位】作为高胜率高频复利主力，负责快速滚动本金。",
      ].join("\n");

      const sections = parseStrategyBrief(raw);
      assert.equal(sections.length, 3);
      assert.deepEqual(
        sections.map((s) => s.shortLabel),
        ["由来", "怎么赚", "定位"],
      );
      assert.deepEqual(
        sections.map((s) => s.tone),
        ["origin", "alpha", "role"],
      );
      assert.equal(sections[0]?.body, "从 5511 笔实盘合约提炼的进化版本。");
      assert.equal(
        getPrimaryBriefSummary(sections),
        "15分钟扫全市场高流动性币，3个子引擎自动分配权重。",
      );
    },
  ],
  [
    "parseStrategyBrief falls back to a single section for plain descriptions",
    () => {
      const sections = parseStrategyBrief("简单的均线突破策略\n适合顺势行情");
      assert.equal(sections.length, 1);
      assert.equal(sections[0]?.shortLabel, "简介");
      assert.equal(sections[0]?.body, "简单的均线突破策略 适合顺势行情");
    },
  ],
  [
    "parseStrategyBrief returns empty array for blank input",
    () => {
      assert.deepEqual(parseStrategyBrief(""), []);
      assert.deepEqual(parseStrategyBrief("   \n  "), []);
      assert.deepEqual(parseStrategyBrief(null), []);
    },
  ],
];
