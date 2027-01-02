import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { fetchWsTicket } from "@/lib/api";
import { apiUrl } from "@/shared/config";

export interface LiveTick {
  price: number;
  /** Unknown when the publisher has no 24h statistics for the symbol — never a measured 0. */
  change_24h_pct: number | null;
  volume: number | null;
  market_id?: string;
  ts: number;
}

/**
 * Frames replayed from the backend ticker cache (60s TTL) or left over from a dropped
 * connection carry their original exchange `ts`, so age — not arrival time — decides
 * whether a tick may still override a REST snapshot.
 */
export const TICK_MAX_AGE_MS = 30_000;

export function isTickFresh(tick: LiveTick | null | undefined, now = Date.now()): boolean {
  if (!tick) return false;
  if (!Number.isFinite(tick.price) || tick.price <= 0) return false;
  if (!Number.isFinite(tick.ts) || tick.ts <= 0) return false;
  return Math.abs(now - tick.ts) <= TICK_MAX_AGE_MS;
}

function mergeTicks(
  prev: Record<string, LiveTick>,
  incoming: Record<string, LiveTick>,
  now: number
): { next: Record<string, LiveTick>; accepted: boolean } {
  const next: Record<string, LiveTick> = {};
  for (const [sym, tick] of Object.entries(prev)) {
    if (isTickFresh(tick, now)) next[sym] = tick;
  }
  let accepted = false;
  for (const [sym, tick] of Object.entries(incoming)) {
    if (!isTickFresh(tick, now)) continue;
    const current = next[sym];
    if (current && tick.ts < current.ts) continue;
    next[sym] = tick;
    accepted = true;
  }
  return { next, accepted };
}

export function useMarketTickStream(enabled = true) {
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  const [lastTickAt, setLastTickAt] = useState<number>(0);
  const [ticksBySymbol, setTicksBySymbol] = useState<Record<string, LiveTick>>({});
  const ticksRef = useRef<Record<string, LiveTick>>({});
  const unmountedRef = useRef(false);

  useEffect(() => {
    unmountedRef.current = false;
    if (!enabled) return;

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempt = 0;

    const connect = async () => {
      try {
        const ticket = await fetchWsTicket();
        if (unmountedRef.current) return;
        const base = new URL(apiUrl("/ws"), window.location.origin);
        base.protocol = base.protocol === "https:" ? "wss:" : "ws:";
        base.searchParams.set("ticket", ticket);

        ws = new WebSocket(base.toString());
        ws.onopen = () => {
          attempt = 0;
          setConnected(true);
          ws?.send(
            JSON.stringify({
              action: "subscribe",
              channels: ["market_ticks", "paper_positions"],
            }),
          );
        };
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(String(ev.data)) as {
              channel?: string;
              data?: { ticks?: Record<string, LiveTick> };
            };
            if (msg.channel === "market_ticks" && msg.data?.ticks) {
              const now = Date.now();
              const { next, accepted } = mergeTicks(ticksRef.current, msg.data.ticks, now);
              ticksRef.current = next;
              setTicksBySymbol(next);
              if (accepted) setLastTickAt(now);
            } else if (msg.channel === "paper_positions") {
              void qc.invalidateQueries({ queryKey: ["signals", "paper-positions"] });
            }
          } catch {
            // ignore malformed frame
          }
        };
        ws.onclose = () => {
          setConnected(false);
          if (!unmountedRef.current) {
            const delay = Math.min(15_000, 1_500 * Math.pow(1.6, attempt++));
            reconnectTimer = window.setTimeout(connect, delay);
          }
        };
        ws.onerror = () => {
          ws?.close();
        };
      } catch {
        setConnected(false);
        if (!unmountedRef.current) {
          const delay = Math.min(15_000, 3_000 * Math.pow(1.5, attempt++));
          reconnectTimer = window.setTimeout(connect, delay);
        }
      }
    };

    void connect();

    return () => {
      unmountedRef.current = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [enabled, qc]);

  return { connected, lastTickAt, ticksBySymbol };
}
