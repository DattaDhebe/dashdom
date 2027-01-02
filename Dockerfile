# syntax=docker/dockerfile:1
# BuildKit downloads only the v2.2.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:3858f076e5420a667964221dbd9ee50551fae8753a3c4ea1d7a21925b1270909 \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:a1790137a82e60b651387e0bfb94b91ce395c8edf2817be13c156031de9b87be \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="2.2.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
