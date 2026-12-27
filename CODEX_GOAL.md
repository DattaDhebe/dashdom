# Codex goal: build Dashdom

Build Dashdom into a usable, secure, AI-oriented browser runtime in Rust, with
an MCP server and a demonstrated performance advantage over Lightpanda on
clearly defined workloads. Treat that performance target as a hypothesis to
measure, not a result to claim in advance.

## Start by establishing facts

1. Inspect the repository, current dependency versions, relevant browser and
   MCP standards, and the current Lightpanda project and documented behavior.
   Prefer primary sources and verify that APIs and claims are current.
2. Record a concise implementation plan and identify which existing components
   can safely provide standards-compliant HTML parsing, CSS, JavaScript, TLS,
   networking, and MCP. Do not assume a Rust rewrite of every browser standard
   is necessary or feasible.
3. Keep the project buildable and tested after each milestone. Before adding a
   dependency, explain its role and confirm that its license and maintenance
   status are acceptable for this MIT-licensed project.

## Product requirements

- Implement a Rust browser runtime with a documented API and CLI. Clearly
  distinguish a headless automation runtime from a graphical desktop browser;
  do not imply GUI support unless it is implemented.
- Support practical navigation, redirects, cookies, headers, timeouts,
  cancellation, page lifecycle, and useful error reporting.
- Provide page inspection and interaction primitives suitable for agents:
  page metadata, accessible/semantic structure, text extraction, element
  lookup, and controlled actions. Preserve normal web security boundaries.
- Implement MCP over the appropriate standard transport(s), with discoverable
  tools, typed input schemas, structured results, protocol-compliant errors,
  and a clear local process lifecycle.
- Make state, permissions, and dangerous actions explicit. Do not expose
  arbitrary host filesystem access, unrestricted local-network access, or
  secrets by default. Include safe URL and redirect handling and tests for
  SSRF-style boundary cases.
- Design components around clear interfaces so networking, document
  processing, scripting, page representation, and MCP can evolve independently.
- Document supported standards, known incompatibilities, setup, examples,
  security model, and platform constraints.

## Performance and correctness

- First build reproducible baselines against Lightpanda for representative,
  equivalent workloads (for example: cold startup, navigation to static pages,
  DOM/content extraction, and memory use). Record versions, hardware, flags,
  page fixtures, warm-up, sample counts, and raw results.
- Add benchmark automation and report distributions, not just a single best
  run. Keep correctness checks identical across implementations.
- Optimize measured bottlenecks while preserving standards behavior and
  security. A benchmark win on a narrow workload must not be presented as a
  universal browser speed advantage.
- Set explicit acceptance thresholds only after the baseline is measured.
  If Dashdom does not beat Lightpanda on a workload, report that plainly and
  keep improving or narrow the claim.

## Engineering workflow

- Work in small, reviewable milestones: architecture and baselines; minimal
  navigable runtime; page inspection; MCP; security hardening; compatibility;
  performance optimization; packaging and documentation.
- At each milestone, add focused unit, integration, and protocol tests. Include
  malformed input, cancellation, navigation failures, and permission boundary
  cases.
- Run formatting, linting, tests, and relevant benchmarks. Fix regressions
  caused by the change; do not hide failures or silently substitute behavior.
- Keep APIs typed and errors actionable. Avoid placeholder success responses,
  unsupported feature claims, and unnecessary abstractions.
- Update this repository's documentation as behavior changes. Do not claim the
  project is a complete browser until the implemented feature set and tests
  substantiate that claim.

## Definition of done

Dashdom is ready for a release only when a new user can build and run it from
the documented instructions, navigate and inspect real pages within its stated
compatibility scope, connect an MCP client and use documented tools, understand
the security and permission model, and reproduce published benchmark results.
All declared release checks must pass in CI.

