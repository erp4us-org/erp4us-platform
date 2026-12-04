---
name: erp4us-infrastructure
description: Change or review Docker, Compose, CI workflows, shell tooling and dependency or deployment configuration in erp4us.
---

Required reading: [infrastructure](https://github.com/erp4us-org/erp4us/blob/main/docs/engineering/infrastructure.md) and [CI runbook](https://github.com/erp4us-org/erp4us/blob/main/docs/development/ci.md).

1. Identify the trust context, pinned toolchain, data/secrets boundary and existing jobs before adding anything.
2. Preserve required and Preview-only checks, validate workflow inputs and cache provenance, and plan rollback.
3. Run the local Compose syntax, erpctl and relevant disposable runtime rehearsal checks documented in the Platform README. For changes to the upstream producer, also follow the canonical infrastructure check.

Do not execute untrusted PR code in privileged contexts or add a parallel scanner/workflow for an existing check. Never access private infrastructure from this repository.

**Done:** native validation and appropriate hosted evidence are recorded; no deployment or repository policy changed implicitly.
