import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import type { Node, Edge } from '@xyflow/react'
import type { Dispatch, SetStateAction } from 'react'
import { useCanvasBridge } from './useCanvasBridge'
import type { ConvertResult } from '../converters/graphToDsl'
import type { ReactToSwiftMessage, RulePackageDSL, RulePackageDSLV3, SwiftToReactMessage } from '../types'

const RICH_V25: RulePackageDSL = {
  schema_version: '2.5',
  timeframe: '1h',
  symbols: ['BTC/USDT', 'ETH/USDT'],
  entry: {
    logic: 'AND',
    rules: [
      { type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '>', rhs_indicator: 'ema', rhs_params: { period: 20 } },
      { type: 'signal_confirmation', min_confidence: 0.8, required_direction: 'long' },
    ],
  },
  exit: { logic: 'OR', rules: [{ type: 'indicator_cross', indicator: 'ema', params: { period: 5 }, cross_indicator: 'sma', cross_params: { period: 20 }, direction: 'crosses_below' }] },
  filters: [{ type: 'manipulation_filter', max_score: 0.35, allowed_stages: ['accumulation'] }],
  position_sizing: { type: 'fixed_pct', position_pct: 0.02 },
  risk: { stoploss: -0.05, max_open_trades: 3, leverage: 3 },
  universe: { mode: 'dynamic_screener', market_id: 'crypto', exchange: 'binance', top_k: 25 },
  strategy_version_id: 'ver_9',
  dsl_hash: 'abc123',
  metadata: { name: 'My Strategy', tags: ['trend'] },
}

const RICH_V3: RulePackageDSLV3 = {
  schema_version: '3.0',
  strategy: { id: 'strat_1', name: 'Test Strategy', symbol: 'BTC/USDT', timeframe: '1h', mode: 'auto' },
  entry_logic: { logic: 'AND', rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '<', value: 30 }] },
  exit_logic: { logic: 'OR', rules: [{ type: 'indicator_threshold', indicator: 'rsi', params: { period: 14 }, operator: '>', value: 70 }] },
  filters: [],
  stop_policy: { mode: 'structure_invalidated', priority: ['order_block', 'fvg'], fallback_stop_pct: 0.05, atr_buffer_coef: 0.5 },
  position_policy: { risk_per_trade: 0.02, max_position_pct: 0.1, size_adjustment_by_ai_risk: false },
  account_risk_policy: { max_daily_loss: 0.03, max_weekly_loss: 0.08, max_consecutive_losses: 4, kill_switch_enabled: true },
  disconnect_protection: {
    enabled: true,
    max_snapshot_miss_ticks: 3,
    hard_disconnect_timeout_ms: 3000,
    fallback_stop_mode: 'last_valid',
    fallback_stop_pct: 0.05,
    prefer_last_valid_stop: true,
    emergency_action: 'limit_close',
    block_new_entries: true,
    place_exchange_side_stop: false,
  },
  mtf_guards: [{
    type: 'mtf_guard',
    guard_id: 'guard_1',
    name: 'OB Guard 4h→1h',
    fast_timeframe: '1h',
    slow_timeframe: '4h',
    source_node: 'entry_ob',
    target_node: 'exec_out',
    structure_type: 'order_block',
    shadow_window: { mode: 'strict', max_fast_candles: 12, allow_low_tf_touch: false, allow_low_tf_update_filled_ratio: false },
    violation_policy: { temporary_violation: 'hold', reclaim_pending: 'reduce', confirmed_reclaim: 'resume', confirmed_break: 'exit' },
    reason_codes: { ob_broken: 'order block invalidated' },
  }],
  metadata: { owner: 'desk' },
}

/** Mirrors App: the refs always hold the graph the canvas currently renders. */
function makeHost() {
  const nodesRef: { current: Node[] } = { current: [] }
  const edgesRef: { current: Edge[] } = { current: [] }
  const setNodes: Dispatch<SetStateAction<Node[]>> = (next) => {
    nodesRef.current = typeof next === 'function' ? next(nodesRef.current) : next
  }
  const setEdges: Dispatch<SetStateAction<Edge[]>> = (next) => {
    edgesRef.current = typeof next === 'function' ? next(edgesRef.current) : next
  }
  return { nodesRef, edgesRef, setNodes, setEdges }
}

