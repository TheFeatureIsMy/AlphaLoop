---
title: AI Research V4 Redesign — Live Reasoning Process & Institutional Research Report
date: 2026-12-27
status: proposed
Supersedes: docs/superpowers/specs/2026-12-27-research-pipeline-ux-and-routing-design.md
---

# Design Spec: Research Process & Report V4 Redesign

## 1. Evidence-Based Diagnosis (From Live Production Run #14 `MAGMA/USDT`)

Inspecting Run #14 (`MAGMA/USDT`, `gpt-6-astra`, `79.2s`, `205,936 tokens`) exposed root defects across BOTH the **Reasoning Process** and the **Final Report**:

### Process Defects
1. **Duplicate & Polluted Evidence**:
   - `get_app_signals_and_scanner` ran twice (`[E3]` and `[E6]`) because both `quant` and `radar_risk` declare it.
   - `get_crypto_derivatives_and_dex` sorted DexScreener pools by `liquidity.usd` alone, selecting an anomalous Solana clone pool (`$495M` liquidity / `$107K` volume / 16% off-market price) instead of the genuine active pool (`SUI · magma`, `$24.6M` 24h vol).
   - `get_realtime_news` only scraped generic RSS headlines (`0` mentions of `MAGMA`), leaving every agent ignorant of what the project actually is or why it surged `+112%`.
   - `get_manipulation_radar` only queried pre-saved DB cases (`0 cases`) instead of computing a live heuristic risk score from real klines/volume-ratio/funding/DEX metrics.
   - `search_rag_knowledge` injected unrelated stock reflections into a crypto token analysis because BM25 had no relevance floor.
2. **Broken Cross-Agent Context**:
   - `radar_risk` did not receive the shared quantitative snapshot (`[E1]`), so it complained "missing price/VaR"; meanwhile `cio_judge` only received 1-line ledger summaries without detailed metrics (MACD/VaR/VWAP), causing CIO to publicly argue with its own analysts inside the user-facing report!
3. **Fragmented "Stacked" Process UI**:
   - Top 4-step bar + middle 476px ReactFlow graph with 8 hardcoded nodes (including a phantom `social` node not matching the 3 backend specialists) + bottom duplicate evidence/debate cards.

### Report Defects
1. **Compliance-Boilerplate "Perma-Hold 0%" Output**:
   - Prompts over-indexed on defensiveness, producing 600-char unformatted walls of text repeating "do not open, verify contract yourself, 0% position" instead of institutional investment insight.
2. **Missing Project / Asset Identity & Catalyst Context**:
   - No live tokenomics/project profile (CoinGecko / targeted news search) explaining *what the asset is* and *why it moved today*.
3. **Lack of Decision-Grade Visual Structure**:
   - Report rendered as 6 plain prose paragraphs without structured Scenario Matrix (Bull/Base/Bear), Visual Price Action Ladder (Stop Loss — Entry Zone — Current Price — Target), or Market-Specific Metric Dashboard (Crypto Perp/DEX vs Equity Valuation).

---

## 2. V4 Redesign Blueprint

### Part A — Redesigning the「分析过程」(Engine + Unified Live Studio)

1. **Deduplicated Shared Evidence Bus + Real-Time Project Intelligence**:
   - **Global Tool Deduplication**: One run executes each `(tool_name, canonical_args)` at most ONCE in Stage 1a, building a single clean `[E1..En]` Evidence Ledger shared across ALL specialists (eliminating duplicate `[E3]/[E6]` and cross-agent contradictions).
   - **New Targeted Asset Intelligence Tool (`get_asset_profile_and_news`)**:
     - For Crypto: queries CoinGecko coin search + detail (project description, categories, market cap, FDV, circulating/total supply, 24h rank, official links) AND targeted Google/Bing News RSS (`"{symbol} crypto"`) so agents actually know *what MAGMA is* and *why it pumped +112%*.
     - For Equities: combines EastMoney company profile/industry + targeted news/announcements search.
   - **Fix DEX Pool Ranking**: Score DexScreener pools by `exact_symbol_match` + `volume_24h` (filtering anomalous pools where `liq > 100x vol24h` or price deviates >15% from CEX mark price), prioritizing the genuine primary trading venue.
   - **Live Real-Time Manipulation & Crowding Score**: When DB has no historical manipulation case, `get_manipulation_radar` computes a deterministic live score (`0-100`) from real 24h jump, volume ratio, RSI/Z-score extremity, funding rate heat, and DEX vol/liq ratio — always outputting a concrete `risk_score` & `stage`!
   - **RAG Relevance Threshold**: Filter out BM25 hits below a minimum relevance/keyword overlap threshold so unrelated stock notes never pollute crypto runs.
   - **Full Structured Evidence Digest for CIO**: Pass structured compact metric tables (not truncated 1-line strings) to CIO so CIO never contradicts valid specialist metrics or airs internal laundry in the final report.

