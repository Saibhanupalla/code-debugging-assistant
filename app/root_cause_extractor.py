# app/root_cause_extractor.py
"""
Deterministic Root Cause Extractor (Phase 3, Option B)

This module analyzes the retrieved evidence chunks (from Pinecone) and the
user query, then produces a deterministic root-cause summary that the LLM
will not override. The goal is to produce reproducible, testable, non-hallucinated
root-cause fields for Phase 3.

Functions
---------
extract_root_cause(matches, query)
    Main entrypoint. Returns a dict with keys:
    - root_cause: str
    - root_cause_chain: List[str]
    - likely_sources: Dict[str, float]
    - severity: float

Notes
-----
- 'matches' is expected to be a list of dicts with 'metadata' keys:
    metadata: {
        "file_path": "/abs/or/rel/path.py",
        "start_line": int,
        "end_line": int,
        "text": "file snippet..."
    }
- The heuristics are intentionally conservative and deterministic.
- This module avoids using the LLM for root-cause inference; the LLM is only used
  for human-readable explanation and patch generation.
"""

import os
from collections import defaultdict
from typing import Dict, List


def _collect_file_stats(matches: List[dict]) -> Dict[str, Dict]:
    """Count occurrences and collect snippet summaries per file."""
    files = defaultdict(lambda: {"count": 0, "starts": [], "snippets": []})
    for m in matches:
        meta = m.get("metadata", {}) or {}
        fp = meta.get("file_path") or meta.get("file") or "unknown"
        start = meta.get("start_line") or meta.get("start") or 0
        text = meta.get("text") or ""
        files[fp]["count"] += 1
        files[fp]["starts"].append(start)
        files[fp]["snippets"].append(text)
    return files


def _normalize_scores(counts: Dict[str, int]) -> Dict[str, float]:
    """Normalize integer counts to a 0-1 distribution (sum to 1) deterministic."""
    total = sum(counts.values()) or 1
    norm = {fp: round(counts[fp] / total, 3) for fp in counts}
    return norm


def _detect_test_files(files: List[str]) -> List[str]:
    """Return files that look like tests (by filename heuristics)."""
    tests = []
    for f in files:
        name = os.path.basename(f).lower()
        if (
            name.startswith("test_")
            or "test" in name
            or "/tests/" in f.replace("\\", "/")
        ):
            tests.append(f)
    return tests


def _infer_issue_types_from_query(query: str) -> List[str]:
    """Simple keyword-based issue tagger (deterministic)."""
    q = (query or "").lower()
    tags = []
    if "empty" in q or "empty list" in q or "empty input" in q:
        tags.append("empty_input")
    if "type" in q or "non-numeric" in q or "string" in q:
        tags.append("type_error")
    if "crash" in q or "segfault" in q or "exception" in q:
        tags.append("crash")
    if "discount" in q or "apply_discount" in q:
        tags.append("discount_range")
    if "null" in q or "none" in q:
        tags.append("null_handling")
    return tags


def _severity_from_tags(tags: List[str], file_spread: int) -> float:
    """
    Simple heuristic for severity:
    - crash / empty_input => high (0.8-1.0)
    - type_error => medium-high (0.6-0.8)
    - discount_range => medium (0.4-0.7)
    - null_handling => medium (0.5-0.7)
    Spread of files reduces severity slightly (bugs spanning many files are likely integration issues).
    """
    if not tags:
        base = 0.35
    elif "crash" in tags or "empty_input" in tags:
        base = 0.95
    elif "type_error" in tags:
        base = 0.75
    elif "discount_range" in tags:
        base = 0.55
    elif "null_handling" in tags:
        base = 0.6
    else:
        base = 0.45

    # reduce severity if many files are involved (integration complexity, not single-point catastrophic)
    reduction = min(file_spread * 0.05, 0.25)  # up to -0.25
    severity = max(0.0, min(1.0, round(base - reduction, 2)))
    return severity


def _choose_root_file(likely_sources: Dict[str, float]) -> str:
    """Pick the file with the highest normalized score deterministically (ties broken by alphabetical order)."""
    if not likely_sources:
        return "unknown"
    # sort by (-score, filename) so highest score, then deterministic filename tie-break
    items = sorted(likely_sources.items(), key=lambda kv: (-kv[1], kv[0]))
    return items[0][0]


