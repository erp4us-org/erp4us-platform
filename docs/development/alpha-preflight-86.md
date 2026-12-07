# Optional alpha preflight — 2026-12-07

Platform [#86](https://github.com/erp4us-org/erp4us-platform/issues/86)
adds the following observations to the [#84 preflight](alpha-preflight-84.md)
and its [accepted public readback](https://github.com/erp4us-org/erp4us-platform/issues/84#issuecomment-7476252370).
The result is partial producer intake and a [Registry fixture](alpha-model-profile.md).
Platform [#81](https://github.com/erp4us-org/erp4us-platform/issues/81) remains
the parent for complete product qualification.

## Registry publication and anonymous access

- The [Backend promotion attempt `47769038130/1`][attempt] succeeded in
  `verify` and `publish` on canonical `main` at
  `e9125cd1f0cc8a954e5404e45aa8009646fa2c8a`. The raw
  [publication ZIP `16037727936`][publication] matched
  `0fcd9a18034d437553de40df3db6c5b6c9f5a44c68ca0fdf540d1e32e0b29cb2` and
  its `backend-promotion.json` matched
  `f503184391d846f7ea3813432426055c508b40206cc0214f45bb28e9c90aede0`.
  The [qualification ZIP `16037382366`][qualification] matched
  `940643e7b15c63b1a82860cab22fd4aa4f59e137d282ad6ed10f5543061cda05`.
  The optional Registry role's producer revision is
  `21b1b57d5a4d6fa2bff66930161309b688ffc884`, the same Backend revision
  reviewed with Workspace and SDK in #84.
- With no credentials, the manifest challenge returned HTTP 401, the
  anonymous pull-scoped token endpoint returned 200, and manifest and
  linked config requests using that anonymous token each returned 200.
  `docker pull --platform linux/amd64` with an empty Docker client
  configuration fetched the exact reference on Engine 29.9.2. The daemon
  reused one pre-existing blob; this was not an empty image-store test.
- Readback reference:
  `ghcr.io/erp4us-org/erp4us-runtime-registry@sha256:c9d6859cf7e2ac461bc774e8ce54c78c9b56ed30c0f26d3aee64b0206de9c74b`.
  Raw direct manifest SHA-256 matches the reference. The raw linked config
  and Docker image ID match `sha256:a4a9a94f0934d909bf18db9d7f1c814921845992ec634022555cf2bc17ca8f6e`
  (`linux/amd64`). Both digests match the receipt's Registry readback.

| Ordered compressed OCI layer digests | Ordered uncompressed config diff IDs |
|---|---|
| `sha256:dd051e1b8c92ff101fa3071ab97ea4924885942f15644e01c3dc095764e863e3` | `sha256:1d7b9dd8778ebc4d9bf2f64436dd358640718cb349f5640b33bebaea4ffd62c2` |
| `sha256:70564a1d580326b1fae531bcc1b8ac05dfac3e7c4eff314c63868c7b3b972e8f` | `sha256:05e0ea6ce32e4f09ef220d504e26e874020198941e7f256faddc5a03bc2c5f0a` |
| `sha256:37c00fcb701eccc86f758e4396e05f50d663c55681b27c3136760601e2b2ace7` | `sha256:53981f846defd3103b3eade1431d4520e4a9a926981854904c3385bd5c975f9a` |

The downloaded producer provenance and SPDX statements match their hashes
in the receipt and name the exact direct manifest as their subject. They
are producer CI evidence. The producer scan references a CI-local config
ID and matches the ordered filesystem diff IDs. The promotion report
`7f807d0bd9a142ec6e231d534b171f9cb6cdb38674808e3d93933154feb256c8`
matches both the published config ID and diff IDs and has zero fixable
HIGH/CRITICAL findings.

## Fresh exact-image scan and Keycloak intake

Repeated the [unchanged scanner predicate][gate] against the two public
references with empty client credentials, Trivy `0.76.2`, and vulnerability DB
`2026-12-07T07:04:39.731363656Z` (Java DB `2026-12-07T01:00:23.190710995Z`):

```sh
trivy image --image-src remote --scanners vuln --severity HIGH,CRITICAL \
  --format json --output "$report" "$image"
jq -e '[.Results[].Vulnerabilities[]? | select((.FixedVersion // "") != "")] | length == 0' "$report"
```

| Role | Fixable HIGH/CRITICAL | Other HIGH/CRITICAL (no fixed version) | Raw report SHA-256 |
|---|---:|---|---|
| Registry | 0 | 16 HIGH, 1 CRITICAL | `207f23c28a0be198269a91d4253cc2806576ba0d463ecee31cff2908c04c061d` |
| Preview Keycloak | 0 | 1 HIGH | `8fc243f4a983e9c4bb46825c579dad22538d9712b6b7158d9d0cae7486a58b90` |

Both reports match the registry config IDs and ordered diff IDs.
For Preview Keycloak, anonymous GHCR challenge/token/manifest/config
statuses were `401/200/200/200`; empty-config Docker digest pull and readback
also succeeded (already cached). The raw manifest matches
`sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520`;
linked raw config and Docker image ID match
`sha256:aaeb343608dae2a4ebd3ea0b056bbde588c1bafc94c82405c52308c9c7dbe51e`
on `linux/amd64`. The Platform-generated SPDX inventory (`trivy image
--image-src remote --format spdx-json`) names the exact OCI digest and amd64
in its OCI package identifier; its raw SHA-256 is
`a0b91021023a99d63edf72ee67f3c980b3f1a97f536623f36af3eba7ebf33736`.
Carry it forward for independent review alongside the
[publisher provenance][identity] and [owner OIDC/scan evidence][oidc].
`gh attestation verify` also verified the public subject with the pinned
publisher workflow, revision `014ce2eae7cfba52aae415027e45597f6591be14`,
`refs/heads/main`, SLSA v1 predicate and hosted-runner policy. The raw
verification output SHA-256 is
`8a95519269fb7b4337ad607a65cd51ad5065d101b5e2d0f3d00465a3b0e5348e`.

Raw materials and the fixture log are in the assigned checkout's
`.sortie/issue-86-evidence/`. Retain the reviewed raw files by hash for the
signed-product intake. This record supplies neither a review pin nor a
product signature.

## Store and runtime blockers

Carry forward the accepted [#84 exact store recheck][stores]:

| Candidate | Exact Linux amd64 digest | Unchanged gate |
|---|---|---|
| MongoDB 8.0.38 | `sha256:872223afd9b2ea8688ed47dad8abbc1eef89d8f2ef4c4a1bebfb448f09420ae2` | 36 fixable HIGH, 1 CRITICAL |
| NATS 2.12.15 Alpine | `sha256:e01e9f09c03f60a8ded4785444ec4c5b2fd18a773b8b874daeefeff559119316` | 23 fixable HIGH |
| NATS 2.12.15 scratch | `sha256:df46ea780c940a8c2a2b0e83fa62a9939104eb323047cd03f3d7f8f2139bd706` | 11 fixable HIGH; lacks the current `wget` health probe |

The official Docker Hub 8.0 and 2.12 tag queries showed no newer patch on
their first pages. No replacement was scanned in #86; there is still no
passing compatible candidate in the reviewed evidence. Track
[MongoDB in Backend #80](https://github.com/erp4us-org/erp4us/issues/80)
and [NATS in Backend #83](https://github.com/erp4us-org/erp4us/issues/83).
Store pins and gates remain unchanged.

The isolated Compose fixture passed on Docker Engine 29.9.2 and Compose
5.6.1 and removed its assigned project with `down --volumes`. It does not
provide a complete signed install, live product OIDC/UI or owner business
readback. Full AI-on also needs an approved product namespace/ingress design
and reviewed owner support for any remote LiteLLM transport, extraction and
embedding execution.

[attempt]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/attempts/1
[publication]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/artifacts/16037727936
[qualification]: https://github.com/erp4us-org/erp4us/actions/runs/47769038130/artifacts/16037382366
[gate]: https://github.com/erp4us-org/erp4us/blob/e9125cd1f0cc8a954e5404e45aa8009646fa2c8a/.github/workflows/database-image.yml
[identity]: https://github.com/erp4us-org/erp4us/actions/runs/47141478750/attempts/1
[oidc]: https://github.com/erp4us-org/erp4us/actions/runs/47762610847/job/146441071034
[stores]: https://github.com/erp4us-org/erp4us-platform/issues/84#issuecomment-7476252370
