import { describe, it, expect } from 'vitest'
import { graphToDsl } from './graphToDsl'
import { dslToGraph, resetIdCounter } from './dslToGraph'
import type { Node, Edge } from '@xyflow/react'
import type { RulePackageDSL, RulePackageDSLV3, MTFGuardNodeData } from '../types'

function makeDSLV3(overrides?: Partial<RulePackageDSLV3>): RulePackageDSLV3 {
  return {
    schema_version: '3.0',
    strategy: { id: 'strat_1', name: 'Test Strategy', symbol: 'BTC/USDT', timeframe: '1h', mode: 'auto' },
    entry_logic: {
      logic: 'AND',
      rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '<', value: 30 }],
    },
    exit_logic: {
      logic: 'OR',
      rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '>', value: 70 }],
    },
    filters: [],
    stop_policy: { mode: 'fixed_pct', fallback_stop_pct: 0.05 },
    position_policy: { risk_per_trade: 0.02, max_position_pct: 0.1 },
    account_risk_policy: { max_daily_loss: 0.03, max_weekly_loss: 0.08, max_consecutive_losses: 4, kill_switch_enabled: true },
    disconnect_protection: {
      enabled: true,
      max_snapshot_miss_ticks: 3,
      hard_disconnect_timeout_ms: 3000,
      fallback_stop_mode: 'static_percentage',
      fallback_stop_pct: 0.05,
      prefer_last_valid_stop: true,
      emergency_action: 'market_close',
      block_new_entries: true,
      place_exchange_side_stop: true,
    },
    metadata: {},
    ...overrides,
  }
}

function makeSignal(id = 's1'): Node {
  return { id, type: 'signalInput', position: { x: 0, y: 0 }, data: { timeframe: '1h', symbols: ['BTC/USDT'] } }
}

function makeCondition(id: string, indicator = 'rsi', op = '<', value = 30): Node {
  return {
    id, type: 'indicatorCondition', position: { x: 300, y: 0 },
    data: { ruleType: 'indicator_threshold', indicator, params: { period: 14 }, operator: op, value },
  }
}

function makeFilter(id: string): Node {
  return {
    id, type: 'filter', position: { x: 500, y: 0 },
    data: { ruleType: 'volume_filter', indicator: 'volume', operator: '>', value: 1000000 },
  }
}

function makeSizing(id = 'ps1'): Node {
  return { id, type: 'positionSizing', position: { x: 500, y: 200 }, data: { type: 'fixed_pct', positionPct: 0.02 } }
}

function makeRisk(id = 'rk1'): Node {
  return { id, type: 'riskPolicy', position: { x: 500, y: 300 }, data: { stoploss: -0.05, maxOpenTrades: 3 } }
}

function makeOutput(id = 'out1'): Node {
  return { id, type: 'executionOutput', position: { x: 800, y: 0 }, data: { entryLogic: 'AND', exitLogic: 'OR', schemaVersion: '2.5' } }
}

function makeAccountRisk(id = 'ar1'): Node {
  return {
    id, type: 'accountRisk', position: { x: 200, y: 500 },
    data: { maxDailyLoss: 0.03, maxWeeklyLoss: 0.08, maxConsecutiveLosses: 4, killSwitchEnabled: true },
  }
}

function makeMTFGuard(id = 'mg1'): Node {
  const guardData: MTFGuardNodeData = {
    guardId: 'guard_1',
    name: 'OB Guard',
    fastTimeframe: '5m',
    slowTimeframe: '1h',
    sourceNode: 'entry_ob',
    targetNode: 'exec_out',
    structureType: 'order_block',
    shadowWindow: { mode: 'strict', maxFastCandles: 12, allowLowTfTouch: false, allowLowTfUpdateFilledRatio: false },
    violationPolicy: { temporaryViolation: 'hold', reclaimPending: 'reduce', confirmedReclaim: 'resume', confirmedBreak: 'exit' },
  }
  return { id, type: 'mtfGuard', position: { x: 350, y: 500 }, data: guardData }
}

