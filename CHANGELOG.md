# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), newest first. The
project is not versioned yet, so sections are dated.

## 2026-11-30

Bug fixes found by the first end-to-end repair benchmark (gpt-4o-mini, real
OrbStack sandbox, 18 eval cases).

### Fixed

- **Citations rejected because IDs were hard to copy.** Evidence IDs are
  `path::symbol::<64-hex hash>` (`app/indexing/python_ast.py`), but the prompt
  header showed `path:symbol` with a single colon
  (`app/adapters/openai_repair.py`) and the gate needs an exact match
  (`app/services/confidence_gate.py`). Only 71 of 236 cited IDs matched, and
  78 of 110 patch attempts were rejected as `unknown_evidence_id` before they
  reached the sandbox. Prompts now label each evidence block with a short
  per-prompt alias (`=== [E3] path::symbol lines a-b ===`). The new
  `app/services/citations.py` maps citations back to full IDs. It accepts an
  alias, the exact ID, a bare chunk hash, or `path::symbol` / `path:symbol`,
  but only when the citation maps to exactly one item shown in that prompt.
  Ambiguous or unshown IDs stay unresolved and the gate rejects them as before.
  Each attempt records the resolutions it made and the citations it could not
  resolve. Retry feedback lists the unknown IDs alongside the valid aliases
  (`app/services/repair_loop.py`).
- **Patches failed to apply over a missing final newline or wrong hunk
  counts.** The patch was written without normalising its last line
  (`app/sandbox/docker.py`) and applied with plain `git apply`
  (`sandbox/runner.py`). In the benchmark, 13 of 22 apply failures were only a
  missing final newline, and 6 more had wrong hunk line counts. The sandbox
  now adds the missing newline, and it retries with `git apply --recount` only
  when the plain apply fails. Context lines must still match exactly. Recount
  is not the default because it misreads multi-file patches that lack
  `diff --git` separators. Patches without `a/` and `b/` prefixes are applied
  with `-p0`. Patches that mix prefixed and unprefixed paths are rejected. The
  path policy checks the same paths that git applies. A verified patch is
  re-diffed from the applied result, so `final_patch` applies with plain
  `git apply`.
- **No OpenAI client timeout.** `OpenAI(api_key=...)` used the SDK default of
  600 s per request plus retries, and one benchmark call hung for more than 18
  minutes. The client now uses `LLM_TIMEOUT_SECONDS` (default 90) and
  `LLM_MAX_RETRIES` (default 2) (`app/adapters/openai_repair.py`,
  `app/bootstrap.py`).
- **Ruff gate rejected correct fixes in repos without Ruff config.** The
  sandbox ran `ruff check .` with Ruff's defaults, and the image installed an
  unpinned `ruff>=0.7,<1` (it resolved to 0.17.6 while the lockfile has
  0.16.8). Under those defaults the gold fix for case F10 failed on `SIM401`.
  When the target repo has no `ruff.toml`, `.ruff.toml` or `[tool.ruff]` in
  `pyproject.toml`, the gate now runs `--isolated --select E9,F` (syntax/IO
  errors and pyflakes). A repo's own config is used when present. The image
  pins `ruff==0.16.8` and `pytest==9.1.1` to match `requirements.lock`
  (`sandbox/runner.py`, `sandbox/Dockerfile`).
- **`tests/test_docker_sandbox.py::test_docker_sandbox_integration` failed** on
  Ruff `I001` because its fixture test file had one blank line after the
  imports instead of two.

### Added

- `tests/test_citations.py`: alias numbering, exact/alias/hash/location
  resolution, rejection of unshown, ambiguous, truncated, and wrong-hash IDs,
  the prompt format, unknown IDs never reaching the sandbox, and retry feedback
  that lists the valid IDs.
- `tests/test_docker_sandbox.py`: trailing-newline normalisation, `-p1`/`-p0`
  selection with path policy enforced in both, rejection of mixed prefixes, and
  a Docker integration test that recounts bad hunk headers and checks that the
  emitted patch applies with plain `git apply`.
- `tests/test_sandbox_runner.py`: Ruff rule selection with and without repo
  config, and Dockerfile pins matching the lockfile.
- `tests/test_openai_config.py`: client timeout and retry defaults and their
  environment overrides.
- `tests/test_repair_service.py`: the trace emits the sandbox's canonical
  patch.

### Measured

End-to-end repair benchmark run by a harness outside the repo. It calls
`build_repair_service(...).run(...)`, the same path as `/demo/{case_id}`, on
all 18 eval cases (F01–F15 repairable, C01–C03 controls that must not be
patched). It then scores every emitted patch by applying it to a fresh copy,
adding the sealed hidden tests, and running the full suite in the sandbox
image. Setup: gpt-4o-mini, `LLM_MAX_TOKENS=4000`, 3 attempts, confidence
threshold 0.90 with no calibrator, local index with hash embeddings, hybrid
top-10 retrieval, OrbStack on an Apple M5. The design changes were made
without looking at the holdout cases (F11–F15, C03).

