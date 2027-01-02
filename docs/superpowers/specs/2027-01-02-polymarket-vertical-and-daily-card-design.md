# Polymarket Event-Edge Vertical & Daily Decision Card Design (P1 #4 + P1 #5)

> Status: Accepted · Date: 2027-01-02
> Parent roadmap: `2027-01-02-nautilus-first-two-layer-architecture-design.md` (Items #4 and #5, P1)

## 1. P1 #4 — Polymarket Event-Probability Edge Pipeline

### Value Proposition
Small-capital compounding works best where large institutional desks cannot deploy size: **Polymarket binary event mispricings**, where structured AI/Agent research estimates a calibrated true probability $p_{est}$ and compares it against the live CLOB order book net of spread, fees, and depth limits.

### Architecture
- **Market & Book Ingestion** (`polymarket_edge_service.py`):
  - Read-only public Gamma API (`https://gamma-api.polymarket.com/markets`) + CLOB order book (`https://clob.polymarket.com/book`) for live `yes_bid`, `yes_ask`, `yes_depth_usd`, `no_depth_usd`.
  - Fail-honest: network failures return `source_status="unavailable"`, never synthetic quotes.
- **Strict Sanitization & Deterministic Sizing**:
  - Every `EventProbabilityOpinion` passes through `size_polymarket_event_opinion()` (strips all forbidden LLM quantity/notional fields, applies net-edge floor $\ge 300\text{ bps}$, fractional-Kelly $\times$ confidence, max single-event exposure $\le 5\%$, top-of-book depth cap $\le 20\%$, and `AccountRiskFirewall`).
- **Execution Outputs**:
  1. **Paper Ledger Execution** (`POST /api/v2/polymarket/paper-execute`): records actionable tickets into `TradeJournalEntry` (`account_mode="paper"`, `market="polymarket"`) while honoring `AccountRiskFirewall`.
  2. **Nautilus Native Config**: every actionable ticket also emits a ready-to-deploy `PolymarketEventEdgeConfig` matching `nautilus_strategies/polymarket_event_edge.py`.

## 2. P1 #5 — Daily Decision Card (Zero-Friction Daily Briefing)

### Value Proposition
Provides a single high-signal-to-noise daily briefing (inspired by `daily_stock_analysis`) across Crypto, US Equities, FX, and Polymarket for Web, iOS, and 1 configured push channel (Telegram or Bark) — usable even before writing or deploying automated strategies.

### Card Sections (Zero-Honesty)
1. **Risk & Gate Pulse**: `AccountRiskFirewall` lock state, active deployments, and latest `OverfittingGateEvaluation` pass/block counts.
2. **Watchlist Market Pulse**: real-time quotes via `market_data_bus.get_quote()` for user-configured symbols; unavailable symbols report `available: false` (never fabricated zeros).
3. **Polymarket Mispricing Radar**: top ranked actionable event edges with side (YES/NO), calibrated probability vs. CLOB ask, net edge bps, and Kelly-bounded notional.
4. **Portfolio & Order Digest**: compact summary of open deployments and last 24h journal/order stats.

### Unattended Daily Dispatch
- Watchlist & schedule config persisted in `system_settings` (`daily_card.config`).
- Reuses `DailyOrderDigestScheduler` in `workstation_schedulers.py` (no new background loop), guaranteeing at-most-once dispatch per UTC+8 calendar day (`last_sent_date`) across consecutive days.
