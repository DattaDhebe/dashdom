# syntax=docker/dockerfile:1
# BuildKit downloads only the v1.1.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:883ff6edb14e3d3748179abfd2a8b9bfaac9b0b6cbb085ae49ee74777d6ddd09 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.1.0/dashdom-1.1.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:d74800a1201090bc2ffbd35717b4f8eef01b6005c03dfacd482d7f94f0769cf7 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.1.0/dashdom-1.1.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="1.1.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
