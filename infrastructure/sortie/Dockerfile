FROM ghcr.io/erp4us-org/erp4us-builder-java@sha256:3136b51f2ac5a04861df7bab5b66f74e96ede4481bc082065fa18cec9a765d36 AS java
FROM rust:1.100.0-bookworm@sha256:ade39a710ef85f3506cffcfec3e8a24ba090badef1dff2fb798f71d878833fea AS rust
RUN rustup component add --toolchain 1.100.0 rustfmt clippy
FROM docker:29.10.1-cli@sha256:4e60c31615e83523afbb59773b25d055c0da9edcd5f80a4c6a6eebad49de1a25 AS docker-cli

FROM golang:1.27.4-bookworm@sha256:ce59b41415e2524ae99926fe1f37ce48ba8c194dcbd2a56a65436cdcefa2bd34 AS platform-plugins
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=mod \
    GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org

# Rebuild the official release sources until published binaries include the
# go-archive (Buildx) and x/net (Compose) security updates.
WORKDIR /src/buildx
RUN set -eu; \
    revision=334b63fe2bb0f0e89a8fd067704a0d113f57ec25; \
    curl -fsSL --retry 3 "https://codeload.github.com/docker/buildx/tar.gz/$revision" -o /tmp/buildx.tgz; \
    echo '86db4fecb0ca6ebddfbc00a28de2b922c11777168262d87687ad4d89b4d72cb4  /tmp/buildx.tgz' | sha256sum -c -; \
    tar -xzf /tmp/buildx.tgz --strip-components=1 --no-same-owner; \
    go get github.com/moby/go-archive@v0.3.3; \
    go build -trimpath -ldflags "-s -w -X github.com/docker/buildx/version.Version=v0.39.1+erp4us.1 \
        -X github.com/docker/buildx/version.Revision=$revision -X github.com/docker/buildx/version.Package=github.com/docker/buildx" \
        -o /out/bin/docker-buildx ./cmd/buildx; \
    install -Dm0644 LICENSE /out/licenses/docker-buildx/LICENSE

WORKDIR /src/compose
RUN set -eu; \
    revision=60046ef6022f64924562cb01806aaee0353ea5a1; \
    curl -fsSL --retry 3 "https://codeload.github.com/docker/compose/tar.gz/$revision" -o /tmp/compose.tgz; \
    echo '186a0cd4ba95a5a9b98f4768d86d3ea29b9e8d96ec09df0eec50f4bf6be8deaf  /tmp/compose.tgz' | sha256sum -c -; \
    tar -xzf /tmp/compose.tgz --strip-components=1 --no-same-owner; \
    go get golang.org/x/net@v0.62.0; \
    make build VERSION=v5.8.1+erp4us.1 DESTDIR=/out/bin; \
    install -Dm0644 LICENSE /out/licenses/docker-compose/LICENSE; \
    install -Dm0644 NOTICE /out/licenses/docker-compose/NOTICE

FROM debian:13.8-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS base
COPY debian.sources /etc/apt/sources.list.d/debian.sources
COPY debian-snapshot.sha256 /etc/apt/debian-snapshot.sha256
# The snapshot transports public packages over HTTP. Require both the Debian
# signature and exact InRelease hashes, including for Playwright's APT update.
RUN printf '%s\n' 'APT::Update::Error-Mode "any";' \
        'APT::Update::Post-Invoke-Success { "sha256sum -c /etc/apt/debian-snapshot.sha256"; };' \
        > /etc/apt/apt.conf.d/99development-snapshot \
    && apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends ca-certificates curl git openssl python3 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash agent \
    && install -d -o 10001 -g 10001 /workspace
ENV HOME=/home/agent CI=true PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
USER 10001:10001
CMD ["/bin/bash"]

FROM base AS rust-agent
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libssl-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo/bin /usr/local/cargo/bin
ENV PATH=/usr/local/cargo/bin:$PATH RUSTUP_HOME=/usr/local/rustup
USER 10001:10001

FROM rust-agent AS backend
COPY --from=java /opt/build-jdk /opt/build-jdk
COPY --from=java /opt/apache-maven-3.9.16 /opt/apache-maven-3.9.16
ENV JAVA_HOME=/opt/build-jdk \
    PATH=/opt/build-jdk/bin:/opt/apache-maven-3.9.16/bin:$PATH

