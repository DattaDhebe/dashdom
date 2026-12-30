# Use a locally available, digest-pinned Linux Python base with GNU timeout.
ARG PYTHON_IMAGE
FROM $PYTHON_IMAGE
RUN ["/usr/bin/mkdir","-p","/etc/dashdom"]
COPY --chmod=0555 target/release/dashdom /usr/local/bin/dashdom
COPY --chmod=0444 LICENSE target/release/THIRD-PARTY-NOTICES.txt /usr/share/doc/dashdom/
COPY --chmod=0444 integrations/clients/dashdom.py /opt/dashdom/clients/
COPY --chmod=0444 integrations/cluster/worker.py integrations/cluster/scheduler.py /opt/dashdom/cluster/
USER 65532:65532
# Verify the reader handshake without requesting a page.
RUN ["/usr/bin/timeout","20s","/usr/local/bin/python3","-I","-B","-c","import sys\nsys.path.insert(0, '/opt/dashdom/cluster')\nimport worker, dashdom\nwith dashdom._Stdio('/usr/local/bin/dashdom', ['--https-only', '--allow-origin', 'https://docs.example.invalid'], reader=True) as r:\n    dashdom._check_reader(r.server_info, r._catalog, worker._FIELDS)"]
ENTRYPOINT ["/usr/bin/timeout","--kill-after=1s","33s","/usr/local/bin/python3","-I","-B","/opt/dashdom/cluster/worker.py","--config","/etc/dashdom/worker.json","--binary","/usr/local/bin/dashdom"]
