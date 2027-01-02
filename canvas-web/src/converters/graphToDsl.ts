import type { Node, Edge } from '@xyflow/react'
import type {
  RulePackageDSL, RulePackageDSLV3, AnyRulePackageDSL, DSLRule,
  SignalInputData, IndicatorConditionData, FilterData,
  PositionSizingData, RiskPolicyData, ExecutionOutputData,
  StructureDefenseData, AccountRiskData, MTFGuardNodeData, MTFGuardRuleDSL,
} from '../types'
import { cloneDsl } from './clone'

export interface ConvertError {
  message: string
  nodeId?: string
}

export interface ConvertResult {
  dsl: AnyRulePackageDSL | null
  errors: ConvertError[]
  warnings: ConvertError[]
}

const V3_ONLY_NODE_TYPES = new Set(['mtfGuard', 'accountRisk', 'structureDefense'])
const RANGE_OPERATORS = ['between', 'not_between']

function asData<T>(node: Node): T {
  return node.data as unknown as T
}

/** Drop keys whose value is `undefined` so an absent field never overrides a source field. */
function compact(value: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(value)) {
    if (v !== undefined) out[k] = v
  }
  return out
}

/**
 * Overlay the fields the canvas models onto the rule the node was built from.
 * Keys the canvas does not model (e.g. `rhs_params`, `allowed_stages`) survive
 * untouched; a node whose type no longer matches its source is an explicit edit
 * and is emitted as-is.
 */
function mergeSource(rule: DSLRule, source: DSLRule | undefined): DSLRule {
  const graph = compact(rule as Record<string, unknown>) as DSLRule
  if (!source || source.type !== graph.type) return graph
  return compact({ ...cloneDsl(source), ...graph }) as DSLRule
}

function conditionToRule(node: Node, errors: ConvertError[], warnings: ConvertError[]): DSLRule | null {
  const data = asData<IndicatorConditionData>(node)
  const ruleType = data.ruleType

  if (ruleType === 'indicator_cross') {
    const rule: DSLRule = {
      type: 'indicator_cross',
      indicator: data.indicator,
      cross_indicator: data.crossIndicator,
      direction: data.direction ?? 'crosses_above',
    }
    if (data.params != null) rule.params = data.params
    if (data.crossParams != null) rule.cross_params = data.crossParams
    return mergeSource(rule, data.sourceRule)
  }

  if (ruleType === 'indicator_threshold') {
    const rule: DSLRule = {
      type: 'indicator_threshold',
      indicator: data.indicator,
      operator: data.operator,
    }
    if (data.params != null) rule.params = data.params
    if (RANGE_OPERATORS.includes(data.operator ?? '')) {
      rule.min_value = data.minValue
      rule.max_value = data.maxValue
    } else {
      rule.value = data.value
    }
    if (data.rhsIndicator != null) rule.rhs_indicator = data.rhsIndicator
    if (data.rhsParams != null) rule.rhs_params = data.rhsParams
    return mergeSource(rule, data.sourceRule)
  }

  // A rule type the canvas cannot edit is carried through verbatim; rewriting it
  // would change a strategy the user defined.
  if (data.sourceRule && data.sourceRule.type === ruleType) {
    warnings.push({ message: `规则类型 ${ruleType} 未在画布中建模，已原样保留`, nodeId: node.id })
    return cloneDsl(data.sourceRule)
  }
  errors.push({ message: `未知规则类型 ${ruleType}，无法生成策略`, nodeId: node.id })
  return null
}

function filterToRule(node: Node): DSLRule {
  const data = asData<FilterData>(node)
  const rule: DSLRule = { type: data.ruleType }
  if (data.indicator != null) rule.indicator = data.indicator
  if (data.params != null) rule.params = data.params
  if (data.operator != null) rule.operator = data.operator
  if (data.value != null) rule.value = data.value
  if (data.minValue != null) rule.min_value = data.minValue
  if (data.maxValue != null) rule.max_value = data.maxValue
  if (data.maxScore != null) rule.max_score = data.maxScore
  if (data.candles != null) rule.candles = data.candles
  if (data.maxExposurePct != null) rule.max_exposure_pct = data.maxExposurePct
  if (data.minConfidence != null) rule.min_confidence = data.minConfidence
  if (data.missingDataPolicy != null) rule.missing_data_policy = data.missingDataPolicy
  return mergeSource(rule, data.sourceRule)
}

