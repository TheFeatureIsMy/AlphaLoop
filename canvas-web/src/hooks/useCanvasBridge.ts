import { useEffect, useCallback } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import type { Node, Edge } from '@xyflow/react'
import { setBridgeHandler, sendToSwift } from '../bridge'
import { graphToDsl } from '../converters/graphToDsl'
import { dslToGraph } from '../converters/dslToGraph'
import type { SwiftToReactMessage, ValidationReport, AnyRulePackageDSL } from '../types'

interface UseBridgeParams {
  setNodes: Dispatch<SetStateAction<Node[]>>
  setEdges: Dispatch<SetStateAction<Edge[]>>
  setValidation: (report: ValidationReport | null) => void
  /** Always-current graph refs owned by the canvas, so validate/save never read a debounced snapshot. */
  nodesRef: { current: Node[] }
  edgesRef: { current: Edge[] }
  onReadOnlyChange?: (readOnly: boolean) => void
  onLoadError?: (message: string | null) => void
  /** Called with the nodes of a package or graph that was successfully loaded. */
  onLoaded?: (nodes: Node[]) => void
}

export function useCanvasBridge({
  setNodes, setEdges, setValidation, nodesRef, edgesRef, onReadOnlyChange, onLoadError, onLoaded,
}: UseBridgeParams) {
  const notifyGraphChanged = useCallback((nodes: Node[], edges: Edge[]) => {
    nodesRef.current = nodes
    edgesRef.current = edges
    const result = graphToDsl(nodes, edges)
    sendToSwift({
      type: 'graphChanged',
      payload: {
        dsl: result.dsl,
        graphState: JSON.stringify({ nodes, edges }),
      },
    })
  }, [nodesRef, edgesRef])

  const handleMessage = useCallback((msg: SwiftToReactMessage) => {
    switch (msg.type) {
      case 'loadDSL': {
        try {
          const { nodes, edges } = dslToGraph(msg.payload.dsl as AnyRulePackageDSL)
          setNodes(nodes)
          setEdges(edges)
          setValidation(null)
          onLoadError?.(null)
          onLoaded?.(nodes)
        } catch (e) {
          // Keep the current graph: replacing it with a partial one would silently
          // drop the strategy the host just asked us to edit.
          const message = e instanceof Error ? e.message : String(e)
          onLoadError?.(`策略加载失败：${message}`)
          sendToSwift({
            type: 'graphChanged',
            payload: {
              dsl: null,
              graphState: JSON.stringify({ nodes: nodesRef.current, edges: edgesRef.current }),
            },
          })
        }
        break
      }
      case 'loadGraph': {
        const nodes = msg.payload.nodes as Node[]
        const edges = msg.payload.edges as Edge[]
        setNodes(nodes)
        setEdges(edges)
        setValidation(null)
        onLoaded?.(nodes)
        break
      }
      case 'validationResult': {
        setValidation(msg.payload)
        break
      }
      case 'setReadOnly': {
        onReadOnlyChange?.(msg.readOnly)
        break
      }
      case 'updateNodeData': {
        // Shallow merge: the host sends the fields it edits, and keys it does not
        // know about (sourceDsl / sourceRule) must survive. An explicit
        // `undefined` clears a field.
        const target = nodesRef.current.find(n => n.id === msg.nodeId)
        if (!target) break
        const merged: Record<string, unknown> = { ...(target.data as Record<string, unknown>) }
        for (const [k, v] of Object.entries(msg.data)) {
          if (v === undefined) delete merged[k]
          else merged[k] = v
        }
        const next = nodesRef.current.map(n => (n.id === msg.nodeId ? { ...n, data: merged } : n))
        setNodes(next)
        // The host keeps `lastDSL` from this event, so an edit it made itself must
        // be reported or a later save would persist the pre-edit package.
        notifyGraphChanged(next, edgesRef.current)
        break
      }
      case 'mtfGuardStateUpdate': {
        const { guardId, state, reasonCodes } = msg.payload
        const updatedEdges = edgesRef.current.map(edge => {
          const edgeData = edge.data as Record<string, unknown> | undefined
          if (edge.type === 'mtfGuard' && edgeData?.guardId === guardId) {
            return {
              ...edge,
              data: {
                ...edgeData,
                guardState: state,
                reasonCodes: reasonCodes ?? [],
              },
            }
          }
          return edge
        })
        setEdges(updatedEdges)
        break
      }
    }
  }, [setNodes, setEdges, setValidation, nodesRef, edgesRef, onReadOnlyChange, onLoadError, onLoaded, notifyGraphChanged])

  useEffect(() => {
    setBridgeHandler(handleMessage)
    sendToSwift({ type: 'canvasReady' })
  }, [handleMessage])

  const requestValidation = useCallback(() => {
    const result = graphToDsl(nodesRef.current, edgesRef.current)
    if (result.dsl) {
      sendToSwift({ type: 'requestValidation', payload: { dsl: result.dsl } })
    }
    return result
  }, [nodesRef, edgesRef])

  const requestSaveVersion = useCallback(() => {
    const result = graphToDsl(nodesRef.current, edgesRef.current)
    if (result.dsl) {
      sendToSwift({ type: 'requestSaveVersion', payload: { dsl: result.dsl } })
    }
    return result
  }, [nodesRef, edgesRef])

  return { notifyGraphChanged, requestValidation, requestSaveVersion }
}
