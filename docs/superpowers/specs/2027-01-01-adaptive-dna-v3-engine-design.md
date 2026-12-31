---
title: Adaptive DNA v3 Self-Growing Multi-Engine Crypto Perpetual Strategy Design
date: 2027-01-01
status: approved
---

# Adaptive DNA v3 (`adaptive_dna_v3_1h`) Design Spec

## 1. Context & Empirical Basis

Derived from full forensic analysis of 5,511 real Binance USDT-M Futures round-trip trades (2023–2026) combined with zero-lookahead chronological portfolio backtesting across **552 Binance USDT-M perpetual contracts (2024–2026)** with strict 1h continuity guards, 6-slot concurrency caps, 14bps taker round-trip / 9bps maker-TP cost assumptions, and 2026 out-of-sample stress testing:

| Variant ($10,000 start, 2x) | Trades | WR | PF | 3Y Final Equity | Max DD | Calmar | 2024 | 2025 | 2026 OOS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| V0 Static Equal-Weight | 2,386 | 47.2% | 1.02 | $121,646 | 86.6% | 12.9 | +137.3% | +625.4% | -29.3% |
| V1 + Macro Regime Router | 2,386 | 47.2% | 1.05 | $540,340 | 71.4% | 74.3 | +135.8% | +1,309.6% | +62.6% |
| V2 + Online Bandit (Shadow Freeze/Thaw) | 1,434 | 47.8% | 1.07 | $789,486 | 66.9% | 116.5 | +178.0% | +1,382.4% | +91.6% |
| **V3 Adaptive DNA v3 Full (4 Engines · 2x)** | **1,338** | **48.0%** | **1.16** | **$446,336** | **35.3%** | **123.5** | **+150.0%** | **+580.1%** | **+162.5%** |

## 2. Four-Layer Architecture

### Layer 1: Four Independent Alpha Sub-Engines (1h Closed-Bar Evaluation)
All sub-engines exclude stablecoins, Binance TradFi stock/commodity perps, and apply per-symbol 48h cooldowns + zero averaging down (`avg_down = 0`).

1. **`E1_SQZ_L` (Squeeze Ignition Long)**:
   - `qv_24h >= $30M`, `25% <= ret_24h <= 80%`, `vol_surge_4h >= 8.0`, `funding_bps <= -5.0`, `close > EMA20`, `CVD_4h >= 0`.
   - Exit: `SL = clip(2.4 * ATR%, 6.0%, 9.0%)`, `TP = clip(9.0 * ATR%, 24.0%, 34.0%)`, trail `+12% / 6%`, `max_h = 24h`.
2. **`E2_EXT_L` (Extreme Negative Funding Squeeze Long)**:
   - `qv_24h >= $30M`, `ret_24h >= 20%`, `funding_bps <= -20.0`, `RSI14 >= 60`, `close > EMA20`, `CVD_4h >= 0`.
   - Exit: same ATR-adaptive long bracket as `E1_SQZ_L`.
3. **`E3_DIST_S` (Syndicate Distribution Right-Shoulder Short)**:
   - Anti-harvest guard: `age_h > 48h` (never short new listings).
   - `qv_24h >= $30M`, `72h pump >= 75%`, `36h min funding <= -10bps` AND current funding snapping back `>= min_36h + 5bps`, `close < EMA20`, drawdown from 72h high in `[-25%, -10%]`, `CVD_4h <= -1.5%`.
   - Exit: `SL = clip(3.2 * ATR%, 9.5%, 12.5%)`, `TP = clip(11.0 * ATR%, 32.0%, 42.0%)`, trail `+16% / 7%`, `max_h = 84h`.
4. **`E4_FLOW_S` (Breakdown Active-Selling Short)**:
   - Anti-harvest & anti-squeeze guards: `age_h > 72h`, `funding_bps > -5.0`, `24h min funding > -12.0`, `ret_24h <= +12%`.
   - `qv_24h >= $20M`, `ret_4h <= -4.0%`, `close < EMA20` and `close < EMA60`, `CVD_4h <= -5.0%`, `vol_surge_4h >= 2.5`.
   - Exit: `SL = clip(2.0 * ATR%, 5.0%, 7.5%)`, `TP = clip(6.0 * ATR%, 15.0%, 22.0%)`, trail `+9% / 4.5%`, `max_h = 18h`.

### Layer 2: Live Causal Macro Regime State Machine
Computed live from Binance Futures BTC 1d klines + full-universe 24h ticker breadth (strictly closed/causal):
- **`TRANSITION`**: `|BTC 24h| >= 4.5%` OR `(alt_up10_pct >= 8% and alt_dn10_pct >= 8%)` -> scales sizing `0.50x` (`0.75x` for `E3_DIST_S`).
- **`BEAR_FLUSH`**: `BTC 7d <= -6.0%` or `alt_dn10_pct >= 10%` -> Shorts `1.25x`, Longs `0.65x`.
- **`ALT_MANIA`**: `alt_up10_pct >= 10%` -> Longs `1.25x`, `E3_DIST_S` `1.10x`, `E4_FLOW_S` `0.45x`.
- **`CALM_ROTATION`**: default balanced rotation -> `1.05x`.

### Layer 3: Online Self-Growth Bandit (Shadow Freeze & Auto-Thaw)
Persisted cleanly in `StrategyDeployment.sidecar_metadata["adaptive_dna_state"]` (zero DB migration):
- Each engine tracks its causal rolling last-20 closed returns (`engine_history`), including **virtual Shadow positions** opened & settled automatically even when an engine is frozen!
- Active engine weight: `clip(0.50 + 0.55 * rolling_pf, 0.60, 1.45)` (starts at `1.0` until 8 closed samples).
- **Auto-Freeze**: if `rolling_pf < 0.85` OR `loss_streak >= 5` -> enters Shadow Mode (`weight = 0.0`, no real orders placed, virtual signals continue simulating exits).
- **Auto-Thaw**: once trailing 10 virtual shadow trades recover `rolling_pf >= 1.15` -> automatically thaws back to `0.75x`.

### Layer 4: Anti-Peak-to-Zero Protection
- High-watermark drawdown tracking: `DD >= 8% -> 0.65x`, `DD >= 15% -> 0.45x`, resets to `1.0x` on new equity high.
- Triple-SL Cooling Lock: 3 hard stop-losses within 12h triggers a 12h global entry pause.
- Intrabar trailing stop & hard SL/TP protection via Paper MTM + per-minute runner checks (`max_h` time-exit + trailing stop ratchet).

## 3. Production Integration Points
- Core engine: `backend/app/services/adaptive_dna_v3_engine.py` (`engine_profile == "adaptive_dna_v3_1h"`).
- Runner dispatch: `backend/app/services/live_dsl_runner.py`.
- Official preset & Workshop auto-seed: `backend/app/services/strategy_presets.py`, `backend/app/services/workshop_preset_seed.py`.
- Web Studio & Deployment cards: `StrategyWorkspacePage.tsx`, `StrategyCatalogView.tsx`, `StrategyDeploymentsLiveCard.tsx`, `StrategyStudioView.tsx`, `V3RobustnessAndDeployPanel.tsx`.
- Default production Paper deployment: **`Adaptive DNA v3 · 复利爆发自进化 (1h · 4引擎 · 6槽 · 2x)`** (`$1,000` budget, 6 slots, 2.0x isolated).
