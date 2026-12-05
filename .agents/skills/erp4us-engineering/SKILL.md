---
name: erp4us-engineering
description: Apply the erp4us engineering workflow before any non-trivial code, configuration or architecture change.
---

Required reading: [standards and precedence](https://github.com/erp4us-org/erp4us/blob/main/docs/engineering/README.md), [principles](https://github.com/erp4us-org/erp4us/blob/main/docs/engineering/principles.md), [contributor workflow](https://github.com/erp4us-org/erp4us/blob/main/docs/engineering/agent-workflow.md).

1. Identify the actor, desired outcome, authoritative requirement, and accepted decisions.
2. Check GitHub issues, active PRs and comparable code. Select the skills for every touched boundary.
3. Deliver the smallest complete change. Prefer the [pinned Platform development image](../../../docs/development/sortie-images.md#platform-checkout) for static and offline checks, or use the documented native fallback. Run the applicable Platform checks in AGENTS.md and candidate CI, consult upstream [checks](https://github.com/erp4us-org/erp4us/blob/main/docs/engineering/quality-gates.md), and review the diff.

Never infer acceptance from a draft or bypass a failing gate.

**Done:** the Definition of Done is satisfied; the handoff differentiates passing, blocked and not-run checks.
