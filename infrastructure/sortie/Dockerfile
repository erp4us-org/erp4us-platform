FROM ghcr.io/erp4us-org/erp4us-builder-java@sha256:3136b51f2ac5a04861df7bab5b66f74e96ede4481bc082065fa18cec9a765d36 AS java
FROM rust:1.100.0-bookworm@sha256:ade39a710ef85f3506cffcfec3e8a24ba090badef1dff2fb798f71d878833fea AS rust
RUN rustup component add --toolchain 1.100.0 rustfmt clippy
FROM docker:29.5.2-cli@sha256:9ba8e32bfc35a2c7ae2feb1e3241b2778ae21dee80f4dcd31d04e1cfdea86ea2 AS docker-cli

FROM python:3.13-bookworm@sha256:24350ce1cdf71fde4eb3d42047cb2e822b461d9ec32308138e0fec7d450c4135 AS base
RUN groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash agent \
    && install -d -o 10001 -g 10001 /workspace
ENV HOME=/home/agent CI=true PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
USER 10001:10001
CMD ["/bin/bash"]

FROM base AS rust-agent
COPY --from=rust /usr/local/rustup /usr/local/rustup
COPY --from=rust /usr/local/cargo/bin /usr/local/cargo/bin
ENV PATH=/usr/local/cargo/bin:$PATH RUSTUP_HOME=/usr/local/rustup

FROM rust-agent AS backend
COPY --from=java /opt/build-jdk /opt/build-jdk
COPY --from=java /opt/apache-maven-3.9.16 /opt/apache-maven-3.9.16
ENV JAVA_HOME=/opt/build-jdk \
    PATH=/opt/build-jdk/bin:/opt/apache-maven-3.9.16/bin:$PATH

FROM rust-agent AS sdk
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker

FROM sdk AS platform
USER root
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/local/libexec/docker/cli-plugins/docker-buildx
RUN set -eu; \
    curl -fsSL --retry 3 -o /tmp/docker-compose \
        https://github.com/docker/compose/releases/download/v2.40.3/docker-compose-linux-x86_64; \
    echo 'dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372  /tmp/docker-compose' \
        | sha256sum -c -; \
    install -m 0755 /tmp/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose; \
    rm /tmp/docker-compose
USER 10001:10001

FROM base AS frontend
USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright/browsers NODE_PATH=/opt/playwright ASTRO_TELEMETRY_DISABLED=1
RUN set -eu; \
    curl -fsSL --retry 3 -o /tmp/node.tar.xz https://nodejs.org/dist/v24.22.3/node-v24.22.3-linux-x64.tar.xz; \
    echo '4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb  /tmp/node.tar.xz' \
        | sha256sum -c -; \
    tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner; \
    rm /tmp/node.tar.xz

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
    rm -f /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; \
    printf '%s\n' \
        'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261204T000000Z/ bookworm main' \
        'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261204T000000Z/ bookworm-updates main' \
        'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261204T000000Z/ bookworm-security main' \
        > /etc/apt/sources.list; \
    node /opt/playwright/playwright-core/cli.js install --with-deps chromium; \
    rm -rf /var/lib/apt/lists/*
USER 10001:10001
