# Threat model

## Assets

- Host filesystem and credentials
- Source repositories and proprietary code
- Model/API credentials
- Integrity of tests, evaluation oracles, and repair traces
- Accuracy of the `verified_patch` label

## Trust boundaries

Repository files, pytest output, model responses, and generated diffs are
untrusted. The local operator, configured model provider, OrbStack engine, and
checked-in sandbox image are trusted.

## Controls

- Repository content is delimited as data and cannot change system policy.
- Structured model output is validated before use.
- Every claim must cite an existing retrieved evidence ID.
- Diffs are limited to repository-relative Python source paths; tests,
  dependency files, traversal paths, and oversized changes are denied.
- Verification runs as a non-root container with no network, read-only root
  filesystem, tmpfs scratch, resource limits, and timeout.
- The full visible suite and Ruff must pass; sealed tests are evaluation-only.
- OrbStack unavailability fails closed and cannot produce `verified_patch`.
- Logs omit source text and secrets by default; traces remain local.

## Residual risks

- OrbStack (or the CI Docker engine) compromise is outside this application's isolation boundary.
- Dependency installation executes package build logic during image
  preparation; only trusted repositories should currently supply dependencies.
- A passing visible suite may not capture the intended contract.
- Hosted model use sends selected cited snippets to that provider.
- The embedded index is not encrypted at rest.

The project must not be described as production-safe or fully offline until
these residual risks are addressed and measured.