function guardToRule(node: Node, sourceGuards: MTFGuardRuleDSL[]): MTFGuardRuleDSL {
  const d = asData<MTFGuardNodeData>(node)
  const src = d.sourceGuard ?? sourceGuards.find(g => g.guard_id === d.guardId)
  const sw = d.shadowWindow
  const vp = d.violationPolicy
  const modelled = compact({
    guard_id: d.guardId,
    name: d.name,
    fast_timeframe: d.fastTimeframe,
    slow_timeframe: d.slowTimeframe,
    source_node: d.sourceNode,
    target_node: d.targetNode,
    structure_type: d.structureType,
    shadow_window: compact({
      mode: sw?.mode,
      max_fast_candles: sw?.maxFastCandles,
      allow_low_tf_touch: sw?.allowLowTfTouch,
      allow_low_tf_update_filled_ratio: sw?.allowLowTfUpdateFilledRatio,
    }),
    violation_policy: compact({
      temporary_violation: vp?.temporaryViolation,
      reclaim_pending: vp?.reclaimPending,
      confirmed_reclaim: vp?.confirmedReclaim,
      confirmed_break: vp?.confirmedBreak,
    }),
  }) as unknown as MTFGuardRuleDSL

  if (!src) return { type: 'mtf_guard', ...modelled }
  const base = cloneDsl(src)
  return {
    ...base,
    ...modelled,
    shadow_window: { ...base.shadow_window, ...modelled.shadow_window },
    violation_policy: { ...base.violation_policy, ...modelled.violation_policy },
  }
}