function edge(source: string, target: string, sourceHandle: string, targetHandle: string): Edge {
  return { id: `e_${source}_${target}_${targetHandle}`, source, target, sourceHandle, targetHandle }
}

function fullGraph() {
  const nodes: Node[] = [
    makeSignal(), makeCondition('c1', 'rsi', '<', 30), makeCondition('c2', 'rsi', '>', 70),
    makeSizing(), makeRisk(), makeOutput(),
  ]
  const edges: Edge[] = [
    edge('s1', 'c1', 'signal', 'signal'),
    edge('s1', 'c2', 'signal', 'signal'),
    edge('c1', 'out1', 'condition', 'entryConditions'),
    edge('c2', 'out1', 'condition', 'exitConditions'),
    edge('ps1', 'out1', 'sizing', 'sizing'),
    edge('rk1', 'out1', 'risk', 'risk'),
  ]
  return { nodes, edges }
}

function fullV3Graph() {
  const { nodes, edges } = fullGraph()
  nodes.push(makeAccountRisk())
  nodes.push(makeMTFGuard())
  edges.push(edge('ar1', 'out1', 'accountRisk', 'risk'))
  edges.push(edge('s1', 'mg1', 'signal', 'guard-in'))
  edges.push(edge('mg1', 'out1', 'guard-out', 'filters'))
  return { nodes, edges }
}

const RICH_V25: RulePackageDSL = {
  schema_version: '2.5',
  strategy_version_id: 'ver_42',
  dsl_hash: 'deadbeef',
  timeframe: '4h',
  symbols: ['BTC/USDT', 'ETH/USDT'],
  universe: {
    mode: 'dynamic_screener',
    market_id: 'crypto',
    exchange: 'binance',
    filters: { quote_asset: 'USDT', min_24h_volume: 5000000 },
    rank_by: 'momentum',
    top_k: 20,
    max_open_trades: 4,
  },
  entry: {
    logic: 'AND',
    rules: [
      { type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '<', value: 30 },
      { type: 'indicator_cross', indicator: 'ema', params: { period: 5 }, cross_indicator: 'sma', cross_params: { period: 20 }, direction: 'crosses_above' },
      { type: 'indicator_threshold', indicator: 'close', operator: '>', rhs_indicator: 'ema', rhs_params: { period: 50 } },
      { type: 'signal_confirmation', min_confidence: 0.75, required_direction: 'long' },
    ],
  },
  exit: {
    logic: 'OR',
    rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: 'between', min_value: 60, max_value: 80 }],
  },
  short_entry: {
    logic: 'AND',
    rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '>', value: 70 }],
  },
  short_exit: {
    logic: 'OR',
    rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '<', value: 30 }],
  },
  filters: [
    { type: 'volume_filter', indicator: 'volume', params: {}, operator: '>', value: 1000000 },
    { type: 'manipulation_score_filter', min_score: 0.2, max_score: 0.8, allowed_stages: ['accumulation'], missing_data_policy: 'reject' },
    { type: 'cooldown_filter', candles: 5 },
    { type: 'portfolio_exposure_filter', max_exposure_pct: 0.4 },
    { type: 'signal_confirmation', min_confidence: 0.6 },
  ],
  position_sizing: { type: 'fixed_pct', position_pct: 0.03 },
  risk: {
    stoploss: -0.04,
    max_open_trades: 4,
    trailing_stop: true,
    trailing_stop_positive: 0.02,
    trailing_stop_positive_offset: 0.01,
    cooldown: 3,
    leverage: 5,
  },
  metadata: { name: 'Rich', description: 'round trip', tags: ['a', 'b'], author: 'me' },
}

