import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Command } from "cmdk";
import {
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  FileCode2,
  FilePlus2,
  FileText,
  Folder,
  FolderOpen,
  Hash,
  Link2,
  ListTree,
  Menu,
  Network,
  Package,
  PanelRight,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { EmptyState } from "@/components/shell/EmptyState";
import { VoltButton } from "@/components/shell/VoltButton";
import { api } from "@/lib/api";
import { useDialogFocus } from "@/lib/useDialogFocus";
import {
  useCreateRagNote,
  useDeleteRagDocument,
  useRagDocumentDetail,
  useRagGenerate,
  useRagGraph,
  useRagKnowledge,
  useRagSearch,
  useSyncRagReflections,
  useUpdateRagDocument,
  useUploadRagDocument,
} from "@/lib/hooks";
import { useMarketScope } from "@/lib/market";
import type { RagDocument } from "@/lib/types";
import { useTheme } from "@/theme/ThemeProvider";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { ObsidianGraphCanvas } from "./ObsidianGraphCanvas";

const FOLDER_META: Array<{ id: string; label: string; dot: string }> = [
  { id: "research", label: "深度研报", dot: "bg-accent" },
  { id: "playbook", label: "交易纪律", dot: "bg-[#a78bfa]" },
  { id: "reflection", label: "投研复盘", dot: "bg-bull" },
  { id: "macro", label: "宏观与专题", dot: "bg-warn" },
  { id: "postmortem", label: "踩坑复盘", dot: "bg-bear" },
  { id: "uploads", label: "上传资料", dot: "bg-[#38bdf8]" },
];

const NOTE_CATEGORIES = [
  { id: "playbook", label: "交易纪律 / Playbook" },
  { id: "macro", label: "宏观与专题研判" },
  { id: "postmortem", label: "交易踩坑复盘" },
  { id: "reflection", label: "投研复盘" },
];

function inferFolder(doc: RagDocument): string {
  if (doc.folder) return doc.folder;
  const m = doc.filename.match(/^\[([a-zA-Z0-9_-]+)\]/);
  const cat = m?.[1]?.toLowerCase() ?? "";
  if (cat === "research") return "research";
  if (cat === "playbook") return "playbook";
  if (cat === "reflection") return "reflection";
  if (cat === "postmortem") return "postmortem";
  if (cat === "macro" || cat === "stock" || cat === "crypto") return "macro";
  return "uploads";
}

function displayStem(filename: string): string {
  return filename
    .replace(/^\[[^\]]+\]\s*/, "")
    .replace(/\.[^.]+$/, "")
    .trim() || filename;
}

