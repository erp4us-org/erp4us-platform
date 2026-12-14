# Working in erp4us-platform

Installation and operations for erp4us. Business logic belongs to the services in
[erp4us](https://github.com/erp4us-org/erp4us), shared technical libraries to
[erp4us-sdk](https://github.com/erp4us-org/erp4us-sdk). Follow the
[project rules](https://github.com/erp4us-org/erp4us/blob/main/AGENTS.md).

- Target user: a small business that wants to self-host with as few steps as possible.
  Prefer fewer files, fewer secrets and clear error messages over more options.
- Pin third-party images by digest; generate secrets, never commit them; bind to loopback
  unless TLS is in front.
- `erpctl`: typed errors, no panics, no `unsafe`; test in Rust where possible.

Run the checks in the [README](README.md#develop). Do not add process documents, evidence files,
per-issue docs or run logs to the repository; put that in the PR description.
