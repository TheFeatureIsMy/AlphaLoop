import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError } from '../types'
import { NodeShell } from './NodeShell'

export function IndicatorConditionNode({ data, selected }: NodeProps) {
  const errors = (data.validationErrors ?? []) as DSLError[]
  const invalid = errors.some(e => e.severity === 'error')
  const ruleType = data.ruleType as string
  const indicator = data.indicator as string | undefined
  const operator = data.operator as string | undefined
  const value = data.value as number | undefined
  const minValue = data.minValue as number | undefined
  const maxValue = data.maxValue as number | undefined
  const rhsIndicator = data.rhsIndicator as string | undefined
  const crossIndicator = data.crossIndicator as string | undefined
  const direction = data.direction as string | undefined
  const params = (data.params ?? {}) as Record<string, number>

  let conditionText: string
  if (ruleType === 'indicator_cross') {
    conditionText = `${indicator ?? '?'} ${direction ?? 'crosses'} ${crossIndicator ?? '?'}`
  } else if (['between', 'not_between'].includes(operator ?? '')) {
    conditionText = `${minValue ?? '?'} ~ ${maxValue ?? '?'}`
  } else if (ruleType === 'indicator_threshold') {
    conditionText = rhsIndicator != null
      ? `${operator ?? ''} ${rhsIndicator}`.trim()
      : `${operator ?? ''} ${value ?? '?'}`.trim()
  } else {
    // A rule type the canvas cannot edit must not be drawn as a threshold it is not.
    conditionText = operator != null || value != null
      ? `${operator ?? ''} ${value ?? '?'}`.trim()
      : '未在画布中建模'
  }

  const rows = [
    { k: '指标', v: indicator ? indicator.toUpperCase() : '—' },
    { k: '条件', v: conditionText },
  ]
  if (params.period != null) rows.push({ k: '周期', v: String(params.period) })
  if (ruleType !== 'indicator_cross' && ruleType !== 'indicator_threshold') {
    rows.push({ k: '类型', v: ruleType ?? '—' })
  }

  return (
    <NodeShell
      type="indicatorCondition"
      title="指标条件"
      dotColor="var(--pa-node-condition)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'target', position: Position.Left, id: 'signal' },
        { type: 'source', position: Position.Right, id: 'condition' },
      ]}
    />
  )
}
