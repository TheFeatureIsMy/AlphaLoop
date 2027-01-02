import { lazy, Suspense, useEffect, useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ShieldAlert } from "lucide-react";
import { WorkbenchEmbedProvider } from "@/components/shell/WorkbenchSection";
import { VoltButton } from "@/components/shell/VoltButton";
import { AntigravityAuthCard } from "@/features/cockpit/AntigravityAuthModal";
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

const TABS = ["connections", "workstation", "services", "observatory"] as const;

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

function NoPermissionState({ onBack }: { onBack: () => void }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-20 text-center">
      <ShieldAlert className="size-7 text-warn" />
      <div className="font-display text-[15px] font-bold text-text">需要平台管理员权限</div>
      <p className="max-w-sm text-[12.5px] leading-relaxed text-text-3">
        平台用户与异常观测仅对超级管理员开放，当前账号没有该权限。
      </p>
      <VoltButton size="sm" variant="secondary" onClick={onBack}>
        返回连接设置
      </VoltButton>
    </div>
  );
}

export default function SettingsHubPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const rawTab = searchParams.get("tab");
  const rawSub = searchParams.get("sub");

  // Seamless redirect for legacy /settings?tab=ai-engine bookmarks promoted to left sidebar
  useEffect(() => {
    if (rawTab === "ai-engine") {
      navigate(rawSub === "rag" ? "/knowledge" : "/ai-engine", { replace: true });
    }
  }, [rawTab, rawSub, navigate]);

  const [tab, setTab] = useUrlTab("connections", TABS);
  const providersQuery = useAdminProviders();
  const providers = providersQuery.data;
  const { data: liveServices } = useSystemServices();
  const userQuery = useCurrentUser();
  const currentUser = userQuery.data;
  const isSuperuser = Boolean(currentUser?.is_superuser);

  const { configuredCount, totalSchemas } = useMemo(() => {
    const rows = providers ?? [];
    const activeLegacy = LEGACY_PROVIDER_SCHEMAS.filter((schema) =>
      rows.some(
        (r) => String(r.category) === schema.category && String(r.provider_name) === schema.name
      )
    );
    const catalog = [...ALL_PROVIDER_SCHEMAS, ...activeLegacy];
    // Until the provider list resolves, counting the schemas that need no credentials would
    // publish a "configured" figure nobody measured.
    const configured = providersQuery.isSuccess
      ? catalog.filter((schema) => {
          const row = rows.find(
            (r) => String(r.category) === schema.category && String(r.provider_name) === schema.name
          );
          if (!row) return schema.credentialFields.length === 0 && !schema.legacy;
          if (row.enabled === false) return false;
          return schema.credentialFields.length === 0 || row.credential_status === "configured";
        }).length
      : null;
    return { configuredCount: configured, totalSchemas: catalog.length };
  }, [providers, providersQuery.isSuccess]);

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
          {tab === "connections" && (
            <>
              <AntigravityAuthCard />
              <ConnectionsPage />
            </>
          )}
          {tab === "workstation" && <SystemSettingsPage />}
          {tab === "services" && <ServiceManagementPage />}
          {tab === "observatory" &&
            (!userQuery.isSuccess ? (
              <SettingsLoader />
            ) : isSuperuser ? (
              <PlatformObservatoryPage />
            ) : (
              <NoPermissionState onBack={() => setTab("connections")} />
            ))}
        </Suspense>
      </WorkbenchEmbedProvider>
    </div>
  );
}
