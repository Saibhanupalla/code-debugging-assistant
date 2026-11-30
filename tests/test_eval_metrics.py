import json

from eval.metrics import RetrievalCaseResult, retrieval_summary
from eval.run import write_report


def test_retrieval_summary_uses_repairable_cases_only():
    results = [
        RetrievalCaseResult(
            case_id="F01",
            category="repairable",
            mode="hybrid",
            baseline_failed=True,
            gold_file_rank=1,
            gold_symbol_rank=2,
            top_file="source.py",
            duration_ms=3,
        ),
        RetrievalCaseResult(
            case_id="F02",
            category="repairable",
            mode="hybrid",
            baseline_failed=True,
            gold_file_rank=4,
            gold_symbol_rank=None,
            top_file="other.py",
            duration_ms=5,
        ),
        RetrievalCaseResult(
            case_id="C01",
            category="refusal",
            mode="hybrid",
            baseline_failed=False,
            gold_file_rank=None,
            gold_symbol_rank=None,
            top_file=None,
            duration_ms=1,
        ),
    ]

    metrics = retrieval_summary(results)

    assert metrics["cases"] == 2
    assert metrics["file_recall_at_1"] == 0.5
    assert metrics["file_recall_at_3"] == 0.5
    assert metrics["file_mrr"] == 0.625


def test_write_report_is_explicit_about_unrun_metrics(tmp_path):
    report = {
        "run_id": "test",
        "config": {"repair_generation": "not_run"},
        "metrics": {},
        "ablations": {
            "hybrid": {
                "file_recall_at_1": 1.0,
                "file_recall_at_3": 1.0,
                "symbol_recall_at_3": 1.0,
                "symbol_recall_at_10": 1.0,
                "file_mrr": 1.0,
            }
        },
        "cases": [],
    }

    write_report(report, tmp_path)

    assert json.loads((tmp_path / "evaluation.json").read_text())["run_id"] == "test"
    assert "remain explicitly `not_run`" in (tmp_path / "evaluation.md").read_text()
