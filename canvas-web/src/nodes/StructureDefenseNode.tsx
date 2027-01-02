import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError, StructureDefenseData } from '../types'
import { NodeShell } from './NodeShell'

export default function StructureDefenseNode({ data, selected }: NodeProps) {
  const d = data as StructureDefenseData & { validationErrors?: DSLError[] }
  const errors = d.validationErrors ?? []
  const invalid = errors.some(e => e.severity === 'error')
  const structures = Array.isArray(d.structures) ? d.structures : []

  const rows = [{ k: '结构', v: structures.length > 0 ? structures.join(', ') : '—' }]
  if (typeof d.minStructureScore === 'number') {
    rows.push({ k: '最低评分', v: String(d.minStructureScore) })
  }

  return (
    <NodeShell
      type="structureDefense"
      title="结构防御"
      dotColor="var(--pa-node-structure)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'target', position: Position.Left, id: 'signal' },
        { type: 'source', position: Position.Right, id: 'defense' },
      ]}
    />
  )
}
