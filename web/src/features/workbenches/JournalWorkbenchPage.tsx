import { Navigate, useSearchParams } from "react-router-dom";

/**
 * Legacy `/journal` route redirector:
 * Post-trade review, correlation matrix, and price alerts are now unified inside Trade Center (`/trade`),
 * while Signal Center stays at `/research?tab=signals`.
 */
export default function JournalWorkbenchPage() {
  const [searchParams] = useSearchParams();
  const tab = searchParams.get("tab");
  const symbol = searchParams.get("symbol");
  const symSuffix = symbol ? `&symbol=${encodeURIComponent(symbol)}` : "";

  if (tab === "alerts") {
    return <Navigate to={`/trade?tab=risk&sub=alerts${symSuffix}`} replace />;
  }
  if (tab === "signals") {
    return <Navigate to={`/research?tab=signals${symSuffix}`} replace />;
  }
  if (tab === "failures") {
    return <Navigate to={`/trade?tab=review&sub=failures${symSuffix}`} replace />;
  }
  return <Navigate to={`/trade?tab=review${symSuffix}`} replace />;
}
