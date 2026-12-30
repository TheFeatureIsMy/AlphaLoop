import { lazy, Suspense, useEffect, useState, type ComponentType } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "motion/react";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { ErrorBoundary } from "@/components/shell/ErrorBoundary";
import { GlobalStatusBar } from "@/components/shell/GlobalStatusBar";
import { LiteTopNav } from "@/components/shell/LiteTopNav";
import { ReleaseUpdateBanner } from "@/components/shell/ReleaseUpdateBanner";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltTickerTape } from "@/components/shell/VoltTickerTape";
import { FloatingMascotCopilot } from "@/features/cockpit/FloatingMascotCopilot";
import { ActiveContextProvider } from "@/lib/activeContext";
import { AppModeProvider, useAppMode } from "@/lib/appMode";
import { getAuthToken } from "@/lib/api";
import { MarketScopeProvider } from "@/lib/market";
import { ALL_ROUTES, navGroupsForMode } from "@/lib/nav";
import { ThesisProvider } from "@/lib/thesisStore";
import { ToastProvider } from "@/lib/toast";
import { ZenProvider } from "@/lib/zen";
import { useTheme } from "@/theme/ThemeProvider";

const CommandPalette = lazy(() =>
  import("@/components/shell/CommandPalette").then((m) => ({ default: m.CommandPalette }))
);
const LiveIgnitionDrawer = lazy(() =>
  import("@/components/shell/LiveIgnitionDrawer").then((m) => ({ default: m.LiveIgnitionDrawer }))
);
const LandingPage = lazy(() =>
  import("@/pages/Landing/LandingPage").then((m) => ({ default: m.LandingPage }))
);
const LoginPage = lazy(() =>
  import("@/features/auth/LoginPage").then((m) => ({ default: m.LoginPage }))
);
const InviteAcceptPage = lazy(() =>
  import("@/features/auth/InviteAcceptPage").then((m) => ({ default: m.InviteAcceptPage }))
);

const DesignPreviews = import.meta.env.DEV
  ? lazy(() => import("@/pages/Previews/DesignPreviews"))
  : null;

const AILiteCockpitPage = lazy(() => import("@/features/cockpit/AILiteCockpitPage"));
const CombatTerminalPage = lazy(() => import("@/features/workbenches/CombatTerminalPage"));
const QuantFactoryPage = lazy(() => import("@/features/workbenches/QuantFactoryPage"));
const TradeRiskPage = lazy(() => import("@/features/workbenches/TradeRiskPage"));
const ResearchStatsPage = lazy(() => import("@/features/workbenches/ResearchStatsPage"));
const JournalWorkbenchPage = lazy(() => import("@/features/workbenches/JournalWorkbenchPage"));
const SettingsHubPage = lazy(() => import("@/features/workbenches/SettingsHubPage"));
const AIEnginePage = lazy(() => import("@/features/workbenches/AIEnginePage"));
const KnowledgeVaultPage = lazy(() => import("@/features/knowledge/KnowledgeVaultPage"));
const ManipulationRadarPage = lazy(() => import("@/features/manipulation/ManipulationRadarPage"));

function PageLoader() {
  return (
    <div className="flex flex-1 items-center justify-center py-24">
      <div className="flex items-center gap-2.5 rounded-[10px] border border-border bg-card px-4 py-2 font-mono text-[12px] font-semibold tracking-wider text-text-2 shadow-card">
        <span className="volt-led" />
        <span>正在加载工作台…</span>
      </div>
    </div>
  );
}

const LEGACY_REDIRECTS: Array<[string, string]> = [
  ["/data-sources", "/settings?tab=connections"],
  ["/connections", "/settings?tab=connections"],
  ["/services", "/settings?tab=services"],
  ["/live-readiness", "/trade?tab=ops&sub=readiness"],
  ["/strategy", "/factory?tab=compose"],
  ["/backtest", "/factory?tab=backtest"],
  ["/growth", "/factory?tab=evolve"],
  ["/failure-clustering", "/factory?tab=evolve"],
  ["/optimization", "/factory?tab=evolve"],
  ["/market-structure", "/?tab=structure"],
  ["/structure-matrix", "/?tab=structure"],
  ["/manipulation", "/radar"],
  ["/execution", "/trade?tab=execution"],
  ["/orders", "/trade?tab=execution&desk=orders"],
  ["/reconciliation", "/trade?tab=ops&sub=reconcile"],
  ["/stop-protection", "/trade?tab=risk&sub=stops"],
  ["/circuit-breakers", "/trade?tab=risk&sub=breakers"],
  ["/signals", "/research?tab=signals"],
  ["/ai-research", "/research?tab=ai"],
  ["/agent-platform", "/ai-engine"],
  ["/rag", "/knowledge"],
  ["/sentiment", "/research?tab=sentiment"],
  ["/alerts", "/trade?tab=risk&sub=alerts"],
];

