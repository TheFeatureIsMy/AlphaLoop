# Strategy Presets Overfitting Gate Benchmark Report

> Generated: 2027-01-02 14:02 UTC · Mode: `offline_benchmark (bars=600, seed=42)`
> Summary: **12 presets evaluated** — `0` PASSED, `12` FAILED (blocked on measured metrics), `0` INSUFFICIENT_DATA (fail-closed blocked).

## Results Matrix

| Preset | Market | TF | Trades | Full SR | WF OOS SR | WF WFE | MC P(>0) | MC P95 DD | DSR (N) | PBO | Plateau | Gate | Blocking Reasons |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| `crypto_hf_3e_bandit_15m` | crypto | 15m | 319 | -9.44 | -3.62 | — | 6.2% | 46.8% | 0.001 (17) | 21.4% | 0.0% | **FAILED** | `wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, mc_prob_positive_low, mc_tail_drawdown_high, dsr_below_threshold, plateau_below_threshold` |
| `crypto_market_neutral_mom_24h` | crypto | 4h | 275 | -1.96 | -3.13 | — | 8.4% | 47.0% | 0.002 (17) | 31.4% | 0.0% | **FAILED** | `wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, mc_prob_positive_low, mc_tail_drawdown_high, dsr_below_threshold, plateau_below_threshold` |
| `crypto_macro_donchian_cta_4h` | crypto | 4h | 123 | -2.37 | 0.08 | -9.44 | 3.4% | 47.9% | 0.001 (17) | 52.9% | 0.0% | **FAILED** | `wf_oos_sharpe_low, wf_wfe_low, mc_prob_positive_low, mc_tail_drawdown_high, dsr_below_threshold, pbo_above_threshold, plateau_below_threshold` |
| `crypto_adaptive_dna_v3_1h` | crypto | 1h | 161 | -4.80 | -1.57 | — | 3.8% | 41.1% | 0.001 (17) | 4.3% | 0.0% | **FAILED** | `wf_oos_sharpe_low, wf_wfe_low, mc_prob_positive_low, mc_tail_drawdown_high, dsr_below_threshold, plateau_below_threshold` |
| `crypto_apex_512_monster_4h` | crypto | 4h | 0 | — | — | — | — | — | — | — | 0.0% | **FAILED** | `wf_insufficient_oos_trades, wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, mc_unavailable, dsr_unavailable, pbo_unavailable, plateau_below_threshold` |
| `crypto_whole_market_alpha_1h` | crypto | 1h | 0 | — | — | — | — | — | — | — | 0.0% | **FAILED** | `wf_insufficient_oos_trades, wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, mc_unavailable, dsr_unavailable, pbo_unavailable, plateau_below_threshold` |
| `crypto_core_trend_4h` | crypto | 4h | 27 | 2.62 | — | — | 93.4% | 7.3% | 0.313 (17) | 48.6% | 100.0% | **FAILED** | `wf_insufficient_oos_trades, wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, dsr_below_threshold` |
| `crypto_snowball_1h` | crypto | 1h | 4 | 0.91 | — | — | — | — | — | 71.4% | 75.0% | **FAILED** | `wf_insufficient_oos_trades, wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, mc_unavailable, dsr_unavailable, pbo_above_threshold` |
| `crypto_manip_highvol_1h` | crypto | 1h | 0 | — | — | — | — | — | — | — | 0.0% | **FAILED** | `wf_insufficient_oos_trades, wf_positive_fold_ratio_low, wf_oos_sharpe_low, wf_wfe_low, mc_unavailable, dsr_unavailable, pbo_unavailable, plateau_below_threshold` |
| `qmom_csi300` | a_share | 1d | 47 | 0.38 | -0.04 | -2.02 | 73.8% | 20.6% | 0.103 (17) | 38.6% | 100.0% | **FAILED** | `wf_oos_sharpe_low, wf_wfe_low, dsr_below_threshold` |
| `pool_rebound_ref` | a_share | 1w | 45 | 0.01 | 0.09 | -0.02 | 48.6% | 12.8% | 0.037 (17) | 15.7% | 43.8% | **FAILED** | `wf_oos_sharpe_low, wf_wfe_low, mc_prob_positive_low, dsr_below_threshold, plateau_below_threshold` |
| `regime_router_3leg` | a_share | 1w | 137 | 0.27 | 0.24 | 0.84 | 84.6% | 18.8% | 0.176 (17) | 40.0% | 100.0% | **FAILED** | `wf_oos_sharpe_low, dsr_below_threshold` |

## Acceptance Check

- Total presets audited: **12** (all 9 crypto + 3 A-share presets in `strategy_presets.py`).
- Presets blocked by hard gate: **12/12** (`12` metric failures + `0` fail-closed insufficient-data).
- Every preset evaluated with the exact same fail-closed 5-pillar policy enforced by `StrategyPromotionService` (`PAPER_RUNNING -> PAPER_PASSED`), `LiveSmallService`, and live managed deployments.
- Note: offline benchmark runs use deterministic multi-regime synthetic OHLCV (`data_source_mode="offline_benchmark"`) and are additionally rejected by production promotion (`overfitting_gate_offline_benchmark_only`) unless re-run on real historical market data.
