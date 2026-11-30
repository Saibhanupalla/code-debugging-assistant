# ADR 002: Deterministic localization, generated explanation

## Status

Accepted.

## Decision

Traceback frames, test IDs, AST symbols, imports, and retrieval ranks determine
the root locus and causal chain. The model may phrase an explanation, but every
semantic claim must cite an evidence ID and cannot replace localization data.

## Rationale

Model narration is not reproducible. Separating deterministic localization from
generation makes disagreements visible and gives evaluation a stable target.

## Consequences

When source hypotheses tie or exact stack/symbol evidence is absent, system
confidence drops and the policy may return diagnosis-only.
