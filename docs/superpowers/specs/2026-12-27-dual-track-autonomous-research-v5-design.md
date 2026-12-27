---
title: V5 Dual-Track Autonomous Multi-Agent Research Architecture
date: 2026-12-27
status: active
Supersedes: 2026-12-27-research-process-and-report-v4-design.md
---

# V5 Dual-Track Autonomous Multi-Agent Research Architecture

## 1. Problem Diagnosis (Observed on Production Run #18 & Run #19)

1. **Broken Equity Fundamentals Tool**: `get_equity_fundamentals_and_flow` referenced missing `_fetch_equity_announcements`, causing zero financial statements on A-share runs (`300750.SZ` CATL).
2. **One-Size-Fits-All Static Agent Shell**: Long-term fundamental / industry / philosophy research (`宁德时代 · 彼得·林奇 PEG`) ran the exact same 3 short-term specialists (`quant`, `news_macro`, `radar_risk`) and intraday factors (`Alpha158 RSV20`, `manipulation_radar`), lacking multi-quarter financial statements, business-line margin breakdown, brokerage consensus, company official site crawling, and autonomous investigative web research on orders, factory expansion, and sales channels.
3. **No Next-Quarter Earnings Prediction (Track A) or Root-Cause & Runway/Stabilization Verdict (Track B)**:
   - Fundamental / industry / philosophy reports need to synthesize real financials + external field intelligence (official site, orders, factories, channels, supply chain) to **forecast next-quarter earnings**.
   - Short-term trading & hot leaderboard screening need to synthesize technical structure + news/catalyst root cause + multi-bar historical K-line manipulation patterns to explicitly answer **why it moved, how much rally runway remains, and whether a sell-off has stabilized**.

## 2. Dual-Track Multi-Agent Architecture

### Track A — Fundamental & Industry Deep Research (`philosophy`, `industry_discovery`, or `long` horizon)
- **Autonomous Query Planner (Stage 0.5)**: Inspects target profile (official website URL, industry, main business) and user prompt to dynamically generate 4 bespoke investigative search queries (Orders & Customers/Channels, Factory Expansion & Capacity, Supply-Chain Pricing & Competition, Official Website / Product Releases).
- **Specialists**:
  1. `financial_analyst`: `get_financial_statements` (multi-quarter A/HK/US income, YoY/QoQ, deducted profit, gross/net margin, ROE, OCF/share, business-line revenue/margin split) + `get_brokerage_consensus` (sell-side reports + 2026E/2027E EPS/PE forecasts) + `get_equity_fundamentals_and_flow`.
  2. `field_researcher`: `web_investigate_search` (executes the planner's dynamic queries via Tavily/Bocha/Brave if configured, seamlessly backed by EastMoney Financial Full-Text Search + Google News RSS) + `fetch_company_official_site` (reads official company IR/newsroom Markdown via Jina Reader) + `get_asset_profile_and_news` + `search_rag_knowledge` (+ `scan_industry_candidates` & industry sell-side reports in `industry_discovery`).
  3. `valuation_moat`: `get_price_and_technicals` (long-term cycle/drawdown anchor) + `recall_past_decisions` + `get_sentiment_and_onchain`.
- **Dedicated V5 CIO Output**: `earnings_forecast` (`next_quarter_label`, `revenue_outlook`, `margin_outlook`, `profit_outlook`, `beat_miss_bias`, `key_leading_indicators`, `watch_triggers`).

### Track B — Tactical Short-Term & Hot Board Desk (`target_trading` short/medium, `board_screening`)
- **Autonomous Root-Cause Query Planner (Stage 0.5)**: Generates 2–3 move-attribution queries tailored to the live price change (surge catalysts / listing / short squeeze / unlock / dump / rumors).
- **Specialists**:
  1. `quant`: `get_price_and_technicals` + `get_factor_lab_scores` + `get_crypto_derivatives_and_dex` / `get_equity_fundamentals_and_flow` + `get_app_signals_and_scanner` (+ `scan_market_leaderboard` in `board_screening`).
  2. `catalyst_tracer`: `web_investigate_search` (root-cause attribution) + `get_asset_profile_and_news` + `get_realtime_news` + `get_sentiment_and_onchain`.
  3. `radar_risk`: Upgraded `get_manipulation_radar` (multi-bar historical K-line manipulation pattern scanner: historical pump-and-dump cycles, upper-wick distribution days, volume-climax spikes, post-spike drawdown stats, and current bottoming/stabilization detector) + `recall_past_decisions` + `search_rag_knowledge`.
- **Dedicated V5 CIO Output**: `momentum_diagnosis` (`move_root_cause`, `manipulation_verdict`, `lifecycle_phase`, `rally_runway`, `selloff_stabilization`, `catalyst_half_life`).

## 3. Web Search Provider Configuration

Register optional commercial web-search providers (`tavily_search`, `bocha_search`, `brave_search`) under `ProviderCategory.NEWS` in `services/providers/categories/news/` so tenants can optionally configure commercial deep-search API keys in Settings → Providers, while zero-key built-in sources (EastMoney Financial Search + Google News RSS + Jina Official Site Reader + EastMoney F10/Reports) always work out of the box.

## 4. UI Alignment

- `AgentExecutionGraph.tsx` & `AIReasoningTheater.tsx`: Dynamically display the active track's specialist nodes (Track A: 财报预测 / 草根产业调研 / 护城河估值; Track B: 量价结构 / 涨跌根因溯源 / K线识庄审计) plus planner queries & visited official sites.
- `ResearchReportShowcase.tsx`: Render Track A's **Next-Quarter Earnings Forecast Card + Multi-Quarter Financial Table + Business Breakdown + Brokerage EPS Consensus**, and Track B's **Move Root-Cause, Manipulation Audit, Rally Runway & Selloff Stabilization Card**.
