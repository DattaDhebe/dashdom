# syntax=docker/dockerfile:1
# BuildKit downloads only the v1.5.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:8d1bdc1438a4bb83d7c3dd712a742f8a81f6019355215ca616e47b13e532e84b \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.5.0/dashdom-1.5.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:98afc6f5a31df397c3af58c7fea383466a3e85888eb31a490ab58f27de0d69f8 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.5.0/dashdom-1.5.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="1.5.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
