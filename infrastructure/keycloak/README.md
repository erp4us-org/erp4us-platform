# Opt-in Keycloak login theme

`themes/erp4us-v1` is a Keycloak login theme with the ERP4US mark and, on wide
screens, a decorative process illustration. It inherits `keycloak.v2` and only
adds local CSS, SVGs and EN/DE brand titles; Keycloak supplies the templates,
translations, recovery and required-action screens. It contains no
authentication configuration.

The theme is not enabled anywhere by default. The Backend realm generator
leaves the login theme unset; adopting it in the real provider is a Backend
task (package it, select it in the realm, retest the flows with the exact
image and UI, and keep a rollback to the default theme).

The files come from the erp4us repository
([`e6cbbd1`](https://github.com/erp4us-org/erp4us/tree/e6cbbd1b7d1e3123eae76d59e3f5396799d10f54/infrastructure/keycloak/themes/erp4us-v1))
and are licensed under [Apache-2.0](../../LICENSE).

## Browser test

On a disposable Linux amd64 host with Docker Engine 28+, Node `24.22.3`,
Python 3, OpenSSL and Playwright's Chromium dependencies, from the repository
root:

```sh
(cd tests/integration/keycloak-theme && npm ci && npx --no-install playwright install chromium)
sh tests/integration/keycloak-theme.sh
```

The script builds Keycloak from
[`../preview-identity/Dockerfile`](../preview-identity/Dockerfile), starts a
fresh `theme-check` realm on `127.0.0.1:29443` with a callback on
`127.0.0.1:29444` (override with `ERP4US_THEME_PORT` and
`ERP4US_THEME_CALLBACK_PORT`), and removes its container, volumes and fixture
files afterwards. Screenshots go to
`tests/integration/keycloak-theme/test-results/`.

It checks English sign-in and local assets, rejected credentials, the S256
authorization-code redirect, German at 320 px, keyboard focus, axe, password
recovery and required password update. It does not exchange the code, send
mail or test MFA/passkeys.

[`keycloak-theme-rehearsal.yml`](../../.github/workflows/keycloak-theme-rehearsal.yml)
runs the same test on pull requests that touch the theme.
