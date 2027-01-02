import { useCallback } from 'react'
import type { Node } from '@xyflow/react'
import type { ValidationReport, DSLError } from '../types'

export function mapErrorsToNodes(
  nodes: Node[],
  edges: { source: string; target: string; targetHandle?: string | null }[],
  report: ValidationReport,
): Node[] {
  const nodeErrors = new Map<string, DSLError[]>()

  const outputNode = nodes.find(n => n.type === 'executionOutput')
  const signalNode = nodes.find(n => n.type === 'signalInput')
  const guardNodes = nodes.filter(n => n.type === 'mtfGuard')

  const entryEdges = edges.filter(e => e.target === outputNode?.id && e.targetHandle === 'entryConditions')
  const exitEdges = edges.filter(e => e.target === outputNode?.id && e.targetHandle === 'exitConditions')
  const filterEdges = edges.filter(e => e.target === outputNode?.id && e.targetHandle === 'filters')

  const allErrors = [...report.errors, ...report.warnings]

  for (const err of allErrors) {
    const path = err.path
    let targetId: string | undefined
    const idx = parseInt(path.match(/\[(\d+)\]/)?.[1] ?? '0')

    if (path.startsWith('entry_logic.rules[')) {
      targetId = entryEdges[idx]?.source
    } else if (path.startsWith('exit_logic.rules[')) {
      targetId = exitEdges[idx]?.source
    } else if (path.startsWith('entry.rules[')) {
      targetId = entryEdges[idx]?.source
    } else if (path.startsWith('exit.rules[')) {
      targetId = exitEdges[idx]?.source
    } else if (path.startsWith('filters[')) {
      targetId = filterEdges[idx]?.source
    } else if (path.startsWith('mtf_guards[')) {
      targetId = guardNodes[idx]?.id
    } else if (path.startsWith('account_risk_policy')) {
      targetId = nodes.find(n => n.type === 'accountRisk')?.id
    } else if (path.startsWith('risk') || path.startsWith('stop_policy') || path.startsWith('disconnect_protection')) {
      targetId = nodes.find(n => n.type === 'riskPolicy')?.id
    } else if (path.startsWith('position_sizing') || path.startsWith('position_policy')) {
      targetId = nodes.find(n => n.type === 'positionSizing')?.id
    } else if (path.startsWith('strategy') || path === 'timeframe' || path === 'symbols' || path.startsWith('symbols[')) {
      targetId = signalNode?.id
    } else if (path === 'schema_version') {
      targetId = outputNode?.id
    }

    if (targetId) {
      const list = nodeErrors.get(targetId) ?? []
      list.push(err)
      nodeErrors.set(targetId, list)
    }
  }

  return nodes.map(n => ({
    ...n,
    data: {
      ...n.data,
      validationErrors: nodeErrors.get(n.id) ?? [],
    },
  }))
}

export function useValidationMapping() {
  return useCallback(mapErrorsToNodes, [])
}
