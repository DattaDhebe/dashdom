# syntax=docker/dockerfile:1
# BuildKit downloads only the v2.1.1 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:89136791443d20ec196c90f82e804743af580bcf7a53e03630a9208f6b739c52 \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:f691a05eac1586baf7dfa895b1cb9c0ad278c32d6019bcb955228c74595eb88e \
    https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="2.1.1" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
