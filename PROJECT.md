# Code Debug Assistant

A project brief covering what this system is, how every piece works, what is already strong, and how to turn it into something distinctive in 2026.

Last reviewed: 2026-09-20.

---

## What this project is

This is a **retrieve → diagnose → patch → verify** service for small Python repos.

You send a natural-language bug report to `POST /repair`. The service:

1. Embeds the query and searches a Pinecone index of code chunks.
2. Reranks those chunks with a cross-encoder.
3. Runs Ruff on the files that showed up.
4. Runs a **deterministic** (non-LLM) root-cause heuristic.
5. Asks an LLM for a JSON repair plan that is supposed to cite only retrieved evidence.
6. If a unified diff is returned, copies the repo into a temp directory, applies the patch, and runs pytest.

It is not a chat IDE, not a general coding agent, and not a production debugger. It is a **trust-oriented repair pipeline** with a toy shopping-cart repo as the proof of concept.

The interesting idea is not “an LLM that writes a fix.” That is now commodity. The interesting idea is: **do not let the model speak unless it can point at retrieved lines, and do not trust the patch until tests run in isolation.**

---

## How a request actually flows

```
Client
  POST /repair  { "query": "...", "namespace": optional }
        │
        ▼
FastAPI (app/main.py)
        │
        ▼
propose_fix()  (app/orchestrator.py)
        │
        ├─ retrieve(query)
        │     embed query with OpenAI text-embedding-3-small
        │     Pinecone top_k=40
        │     CrossEncoder rerank → keep 10
        │
        ├─ assemble_evidence_blocks(matches)
        │     group by file, sort by start_line, number every line
        │
        ├─ run_linter_on_file() for each unique file  (Ruff JSON)
        │
        ├─ extract_root_cause(matches, query)   ← heuristic, not LLM
        │
        ├─ LLM (gpt-4o-mini by default)
        │     system: evidence-constrained JSON schema
        │     user: evidence blocks + linter output + query
        │
        ├─ if patch present:
        │     copy repo → git apply → pytest
        │
        └─ return JSON (+ evidence_ids_used + root_cause_data)
```

Example request:

```http
POST /repair
Content-Type: application/json

{
  "query": "fix compute_total empty list bug",
  "namespace": "demo-repo"
}
```

Expected shape of a successful response (from the system prompt):

| Field | Role |
|---|---|
| `answer` | Short natural-language reply |
| `claims[]` | Statements, each citing `evidence_ids` |
| `patch` | Unified diff, or `null` if unsure |
| `severity` | Numeric severity |
| `explanation` | Why this fix |
| `related_files` | Files involved |
| `cross_file_reasoning` | How files interact |
| `root_cause` / `root_cause_chain` | Causal story |
| `likely_sources` | `{ filename: score }` |
| `verification` | Overwritten by the sandbox if a patch exists |
| `confidence` | Model self-score |
| `evidence_ids_used` | Added by the orchestrator |
| `root_cause_data` | Added by the orchestrator (heuristic RCA) |

---

## What each file does

### `app/main.py` — HTTP surface

A FastAPI app with a single route. Loads `.env`, accepts `query` and optional Pinecone `namespace`, and returns whatever `propose_fix` returns. Any exception becomes HTTP 500.

There is no auth, no streaming, no job queue, no UI.

### `app/ingest.py` — turn a repo into vectors

Walks `PROJECT_REPO_PATH` for `**/*.py`. Splits each file into overlapping line windows (default 80 lines, 60-line overlap), embeds with OpenAI, upserts to Pinecone.

Each vector stores:

- `file_path` (relative to the indexed repository)
- `start_line` / `end_line`
- `repo` name
- `chunk_type: "code"`
- complete newline-preserving chunk as `text`

Vector IDs contain the relative path, line range, and a stable SHA-256 digest of
the repository, path, range, and contents.

This module is a CLI (`python -m app.ingest`), not an API.

### `app/pinecone_client.py` — vector store wrapper