let sent: ReactToSwiftMessage[] = []
let host: ReturnType<typeof makeHost>
let onLoadError: ReturnType<typeof vi.fn>
let onReadOnlyChange: ReturnType<typeof vi.fn>
let onLoaded: ReturnType<typeof vi.fn>

function receive(msg: SwiftToReactMessage) {
  const w = window as unknown as { bridge: { receive: (m: SwiftToReactMessage) => void } }
  w.bridge.receive(msg)
}

function mount() {
  return renderHook(() => useCanvasBridge({
    setNodes: host.setNodes,
    setEdges: host.setEdges,
    setValidation: vi.fn(),
    nodesRef: host.nodesRef,
    edgesRef: host.edgesRef,
    onReadOnlyChange,
    onLoadError,
    onLoaded,
  }))
}

function lastOfType<T extends ReactToSwiftMessage['type']>(type: T) {
  const matches = sent.filter(m => m.type === type)
  return matches[matches.length - 1] as Extract<ReactToSwiftMessage, { type: T }> | undefined
}

beforeEach(() => {
  sent = []
  host = makeHost()
  onLoadError = vi.fn()
  onReadOnlyChange = vi.fn()
  onLoaded = vi.fn()
  ;(window as unknown as { webkit: unknown }).webkit = {
    messageHandlers: { canvas: { postMessage: (m: ReactToSwiftMessage) => sent.push(m) } },
  }
})

afterEach(() => {
  delete (window as unknown as { webkit?: unknown }).webkit
})

