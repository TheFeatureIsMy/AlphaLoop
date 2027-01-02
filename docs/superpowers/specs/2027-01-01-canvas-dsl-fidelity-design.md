# Canvas DSL fidelity and display honesty (2027-01-01)

Status: Implemented in the working tree (not committed)

Scope: `canvas-web/**` — the strategy DAG editor embedded in the macOS/iOS workbench.

**Frozen and untouched:** `freqtrade/**`, every strategy engine / preset / DSL file, every strategy
description string, `STARTER_TEMPLATES`, `volume_ratio`, and the scoring maths. The canvas never
rewrites a strategy the user defined: it may only add, remove or edit the fields it explicitly
models, and it must carry everything else through byte-for-byte.

`macos-app/**` is **not** edited — host-side findings are handed off in §6.

---

## 1. Defects found

| # | Defect | Consequence |
|---|---|---|
| C1 | `graphToDsl` rebuilt a package from node fields only | Every DSL key the canvas does not model was dropped on save: `universe`, `strategy_version_id`, `dsl_hash`, `leverage`, `rhs_params`, `allowed_stages`, `reason_codes`, all v3 policies … |
| C2 | An unmodelled rule type was rewritten as an `indicator_threshold` | A `signal_confirmation` rule silently became a threshold rule the user never wrote |
| C3 | `dslToGraph` treated `stop_policy.mode: "structure_based"` as structure driven | Saving rewrote the mode to `structure_invalidated`; the backend enum has no `structure_based` |
| C4 | `graphToDsl` emitted `stop_policy.mode: "fixed"` and `emergency_action: "flatten"` for a hand-built v3 package | Backend `Literal` rejection on save |
| C5 | The account-risk node and the risk node both target the `risk` handle | `riskEdge` could pick the account-risk edge and drop `stop_policy` |
| C6 | `requestValidation` / `requestSaveVersion` were never called | The host's validate/save handlers were unreachable — a canvas edit could not be persisted at all |
| C7 | `updateNodeData` replaced node data wholesale and emitted nothing | A host edit destroyed `sourceRule` / `sourceDsl`, and `lastDSL` on the host still held the pre-edit package |
| C8 | A package that failed to load was replaced by a partial graph | The strategy the host asked to edit was silently lost |
| C9 | v3 nodes displayed v2.5-only rows (`最大持仓 —`) and hid `stop_policy.mode` | The node implied fields the strategy does not declare and hid the field it does |
| C10 | Node titles and values were clipped with an ellipsis (`Structu…`, `manipulation_fi…`) | A clipped value reads as a different value than the strategy declares |
| C11 | A freshly loaded v3 graph was not re-fitted | `accountRisk` / `mtfGuard` were off-screen |
| C12 | Mixed languages: English titles and row keys on v3-only nodes, English palette labels, English guard-state labels | Unfinished product surface |

## 2. Passthrough design

`dslToGraph` attaches a deep clone of the fragment each node was built from:

| node | passthrough key |
|---|---|
| `executionOutput` | `sourceDsl` — the whole package |
| `indicatorCondition`, `filter` | `sourceRule` — the rule verbatim |
| `mtfGuard` | `sourceGuard` — the guard verbatim |

`graphToDsl` starts from a clone of `sourceDsl` and overlays **only** the fields the canvas models:

- rule merge is `compact({ ...clone(source), ...graph })`, guarded by `source.type === graph.type`;
  a node whose type no longer matches its source is an explicit edit and is emitted as-is;
- a rule type the canvas cannot edit is carried through verbatim with a warning, and is an error
  only when the node has no source to fall back on;
- a package whose `schemaVersion` no longer matches the loaded `sourceDsl` blocks the save instead
  of being rewritten;
- `stop_policy.mode` is never rewritten by the risk node; only a structure-defense node sets
  `structure_invalidated`, and removing that node warns instead of changing the mode;
- a hand-built v3 package emits backend-valid enums (`fixed_pct`, `market_close`);
- `min_confidence` stays numeric.

