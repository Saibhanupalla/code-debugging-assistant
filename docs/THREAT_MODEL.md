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
- Every claim must cite evidence shown in that prompt. Prompts label evidence
  with per-prompt aliases (E1..En); aliases, bare chunk hashes, and
  `path::symbol` forms resolve only when they map to exactly one shown item.
  Ambiguous or unshown IDs are rejected before patch execution.
- Diffs are limited to repository-relative Python source paths; tests,
  dependency files, traversal paths, and oversized changes are denied. Paths
  must be consistently `a/`/`b/`-prefixed or unprefixed.
- Verification runs as a non-root container with no network, read-only root
  filesystem, tmpfs scratch, resource limits, and timeout. Hunk line counts
  may be recounted (`git apply --recount`), but context must match exactly;
  the emitted patch is re-diffed from the applied result.
- The full visible suite and Ruff must pass; sealed tests are evaluation-only.
  Ruff uses the repository's config when present, otherwise only `E9` and `F`.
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
