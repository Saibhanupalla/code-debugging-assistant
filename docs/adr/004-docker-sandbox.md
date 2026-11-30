# ADR 004: Verification fails closed outside OrbStack

## Status

Accepted.

## Decision

On macOS, real repair runs execute patches and tests only in a non-root
container through **OrbStack's Docker-compatible engine**
(`docker --context orbstack`). The sandbox still uses the Docker CLI and OCI
images; it does not use Docker Desktop.

Linux CI uses the default Docker engine on GitHub-hosted runners. Unit tests
may use fakes.

## Rationale

A temporary host directory isolates files, not code execution. Pytest imports
repository code and therefore requires a process and resource boundary. OrbStack
is the local engine because it provides that boundary on macOS without Docker
Desktop.

## Consequences

OrbStack must be installed and running for `verified_patch` on a Mac. If it is
unavailable, the clerk returns diagnosis-only instead of silently executing on
the host. Set `SANDBOX_DOCKER_CONTEXT=default` only when targeting a non-OrbStack
engine, such as GitHub Actions.
