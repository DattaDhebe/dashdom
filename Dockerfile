# syntax=docker/dockerfile:1
# BuildKit downloads only the v1.9.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:41dba7f6324c79b6d6900c8b01592acefdb56b30ebd6f8279f0edd7128df0cae \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.9.0/dashdom-1.9.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:45ad463d0e50f4d7cd16395724ebf5c77f71aa000f60603dcf6b6e5e433ac613 \
    https://github.com/DattaDhebe/dashdom/releases/download/v1.9.0/dashdom-1.9.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="1.9.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