const RICH_V3: RulePackageDSLV3 = {
  schema_version: '3.0',
  strategy: { id: 'strat_42', name: 'Rich V3', symbol: 'SOL/USDT', timeframe: '15m', mode: 'semi_auto' },
  universe: { mode: 'explicit', market_id: 'crypto', exchange: 'binance', top_k: 5 },
  runtime_mode: { execution_architecture: 'dual_track', fast_track_required: true, slow_track_ai_cache_required: true, max_fast_track_latency_ms: 250 },
  data_requirements: { kline: ['15m', '1h'], orderbook: true, indicators: ['rsi', 'atr'], structure: ['order_block'], ai_cache: ['growth'] },
  entry_logic: {
    logic: 'AND',
    rules: [
      { type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '<', value: 30 },
      { type: 'indicator_cross', indicator: 'ema', params: { period: 5 }, cross_indicator: 'sma', cross_params: { period: 20 }, direction: 'crosses_below' },
    ],
  },
  exit_logic: {
    logic: 'OR',
    rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '>', value: 70 }],
  },
  filters: [{ type: 'cooldown_filter', candles: 3 }],
  stop_policy: {
    mode: 'structure_invalidated',
    priority: ['sweep_low', 'order_block_low'],
    atr_buffer_coef: 0.35,
    fallback_stop_pct: 0.025,
    max_stop_distance_pct: 0.04,
    min_reward_risk: 2,
    stop_liquidity_safety_check: false,
  },
  position_policy: { risk_per_trade: 0.012, max_position_pct: 0.18, size_adjustment_by_ai_risk: false, size_adjustment_by_market_regime: true },
  add_position_policy: {
    allow_dca: true,
    allow_structure_add: false,
    max_add_count: 1,
    require_stop_above_breakeven: true,
    max_total_risk_after_add: 0.02,
    min_reward_risk_after_add: 1.8,
    min_liquidation_distance_pct: 0.1,
  },
  account_risk_policy: { max_daily_loss: 0.02, max_weekly_loss: 0.06, max_consecutive_losses: 3, kill_switch_enabled: false },
  disconnect_protection: {
    enabled: true,
    max_snapshot_miss_ticks: 5,
    hard_disconnect_timeout_ms: 5000,
    fallback_stop_mode: 'last_valid',
    fallback_stop_pct: 0.03,
    prefer_last_valid_stop: false,
    emergency_action: 'limit_close',
    block_new_entries: false,
    place_exchange_side_stop: true,
  },
  execution_policy: { engine: 'ccxt_direct', order_type: 'market', slippage_limit: 0.001, manual_confirm_required: true },
  degradation_policy: {
    ai_cache_soft_expired: 'block_new_entries',
    ai_cache_hard_expired: 'ignore',
    redis_unavailable: 'pause_strategy',
    structure_engine_error: 'block_new_entries',
    freqtrade_heartbeat_lost: 'emergency_close',
  },
  liquidity_execution_safety: {
    enabled: true,
    spread_buffer_coef: 1.2,
    slippage_buffer_coef: 1.1,
    liquidity_void_multiplier: 2,
    max_allowed_spread_pct: 0.004,
    min_depth_score: 0.5,
    action_on_wide_spread: 'reduce_size',
    action_on_thin_depth: 'reject_trade',
  },
  timeframe_integrity_policy: {
    enabled: true,
    invalidate_only_on_same_or_higher_timeframe_close: false,
    low_timeframe_violation_action: 'ignore',
    allow_low_timeframe_to_update_filled_ratio: false,
  },
  mtf_guards: [{
    type: 'mtf_guard',
    guard_id: 'g1',
    name: 'G1',
    fast_timeframe: '15m',
    slow_timeframe: '1h',
    source_node: 'a',
    target_node: 'b',
    structure_type: 'fvg',
    shadow_window: { mode: 'until_slow_candle_close', max_fast_candles: 8, allow_low_tf_touch: true, allow_low_tf_update_filled_ratio: false },
    violation_policy: { temporary_violation: 'block_entry', reclaim_pending: 'require_confirmation', confirmed_reclaim: 'allow', confirmed_break: 'invalidate' },
    reason_codes: { fvg_filled: 'filled' },
  }],
  metadata: { name: 'Rich V3', tags: ['x'] },
}

