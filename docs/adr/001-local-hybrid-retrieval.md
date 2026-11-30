# ADR 001: Local hybrid retrieval by default

## Status

Accepted.

## Decision

The default index uses Python AST symbol chunks, SQLite FTS5 lexical search,
and deterministic dense-vector cosine search. Exact traceback files and symbols
are fused with lexical and dense ranks. Pinecone remains an optional adapter.

## Rationale

The portfolio demo must run without provisioning vector infrastructure. Hybrid
retrieval also creates measurable lexical, dense, and fusion ablations instead
of assuming embeddings always help.

## Consequences

The embedded implementation favors reproducibility over large-repository ANN
scale. A production deployment can replace the index port without changing the
repair service.
