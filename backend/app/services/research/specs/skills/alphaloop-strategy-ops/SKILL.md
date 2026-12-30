---
name: alphaloop-strategy-ops
description: Operational SOP for authoring, tuning, and Paper-first deploying AlphaLoop Rule DSL v2.5 quantitative strategies via Control Plane MCP tools.
markets: [crypto, us_stock, hk_stock, a_share, all]
---
## AlphaLoop Strategy Operations Protocol

1. **Inspect Existing State First**: Before creating or tuning a strategy, inspect active deployments via `alphaloop_list_deployments` and portfolio health via `alphaloop_get_portfolio_state` to avoid duplicate symbol exposure.
2. **Rule DSL v2.5 Guardrails**:
   - Every generated strategy MUST define explicit `entry`, `exit`, and `risk` blocks with non-zero `stoploss` (default `-2.5%`, never wider than `-10%` without user override) and bounded `risk_per_trade_pct` (0.5%–3.0% recommended).
   - Match strategy style to market regime: trend-following (`ema` cross + momentum confirmation) for breakout markets; mean-reversion (`rsi` extremes) for range-bound regimes.
3. **Paper-First Deployment Discipline**:
   - New strategies default to `execution_mode="paper"` (`alphaloop_create_strategy_draft`).
   - Any live deployment parameter change or activation is classified as **L3** and MUST respect the user's `permission_mode` approval gate and `LIVE_SMALL_ENABLED` server flag.
4. **Always Provide Manual Override Path**: Direct the user to `/factory` whenever they want to visually inspect or fine-tune Rule DSL conditions or run full multi-window walk-forward robustness tests.