describe('graphToDsl v2.5', () => {
  it('converts a complete graph to valid DSL', () => {
    const { nodes, edges } = fullGraph()
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    expect(result.dsl).not.toBeNull()
    const dsl = result.dsl as RulePackageDSL
    expect(dsl.schema_version).toBe('2.5')
    expect(dsl.timeframe).toBe('1h')
    expect(dsl.symbols).toEqual(['BTC/USDT'])
    expect(dsl.entry.logic).toBe('AND')
    expect(dsl.entry.rules).toHaveLength(1)
    expect(dsl.exit.logic).toBe('OR')
    expect(dsl.exit.rules).toHaveLength(1)
    expect(dsl.position_sizing.position_pct).toBe(0.02)
    expect(dsl.risk.stoploss).toBe(-0.05)
    expect(dsl.risk.max_open_trades).toBe(3)
  })

  it('errors when no SignalInputNode', () => {
    const nodes = [makeCondition('c1'), makeOutput()]
    const edges: Edge[] = [edge('c1', 'out1', 'condition', 'entryConditions')]
    const result = graphToDsl(nodes, edges)
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('信号输入'))).toBe(true)
  })

  it('errors when no ExecutionOutputNode', () => {
    const nodes = [makeSignal(), makeCondition('c1')]
    const result = graphToDsl(nodes, [])
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('执行输出'))).toBe(true)
  })

  it('errors when no entry conditions connected', () => {
    const nodes = [makeSignal(), makeCondition('c1'), makeOutput()]
    const edges = [edge('c1', 'out1', 'condition', 'exitConditions')]
    const result = graphToDsl(nodes, edges)
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('入场条件'))).toBe(true)
  })

  it('errors when no exit conditions connected', () => {
    const nodes = [makeSignal(), makeCondition('c1'), makeOutput()]
    const edges = [edge('c1', 'out1', 'condition', 'entryConditions')]
    const result = graphToDsl(nodes, edges)
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('出场条件'))).toBe(true)
  })

  it('collects multiple entry rules', () => {
    const nodes = [
      makeSignal(), makeCondition('c1', 'rsi', '<', 30), makeCondition('c2', 'ema', '>', 100),
      makeCondition('c3', 'rsi', '>', 70), makeOutput(),
    ]
    const edges = [
      edge('c1', 'out1', 'condition', 'entryConditions'),
      edge('c2', 'out1', 'condition', 'entryConditions'),
      edge('c3', 'out1', 'condition', 'exitConditions'),
    ]
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    const dsl = result.dsl as RulePackageDSL
    expect(dsl.entry.rules).toHaveLength(2)
  })

  it('collects filters', () => {
    const { nodes, edges } = fullGraph()
    nodes.push(makeFilter('f1'))
    edges.push(edge('s1', 'f1', 'signal', 'signal'))
    edges.push(edge('f1', 'out1', 'filtered', 'filters'))
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    const dsl = result.dsl as RulePackageDSL
    expect(dsl.filters).toHaveLength(1)
    expect(dsl.filters[0].type).toBe('volume_filter')
  })

  it('warns about disconnected nodes', () => {
    const { nodes, edges } = fullGraph()
    nodes.push(makeCondition('orphan', 'macd', '>', 0))
    const result = graphToDsl(nodes, edges)
    expect(result.warnings.some(w => w.nodeId === 'orphan')).toBe(true)
  })

  it('converts indicator_cross rule correctly', () => {
    const nodes = [
      makeSignal(),
      {
        id: 'cross1', type: 'indicatorCondition', position: { x: 300, y: 0 },
        data: {
          ruleType: 'indicator_cross', indicator: 'ema', params: { period: 5 },
          operator: 'crosses_above', crossIndicator: 'sma', crossParams: { period: 20 },
          direction: 'crosses_above',
        },
      } as Node,
      makeCondition('c2', 'rsi', '>', 70),
      makeOutput(),
    ]
    const edges = [
      edge('cross1', 'out1', 'condition', 'entryConditions'),
      edge('c2', 'out1', 'condition', 'exitConditions'),
    ]
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    const dsl = result.dsl as RulePackageDSL
    expect(dsl.entry.rules[0].type).toBe('indicator_cross')
    expect(dsl.entry.rules[0].cross_indicator).toBe('sma')
  })

  it('keeps min_confidence numeric', () => {
    const { nodes, edges } = fullGraph()
    nodes.push({
      id: 'f_sig', type: 'filter', position: { x: 500, y: 0 },
      data: { ruleType: 'signal_confirmation', minConfidence: 0.7 },
    } as Node)
    edges.push(edge('f_sig', 'out1', 'filtered', 'filters'))
    const result = graphToDsl(nodes, edges)
    const dsl = result.dsl as RulePackageDSL
    expect(dsl.filters[0].min_confidence).toBe(0.7)
    expect(typeof dsl.filters[0].min_confidence).toBe('number')
  })

  it('errors on a rule type it cannot build and has no source for', () => {
    const { nodes, edges } = fullGraph()
    nodes.push({
      id: 'c_sig', type: 'indicatorCondition', position: { x: 300, y: 400 },
      data: { ruleType: 'signal_confirmation' },
    } as Node)
    edges.push(edge('c_sig', 'out1', 'condition', 'entryConditions'))
    const result = graphToDsl(nodes, edges)
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('signal_confirmation'))).toBe(true)
  })
})

