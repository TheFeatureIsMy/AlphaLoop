import { lazy, Suspense, useEffect, useState, type ComponentType } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { ErrorBoundary } from "@/components/shell/ErrorBoundary";
import { GlobalStatusBar } from "@/components/shell/GlobalStatusBar";
import { LiteTopNav } from "@/components/shell/LiteTopNav";
import { ReleaseUpdateBanner } from "@/components/shell/ReleaseUpdateBanner";
import { PageHeader } from "@/components/shell/PageHeader";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltTickerTape } from "@/components/shell/VoltTickerTape";
import { FloatingMascotCopilot } from "@/features/cockpit/FloatingMascotCopilot";
import AILiteCockpitPage from "@/features/cockpit/AILiteCockpitPage";
import { ActiveContextProvider } from "@/lib/activeContext";
import { AppModeProvider, useAppMode } from "@/lib/appMode";
import { getAuthToken } from "@/lib/api";
import { clearPersistedQueryCache } from "@/lib/queryPersistence";
import { MarketScopeProvider } from "@/lib/market";
import { ALL_ROUTES, navGroupsForMode } from "@/lib/nav";
import { ThesisProvider } from "@/lib/thesisStore";
import { ToastProvider } from "@/lib/toast";
import { ZenProvider, useZenMode } from "@/lib/zen";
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

const LiteRiskCenterPage = lazy(() => import("@/features/cockpit/LiteRiskCenterPage"));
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
  ["/market-structure", "/desk?tab=structure"],
  ["/structure-matrix", "/desk?tab=structure"],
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
  const { isLite } = useAppMode();
  return isLite ? <LiteRiskCenterPage /> : <TradeRiskPage defaultTab="risk" />;
}

/** `/` used to host the combat desk; keep old `?tab=` deep links landing on the right workbench. */
function CockpitRoute() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const tab = params.get("tab");
  useEffect(() => {
    if (tab === "combat") navigate("/desk", { replace: true });
    else if (tab === "structure") navigate("/desk?tab=structure", { replace: true });
    else if (tab === "radar") navigate("/radar", { replace: true });
  }, [tab, navigate]);
  return <AILiteCockpitPage />;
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

