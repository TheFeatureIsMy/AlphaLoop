import type { Node, Edge } from '@xyflow/react'
import type {
  RulePackageDSL, RulePackageDSLV3, AnyRulePackageDSL, DSLRule,
  SignalInputData, IndicatorConditionData, FilterData,
  PositionSizingData, RiskPolicyData, ExecutionOutputData,
  StructureDefenseData, AccountRiskData, MTFGuardNodeData, MTFGuardEdgeData,
} from '../types'
import { cloneDsl } from './clone'

let idCounter = 0
function nextId(): string {
  return `node_${++idCounter}`
}

export function resetIdCounter() {
  idCounter = 0
}

const RANGE_OPERATORS = ['between', 'not_between']

/**
 * Convert any DSL version to React Flow graph.
 * Accepts both v2.5 RulePackageDSL and v3.0 RulePackageDSLV3.
 *
 * Every node keeps a verbatim copy of the DSL fragment it was built from
 * (`sourceDsl` / `sourceRule` / `sourceGuard`) so that `graphToDsl` can rebuild
 * the package without dropping the fields the canvas does not model.
 */
export function dslToGraph(dsl: AnyRulePackageDSL): { nodes: Node[]; edges: Edge[] } {
  if (dsl.schema_version === '3.0') {
    return dslV3ToGraph(dsl as RulePackageDSLV3)
  }
  return dslV25ToGraph(dsl as RulePackageDSL)
}

// ─── v2.5 converter ─────────────────────────────────────────────────

function dslV25ToGraph(dsl: RulePackageDSL): { nodes: Node[]; edges: Edge[] } {
  resetIdCounter()
  const nodes: Node[] = []
  const edges: Edge[] = []

  const signalId = nextId()
  nodes.push({
    id: signalId,
    type: 'signalInput',
    position: { x: 0, y: 250 },
    data: { timeframe: dsl.timeframe, symbols: [...dsl.symbols] } satisfies SignalInputData,
  })

  const outputId = nextId()
  nodes.push({
    id: outputId,
    type: 'executionOutput',
    position: { x: 800, y: 200 },
    data: {
      entryLogic: dsl.entry.logic,
      exitLogic: dsl.exit.logic,
      schemaVersion: dsl.schema_version,
      sourceDsl: cloneDsl(dsl),
    } satisfies ExecutionOutputData,
  })

  let yEntry = 50
  for (const rule of dsl.entry.rules) {
    const nodeId = nextId()
    nodes.push({
      id: nodeId,
      type: 'indicatorCondition',
      position: { x: 300, y: yEntry },
      data: ruleToConditionData(rule),
    })
    edges.push(
      { id: `e_${signalId}_${nodeId}`, source: signalId, target: nodeId, sourceHandle: 'signal', targetHandle: 'signal' },
      { id: `e_${nodeId}_${outputId}_entry`, source: nodeId, target: outputId, sourceHandle: 'condition', targetHandle: 'entryConditions' },
    )
    yEntry += 140
  }

  let yExit = yEntry + 40
  for (const rule of dsl.exit.rules) {
    const nodeId = nextId()
    nodes.push({
      id: nodeId,
      type: 'indicatorCondition',
      position: { x: 300, y: yExit },
      data: ruleToConditionData(rule),
    })
    edges.push(
      { id: `e_${signalId}_${nodeId}`, source: signalId, target: nodeId, sourceHandle: 'signal', targetHandle: 'signal' },
      { id: `e_${nodeId}_${outputId}_exit`, source: nodeId, target: outputId, sourceHandle: 'condition', targetHandle: 'exitConditions' },
    )
    yExit += 140
  }

  let yFilter = 50
  for (const rule of dsl.filters ?? []) {
    const nodeId = nextId()
    nodes.push({
      id: nodeId,
      type: 'filter',
      position: { x: 550, y: yFilter },
      data: ruleToFilterData(rule),
    })
    edges.push(
      { id: `e_${signalId}_${nodeId}`, source: signalId, target: nodeId, sourceHandle: 'signal', targetHandle: 'signal' },
      { id: `e_${nodeId}_${outputId}_filter`, source: nodeId, target: outputId, sourceHandle: 'filtered', targetHandle: 'filters' },
    )
    yFilter += 140
  }

  const sizingId = nextId()
  nodes.push({
    id: sizingId,
    type: 'positionSizing',
    position: { x: 550, y: Math.max(yFilter, yExit) + 30 },
    data: {
      type: 'fixed_pct',
      mode: 'position_pct',
      positionPct: dsl.position_sizing.position_pct,
    } satisfies PositionSizingData,
  })
  edges.push({
    id: `e_${sizingId}_${outputId}`,
    source: sizingId, target: outputId,
    sourceHandle: 'sizing', targetHandle: 'sizing',
  })

  const riskId = nextId()
  const riskData: RiskPolicyData = {
    stoploss: dsl.risk.stoploss,
    maxOpenTrades: dsl.risk.max_open_trades,
    schemaVersion: dsl.schema_version,
  }
  if (dsl.risk.trailing_stop != null) riskData.trailingStop = dsl.risk.trailing_stop
  if (dsl.risk.trailing_stop_positive != null) riskData.trailingStopPositive = dsl.risk.trailing_stop_positive
  if (dsl.risk.trailing_stop_positive_offset != null) riskData.trailingStopPositiveOffset = dsl.risk.trailing_stop_positive_offset
  if (dsl.risk.cooldown != null) riskData.cooldown = dsl.risk.cooldown

  nodes.push({
    id: riskId,
    type: 'riskPolicy',
    position: { x: 550, y: Math.max(yFilter, yExit) + 180 },
    data: riskData,
  })
  edges.push({
    id: `e_${riskId}_${outputId}`,
    source: riskId, target: outputId,
    sourceHandle: 'risk', targetHandle: 'risk',
  })

  return { nodes, edges }
}