describe('graphToDsl v3.0', () => {
  it('produces v3.0 DSL when v3-only nodes are present', () => {
    const { nodes, edges } = fullV3Graph()
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    expect(result.dsl).not.toBeNull()
    const dsl = result.dsl as RulePackageDSLV3
    expect(dsl.schema_version).toBe('3.0')
    expect(dsl.strategy.symbol).toBe('BTC/USDT')
    expect(dsl.strategy.timeframe).toBe('1h')
    expect(dsl.entry_logic.rules).toHaveLength(1)
    expect(dsl.exit_logic.rules).toHaveLength(1)
    expect(dsl.account_risk_policy.max_daily_loss).toBe(0.03)
    expect(dsl.account_risk_policy.kill_switch_enabled).toBe(true)
  })

  it('includes MTF guard rules in v3.0 output', () => {
    const { nodes, edges } = fullV3Graph()
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    const dsl = result.dsl as RulePackageDSLV3
    expect(dsl.schema_version).toBe('3.0')
    expect(dsl.mtf_guards).toBeDefined()
    expect(dsl.mtf_guards).toHaveLength(1)
    expect(dsl.mtf_guards![0].guard_id).toBe('guard_1')
    expect(dsl.mtf_guards![0].fast_timeframe).toBe('5m')
    expect(dsl.mtf_guards![0].slow_timeframe).toBe('1h')
    expect(dsl.mtf_guards![0].structure_type).toBe('order_block')
    expect(dsl.mtf_guards![0].violation_policy.confirmed_break).toBe('exit')
    expect(dsl.mtf_guards![0].type).toBe('mtf_guard')
  })

  it('upgrades a hand-built graph to 3.0 when only an accountRisk node is present', () => {
    const { nodes, edges } = fullGraph()
    nodes.push(makeAccountRisk())
    edges.push(edge('ar1', 'out1', 'accountRisk', 'risk'))
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    expect((result.dsl as RulePackageDSLV3).schema_version).toBe('3.0')
  })

  it('emits backend-valid enums for a hand-built v3 package', () => {
    const { nodes, edges } = fullV3Graph()
    const result = graphToDsl(nodes, edges)
    const dsl = result.dsl as RulePackageDSLV3
    expect(dsl.stop_policy.mode).toBe('fixed_pct')
    expect(dsl.disconnect_protection.emergency_action).toBe('market_close')
    expect(dsl.disconnect_protection.fallback_stop_mode).toBe('static_percentage')
    expect(dsl.disconnect_protection.block_new_entries).toBe(true)
    expect(dsl.disconnect_protection.place_exchange_side_stop).toBe(true)
    expect(dsl.position_policy.max_position_pct).toBe(0.1)
  })

  it('includes disconnect_protection in v3.0 output', () => {
    const { nodes, edges } = fullV3Graph()
    const result = graphToDsl(nodes, edges)
    const dsl = result.dsl as RulePackageDSLV3
    expect(dsl.disconnect_protection).toBeDefined()
    expect(dsl.disconnect_protection.enabled).toBe(true)
    expect(dsl.disconnect_protection.emergency_action).toBe('market_close')
  })

  it('round-trips v3.0: dslToGraph then graphToDsl preserves key fields', () => {
    const originalDsl = makeDSLV3({
      mtf_guards: [{
        guard_id: 'guard_rt',
        name: 'Round Trip Guard',
        fast_timeframe: '15m',
        slow_timeframe: '4h',
        source_node: 'entry_ob',
        target_node: 'exec_out',
        structure_type: 'fvg',
        shadow_window: { mode: 'relaxed', max_fast_candles: 8, allow_low_tf_touch: true, allow_low_tf_update_filled_ratio: false },
        violation_policy: { temporary_violation: 'reduce', reclaim_pending: 'hold', confirmed_reclaim: 'resume', confirmed_break: 'flatten' },
      }],
    })

    resetIdCounter()
    const { nodes, edges } = dslToGraph(originalDsl)
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)

    const roundTripped = result.dsl as RulePackageDSLV3
    expect(roundTripped.schema_version).toBe('3.0')
    expect(roundTripped.strategy.timeframe).toBe('1h')
    expect(roundTripped.strategy.symbol).toBe('BTC/USDT')
    expect(roundTripped.entry_logic.rules).toHaveLength(1)
    expect(roundTripped.exit_logic.rules).toHaveLength(1)
    expect(roundTripped.account_risk_policy.max_daily_loss).toBe(0.03)
    expect(roundTripped.mtf_guards).toHaveLength(1)
    expect(roundTripped.mtf_guards![0].guard_id).toBe('guard_rt')
    expect(roundTripped.mtf_guards![0].fast_timeframe).toBe('15m')
    expect(roundTripped.mtf_guards![0].slow_timeframe).toBe('4h')
    expect(roundTripped.mtf_guards![0].structure_type).toBe('fvg')
    expect(roundTripped.mtf_guards![0].shadow_window.mode).toBe('relaxed')
    expect(roundTripped.mtf_guards![0].shadow_window.max_fast_candles).toBe(8)
    expect(roundTripped.mtf_guards![0].violation_policy.confirmed_break).toBe('flatten')
  })
})

