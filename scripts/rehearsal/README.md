# Pinned runtime rehearsal

On a disposable Linux host with local Docker, Buildx, Compose v2, Git, OpenSSL and Python 3, run:

```sh
bash scripts/rehearsal/runtime.sh
```

The runner fetches the exact public backend revision and checks that its Sales
draft fixture matches Platform's imported #188 fixture. It builds seven local
owner images from that checkout and runs the **Platform** Compose files with
those images. The upstream integration tests run unchanged, including the
synthetic seed order, supplier-only rejection, Master Data restart and restore,
broker outage, Sales-to-Inventory reservation and replay, and the synthetic
material-plan-to-Procurement handoff, terms, budget approval and explicit
purchase issuance. The budget policy fixture is taken from the same pinned
public backend revision.

The runner uses a unique project, temporary synthetic credentials, available
loopback ports and project-specific local image tags. The ports are selected
before Compose starts, so a concurrent process can still take one; retry if
Docker reports a port conflict. The exit trap removes project containers,
networks, volumes, tagged owner images and temporary files. The pinned Master
Data restore test cleans up its own separate project. Do not run this against
a shared or production daemon.

For static validation without container startup, use
`bash scripts/rehearsal/runtime.sh --check-config`. It verifies the source pin,
fixture parity and Compose models, and can use standalone Compose v2
(`docker-compose`) when the Docker CLI is absent.

The GitHub workflow runs the live rehearsal on a disposable hosted runner.
This lane tests a source-built synthetic runtime through Procurement; it does not
qualify published images, signed installation or OIDC/browser.
