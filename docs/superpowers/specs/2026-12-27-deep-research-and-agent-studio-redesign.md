# Deep Research Workspace & Agent Orchestration Studio Redesign

**Date:** 2026-12-27  
**Scope:**
1. AI Research Room (`web/src/features/ai-studio/AIResearchRoomPage.tsx`, `ResearchReportShowcase.tsx`, `ReasoningProcessPanel.tsx`, `AIReasoningTheater.tsx`)
2. Agent Orchestration Studio (`web/src/features/agent-platform/AgentPlatformPage.tsx`)

## 1. Problem Diagnosis

User feedback on the previous design highlighted four core flaws:
1. **Visual fragmentation & card clutter:** Multiple stacked bordered containers, floating pills, eyebrow labels, and nested cards competed for attention on every viewport.
2. **Rigid form-submission interaction:** Research felt like filling out an admin form rather than conducting an interactive Deep Research conversation with seamless follow-up queries.
3. **Dense prose reports lacking structured visualization:** Output read as walls of text without clear magazine-grade editorial hierarchy, quantitative metric tables, visual bull/bear divergence bars, or side-by-side comparison tables for discovered candidates.
4. **Unintuitive mode discovery & heavy modal-based agent editing:** Choosing between investment-philosophy analysis, industry discovery, leaderboard screening, and target trading was buried in dense control rows; Agent Platform forced a modal popup for every single prompt or tool edit.

## 2. Target Visual & Interaction Architecture

**Mental Model:** Perplexity Finance / ChatGPT Deep Research (for AI Research Room) + Linear / OpenAI Agents Studio (for Agent Platform), fully honoring AlphaLoop's VOLT Terminal & Cyber Terminal theme tokens (`--bg`, `--card`, `--surface`, `--text`, `--accent`, `--bull`, `--bear`).

### 2.1 Craft Principles
- **Flat editorial hierarchy:** Eliminate nested cards. Use generous whitespace, `border-b border-border` hairlines, and a `max-w-[820px]` centered reading measure for reports.
- **No decorative eyebrows or emoji icons:** Headings carry their own weight; use consistent `lucide-react` icons.
- **Monospace strictly for data:** Prices, tickers, percentages, latency (`ms`), token counts, and `[E#]` evidence citations use `font-mono tnum`; Chinese headings, labels, and prose use clean sans-serif.

### 2.2 AI Research Room — Conversational Deep Research Workspace

#### Layout (2-Column Full-Height Workspace)
- **Left Thread Sidebar (`256px` collapsible on desktop):**
  - Primary `+ 新建研究` button at top (immediately switches main canvas to the clean centered New Research launcher).
  - Compact search filter + flat list of historical research threads showing symbol, 1-line title, mode dot, rating badge, and hover delete trigger.
  - Lightweight bottom footer tabs to switch into `因子实验室` or `RAG 知识库` without crowding the top header.
