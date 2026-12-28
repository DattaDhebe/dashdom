# syntax=docker/dockerfile:1
# BuildKit downloads only the v0.7.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:5a2c86307f7bd083e7d2e2ef3b1959e0ba320aa0ba2d2e5906305785815701cd \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:a180e861ce524ebaba679e8a9cf3021fa83b94f06f5afb44be9e6d8406c9f086 \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="0.7.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
