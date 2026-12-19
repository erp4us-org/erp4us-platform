# Working in platform

Installation and operations for Not Another Business System. Business logic belongs to the services in
[core](https://github.com/notbs-org/core), shared technical libraries to
[sdk](https://github.com/notbs-org/sdk). Follow the
[project rules](https://github.com/notbs-org/core/blob/main/AGENTS.md).

- Target user: a small business that wants to self-host with as few steps as possible.
  Prefer fewer files, fewer secrets and clear error messages over more options.
- Pin third-party images by digest; generate secrets, never commit them; bind to loopback
  unless TLS is in front.
- `nabsctl`: typed errors, no panics, no `unsafe`; test in Rust where possible.

Run the checks in the [README](README.md#develop). Do not add process documents, evidence files,
per-issue docs or run logs to the repository; put that in the PR description.

## Product principles

[Manifest](https://github.com/notbs-org/.github/blob/main/MANIFESTO.md) · [Vision](https://github.com/notbs-org/.github/blob/main/VISION.md) · [English manifesto](https://github.com/notbs-org/.github/blob/main/MANIFESTO.en.md) · [English vision](https://github.com/notbs-org/.github/blob/main/VISION.en.md)

Walk through installation or recovery as the person running a small shop. Which manual step can disappear while preserving backups, access checks and explicit confirmation of destructive actions?