2. **Re-Architected Single-Canvas Live Reasoning Studio (Zero Stacked Redundancy)**:
   - **Exact 1:1 DAG Topology** matching real backend execution (dynamically built from active agents & routed tools):
     - Column 1: **实盘取证路由层** (displays actual routed tool badges & live status: e.g. `项目情报` / `量价因子` / `永续与DEX` / `实时风控雷达`)
     - Column 2: **专精研判席** (`量化结构` / `催化与基本面` / `风控与识庄` — exact 1:1 with backend `active_specialists`, zero ghost `social` node!)
     - Column 3: **多空对抗席** (`Bull 多头立论` vs `Bear 空头反证`)
     - Column 4: **CIO 投委会终裁** (outputs final structured report)
   - **Single Clean 2-Column Split Layout** (`60%` Live DAG Canvas on Left + `40%` Unified Live Stream & Node Inspector on Right — NO duplicate top progress card AND NO duplicate bottom evidence cards!):
     - Right rail has a compact live stage header + 3 clean tabs: `实时进展流` (auto-following active stage & streaming `[E#]` pills) | `节点详情` (auto-opens when clicking any DAG node) | `多空交锋`.
   - **Speed & Token Optimization**: Tighter specialist prompts + deduplicated context cut token usage by ~40% and speed up runs noticeably while raising output signal-to-noise ratio.

### Part B — Redesigning the「分析结果」(Institutional Desk Research Report)

1. **Upgrade CIO Output Schema (Backward-Compatible Extended JSON)**:
   Add structured decision fields persisted in `orchestration_trace.structured_report` (so existing DB columns stay 100% compatible):
   - `asset_overview`: 2-sentence plain-Chinese explanation of **what this asset/project is + core driver of current move**.
   - `verdict_headline`: 1 crisp editorial headline (e.g., *"单日暴涨 112% 后短线过热，等待回踩 $0.36–$0.39 确认承接再博弈趋势延续"* — zero legalistic filler!).
   - `trade_plan`: Structured numeric plan `{ bias, entry_zone, stop_loss, take_profit_1, take_profit_2, risk_reward, position_pct, timeframe_label, invalidation_rule }`.
   - `scenarios`: 3 structured scenarios (`bull` / `base` / `bear`), each with `{ label, probability_pct, trigger, target_range, action }`.
   - `key_bullets`: 3–5 crisp scannable bullet insights (`title` + `detail` with `[E#]` citations) instead of 600-character unformatted walls of text.
   - **Strict Anti-Boilerplate Prompt Rules**: Ban self-referential complaints ("专精报告与账本不符"), ban repetitive disclaimer loops, require concrete conditional levels & actionable scenarios even when rating is `Hold`!

2. **Editorial Institutional Report Layout (Scannable in 10 Seconds)**:
   - **Hero Verdict Header**: Editorial Headline + Rating Badge + Market Profile + **Asset Identity Card** (项目定位 / 赛道 / 今日核心催化).
   - **Actionable Trade Plan & Price Range Bar**: Visual horizontal price ladder plotting `止损位` — `观察入场区` — `当前现价` — `目标1 / 目标2` + structured 5-metric strip (`建议仓位` / `盈亏比 R:R` / `失效触发` / `风险等级` / `研究置信度`).
   - **Market-Specific Data Grid**:
     - Crypto: 资金费率热力指示 + 持仓量 OI + 链上主池流动性/FDV/24h量/买卖比 + RSI/Hurst/年化波动率.
     - Equity: PE-TTM / PB / ROE / 总市值 / 净利同比 / 换手率 + 技术均线结构.
   - **3-Scenario Matrix (乐观 / 基准 / 悲观)**: Clean 3-column scenario cards with probability bar, trigger condition, target zone, and concrete action.
   - **Structured Key Insights + Bull vs Bear Debate Contrast**: Crisp bulleted points with inline clickable `[E#]` citations, followed by collapsible Specialist Perspectives & Full Evidence Drawer.
