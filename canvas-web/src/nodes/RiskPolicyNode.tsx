import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError } from '../types'
import { STOP_MODE_LABELS } from '../constants'
import { NodeShell, type NodeRow } from './NodeShell'

function fmtPct(value: unknown): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
}

export function RiskPolicyNode({ data, selected }: NodeProps) {
  const errors = (data.validationErrors ?? []) as DSLError[]
  const invalid = errors.some(e => e.severity === 'error')
  const isV3 = data.schemaVersion === '3.0'
  const stopMode = data.stopMode as string | undefined

  // A v3 package has no `max_open_trades` and its stop is `stop_policy`, so the
  // node must not show a v2.5 row that the strategy does not declare.
  const rows: NodeRow[] = isV3
    ? [
        { k: '止损模式', v: stopMode ? <span title={stopMode}>{STOP_MODE_LABELS[stopMode] ?? stopMode}</span> : '—' },
        { k: '兜底止损', v: fmtPct(typeof data.stoploss === 'number' ? Math.abs(data.stoploss) : undefined) },
      ]
    : [
        { k: '止损', v: fmtPct(data.stoploss) },
        { k: '最大持仓', v: typeof data.maxOpenTrades === 'number' ? String(data.maxOpenTrades) : '—' },
      ]
  if (!isV3 && data.trailingStop) rows.push({ k: '追踪止损', v: '开启' })

  return (
    <NodeShell
      type="riskPolicy"
      title="风控策略"
      dotColor="var(--pa-node-risk)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'target', position: Position.Left, id: 'signal' },
        { type: 'source', position: Position.Right, id: 'risk' },
      ]}
    />
  )
}
