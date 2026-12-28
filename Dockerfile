# syntax=docker/dockerfile:1
# BuildKit downloads only the v0.2.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:2f7f4cfa3712514440906353290b2161e3e86b4f002536d6b99825f0b8695313 \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.2.0/dashdom-0.2.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:47b215383002dc12915124eedee29a77e06a5a6258cd338b3207bc92bbafa51f \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.2.0/dashdom-0.2.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="0.2.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