def _build_cause_chain(
    test_files: List[str], code_files: List[str], root_file: str, tags: List[str]
) -> List[str]:
    """
    Build a deterministic, human-readable chain of causal steps.
    The chain begins with test failures (if any), then modules involved, then the inferred root.
    """
    chain = []
    if test_files:
        chain.append(f"Test failures observed in: {', '.join(sorted(test_files))}")
    if code_files:
        chain.append(f"Relevant source modules: {', '.join(sorted(code_files))}")
    chain.append(f"Primary root-locus (highest evidence concentration): {root_file}")

    # append deterministic inference from tags
    if "empty_input" in tags:
        chain.append(
            "Symptom: functions in the root module do not defensively handle empty inputs."
        )
    if "type_error" in tags:
        chain.append(
            "Symptom: missing input type validation; non-numeric values may propagate."
        )
    if "discount_range" in tags:
        chain.append(
            "Symptom: functions performing arithmetic lack range checks for percentage values."
        )
    if "crash" in tags:
        chain.append(
            "Symptom: missing guard clauses lead to exceptions/crashes under edge cases."
        )
    return chain


def extract_root_cause(matches: List[dict], query: str) -> Dict:
    """
    Deterministic root-cause inference.

    Parameters
    ----------
    matches : List[dict]
        RAG matches returned from retrieval. Each item should contain metadata with file_path, start_line, end_line, text.
    query : str
        The user query (e.g., "fix compute_total empty list bug").

    Returns
    -------
    dict
        {
            "root_cause": str,
            "root_cause_chain": List[str],
            "likely_sources": Dict[str, float],
            "severity": float
        }
    """
    # Defensive defaults
    if matches is None:
        matches = []
    if query is None:
        query = ""

    # 1) file statistics
    files_info = _collect_file_stats(matches)
    file_counts = {fp: info["count"] for fp, info in files_info.items()}

    # If nothing found, return safe defaults
    if not file_counts:
        return {
            "root_cause": "No evidence found to infer a root cause.",
            "root_cause_chain": [],
            "likely_sources": {},
            "severity": 0.0,
        }

    # 2) normalize likelihoods
    likely_sources = _normalize_scores(file_counts)

    # 3) split test vs code files
    all_files = sorted(likely_sources.keys())
    test_files = _detect_test_files(all_files)
    code_files = [f for f in all_files if f not in test_files]

    # 4) inference tags from query and basic snippet heuristics
    tags = _infer_issue_types_from_query(query)

    # Additional heuristic: scan snippets for some deterministics (very conservative)
    # If any snippet contains "bug" comments, "TODO", "raise", "assert" etc, tack on conservative tags
    snippet_text = " ".join(
        s for info in files_info.values() for s in info.get("snippets", []) if s
    ).lower()
    if "raise " in snippet_text or "assert " in snippet_text:
        if (
            "typeerror" in snippet_text
            or "type error" in snippet_text
            or "non-numeric" in snippet_text
        ):
            if "type_error" not in tags:
                tags.append("type_error")
        if "empty" in snippet_text and "empty_input" not in tags:
            tags.append("empty_input")

    # 5) severity heuristic
    file_spread = max(1, len(all_files))
    severity = _severity_from_tags(tags, file_spread - 1)

    # 6) choose root file deterministically
    root_file = _choose_root_file(likely_sources)

    # 7) build deterministic cause chain
    chain = _build_cause_chain(test_files, code_files, root_file, tags)

    # 8) final root_cause textual summary (deterministic)
    if "empty_input" in tags:
        root_cause = "Functions do not handle empty inputs; missing guard clauses cause incorrect behavior or crashes."
    elif "type_error" in tags:
        root_cause = "Input types are not validated; non-numeric values propagate causing type errors."
    elif "discount_range" in tags:
        root_cause = "Numeric range checks are missing for discount values; out-of-range input yields wrong totals."
    elif "crash" in tags:
        root_cause = "Missing defensive checks lead to exceptions or process crashes for edge cases."
    else:
        # fallback: use simple deterministic statement referencing root file
        root_cause = f"Faulty logic concentrated in {root_file} (determined by evidence frequency)."

    return {
        "root_cause": root_cause,
        "root_cause_chain": chain,
        "likely_sources": likely_sources,
        "severity": severity,
    }


# Simple CLI-test helper (only runs when executed directly)
if __name__ == "__main__":
    # quick smoke test with a fabricated match list
    sample_matches = [
        {
            "id": "cart.py::1-21::111",
            "metadata": {
                "file_path": "demo_repo/cart.py",
                "start_line": 1,
                "end_line": 21,
                "text": "def compute_total(prices):\\n    total = 0\\n    for p in prices:\\n        total += p",
            },
        },
        {
            "id": "test_cart.py::1-23::222",
            "metadata": {
                "file_path": "demo_repo/tests/test_cart.py",
                "start_line": 1,
                "end_line": 23,
                "text": "def test_compute_total_empty():\\n    assert compute_total([]) == 0",
            },
        },
    ]

    out = extract_root_cause(sample_matches, "fix compute_total empty list bug")
    import pprint

    pprint.pprint(out, width=120)