// ─── v3.0 converter ──────────────────────────────────────────────────

function dslV3ToGraph(dsl: RulePackageDSLV3): { nodes: Node[]; edges: Edge[] } {
  resetIdCounter()
  const nodes: Node[] = []
  const edges: Edge[] = []

  // Signal input from strategy meta
  const signalId = nextId()
  nodes.push({
    id: signalId,
    type: 'signalInput',
    position: { x: 0, y: 250 },
    data: {
      timeframe: dsl.strategy.timeframe,
      symbols: [dsl.strategy.symbol],
    } satisfies SignalInputData,
  })

  // Execution output
  const outputId = nextId()
  nodes.push({
    id: outputId,
    type: 'executionOutput',
    position: { x: 800, y: 200 },
    data: {
      entryLogic: dsl.entry_logic.logic,
      exitLogic: dsl.exit_logic.logic,
      schemaVersion: dsl.schema_version,
      sourceDsl: cloneDsl(dsl),
    } satisfies ExecutionOutputData,
  })

  // Entry conditions
  let yEntry = 50
  for (const rule of dsl.entry_logic.rules) {
    const nodeId = nextId()
    nodes.push({
      id: nodeId,
      type: 'indicatorCondition',
      position: { x: 300, y: yEntry },
      data: ruleToConditionData(rule),
    })
    edges.push(
      { id: `e_${signalId}_${nodeId}`, source: signalId, target: nodeId, sourceHandle: 'signal', targetHandle: 'signal' },
      { id: `e_${nodeId}_${outputId}_entry`, source: nodeId, target: outputId, sourceHandle: 'condition', targetHandle: 'entryConditions' },
    )
    yEntry += 140
  }

  // Exit conditions
  let yExit = yEntry + 40
  for (const rule of dsl.exit_logic.rules) {
    const nodeId = nextId()
    nodes.push({
      id: nodeId,
      type: 'indicatorCondition',
      position: { x: 300, y: yExit },
      data: ruleToConditionData(rule),
    })
    edges.push(
      { id: `e_${signalId}_${nodeId}`, source: signalId, target: nodeId, sourceHandle: 'signal', targetHandle: 'signal' },
      { id: `e_${nodeId}_${outputId}_exit`, source: nodeId, target: outputId, sourceHandle: 'condition', targetHandle: 'exitConditions' },
    )
    yExit += 140
  }

  // Filters
  let yFilter = 50
  for (const rule of dsl.filters ?? []) {
    const nodeId = nextId()
    nodes.push({
      id: nodeId,
      type: 'filter',
      position: { x: 550, y: yFilter },
      data: ruleToFilterData(rule),
    })
    edges.push(
      { id: `e_${signalId}_${nodeId}`, source: signalId, target: nodeId, sourceHandle: 'signal', targetHandle: 'signal' },
      { id: `e_${nodeId}_${outputId}_filter`, source: nodeId, target: outputId, sourceHandle: 'filtered', targetHandle: 'filters' },
    )
    yFilter += 140
  }

  // Position policy — `risk_per_trade` is not a position size, so the node says so.
  const sizingId = nextId()
  nodes.push({
    id: sizingId,
    type: 'positionSizing',
    position: { x: 550, y: Math.max(yFilter, yExit) + 30 },
    data: {
      type: 'fixed_pct',
      mode: 'risk_per_trade',
      positionPct: dsl.position_policy.risk_per_trade,
      maxPositionPct: dsl.position_policy.max_position_pct,
    } satisfies PositionSizingData,
  })
  edges.push({
    id: `e_${sizingId}_${outputId}`,
    source: sizingId, target: outputId,
    sourceHandle: 'sizing', targetHandle: 'sizing',
  })

  // Stop policy — v3 has no `max_open_trades`, so the node must not invent one.
  const riskId = nextId()
  nodes.push({
    id: riskId,
    type: 'riskPolicy',
    position: { x: 550, y: Math.max(yFilter, yExit) + 180 },
    data: {
      stoploss: -dsl.stop_policy.fallback_stop_pct,
      schemaVersion: dsl.schema_version,
      stopMode: dsl.stop_policy.mode,
    } satisfies RiskPolicyData,
  })
  edges.push({
    id: `e_${riskId}_${outputId}`,
    source: riskId, target: outputId,
    sourceHandle: 'risk', targetHandle: 'risk',
  })

  // v3-only nodes continue the sizing/risk column so their edges reach the output
  // without crossing the condition column.
  //
  // Structure defense — only when the stop policy really is structure driven. Any
  // other mode (including one the backend does not accept) is left alone so that
  // saving cannot rewrite `stop_policy.mode`.
  let yExtra = Math.max(yFilter, yExit) + 340
  const priority = dsl.stop_policy.priority ?? []
  const structureDriven = dsl.stop_policy.mode === 'structure_invalidated'
  if (structureDriven && priority.length > 0) {
    const sdId = nextId()
    nodes.push({
      id: sdId,
      type: 'structureDefense',
      position: { x: 550, y: yExtra },
      data: { structures: [...priority] } satisfies StructureDefenseData,
    })
    edges.push({
      id: `e_${sdId}_${outputId}`,
      source: sdId, target: outputId,
      sourceHandle: 'defense', targetHandle: 'filters',
    })
    yExtra += 160
  }

  // Account risk firewall
  const arId = nextId()
  nodes.push({
    id: arId,
    type: 'accountRisk',
    position: { x: 550, y: yExtra },
    data: {
      maxDailyLoss: dsl.account_risk_policy.max_daily_loss,
      maxWeeklyLoss: dsl.account_risk_policy.max_weekly_loss,
      maxConsecutiveLosses: dsl.account_risk_policy.max_consecutive_losses,
      killSwitchEnabled: dsl.account_risk_policy.kill_switch_enabled,
    } satisfies AccountRiskData,
  })
  edges.push({
    id: `e_${arId}_${outputId}`,
    source: arId, target: outputId,
    sourceHandle: 'accountRisk', targetHandle: 'risk',
  })
  yExtra += 160

  // MTF Guards
  const mtfGuards = dsl.mtf_guards ?? []
  for (const guard of mtfGuards) {
    const guardNodeId = nextId()
    const shadowWindow = guard.shadow_window ?? {}
    const violationPolicy = guard.violation_policy ?? {}
    const guardData: MTFGuardNodeData = {
      guardId: guard.guard_id,
      name: guard.name,
      fastTimeframe: guard.fast_timeframe,
      slowTimeframe: guard.slow_timeframe,
      sourceNode: guard.source_node,
      targetNode: guard.target_node,
      structureType: guard.structure_type,
      shadowWindow: {
        mode: shadowWindow.mode as string,
        maxFastCandles: shadowWindow.max_fast_candles as number,
        allowLowTfTouch: shadowWindow.allow_low_tf_touch as boolean,
        allowLowTfUpdateFilledRatio: shadowWindow.allow_low_tf_update_filled_ratio as boolean,
      },
      violationPolicy: {
        temporaryViolation: violationPolicy.temporary_violation as string,
        reclaimPending: violationPolicy.reclaim_pending as string,
        confirmedReclaim: violationPolicy.confirmed_reclaim as string,
        confirmedBreak: violationPolicy.confirmed_break as string,
      },
      sourceGuard: cloneDsl(guard),
    }

    nodes.push({
      id: guardNodeId,
      type: 'mtfGuard',
      position: { x: 550, y: yExtra },
      data: guardData,
    })

    // Create an MTF Guard edge from signalInput to the guard node
    const guardEdgeData: MTFGuardEdgeData = {
      guardState: 'watching',
      guardId: guard.guard_id,
      fastTimeframe: guard.fast_timeframe,
      slowTimeframe: guard.slow_timeframe,
      reasonCodes: [],
    }

    edges.push({
      id: `e_${signalId}_${guardNodeId}_guard`,
      source: signalId,
      target: guardNodeId,
      sourceHandle: 'signal',
      targetHandle: 'guard-in',
      type: 'mtfGuard',
      data: guardEdgeData,
    })

    // Connect guard node to execution output
    edges.push({
      id: `e_${guardNodeId}_${outputId}_guard`,
      source: guardNodeId,
      target: outputId,
      sourceHandle: 'guard-out',
      targetHandle: 'filters',
    })

    yExtra += 180
  }

  return { nodes, edges }
}