function NotFoundPage() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  return (
    <div className="flex w-full flex-1 items-center justify-center px-6 py-16">
      <div className="w-full max-w-[520px] rounded-[14px] border border-border bg-card p-6 shadow-card">
        <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-text-3">
          ERROR 404
        </div>
        <h1 className="mt-2 font-display text-[22px] font-extrabold tracking-tight text-text">
          页面不存在
        </h1>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-text-2">
          当前地址不在导航目录中，可能是链接已过期或地址输入有误。
        </p>
        <code className="mt-3 block truncate rounded-[8px] border border-border bg-surface px-3 py-2 font-mono text-[11.5px] text-text-3">
          {pathname}
        </code>
        <div className="mt-4 flex items-center gap-2">
          <VoltButton variant="primary" size="md" onClick={() => navigate("/")}>
            返回驾驶舱
          </VoltButton>
        </div>
      </div>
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
  const location = useLocation();
  const { pathname } = location;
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
    <div className="relative flex h-full w-full overflow-hidden bg-bg text-text">
      {/* Crisp HD Studio Canvas (VOLT) vs Luminous Gaussian Backdrop (Cyber) */}
      <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden" aria-hidden="true">
        <div
          className="absolute inset-0"
          style={{
            background: isCyber
              ? [
                  "radial-gradient(ellipse 68% 46% at 18% 12%, rgba(0, 255, 157, 0.20) 0%, transparent 60%)",
                  "radial-gradient(ellipse 56% 44% at 84% 24%, rgba(56, 189, 248, 0.15) 0%, transparent 62%)",
                  "radial-gradient(ellipse 62% 48% at 52% 88%, rgba(168, 85, 247, 0.14) 0%, transparent 64%)",
                ].join(", ")
              : "radial-gradient(ellipse 74% 38% at 50% -14%, rgba(255, 255, 255, 0.045) 0%, transparent 66%)",
          }}
        />
        <div className="studio-canvas-grid absolute inset-0" />
      </div>

      <div className="relative z-10 flex h-full w-full overflow-hidden">
        {/* Animated Sidebar Slide-In/Out on Lite <-> Pro Switch */}
        <AnimatePresence initial={false}>
          {!isLite && (
            <motion.div
              key="pro-sidebar-shell"
              initial={reduce ? { opacity: 1 } : { width: 0, opacity: 0 }}
              animate={reduce ? { opacity: 1 } : { width: "auto", opacity: 1 }}
              exit={reduce ? { opacity: 0 } : { width: 0, opacity: 0 }}
              transition={{ duration: reduce ? 0.05 : 0.34, ease: [0.22, 1, 0.36, 1] }}
              className="flex h-full shrink-0 overflow-hidden"
            >
              <AppSidebar
                mobileOpen={mobileNavOpen}
                onCloseMobile={() => setMobileNavOpen(false)}
                onOpenPalette={() => setPaletteOpen(true)}
                onOpenIgnition={() => setIgnitionOpen(true)}
              />
            </motion.div>
          )}
        </AnimatePresence>

        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {/* Animated Top Bar Morph between LiteTopNav & Pro VoltTickerTape */}
          <AnimatePresence mode="wait" initial={false}>
            {isLite ? (
              <motion.div
                key="lite-top-nav-wrap"
                initial={reduce ? { opacity: 1 } : { opacity: 0, y: -14 }}
                animate={reduce ? { opacity: 1 } : { opacity: 1, y: 0 }}
                exit={reduce ? { opacity: 0 } : { opacity: 0, y: -12 }}
                transition={{ duration: reduce ? 0.05 : 0.24, ease: [0.22, 1, 0.36, 1] }}
                className="shrink-0"
              >
                <LiteTopNav onOpenPalette={() => setPaletteOpen(true)} />
              </motion.div>
            ) : (
              <motion.div
                key="pro-ticker-wrap"
                initial={reduce ? { opacity: 1 } : { opacity: 0, y: -10 }}
                animate={reduce ? { opacity: 1 } : { opacity: 1, y: 0 }}
                exit={reduce ? { opacity: 0 } : { opacity: 0, y: -10 }}
                transition={{ duration: reduce ? 0.05 : 0.22, ease: [0.22, 1, 0.36, 1] }}
                className="shrink-0"
              >
                <VoltTickerTape />
              </motion.div>
            )}
          </AnimatePresence>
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
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div
                    key={`${isLite ? "lite" : "pro"}:${pathname}`}
                    initial={
                      reduce
                        ? { opacity: 1 }
                        : { opacity: 0, y: 10, scale: 0.992 }
                    }
                    animate={
                      reduce
                        ? { opacity: 1 }
                        : { opacity: 1, y: 0, scale: 1 }
                    }
                    exit={
                      reduce
                        ? { opacity: 0 }
                        : { opacity: 0, y: -6, scale: 0.995 }
                    }
                    transition={{ duration: reduce ? 0.05 : 0.22, ease: [0.22, 1, 0.36, 1] }}
                    className="flex min-h-0 w-full flex-1 flex-col"
                  >
                    <Routes location={location}>
                      <Route path="/" element={<CockpitRoute />} />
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
                      <Route path="*" element={<NotFoundPage />} />
                    </Routes>
                  </motion.div>
                </AnimatePresence>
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
  const { toggleZen } = useZenMode();

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (!e.metaKey && !e.ctrlKey && !e.altKey && e.key.toLowerCase() === "z") {
        if (document.querySelector('[role="dialog"][aria-modal="true"]')) return;
        const target = e.target as HTMLElement | null;
        const tag = target?.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target?.isContentEditable) return;
        e.preventDefault();
        toggleZen();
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
  }, [navigate, appMode, toggleZen]);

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
      clearPersistedQueryCache();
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
