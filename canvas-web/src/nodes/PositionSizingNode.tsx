import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError } from '../types'
import { NodeShell } from './NodeShell'

function fmtPct(value: unknown): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
}

export function PositionSizingNode({ data, selected }: NodeProps) {
  const errors = (data.validationErrors ?? []) as DSLError[]
  const invalid = errors.some(e => e.severity === 'error')
  const mode = data.mode === 'risk_per_trade' ? 'risk_per_trade' : 'position_pct'

  const rows = [
    // A v3 `risk_per_trade` is not a position size; labelling it 仓位 would misstate the policy.
    { k: mode === 'risk_per_trade' ? '单笔风险' : '仓位', v: fmtPct(data.positionPct) },
  ]
  if (data.maxPositionPct != null) {
    rows.push({ k: '单仓上限', v: fmtPct(data.maxPositionPct) })
  }

  return (
    <NodeShell
      type="positionSizing"
      title="仓位管理"
      dotColor="var(--pa-node-sizing)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'target', position: Position.Left, id: 'signal' },
        { type: 'source', position: Position.Right, id: 'sizing' },
      ]}
    />
  )
}
