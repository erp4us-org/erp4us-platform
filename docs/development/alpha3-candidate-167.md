# Alpha.3 pull-only candidate intake

Refs [Platform #167](https://github.com/erp4us-org/erp4us-platform/issues/167) and
[Backend #387](https://github.com/erp4us-org/erp4us/issues/387).

**Freeze blocked.** Reserve `0.1.0-alpha.3-rc.1` as a draft identifier. There
is no installable Alpha.3 manifest or approved predecessor path. The current
published baseline and the newer shipment rehearsal have different runtime
inputs:

| Input | Published Alpha.2 baseline | Alpha.3 shipment rehearsal |
|---|---|---|
| Platform | [`07d771f673fc7f6eccd2c2478db603074c4ac114`](https://github.com/erp4us-org/erp4us-platform/tree/07d771f673fc7f6eccd2c2478db603074c4ac114) | [#166 merge `9c89f03f63a854f054dc38392357edbc5e8dcf87`](https://github.com/erp4us-org/erp4us-platform/pull/166); [passing source rehearsal](https://github.com/erp4us-org/erp4us-platform/actions/runs/48592217937) at PR head `613e55bcc21ffec51aa3e95ce32878eb9af785af` |
| Backend | `ca5dd67427c47979666f21918966fcad0c78661d`, SDK `c50adda337a677e90b5cada1507b8fad12b88895`; [promotion](https://github.com/erp4us-org/erp4us/actions/runs/47866696370/attempts/1) | `15d8f1a6f2807fc3da84693fff93729c76da95ec`, [main CI](https://github.com/erp4us-org/erp4us/actions/runs/48567457349) |
| Workspace | `d5d37e950403055b2d63431635e326dffb65e537`, compatibility pinned to the published Backend; [promotion](https://github.com/erp4us-org/erp4us-ui/actions/runs/48054591270/attempts/1) | `4402f4703e3ef4d61cddd5aa49635e28ed3b5878`; tested against the shipment Backend in the Platform source lane |
| Preview Keycloak | `014ce2eae7cfba52aae415027e45597f6591be14`, `ghcr.io/erp4us-org/preview-keycloak@sha256:6516ee25d7eb95cc6eaf222eace815333314d8f52ddae74fcbcaf7d6d1cd9520` | Same image, with disposable scoped actor and browser execution realms |

Use the [Alpha.2 operator record](alpha2-operator.md) for the immutable
eleven-image baseline, exact configuration hashes, trust scope and
clean-install limits. Its Backend, Keycloak and store digests come from
the [publication index](../../infrastructure/alpha/product-intake-94.json)
and [store pins](../../infrastructure/alpha/restricted-development-alpha.json);
its Workspace replacement comes from the
[Workspace intake](../../infrastructure/alpha/workspace-intake-110.json).

The [source rehearsal](../../scripts/rehearsal/README.md#scoped-automation-receiving-production-and-dispatch-over-v1-with-real-oidc)
uses separate Order, Receipt, Production and Dispatch grants and the
receipt, production and dispatch opt-in profiles. It establishes an owner
shipment and Sales reconciliation with real OIDC, including restart and
replay. It does not supply published registry digests for those owner
images or establish a single-user public demo profile.