describe('graphToDsl round-trip fidelity', () => {
  it('reproduces a rich v2.5 package byte-for-byte', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V25)
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    expect(result.dsl).toEqual(RICH_V25)
  })

  it('reproduces a rich v3.0 package byte-for-byte', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V3)
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    expect(result.dsl).toEqual(RICH_V3)
  })

  it('warns instead of silently rewriting an unmodelled rule type', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V25)
    const result = graphToDsl(nodes, edges)
    expect(result.warnings.some(w => w.message.includes('signal_confirmation'))).toBe(true)
  })

  it('overlays only the edited field', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V3)
    const risk = nodes.find(n => n.type === 'riskPolicy')!
    risk.data = { ...risk.data, stoploss: -0.04 }
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    expect(result.dsl).toEqual({
      ...RICH_V3,
      stop_policy: { ...RICH_V3.stop_policy, fallback_stop_pct: 0.04 },
    })
  })

  it('blocks v3-only nodes on a loaded v2.5 strategy', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V25)
    nodes.push(makeAccountRisk('ar_extra'))
    edges.push(edge('ar_extra', nodes.find(n => n.type === 'executionOutput')!.id, 'accountRisk', 'risk'))
    const result = graphToDsl(nodes, edges)
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('v2.5 策略不支持'))).toBe(true)
  })

  it('blocks a save when the canvas version no longer matches the loaded strategy', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V25)
    const output = nodes.find(n => n.type === 'executionOutput')!
    output.data = { ...output.data, schemaVersion: '3.0' }
    const result = graphToDsl(nodes, edges)
    expect(result.dsl).toBeNull()
    expect(result.errors.some(e => e.message.includes('不一致'))).toBe(true)
  })

  it('clears mtf_guards when every guard node is deleted, and says so', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V3)
    const guardIds = new Set(nodes.filter(n => n.type === 'mtfGuard').map(n => n.id))
    const keptNodes = nodes.filter(n => !guardIds.has(n.id))
    const keptEdges = edges.filter(e => !guardIds.has(e.source) && !guardIds.has(e.target))
    const result = graphToDsl(keptNodes, keptEdges)
    expect(result.errors).toHaveLength(0)
    expect((result.dsl as RulePackageDSLV3).mtf_guards).toEqual([])
    expect(result.warnings.some(w => w.message.includes('mtf_guards'))).toBe(true)
  })

  it('keeps a structure stop policy when its node is removed, and says so', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V3)
    const sdIds = new Set(nodes.filter(n => n.type === 'structureDefense').map(n => n.id))
    const keptNodes = nodes.filter(n => !sdIds.has(n.id))
    const keptEdges = edges.filter(e => !sdIds.has(e.source) && !sdIds.has(e.target))
    const result = graphToDsl(keptNodes, keptEdges)
    expect(result.errors).toHaveLength(0)
    const dsl = result.dsl as RulePackageDSLV3
    expect(dsl.stop_policy.mode).toBe('structure_invalidated')
    expect(dsl.stop_policy.priority).toEqual(RICH_V3.stop_policy.priority)
    expect(result.warnings.some(w => w.message.includes('structure_invalidated'))).toBe(true)
  })

  it('never writes a canvas-only min structure score into the package', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph(RICH_V3)
    const sd = nodes.find(n => n.type === 'structureDefense')!
    sd.data = { ...sd.data, minStructureScore: 70 }
    const result = graphToDsl(nodes, edges)
    const dsl = result.dsl as RulePackageDSLV3
    expect(JSON.stringify(dsl)).not.toContain('minStructureScore')
    expect(result.warnings.some(w => w.message.includes('min score'))).toBe(true)
  })

  it('writes structure priority from a structure defense node', () => {
    resetIdCounter()
    const { nodes, edges } = dslToGraph({ ...RICH_V3, stop_policy: { ...RICH_V3.stop_policy, mode: 'fixed_pct' } })
    nodes.push({
      id: 'sd_new', type: 'structureDefense', position: { x: 150, y: 900 },
      data: { structures: ['fvg_low', 'sweep_low'] },
    } as Node)
    edges.push(edge('sd_new', nodes.find(n => n.type === 'executionOutput')!.id, 'defense', 'filters'))
    const result = graphToDsl(nodes, edges)
    expect(result.errors).toHaveLength(0)
    const dsl = result.dsl as RulePackageDSLV3
    expect(dsl.stop_policy.mode).toBe('structure_invalidated')
    expect(dsl.stop_policy.priority).toEqual(['fvg_low', 'sweep_low'])
  })
})