export function graphToDsl(nodes: Node[], edges: Edge[]): ConvertResult {
  const errors: ConvertError[] = []
  const warnings: ConvertError[] = []

  const signalNodes = nodes.filter(n => n.type === 'signalInput')
  const outputNodes = nodes.filter(n => n.type === 'executionOutput')
  const conditionNodes = nodes.filter(n => n.type === 'indicatorCondition')
  const filterNodes = nodes.filter(n => n.type === 'filter')
  const sizingNodes = nodes.filter(n => n.type === 'positionSizing')
  const riskNodes = nodes.filter(n => n.type === 'riskPolicy')
  const accountRiskNodes = nodes.filter(n => n.type === 'accountRisk')
  const structureDefenseNodes = nodes.filter(n => n.type === 'structureDefense')
  const mtfGuardNodes = nodes.filter(n => n.type === 'mtfGuard')

  if (signalNodes.length === 0) errors.push({ message: '需要信号输入节点' })
  if (signalNodes.length > 1) errors.push({ message: '只允许一个信号输入节点', nodeId: signalNodes[1].id })
  if (outputNodes.length === 0) errors.push({ message: '需要执行输出节点' })
  if (outputNodes.length > 1) errors.push({ message: '只允许一个执行输出节点', nodeId: outputNodes[1].id })
  if (accountRiskNodes.length > 1) errors.push({ message: '只允许一个账户风控节点', nodeId: accountRiskNodes[1].id })
  if (structureDefenseNodes.length > 1) errors.push({ message: '只允许一个结构防御节点', nodeId: structureDefenseNodes[1].id })

  if (errors.length > 0) return { dsl: null, errors, warnings }

  const signalNode = signalNodes[0]
  const outputNode = outputNodes[0]
  const signalData = asData<SignalInputData>(signalNode)
  const outputData = asData<ExecutionOutputData>(outputNode)
  const outputId = outputNode.id
  const source = outputData.sourceDsl ? cloneDsl(outputData.sourceDsl) : null

  if (source && outputData.schemaVersion && outputData.schemaVersion !== source.schema_version) {
    errors.push({
      message: `画布版本 (${outputData.schemaVersion}) 与已加载策略版本 (${source.schema_version}) 不一致，已阻止保存以免改写策略`,
      nodeId: outputId,
    })
  }

  const hasV3OnlyNodes = nodes.some(n => V3_ONLY_NODE_TYPES.has(n.type ?? ''))
  const isV3 = source
    ? source.schema_version === '3.0'
    : outputData.schemaVersion === '3.0' || hasV3OnlyNodes
  if (source && !isV3 && hasV3OnlyNodes) {
    errors.push({
      message: 'v2.5 策略不支持 MTF 守卫 / 账户风控 / 结构防御节点；请先升级为 3.0 策略',
      nodeId: outputId,
    })
  }

  if (errors.length > 0) return { dsl: null, errors, warnings }

  const entryRules: DSLRule[] = []
  const exitRules: DSLRule[] = []
  const filters: DSLRule[] = []
  for (const edge of edges) {
    if (edge.target !== outputId) continue
    if (edge.targetHandle === 'entryConditions' || edge.targetHandle === 'exitConditions') {
      const node = conditionNodes.find(n => n.id === edge.source)
      if (!node) continue
      const rule = conditionToRule(node, errors, warnings)
      if (rule) (edge.targetHandle === 'entryConditions' ? entryRules : exitRules).push(rule)
    } else if (edge.targetHandle === 'filters') {
      const node = filterNodes.find(n => n.id === edge.source)
      if (node) filters.push(filterToRule(node))
    }
  }

  if (entryRules.length === 0) errors.push({ message: '至少需要一条入场条件' })
  if (exitRules.length === 0) errors.push({ message: '至少需要一条出场条件' })

  const sizingEdge = edges.find(e => e.target === outputId && e.targetHandle === 'sizing')
  // The account-risk node also targets the `risk` handle, so match on the node type.
  const riskEdge = edges.find(e => e.target === outputId && e.targetHandle === 'risk' && riskNodes.some(n => n.id === e.source))
  const sizingNode = sizingEdge ? sizingNodes.find(n => n.id === sizingEdge.source) : undefined
  const riskNode = riskEdge ? riskNodes.find(n => n.id === riskEdge.source) : undefined
  if (!sizingNode && sizingNodes.length > 0) {
    warnings.push({ message: '仓位管理节点未连接到执行输出', nodeId: sizingNodes[0].id })
  }
  if (!riskNode && riskNodes.length > 0) {
    warnings.push({ message: '风控策略节点未连接到执行输出', nodeId: riskNodes[0].id })
  }

  const sizingData = sizingNode ? asData<PositionSizingData>(sizingNode) : undefined
  const riskData = riskNode ? asData<RiskPolicyData>(riskNode) : undefined
  if (sizingData && typeof sizingData.positionPct !== 'number') {
    errors.push({ message: '仓位管理节点缺少仓位比例', nodeId: sizingNode!.id })
  }
  if (riskData && typeof riskData.stoploss !== 'number') {
    errors.push({ message: '风控策略节点缺少止损比例', nodeId: riskNode!.id })
  }

  // Warn about disconnected nodes
  const connectedIds = new Set<string>()
  connectedIds.add(signalNode.id)
  connectedIds.add(outputId)
  for (const e of edges) { connectedIds.add(e.source); connectedIds.add(e.target) }
  for (const n of nodes) {
    if (!connectedIds.has(n.id)) warnings.push({ message: '节点未连接', nodeId: n.id })
  }

  if (errors.length > 0) return { dsl: null, errors, warnings }

  const symbols = signalData.symbols ?? []

  if (!isV3) {
    const base: RulePackageDSL = source && source.schema_version === '2.5'
      ? cloneDsl(source)
      : {
          schema_version: '2.5',
          timeframe: signalData.timeframe,
          symbols: [],
          entry: { logic: 'AND', rules: [] },
          exit: { logic: 'AND', rules: [] },
          filters: [],
          position_sizing: { type: 'fixed_pct', position_pct: 0.02 },
          risk: { stoploss: -0.05, max_open_trades: 3 },
          metadata: {},
        }

    base.timeframe = signalData.timeframe
    base.symbols = [...symbols]
    base.entry = { logic: outputData.entryLogic, rules: entryRules }
    base.exit = { logic: outputData.exitLogic, rules: exitRules }
    base.filters = filters

    if (sizingData) {
      base.position_sizing = { ...base.position_sizing, type: 'fixed_pct', position_pct: sizingData.positionPct }
    }
    if (riskData) {
      const risk = { ...base.risk, stoploss: riskData.stoploss }
      if (typeof riskData.maxOpenTrades === 'number') risk.max_open_trades = riskData.maxOpenTrades
      if (riskData.trailingStop != null) risk.trailing_stop = riskData.trailingStop
      if (riskData.trailingStopPositive != null) risk.trailing_stop_positive = riskData.trailingStopPositive
      if (riskData.trailingStopPositiveOffset != null) risk.trailing_stop_positive_offset = riskData.trailingStopPositiveOffset
      if (riskData.cooldown != null) risk.cooldown = riskData.cooldown
      base.risk = risk
    }

    return { dsl: base, errors: [], warnings }
  }

  const base: RulePackageDSLV3 = source && source.schema_version === '3.0'
    ? cloneDsl(source)
    : {
        schema_version: '3.0',
        strategy: { id: '', name: '', symbol: symbols[0] ?? 'BTC/USDT', timeframe: signalData.timeframe, mode: 'auto' },
        entry_logic: { logic: 'AND', rules: [] },
        exit_logic: { logic: 'AND', rules: [] },
        filters: [],
        stop_policy: { mode: 'fixed_pct', fallback_stop_pct: 0.02 },
        position_policy: { risk_per_trade: 0.01, max_position_pct: 0.1 },
        account_risk_policy: { max_daily_loss: 0.03, max_weekly_loss: 0.08, max_consecutive_losses: 4, kill_switch_enabled: true },
        disconnect_protection: {
          enabled: true,
          max_snapshot_miss_ticks: 3,
          hard_disconnect_timeout_ms: 3000,
          fallback_stop_mode: 'static_percentage',
          fallback_stop_pct: 0.02,
          prefer_last_valid_stop: true,
          emergency_action: 'market_close',
          block_new_entries: true,
          place_exchange_side_stop: true,
        },
        metadata: {},
      }

  if (!source) {
    warnings.push({ message: '当前画布未绑定已加载的策略，strategy.id / strategy.name 为空', nodeId: outputId })
  }

  const symbol = symbols[0] ?? base.strategy.symbol
  if (symbols.length > 1) {
    warnings.push({
      message: `3.0 策略仅支持单一标的，已保留 ${symbol}；其余 ${symbols.length - 1} 个标的未写入`,
      nodeId: signalNode.id,
    })
  }
  base.strategy = { ...base.strategy, symbol, timeframe: signalData.timeframe }
  base.entry_logic = { logic: outputData.entryLogic, rules: entryRules }
  base.exit_logic = { logic: outputData.exitLogic, rules: exitRules }
  base.filters = filters

  if (sizingData) {
    const policy = { ...base.position_policy, risk_per_trade: sizingData.positionPct }
    if (typeof sizingData.maxPositionPct === 'number') policy.max_position_pct = sizingData.maxPositionPct
    base.position_policy = policy
  }

  if (riskData) {
    base.stop_policy = { ...base.stop_policy, fallback_stop_pct: Math.abs(riskData.stoploss) }
  }

  const structureNode = structureDefenseNodes[0]
  if (structureNode) {
    const sd = asData<StructureDefenseData>(structureNode)
    const structures = sd.structures ?? []
    if (structures.length === 0) {
      errors.push({ message: '结构防御节点未选择任何结构', nodeId: structureNode.id })
    } else {
      base.stop_policy = { ...base.stop_policy, mode: 'structure_invalidated', priority: [...structures] }
    }
    if (sd.minStructureScore != null) {
      warnings.push({ message: '结构防御节点的 min score 在策略 DSL 中没有对应字段，不会写入', nodeId: structureNode.id })
    }
  } else if (source && base.stop_policy.mode === 'structure_invalidated') {
    warnings.push({ message: '结构防御节点已移除，但已加载策略的 stop_policy.mode 仍为 structure_invalidated（未改写）' })
  }

  const accountRiskNode = accountRiskNodes[0]
  if (accountRiskNode) {
    const d = asData<AccountRiskData>(accountRiskNode)
    const policy = { ...base.account_risk_policy }
    if (typeof d.maxDailyLoss === 'number') policy.max_daily_loss = d.maxDailyLoss
    if (typeof d.maxWeeklyLoss === 'number') policy.max_weekly_loss = d.maxWeeklyLoss
    if (typeof d.maxConsecutiveLosses === 'number') policy.max_consecutive_losses = d.maxConsecutiveLosses
    if (typeof d.killSwitchEnabled === 'boolean') policy.kill_switch_enabled = d.killSwitchEnabled
    base.account_risk_policy = policy
  }

  const sourceGuards = source && source.schema_version === '3.0' ? (source.mtf_guards ?? []) : []
  const guards = mtfGuardNodes.map(n => guardToRule(n, sourceGuards))
  if (guards.length > 0) {
    base.mtf_guards = guards
  } else if (sourceGuards.length > 0) {
    base.mtf_guards = []
    warnings.push({ message: '已移除全部 MTF 守卫节点，策略中的 mtf_guards 已清空' })
  }

  if (errors.length > 0) return { dsl: null, errors, warnings }
  return { dsl: base, errors: [], warnings }
}
