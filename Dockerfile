# syntax=docker/dockerfile:1
# BuildKit downloads only the v2.0.2 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:d30ecaecb00cf3739ffce879f597aec9309e2daa19e2667b9fff34a4c565bd89 \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.0.2/dashdom-2.0.2-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:040f6c56054be1770c1188d0c5dbe72761df5c338995e920815f96228e9f520a \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.0.2/dashdom-2.0.2-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="2.0.2" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
