# Dashdom benchmark plan and status

## Status

No Dashdom-versus-Lightpanda performance measurements have been run. Dashdom
does not yet execute JavaScript or complete interactive form tasks, so a valid
20-task comparison cannot be run yet. No speed, memory, or throughput advantage
is claimed.

## Planned frozen workload

Create 20 deterministic tasks, four in each category:

1. Static document navigation and metadata.
2. Structured data extraction from HTML.
3. Dynamic JavaScript-rendered content.
4. Form completion with asynchronous responses.
5. Multi-step navigation and link interaction.

Use local deterministic fixtures for correctness workloads where possible;
pin and record any external pages used. Each task must have an independent
oracle and a fixed expected result. The same browser state, resource policy,
readiness condition, and output requirements must apply to both engines.

## Trial protocol

- Compare optimized builds on the same host, OS image, hardware, network, and
  fixture server.
- Pin Dashdom commit/dependencies and a stable Lightpanda release and binary
  checksum.
- Time the MCP client from first request until the complete correct result.
- Warm up both implementations before measurement; use one warm worker per
  browser in the primary trial.
- Run two independent trials. Each trial consists of 40 randomized paired
  full-suite blocks; balance which implementation runs first.
- Keep timeouts and failures in the data. A failed or incorrect task is not a
  successful low-latency sample.
- Bootstrap paired median latency ratios with 10,000 resamples of whole
  paired blocks and a recorded random seed.

## Required metrics

For each trial and task group, retain raw observations and report:

- Median and p95 end-to-end latency.
- Peak resident memory, CPU time, and successful throughput.
- Cold process startup time, separately from warm-worker task time.
- MCP response size in bytes and token estimate, with estimator/version.
- Correctness rate, timeouts, failures, retries, and cleanup results.

## Acceptance criteria

- The upper bound of the paired 95% bootstrap confidence interval for the
  median Dashdom/Lightpanda end-to-end latency ratio is at most 0.80 in both
  independent trials.
- Every required answer and action is correct for both implementations.
- No task group's p95 latency exceeds Lightpanda by more than 5%.
- Publish the commands, machine details, versions/checksums, fixture revision,
  raw sample data, bootstrap seed, and report generator.
- Any protocol, compatibility, or workload differences must be disclosed.

If requirements are not met, report the observed result without weakening the
workload or excluding failures.