- **Main Stage (`flex-1`, centered reading column `max-w-[840px]`):**
  - **State A — New Research Home (Empty / `+ 新建研究`):**
    - Calm centered canvas with a single focused headline (`想研究哪只标的、产业或榜单？`).
    - 4 clean clickable **Mode Selector Tiles** (single-row 4-col grid, no heavy nested chrome):
      1. `标的交易与配置` (inline horizon toggle: 短期波段 / 中期趋势 / 中长线配置)
      2. `投资理念研判` (inline master framework selector: 巴菲特护城河 / 芒格逆向 / 林奇成长 / 达利欧周期 / 马克斯逆向 / 利弗莫尔趋势 + custom input)
      3. `产业前景挖潜力股` (industry discovery -> outputs candidate comparison table)
      4. `热门榜单短期掘金` (live active/momentum board + anti-manipulation filter)
    - One prominent, clean chat-style composer with inline model indicator, collapsible lightweight parameters popover (`K线周期 / 对抗轮次 / 深度`), and send button.
    - 3–4 crisp clickable starter prompts tailored to the active mode.
  - **State B — Active Research Thread (Live Thinking or Completed Magazine Report):**
    - **Minimal Top Action Bar:** Thread title/symbol + mode pill + segmented switch (`研报正文` | `推演图谱`) + icon actions (`存知识库`, `生成策略`, `删除`).
    - **Collapsible Real-Time Thinking Chain (`思考与实盘取证过程`):**
      - While running: expanded live timeline driven 100% by backend `runtime_config.live_stage` (`采集实盘工具` → `专精分析师并行简报` → `Bull 多头立论` → `Bear 反方质证` → `CIO 终裁`), showing live `[E#]` evidence arrivals with real latency `ms`.
      - When completed: defaults to a sleek 1-line collapsible disclosure bar (`已完成 8 次实盘取证 · 3 席专家 · 1 轮对抗 · 57.1s · 20.3k tokens`); expanding reveals real `[E#]` tool evidence, specialist briefs, and verbatim Bull vs Bear debate transcript.
    - **Magazine-Grade Report Body (Zero nested cards):**
      - **Verdict Header:** Large clear verdict headline (`增持 / 观望 / 卖出` + concise 1-sentence thesis), accompanied by a clean horizontal KPI Strip (`研究置信度` / `不确定性` / `风险等级` / `最新价` / `窗口涨跌` / `PE / ROE` when available).
      - **Data Visualization & Structured Tables:**
        - **Discovered Picks Comparison Table** (for `industry_discovery` & `board_screening`): Clean sortable-feel table (`标的 | 定位/标签 | 核心估值/涨跌 | 看多逻辑与催化 | 核心风险 | 操作`) with 1-click `深研` button per row.
        - **Quantitative Technical & Valuation Table** (for single-target runs): Structured 2-row data grid showing live price, EMA7/20/60, RSI14, volume ratio, 120d range, plus parsed fundamental metrics (`PE`, `PB`, `ROE`, `总市值`, `净利同比`, `涨跌停`).
        - **Interactive Bull vs Bear Tension Bar:** Clean dual-color horizontal balance bar + side-by-side 2-column Bull vs Bear key theses without card clutter.
      - **Editorial Sections (Clean `border-t` typography):**
        1. 核心裁决与摘要
        2. 客观事实与实盘锚点 (with clickable `[E#]` evidence badges)
        3. 操作与配置含义 (clearly distinguishing near-term execution vs long-term thesis)
        4. 风险警示与证伪条件
        5. 6 席专家观点 (clean flat accordion / horizontal selector)
    - **Sticky Bottom Follow-Up Composer:** Always available once a run completes so users can naturally ask follow-up questions on the same symbol/mode (e.g., `"如果跌破 197.66 怎么应对？"`, `"对比一下阳光电源和宁德时代的估值"`) with one keystroke.

### 2.3 Agent Platform — Linear / OpenAI Agents Studio Layout

Replace stacked stage sections + popup edit modals with a calm **Master-Detail Split Workspace**:
- **Minimal Top Bar:** Title + Engine live status dot + segmented view switcher (`角色编排` | `市场纪律 Skills` | `巡检记录`) + `+ 新建角色` & `同步标准编队`.
- **Left Pipeline Roster (`300px`):**
  - Clean grouped list by execution stage (`Stage 1 专精调研` / `Stage 2 多空对抗` / `Stage 3 CIO 终裁与巡检`).
  - Each row shows status dot, role name, stage tag, enabled tool count, and quick pause/resume toggle.
- **Right Inline Inspector Studio (`flex-1`):**
  - Directly edit the selected agent inline — zero popup modals!
  - Top bar: Role title, active/paused switch, `恢复默认`, `删除` (for custom), and `保存变更` primary CTA (highlights only when dirty).
  - Clean form sections separated by hairlines:
    - Role metadata (`模型档位`, `阶段定位`, `单轮上限`)
    - **Tool Whitelist Matrix** (10 real MCP tools with clear Chinese labels & 1-line descriptions, toggleable in one click)
    - **System Instructions Editor** (clean spacious textarea for the agent's Markdown persona & rules)
    - **Quick Live Test Strip** (enter ticker + click `立即试跑`, jumps to live task output).

## 3. Verification Plan
- `cd web && npx tsc -b && npm run test:unit && npm run build` (0 TypeScript errors, all unit tests green, clean Vite bundle).
- Live visual & interaction review + deployment to Cloudflare Pages (`https://app.novspaceai.xyz`).
