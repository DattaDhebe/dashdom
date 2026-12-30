# syntax=docker/dockerfile:1
# BuildKit downloads only the v2.0.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:7bda3c6b9fd4cb5cdaf0c74653ffbfb3b58e05ff8e99ee7476db6e0680aba0c5 \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.0.0/dashdom-2.0.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:fe52eb7fc0d995a51ae637cfbcec4e466712e9851c794356f13915517b710e5c \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.0.0/dashdom-2.0.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="2.0.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