Initializes the 2024+ Pinecone SDK, creates a serverless index on AWS `us-east-1` if missing, and exposes `upsert`, `query`, `fetch_by_id`. `DISABLE_PINECONE=1` short-circuits everything so local tests do not need credentials.

### `app/retriever.py` — search + rerank

Embeds the user query the same way ingest embeds code. Pulls 40 Pinecone neighbors, then reranks with `cross-encoder/ms-marco-MiniLM-L-6-v2` (a **passage** reranker, not a code-trained one) and keeps 10.

### `app/root_cause_extractor.py` — deterministic RCA

This is the most original module.

It never calls an LLM. It:

- counts how often each file appears in the retrieved set
- normalizes those counts into `likely_sources`
- splits test files from source files by filename
- tags the query with keywords (`empty`, `type`, `crash`, `discount`, `null`)
- scans snippets for `raise` / `assert`
- builds a fixed causal chain and a severity score

The stated design (in the file header) is: **the LLM explains and patches; the heuristic owns the root-cause fields so they are reproducible.**

That contract is now enforced. The result is injected into the prompt as
authoritative context, omitted from the model's output schema, and attached to
the final response by server-side assignment.

### `app/orchestrator.py` — the brain

Builds numbered evidence blocks, calls the LLM with a strict JSON schema, strips markdown fences, validates required keys, then optionally verifies a patch.

The system prompt is the product philosophy in writing: evidence-constrained, cross-file, no claims without IDs, unified diffs only, `patch=null` if unsure.

### `app/verifier.py` + `sandbox/run_patch.py`

`run_linter_on_file` shells out to Ruff.

`apply_patch_and_run_tests` copies the target repo to a temp dir, `git init`s it (does **not** commit), writes a `.diff`, `git apply`s it, runs `pytest -q`, then deletes the temp dir.

`sandbox/run_patch.py` is a thin CLI over that function.

This is a sandbox in name only. It is a temp-directory copy on the host, not a container. A malicious patch can still run arbitrary test-time code on the machine.

### `demo_repo/` — the lab mouse

A three-file shopping cart with bugs written in the comments:

| Function | Intended bug | Test that should fail today |
|---|---|---|
| `compute_total([])` | empty list raises instead of returning zero | `test_compute_total_empty` |
| `compute_total([10, "x"])` | no type check | `test_compute_total_invalid` |
| `apply_discount(100, -0.2)` | no range check | `test_apply_discount_invalid_negative` |
| `apply_discount(100, 1.5)` | no range check | `test_apply_discount_invalid_large` |

`utils.ensure_list` is unused. It exists so retrieval has a second module to reason across.
The fixture now has four intentional failures and two passing baseline tests.

---

## Configuration

Environment variables the code actually reads:

| Variable | Default | Used by |
|---|---|---|
| `OPENAI_API_KEY` | required unless Pinecone is disabled | ingest, retrieve, orchestrator |
| `LLM_MODEL` | `gpt-4o-mini` | orchestrator |
| `LLM_MAX_TOKENS` | `4000` | orchestrator |
| `LLM_TIMEOUT_SECONDS` | `90` | repair generator (per OpenAI request) |
| `LLM_MAX_RETRIES` | `2` | repair generator (OpenAI SDK retries) |
| `EMBED_MODEL` | `text-embedding-3-small` | ingest, retrieve |
| `PINECONE_API_KEY` | required unless disabled | pinecone_client |
| `PINECONE_INDEX_NAME` | `smart-repair` | pinecone_client |
| `PINECONE_EMBED_DIM` | `1536` | pinecone_client, fallback embeddings |
| `PINECONE_NAMESPACE` | `demo-repo` / repo folder name | ingest, orchestrator |
| `PROJECT_REPO_PATH` | repository-root `demo_repo` | ingest, orchestrator, verifier |
| `CHUNK_LINES` / `CHUNK_OVERLAP` | `80` / `60` | ingest |
| `UPSERT_BATCH` | `100` | ingest |
| `CROSS_ENCODER_MODEL` | `ms-marco-MiniLM-L-6-v2` | retriever |
| `DISABLE_PINECONE` | `0` | pinecone_client, ingest, orchestrator |

