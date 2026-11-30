# Verified Repair Clerk

A local Python repair service that cites the lines it used and refuses a patch it has not run.

Give it a repository and a failing pytest trace. It localizes the failure, asks a model for a small unified diff, and either returns a sandbox-verified draft or an explicit refusal. It is not a general coding agent.

> It will not propose a fix it cannot cite, and it will not claim a fix it has not run.

## What it does

1. Parses the pytest failure: test id, exception, assertion, and stack frames.
2. Indexes the repo by Python function and class, then searches with lexical and dense retrieval.
3. Builds a deterministic diagnosis from the traceback and retrieved symbols. The model cannot overwrite that diagnosis.
4. Asks the model for a cited patch. Claims must point at retrieved evidence IDs.
5. Applies the diff in an isolated container and reruns pytest and Ruff.
6. Returns one status: `verified_patch`, `review_candidate`, `diagnosis_only`, or `refused`.

The model's own confidence score never authorizes a patch. A patch is verified only when citations, path limits, tests, lint, and the sandbox all pass.

## Status

| Piece | State |
|---|---|
| Repair pipeline, local UI, and 18-case fixture | Implemented |
| Retrieval evaluation | Measured (see below) |
| End-to-end repair and refusal scores | Measured once: gpt-4o-mini, 3 runs, external harness (see [CHANGELOG.md](CHANGELOG.md)) |

The retrieval numbers are localization scores. They are not a claim that the clerk repairs 15 bugs.

## Quick start

Requirements: Python 3.10+ and [OrbStack](https://orbstack.dev) on macOS. An OpenAI API key is optional. Without it, the app still localizes a failure and refuses to invent a patch. Without OrbStack, it will not mark a patch as verified.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
cp .env.example .env
```

Open OrbStack once so the engine is running, then:

```bash
make sandbox-build
make ui
```

Open http://127.0.0.1:8000.

Linux and GitHub Actions use the normal Docker engine. Local macOS commands use `docker --context orbstack`.

## Try it

The home page has two presets:

- **F12** — a duration is stored in milliseconds and printed as seconds. This is the cross-file repair demo.
- **C03** — a test expects one exact random token. This should be refused.

Other sealed cases are available at `/demo/<id>`:

| URL | Expectation |
|---|---|
| `/demo/F01` | Sum drops the last item. Repair `sequence.py`. |
| `/demo/F08` | A helper wraps a list in another list. Cross-file repair. |
| `/demo/C01` | The reported bug is not reproduced. Refuse. |
| `/demo/C02` | The answer depends on a private API that is not in the repo. Refuse. |

You can also paste your own repo path, bug report, and pytest output into the form. The test command must be a direct `pytest` invocation.

## Evaluation

`make eval` materializes 18 independent cases (15 repairable bugs and 3 refusal controls), indexes only the visible repo, and scores retrieval. Hidden tests stay outside the index and are never used as a runtime signal.

Latest retrieval run (`20260920T061718Z`, local hash embeddings, no hosted model):

| Mode | File R@1 | File R@3 | Symbol R@3 | Symbol R@10 | File MRR |
|---|---:|---:|---:|---:|---:|
| lexical | 0.067 | 0.667 | 0.667 | 0.667 | 0.322 |
| dense | 0.067 | 1.000 | 0.933 | 1.000 | 0.378 |
| hybrid | 0.067 | 0.933 | 0.933 | 1.000 | 0.372 |

The full notes are in [reports/evaluation.md](reports/evaluation.md). The first end-to-end repair run (gpt-4o-mini, sealed hidden tests, 3 runs) is recorded in [CHANGELOG.md](CHANGELOG.md). It is a small-sample measurement on 18 synthetic cases, not a general repair-rate claim.

## Development

```bash
make test          # unit and integration tests
make lint          # ruff
make eval          # retrieval benchmark
make sandbox-build # verifier image
```

Configuration lives in [.env.example](.env.example). Defaults:

- `INDEX_BACKEND=local` — SQLite FTS5 plus in-process vector search
- `EMBEDDING_BACKEND=hash` — offline embeddings for tests and the retrieval report
- `RETRIEVAL_MODE=hybrid`
- `CONFIDENCE_THRESHOLD=0.90`

Set `OPENAI_API_KEY` and `EMBEDDING_BACKEND=openai` when you want hosted generation and embeddings. Pinecone is an optional index backend, not a requirement.

## Design

```text
repo + pytest failure
  → parse traceback
  → AST chunks + lexical + dense retrieval
  → deterministic evidence graph
  → repair loop, at most 3 attempts
  → isolated container (no network, resource limits)
  → citation and confidence gate
  → verified patch or refusal
```

Longer notes:

- [PROJECT.md](PROJECT.md)
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md)
- [docs/adr/001-local-hybrid-retrieval.md](docs/adr/001-local-hybrid-retrieval.md)
- [docs/adr/002-deterministic-evidence-graph.md](docs/adr/002-deterministic-evidence-graph.md)
- [docs/adr/003-confidence-policy.md](docs/adr/003-confidence-policy.md)
- [docs/adr/004-docker-sandbox.md](docs/adr/004-docker-sandbox.md)

## Limits

- Python only.
- A hosted model receives the cited snippets you send it.
- Passing the visible tests does not prove the hidden contract.
- If the sandbox engine is compromised, isolation does not hold.
- Do not describe this as production-safe or fully offline.
