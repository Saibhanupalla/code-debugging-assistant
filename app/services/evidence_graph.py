from __future__ import annotations

from collections import defaultdict

from app.domain.models import Diagnosis, EvidenceItem, PytestFailure


def build_diagnosis(
    evidence: list[EvidenceItem], failures: list[PytestFailure]
) -> Diagnosis:
    if not evidence:
        return Diagnosis(
            root_cause="No evidence was retrieved, so no defensible diagnosis exists.",
            missing_evidence=["No source evidence matched the failure."],
            localization_confidence=0.0,
        )

    file_scores: dict[str, float] = defaultdict(float)
    symbol_scores: dict[str, float] = defaultdict(float)
    for item in evidence:
        evidence_weight = max(item.score, 0.001)
        file_scores[item.file_path] += evidence_weight
        if item.symbol:
            symbol_scores[f"{item.file_path}:{item.symbol}"] += evidence_weight
        if "stack_frame_file" in item.retrieval_reasons:
            file_scores[item.file_path] += 0.2
        if "failure_symbol" in item.retrieval_reasons and item.symbol:
            symbol_scores[f"{item.file_path}:{item.symbol}"] += 0.25

    ranked_files = sorted(file_scores.items(), key=lambda item: (-item[1], item[0]))
    total = sum(score for _, score in ranked_files) or 1.0
    likely_sources = {
        file_path: round(score / total, 4) for file_path, score in ranked_files[:5]
    }
    ranked_symbols = sorted(symbol_scores.items(), key=lambda item: (-item[1], item[0]))
    root_locus = ranked_symbols[0][0] if ranked_symbols else ranked_files[0][0]

    top = ranked_files[0][1]
    second = ranked_files[1][1] if len(ranked_files) > 1 else 0.0
    margin = (top - second) / top if top else 0.0
    exact_signal = any(
        {"stack_frame_file", "failure_symbol"} & set(item.retrieval_reasons)
        for item in evidence
    )
    confidence = min(1.0, 0.45 + 0.4 * margin + (0.15 if exact_signal else 0.0))

    chain: list[str] = []
    if failures:
        test_ids = sorted(
            {
                failure.test_id or failure.test_name or "unknown test"
                for failure in failures
            }
        )
        chain.append(f"Observed failing tests: {', '.join(test_ids)}")
        exceptions = sorted(
            {failure.exception_type for failure in failures if failure.exception_type}
        )
        if exceptions:
            chain.append(f"Observed exception types: {', '.join(exceptions)}")
    chain.append(f"Highest-ranked source locus: {root_locus}")
    chain.append(
        "Root locus selected from traceback, symbol, lexical, and dense retrieval agreement."
    )

    competing = [
        f"{path} ({score / total:.2%} evidence weight)"
        for path, score in ranked_files[1:4]
    ]
    missing: list[str] = []
    if not failures:
        missing.append("No structured pytest failure was provided.")
    if not exact_signal:
        missing.append("No retrieved chunk exactly matched a stack frame or symbol.")
    if margin < 0.1 and len(ranked_files) > 1:
        missing.append("Top source hypotheses are nearly tied.")

    exception_text = next(
        (
            f"{failure.exception_type}: {failure.exception_message or ''}".strip()
            for failure in failures
            if failure.exception_type
        ),
        "the reported test failure",
    )
    return Diagnosis(
        root_locus=root_locus,
        root_cause=(
            f"Evidence localizes {exception_text} to {root_locus}. "
            "The cited source and failing-test relationship must be inspected "
            "before accepting any semantic explanation."
        ),
        causal_chain=chain,
        likely_sources=likely_sources,
        competing_hypotheses=competing,
        missing_evidence=missing,
        localization_confidence=round(confidence, 4),
    )
