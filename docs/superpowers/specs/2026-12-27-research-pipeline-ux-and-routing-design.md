---
title: AI Research Pipeline UX, Target Disambiguation, Market-Specific Routing & Unified Reasoning Studio
date: 2026-12-27
status: active
---

# Design Spec: Research Pipeline UX & Market-Aware Routing

## Problems Solved

1. **Fragmented Model Config vs Usage**: Users had to leave AI Research and visit Settings to change the active LLM model, with no inline model picker or visibility into models available under their PackyAPI token groups.
2. **IME Enter Misfires & Uncancellable Runs**: Pressing `Enter` while composing CJK Pinyin immediately submitted half-typed inputs (`ma`, `mag`), and in-flight runs had no cancel button or backend cancellation endpoint.
3. **Blind Regex Symbol Matching**: Prompts such as `MAGMAUSDT 代币` failed local regex matching and fell through to EastMoney suggesting `TKNQ` (`us_stock`) from the generic Chinese word `代币`. Ambiguous or off-CEX tokens need live multi-market resolution with user disambiguation before spending LLM tokens.
4. **One-Size-Fits-All Tooling & Skills**: Crypto/DEX tokens, A-shares, and US/HK equities need distinct real-time tools (DEX liquidity/FDV & perp funding/OI for crypto; valuation multiples/announcements for equities) and market-specific Skills (`crypto-dex-token`, `crypto-perp`, `a-share-t1`, `us-hk-equity`).
5. **Disconnected Reasoning Graph & Thinking Stream**: During execution, the reasoning DAG was hidden behind a separate tab instead of fusing the interactive graph with live thinking steps and auto-transitioning to the final report upon completion.

## Architecture Decisions

### 1. Inline Model Picker & Per-Run Model Override
- `LLMService.chat(..., model_override: str | None = None)` overrides the model per request without mutating stored provider config.
- `ResearchRunCreateV2` adds optional `llm_model: str | None` persisted in `runtime_config["llm_model"]`.
- New endpoints:
  - `GET /api/ai-research/v2/models` returns configured LLM providers, current default model, and live/cached discoverable models grouped by family.
  - `POST /api/ai-research/v2/default-model` updates the active provider's default model directly from the Research composer.

### 2. IME Protection & Cooperative Run Cancellation
- All Research composer inputs guard `Enter` with `isComposing` (`onCompositionStart`/`onCompositionEnd` + `e.nativeEvent.isComposing || e.keyCode === 229`).
- New endpoint `POST /api/ai-research/v2/runs/{run_id}/cancel` cancels the tracked `asyncio.Task` and sets `status = "cancelled"`, cleanly freeing the UI.

### 3. Live Multi-Market Target Disambiguation (`POST /api/ai-research/v2/resolve-target`)
- Strips generic market/asset filler words (`代币`, `加密货币`, `股票`, `美股`, etc.) before entity lookup.
- Recognizes `*USDT`/`*USDC` pairs (up to 12 chars) and market intent cues.
- Searches live registries in parallel:
  - Crypto: Binance Spot/Futures, OKX Spot, DexScreener (`api.dexscreener.com/latest/dex/search`), CoinGecko search.
  - Equities (A/HK/US): EastMoney Suggest API (`type=14`).
- Returns `exact | ambiguous | unresolved | non_ticker` with structured candidate metadata (`symbol`, `display_name`, `market`, `asset_subtype`, `exchange_or_chain`, `price_text`, `asset_meta`).
- Frontend launches immediately only on `exact` or `non_ticker`; otherwise opens an interactive Disambiguation Modal for explicit user confirmation.

### 4. Market-Specific Tool & Skill Routing
- Add two dedicated tools in `tool_registry.py`:
  - `get_crypto_derivatives_and_dex`: Binance/OKX perp funding + OI + mark-index basis for CEX pairs, and live DexScreener pool liquidity/FDV/24h volume/buy-sell tx counts for on-chain/DEX tokens.
  - `get_equity_fundamentals_and_flow`: EastMoney valuation multiples (PE/PB/ROE/Market Cap/YoY growth/turnover) and recent official announcements for A/HK/US equities.
- Add `specs/skills/crypto-dex-token/SKILL.md` for emerging / on-chain DEX tokens.
- `multi_agent_orchestrator.py` routes tools and skills strictly by `(market, asset_subtype, research_mode)` and emits `market_profile`, `skills_applied`, and `routed_tools` in `live_stage` and `orchestration_trace`.

### 5. Fused Live Reasoning Studio -> Auto-Transition to Report
- While `status` is `running` or `pending`, `ResearchReportShowcase` automatically displays a wide (`max-w-[1240px]`) **Unified Reasoning Studio**:
  - Top live mission header with resolved target, market/skill pills, elapsed timer, and a prominent **终止推演** button.
  - Left 7 columns: live `@xyflow/react` `AgentExecutionGraph` synchronized to backend `live_stage`.
  - Right 5 columns: fused 4-stage pipeline stepper + live tabbed stream (`实时取证与思考` / `节点详情` / `多空交锋实录`).
- Upon transition to `completed`, the view automatically switches to the editorial **研报正文** while preserving a 1-click `[ 研报正文 | 推演图谱与过程 ]` toggle.
