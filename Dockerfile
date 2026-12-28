# syntax=docker/dockerfile:1
# BuildKit downloads only the v0.6.0 archive for the requested Linux target.
FROM scratch AS archive-amd64
ADD --checksum=sha256:fcfa990f8d26c487c72f8147b28b5c62322714c3cd97715213368e5039533591 \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.6.0/dashdom-0.6.0-x86_64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM scratch AS archive-arm64
ADD --checksum=sha256:5043cc198f8c1889923f81884ba83e31fdbc78af4e485535ec54820eddfe5a47 \
    https://github.com/DattaDhebe/dashdom/releases/download/v0.6.0/dashdom-0.6.0-aarch64-unknown-linux-gnu.tar.gz /dashdom.tar.gz

FROM archive-${TARGETARCH} AS archive

# Unpack on the builder so cross-platform builds need no emulation.
FROM --platform=$BUILDPLATFORM ubuntu:24.04 AS unpack
ARG TARGETARCH
COPY --from=archive /dashdom.tar.gz /tmp/
RUN case "$TARGETARCH" in amd64|arm64) ;; *) exit 1 ;; esac && \
    tar -xzf /tmp/dashdom.tar.gz -C /tmp dashdom LICENSE THIRD-PARTY-NOTICES.txt

FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/DattaDhebe/dashdom" \
      org.opencontainers.image.version="0.6.0" \
      org.opencontainers.image.licenses="MIT"
COPY --from=unpack --chmod=0755 /tmp/dashdom /usr/local/bin/dashdom
COPY --from=unpack /tmp/LICENSE /tmp/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
