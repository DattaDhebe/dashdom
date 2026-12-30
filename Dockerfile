# syntax=docker/dockerfile:1
# BuildKit downloads only the v2.1.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:683588746fee8d6e6871ac0730f436f1b452a2a82e2b004c75e91b977dc04d78 \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.1.0/dashdom-2.1.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:9f301b0900afab670b0126b46a6942ad9fd87ce6cfd4766a19c5bc828f9ee7d0 \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.1.0/dashdom-2.1.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="2.1.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
