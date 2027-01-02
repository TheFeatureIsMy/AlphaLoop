import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError, MTFGuardNodeData } from '../types'
import { NodeShell } from './NodeShell'

export default function MTFGuardNode({ data, selected }: NodeProps) {
  const d = data as MTFGuardNodeData & { validationErrors?: DSLError[] }
  const errors = d.validationErrors ?? []
  const invalid = errors.some(e => e.severity === 'error')
  const violationPolicy = d.violationPolicy

  const rows = [
    { k: '周期', v: `${d.fastTimeframe ?? '—'} ↔ ${d.slowTimeframe ?? '—'}` },
    { k: '结构', v: d.structureType ? d.structureType.replace(/_/g, ' ') : '—' },
    { k: '临时违规', v: violationPolicy?.temporaryViolation ?? '—' },
    { k: '确认跌破', v: violationPolicy?.confirmedBreak ?? '—' },
  ]

  return (
    <NodeShell
      type="mtfGuard"
      title={d.name || 'MTF 守卫'}
      dotColor="var(--pa-node-mtf)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'target', position: Position.Left, id: 'guard-in' },
        { type: 'source', position: Position.Right, id: 'guard-out' },
      ]}
    />
  )
}