`.env.example` documents these settings and `README.md` contains the runnable
setup and demo.

---

## What is already good

These ideas are still the right ones. Do not throw them away.

1. **Evidence IDs in the prompt.** Numbered line ranges with stable chunk IDs is how you fight hallucination. Most “chat over repo” tools skip this.
2. **Deterministic RCA as a separate module.** Reproducible diagnosis is rare. Agents usually let the model narrate a cause and then believe it.
3. **Patch is optional.** `patch=null` if unsure is the correct default for a repair tool people might trust.
4. **Verify before believe.** Applying the diff in a copy and running tests is the only honest evaluation of a fix.
5. **Cross-file reasoning is a first-class field.** The schema forces the model to say how files interact instead of patching one function in isolation.
6. **Claims must cite evidence.** That is an audit trail, not just an answer.

If this project becomes something people care about, it will be because of this loop:

**retrieved lines → locked diagnosis → constrained patch → machine check.**

Not because it chats better than Cursor.

---

## Phase 0 fixes completed

Completed on 2026-09-20:

- Chunking preserves newlines and validates overlap settings.
- Stable SHA-256 vector IDs replace process-randomized `hash()`.
- Pinecone creates and connects to the configured index name and dimension.
- Package imports and repository-root-relative defaults work from the repo root.
- Fence stripping no longer applies destructive `unicode_escape` decoding.
- The model uses a strict JSON schema and has a configurable 4000-token default.
- Deterministic RCA fields are server-owned and cannot be replaced by the model.
- Claims with missing or unknown evidence IDs are rejected before patch execution.
- The demo exposes four real failures.
- A fresh README, `.env.example`, package marker, test configuration, and nine
  assistant tests were added.

## What remains incomplete or dated

### Concrete risk

- **Sandbox is not a sandbox.** `git apply` after `git init` with no commit; no Docker; no network/filesystem jail; pytest executes patch-time code as you.

### Design limits

- Only `*.py`. No JS, Go, Java, configs, stack traces, or logs.
- Line-window chunking, not AST / symbol / function chunking. 75% overlap is expensive and semantically noisy.
- Reranker is trained on Bing-style passages, not code.
- Root-cause tags are hardcoded to this shopping cart (`discount`, `empty list`).
- Single-shot LLM call. No retrieve-again, no “tests failed, try a second patch.”
- No incremental ingest. Change one file, re-embed the repo.
- The assistant has unit/integration coverage, but no live Pinecone/OpenAI
  contract test yet.
- Dependency ranges are constrained but there is no lockfile.
- `CDA/` looks like a local virtualenv and should stay gitignored.

### Product limits

- One endpoint, no UI, no GitHub App, no CI hook, no session memory.
- No evaluation harness. You cannot say “this works on N bugs.”
- Landscape has moved. “RAG + GPT writes a patch” is what student projects and blog posts looked like in 2024.

---

## How the world changed while this sat still

This repo is an initial commit from November 2025. In the year around it, the default answer to “debug my code” became:

| Tool | What it already does |
|---|---|
| Cursor / Claude Code / Codex / Gemini CLI | Reads the live repo, edits files, runs terminals, uses MCP |
| Aider / OpenHands / SWE-agent | Autonomous patch loops on real Git repos |
| GitHub Copilot coding agent | Opens PRs from issues |
| Devin-class products | End-to-end tickets |

SWE-bench and its later variants became the public scoreboard for “can your agent fix a real GitHub issue.” Retrieval-augmented generation over code is table stakes. Shipping another Pinecone + GPT wrapper is not a project. It is a weekend tutorial.

What those tools still do poorly, and what this repo already points at:

- They are **persuasive**, not **accountable**. They rarely bind every claim to a line range.
- They are **nondeterministic**. Ask twice, get two root causes.
- They **trust themselves**. A green-looking explanation is treated as a diagnosis.
- They are **generalists**. They are worse at “given this failing production stack, prove the patch is safe” than at “write the function.”
- They are **cloud-heavy**. Many teams still cannot paste a private monorepo into a coding agent.

