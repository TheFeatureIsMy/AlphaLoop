# APEX 512-Perp Cold-Coin Monster Rider Engine (`apex_512_monster_4h`)

- **Date:** 2026-12-30
- **Status:** Approved for Paper Trading Deployment
- **Scope:** Backend (`backend/app/services/`, `backend/tests/`)

## 1. Motivation & Research Findings

Backtesting across all **505 Binance USDT-M altcoin perpetual contracts** over 180 days (zero survivorship bias, harsh 40bps–120bps round-trip slippage, real 1h/4h/8h historical Binance funding rates) established six crypto-native principles for catching both `+60% ~ +160%` altcoin spillover runners and `5x ~ 40x` mega-monsters (`MAGMA`, `AKE`, `LSK`, `FIGHT`, `IRYS`):

1. **Perp-Only Structural Alpha**: 66.7% of `>=10x` monsters and 57.1% of `>=3x` monsters have **no Binance Spot market** (`Perp-Only`, 161 contracts). Overweighting `Perp-Only` (`1.35x`) vs `Has-Spot` (`0.70x`) lifts 180d return and Calmar sharply without excluding legacy short squeezes.
2. **Cold-Coin Early Awakening**: Sleeping coins (`pre-ignition 7d median daily quote volume <= $8M`) breaking their 7-day high (`hi42`) on 4h close with `>=10x` quote-volume surge, `>=5x` volume multiple, `qv_4h >= $2M`, strong candle close (`cpos >= 0.65`, `r4h >= +5%`), and bullish trend alignment (`close > EMA120`, `EMA9 > EMA21 > EMA42`).
3. **24h Cumulative Volume Delta (`CVD_24h >= 0`)**: Filtering out net-selling fakeouts (`sum(2*tqv - qv)` over last 6 4h bars `< 0`) cuts trade noise by 44% (`220 -> 123`), raises WR from `15.9% -> 19.5%`, and lifts `APEX-1.5x` to `+699%` (`P1 +62% / P2 +98% / P3 +149%`, `MaxDD 36.0%`, `Calmar 19.4`, `NO-MAGMA +250%`, `NO-MAGMA&AKE +48%`, `120bps slippage +609%`).
4. **Market Sentiment Gate & Live Microstructure Shield**:
   - Pause new longs when altcoin 7-day breadth `> 50%` (late-stage overheat) or BTC `7d < -3%` / `24h < -4%`.
   - Entry funding rate `<= +0.05%` (avoids crowded retail longs).
   - Live free Binance Futures microstructure shield (`openInterestHist`, `topLongShortPositionRatio`, `globalLongShortAccountRatio`): **hard-block crowded retail traps (`global_ls > 2.0`)** and prioritize high `top_ls / global_ls >= 1.5` & `oi_24h >= +30%`.
5. **Anti-Wick Exit Architecture**:
   - Always-on `-10.5%` hard intrabar SL (enforced 24/7 by `PaperSignalService.mark_to_market`).
   - Disable intrabar trailing stop (`risk.trailing_stop = False`) and set `take_profit = 50x` so intrabar `-42% ~ -80%` shakeout wicks never prematurely close a monster.
   - **Resting Limit Sell Ladder**: `3x (15%) / 6x (25%) / 11x (25%) / 20x (20%) / 50x (10%)` via partial reduce-only closes; locks breakeven floor (`close <= entry * 1.02`) once `3x` fills.
   - **Progressive 4h Close Anti-A-Shape Trail (`ProgClimax`)**: `+35%: -28%`, `>=3x: -24%`, `>=6x: -18%`, `>=12x: -15%`.
   - **Funding-Squeeze Exhaustion (`FR_EXH`)**: above `2.8x` peak, if `min_fr <= -0.15%` and current `fr >= -0.02%` with 4h close `< EMA9`, exit immediately.
   - **40h Dud Eviction**: close stagnant positions `< +10%` peak after 10 4h bars.

## 2. Backend Design

### 2.1 Partial Reduce-Only Close in `PaperBrokerService`
- File: `backend/app/services/providers/categories/cex/paper.py`
- When `reduce_only=True` and `0 < close_notional < target.size_usdt * 0.98`:
  - Reduce `target.size_usdt` by `close_notional` (preserving `entry_price`, `stop_loss`, `take_profit`).
  - Insert a realized closed `PaperSignalPosition` tranche row (`exit_reason="ladder_partial_tp"`, `source_type=f"{target.source_type}:partial"`) with exact realized `pnl_usdt` and `pnl_pct`.
  - Full closes (`qty >= open_qty` or `close_notional >= target.size_usdt * 0.98`) preserve exact existing behavior.

### 2.2 Dedicated `ApexMonsterEngine`
- File: `backend/app/services/apex_monster_engine.py`
- Triggered from `LiveDSLStrategyRunner.evaluate_deployment` when `dsl.get("engine_profile") == "apex_512_monster_4h"`.
- **Two-Stage 512-Perp Scan** (bounded within ~5–12s per 4h close):
  1. Batch fetch Binance Futures 24h tickers (`fapi/v1/ticker/24hr`), real-time premium/funding (`fapi/v1/premiumIndex`), Spot exchangeInfo (`api/v3/exchangeInfo`, cached 6h), and `BTCUSDT` 4h klines.
  2. Compute 7-day altcoin breadth across a stratified 60-coin alt sample (cached per 4h bar).
  3. Pre-screen the 505 alt-perps (`quoteVolume >= $2M`, `priceChangePercent >= +3%`, `fundingRate <= +0.05%`) and fetch 4h klines (`limit=140`, including `tqv`) ONLY for `open_positions + top 45 pre-screened candidates`.
  4. On passing entry candidates (typically 0–4 per 4h bar), fetch Binance free 4h `OI` + `TopLS` + `GlobalLS` to block `ret_ls > 2.0` traps and rank by `Perp-Only + Scissors + OI_24h + Surge`.
- **State Persistence**: Per-position monster tracking (`peak_h`, `peak_c`, `min_fr`, `lad_done`, `be_lock`, `init_size_usdt`, `entry_ts`, `bars_held`, `last_bar_ts`) + per-symbol cooldown + latest scan summary persisted in `StrategyDeployment.sidecar_metadata["apex_state"]` (zero DB schema migrations required).

### 2.3 Canonical Preset
- File: `backend/app/services/strategy_presets.py`
- Add `CRYPTO_APEX_512_MONSTER_4H_DSL` (`key="crypto_apex_512_monster_4h"`) at balanced `1.5x` leverage, `10` slots, `-10.5%` hard SL, registered in `CRYPTO_CORE_SATELLITE_PRESETS`.

## 3. Verification Plan
- Unit tests in `backend/tests/test_apex_monster_engine.py` covering:
  - Pure indicator/entry evaluation (cold awakening, `CVD_24h >= 0` rejection, `FR <= +0.05%` rejection, `ret_ls > 2.0` retail-trap rejection, `Perp-Only` overweighting).
  - Exit engine (partial ladder `3x/6x/11x` + breakeven lock, `ProgClimax` progressive 4h close trail, `FR_EXH` funding exhaustion, `40h` dud eviction).
  - `PaperBrokerService` partial reduce-only close ledger & equity conservation.
  - End-to-end `LiveDSLStrategyRunner.evaluate_deployment` dispatch with mocked Binance HTTP feeds.
- Full existing `test_live_dsl_runner.py` & `test_paper*` regression suites.
- Deploy to production ECS via GitHub Actions and create an active APEX Paper deployment (`$1,000` budget, `1.5x`, `10` slots) running alongside Champion F.
