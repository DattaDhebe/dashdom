# Offline worker and client checks on Linux x64

[Source](https://github.com/DattaDhebe/dashdom/commit/85e66eac7ff9fb0496274fdcb392f3e8ec319538) ·
[Ubuntu job](https://github.com/DattaDhebe/dashdom/actions/runs/52723032396/job/163173326139) ·
[Image, executable and client results](checks.json)

The container and the extracted package used the same native executable.
The [worker check](../../../integrations/cluster/deploy/check_docker.py)
verified the following conditions on the hosted runner.

- The container ran as UID and GID 65532 with networking disabled.
- The worker could read the mounted configuration and could not write it.
- A mismatched configuration digest stopped dispatch before the worker
  launched DashDOM. A matching claim launched one reader restricted to
  the configured origin. The default policy denied the reserved hostname.
  Both callers received the same failure reply.

The [v1.0.0 client replay](../../STABILITY.md#replay-the-v100-clients)
also passed the original CLI checks, 22 MCP tool schemas and 11 client
requests against the extracted executable. The Go and Java tests passed
in the same job.

This is a development build. The Docker check exercised failure handling
and local reader discovery. It did not retrieve a live page, start a
Kubernetes cluster or distribute work between hosts. See the
[deployment instructions](../../../integrations/cluster/deploy/) to repeat it.
