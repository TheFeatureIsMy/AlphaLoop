import { Position, type NodeProps } from '@xyflow/react'
import type { DSLError, AccountRiskData } from '../types'
import { NodeShell } from './NodeShell'

function fmtPct(value: unknown): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
}

export default function AccountRiskNode({ data, selected }: NodeProps) {
  const d = data as AccountRiskData & { validationErrors?: DSLError[] }
  const errors = d.validationErrors ?? []
  const invalid = errors.some(e => e.severity === 'error')

  const rows = [
    { k: '日亏损上限', v: fmtPct(d.maxDailyLoss) },
    { k: '周亏损上限', v: fmtPct(d.maxWeeklyLoss) },
    { k: '最大连亏', v: typeof d.maxConsecutiveLosses === 'number' ? String(d.maxConsecutiveLosses) : '—' },
    { k: '熔断开关', v: typeof d.killSwitchEnabled === 'boolean' ? (d.killSwitchEnabled ? '开启' : '关闭') : '—' },
  ]

  return (
    <NodeShell
      type="accountRisk"
      title="账户风控"
      dotColor="var(--pa-node-account)"
      rows={rows}
      selected={selected}
      invalid={invalid}
      errMessage={invalid ? errors[0]?.code : undefined}
      ports={[
        { type: 'source', position: Position.Right, id: 'accountRisk' },
      ]}
    />
  )
}
