# Obsidian-Style Knowledge Vault & Top-Level AI Engine Navigation Design

Date: 2026-12-28
Status: Approved

## Problem

1. **Navigation discoverability**: Both **AI 引擎** (Agent orchestration, Skills, MCP) and **知识库** (RAG archive & research notes) were buried inside `Settings -> AI Engine` sub-tabs, despite being high-frequency daily research workspaces.
2. **Knowledge Base UX**: The previous `RagWorkspacePanel` used a flat 2-column list/preview layout and a static 3-column ReactFlow card graph, lacked inline editing, multi-tab reading, `[[wikilinks]]`, backlinks, document outline, quick switcher (`Cmd+O`), and local Obsidian export.

## Design

### 1. Top-Level Sidebar Navigation (`web/src/lib/nav.ts`)
Add a dedicated **"AI 与知识"** navigation group in the left sidebar:
- **AI 引擎** (`/ai-engine`, shortcut `7`) -> `AIEnginePage` (dedicated top bar + `AgentPlatformPage`)
- **知识库** (`/knowledge`, shortcut `8`) -> `KnowledgeVaultPage` (Obsidian 3-pane Vault)
- Keep **连接与设置** (`/settings`, shortcut `9`) focused on connections, workstation preferences, service health, and platform observatory.
- Preserve backwards-compatible redirects: `/agent-platform` -> `/ai-engine`, `/settings?tab=ai-engine&sub=rag` -> `/knowledge`, `/settings?tab=ai-engine` -> `/ai-engine`.

### 2. Backend Vault Capabilities (`backend/app/routers/rag.py`)
Zero new DB migrations (reuses `KnowledgeDocument` and `KnowledgeChunk` with full PostgreSQL RLS tenant isolation):
- `PUT /api/rag/knowledge/{doc_id}`: Edit document title, folder category, and Markdown content; atomically re-chunks and rebuilds BM25 keywords.
- Enriched `GET /api/rag/knowledge/{doc_id}`: Adds `folder`, `outline` (`# / ## / ###` heading tree), `wikilinks` (`[[target]]` references), and `backlinks` (peer docs referencing this doc by title/wikilink), alongside `html_content` (page-matched VOLT report HTML) and `markdown_content`.
- Enriched `GET /api/rag/graph`: Adds explicit `doc -> doc` wikilink edges and document `folder` metadata.
- `GET /api/rag/export-vault`: Streams a standard Obsidian Vault `.zip` organized by folders with `.md` files (preserving `[[wikilinks]]`) and standalone styled `.html` copies for archived research reports.

### 3. Frontend Obsidian 3-Pane Vault (`web/src/features/knowledge/`)
- **Left Pane (File Explorer)**: Virtual folder tree (`深度研报`, `交易纪律`, `投研复盘`, `宏观笔记`, `上传资料`), instant filter, BM25 semantic search, new note / upload / sync reflections.
- **Center Pane (Multi-Tab Workspace)**: Multi-tab document bar, `HTML 研报视图` / `Markdown 编辑 (含 [[ 双向链接联想 & 实时分屏)` / `切片检查`, plus Global Graph View tab and RAG Strategy Synth modal/tab.
- **Right Pane (Inspector)**: Interactive **Local Graph** (1-hop Canvas 2D force-directed graph), Markdown **Outline (TOC)**, **Backlinks**, and related documents.
- **Global Force-Directed Graph (`ObsidianGraphCanvas.tsx`)**: Smooth Canvas 2D physics simulation with pan/zoom, drag, hover 1-hop neighborhood highlighting, type filtering, and click-to-open.
- **`Cmd+O` Quick Switcher**: `cmdk`-powered fuzzy switcher for docs, symbols, and Vault actions.
