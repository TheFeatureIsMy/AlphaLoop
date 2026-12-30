---
name: alphaloop-risk-ops
description: Operational SOP for managing AlphaLoop global risk firewall rules, manual entry blocks, and emergency stop escalations with strict L3 governance.
markets: [all]
---
## AlphaLoop Risk Firewall & Emergency Operations Protocol

1. **Read Current Guardrails Before Mutating**: Always fetch current thresholds and active locks via `alphaloop_get_risk_rules` so every proposed change displays an exact `before -> after` Diff.
2. **L3 Governance & Auditability**:
   - Global risk policy updates (`alphaloop_update_risk_rules`), manual entry locks (`alphaloop_toggle_block_new_entries`), and global emergency stops (`alphaloop_trigger_emergency_stop`) are strictly **L3** operations.
   - Under `approve_all` and `balanced` permission modes, NEVER silently mutate L3 state — stage a pending Action Diff Card for explicit user approval.
   - Under `full_auto`, execute immediately and return the complete before/after audit summary.
3. **Proportional Escalation**:
   - If the user wants to stop new exposure without disrupting existing stop-loss management, prefer `alphaloop_toggle_block_new_entries(block=True)` over full emergency stop.
   - Reserve `alphaloop_trigger_emergency_stop` for urgent drawdown protection or explicit user kill-switch commands; always confirm how many active deployments were paused and whether manual block is engaged.
4. **Manual Verification**: Always link `/risk` so the operator can verify four-tier stop protection and circuit breaker telemetry directly.