Canvas-only display fields (`schemaVersion`, `stopMode` on the risk node; `minStructureScore` on the
structure-defense node) are read by the node components and **never** written back — the byte-for-byte
round-trip tests assert this.

## 3. Bridge fixes

- `updateNodeData` shallow-merges: keys the host does not know about survive, an explicit `undefined`
  clears a field, and the edit is reported back with an immediate `graphChanged` so a later save
  cannot persist the pre-edit package.
- `loadDSL` failure keeps the current graph, shows a dismissible banner, and reports
  `graphChanged` with `dsl: null`.
- `mtfGuardStateUpdate` deliberately emits no `graphChanged` — a runtime guard state is not a
  package change.
- A successful load calls `onLoaded(nodes)`; `App` waits until React Flow has committed and measured
  that exact graph, then calls `fitView({ padding: 0.15, duration: 250 })`.
- The palette footer now owns the validate/save actions (the host has no other way to persist a
  canvas edit), with a status line and the conversion issues that produced it.

## 4. Display honesty

- Node width 188 → 208 px; titles and row values wrap instead of clipping.
- The redundant category chip is gone; the raw type stays on `data-node-type`.
- v3 risk node shows `止损模式` (friendly label, raw enum in the tooltip) and `兜底止损`
  (absolute `fallback_stop_pct`); v2.5 keeps `止损` / `最大持仓` / `追踪止损`.
- `AccountRiskNode` always shows the kill-switch row (`开启` / `关闭` / `—`).
- v3-only node titles, row keys, palette labels and guard-state labels are Chinese; DSL enum values
  stay verbatim.
- v3-only nodes continue the sizing/risk column, so their edges reach the output without crossing
  the condition column.

## 5. Verification

- `npx tsc --noEmit` → 0; `npm test` → **67 passed** (`dslToGraph` 21, `graphToDsl` 27,
  `useCanvasBridge` 13, `NodeShell` 6); `npm run build` → single-file `dist/index.html` 438.96 kB.
- `graphToDsl.test.ts` asserts a rich v2.5 and a rich v3 package round-trip **byte-for-byte**.
- Browser suite (Playwright, canvas dev server): v2.5 and v3 render and round-trip identically,
  validate/save carry the unchanged package, a host edit is reported back with unmodelled keys
  intact, a malformed package keeps the graph and reports `dsl: null`, all nodes are framed after a
  load, no node text is clipped, no console or page errors.

## 6. Host handoff (`macos-app/**` — not edited here)

1. `NodeConfigForms.swift` `RiskPolicyForm` slider range `0.01...0.30` writes a positive `stoploss`
   into a v2.5 node, whose `risk.stoploss` must be `< 0` — the sign flip persists through the v2.5
   path. v3 is safe (`graphToDsl` writes `abs()`).
2. `ExecutionOutputForm` offers `["all", "any", "majority"]` while `entry_logic.logic` / `exit_logic.logic`
   are `AND` / `OR`.
3. `IndicatorConditionForm` clobbers `params` to `{period}`, forces `value`, and has no
   `between` / `not_between`.
4. `FilterForm` always writes `value` + `candles` and supports only 4 rule types; the other filter
   types must not be editable through it.
5. `PositionSizingForm` allows up to `1.0` while a v3 `risk_per_trade` is capped at `0.05`.
6. Node data now carries `sourceDsl` / `sourceRule` / `sourceGuard` and, on the risk node,
   `schemaVersion` / `stopMode`. Forms must keep unknown keys (they already commit
   `var d = initial; d[k] = v; onCommit(d)`) and can use `schemaVersion` to hide v2.5-only fields.
7. `CanvasWebViewModel.onGraphChanged` keeps the previous `lastDSL` when `dsl` is null — that is the
   intended behaviour now: the canvas reports a load failure and preserves the rendered graph.
8. Rebuild `canvas-web` and copy `dist/` into `macos-app/AlphaLoop/Resources/canvas-web/` before the
   next Swift build.
