---
name: alphaloop-live-triage
description: Operational SOP for diagnosing live/paper PnL drawdown, running deployments, open positions/orders, and manipulation radar risks in AlphaLoop.
markets: [crypto, us_stock, hk_stock, a_share, all]
---
## AlphaLoop Live Desk & Drawdown Triage Protocol

1. **Synthesize Live Portfolio First**: Call `alphaloop_get_portfolio_state` and `alphaloop_list_deployments` to gather total equity, realized/unrealized PnL, open positions, pending orders, active deployments, and risk firewall lock state.
2. **Cross-Check Manipulation & Tail Risk**:
   - When a user asks why a crypto symbol spiked/dumped or whether an entry is safe, invoke `alphaloop_scan_manipulation_radar` (1h default) and report the risk score (`0-100`) and market stage clearly.
   - In Lite mode, keep the explanation concise and provide a 1-click transition to `/radar` (Pro mode) for deep K-line replay.
3. **Actionable Next Steps**:
   - If unrealized drawdown approaches `daily_loss_limit` or `max_drawdown`, proactively suggest tightening strategy `stop_loss_pct` (`alphaloop_update_deployment_params`) or pausing affected deployments (`alphaloop_toggle_deployment`).
   - Present exact numeric evidence (equity, PnL, SL/TP, lock state) with zero fabricated numbers.