describe('useCanvasBridge', () => {
  it('announces readiness on mount', () => {
    mount()
    expect(sent).toContainEqual({ type: 'canvasReady' })
  })

  it('loads a package into the graph and clears a previous load error', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))

    const output = host.nodesRef.current.find(n => n.type === 'executionOutput')
    expect(output).toBeDefined()
    expect((output!.data as Record<string, unknown>).sourceDsl).toEqual(RICH_V25)
    expect(host.nodesRef.current.filter(n => n.type === 'indicatorCondition')).toHaveLength(3)
    expect(onLoadError).toHaveBeenCalledWith(null)
    expect(onLoaded).toHaveBeenCalledTimes(1)
    expect(onLoaded).toHaveBeenCalledWith(host.nodesRef.current)
  })

  it('keeps the rendered graph and reports the failure when a package cannot be read', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))
    const before = host.nodesRef.current
    onLoaded.mockClear()

    act(() => receive({ type: 'loadDSL', payload: { dsl: { schema_version: '3.0' } as unknown as RulePackageDSLV3 } }))

    expect(host.nodesRef.current).toBe(before)
    expect(onLoadError).toHaveBeenLastCalledWith(expect.stringContaining('策略加载失败'))
    expect(onLoaded).not.toHaveBeenCalled()
    const changed = lastOfType('graphChanged')
    expect(changed?.payload.dsl).toBeNull()
  })

  it('reports a load for a graph the host sends directly', () => {
    mount()
    act(() => receive({ type: 'loadGraph', payload: { nodes: [], edges: [] } }))

    expect(onLoaded).toHaveBeenCalledTimes(1)
  })

  it('merges host edits into node data without dropping passthrough keys', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))
    const condition = host.nodesRef.current.find(n => n.type === 'indicatorCondition')!

    act(() => receive({ type: 'updateNodeData', nodeId: condition.id, data: { operator: '<' } }))
    const merged = host.nodesRef.current.find(n => n.id === condition.id)!.data as Record<string, unknown>
    expect(merged.operator).toBe('<')
    expect(merged.sourceRule).toEqual(RICH_V25.entry.rules[0])
    expect(merged.rhsParams).toEqual({ period: 20 })

    act(() => receive({ type: 'updateNodeData', nodeId: condition.id, data: { rhsIndicator: undefined } }))
    const cleared = host.nodesRef.current.find(n => n.id === condition.id)!.data as Record<string, unknown>
    expect('rhsIndicator' in cleared).toBe(false)
    expect(cleared.rhsParams).toEqual({ period: 20 })
  })

  it('saves the package the graph was loaded from, unchanged', () => {
    const { result } = mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))

    let converted: ConvertResult | undefined
    act(() => { converted = result.current.requestSaveVersion() })

    expect(converted).toMatchObject({ errors: [] })
    expect(lastOfType('requestSaveVersion')?.payload.dsl).toEqual(RICH_V25)
  })

  it('saves a v3 package with its guards and unmodelled policies intact', () => {
    const { result } = mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V3 } }))

    act(() => { result.current.requestSaveVersion() })

    expect(lastOfType('requestSaveVersion')?.payload.dsl).toEqual(RICH_V3)
  })

  it('validates from the current graph after a host edit', () => {
    const { result } = mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))
    const condition = host.nodesRef.current.find(n => n.type === 'indicatorCondition')!
    act(() => receive({ type: 'updateNodeData', nodeId: condition.id, data: { operator: '<', value: 25 } }))

    act(() => { result.current.requestValidation() })

    const dsl = lastOfType('requestValidation')?.payload.dsl as RulePackageDSL
    expect(dsl.entry.rules[0]).toMatchObject({ operator: '<', value: 25, rhs_indicator: 'ema' })
    expect(dsl.entry.rules[1]).toEqual(RICH_V25.entry.rules[1])
    expect(dsl.universe).toEqual(RICH_V25.universe)
  })

  it('updates only the matching guard edge', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V3 } }))
    const guardEdge = host.edgesRef.current.find(e => e.type === 'mtfGuard')!
    const otherEdges = host.edgesRef.current.filter(e => e.id !== guardEdge.id)

    act(() => receive({
      type: 'mtfGuardStateUpdate',
      payload: { guardId: 'guard_1', state: 'confirmed', action: 'allow', reasonCodes: ['ob_broken'] },
    }))

    const updated = host.edgesRef.current.find(e => e.id === guardEdge.id)!
    expect(updated.data).toMatchObject({ guardState: 'confirmed', reasonCodes: ['ob_broken'], guardId: 'guard_1' })
    for (const edge of otherEdges) {
      expect(host.edgesRef.current.find(e => e.id === edge.id)).toEqual(edge)
    }
  })

  it('reports a host edit back so a later save cannot persist the pre-edit package', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))
    const condition = host.nodesRef.current.find(n => n.type === 'indicatorCondition')!
    sent = []

    act(() => receive({ type: 'updateNodeData', nodeId: condition.id, data: { operator: '<', value: 25 } }))

    const dsl = lastOfType('graphChanged')?.payload.dsl as RulePackageDSL
    expect(dsl.entry.rules[0]).toMatchObject({ operator: '<', value: 25 })
    expect(dsl.metadata).toEqual(RICH_V25.metadata)
  })

  it('stays silent when a host edit names a node that is not on the canvas', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V25 } }))
    sent = []

    act(() => receive({ type: 'updateNodeData', nodeId: 'missing', data: { value: 1 } }))

    expect(sent).toHaveLength(0)
  })

  it('does not report a package change for a runtime guard state update', () => {
    mount()
    act(() => receive({ type: 'loadDSL', payload: { dsl: RICH_V3 } }))
    sent = []

    act(() => receive({
      type: 'mtfGuardStateUpdate',
      payload: { guardId: 'guard_1', state: 'invalidated', action: 'block', reasonCodes: ['ob_broken'] },
    }))

    expect(sent).toHaveLength(0)
  })

  it('ignores unknown message types', () => {
    mount()
    sent = []
    expect(() => receive({ type: 'nope' } as unknown as SwiftToReactMessage)).not.toThrow()
    expect(sent).toHaveLength(0)
  })
})
