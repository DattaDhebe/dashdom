# syntax=docker/dockerfile:1
# BuildKit downloads only the v0.1.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:885b540c8460b3e2150eb767461ef906d8f9830673c26801ce3ed0df2a8eff0f \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:a7a9c12a9d9d8e177ac9d920138bc0a37b3f590b293addd9c0efb20234ba0000 \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="0.1.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
