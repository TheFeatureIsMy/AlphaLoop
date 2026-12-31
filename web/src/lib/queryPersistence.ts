import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { getAuthToken } from "@/lib/api";

const STORAGE_PREFIX = "alphaloop-qcache-v1:";
const MAX_AGE_MS = 15 * 60 * 1000; // 15 minutes
const MAX_BYTES = 320_000; // keep localStorage fast & bounded

const PERSISTABLE_ROOTS = new Set([
  "brokers",
  "journal",
  "execution",
  "signals",
  "copilot",
  "overview",
  "risk",
  "strategies",
]);

interface CachedEntry {
  key: QueryKey;
  data: unknown;
  dataUpdatedAt: number;
}

interface CacheEnvelope {
  savedAt: number;
  entries: CachedEntry[];
}

function deriveScopeKey(): string | null {
  const token = getAuthToken();
  if (!token) return null;
  try {
    const parts = token.split(".");
    if (parts.length >= 2) {
      const b64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      const json = JSON.parse(atob(b64)) as { sub?: string; tid?: string | number };
      if (json.sub) return `${json.sub}:${json.tid ?? "0"}`;
    }
  } catch {
    // fallback to simple tail hash
  }
  return token.slice(-16);
}

function isPersistable(key: QueryKey): boolean {
  if (!Array.isArray(key) || key.length === 0) return false;
  return typeof key[0] === "string" && PERSISTABLE_ROOTS.has(key[0]);
}

/** Clear all persisted query snapshots (called on logout / 401 to prevent any cross-tenant bleed). */
export function clearPersistedQueryCache(): void {
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < window.localStorage.length; i++) {
      const k = window.localStorage.key(i);
      if (k && k.startsWith(STORAGE_PREFIX)) toRemove.push(k);
    }
    for (const k of toRemove) window.localStorage.removeItem(k);
  } catch {
    // ignore storage quota / private mode errors
  }
}

/** Hydrate TanStack Query from the authenticated user's last real snapshot for instant SWR startup. */
export function hydratePersistedQueryCache(qc: QueryClient): void {
  const scope = deriveScopeKey();
  if (!scope) return;
  try {
    const raw = window.localStorage.getItem(STORAGE_PREFIX + scope);
    if (!raw) return;
    const env = JSON.parse(raw) as CacheEnvelope;
    if (!env || !Array.isArray(env.entries) || Date.now() - env.savedAt > MAX_AGE_MS) {
      window.localStorage.removeItem(STORAGE_PREFIX + scope);
      return;
    }
    for (const entry of env.entries) {
      if (!isPersistable(entry.key) || entry.data === undefined) continue;
      if (Date.now() - entry.dataUpdatedAt > MAX_AGE_MS) continue;
      qc.setQueryData(entry.key, entry.data, { updatedAt: entry.dataUpdatedAt });
    }
  } catch {
    // ignore corrupted cache
  }
}

/** Subscribe to TanStack Query cache updates and persist core cockpit queries with 800ms debounce. */
export function installQueryCachePersistence(qc: QueryClient): () => void {
  let timer: number | null = null;

  const flush = () => {
    timer = null;
    const scope = deriveScopeKey();
    if (!scope) return;
    try {
      const now = Date.now();
      const entries: CachedEntry[] = [];
      for (const q of qc.getQueryCache().getAll()) {
        if (q.state.status !== "success" || q.state.data === undefined) continue;
        if (!isPersistable(q.queryKey)) continue;
        if (now - q.state.dataUpdatedAt > MAX_AGE_MS) continue;
        entries.push({
          key: q.queryKey,
          data: q.state.data,
          dataUpdatedAt: q.state.dataUpdatedAt,
        });
      }
      if (entries.length === 0) return;
      const serialized = JSON.stringify({ savedAt: now, entries } satisfies CacheEnvelope);
      if (serialized.length <= MAX_BYTES) {
        window.localStorage.setItem(STORAGE_PREFIX + scope, serialized);
      }
    } catch {
      // ignore quota errors
    }
  };

  const unsubscribe = qc.getQueryCache().subscribe((event) => {
    if (event.type !== "updated" || event.action.type !== "success") return;
    if (!isPersistable(event.query.queryKey)) return;
    if (timer !== null) return;
    timer = window.setTimeout(flush, 800);
  });

  return () => {
    if (timer !== null) window.clearTimeout(timer);
    unsubscribe();
  };
}