export default function KnowledgeVaultPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { market } = useMarketScope();
  const { isDark } = useTheme();
  const vaultTheme: "dark" | "light" = isDark ? "dark" : "light";

  const { data: docs, isLoading } = useRagKnowledge();
  const { data: graphData, isLoading: graphLoading } = useRagGraph();
  const uploadDoc = useUploadRagDocument();
  const createNote = useCreateRagNote();
  const updateDoc = useUpdateRagDocument();
  const deleteDoc = useDeleteRagDocument();
  const syncReflections = useSyncRagReflections();
  const search = useRagSearch();
  const generate = useRagGenerate();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const editorRef = useRef<HTMLTextAreaElement>(null);

  // Obsidian multi-tab & workspace view state
  const [stageMode, setStageMode] = useState<"vault" | "graph" | "synth">("vault");
  const [openTabIds, setOpenTabIds] = useState<number[]>([]);
  const [activeDocId, setActiveDocId] = useState<number | null>(null);
  const [docViewMode, setDocViewMode] = useState<"html" | "edit" | "chunks">("html");
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [leftTab, setLeftTab] = useState<"files" | "search">("files");
  const [fileFilter, setFileFilter] = useState("");
  const [expandedFolders, setExpandedFolders] = useState<Record<string, boolean>>({
    research: true,
    playbook: true,
    reflection: true,
    macro: true,
    postmortem: true,
    uploads: true,
  });

  // Quick Switcher (Cmd+O)
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const switcherRef = useRef<HTMLDivElement>(null);
  useDialogFocus(switcherOpen, switcherRef, () => setSwitcherOpen(false));

  // Live Markdown Editor state
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [isDirty, setIsDirty] = useState(false);
  const [wikiSuggest, setWikiSuggest] = useState<{ query: string; startPos: number } | null>(null);
  const [copiedMd, setCopiedMd] = useState(false);
  const [exportingVault, setExportingVault] = useState(false);

  // New note modal inline composer
  const [newNoteOpen, setNewNoteOpen] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newCategory, setNewCategory] = useState("playbook");
  const [newContent, setNewContent] = useState("");

  // BM25 Search & RAG Synth
  const [bm25Query, setBm25Query] = useState("");
  const [bm25Hits, setBm25Hits] = useState<Array<Record<string, unknown>>>([]);
  const [synthPrompt, setSynthPrompt] = useState("");
  const [synthResult, setSynthResult] = useState<Record<string, unknown> | null>(null);

  const { data: docDetail, isLoading: detailLoading } = useRagDocumentDetail(activeDocId, vaultTheme);

  const openDoc = (rawId: number | string) => {
    const id = Number(rawId);
    if (!Number.isFinite(id)) return;
    setOpenTabIds((prev) => (prev.includes(id) ? prev : [...prev.slice(-7), id]));
    setActiveDocId(id);
    setStageMode("vault");
  };

  const closeTab = (id: number) => {
    setOpenTabIds((prev) => {
      const next = prev.filter((x) => x !== id);
      if (activeDocId === id) {
        setActiveDocId(next[next.length - 1] ?? null);
      }
      return next;
    });
  };

  // Auto-open first document on initial load
  useEffect(() => {
    if (activeDocId === null && (docs?.length ?? 0) > 0) {
      openDoc(docs![0].id);
    } else if (activeDocId !== null && docs && !docs.some((d) => Number(d.id) === activeDocId)) {
      const nextId = docs[0] ? Number(docs[0].id) : null;
      setOpenTabIds((prev) => prev.filter((id) => docs.some((d) => Number(d.id) === id)));
      setActiveDocId(nextId);
    }
  }, [docs, activeDocId]);

  // Sync editor buffers whenever active document loads
  useEffect(() => {
    if (!docDetail || docDetail.id !== activeDocId) return;
    setEditTitle(displayStem(docDetail.filename));
    setEditContent(docDetail.markdown_content || docDetail.full_text || "");
    setIsDirty(false);
    setWikiSuggest(null);
  }, [docDetail?.id, docDetail?.markdown_content, docDetail?.full_text, activeDocId]);

  // Global Cmd+O Quick Switcher & Cmd+S Save shortcuts inside Vault
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "o") {
        e.preventDefault();
        setSwitcherOpen((v) => !v);
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s" && docViewMode === "edit" && isDirty && activeDocId) {
        e.preventDefault();
        void handleSaveEdit();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const docsByFolder = useMemo(() => {
    const q = fileFilter.trim().toLowerCase();
    const groups: Record<string, RagDocument[]> = {};
    for (const f of FOLDER_META) groups[f.id] = [];
    for (const d of docs ?? []) {
      if (q && !d.filename.toLowerCase().includes(q) && !(d.preview || "").toLowerCase().includes(q)) {
        continue;
      }
      const fk = inferFolder(d);
      (groups[fk] ??= []).push(d);
    }
    return groups;
  }, [docs, fileFilter]);

  const docMap = useMemo(() => {
    const m = new Map<number, RagDocument>();
    for (const d of docs ?? []) m.set(Number(d.id), d);
    return m;
  }, [docs]);

  const wikiCandidates = useMemo(() => {
    if (!wikiSuggest) return [];
    const q = wikiSuggest.query.trim().toLowerCase();
    return (docs ?? [])
      .filter((d) => Number(d.id) !== activeDocId)
      .filter((d) => !q || displayStem(d.filename).toLowerCase().includes(q) || d.filename.toLowerCase().includes(q))
      .slice(0, 8);
  }, [wikiSuggest, docs, activeDocId]);

  const handleSaveEdit = async () => {
    if (!activeDocId || !editContent.trim() || updateDoc.isPending) return;
    updateDoc.mutate(
      {
        docId: activeDocId,
        title: editTitle.trim() || undefined,
        content: editContent,
        folder: docDetail?.folder,
      },
      {
        onSuccess: () => {
          setIsDirty(false);
          notify("已保存并重建索引", "BM25 检索与 [[双向链接]] 图谱已实时同步", "bull");
        },
        onError: (err) => notify("保存失败", err instanceof Error ? err.message : "请重试", "bear"),
      }
    );
  };

  const handleEditorChange = (val: string, cursor: number) => {
    setEditContent(val);
    setIsDirty(true);
    const before = val.slice(0, cursor);
    const match = before.match(/\[\[([^\[\]\n]{0,40})$/);
    if (match) {
      setWikiSuggest({ query: match[1], startPos: cursor - match[0].length });
    } else {
      setWikiSuggest(null);
    }
  };

  const insertWikilink = (targetStem: string) => {
    if (!wikiSuggest) return;
    const cursor = editorRef.current?.selectionStart ?? editContent.length;
    const next = `${editContent.slice(0, wikiSuggest.startPos)}[[${targetStem}]]${editContent.slice(cursor)}`;
    setEditContent(next);
    setIsDirty(true);
    setWikiSuggest(null);
    window.setTimeout(() => editorRef.current?.focus(), 0);
  };

  const handleDownloadDoc = async (fmt: "html" | "md") => {
    if (!docDetail) return;
    try {
      const content =
        fmt === "html" && docDetail.html_content
          ? docDetail.html_content
          : fmt === "md" && (docDetail.markdown_content || docDetail.full_text)
          ? docDetail.markdown_content || docDetail.full_text
          : await api.getText(`/api/rag/knowledge/${docDetail.id}/export?format=${fmt}&theme=${vaultTheme}`);
      const blob = new Blob([content], {
        type: fmt === "html" ? "text/html;charset=utf-8" : "text/markdown;charset=utf-8",
      });
      const base = displayStem(docDetail.filename);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${base}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      notify("文档已导出", `${base}.${fmt}`, "bull");
    } catch (err) {
      notify("导出失败", err instanceof Error ? err.message : "请重试", "bear");
    }
  };

  const handleExportVaultZip = async () => {
    if (exportingVault) return;
    setExportingVault(true);
    try {
      const blob = await api.getBlob(`/api/rag/export-vault?theme=${vaultTheme}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `AlphaLoop-Obsidian-Vault-${new Date().toISOString().slice(0, 10)}.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      notify("Obsidian Vault 已打包导出", "解压后可直接用本地 Obsidian 打开（含双向链接与 HTML 研报）", "bull");
    } catch (err) {
      notify("导出 Vault 失败", err instanceof Error ? err.message : "请重试", "bear");
    } finally {
      setExportingVault(false);
    }
  };

  const handleOpenHtmlNewTab = () => {
    if (!docDetail?.html_content) return;
    const blob = new Blob([docDetail.html_content], { type: "text/html;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener,noreferrer");
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };

  const handleCopyMarkdown = async () => {
    const md = docDetail?.markdown_content || docDetail?.full_text || "";
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      setCopiedMd(true);
      window.setTimeout(() => setCopiedMd(false), 1800);
      notify("已复制 Markdown", "可直接粘贴至 Obsidian / Notion", "bull");
    } catch {
      notify("复制失败", "请手动选择复制", "amber");
    }
  };

  const runBm25Search = () => {
    if (!bm25Query.trim() || search.isPending) return;
    search.mutate(
      { query: bm25Query.trim(), top_k: 8 },
      {
        onSuccess: (res) => setBm25Hits(res.results ?? []),
        onError: (e) => notify("检索失败", e instanceof Error ? e.message : "请重试", "bear"),
      }
    );
  };

  const totalDocs = docs?.length ?? 0;
  const totalDocsLabel = isLoading ? "—" : String(totalDocs);

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-bg">
      {/* Hidden File Upload Input */}
      <input
        ref={fileInputRef}
        type="file"
        accept=".txt,.md,.html,.htm,.pdf,.csv,.json"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          uploadDoc.mutate(file, {
            onSuccess: (res) => {
              notify("已入库知识库", `${file.name}（${String(res.chunks_created ?? "")} 段）`, "bull");
              if (res.doc_id) openDoc(Number(res.doc_id));
            },
            onError: (err) => notify("上传失败", err instanceof Error ? err.message : "请重试", "bear"),
          });
          e.target.value = "";
        }}
      />

      {/* 1. Obsidian-Style Top Bar */}
      <header className="quant-topbar @container sticky top-0 z-30 flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-x-2 gap-y-1.5 px-4 lg:px-5">
        <div className="flex shrink-0 items-center gap-2.5">
          <button
            type="button"
            onClick={() => window.dispatchEvent(new CustomEvent("alphaloop:open-mobile-nav"))}
            aria-label="打开导航菜单"
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-lg text-text-2 hover:bg-surface hover:text-text lg:hidden"
          >
            <Menu className="size-4" />
          </button>
          <div className="flex items-center gap-2">
            <BookOpen className="size-4 text-accent-text" />
            <h1 className="shrink-0 font-display text-[15.5px] font-extrabold tracking-tight text-text">
              投研知识库
            </h1>
          </div>
          <span className="hidden shrink-0 rounded-md border border-border bg-card px-2 py-0.5 font-mono text-[11px] text-text-3 2xl:inline">
            Vault · {totalDocsLabel} 篇
          </span>

          <button
            type="button"
            onClick={() => setSwitcherOpen(true)}
            className="hidden shrink-0 items-center gap-2 rounded-[8px] border border-border bg-surface/70 px-2.5 py-1 text-[12px] text-text-3 transition hover:border-accent/45 hover:text-text md:inline-flex"
            title="快速切换笔记 / 研报 (Cmd+O)"
          >
            <Search className="size-3.5" />
            <span className="whitespace-nowrap">快速跳转…</span>
            <kbd className="rounded border border-border bg-card px-1 py-0.5 font-mono text-[10px]">⌘O</kbd>
          </button>
        </div>

        {/* Center Stage Mode Switcher */}
        <div className="order-3 inline-flex w-full items-center rounded-[9px] border border-border bg-surface p-0.5 text-[12px] @min-[820px]:order-none @min-[820px]:w-auto">
          {[
            { id: "vault" as const, label: "笔记与研报", icon: BookOpen },
            { id: "graph" as const, label: "星云图谱", icon: Network },
            { id: "synth" as const, label: "RAG 策略合成", icon: Sparkles },
          ].map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setStageMode(item.id)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-[7px] px-2.5 py-1 font-medium transition @max-[819px]:flex-1 @max-[819px]:justify-center",
                  stageMode === item.id ? "bg-card text-text shadow-sm" : "text-text-2 hover:text-text"
                )}
              >
                <Icon className="size-3.5" />
                <span className="hidden whitespace-nowrap sm:inline">{item.label}</span>
              </button>
            );
          })}
        </div>

        {/* Right Vault Actions */}
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              setNewNoteOpen(true);
              setStageMode("vault");
            }}
            className="inline-flex items-center gap-1 rounded-[8px] bg-accent px-2.5 py-1.5 text-[12px] font-semibold text-on-accent transition hover:bg-accent-light"
          >
            <FilePlus2 className="size-3.5" />
            <span className="hidden whitespace-nowrap md:inline">新建笔记</span>
          </button>
          <button
            type="button"
            disabled={uploadDoc.isPending}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1 rounded-[8px] border border-border bg-card px-2.5 py-1.5 text-[12px] font-medium text-text-2 transition hover:border-border-hover hover:text-text"
            title="上传 .md / .html / .pdf / .txt"
          >
            <Upload className="size-3.5" />
            <span className="hidden whitespace-nowrap xl:inline">{uploadDoc.isPending ? "索引中…" : "导入"}</span>
          </button>
          <button
            type="button"
            disabled={syncReflections.isPending}
            onClick={() =>
              syncReflections.mutate(15, {
                onSuccess: (res) => {
                  if ((res.synced ?? 0) > 0) {
                    notify("投研复盘已沉淀", `已同步最近 ${res.synced} 份投研结论`, "bull");
                  } else {
                    notify("暂无可同步研报", res.message || "先运行一次深度投研即可同步", "amber");
                  }
                },
                onError: (err) => notify("同步失败", err instanceof Error ? err.message : "请重试", "bear"),
              })
            }
            className="hidden items-center gap-1 rounded-[8px] border border-border bg-card px-2.5 py-1.5 text-[12px] font-medium text-text-2 transition hover:border-border-hover hover:text-text lg:inline-flex"
            title="同步最近投研结论到知识库"
          >
            <RefreshCw className={cn("size-3.5", syncReflections.isPending && "animate-spin")} />
            <span className="hidden whitespace-nowrap xl:inline">同步复盘</span>
          </button>
          <button
            type="button"
            disabled={exportingVault || totalDocs === 0}
            onClick={() => void handleExportVaultZip()}
            className="hidden items-center gap-1 rounded-[8px] border border-border bg-card px-2.5 py-1.5 text-[12px] font-medium text-text-2 transition hover:border-accent/45 hover:text-accent-text disabled:opacity-40 sm:inline-flex"
            title="打包导出为标准 Obsidian Vault (.zip)"
          >
            <Package className="size-3.5" />
            <span className="hidden whitespace-nowrap xl:inline">{exportingVault ? "打包中…" : "导出 Vault"}</span>
          </button>
          {stageMode === "vault" && (
            <button
              type="button"
              onClick={() => setInspectorOpen((v) => !v)}
              className={cn(
                "hidden size-8 items-center justify-center rounded-[8px] border transition lg:inline-flex",
                inspectorOpen
                  ? "border-accent/45 bg-accent-soft text-accent-text"
                  : "border-border bg-card text-text-3 hover:text-text"
              )}
              title="切换右侧大纲与局部图谱面板"
            >
              <PanelRight className="size-4" />
            </button>
          )}
        </div>
      </header>

      {/* 2. Main 3-Pane Obsidian Body */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* LEFT PANE: Obsidian Folder Explorer + BM25 Search */}
        <aside className="hidden h-full w-[268px] shrink-0 flex-col border-r border-border bg-card/45 lg:flex">
          <div className="flex shrink-0 items-center gap-1 border-b border-border px-2.5 py-2">
            <button
              type="button"
              onClick={() => setLeftTab("files")}
              className={cn(
                "flex-1 rounded-md py-1 text-[11.5px] font-medium transition",
                leftTab === "files" ? "bg-surface text-text" : "text-text-3 hover:text-text-2"
              )}
            >
              文件树 ({totalDocsLabel})
            </button>
            <button
              type="button"
              onClick={() => setLeftTab("search")}
              className={cn(
                "flex-1 rounded-md py-1 text-[11.5px] font-medium transition",
                leftTab === "search" ? "bg-surface text-text" : "text-text-3 hover:text-text-2"
              )}
            >
              BM25 全文检索
            </button>
          </div>

          {leftTab === "files" ? (
            <>
              <div className="shrink-0 p-2.5">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-text-3" />
                  <input
                    value={fileFilter}
                    onChange={(e) => setFileFilter(e.target.value)}
                    placeholder="过滤文件夹与笔记…"
                    className="w-full rounded-lg border border-border bg-surface/65 py-1.5 pr-2.5 pl-8 text-[12px] text-text placeholder:text-text-3 focus:border-accent/55 focus:outline-none"
                  />
                </div>
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
                {isLoading ? (
                  <div className="py-10 text-center text-[12px] text-text-3">加载 Vault 文件树…</div>
                ) : totalDocs === 0 ? (
                  <div className="px-3 py-10 text-center text-[12px] leading-relaxed text-text-3">
                    知识库为空。点击上方「新建笔记」、导入 Markdown/HTML，或在深度投研页点击「存知识库」。
                  </div>
                ) : (
                  <div className="space-y-1">
                    {FOLDER_META.map((folder) => {
                      const items = docsByFolder[folder.id] ?? [];
                      if (items.length === 0) return null;
                      const expanded = expandedFolders[folder.id] !== false;
                      return (
                        <div key={folder.id}>
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedFolders((prev) => ({ ...prev, [folder.id]: !expanded }))
                            }
                            className="flex w-full items-center gap-1.5 rounded-md px-1.5 py-1.5 text-left text-[11.5px] font-semibold text-text-2 transition hover:bg-surface/60 hover:text-text"
                          >
                            {expanded ? (
                              <ChevronDown className="size-3.5 shrink-0 text-text-3" />
                            ) : (
                              <ChevronRight className="size-3.5 shrink-0 text-text-3" />
                            )}
                            {expanded ? (
                              <FolderOpen className="size-3.5 shrink-0 text-text-3" />
                            ) : (
                              <Folder className="size-3.5 shrink-0 text-text-3" />
                            )}
                            <span className="min-w-0 flex-1 truncate">{folder.label}</span>
                            <span className="font-mono text-[10px] text-text-3">{items.length}</span>
                          </button>
                          {expanded && (
                            <div className="mt-0.5 ml-3 space-y-0.5 border-l border-border/70 pl-2">
                              {items.map((d) => {
                                const isActive = stageMode === "vault" && activeDocId === Number(d.id);
                                return (
                                  <div
                                    key={String(d.id)}
                                    onClick={() => openDoc(d.id)}
                                    className={cn(
                                      "group flex cursor-pointer items-center justify-between gap-1.5 rounded-md px-2 py-1.5 text-[12px] transition",
                                      isActive
                                        ? "bg-accent-soft/55 font-medium text-text"
                                        : "text-text-2 hover:bg-surface/60 hover:text-text"
                                    )}
                                  >
                                    <div className="flex min-w-0 flex-1 items-center gap-1.5">
                                      <span className={cn("size-1.5 shrink-0 rounded-full", folder.dot)} />
                                      <span className="truncate" title={d.filename}>
                                        {displayStem(d.filename)}
                                      </span>
                                    </div>
                                    <button
                                      type="button"
                                      title="删除文档"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        deleteDoc.mutate(d.id, {
                                          onSuccess: () => {
                                            closeTab(Number(d.id));
                                            notify("已删除", `${displayStem(d.filename)} 已移出知识库`, "bull");
                                          },
                                          onError: (err) =>
                                            notify("删除失败", err instanceof Error ? err.message : "请重试", "bear"),
                                        });
                                      }}
                                      className="shrink-0 rounded p-0.5 text-text-3 opacity-0 transition hover:bg-bear-soft hover:text-bear group-hover:opacity-100"
                                    >
                                      <Trash2 className="size-3" />
                                    </button>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col p-2.5">
              <div className="flex gap-1.5">
                <input
                  value={bm25Query}
                  onChange={(e) => setBm25Query(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") runBm25Search();
                  }}
                  placeholder="中英混合 BM25 检索…"
                  className="min-w-0 flex-1 rounded-lg border border-border bg-surface/65 px-2.5 py-1.5 text-[12px] text-text placeholder:text-text-3 focus:border-accent/55 focus:outline-none"
                />
                <button
                  type="button"
                  disabled={!bm25Query.trim() || search.isPending}
                  onClick={runBm25Search}
                  className="rounded-lg bg-accent px-2.5 py-1.5 text-[11.5px] font-semibold text-on-accent disabled:opacity-40"
                >
                  搜
                </button>
              </div>
              <div className="mt-2.5 min-h-0 flex-1 space-y-2 overflow-y-auto">
                {bm25Hits.length === 0 ? (
                  <p className="py-8 text-center text-[11.5px] text-text-3">
                    输入关键词回车检索全库切片（同多智体 `search_rag_knowledge` 引擎）
                  </p>
                ) : (
                  bm25Hits.map((h, i) => (
                    <button
                      key={i}
                      type="button"
                      onClick={() => {
                        if (h.doc_id) openDoc(Number(h.doc_id));
                      }}
                      className="block w-full rounded-lg border border-border bg-surface/60 p-2.5 text-left text-[11.5px] transition hover:border-accent/45"
                    >
                      <div className="flex items-center justify-between gap-1 font-mono text-[10.5px]">
                        <span className="truncate font-semibold text-text">
                          {displayStem(String(h.filename ?? "doc"))}
                        </span>
                        <span className="shrink-0 text-bull">{String(h.relevance ?? "—")}</span>
                      </div>
                      <p className="mt-1 line-clamp-3 text-text-3">{String(h.content ?? "")}</p>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </aside>

        {/* CENTER PANE: Multi-Tab Reader/Editor OR Full Graph OR RAG Synth */}
        <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {stageMode === "graph" ? (
            <div className="flex min-h-0 flex-1 flex-col p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="font-display text-[15px] font-bold text-text">
                    知识网络星云图谱（点击任意文档节点直接打开）
                  </h2>
                  <p className="text-[12px] text-text-3">
                    支持拖拽节点、滚轮缩放、悬停高亮 1 跳关联网络（含 [[双向链接]]、覆盖标的与共享主题）。
                  </p>
                </div>
                {graphData?.stats && (
                  <div className="flex items-center gap-2 font-mono text-[11.5px]">
                    <span className="rounded-md border border-accent/35 bg-accent-soft/30 px-2 py-0.5 text-accent-text">
                      文档 {graphData.stats.documents}
                    </span>
                    <span className="rounded-md border border-bull/35 bg-bull-soft/20 px-2 py-0.5 text-bull">
                      标的 {graphData.stats.symbols}
                    </span>
                    <span className="rounded-md border border-border bg-surface px-2 py-0.5 text-text-2">
                      主题 {graphData.stats.concepts}
                    </span>
                  </div>
                )}
              </div>
              <div className="min-h-0 flex-1">
                {graphLoading ? (
                  <div className="flex h-[560px] items-center justify-center text-xs text-text-3">
                    正在构建力导向知识图谱…
                  </div>
                ) : (
                  <ObsidianGraphCanvas
                    graph={graphData}
                    focusDocId={activeDocId}
                    height={580}
                    onSelectDoc={(id) => openDoc(id)}
                  />
                )}
              </div>
            </div>
          ) : stageMode === "synth" ? (
            <div className="min-h-0 flex-1 overflow-y-auto p-6">
              <div className="mx-auto max-w-[780px] space-y-4 rounded-2xl border border-border bg-card p-5">
                <div className="flex items-center gap-2 font-mono text-[11.5px] font-semibold text-accent-text">
                  <Sparkles className="size-4" />
                  RAG 知识库上下文策略合成与安全审计
                </div>
                <textarea
                  rows={4}
                  value={synthPrompt}
                  onChange={(e) => setSynthPrompt(e.target.value)}
                  placeholder="描述想结合知识库研报与交易纪律生成的策略逻辑…"
                  className="w-full rounded-xl border border-border bg-surface p-3.5 text-[13px] text-text focus:border-accent focus:outline-none"
                />
                <VoltButton
                  size="md"
                  variant="primary"
                  className="w-full"
                  disabled={!synthPrompt.trim() || generate.isPending}
                  onClick={() =>
                    generate.mutate(
                      { prompt: synthPrompt.trim(), risk_level: "medium", market: market === "all" ? "crypto" : market },
                      {
                        onSuccess: (res) => {
                          setSynthResult(res);
                          notify("RAG 策略合成完成", "已完成安全规则扫描", "bull");
                        },
                        onError: (e) => notify("合成失败", e instanceof Error ? e.message : "请重试", "bear"),
                      }
                    )
                  }
                >
                  {generate.isPending ? "结合知识库合成中…" : "生成并运行安全审计"}
                </VoltButton>
                {synthResult && (
                  <div className="space-y-2 rounded-xl border border-border bg-surface p-3.5 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-text">安全扫描状态</span>
                      <span className="rounded-full bg-bull-soft px-2.5 py-0.5 font-mono text-[11px] font-semibold text-bull">
                        {String(synthResult.safety_status ?? "CHECKED")}
                      </span>
                    </div>
                    {synthResult.explanation != null && (
                      <p className="text-text-2">{String(synthResult.explanation)}</p>
                    )}
                    <pre className="max-h-[300px] overflow-auto rounded-lg border border-border bg-card p-3 font-mono text-[11px] text-text">
                      {String(synthResult.code ?? "")}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          ) : (
            /* ═══ VAULT MULTI-TAB STAGE ═══ */
            <>
              {/* Obsidian Multi-Tab Strip */}
              <div className="flex h-[38px] shrink-0 items-center gap-0.5 overflow-x-auto border-b border-border bg-surface/50 px-2">
                {openTabIds.map((tid) => {
                  const d = docMap.get(tid);
                  const active = activeDocId === tid;
                  return (
                    <div
                      key={tid}
                      onClick={() => setActiveDocId(tid)}
                      className={cn(
                        "group flex h-[30px] max-w-[200px] shrink-0 cursor-pointer items-center gap-1.5 rounded-t-lg border border-b-0 px-2.5 text-[12px] transition",
                        active
                          ? "border-border bg-bg font-semibold text-text"
                          : "border-transparent bg-transparent text-text-3 hover:bg-surface hover:text-text-2"
                      )}
                    >
                      <FileText className="size-3 shrink-0 opacity-70" />
                      <span className="truncate">{d ? displayStem(d.filename) : `#${tid}`}</span>
                      {active && isDirty && <span className="size-1.5 shrink-0 rounded-full bg-warn" title="未保存更改" />}
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          closeTab(tid);
                        }}
                        className="ml-0.5 rounded p-0.5 opacity-60 hover:bg-surface hover:opacity-100"
                        aria-label="关闭标签页"
                      >
                        <X className="size-3" />
                      </button>
                    </div>
                  );
                })}
                <button
                  type="button"
                  onClick={() => setNewNoteOpen(true)}
                  className="ml-1 inline-flex size-6 shrink-0 items-center justify-center rounded-md text-text-3 hover:bg-surface hover:text-text"
                  title="新建笔记"
                >
                  <FilePlus2 className="size-3.5" />
                </button>
              </div>

              {/* Inline New Note Drawer */}
              {newNoteOpen && (
                <div className="shrink-0 space-y-2.5 border-b border-accent/35 bg-card p-4">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11.5px] font-semibold text-accent-text">
                      新建 Vault 笔记（支持 Markdown 与 [[双向链接]]）
                    </span>
                    <div className="flex items-center gap-2">
                      <select
                        value={newCategory}
                        onChange={(e) => setNewCategory(e.target.value)}
                        className="rounded-lg border border-border bg-surface px-2 py-1 text-[11.5px] text-text"
                      >
                        {NOTE_CATEGORIES.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => setNewNoteOpen(false)}
                        className="rounded p-1 text-text-3 hover:text-text"
                      >
                        <X className="size-4" />
                      </button>
                    </div>
                  </div>
                  <input
                    value={newTitle}
                    onChange={(e) => setNewTitle(e.target.value)}
                    placeholder="笔记标题，例如：A股小盘放量回踩纪律"
                    className="w-full rounded-lg border border-border bg-surface px-3 py-1.5 text-[13px] text-text focus:border-accent focus:outline-none"
                  />
                  <textarea
                    rows={4}
                    value={newContent}
                    onChange={(e) => setNewContent(e.target.value)}
                    placeholder="写下你的逻辑、复盘或引用已有研报（如 [[300750.SZ]]）…"
                    className="w-full rounded-lg border border-border bg-surface p-2.5 font-mono text-[12.5px] text-text focus:border-accent focus:outline-none"
                  />
                  <div className="flex justify-end gap-2">
                    <VoltButton size="sm" variant="secondary" onClick={() => setNewNoteOpen(false)}>
                      取消
                    </VoltButton>
                    <VoltButton
                      size="sm"
                      variant="primary"
                      disabled={!newTitle.trim() || newContent.trim().length < 5 || createNote.isPending}
                      onClick={() =>
                        createNote.mutate(
                          { title: newTitle.trim(), content: newContent.trim(), category: newCategory },
                          {
                            onSuccess: (res) => {
                              notify("笔记已存入 Vault", "已建好 BM25 索引并挂载至双链图谱", "bull");
                              setNewTitle("");
                              setNewContent("");
                              setNewNoteOpen(false);
                              if (res.doc_id) openDoc(Number(res.doc_id));
                            },
                            onError: (e) => notify("创建失败", e instanceof Error ? e.message : "请重试", "bear"),
                          }
                        )
                      }
                    >
                      {createNote.isPending ? "保存中…" : "创建并打开"}
                    </VoltButton>
                  </div>
                </div>
              )}

              {/* Active Document Workspace */}
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                {!activeDocId ? (
                  <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
                    <EmptyState
                      icon={<BookOpen />}
                      title="打开一篇研报或新建笔记"
                      description="按 ⌘O 快速搜索并跳转，或在文件树中选择文档；所有归档研报均支持同页样式 HTML 与 Markdown 双视图。"
                    />
                  </div>
                ) : detailLoading ? (
                  <div className="flex flex-1 items-center justify-center text-xs text-text-3">
                    正在加载文档与双向链接…
                  </div>
                ) : docDetail ? (
                  <>
                    {/* Document Action Toolbar */}
                    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border bg-card/35 px-4 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {docViewMode === "edit" ? (
                            <input
                              value={editTitle}
                              onChange={(e) => {
                                setEditTitle(e.target.value);
                                setIsDirty(true);
                              }}
                              className="min-w-[200px] flex-1 rounded-md border border-border bg-surface px-2 py-0.5 font-display text-[15px] font-bold text-text focus:border-accent focus:outline-none"
                            />
                          ) : (
                            <h2 className="truncate font-display text-[15.5px] font-bold text-text">
                              {displayStem(docDetail.filename)}
                            </h2>
                          )}
                          {docDetail.is_research_report && (
                            <span className="shrink-0 rounded-full border border-accent/40 bg-accent-soft px-2 py-0.5 font-mono text-[10px] font-semibold text-accent-text">
                              研报归档
                            </span>
                          )}
                          {docDetail.source_run_id != null && (
                            <button
                              type="button"
                              onClick={() => navigate(`/research?runId=${docDetail.source_run_id}`)}
                              className="inline-flex shrink-0 items-center gap-0.5 font-mono text-[11px] text-accent-text hover:underline"
                            >
                              原研报 #{docDetail.source_run_id}
                              <ArrowUpRight className="size-3" />
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 text-[11.5px]">
                          <button
                            type="button"
                            onClick={() => setDocViewMode("html")}
                            className={cn(
                              "inline-flex items-center gap-1 rounded-md px-2 py-1 transition",
                              docViewMode === "html" ? "bg-card font-semibold text-text" : "text-text-3 hover:text-text"
                            )}
                          >
                            <FileCode2 className="size-3" />
                            HTML 研报
                          </button>
                          <button
                            type="button"
                            onClick={() => setDocViewMode("edit")}
                            className={cn(
                              "inline-flex items-center gap-1 rounded-md px-2 py-1 transition",
                              docViewMode === "edit" ? "bg-card font-semibold text-text" : "text-text-3 hover:text-text"
                            )}
                          >
                            <Edit3 className="size-3" />
                            Markdown 编辑
                          </button>
                          <button
                            type="button"
                            onClick={() => setDocViewMode("chunks")}
                            className={cn(
                              "rounded-md px-2 py-1 transition",
                              docViewMode === "chunks" ? "bg-card font-semibold text-text" : "text-text-3 hover:text-text"
                            )}
                          >
                            切片 ({docDetail.chunks.length})
                          </button>
                        </div>

                        {docViewMode === "edit" && (
                          <button
                            type="button"
                            disabled={!isDirty || updateDoc.isPending}
                            onClick={() => void handleSaveEdit()}
                            className="inline-flex items-center gap-1 rounded-lg bg-accent px-2.5 py-1 text-[11.5px] font-semibold text-on-accent transition hover:bg-accent-light disabled:opacity-40"
                          >
                            <Save className="size-3" />
                            {updateDoc.isPending ? "保存中…" : "保存 (⌘S)"}
                          </button>
                        )}

                        {docViewMode === "html" && docDetail.html_content && (
                          <button
                            type="button"
                            onClick={handleOpenHtmlNewTab}
                            className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 text-[11px] text-text-2 hover:border-accent/45 hover:text-accent-text"
                            title="在新标签页全屏预览 HTML 研报"
                          >
                            <ExternalLink className="size-3" />
                            全屏
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={() => void handleCopyMarkdown()}
                          className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 text-[11px] text-text-2 hover:border-accent/45 hover:text-accent-text"
                          title="复制 Markdown"
                        >
                          {copiedMd ? <Check className="size-3 text-bull" /> : <Copy className="size-3" />}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDownloadDoc("html")}
                          className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 font-mono text-[10.5px] text-text-2 hover:border-accent/45 hover:text-accent-text"
                          title="导出独立 HTML"
                        >
                          <Download className="size-3" />
                          .html
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDownloadDoc("md")}
                          className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 font-mono text-[10.5px] text-text-2 hover:border-accent/45 hover:text-accent-text"
                          title="导出 Markdown"
                        >
                          <Download className="size-3" />
                          .md
                        </button>
                      </div>
                    </div>

                    {/* Wikilinks & Symbol Properties Strip (Obsidian Frontmatter feel) */}
                    {((docDetail.wikilinks?.length ?? 0) > 0 || docDetail.symbols.length > 0) && (
                      <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-border/70 bg-surface/25 px-4 py-2 text-[11px]">
                        {docDetail.symbols.map((sym) => (
                          <span
                            key={sym}
                            className="rounded border border-bull/35 bg-bull-soft/20 px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-bull"
                          >
                            {sym}
                          </span>
                        ))}
                        {(docDetail.wikilinks ?? []).map((wl) => (
                          <button
                            key={wl.target}
                            type="button"
                            onClick={() => {
                              if (wl.doc_id) openDoc(wl.doc_id);
                              else {
                                setNewTitle(wl.target);
                                setNewContent(`# ${wl.target}\n\n关联来源：[[${displayStem(docDetail.filename)}]]\n`);
                                setNewNoteOpen(true);
                              }
                            }}
                            className={cn(
                              "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10.5px] transition",
                              wl.doc_id
                                ? "border-accent/40 bg-accent-soft/40 text-accent-text hover:bg-accent-soft"
                                : "border-dashed border-border text-text-3 hover:border-accent/40 hover:text-text"
                            )}
                            title={wl.doc_id ? `跳转到 ${wl.filename}` : "尚未创建该笔记，点击立即创建"}
                          >
                            <Link2 className="size-2.5" />
                            [[{wl.target}]]
                          </button>
                        ))}
                      </div>
                    )}

                    {/* Main Reader / Editor Canvas */}
                    <div className="min-h-0 flex-1 overflow-hidden">
                      {docViewMode === "html" ? (
                        <iframe
                          title={`HTML 预览 - ${docDetail.filename}`}
                          srcDoc={docDetail.html_content || "<p>暂无 HTML 预览内容</p>"}
                          sandbox="allow-same-origin"
                          className="h-full w-full border-0 bg-bg"
                        />
                      ) : docViewMode === "edit" ? (
                        <div className="relative flex h-full flex-col">
                          <div className="flex shrink-0 items-center justify-between border-b border-border/60 bg-surface/35 px-4 py-1.5 text-[11px] text-text-3">
                            <span>
                              输入 <code className="rounded bg-card px-1 font-mono text-accent-text">[[</code> 可自动联想双向链接，按 <kbd className="rounded bg-card px-1 font-mono">⌘S</kbd> 保存并实时重建知识图谱
                            </span>
                            <span className="font-mono">{editContent.length} 字符</span>
                          </div>
                          <textarea
                            ref={editorRef}
                            value={editContent}
                            onChange={(e) => handleEditorChange(e.target.value, e.target.selectionStart)}
                            className="min-h-0 flex-1 resize-none bg-bg px-6 py-5 font-mono text-[13px] leading-[1.85] text-text focus:outline-none"
                            placeholder="使用 Markdown 编写笔记，支持 [[双向链接]] 与 #标签…"
                          />
                          {wikiSuggest && wikiCandidates.length > 0 && (
                            <div className="absolute bottom-4 left-6 z-20 w-80 rounded-xl border border-accent/45 bg-popover p-1.5 shadow-modal">
                              <div className="px-2 py-1 font-mono text-[10px] text-accent-text">
                                插入双向链接 [[…]]
                              </div>
                              {wikiCandidates.map((cand) => {
                                const stem = displayStem(cand.filename);
                                return (
                                  <button
                                    key={String(cand.id)}
                                    type="button"
                                    onClick={() => insertWikilink(stem)}
                                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] text-text transition hover:bg-accent-soft/50"
                                  >
                                    <span className="truncate">{stem}</span>
                                    <span className="shrink-0 font-mono text-[10px] text-text-3">
                                      {inferFolder(cand)}
                                    </span>
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className="h-full space-y-2.5 overflow-y-auto p-4">
                          {docDetail.chunks.map((ch) => (
                            <div key={ch.id} className="rounded-xl border border-border bg-card/70 p-3.5 text-xs">
                              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1 font-mono text-[10.5px] text-text-3">
                                <span className="font-semibold text-accent-text">切片 #{ch.chunk_index + 1}</span>
                                <div className="flex flex-wrap gap-1">
                                  {ch.keywords.slice(0, 6).map((kw) => (
                                    <span key={kw} className="rounded bg-surface px-1.5 py-0.5 text-[10px] text-text-2">
                                      #{kw}
                                    </span>
                                  ))}
                                </div>
                              </div>
                              <p className="whitespace-pre-wrap leading-[1.7] text-text-2">{ch.content}</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </>
                ) : null}
              </div>
            </>
          )}
        </main>

        {/* RIGHT PANE: Obsidian Local Graph + Outline + Backlinks Inspector */}
        {stageMode === "vault" && inspectorOpen && (
          <aside className="hidden h-full w-[292px] shrink-0 flex-col overflow-y-auto border-l border-border bg-card/45 p-3.5 lg:flex">
            <div className="space-y-4">
              {/* Local Graph */}
              <section className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold text-text-2">
                    <Network className="size-3.5 text-accent-text" />
                    局部图谱 (Local Graph)
                  </span>
                  <button
                    type="button"
                    onClick={() => setStageMode("graph")}
                    className="inline-flex min-h-[24px] items-center px-1 font-mono text-[10.5px] text-accent-text hover:underline"
                  >
                    全图 →
                  </button>
                </div>
                <ObsidianGraphCanvas
                  graph={graphData}
                  focusDocId={activeDocId}
                  compact
                  height={210}
                  onSelectDoc={(id) => openDoc(id)}
                />
              </section>

              {/* Markdown Outline */}
              {docDetail && (docDetail.outline?.length ?? 0) > 0 && (
                <section className="space-y-1.5 border-t border-border pt-3">
                  <div className="inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold text-text-2">
                    <ListTree className="size-3.5 text-accent-text" />
                    文档大纲 ({docDetail.outline!.length})
                  </div>
                  <div className="max-h-[180px] space-y-0.5 overflow-y-auto pr-1 text-[12px]">
                    {docDetail.outline!.map((h, i) => (
                      <div
                        key={i}
                        style={{ paddingLeft: `${(h.level - 1) * 10}px` }}
                        className="truncate rounded py-0.5 text-text-2"
                        title={h.text}
                      >
                        <span className="mr-1 font-mono text-[10px] text-text-3">{"#".repeat(h.level)}</span>
                        {h.text}
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* Backlinks */}
              {docDetail && (
                <section className="space-y-2 border-t border-border pt-3">
                  <div className="inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold text-text-2">
                    <Link2 className="size-3.5 text-bull" />
                    反向链接 ({docDetail.backlinks?.length ?? 0})
                  </div>
                  {(docDetail.backlinks?.length ?? 0) === 0 ? (
                    <p className="text-[11.5px] leading-relaxed text-text-3">
                      暂无其他笔记通过 <code className="font-mono">[[{displayStem(docDetail.filename)}]]</code> 引用本文。
                    </p>
                  ) : (
                    <div className="space-y-1.5">
                      {docDetail.backlinks!.map((bl) => (
                        <button
                          key={bl.id}
                          type="button"
                          onClick={() => openDoc(bl.id)}
                          className="block w-full rounded-lg border border-border bg-surface/65 p-2 text-left transition hover:border-accent/45"
                        >
                          <div className="truncate text-[12px] font-medium text-text">
                            {displayStem(bl.filename)}
                          </div>
                          <p className="mt-0.5 line-clamp-2 text-[11px] text-text-3">{bl.excerpt}</p>
                        </button>
                      ))}
                    </div>
                  )}
                </section>
              )}

              {/* Related Documents & Keywords */}
              {docDetail && docDetail.related_documents.length > 0 && (
                <section className="space-y-2 border-t border-border pt-3">
                  <div className="inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold text-text-2">
                    <Hash className="size-3.5 text-warn" />
                    相似与关联 ({docDetail.related_documents.length})
                  </div>
                  <div className="space-y-1.5">
                    {docDetail.related_documents.map((rel) => (
                      <button
                        key={rel.id}
                        type="button"
                        onClick={() => openDoc(rel.id)}
                        className="block w-full rounded-lg border border-border bg-surface/55 px-2.5 py-2 text-left transition hover:border-accent/45"
                      >
                        <div className="truncate text-[12px] font-medium text-text">
                          {displayStem(rel.filename)}
                        </div>
                        <div className="mt-0.5 truncate font-mono text-[10px] text-text-3">
                          {[...rel.shared_symbols, ...rel.shared_keywords].slice(0, 3).join(" · ")}
                        </div>
                      </button>
                    ))}
                  </div>
                </section>
              )}
            </div>
          </aside>
        )}
      </div>

      {/* 3. Obsidian Cmd+O Quick Switcher Modal */}
      {switcherOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/55 pt-[14vh] backdrop-blur-[2px]"
          onClick={() => setSwitcherOpen(false)}
        >
          <div
            ref={switcherRef}
            role="dialog"
            aria-modal="true"
            aria-label="知识库快速切换"
            tabIndex={-1}
            className="w-full max-w-[540px] overflow-hidden rounded-2xl border border-border-hover bg-popover shadow-modal"
            onClick={(e) => e.stopPropagation()}
          >
            <Command className="w-full">
              <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
                <Search className="size-4 text-text-3" />
                <Command.Input
                  autoFocus
                  placeholder="快速切换知识库文档、研报或执行 Vault 命令…"
                  className="w-full bg-transparent text-[13.5px] text-text placeholder:text-text-3 focus:outline-none"
                />
                <kbd className="rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] text-text-3">
                  ESC
                </kbd>
              </div>
              <Command.List className="max-h-[340px] overflow-y-auto p-2">
                <Command.Empty className="py-8 text-center text-[12.5px] text-text-3">
                  未找到匹配的文档
                </Command.Empty>
                <Command.Group heading="文档与研报" className="text-[11px] font-semibold text-text-3">
                  {(docs ?? []).map((d) => (
                    <Command.Item
                      key={String(d.id)}
                      value={`${d.filename} ${displayStem(d.filename)} ${d.preview ?? ""}`}
                      onSelect={() => {
                        openDoc(d.id);
                        setSwitcherOpen(false);
                      }}
                      className="flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-[13px] text-text aria-selected:bg-accent-soft aria-selected:text-accent-text"
                    >
                      <span className="truncate">{displayStem(d.filename)}</span>
                      <span className="shrink-0 font-mono text-[10.5px] text-text-3">{inferFolder(d)}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
                <Command.Group heading="快捷动作" className="mt-2 text-[11px] font-semibold text-text-3">
                  <Command.Item
                    value="新建笔记 new note"
                    onSelect={() => {
                      setNewNoteOpen(true);
                      setStageMode("vault");
                      setSwitcherOpen(false);
                    }}
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-text aria-selected:bg-accent-soft"
                  >
                    <FilePlus2 className="size-3.5" /> 新建 Vault 笔记
                  </Command.Item>
                  <Command.Item
                    value="打开星云图谱 graph view"
                    onSelect={() => {
                      setStageMode("graph");
                      setSwitcherOpen(false);
                    }}
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-text aria-selected:bg-accent-soft"
                  >
                    <Network className="size-3.5" /> 打开星云图谱 (Graph View)
                  </Command.Item>
                  <Command.Item
                    value="导出 Obsidian Vault zip"
                    onSelect={() => {
                      setSwitcherOpen(false);
                      void handleExportVaultZip();
                    }}
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-text aria-selected:bg-accent-soft"
                  >
                    <Package className="size-3.5" /> 导出标准 Obsidian Vault (.zip)
                  </Command.Item>
                </Command.Group>
              </Command.List>
            </Command>
          </div>
        </div>
      )}
    </div>
  );
}
