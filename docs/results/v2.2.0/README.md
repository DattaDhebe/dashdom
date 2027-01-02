# DashDOM v2.2.0 release verification

DashDOM v2.2.0 was published on 2 January 2027 from
[`f16a1f7`](https://github.com/DattaDhebe/dashdom/commit/f16a1f78aa4d3c27ac99b0598617bc1c81eca810).
The [tag CI run](https://github.com/DattaDhebe/dashdom/actions/runs/53283439394)
passed all six native jobs, built and installed the MCP and npm archives,
and verified signed provenance before publishing.

The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/53285836976)
built and checked native Python wheels for five supported platforms, plus
Debian, RPM and WinGet archive packages. The [container workflow](https://github.com/DattaDhebe/dashdom/actions/runs/53285836954)
built and published the tested Linux amd64 and arm64 images. All of these
downloads are attached to the [GitHub release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0).

[`packages.json`](packages.json) records the published asset digests and
executable hashes. The five native archives were downloaded and their archive
digests checked against the release metadata; each embedded executable hash
was calculated independently. The primary release workflow also verifies
attestations for its release assets.

The v2.1.1 browser comparison and 64/64 compatibility report remain the
latest measured release data. No v2.2.0 speed or broad website compatibility
claim is made here. Full Playwright compatibility, comprehensive sandboxing
and the 90% website compatibility goal remain unverified.
