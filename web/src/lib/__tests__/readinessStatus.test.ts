import assert from "node:assert/strict";
import {
  countPassedReadinessChecks,
  countPassedReadinessSummary,
  formatReadinessCounts,
  isReadinessCheckPassed,
  readableCheckValue,
  readinessBadge,
  readinessLadderLabel,
} from "@/lib/readinessStatus";

export const tests: Array<[string, () => void]> = [
  [
    "isReadinessCheckPassed recognizes healthy/pass/passed/ok/ready",
    () => {
      for (const s of ["healthy", "pass", "passed", "OK", "ready", "PASSED"]) {
        assert.equal(isReadinessCheckPassed(s), true, `expected ${s} to pass`);
      }
      for (const s of ["warning", "failed", "blocked", "not_ready", "", null, undefined]) {
        assert.equal(isReadinessCheckPassed(s), false, `expected ${String(s)} to fail`);
      }
    },
  ],
  [
    "countPassedReadinessChecks computes totals and percentage safely",
    () => {
      const empty = countPassedReadinessChecks(undefined);
      assert.deepEqual(empty, { passed: 0, total: 0, pct: 0, known: false });

      const partial = countPassedReadinessChecks([
        { name: "a", status: "passed" },
        { name: "b", status: "ready" },
        { name: "c", status: "warning" },
        { name: "d", status: "failed" },
      ] as never);
      assert.deepEqual(partial, { passed: 2, total: 4, pct: 50, known: true });
    },
  ],
  [
    "countPassedReadinessSummary never invents a denominator",
    () => {
      assert.deepEqual(countPassedReadinessSummary(undefined), { passed: 0, total: 0, pct: 0, known: false });
      assert.deepEqual(countPassedReadinessSummary({}), { passed: 0, total: 0, pct: 0, known: false });
      assert.deepEqual(countPassedReadinessSummary({ total: 11 }), { passed: 0, total: 0, pct: 0, known: false });
      assert.deepEqual(countPassedReadinessSummary({ passed_count: 5, total: 11 }), {
        passed: 5,
        total: 11,
        pct: 45,
        known: true,
      });
      assert.deepEqual(countPassedReadinessSummary({ checks: [{ status: "healthy" }, { status: "failed" }] }), {
        passed: 1,
        total: 2,
        pct: 50,
        known: true,
      });
    },
  ],
  [
    "formatReadinessCounts marks an unknown gate list",
    () => {
      assert.equal(formatReadinessCounts({ passed: 5, total: 11, pct: 45, known: true }), "5 / 11");
      assert.equal(formatReadinessCounts({ passed: 0, total: 0, pct: 0, known: false }), "— / —");
    },
  ],
  [
    "readableCheckValue drops a UUID and localizes machine tokens",
    () => {
      assert.equal(readableCheckValue("fbcf10d4-a3cf-4c5d-abc7-42200c628f19"), null);
      assert.equal(readableCheckValue(""), null);
      assert.equal(readableCheckValue(null), null);
      assert.equal(readableCheckValue("draft"), "草稿");
      assert.equal(readableCheckValue("unconfigured (optional)"), "未配置（可选）");
      assert.equal(readableCheckValue("configured (2/3 active)"), "已配置（2/3 可用）");
      assert.equal(readableCheckValue("LIVE_SMALL"), "小仓实盘中");
    },
  ],
  [
    "readinessBadge follows the permission the API grants, never the legacy state token",
    () => {
      assert.deepEqual(readinessBadge(null), { label: "未确认", tone: "muted" });
      assert.deepEqual(readinessBadge({ grand_status: "", can_start_live_small: false }), {
        label: "未确认",
        tone: "muted",
      });
      assert.deepEqual(readinessBadge({ grand_status: "brand_new_rung" }), { label: "未确认", tone: "muted" });
      assert.deepEqual(readinessBadge({ grand_status: "not_live", can_start_live_small: false }), {
        label: "未实盘",
        tone: "muted",
      });
      assert.deepEqual(readinessBadge({ grand_status: "needs_config", can_start_live_small: false }), {
        label: "待配置",
        tone: "warn",
      });
      assert.deepEqual(readinessBadge({ grand_status: "paper_passed", can_start_live_small: false }), {
        label: "模拟通过",
        tone: "accent",
      });
      assert.deepEqual(readinessBadge({ grand_status: "ready_for_live", can_start_live_small: true }), {
        label: "可实盘",
        tone: "bull",
      });
      // Ladder reached but a risk lock / unavailable emergency stop still forbids the start.
      assert.deepEqual(readinessBadge({ grand_status: "ready_for_live", can_start_live_small: false }), {
        label: "可实盘 · 暂不可启动",
        tone: "warn",
      });
    },
  ],
  [
    "readinessLadderLabel never leaks a raw enum",
    () => {
      assert.equal(readinessLadderLabel("needs_validation"), "待验证");
      assert.equal(readinessLadderLabel("ready_for_live"), "可实盘");
      assert.equal(readinessLadderLabel(""), "未确认");
      assert.equal(readinessLadderLabel(undefined), "未确认");
      assert.equal(readinessLadderLabel("live_full_ready"), "未确认");
    },
  ],
];
