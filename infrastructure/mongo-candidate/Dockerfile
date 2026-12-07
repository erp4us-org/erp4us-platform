FROM registry.access.redhat.com/ubi9/ubi@sha256:0101e9eef89921460f0a0d35d32eac85f4197b184b7bf110ef49692d48ca5b90 AS publisher
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
WORKDIR /inputs
COPY publisher.sha256 /publisher.sha256
RUN --mount=type=bind,source=inputs,target=/inputs \
    sha256sum --strict -c /publisher.sha256; \
    rpmkeys --dbpath /tmp/publisher --import server-8.0.asc; \
    inventory=/payload/usr/share/mongo-candidate; \
    mkdir -p "$inventory"; \
    cp /publisher.sha256 "$inventory/"; \
    while read -r _ package; do \
        [[ "$package" == *.rpm ]] || continue; \
        rpmkeys --dbpath /tmp/publisher --checksig --verbose "$package" | tee -a "$inventory/signatures.txt"; \
        rpm --dbpath /tmp/publisher -qpl "$package" > "$inventory/$package.files"; \
        grep -E '^/usr/share/|^/usr/bin/(mongod|mongosh|mongodump|mongorestore)$' "$inventory/$package.files" \
            | sed 's|^|.|' > /tmp/retained; \
        rpm2archive < "$package" | tar -xz -C /payload --no-recursion -T /tmp/retained; \
    done < /publisher.sha256

FROM registry.access.redhat.com/ubi9/ubi-minimal@sha256:ad46a275b07f104fed21342bb7c84928d966aaf1d3dd280e384f734b6db8ad8d
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
COPY --from=publisher /payload /
COPY start.sh fixture.js /opt/mongo-candidate/
COPY payload.sha256 /usr/share/mongo-candidate/
RUN if grep -Eq '^[^:]*:[^:]*:1000:' /etc/passwd /etc/group; then exit 1; fi; \
    printf 'mongod:x:1000:1000:MongoDB fixture:/tmp:/sbin/nologin\n' >> /etc/passwd; \
    printf 'mongod:x:1000:\n' >> /etc/group; \
    install -d -m 700 -o 1000 -g 1000 /data/db; \
    rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | LC_ALL=C sort > /usr/share/mongo-candidate/base-rpms.txt; \
    sha256sum --strict -c /usr/share/mongo-candidate/payload.sha256; \
    for binary in mongod mongosh mongodump mongorestore; do \
        ldd "/usr/bin/$binary" | tee /tmp/linkage; \
        if grep -Fq 'not found' /tmp/linkage; then exit 1; fi; \
    done; \
    rm /tmp/linkage
ENV HOME=/tmp MONGOSH_DISABLE_TELEMETRY=1
USER 1000:1000
ENTRYPOINT ["/bin/bash", "/opt/mongo-candidate/start.sh"]
