# syntax=docker/dockerfile:1
# BuildKit downloads only the v1.7.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:86b14efb813f79c26acc31acb5332fb4120d8f299aca4c48e50a3ec0f5c19175 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.7.0/dashdom-1.7.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:4a99e9accf8f25ea3800c31e74776c34cb105e47182ccf89248f07f9943d7282 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.7.0/dashdom-1.7.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="1.7.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