function RiskCenterRoute() {
  return <TradeRiskPage defaultTab="risk" />;
}

const EXTRA_ROUTES: Record<string, ComponentType> = {
  combatDesk: CombatTerminalPage,
  radar: ManipulationRadarPage,
  quantFactory: QuantFactoryPage,
  tradeRisk: TradeRiskPage,
  riskCenter: RiskCenterRoute,
  researchStats: ResearchStatsPage,
  aiEngine: AIEnginePage,
  knowledgeVault: KnowledgeVaultPage,
  settingsHub: SettingsHubPage,
};

function PlaceholderPage({ title }: { title: string }) {
  return (
    <div className="w-full px-6 py-6">
      <PageHeader eyebrow="COMING SOON" title={title} subtitle="该页面将在后续阶段交付" />
    </div>
  );
}

function ShellFrame({
  paletteOpen,
  setPaletteOpen,
  ignitionOpen,
  setIgnitionOpen,
}: {
  paletteOpen: boolean;
  setPaletteOpen: (v: boolean) => void;
  ignitionOpen: boolean;
  setIgnitionOpen: (v: boolean) => void;
}) {
  const { pathname } = useLocation();
  const { isLite } = useAppMode();
  const { isCyber } = useTheme();
  const reduce = useReducedMotion();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    const onOpenMobileNav = () => setMobileNavOpen(true);
    window.addEventListener("alphaloop:open-mobile-nav", onOpenMobileNav);
    return () => window.removeEventListener("alphaloop:open-mobile-nav", onOpenMobileNav);
  }, []);

  const hasDedicatedTopBar =
    pathname === "/" ||
    pathname.startsWith("/desk") ||
    pathname.startsWith("/factory") ||
    pathname.startsWith("/radar") ||
    pathname.startsWith("/research") ||
    pathname.startsWith("/trade") ||
    pathname.startsWith("/risk") ||
    pathname.startsWith("/journal") ||
    pathname.startsWith("/ai-engine") ||
    pathname.startsWith("/knowledge") ||
    pathname.startsWith("/settings");

  const shellBody = (
    <div className="relative flex h-full w-full overflow-hidden text-text">
      {isCyber && (
        <>
          <div className="cyber-bg-mesh" aria-hidden="true" />
          <div className="cyber-grid-overlay" aria-hidden="true" />
          <div className="cyber-noise-overlay" aria-hidden="true" />
        </>
      )}
      <div className="relative z-10 flex h-full w-full overflow-hidden">
        {!isLite && (
          <AppSidebar
            mobileOpen={mobileNavOpen}
            onCloseMobile={() => setMobileNavOpen(false)}
            onOpenPalette={() => setPaletteOpen(true)}
            onOpenIgnition={() => setIgnitionOpen(true)}
          />
        )}

        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {isLite ? (
            <LiteTopNav onOpenPalette={() => setPaletteOpen(true)} />
          ) : (
            <VoltTickerTape />
          )}
          <ReleaseUpdateBanner />
          {!isLite && !hasDedicatedTopBar && (
            <GlobalStatusBar
              onOpenPalette={() => setPaletteOpen(true)}
              onOpenIgnition={() => setIgnitionOpen(true)}
              onOpenMobileNav={() => setMobileNavOpen(true)}
            />
          )}

          <main id="main-content" className="flex min-h-0 flex-1 flex-col overflow-y-auto">
            <ErrorBoundary resetKey={pathname}>
              <Suspense fallback={<PageLoader />}>
                {isCyber && !reduce ? (
                  <motion.div
                    key={pathname}
                    initial={{ opacity: 0, y: 4 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
                    className="flex min-h-0 w-full flex-1 flex-col"
                  >
                    <Routes>
                      <Route path="/" element={<AILiteCockpitPage />} />
                      {ALL_ROUTES.filter((r) => r.id !== "dashboard").map((r) => {
                        const Impl = EXTRA_ROUTES[r.id];
                        return (
                          <Route
                            key={r.id}
                            path={r.path}
                            element={Impl ? <Impl /> : <PlaceholderPage title={r.label} />}
                          />
                        );
                      })}
                      <Route path="/journal" element={<JournalWorkbenchPage />} />
                      {LEGACY_REDIRECTS.map(([from, to]) => (
                        <Route key={from} path={from} element={<Navigate to={to} replace />} />
                      ))}
                    </Routes>
                  </motion.div>
                ) : (
                  <div key={pathname} className="flex min-h-0 w-full flex-1 flex-col">
                    <Routes>
                      <Route path="/" element={<AILiteCockpitPage />} />
                      {ALL_ROUTES.filter((r) => r.id !== "dashboard").map((r) => {
                        const Impl = EXTRA_ROUTES[r.id];
                        return (
                          <Route
                            key={r.id}
                            path={r.path}
                            element={Impl ? <Impl /> : <PlaceholderPage title={r.label} />}
                          />
                        );
                      })}
                      <Route path="/journal" element={<JournalWorkbenchPage />} />
                      {LEGACY_REDIRECTS.map(([from, to]) => (
                        <Route key={from} path={from} element={<Navigate to={to} replace />} />
                      ))}
                    </Routes>
                  </div>
                )}
              </Suspense>
            </ErrorBoundary>
          </main>
        </div>
      </div>

      {paletteOpen && (
        <Suspense fallback={null}>
          <CommandPalette
            open={paletteOpen}
            onClose={() => setPaletteOpen(false)}
            onOpenIgnition={() => setIgnitionOpen(true)}
          />
        </Suspense>
      )}
      {ignitionOpen && (
        <Suspense fallback={null}>
          <LiveIgnitionDrawer open={ignitionOpen} onClose={() => setIgnitionOpen(false)} />
        </Suspense>
      )}
      <FloatingMascotCopilot />
    </div>
  );

  return shellBody;
}

function ShellInner() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [ignitionOpen, setIgnitionOpen] = useState(false);
  const navigate = useNavigate();
  const { appMode } = useAppMode();

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key >= "1" && e.key <= "9") {
        const idx = parseInt(e.key, 10);
        const modeRoutes = navGroupsForMode(appMode).flatMap((g) => g.routes);
        const target = modeRoutes.find((r) => r.shortcut === idx);
        if (target) {
          e.preventDefault();
          navigate(target.path);
        }
      }
    };
    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, [navigate, appMode]);

  return (
    <ShellFrame
      paletteOpen={paletteOpen}
      setPaletteOpen={setPaletteOpen}
      ignitionOpen={ignitionOpen}
      setIgnitionOpen={setIgnitionOpen}
    />
  );
}

