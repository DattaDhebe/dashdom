# syntax=docker/dockerfile:1
# BuildKit downloads only the v1.3.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:4700e0f31250e203c3be41438a1b1311e33b2acee2d5e3de59ac7a46c6e90604 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.3.0/dashdom-1.3.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:d5cb9902d3d75d93d4b8add1983339861c8bc7bbe72de040ab61304744ed2eff \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.3.0/dashdom-1.3.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="1.3.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
