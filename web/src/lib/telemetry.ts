/**
 * Lightweight frontend crash & unhandled-rejection telemetry beacon.
 * Reports runtime exceptions to POST /api/telemetry/client-error (deduplicated & rate-limited).
 */
import { getAuthToken } from "@/lib/api";
import { apiUrl } from "@/shared/config";

let installed = false;
const recentFingerprints = new Map<string, number>();
let windowStart = 0;
let windowCount = 0;

function routeToFeature(path: string): string {
  if (path.startsWith("/research")) return "ai_research";
  if (path.startsWith("/factory") || path.startsWith("/backtest")) return "strategies";
  if (path.startsWith("/trade") || path.startsWith("/execution")) return "execution";
  if (path.startsWith("/journal")) return "journal";
  if (path.startsWith("/radar")) return "radar";
  if (path.startsWith("/settings")) return "settings";
  return "frontend";
}

export function reportClientError(params: {
  error_code?: string;
  error_message: string;
  component_stack?: string;
}): void {
  if (typeof window === "undefined") return;
  const token = getAuthToken();
  if (!token) return; // only report authenticated user sessions

  const now = Date.now();
  if (now - windowStart > 60_000) {
    windowStart = now;
    windowCount = 0;
  }
  if (windowCount >= 10) return;

  const msg = (params.error_message || "").trim().slice(0, 1200);
  if (!msg) return;

  const route = `${window.location.pathname}${window.location.search}`.slice(0, 250);
  const fp = `${params.error_code ?? "JS_ERROR"}::${route}::${msg.slice(0, 120)}`;
  const last = recentFingerprints.get(fp);
  if (last && now - last < 30_000) return;
  recentFingerprints.set(fp, now);
  if (recentFingerprints.size > 100) recentFingerprints.clear();
  windowCount += 1;

  void fetch(apiUrl("/api/telemetry/client-error"), {
    method: "POST",
    keepalive: true,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      error_code: params.error_code || "JS_ERROR",
      error_message: msg,
      client_route: route,
      component_stack: params.component_stack?.slice(0, 1000),
      feature_key: routeToFeature(window.location.pathname),
    }),
  }).catch(() => {
    // never recurse on telemetry failure
  });
}

export function installClientErrorTelemetry(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;

  window.addEventListener("error", (ev) => {
    const msg = ev.error instanceof Error
      ? `${ev.error.name}: ${ev.error.message}`
      : String(ev.message || "Script error");
    const stack = ev.error instanceof Error ? ev.error.stack : `${ev.filename || ""}:${ev.lineno || 0}`;
    reportClientError({
      error_code: "WINDOW_ERROR",
      error_message: msg,
      component_stack: stack,
    });
  });

  window.addEventListener("unhandledrejection", (ev) => {
    const reason = ev.reason;
    const msg = reason instanceof Error
      ? `${reason.name}: ${reason.message}`
      : typeof reason === "string"
      ? reason
      : "Unhandled promise rejection";
    // Skip noisy expected abort errors
    if (/AbortError|cancelled/i.test(msg)) return;
    reportClientError({
      error_code: "UNHANDLED_REJECTION",
      error_message: msg,
      component_stack: reason instanceof Error ? reason.stack : undefined,
    });
  });
}