// ─── Shared helpers ──────────────────────────────────────────────────

function ruleToConditionData(rule: DSLRule): IndicatorConditionData {
  const data: IndicatorConditionData = {
    ruleType: rule.type,
    sourceRule: cloneDsl(rule),
  }

  if (rule.type === 'indicator_cross') {
    data.indicator = rule.indicator
    if (rule.params != null) data.params = rule.params as Record<string, number>
    data.crossIndicator = rule.cross_indicator
    if (rule.cross_params != null) data.crossParams = rule.cross_params as Record<string, number>
    data.direction = (rule.direction as 'crosses_above' | 'crosses_below') ?? 'crosses_above'
    return data
  }

  if (rule.type === 'indicator_threshold') {
    data.indicator = rule.indicator
    if (rule.params != null) data.params = rule.params as Record<string, number>
    data.operator = rule.operator
    if (RANGE_OPERATORS.includes(rule.operator ?? '')) {
      data.minValue = rule.min_value
      data.maxValue = rule.max_value
    } else {
      data.value = rule.value
    }
    if (rule.rhs_indicator != null) data.rhsIndicator = rule.rhs_indicator
    if (rule.rhs_params != null) data.rhsParams = rule.rhs_params as Record<string, number>
    return data
  }

  // Rule types the canvas cannot edit: show what the node can render and never
  // invent an indicator or operator the strategy does not declare.
  if (rule.indicator != null) data.indicator = rule.indicator
  if (rule.params != null) data.params = rule.params as Record<string, number>
  if (rule.operator != null) data.operator = rule.operator
  if (rule.value != null) data.value = rule.value
  return data
}

function ruleToFilterData(rule: DSLRule): FilterData {
  const data: FilterData = { ruleType: rule.type, sourceRule: cloneDsl(rule) }
  if (rule.indicator != null) data.indicator = rule.indicator
  if (rule.params != null) data.params = rule.params as Record<string, number>
  if (rule.operator != null) data.operator = rule.operator
  if (rule.value != null) data.value = rule.value
  if (rule.min_value != null) data.minValue = rule.min_value
  if (rule.max_value != null) data.maxValue = rule.max_value
  if (rule.max_score != null) data.maxScore = rule.max_score
  if (rule.candles != null) data.candles = rule.candles
  if (rule.max_exposure_pct != null) data.maxExposurePct = rule.max_exposure_pct
  if (rule.min_confidence != null) data.minConfidence = rule.min_confidence
  if (rule.missing_data_policy != null) data.missingDataPolicy = rule.missing_data_policy
  return data
}
