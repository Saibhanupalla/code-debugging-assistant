# ADR 003: Measured confidence owns patch status

## Status

Accepted.

## Decision

Model self-confidence is recorded but never authorizes a patch. Hard citation,
diff-safety, test, lint, and sandbox gates run first. A benchmark-fitted
calibrator then labels the result `verified_patch`, `review_candidate`,
`diagnosis_only`, or `refused`.

## Rationale

Fluent model confidence is not a reliability signal. Gate features can be
measured, calibrated on development cases, and evaluated on a sealed holdout.

## Consequences

A technically passing patch may remain a review candidate when calibration is
weak. This is deliberate: precision is more important than patch coverage.