The opening is not “be a better autocomplete.” It is **be the system that can show its work and refuse when it cannot.**

---

## How to make this unique

Pick one job. Do not compete with Cursor on “help me write code.”

### North star (recommended)

**Verified Repair Clerk:** a CI / incident tool that turns a failing test or a stack trace into a *cited* diagnosis and a *sandbox-proven* patch — or it returns `patch=null` and says why.

One sentence you should be able to put on a README:

> It will not propose a fix it cannot cite, and it will not claim a fix it has not run.

That sentence is already latent in this codebase. Almost nobody else leads with it.

### Positioning options

Ranked by how well they fit the code you already have, and how little they collide with Cursor-class tools.

#### 1. CI repair bot with a confidence gate (best fit)

Hook to GitHub Actions / a GitHub App.

- Input: failing pytest/jest output, or a failing PR check.
- Output: a PR comment or draft PR.
- Merge rule: patch applied in Docker, tests pass, every claim cites an evidence ID, confidence above a threshold.
- If any check fails: no patch, only a diagnosis.

Why this is unique: IDEs generate patches. Almost none publish a **machine-checked evidence report**.

#### 2. Incident → code localization

Ingest Sentry / Datadog / CloudWatch stack traces next to the repo index.

- Input: a production exception.
- Output: ranked `likely_sources`, a causal chain, and an optional patch.
- Keep the deterministic RCA, but drive it from stack frames and symbol hits, not from the words “empty list.”

Why this is unique: coding agents start from a file you have open. This starts from a crash you do not understand.

#### 3. Teaching debugger (strong portfolio / academic angle)

Same pipeline, different UI.

- Show the evidence blocks, the locked root-cause chain, the rejected claims, the patch, the test diff.
- “Why this line, not that one.”
- Aimed at students, interview prep, or onboarding onto a legacy module.

Why this is unique: Cursor hides the reasoning. You would *productize* the reasoning.

#### 4. Local-first private repair

Swap Pinecone for LanceDB / Chroma / sqlite-vec. Run embeddings locally (or on a company endpoint). Docker sandbox on the developer machine.

Why this is unique: a sellable constraint. “Your code never leaves the VPC.”

Do **not** try to become a fifth coding agent. You will lose on UX, model access, and repo-wide editing.

---

## What to build to make it a good project

A good version of this is small, demoable, and honest. It is not a platform.

### Phase 0 — make the current loop true

Status: **completed 2026-09-20**.

1. Done — newline-preserving chunking.
2. Done — Pinecone index name / create-vs-connect.
3. Done — stable content-addressed SHA-256 chunk IDs.
4. Done — authoritative RCA context plus server-owned final fields.
5. Done — evidence-ID validation before patch execution.
6. Done — OpenAI structured output with `json_schema`.
7. Done — repository-root demo default and `.env.example`.
8. Done — four genuine demo failures.
9. Done — clone-to-request README.
10. Done — nine tests covering chunking, IDs, RCA, citations, structured
    output use, and patch verification.

After Phase 0 you can record a 90-second demo that is actually impressive: a failing test goes in, a cited patch comes out, pytest goes green in the sandbox.

### Phase 1 — retrieval that understands code

Line windows were correct in 2023. They are not enough now.

- Chunk by function / class with tree-sitter (start with Python, keep the interface language-agnostic).
- Store symbol name, callers/callees if you can get them cheaply (even a regex import graph is better than nothing).
- Replace or supplement the MS MARCO reranker with a code-pretrained cross-encoder, or skip rerank and retrieve by symbol + test name first.
- Incremental ingest from `git diff`.
- Index tests, stack traces, and recent commit messages as first-class evidence types, not just source.

The retrieval upgrade matters because the rest of the pipeline is only as good as the lines the model is allowed to see.

### Phase 2 — close the loop

The current design is one LLM call. Real repair is a loop.

```
retrieve → locked RCA → patch → sandbox tests
                ▲                    │
                └──── if fail, add test output as evidence ────┘
```

