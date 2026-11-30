from __future__ import annotations

from dataclasses import asdict, dataclass
from statistics import mean


@dataclass(frozen=True)
class RetrievalCaseResult:
    case_id: str
    category: str
    mode: str
    baseline_failed: bool
    gold_file_rank: int | None
    gold_symbol_rank: int | None
    top_file: str | None
    duration_ms: int
    status: str = "retrieval_evaluated"

    def to_dict(self) -> dict:
        return asdict(self)


def retrieval_summary(results: list[RetrievalCaseResult]) -> dict[str, float | int]:
    repairable = [result for result in results if result.category == "repairable"]
    if not repairable:
        return {
            "cases": 0,
            "file_recall_at_1": 0.0,
            "file_recall_at_3": 0.0,
            "symbol_recall_at_3": 0.0,
            "symbol_recall_at_10": 0.0,
            "file_mrr": 0.0,
        }

    def recall(attribute: str, cutoff: int) -> float:
        return round(
            sum(
                getattr(result, attribute) is not None
                and getattr(result, attribute) <= cutoff
                for result in repairable
            )
            / len(repairable),
            4,
        )

    reciprocal_ranks = [
        1.0 / result.gold_file_rank if result.gold_file_rank else 0.0
        for result in repairable
    ]
    return {
        "cases": len(repairable),
        "file_recall_at_1": recall("gold_file_rank", 1),
        "file_recall_at_3": recall("gold_file_rank", 3),
        "symbol_recall_at_3": recall("gold_symbol_rank", 3),
        "symbol_recall_at_10": recall("gold_symbol_rank", 10),
        "file_mrr": round(mean(reciprocal_ranks), 4),
        "median_case_latency_ms": sorted(result.duration_ms for result in repairable)[
            len(repairable) // 2
        ],
    }
