import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError } from '../types'
import { FILTER_TYPES } from '../constants'
import { NodeShell } from './NodeShell'

export function FilterNode({ data, selected }: NodeProps) {
  const errors = (data.validationErrors ?? []) as DSLError[]
  const invalid = errors.some(e => e.severity === 'error')
  const ruleType = data.ruleType as string
  const label = FILTER_TYPES.find(f => f.value === ruleType)?.label ?? ruleType

  const rows: { k: string; v: string }[] = [{ k: '类型', v: label ?? '—' }]
  const operator = (data.operator as string) ?? ''
  if (data.minValue != null || data.maxValue != null) {
    rows.push({ k: '区间', v: `${data.minValue ?? '?'} ~ ${data.maxValue ?? '?'}` })
  } else if (data.value != null) {
    rows.push({ k: '阈值', v: `${operator} ${data.value as number}`.trim() })
  }
  if (data.maxScore != null) rows.push({ k: '最大评分', v: String(data.maxScore as number) })
  if (data.candles != null) rows.push({ k: '冷却K线', v: String(data.candles as number) })
  if (data.maxExposurePct != null) rows.push({ k: '敞口上限', v: `${((data.maxExposurePct as number) * 100).toFixed(1)}%` })
  if (data.minConfidence != null) rows.push({ k: '最低置信度', v: String(data.minConfidence as number) })
  if (data.missingDataPolicy != null) rows.push({ k: '缺失数据', v: data.missingDataPolicy as string })

  return (
    <NodeShell
      type="filter"
      title="过滤器"
      dotColor="var(--pa-node-filter)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'target', position: Position.Left, id: 'signal' },
        { type: 'source', position: Position.Right, id: 'filtered' },
      ]}
    />
  )
}
