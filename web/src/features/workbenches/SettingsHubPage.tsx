import { lazy, Suspense, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { BookOpen, Bot } from "lucide-react";
import { SpringPillTabs } from "@/components/clarity/MotionPrimitives";
import { WorkbenchEmbedProvider } from "@/components/shell/WorkbenchSection";
import { useAdminProviders, useCurrentUser, useSystemServices } from "@/lib/hooks";
import { ALL_PROVIDER_SCHEMAS, LEGACY_PROVIDER_SCHEMAS } from "@/lib/provider-schemas";
import { SettingsTopBar, type SettingsTabId } from "./SettingsTopBar";
import { useUrlTab } from "./WorkbenchTabs";

const ConnectionsPage = lazy(() =>
  import("@/features/settings").then((m) => ({ default: m.ConnectionsPage }))
);
const SystemSettingsPage = lazy(() =>
  import("@/features/settings").then((m) => ({ default: m.SystemSettingsPage }))
);
const ServiceManagementPage = lazy(() =>
  import("@/features/system").then((m) => ({ default: m.ServiceManagementPage }))
);
const PlatformObservatoryPage = lazy(() =>
  import("@/features/settings/PlatformObservatoryPage").then((m) => ({ default: m.PlatformObservatoryPage }))
);
const AgentPlatformPage = lazy(() =>
  import("@/features/agent-platform").then((m) => ({ default: m.AgentPlatformPage }))
);
const RagWorkspacePanel = lazy(() =>
  import("@/features/ai-studio/FactorRagSubViews").then((m) => ({ default: m.RagWorkspacePanel }))
);

const TABS = ["connections", "ai-engine", "workstation", "services", "observatory"] as const;

function SettingsLoader() {
  return (
    <div className="flex flex-1 items-center justify-center py-20">
      <div className="flex items-center gap-2 rounded-full border border-border bg-card px-4 py-2 text-[12.5px] font-medium text-text-2 shadow-card">
        <span className="size-2 animate-pulse rounded-full bg-accent" />
        <span>加载系统配置…</span>
      </div>
    </div>
  );
}

function isServiceHealthy(status: string): boolean {
  const s = status.toLowerCase();
  return (
    ["ok", "alive", "healthy", "running", "online", "connected", "local_fallback"].includes(s) ||
    s.endsWith("ms")
  );
}

export default function SettingsHubPage() {
  const [tab, setTab] = useUrlTab("connections", TABS);
  const [searchParams, setSearchParams] = useSearchParams();
  const aiSub = searchParams.get("sub") === "rag" ? "rag" : "agents";
  const { data: providers } = useAdminProviders();
  const { data: liveServices } = useSystemServices();
  const { data: currentUser } = useCurrentUser();
  const isSuperuser = Boolean(currentUser?.is_superuser);

  const { configuredCount, totalSchemas } = useMemo(() => {
    const rows = providers ?? [];
    const activeLegacy = LEGACY_PROVIDER_SCHEMAS.filter((schema) =>
      rows.some(
        (r) => String(r.category) === schema.category && String(r.provider_name) === schema.name
      )
    );
    const catalog = [...ALL_PROVIDER_SCHEMAS, ...activeLegacy];
    const configured = catalog.filter((schema) => {
      const row = rows.find(
        (r) => String(r.category) === schema.category && String(r.provider_name) === schema.name
      );
      if (!row) return schema.credentialFields.length === 0 && !schema.legacy;
      if (row.enabled === false) return false;
      return schema.credentialFields.length === 0 || row.credential_status === "configured";
    }).length;
    return { configuredCount: configured, totalSchemas: catalog.length };
  }, [providers]);

  const totalServices = liveServices?.length ?? 0;
  const healthyServices = (liveServices ?? []).filter((s) =>
    isServiceHealthy(String(s.status ?? ""))
  ).length;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SettingsTopBar
        activeTab={tab as SettingsTabId}
        onChangeTab={(next) => setTab(next)}
        configuredCount={configuredCount}
        totalSchemas={totalSchemas}
        healthyServices={healthyServices}
        totalServices={totalServices}
        isSuperuser={isSuperuser}
      />

      <WorkbenchEmbedProvider>
        <Suspense fallback={<SettingsLoader />}>
          {tab === "connections" && <ConnectionsPage />}
          {tab === "ai-engine" && (
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <div className="flex shrink-0 items-center justify-between border-b border-border bg-surface/40 px-5 py-2.5">
                <span className="font-mono text-[11px] text-text-3">
                  低频 AI 引擎配置（Agent 角色编排 / Skills / MCP 挂载 / RAG 知识库）
                </span>
                <SpringPillTabs
                  size="sm"
                  value={aiSub}
                  onChange={(next) => {
                    const p = new URLSearchParams(searchParams);
                    p.set("tab", "ai-engine");
                    p.set("sub", next);
                    setSearchParams(p, { replace: true });
                  }}
                  items={[
                    { id: "agents", label: "Agent 编排 / MCP / Skills", icon: Bot },
                    { id: "rag", label: "RAG 投研知识库", icon: BookOpen },
                  ]}
                />
              </div>
              {aiSub === "agents" ? (
                <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                  <AgentPlatformPage />
                </div>
              ) : (
                <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 lg:px-6">
                  <RagWorkspacePanel />
                </div>
              )}
            </div>
          )}
          {tab === "workstation" && <SystemSettingsPage />}
          {tab === "services" && <ServiceManagementPage />}
          {tab === "observatory" && isSuperuser && <PlatformObservatoryPage />}
        </Suspense>
      </WorkbenchEmbedProvider>
    </div>
  );
}
