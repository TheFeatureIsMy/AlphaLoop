/**
 * Deep clone that keeps `undefined` values and non-finite numbers, unlike a
 * JSON round-trip. Strategy payloads are copied verbatim so that loading and
 * saving a graph cannot quietly rewrite the fields the canvas does not model.
 */
export function cloneDsl<T>(value: T): T {
  if (Array.isArray(value)) {
    return value.map(item => cloneDsl(item)) as unknown as T
  }
  if (value !== null && typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      out[k] = cloneDsl(v)
    }
    return out as T
  }
  return value
}