| Metric (3 runs each) | Before (eb210b4) | After |
|---|---:|---:|
| `verified_patch` on F01–F15, per run | 2 / 3 / 2 | 11 / 10 / 14 |
| `verified_patch` on F01–F15, total | 7/45 | 35/45 |
| Verified and correct (visible + hidden tests pass) | 6/7 | 30/35 |
| Dev split F01–F10: verified (correct) | 3/30 (3) | 22/30 (20) |
| Holdout split F11–F15: verified (correct) | 4/15 (3) | 13/15 (10) |
| Controls declined | 9/9 | 8/9 (1 run error, no patch) |
| Controls where the model attempted a patch | 4/9 | 3/9 |
| Patch attempts rejected as `unknown_evidence_id` | 78/110 | 0/57 |
| Sandbox `patch_apply_failed` attempts | 22 | 11 |
| Gold self-check (oracle fix passes the gate) | 14/15 | 15/15 |
| OpenAI cost, 3 runs | $0.045 | $0.021 |
| Summed per-case wall time, 3 runs | 653 s | 385 s |
| Median per-case wall time | 12.1 s | 4.8 s |

Precision of `verified_patch` against hidden tests is about 86% both before
(6/7) and after (30/35). The 5 false accepts after the fix are overfits that
pass the visible tests:

- F01 (2 runs): `return result + values[-1]` raises `IndexError` on an empty
  list.
- F15 (3 runs): `return value.lower() == 'true'` does not strip whitespace.
  The before run had the same F15 false accept.

No control was accepted. Control patches now get past the citation check and
are stopped by the sandbox (tests, apply, or Ruff) instead. One control run
(C02, third run) ended with a trace error. The model returned malformed JSON
(`JSONDecodeError`), so no decision was recorded and no patch was emitted.
This is fail-closed, but it is not counted as a decline.

These are three runs on 18 small synthetic cases, so the results show large
run-to-run variance and are not a general repair-rate claim.

The retrieval-only evaluation (`reports/evaluation.md`, run
`20260920T061718Z`, no hosted model) is unchanged. Hybrid retrieval scores
File R@3 0.933 and Symbol R@10 1.000. File R@1 is 0.067 in every mode because
test files rank first.

## 2026-09 — Rebuild as a verified repair agent (`eb210b4`)

Written in September 2026 and pushed on 2026-11-30. This rewrite replaced the
prototype with the "Verified Repair Clerk". It takes a local repository and a
failing pytest run, and ends in exactly one outcome: `verified_patch`,
`review_candidate`, `diagnosis_only`, or `refused`.

### Added

- Pytest output parser for test IDs, exception, expected/actual values, and
  stack frames (`app/diagnostics/pytest_parser.py`).
- Python AST chunking by function and class with content-hashed stable chunk
  IDs (`app/indexing/python_ast.py`).
- Local hybrid index: SQLite FTS5 lexical search plus in-process dense vectors,
  with hash embeddings by default and OpenAI embeddings optional. Pinecone
  became an optional backend (ADR 001).
- A deterministic evidence graph and diagnosis built from the traceback and
  retrieved symbols. The model cannot overwrite it (ADR 002).
- A repair loop of up to 3 attempts. The model must return a structured JSON
  candidate whose claims cite evidence IDs.
- A confidence gate: citation, path, and size policy (≤ 2 source files, ≤ 80
  changed lines, no tests or dependency files) plus sandbox results. A patch is
  verified only when every hard check passes and system confidence is at least
  0.90. The model's own confidence never authorizes a patch (ADR 003).
- A fail-closed Docker/OrbStack sandbox: non-root, no network, read-only root,
  tmpfs scratch, CPU, memory, and PID limits, and timeouts. It runs the
  targeted tests, the full suite, and Ruff (ADR 004, `docs/THREAT_MODEL.md`).
- A SQLite trace store, FastAPI web UI with `/demo/{case_id}` presets, and
  structured logging.
- An eval suite of 18 materialized cases (15 repairable, 3 refusal controls)
  with dev and holdout splits and sealed hidden tests kept outside the index.
  Also a retrieval ablation report (`reports/evaluation.md`).
- CI on GitHub Actions for lint, unit tests, and a sandbox job that builds the
  image and runs the Docker tests. Also `requirements.lock`, Makefile targets,
  and `PROJECT.md`.

## 2025-11-14 — Initial prototype (`e656791`)

A retrieval-augmented debugging assistant for a toy shopping-cart repo
(`demo_repo/cart.py`, `utils.py`).

### Added

- `POST /repair` FastAPI endpoint that takes a natural-language bug query.
- Ingestion of repo code chunks into a Pinecone index with OpenAI
  `text-embedding-3-small` embeddings (`app/ingest.py`,
  `app/pinecone_client.py`).
- Retrieval of the Pinecone top 40, reranked to 10 with a sentence-transformers
  cross-encoder (`app/retriever.py`).
- Line-numbered evidence blocks, Ruff on retrieved files, and a heuristic
  (non-LLM) root-cause extractor (`app/root_cause_extractor.py`).
- An OpenAI (gpt-4o-mini) JSON repair plan that is asked to cite retrieved
  evidence (`app/orchestrator.py`).
- Patch verification by copying the repo to a temp directory, running
  `git apply`, then `pytest` (`app/verifier.py`, `sandbox/run_patch.py`). This
  ran on the host with no isolation.
