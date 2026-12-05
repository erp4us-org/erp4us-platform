# Opt-in Keycloak login theme candidate

`themes/erp4us-v1` pairs the ERP4US mark with a decorative process illustration
on wide screens. Mobile uses the same native form without the illustration.
The theme inherits `keycloak.v2` and adds local CSS, SVGs and the EN/DE brand
title. Keycloak supplies the templates, native translations, locale selector,
form actions, recovery and required-action screens. No UI entrypoint or
authentication configuration is part of the theme.

## Provenance and compatibility

The six theme files are unchanged from [ERP4US PR #131 at `e6cbbd1`](https://github.com/erp4us-org/erp4us/tree/e6cbbd1b7d1e3123eae76d59e3f5396799d10f54/infrastructure/keycloak/themes/erp4us-v1).
The theme, original browser harness and decorative artwork were contributed by
deedee in [`f693623`](https://github.com/erp4us-org/erp4us/commit/f69362319332200ccc36b00e5904308a97a2b610);
the ERP4US symbol also matches the [standalone UI mark at the demonstrator pin](https://github.com/erp4us-org/erp4us-ui/blob/c852d99310c256a5273e8166fcef16ce605837f2/public/brand/symbol.svg).
The imported material retains its [Apache-2.0 license](../../LICENSE).
Platform adapts the harness to run independently with only its locked
browser dependencies. Historical captures are not part of this candidate.

The [current Backend build and realm generator reviewed at `84e961d`](https://github.com/erp4us-org/erp4us/tree/84e961df58de69b873a94ce130df63568457efd0)
and the [restricted demonstrator's Backend pin](../../docs/development/restricted-demonstrator.md#inputs-and-proof)
use the same Keycloak `26.8.2` source (`e514445f9dcdabc5bdcf67cab56c1e49655de067`)
with Guava `33.8.0-jre` as [Platform's source recipe](../preview-identity/Dockerfile).
The Backend realm generator leaves the login theme unset and uses its own
public S256 client and exact UI callback. The rehearsal below uses the
[Backend's existing amd64 image pin](https://github.com/erp4us-org/erp4us/blob/84e961df58de69b873a94ce130df63568457efd0/infrastructure/preview-identity-image.json),
not the historical unpatched upstream image. Image qualification remains in
[Backend #121](https://github.com/erp4us-org/erp4us/issues/121).

## Disposable browser rehearsal

On a dedicated Linux amd64 development host, use Docker Engine 28+ with an
isolated local daemon, Node `24.22.3`, Python 3, OpenSSL and the Playwright
Chromium system dependencies. Run from the Platform checkout root:

```sh
image=$(sh tests/integration/keycloak-theme.sh --print-image)
gh attestation verify "oci://$image" --repo erp4us-org/erp4us \
  --signer-workflow erp4us-org/erp4us/.github/workflows/publish-preview-identity.yml \
  --source-ref refs/heads/main --source-digest 014ce2eae7cfba52aae415027e45597f6591be14 \
  --predicate-type https://slsa.dev/provenance/v1 --deny-self-hosted-runners
docker pull --platform linux/amd64 "$image"
(cd tests/integration/keycloak-theme && npm ci && npx --no-install playwright install chromium)
sh tests/integration/keycloak-theme.sh
```

The script starts a fresh `theme-check` realm at `127.0.0.1:29443`, with a
test callback at `127.0.0.1:29444`. Set `ERP4US_THEME_PORT` and
`ERP4US_THEME_CALLBACK_PORT` to use other free ports. The run uses generated
synthetic passwords and a disposable TLS certificate; it removes its own
container, anonymous volumes and fixture files. Only the test browser
accepts the disposable certificate. It never uses the demonstrator's
project, realm, accounts, volumes or routes.

The browser cases check desktop English sign-in and local assets, rejected
credentials and successful S256 authorization-code redirect with matching
state, German at 320 CSS pixels, keyboard focus, axe, native recovery and
return, and native required password update. New sign-in captures go to
`tests/integration/keycloak-theme/test-results/`. This does not exchange the
code, send recovery mail, complete a password change, or exercise the UI
session, MFA, passkeys, expiry or screen readers.

The [optional hosted rehearsal](../../.github/workflows/keycloak-theme-rehearsal.yml)
runs the same recipe on pull requests that touch it. It is separate from the
existing required Platform checks.

## Adoption

The Platform candidate is opt-in in the synthetic realm only. A separate
Backend-owner task is needed if the theme is adopted in the real provider:
review packaging and realm selection, retest the configured flows with the
exact image and UI, and document rollback to the previous login theme without
reseeding the realm. The [restricted demonstrator](../../docs/development/restricted-demonstrator.md)
continues to use its existing provider defaults.
