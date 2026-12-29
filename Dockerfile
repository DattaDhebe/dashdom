# syntax=docker/dockerfile:1
# BuildKit downloads only the v1.2.1 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:6926486da80b18934cff471a67cdbcea3d1bb9da098f78d49de38b78b6e7ffa3 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.2.1/dashdom-1.2.1-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:fb28b3e1357f74a9975ba1f40ef56d368a9019ea3585bf9988c4b3a8fcc87345 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.2.1/dashdom-1.2.1-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="1.2.1" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
