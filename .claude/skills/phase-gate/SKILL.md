---
name: phase-gate
description: Audit whether the current phase's mandatory gates are met.
disable-model-invocation: true
---
1. Reread docs/specs/PRODUCT-CONTRACT.md completely.
2. List every applicable gate (phase, C-DOD, V2, V3) with status PASS, FAIL or NOT RUN, evidence path and owner.
3. Native, offline clean-VM, installer and external audit checks are PASS only with evidence from appropriate systems.
4. Record the result in docs/progress.md. Do not advance with any mandatory gate open, except a user-approved, documented non-security scope adjustment.
