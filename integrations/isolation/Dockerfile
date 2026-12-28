FROM ubuntu:24.04
COPY --chmod=0555 dashdom /usr/local/bin/dashdom
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/dashdom"]
CMD ["mcp"]