Cap it (e.g. 3 attempts). Persist a **repair trace**: evidence IDs, RCA snapshot, each patch, each test log. That trace is the product. The patch is the side effect.

Put the sandbox in Docker. Bind-mount only the copied repo. No network. Timeout. Memory limit.

### Phase 3 — one distribution surface

Pick **one**:

- GitHub App that comments on failing CI, or
- a small local web UI that shows evidence / RCA / patch / test log side by side.

Not both at first. The GitHub App makes it a real tool. The UI makes it a real portfolio piece. Either is enough.

### Phase 4 — prove it

You cannot claim quality without numbers.

- Keep `demo_repo` as the smoke test.
- Add 10–20 hand-written bugs (empty input, off-by-one, wrong exception type, broken discount math, cross-file misuse of `ensure_list`).
- Report: localization accuracy, patch-apply rate, tests-pass rate, citation validity, “refused when unsure” rate.
- If you want a public comparison later, run a **tiny** SWE-bench-lite slice. Do not lead with that. You will not beat frontier agents. Lead with citation validity and refusal quality — metrics they ignore.

---

## Suggested architecture after the rebuild

Keep the module boundaries. Change the internals.

```
                    ┌─────────────┐
  failing test /    │  adapters   │  GitHub webhook, CLI, HTTP
  stack trace /     └──────┬──────┘
  user query               │
                           ▼
                    ┌─────────────┐
                    │  retriever  │  tree-sitter chunks + symbols
                    └──────┬──────┘     local or Pinecone
                           ▼
                    ┌─────────────┐
                    │  rca        │  deterministic + optional LLM
                    └──────┬──────┘     locked fields
                           ▼
                    ┌─────────────┐
                    │  repairer   │  structured-output patch, citations
                    └──────┬──────┘
                           ▼
                    ┌─────────────┐
                    │  sandbox    │  Docker + pytest/ruff
                    └──────┬──────┘
                           ▼
                    ┌─────────────┐
                    │  trace      │  evidence, RCA, patches, logs
                    └─────────────┘
```

What to drop or demote:

- Pinecone as a hard dependency. Make it a backend. Local vector DB as default so the demo runs offline.
- Keyword RCA tied to “discount.” Replace with: test-name heuristics, stack-frame mapping, exception type, assertion diff.
- The MS MARCO reranker unless you measure that it helps on code.
- Unused packages.

What to keep at all costs:

- Evidence blocks with IDs and line numbers.
- Locked, reproducible RCA.
- `patch=null` when unsure.
- Sandbox verification.
- Citation checking.

---

## A realistic “good project” bar

If you do the work above, the repo should look like this to a stranger:

1. Clone, `cp .env.example .env`, `docker compose up` (or `make demo`).
2. Demo tests fail on purpose.
3. One command ingests `demo_repo`.
4. One command (or the UI) submits “empty cart total” and shows:
   - the exact lines retrieved
   - a locked root-cause chain
   - a unified diff
   - sandbox pytest going from red to green
   - every claim highlighted against an evidence ID
5. A `/eval` or `make eval` prints scores on a 15-bug fixture set.
6. README opens with the trust sentence, not “AI-powered debugging.”

That is a good project: small surface, sharp claim, working demo, numbers, honest limits.

That is also a unique project: **an accountable repair clerk**, not another agent that talks like it knows.

---

## Rebuild status (2026-09-20)

The Verified Repair Clerk rebuild is implemented:

1. Typed domain/port contracts and an 18-case sealed benchmark.
2. Incremental AST + lexical + dense hybrid retrieval with a local default store.
3. Deterministic evidence graph, bounded repair loop, and calibrated confidence gate.
4. Fail-closed OrbStack sandbox with adversarial tests.
5. SQLite traces plus a Jinja/HTMX local UI with live progress.
6. Retrieval evaluation, CI, Makefile, Compose, ADRs, and threat model.

Remaining honest work: run generation/sandbox evaluation when a model and OrbStack
engine are available, then replace retrieval-only README numbers with measured
repair and refusal metrics. The GitHub App remains a later adapter.
