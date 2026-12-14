# Appended to the pinned Inventory Dockerfile. Only this fixture image receives
# the scoped sample; the Inventory HTTP and relay images use the stock recipe.
FROM build AS shortage-fixture-build
COPY contracts/ /src/contracts/
COPY workspace-shortage-sale.json /src/contracts/examples/nats/sales-order-confirmed-v1.json
RUN cargo test --locked --release -p inventory --bin inventory --no-run --message-format=json \
        > /tmp/shortage-build.json \
    && binary="$(sed -n 's/.*"profile":{[^}]*"test":true[^}]*}.*"executable":"\([^"]*\)".*/\1/p' /tmp/shortage-build.json)" \
    && test -x "$binary" \
    && cp "$binary" /shortage-fixture

FROM debian:bookworm-20261104-slim@sha256:734a72b3d6142a71993b4bc580ca01d8ca687f77a2c422d96a961d3376b179bc AS shortage-fixture
COPY --from=shortage-fixture-build /shortage-fixture /usr/local/bin/shortage-fixture
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/shortage-fixture"]
