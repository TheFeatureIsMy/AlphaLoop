import { lazy, Suspense } from "react";
import { Link } from "react-router-dom";
import { BookOpen, Bot, Menu, Settings2 } from "lucide-react";
import { WorkbenchEmbedProvider } from "@/components/shell/WorkbenchSection";

const AgentPlatformPage = lazy(() =>
  import("@/features/agent-platform").then((m) => ({ default: m.AgentPlatformPage }))
);

function AIEngineLoader() {
  return (
    <div className="flex flex-1 items-center justify-center py-20">
      <div className="flex items-center gap-2 rounded-full border border-border bg-card px-4 py-2 text-[12.5px] font-medium text-text-2 shadow-card">
        <span className="size-2 animate-pulse rounded-full bg-accent" />
        <span>加载 AI 引擎与 Agent 编排台…</span>
      </div>
    </div>
  );
}

export default function AIEnginePage() {
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <header className="quant-topbar sticky top-0 z-30 flex h-[52px] shrink-0 items-center justify-between gap-3 px-4 lg:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={() => window.dispatchEvent(new CustomEvent("alphaloop:open-mobile-nav"))}
            aria-label="打开导航菜单"
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-text-2 hover:bg-surface hover:text-text lg:hidden"
          >
            <Menu className="size-4" />
          </button>
          <div className="flex items-center gap-2">
            <Bot className="size-4 text-accent-text" />
            <h1 className="shrink-0 font-display text-[15.5px] font-extrabold tracking-tight text-text">
              AI 引擎
            </h1>
          </div>
          <span className="hidden text-[12px] text-text-3 md:inline">
            多智体角色编排 · 市场纪律 Skills · 外部 MCP 工具挂载
          </span>
        </div>

        <div className="flex items-center gap-2">
          <Link
            to="/knowledge"
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-text-2 transition hover:border-accent/45 hover:text-accent-text"
          >
            <BookOpen className="size-3.5" />
            <span>投研知识库</span>
          </Link>
          <Link
            to="/settings?tab=connections&group=model"
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-text-2 transition hover:border-border-hover hover:text-text"
          >
            <Settings2 className="size-3.5" />
            <span className="hidden sm:inline">模型密钥</span>
          </Link>
        </div>
      </header>

      <WorkbenchEmbedProvider>
        <Suspense fallback={<AIEngineLoader />}>
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <AgentPlatformPage />
          </div>
        </Suspense>
      </WorkbenchEmbedProvider>
    </div>
  );
}