FROM rust-agent AS sdk
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
USER root
RUN set -eu; \
    curl -fsSL --retry 3 -o /tmp/uv.tar.gz \
        https://github.com/astral-sh/uv/releases/download/0.13.13/uv-x86_64-unknown-linux-musl.tar.gz; \
    echo '926d1122d4033fc7ff0d710d65430d98fdb2fad1fd527ee7fb78ad244910a271  /tmp/uv.tar.gz' | sha256sum -c -; \
    tar -xzf /tmp/uv.tar.gz -C /usr/local/bin --strip-components=1 --no-same-owner \
        uv-x86_64-unknown-linux-musl/uv; \
    rm /tmp/uv.tar.gz
USER 10001:10001

FROM rust-agent AS platform
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=platform-plugins /out/bin/ /usr/local/libexec/docker/cli-plugins/
COPY --from=platform-plugins /out/licenses/ /usr/local/share/licenses/

FROM base AS frontend
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright/browsers NODE_PATH=/opt/playwright ASTRO_TELEMETRY_DISABLED=1
RUN set -eu; \
    apt-get update; \
    apt-get install -y --no-install-recommends xz-utils; \
    rm -rf /var/lib/apt/lists/*; \
    curl -fsSL --retry 3 -o /tmp/node.tar.xz https://nodejs.org/dist/v24.22.3/node-v24.22.3-linux-x64.tar.xz; \
    echo '4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb  /tmp/node.tar.xz' \
        | sha256sum -c -; \
    tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner \
        --exclude='*/bin/corepack' --exclude='*/lib/node_modules/corepack' --exclude='*/lib/node_modules/npm'; \
    rm /tmp/node.tar.xz; \
    curl -fsSL --retry 3 -o /tmp/npm.tgz https://registry.npmjs.org/npm/-/npm-11.21.3.tgz; \
    echo 'ee5fc68e724c4bdba38db9d96d9c661d4e736e4be7001ae44d2fbbaa52159514  /tmp/npm.tgz' | sha256sum -c -; \
    install -d /usr/local/lib/node_modules/npm; \
    tar -xzf /tmp/npm.tgz -C /usr/local/lib/node_modules/npm --strip-components=1 --no-same-owner \
        --exclude='package/node_modules/tar'; \
    rm /tmp/npm.tgz; \
    curl -fsSL --retry 3 -o /tmp/npm-tar.tgz https://registry.npmjs.org/tar/-/tar-7.5.24.tgz; \
    echo 'c6720e7bb10839d1bc01261741b12ec0e5f46d16f15f5e5691ce6bae561d85f6  /tmp/npm-tar.tgz' | sha256sum -c -; \
    install -d /usr/local/lib/node_modules/npm/node_modules/tar; \
    tar -xzf /tmp/npm-tar.tgz -C /usr/local/lib/node_modules/npm/node_modules/tar --strip-components=1 --no-same-owner; \
    rm /tmp/npm-tar.tgz

# Install the browser revision selected by the UI lockfile's playwright-core.
# Angular, Astro, Prettier and Playwright's test runner come from npm ci.
RUN set -eu; \
    curl -fsSL --retry 3 -o /tmp/playwright.tgz https://registry.npmjs.org/playwright-core/-/playwright-core-1.65.1.tgz; \
    node -e 'const fs = require("node:fs"); const crypto = require("node:crypto"); \
        const integrity = crypto.hash("sha512", fs.readFileSync("/tmp/playwright.tgz"), "base64"); \
        if (integrity !== "hqPpz7blSMPxWVdoeE1yiBSzXsKiVOd2k+kjCvmUywD2GPO2Dd9HfcWnq9NN0GHbNZDFgZ9JfBFr+X5/BLo0qw==") process.exit(1)'; \
    install -d /opt/playwright/playwright-core; \
    tar -xzf /tmp/playwright.tgz -C /opt/playwright/playwright-core --strip-components=1 --no-same-owner; \
    rm /tmp/playwright.tgz; \
    node /opt/playwright/playwright-core/cli.js install --with-deps chromium; \
    rm -rf /var/lib/apt/lists/*
USER 10001:10001
