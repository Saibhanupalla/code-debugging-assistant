import os
import json
from typing import List, Optional
from pathlib import Path
from openai import OpenAI

from app.retriever import retrieve
from app.verifier import run_linter_on_file, apply_patch_and_run_tests
from app.root_cause_extractor import extract_root_cause

OPENAI_KEY = os.getenv("OPENAI_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
PROJECT_REPO_PATH = os.getenv("PROJECT_REPO_PATH", "../../demo_repo")

if not OPENAI_KEY and not os.getenv("DISABLE_PINECONE", "0").lower() in ("1", "true", "yes"):
    raise RuntimeError("OPENAI_API_KEY must be set in environment when Pinecone/LLM are enabled")

openai = OpenAI(api_key=OPENAI_KEY) if OPENAI_KEY else None


# ----------------------------
# CLEANER SYSTEM PROMPT (PHASE 3)
# ----------------------------
SYSTEM_PROMPT = """
You are an evidence-constrained code-repair assistant.

You MUST use ONLY the information contained in the Evidence Blocks and tool outputs.
If a claim cannot be tied directly to evidence, you MUST NOT assert it.

You MUST combine information across multiple files when relevant.

Your ENTIRE output MUST be a SINGLE RAW JSON OBJECT following EXACTLY this schema:

{
  "answer": string|null,
  "claims": [
    {
      "text": string,
      "evidence_ids": [string]
    }
  ],
  "patch": string|null,
  "severity": number,
  "explanation": string,
  "related_files": [string],
  "cross_file_reasoning": string,
  "root_cause": string,
  "root_cause_chain": [string],
  "likely_sources": { "filename": number },
  "verification": [
    {
      "step": string,
      "result": "passed"|"failed"
    }
  ]|null,
  "confidence": number
}

STRICT OUTPUT RULES:
- Output MUST be valid JSON. No trailing commas.
- DO NOT use code fences.
- DO NOT include explanations outside the JSON.
- DO NOT escape quotes. DO NOT output \\n literals. DO NOT output backslashes unnecessarily.
- DO NOT invent fields. DO NOT omit required fields.

PATCH RULES:
- Patch MUST be a valid unified diff.
- MUST begin with:  --- a/<filename>  and  +++ b/<filename>
- MUST contain accurate @@ hunk headers and line numbers from Evidence Blocks.
- MUST preserve indentation and formatting.
- DO NOT modify code outside visible evidence ranges.
- If unsure, set patch=null.

Return ONLY the JSON object.
"""


# ----------------------------
# Utility: remove fences + decode escapes
# ----------------------------
def strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 1)[1]
        text = text.rsplit("```", 1)[0]

    # unescape JSON (\n, \", \\)
    try:
        text = bytes(text, "utf-8").decode("unicode_escape")
    except Exception:
        pass

    return text.strip()


# ----------------------------
# Evidence Block Builder (Phase 2 style)
# ----------------------------
def assemble_evidence_blocks(matches: List[dict]) -> str:
    from collections import defaultdict
    grouped = defaultdict(list)

    for m in matches:
        fp = m.get("metadata", {}).get("file_path", "")
        grouped[fp].append(m)

    output_blocks = []

    for file_path, chunks in grouped.items():
        output_blocks.append(f"=== FILE: {file_path} ===")

        chunks = sorted(chunks, key=lambda c: c.get("metadata", {}).get("start_line", 0))

        for m in chunks:
            meta = m["metadata"]
            tid = m["id"]
            start = meta["start_line"]
            end = meta["end_line"]
            text = meta["text"]

            numbered = "\n".join(
                f"{start + i}: {line}"
                for i, line in enumerate(text.splitlines())
            )

            output_blocks.append(f"[{tid}] (lines {start}-{end})\n{numbered}\n")

    return "\n".join(output_blocks)


# ----------------------------
# USER PROMPT BUILDER
# ----------------------------
def prompt_with_evidence(user_query: str, evidence_text: str, linter_outputs: List[dict]):
    return (
        "Evidence Blocks:\n"
        + evidence_text
        + "\n\nTool Outputs:\n"
        + json.dumps(linter_outputs, indent=2)
        + "\n\nUser query:\n"
        + user_query
    )


# ----------------------------
# JSON Validator
# ----------------------------
def validate_json(text: str):
    try:
        data = json.loads(text)
    except Exception:
        return False, "invalid_json"

    if not isinstance(data, dict):
        return False, "not_object"

    required = [
        "answer", "claims", "patch", "severity", "explanation",
        "related_files", "cross_file_reasoning", "root_cause",
        "root_cause_chain", "likely_sources", "verification",
        "confidence"
    ]

    for key in required:
        if key not in data:
            return False, f"missing_field_{key}"

    return True, data


# ----------------------------
# MAIN REPAIR PIPELINE
# ----------------------------
def propose_fix(user_query: str, namespace: Optional[str] = None):
    ns = namespace or os.getenv("PINECONE_NAMESPACE") or Path(PROJECT_REPO_PATH).name

    # Retrieve evidence
    matches = retrieve(user_query, namespace=ns)
    if not matches:
        return {"error": "no_evidence_found", "required_actions": ["Ingest repository or provide more context"]}

    # Assemble evidence block
    evidence_text = assemble_evidence_blocks(matches)

    # Run linters
    seen = set()
    linters = []
    for m in matches:
        fp = m["metadata"]["file_path"]
        if fp not in seen:
            repo_root = os.getenv("PROJECT_REPO_PATH", PROJECT_REPO_PATH)
            linters.append({"file": fp, "result": run_linter_on_file(repo_root, fp)})
            seen.add(fp)

    # Root cause extraction
    root_info = extract_root_cause(matches, user_query)

    # Build user prompt
    user_prompt = prompt_with_evidence(user_query, evidence_text, linters)

    # ---------------------------
    # KEY FIX: Extract message safely
    # ---------------------------
    resp = openai.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt}
        ],
        max_tokens=1500
    )

    try:
        out_text = resp.choices[0].message.content
    except Exception:
        return {"error": "empty_llm_response", "raw": str(resp)}

    clean = strip_fences(out_text)
    ok, parsed = validate_json(clean)

    if not ok:
        return {"error": "llm_invalid_response", "raw": clean}

    # Run optional patch+tests
    patch = parsed.get("patch")
    if patch:
        repo_root = os.getenv("PROJECT_REPO_PATH", PROJECT_REPO_PATH)
        verify_res = apply_patch_and_run_tests(patch, repo_root)
        parsed["verification"] = verify_res

    parsed["evidence_ids_used"] = [m["id"] for m in matches]
    parsed["root_cause_data"] = root_info

    return parsed
