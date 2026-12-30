import {
  Activity,
  BookOpen,
  Bot,
  Brain,
  Cpu,
  LayoutGrid,
  Radar,
  Settings,
  Shield,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import type { AppMode } from "@/lib/appMode";

export interface AppRoute {
  id: string;
  path: string;
  label: string;
  icon: LucideIcon;
  shortcut?: number;
  implemented?: boolean;
  proOnly?: boolean;
}

export interface NavGroup {
  label: string;
  routes: AppRoute[];
}

export const LITE_NAV_GROUPS: NavGroup[] = [
  {
    label: "核心",
    routes: [
      { id: "dashboard", path: "/", label: "AI 驾驶舱", icon: Sparkles, shortcut: 1, implemented: true },
      { id: "quantFactory", path: "/factory", label: "策略工坊", icon: Cpu, shortcut: 2, implemented: true },
      { id: "riskCenter", path: "/risk", label: "风控中心", icon: Shield, shortcut: 3, implemented: true },
    ],
  },
  {
    label: "配置",
    routes: [
      { id: "settingsHub", path: "/settings", label: "连接与设置", icon: Settings, shortcut: 4, implemented: true },
    ],
  },
];

export const PRO_NAV_GROUPS: NavGroup[] = [
  {
    label: "核心与实盘",
    routes: [
      { id: "dashboard", path: "/", label: "AI 驾驶舱", icon: Sparkles, shortcut: 1, implemented: true },
      { id: "combatDesk", path: "/desk", label: "盘面与机会", icon: LayoutGrid, shortcut: 2, implemented: true, proOnly: true },
      { id: "quantFactory", path: "/factory", label: "策略工坊", icon: Cpu, shortcut: 3, implemented: true },
      { id: "tradeRisk", path: "/trade", label: "交易与风控", icon: Activity, shortcut: 4, implemented: true, proOnly: true },
    ],
  },
  {
    label: "高级研判（Pro）",
    routes: [
      { id: "radar", path: "/radar", label: "全景雷达", icon: Radar, shortcut: 5, implemented: true, proOnly: true },
      { id: "researchStats", path: "/research", label: "深度投研", icon: Brain, shortcut: 6, implemented: true, proOnly: true },
      { id: "aiEngine", path: "/ai-engine", label: "AI 引擎", icon: Bot, shortcut: 7, implemented: true, proOnly: true },
      { id: "knowledgeVault", path: "/knowledge", label: "知识库", icon: BookOpen, shortcut: 8, implemented: true, proOnly: true },
    ],
  },
  {
    label: "平台与配置",
    routes: [
      { id: "settingsHub", path: "/settings", label: "连接与设置", icon: Settings, shortcut: 9, implemented: true },
    ],
  },
];

// Default export preserved for backwards-compatible callers
export const NAV_GROUPS: NavGroup[] = PRO_NAV_GROUPS;

export function navGroupsForMode(mode: AppMode): NavGroup[] {
  return mode === "pro" ? PRO_NAV_GROUPS : LITE_NAV_GROUPS;
}

export const ALL_ROUTES: AppRoute[] = [
  ...PRO_NAV_GROUPS.flatMap((g) => g.routes),
  { id: "riskCenter", path: "/risk", label: "风控中心", icon: Shield, implemented: true },
];

export function routeByPath(pathname: string): AppRoute {
  return (
    ALL_ROUTES.find((r) => r.path === pathname) ??
    ALL_ROUTES.find((r) => r.id === "dashboard")!
  );
}