function Shell() {
  return (
    <ToastProvider>
      <AppModeProvider>
        <ActiveContextProvider>
          <MarketScopeProvider>
            <ThesisProvider>
              <ZenProvider>
                <ShellInner />
              </ZenProvider>
            </ThesisProvider>
          </MarketScopeProvider>
        </ActiveContextProvider>
      </AppModeProvider>
    </ToastProvider>
  );
}

function AppFrame() {
  const { pathname } = useLocation();
  if (import.meta.env.DEV && DesignPreviews && pathname.startsWith("/previews")) {
    return (
      <Suspense fallback={<PageLoader />}>
        <DesignPreviews />
      </Suspense>
    );
  }
  return <Shell />;
}

export default function App() {
  const qc = useQueryClient();
  const preview = import.meta.env.DEV && window.location.pathname.startsWith("/previews");
  const [launched, setLaunched] = useState(
    () => preview || sessionStorage.getItem("alphaloop-launched") === "1"
  );
  const [authed, setAuthed] = useState(() => Boolean(getAuthToken()));

  useEffect(() => {
    const onUnauthorized = () => {
      qc.clear();
      setAuthed(false);
    };
    window.addEventListener("alphaloop:unauthorized", onUnauthorized);
    return () => window.removeEventListener("alphaloop:unauthorized", onUnauthorized);
  }, [qc]);

  const inviteToken = new URLSearchParams(window.location.search).get("invite_token");
  if (inviteToken) {
    return (
      <Suspense fallback={<PageLoader />}>
        <InviteAcceptPage
          token={inviteToken}
          onDone={(loggedIn) => {
            window.history.replaceState({}, "", "/");
            setLaunched(true);
            setAuthed(Boolean(loggedIn));
          }}
        />
      </Suspense>
    );
  }

  if (!launched) {
    return (
      <Suspense fallback={<PageLoader />}>
        <LandingPage
          onDone={() => {
            sessionStorage.setItem("alphaloop-launched", "1");
            setLaunched(true);
          }}
        />
      </Suspense>
    );
  }
  if (!preview && !authed) {
    return (
      <Suspense fallback={<PageLoader />}>
        <LoginPage onSuccess={() => setAuthed(true)} />
      </Suspense>
    );
  }
  return (
    <BrowserRouter>
      <AppFrame />
    </BrowserRouter>
  );
}
